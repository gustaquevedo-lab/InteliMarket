"""Ningun modulo puede llamar a una funcion que no existe en otro (21 pantallas fallaban por eso)."""
import ast
import glob
import importlib
import os
import types

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Dependen de api.src.loyalty, que es de Supermercado y no esta en esta rama
NO_IMPORTAN = {"api.src.whatsapp.ai_agent", "api.src.whatsapp.chatbot"}


def test_las_funciones_llamadas_existen():
    faltan = []
    for f in sorted(glob.glob(os.path.join(RAIZ, "api/src/**/*.py"), recursive=True)):
        m = os.path.relpath(f, RAIZ)[:-3].replace(os.sep, ".").removesuffix(".__init__")
        if m in NO_IMPORTAN:
            continue
        try:
            mod = importlib.import_module(m)
        except Exception as e:  # noqa: BLE001
            faltan.append(f"{m} no importa: {e!r}")
            continue
        for x in ast.walk(ast.parse(open(f, encoding="utf-8").read())):
            if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name):
                o = getattr(mod, x.value.id, None)
                if isinstance(o, types.ModuleType) and not hasattr(o, x.attr):
                    faltan.append(f"{m}:{x.lineno} {x.value.id}.{x.attr}")
    assert not faltan, "\n".join(faltan)
