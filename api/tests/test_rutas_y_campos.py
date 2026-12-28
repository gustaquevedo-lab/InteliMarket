"""Una ruta tapada por otra y un campo que el modelo no tiene solo fallan al usarse: así el tablero gerencial no abría
y la alerta por descuadre de caja no se mandó nunca."""
import ast
import importlib
import inspect
import re
from pathlib import Path

from starlette.routing import compile_path

RAIZ = Path(__file__).resolve().parents[2]
# De otras verticales, sin corregir: no agregar.
CONOCIDOS = {
    "ecommerce EcommerceCustomer.direccion", "ecommerce EcommerceCustomer.ciudad", "ecommerce EcommerceCustomer.ruc", "ecommerce EcommerceCustomer.ci",
    "farmacia SensorReading.timestamp", "scanandgo Product.barcode", "supermer Stock.company_id", "supermer Stock.producto_id",
    "supermer StockLot.producto_id", "whatsapp StockLot.producto_id", "whatsapp StockLot.cantidad_actual",
}


def test_ninguna_ruta_queda_tapada_por_otra():
    from api.src.main import app
    rutas = [c for r in app.routes for c in (r.effective_route_contexts() if hasattr(r, "effective_route_contexts") else [r]) if getattr(c, "methods", None)]
    assert len(rutas) > 1500
    vistas, tapadas = [], []
    for r in rutas:
        ejemplo = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", r.path)
        tapadas += [f"{r.path} <- {p}" for p, metodos, rx in vistas if metodos & set(r.methods) and p != r.path and rx.match(ejemplo)][:1]
        vistas.append((r.path, set(r.methods), compile_path(r.path)[0]))
    assert not tapadas


def test_solo_se_usan_campos_que_el_modelo_tiene():
    modelos = {}
    for f in (RAIZ / "api/src").rglob("models*.py"):
        nombre = ".".join(f.relative_to(RAIZ).with_suffix("").parts)
        modelos[nombre] = importlib.import_module(nombre)
    malos = set()
    for f in (RAIZ / "api/src").rglob("*.py"):
        if ".".join(f.relative_to(RAIZ).with_suffix("").parts) in modelos:
            continue
        arbol, alias = ast.parse(f.read_text()), {}
        for n in ast.walk(arbol):
            if isinstance(n, ast.ImportFrom) and n.module in modelos:
                for a in n.names:
                    clase = getattr(modelos[n.module], a.name, None)
                    if inspect.isclass(clase) and hasattr(clase, "__table__"):
                        alias.setdefault(a.asname or a.name, set()).add(clase)
        for n in ast.walk(arbol):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in alias:
                usos = [(n.value.id, n.attr)]
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in alias:
                usos = [(n.func.id, k.arg) for k in n.keywords if k.arg]
            else:
                continue
            malos |= {f"{f.parent.name} {c}.{campo}" for c, campo in usos if not any(hasattr(m, campo) for m in alias[c])}
    assert malos <= CONOCIDOS, malos - CONOCIDOS
