from datetime import date
from pathlib import Path
import sqlite3
from typing import Generator

from fastapi import Depends, FastAPI, HTTPException, status
from pydantic import BaseModel, Field, field_validator

# Ruta absoluta al archivo gym.db ubicado junto a api.py
DB_PATH = Path(__file__).resolve().parent / "gym.db"

app = FastAPI(
    title="Gym Tracker API",
    description="API REST para gestionar ejercicios y registros de entrenamiento en SQLite.",
    version="1.0.0",
)


# ---------------------------------------------------------------------------
# Gestión de conexión a SQLite
# ---------------------------------------------------------------------------

def obtener_db() -> Generator[sqlite3.Connection, None, None]:
    """Abre una conexión a SQLite por request y garantiza su cierre al finalizar."""
    if not DB_PATH.exists():
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"No se encontró la base de datos en: {DB_PATH}",
        )

    # check_same_thread=False permite usar la conexión dentro del pool de hilos de FastAPI
    conexion = sqlite3.connect(DB_PATH, check_same_thread=False)
    conexion.row_factory = sqlite3.Row  # Permite acceder a las columnas por nombre
    conexion.execute("PRAGMA foreign_keys = ON;")

    try:
        yield conexion
    finally:
        # Se ejecuta siempre, incluso si ocurre un error en el endpoint
        conexion.close()


# ---------------------------------------------------------------------------
# Modelos de Pydantic (validación de entrada y estructura de salida)
# ---------------------------------------------------------------------------

class EjercicioCreate(BaseModel):
    nombre: str = Field(..., min_length=1, max_length=120, examples=["Press banca"])
    grupo_muscular: str = Field(..., min_length=1, max_length=80, examples=["Pecho"])

    @field_validator("nombre", "grupo_muscular")
    @classmethod
    def validar_texto_no_vacio(cls, valor: str) -> str:
        texto = valor.strip()
        if not texto:
            raise ValueError("El campo no puede estar vacío ni contener solo espacios.")
        return texto


class EjercicioResponse(EjercicioCreate):
    id: int


class RegistroCreate(BaseModel):
    ejercicio_id: int = Field(..., gt=0, examples=[1])
    peso: float = Field(..., ge=0, examples=[80.0])  # Permite 0 para ejercicios con peso corporal
    repeticiones: int = Field(..., gt=0, examples=[10])
    series: int = Field(..., gt=0, examples=[4])
    fecha: str = Field(..., examples=["2026-12-21"])

    @field_validator("fecha")
    @classmethod
    def validar_fecha_iso(cls, valor: str) -> str:
        texto = valor.strip()
        try:
            date.fromisoformat(texto)
        except ValueError as exc:
            raise ValueError(
                "La fecha debe tener un formato ISO válido YYYY-MM-DD (ej. 2026-12-21)."
            ) from exc
        return texto


class RegistroResponse(BaseModel):
    id: int
    ejercicio_id: int
    nombre_ejercicio: str
    grupo_muscular: str
    peso: float
    repeticiones: int
    series: int
    fecha: str


# ---------------------------------------------------------------------------
# Endpoints de ejercicios
# ---------------------------------------------------------------------------

@app.get(
    "/ejercicios",
    response_model=list[EjercicioResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar todos los ejercicios",
)
def listar_ejercicios(db: sqlite3.Connection = Depends(obtener_db)) -> list[dict]:
    """Devuelve el catálogo completo de ejercicios ordenado alfabéticamente."""
    try:
        cursor = db.execute(
            """
            SELECT id, nombre, grupo_muscular
            FROM ejercicios
            ORDER BY id ASC
            """
        )
        filas = cursor.fetchall()
        return [dict(fila) for fila in filas]
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error al consultar los ejercicios en la base de datos.",
        ) from exc


@app.post(
    "/ejercicios",
    response_model=EjercicioResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Crear un ejercicio nuevo",
)
def crear_ejercicio(
    ejercicio: EjercicioCreate,
    db: sqlite3.Connection = Depends(obtener_db),
) -> EjercicioResponse:
    """Inserta un nuevo ejercicio y devuelve el recurso creado con su id."""
    try:
        cursor = db.execute(
            """
            INSERT INTO ejercicios (nombre, grupo_muscular)
            VALUES (?, ?)
            """,
            (ejercicio.nombre, ejercicio.grupo_muscular),
        )
        db.commit()
        nuevo_id = int(cursor.lastrowid)
        return EjercicioResponse(
            id=nuevo_id,
            nombre=ejercicio.nombre,
            grupo_muscular=ejercicio.grupo_muscular,
        )
    except sqlite3.Error as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error al guardar el ejercicio en la base de datos.",
        ) from exc


# ---------------------------------------------------------------------------
# Endpoints de registros de entrenamiento
# ---------------------------------------------------------------------------

@app.get(
    "/registros",
    response_model=list[RegistroResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar todos los registros con datos del ejercicio",
)
def listar_registros(db: sqlite3.Connection = Depends(obtener_db)) -> list[dict]:
    """Devuelve todos los registros haciendo INNER JOIN con la tabla ejercicios."""
    try:
        cursor = db.execute(
            """
            SELECT
                r.id,
                r.ejercicio_id,
                e.nombre AS nombre_ejercicio,
                e.grupo_muscular,
                r.peso,
                r.repeticiones,
                r.series,
                r.fecha
            FROM registros AS r
            INNER JOIN ejercicios AS e ON r.ejercicio_id = e.id
            ORDER BY r.fecha DESC, r.id DESC
            """
        )
        filas = cursor.fetchall()
        return [dict(fila) for fila in filas]
    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error al consultar los registros en la base de datos.",
        ) from exc


@app.post(
    "/registros",
    response_model=RegistroResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Guardar un nuevo registro de entrenamiento",
)
def crear_registro(
    registro: RegistroCreate,
    db: sqlite3.Connection = Depends(obtener_db),
) -> RegistroResponse:
    """Valida que exista el ejercicio y guarda el nuevo registro de entrenamiento."""
    try:
        # Validamos que el ejercicio exista antes de insertar (y reutilizamos su nombre/grupo)
        cursor_ejercicio = db.execute(
            """
            SELECT id, nombre, grupo_muscular
            FROM ejercicios
            WHERE id = ?
            """,
            (registro.ejercicio_id,),
        )
        ejercicio = cursor_ejercicio.fetchone()

        if ejercicio is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe un ejercicio con id {registro.ejercicio_id}.",
            )

        cursor = db.execute(
            """
            INSERT INTO registros (ejercicio_id, peso, repeticiones, series, fecha)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                registro.ejercicio_id,
                registro.peso,
                registro.repeticiones,
                registro.series,
                registro.fecha,
            ),
        )
        db.commit()

        return RegistroResponse(
            id=int(cursor.lastrowid),
            ejercicio_id=registro.ejercicio_id,
            nombre_ejercicio=ejercicio["nombre"],
            grupo_muscular=ejercicio["grupo_muscular"],
            peso=registro.peso,
            repeticiones=registro.repeticiones,
            series=registro.series,
            fecha=registro.fecha,
        )
    except HTTPException:
        # Re-lanzamos errores HTTP explícitos (como el 404) sin convertirlos en 500
        raise
    except sqlite3.Error as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error al guardar el registro en la base de datos.",
        ) from exc

