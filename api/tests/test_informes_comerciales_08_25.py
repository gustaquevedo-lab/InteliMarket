"""08-25 y 08-26: forma común de los informes comerciales."""
import inspect
import io
from datetime import date

import pytest
from openpyxl import load_workbook

from api.src.reports import comercial as K


class _Db:
    def __init__(self, filas): self.filas, self.sql = filas, []
    async def execute(self, sql, params=None):
        self.sql.append(str(sql)); return self
    def mappings(self): return self
    def all(self): return self.filas


@pytest.mark.asyncio
async def test_descuentos_suma_actividades_y_notas():
    db = _Db([{"nombre": "4059 Ana", "facturas": 2, "descuento": 100, "gratis": 20, "notas": 5, "total": 125},
              {"nombre": "3083 Luis", "facturas": 1, "descuento": 10, "gratis": 0, "notas": 0, "total": 10}])
    r = await K.descuentos(db, "c", date(2026, 12, 1), date(2026, 12, 23), "vendedor")
    assert r["totales"] == {"descuento": 110, "gratis": 20, "notas": 5, "total": 135}
    assert "'completado'" in db.sql[0] and "es_descuento" in db.sql[0]


@pytest.mark.asyncio
async def test_por_actividad_no_mezcla_notas():
    r = await K.descuentos(_Db([]), "c", date(2026, 12, 1), date(2026, 12, 23), "actividad")
    assert "notas" not in [c["clave"] for c in r["columnas"]] and r["filas"] == []


@pytest.mark.asyncio
async def test_excel_lleva_todas_las_filas():
    fila = {"deposito": "Central", "proveedor": "X", "categoria": "", "codigo": "1", "producto": "P", "stock": 5.0, "vendido": 0.0, "dias": None, "valor": 10}
    ws = load_workbook(io.BytesIO(K.a_excel(await K.dias_de_stock(_Db([fila] * 3), "c")))).active
    assert ws.cell(3, 1).value == "Depósito" and ws.max_row == 6


def test_devoluciones_restan_y_servicios_afuera():
    f = inspect.getsource(K.dias_de_stock)
    assert "THEN -i.cantidad" in f and "'servicio'" in f and "p.activo" in f


@pytest.mark.asyncio
async def test_inactivar_vuelve_a_mirar_la_condicion():
    """06-19: entre que se lista y se confirma pudo entrar mercadería; el UPDATE repite el filtro del listado."""
    class Db(_Db):
        rowcount = 2
        async def commit(self): self.guardado = True
    db = Db([])
    assert await K.inactivar(db, "c", ["a", "b", "x"], 300) == 2 and db.guardado
    assert "cantidad <> 0" in db.sql[0] and "p.activo" in db.sql[0] and "ANY" in db.sql[0]


@pytest.mark.asyncio
async def test_sin_foto_de_fin_de_mes_no_inventa_diferencias():
    class Db(_Db):
        def scalar(self): return None
    r = await K.stock_kardex(Db([{"valor": 1}]), "c")
    assert r["filas"] == [] and "Falta una foto" in r["titulo"]


def test_excel_grande_lleva_todas_las_filas():
    inf = {"titulo": "x", "columnas": [{"clave": "a", "titulo": "A", "tipo": "texto"}, {"clave": "n", "titulo": "N", "tipo": "gs"}], "filas": [{"a": str(i), "n": i} for i in range(5001)]}
    ws = load_workbook(io.BytesIO(K.a_excel(inf))).active
    assert ws.max_row == 5002 and ws.cell(5002, 2).value == 5000
