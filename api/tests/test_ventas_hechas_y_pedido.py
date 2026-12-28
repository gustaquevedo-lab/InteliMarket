"""Las ventas migradas están en "completado": filtrar solo "confirmado" deja los informes en cero (07-21). Y la cuenta del pedido sugerido."""
import re
from decimal import Decimal as D
from pathlib import Path

from api.src.common.ventas import VENTA_HECHA
from api.src.purchases.service import pedido_por_cobertura

API = Path(__file__).resolve().parents[1] / "src"
# generan asientos del libro viejo, que con el libro único no corren
ASIENTOS = {"integrated_finance/auto_posting.py", "intelicont/service.py"}


def test_nadie_mira_solo_las_ventas_confirmadas():
    malos = []
    for f in API.rglob("*.py"):
        rel = str(f.relative_to(API))
        if rel not in ASIENTOS and re.search(r"\bSale\.estado == ['\"]confirmado|\bs\.estado = 'confirmado'|FROM sales\b[^;\"]{0,200}\bestado = 'confirmado'", f.read_text()):
            malos.append(rel)
    assert not malos, f"usar VENTA_HECHA de api/src/common/ventas.py: {malos}"
    assert {"confirmado", "completado"} <= set(VENTA_HECHA)


def test_pedido_por_cobertura():
    # 780 en 78 días = 10 por día; para 7 días faltan 70 - 20 = 50 = 5 cajas de 12
    assert pedido_por_cobertura(D(780), D(0), 78, 28, 7, D(20), D(12)) == (D("10.00"), D(60), 5)
    assert pedido_por_cobertura(D(780), D(0), 78, 28, 7, D(500), D(12))[1:] == (0, 0)  # alcanza
    assert pedido_por_cobertura(D(1), D(0), 78, 28, 7, D(0), D(24))[1:] == (24, 1)  # se vende y está en cero: una caja
    assert pedido_por_cobertura(D(0), D(56), 78, 28, 7, D(0), D(1)) == (D("2.00"), D(14), 14)  # nuevo: el mes en curso
    assert pedido_por_cobertura(D(-3), D(0), 78, 28, 7, D(0), D(6))[2] == 0  # solo devoluciones
    assert pedido_por_cobertura(D(780), D(0), 78, 28, 1, D(0), D(0))[1:] == (10, 10)  # sin unidades por caja
