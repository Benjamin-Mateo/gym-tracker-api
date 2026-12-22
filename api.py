import os
from datetime import date
from pathlib import Path
from typing import Generator
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from psycopg2.extras import RealDictCursor
from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

# Variable de entorno configurada en Render (URL de Neon)
DATABASE_URL = os.environ.get("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError(
        "Falta la variable de entorno DATABASE_URL. "
        "Configurala en Render (Environment) con tu Connection String de Neon."
    )


def inicializar_db() -> None:
    """Crea las tablas necesarias en PostgreSQL si no existen."""
    with psycopg2.connect(DATABASE_URL) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS ejercicios (
                    id SERIAL PRIMARY KEY,
                    nombre TEXT NOT NULL,
                    grupo_muscular TEXT NOT NULL
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS registros (
                    id SERIAL PRIMARY KEY,
                    ejercicio_id INTEGER NOT NULL REFERENCES ejercicios(id),
                    peso DOUBLE PRECISION NOT NULL,
                    repeticiones INTEGER NOT NULL,
                    series INTEGER NOT NULL,
                    fecha TEXT NOT NULL
                )
                """
            )
        conn.commit()


app = FastAPI(
    title="Gym Tracker API",
    description="API REST para gestionar ejercicios y registros de entrenamiento en PostgreSQL.",
    version="2.0.0",
)


@app.on_event("startup")
def al_iniciar() -> None:
    iniciar_pool()
    inicializar_db()


# ---------------------------------------------------------------------------
# Gestión de conexión a PostgreSQL
# ---------------------------------------------------------------------------
# Pool de conexiones persistente (reutiliza conexiones abiertas hacia Neon)
db_pool: pool.SimpleConnectionPool | None = None


def iniciar_pool() -> None:
    global db_pool
    if db_pool is None:
        db_pool = pool.SimpleConnectionPool(
            minconn=1,
            maxconn=10,
            dsn=DATABASE_URL,
            cursor_factory=RealDictCursor,
        )


def obtener_db() -> Generator[psycopg2.extensions.connection, None, None]:
    """Toma una conexión ya abierta del pool y la devuelve al terminar."""
    if db_pool is None:
        iniciar_pool()
    conexion = db_pool.getconn()
    try:
        yield conexion
    finally:
        db_pool.putconn(conexion)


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
    peso: float = Field(..., ge=0, examples=[80.0])  # Permite 0 para peso corporal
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
# Archivos estáticos (Frontend + PWA)
# ---------------------------------------------------------------------------
STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ---------------------------------------------------------------------------
# Endpoints de ejercicios
# ---------------------------------------------------------------------------

@app.get(
    "/ejercicios",
    response_model=list[EjercicioResponse],
    status_code=status.HTTP_200_OK,
    summary="Listar todos los ejercicios",
)
def listar_ejercicios(
    db: psycopg2.extensions.connection = Depends(obtener_db),
) -> list[dict]:
    """Devuelve el catálogo completo de ejercicios ordenado por id."""
    try:
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, nombre, grupo_muscular
                FROM ejercicios
                ORDER BY id ASC
                """
            )
            filas = cursor.fetchall()
            return [dict(fila) for fila in filas]
    except psycopg2.Error as exc:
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
    db: psycopg2.extensions.connection = Depends(obtener_db),
) -> EjercicioResponse:
    """Inserta un nuevo ejercicio y devuelve el recurso creado con su id."""
    try:
        with db.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO ejercicios (nombre, grupo_muscular)
                VALUES (%s, %s)
                RETURNING id
                """,
                (ejercicio.nombre, ejercicio.grupo_muscular),
            )
            nuevo_id = int(cursor.fetchone()["id"])
        db.commit()
        return EjercicioResponse(
            id=nuevo_id,
            nombre=ejercicio.nombre,
            grupo_muscular=ejercicio.grupo_muscular,
        )
    except psycopg2.Error as exc:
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
def listar_registros(
    db: psycopg2.extensions.connection = Depends(obtener_db),
) -> list[dict]:
    """Devuelve todos los registros haciendo INNER JOIN con la tabla ejercicios."""
    try:
        with db.cursor() as cursor:
            cursor.execute(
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
    except psycopg2.Error as exc:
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
    db: psycopg2.extensions.connection = Depends(obtener_db),
) -> RegistroResponse:
    """Valida que exista el ejercicio y guarda el nuevo registro de entrenamiento."""
    try:
        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, nombre, grupo_muscular
                FROM ejercicios
                WHERE id = %s
                """,
                (registro.ejercicio_id,),
            )
            ejercicio = cursor.fetchone()

            if ejercicio is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"No existe un ejercicio con id {registro.ejercicio_id}.",
                )

            cursor.execute(
                """
                INSERT INTO registros (ejercicio_id, peso, repeticiones, series, fecha)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    registro.ejercicio_id,
                    registro.peso,
                    registro.repeticiones,
                    registro.series,
                    registro.fecha,
                ),
            )
            nuevo_id = int(cursor.fetchone()["id"])
        db.commit()

        return RegistroResponse(
            id=nuevo_id,
            ejercicio_id=registro.ejercicio_id,
            nombre_ejercicio=ejercicio["nombre"],
            grupo_muscular=ejercicio["grupo_muscular"],
            peso=registro.peso,
            repeticiones=registro.repeticiones,
            series=registro.series,
            fecha=registro.fecha,
        )
    except HTTPException:
        raise
    except psycopg2.Error as exc:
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
    db: psycopg2.extensions.connection = Depends(obtener_db),
) -> dict:
    """Actualiza un registro existente validando que existan el registro y el ejercicio."""
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM registros WHERE id = %s", (registro_id,)
            )
            if cursor.fetchone() is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Registro no encontrado.",
                )

            cursor.execute(
                "SELECT id, nombre, grupo_muscular FROM ejercicios WHERE id = %s",
                (datos.ejercicio_id,),
            )
            ejercicio = cursor.fetchone()
            if ejercicio is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Ejercicio no encontrado.",
                )

            cursor.execute(
                """
                UPDATE registros
                SET ejercicio_id = %s, peso = %s, repeticiones = %s, series = %s, fecha = %s
                WHERE id = %s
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
    except psycopg2.Error as exc:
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
    db: psycopg2.extensions.connection = Depends(obtener_db),
) -> Response:
    """Elimina un registro por su id."""
    try:
        with db.cursor() as cursor:
            cursor.execute("DELETE FROM registros WHERE id = %s", (registro_id,))
            if cursor.rowcount == 0:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Registro no encontrado.",
                )
        db.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        raise
    except psycopg2.Error as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error al eliminar el registro en la base de datos.",
        ) from exc


@app.get("/", include_in_schema=False)
def servir_app():
    return FileResponse(Path(__file__).resolve().parent / "static" / "index.html")