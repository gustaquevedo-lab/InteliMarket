"""La conexion a la base se confirma y se suelta antes de mandar la respuesta, no cuando el cliente termina de bajarla."""

import asyncio

import pytest
from fastapi import Depends, FastAPI, HTTPException

from api.src import db as modulo


class Sesion:
    def __init__(self, log, falla=False):
        self.log, self.falla = log, falla

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def commit(self):
        self.log.append("commit")
        if self.falla:
            raise RuntimeError("commit rechazado")

    async def rollback(self):
        self.log.append("rollback")

    async def close(self):
        self.log.append("close")


def _pedir(monkeypatch, ruta, falla=False):
    log = []
    monkeypatch.setattr(modulo, "async_session_factory", lambda: Sesion(log, falla))
    app = FastAPI()
    app.add_middleware(modulo.SoltarSesionAlResponder)

    @app.get("/ok")
    async def ok(db=Depends(modulo.get_db)):
        return {"a": 1}

    @app.get("/error")
    async def error(db=Depends(modulo.get_db)):
        raise HTTPException(400, "no")

    async def enviar(m):
        log.append(m["type"] + (f" {m['status']}" if "status" in m else ""))

    async def recibir():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = dict(type="http", method="GET", path=ruta, raw_path=ruta.encode(), query_string=b"", headers=[], scheme="http",
                 server=("t", 80), client=("t", 1), root_path="", http_version="1.1", asgi={"version": "3.0"})
    asyncio.run(app(scope, recibir, enviar))
    return log


def test_confirma_antes_de_responder(monkeypatch):
    log = _pedir(monkeypatch, "/ok")
    assert log.index("commit") < log.index("http.response.start 200")


def test_error_no_confirma(monkeypatch):
    log = _pedir(monkeypatch, "/error")
    assert "commit" not in log and "rollback" in log and "http.response.start 400" in log


def test_commit_que_falla_no_contesta_ok(monkeypatch):
    with pytest.raises(RuntimeError):
        _pedir(monkeypatch, "/ok", falla=True)
