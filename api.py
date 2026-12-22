from datetime import date
from pathlib import Path
import sqlite3
from typing import Generator
from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from fastapi.staticfiles import StaticFiles

# Ruta absoluta al archivo gym.db ubicado junto a api.py
DB_PATH = Path(__file__).resolve().parent / "gym.db"
def inicializar_db() -> None:
    """Crea gym.db y las tablas necesarias si no existen (ideal para Render)."""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ejercicios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL,
                grupo_muscular TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS registros (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ejercicio_id INTEGER NOT NULL,
                peso REAL NOT NULL,
                repeticiones INTEGER NOT NULL,
                series INTEGER NOT NULL,
                fecha TEXT NOT NULL,
                FOREIGN KEY (ejercicio_id) REFERENCES ejercicios(id)
            )
            """
        )
        conn.commit()


inicializar_db()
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
STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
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

@app.put(
    "/registros/{registro_id}",
    response_model=RegistroResponse,
    status_code=status.HTTP_200_OK,
    summary="Actualizar un registro de entrenamiento",
)
def actualizar_registro(
    registro_id: int,
    datos: RegistroCreate,
    db: sqlite3.Connection = Depends(obtener_db),
) -> dict:
    """Actualiza un registro existente validando que existan el registro y el ejercicio."""
    try:
        cursor_reg = db.execute(
            "SELECT id FROM registros WHERE id = ?", (registro_id,)
        )
        if cursor_reg.fetchone() is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Registro no encontrado.",
            )

        cursor_ej = db.execute(
            "SELECT id, nombre, grupo_muscular FROM ejercicios WHERE id = ?",
            (datos.ejercicio_id,),
        )
        ejercicio = cursor_ej.fetchone()
        if ejercicio is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Ejercicio no encontrado.",
            )

        db.execute(
            """
            UPDATE registros
            SET ejercicio_id = ?, peso = ?, repeticiones = ?, series = ?, fecha = ?
            WHERE id = ?
            """,
            (
                datos.ejercicio_id,
                datos.peso,
                datos.repeticiones,
                datos.series,
                datos.fecha,
                registro_id,
            ),
        )
        db.commit()

        return {
            "id": registro_id,
            "ejercicio_id": datos.ejercicio_id,
            "nombre_ejercicio": ejercicio["nombre"],
            "grupo_muscular": ejercicio["grupo_muscular"],
            "peso": datos.peso,
            "repeticiones": datos.repeticiones,
            "series": datos.series,
            "fecha": datos.fecha,
        }
    except HTTPException:
        raise
    except sqlite3.Error as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error al actualizar el registro en la base de datos.",
        ) from exc


@app.delete(
    "/registros/{registro_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eliminar un registro de entrenamiento",
)
def eliminar_registro(
    registro_id: int,
    db: sqlite3.Connection = Depends(obtener_db),
) -> Response:
    """Elimina un registro por su id."""
    try:
        cursor = db.execute("DELETE FROM registros WHERE id = ?", (registro_id,))
        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Registro no encontrado.",
            )
        db.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        raise
    except sqlite3.Error as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error al eliminar el registro en la base de datos.",
        ) from exc


@app.get("/", include_in_schema=False)
def servir_app():
    return FileResponse(Path(__file__).resolve().parent / "static" / "index.html")