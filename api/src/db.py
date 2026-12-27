"""Database connection and session management"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from starlette.requests import HTTPConnection

from api.src.config import settings

_connect_args = {
    "server_settings": {
        "timezone": "America/Asuncion"
    }
}
if settings.db_search_path:
    _connect_args["server_settings"]["search_path"] = settings.db_search_path


engine = create_async_engine(
    settings.database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_pre_ping=True,
    pool_recycle=1800,
    pool_timeout=30,
    echo=settings.app_debug,
    connect_args=_connect_args,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


class SoltarSesionAlResponder:
    """Confirma y suelta la conexion a la base ANTES de mandar la respuesta.

    FastAPI cierra las dependencias con yield despues de enviar la respuesta completa: un celular con mala señal
    bajando un listado retenia una conexion todo ese tiempo, y 30 asi dejaban trabado el sistema entero. Ademas el
    cliente recibia "OK" antes del commit. Si el commit falla aca, sale como error y no como exito.
    La sesion sigue usable: una tarea posterior abre otra transaccion y get_db la confirma al final."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        sesiones = scope["sesiones_db"] = []

        async def enviar(message):
            if message["type"] == "http.response.start":
                while sesiones:
                    await sesiones.pop().commit()
            await send(message)

        await self.app(scope, receive, enviar)


async def get_db(conn: HTTPConnection) -> AsyncSession:
    async with async_session_factory() as session:
        sesiones = conn.scope.get("sesiones_db")
        if sesiones is not None:
            sesiones.append(session)
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            if sesiones and session in sesiones:
                sesiones.remove(session)
            await session.close()


async def get_tenant_db(schema_name: str) -> AsyncSession:
    async with async_session_factory() as session:
        await session.execute(text("SET search_path TO :schema, public"), {"schema": schema_name})
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
