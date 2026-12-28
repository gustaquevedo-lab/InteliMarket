"""Un alta con un campo que el modelo no tiene es un error 500 que ninguna simulación ve: la recepción de compras fallaba siempre por eso."""
import ast
import importlib
import pathlib

from api.src.db import Base

RAIZ = pathlib.Path(__file__).parents[1] / "src"
for _p in RAIZ.rglob("models*.py"):
    importlib.import_module("api.src." + ".".join(_p.relative_to(RAIZ).with_suffix("").parts))
MODELOS = {}
for _m in Base.registry.mappers:
    MODELOS.setdefault(_m.class_.__name__, []).append(_m)


# Tienda web de clientes: su tabla no tiene esos datos ni el flujo crea el cliente que exige; Distribuidora no la usa
PENDIENTES = {"EcommerceCustomer"}


def _del_archivo(arbol):
    """Nombre usado en el archivo -> modelo, siguiendo sus import."""
    usados = {}
    for n in ast.walk(arbol):
        if isinstance(n, ast.ImportFrom) and n.module and n.module.startswith("api.src"):
            for a in n.names:
                m = next((m for m in MODELOS.get(a.name, []) if m.class_.__module__ == n.module), None)
                if m:
                    usados[a.asname or a.name] = m
    return usados


def test_ninguna_alta_usa_campos_que_el_modelo_no_tiene():
    mal = []
    for p in RAIZ.rglob("*.py"):
        arbol = ast.parse(p.read_text())
        usados = _del_archivo(arbol)
        for n in ast.walk(arbol):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in usados and n.func.id not in PENDIENTES:
                m = usados[n.func.id]
                mal += [f"{p.relative_to(RAIZ)}:{n.lineno} {n.func.id}({k.arg})" for k in n.keywords if k.arg and not hasattr(m.class_, k.arg)]
    assert not mal, "\n".join(mal)
