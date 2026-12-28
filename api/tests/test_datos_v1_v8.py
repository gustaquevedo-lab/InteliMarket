"""V1 (PARESA), V2 (cargas sin cobrador), V3 (mayor duplicado) y V8 (puntos de expedicion)."""
import importlib.util
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

for _mod in ("psycopg", "pymysql", "pymysql.cursors"):
    if _mod not in sys.modules and importlib.util.find_spec(_mod) is None:
        sys.modules[_mod] = MagicMock()

from api.src.paresa import service as paresa

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "migracion_casa_gonzalito" / "sync_incremental.py"
_spec = importlib.util.spec_from_file_location("sync_v1_v8", _PATH)
sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync)


def _db(respuestas):
    """Conexion falsa: cada execute toma la siguiente respuesta (lista de filas) si el SQL la pide."""
    sqls = []
    cur = MagicMock()
    cur.__enter__.return_value = cur
    pend = list(respuestas)

    def execute(sql, params=None):
        sqls.append((" ".join(sql.split()), params))
        if sql.lstrip().upper().startswith("SELECT"):
            filas = pend.pop(0) if pend else []
            cur.fetchall.return_value = filas
            cur.fetchone.return_value = filas[0] if filas else None

    cur.execute.side_effect = execute
    cur.executemany.side_effect = lambda sql, rows: sqls.append((" ".join(sql.split()), list(rows)))
    cur.rowcount = 1
    con = MagicMock()
    con.cursor.return_value = cur
    return con, sqls


@pytest.mark.asyncio
async def test_paresa_filtra_por_proveedor_y_calcula_como_el_legacy():
    base = dict(codisap="S", nombre_com="N", fecciere=date(2026, 12, 23), unidades_por_caja=Decimal("8"),
                caja_unit_factor=1, cod_subramo="120", paresa_parclie=None, codigo_legacy="4264",
                razon_social="R", route_session_id=None, legacy_caja_id=1, categoria="", linea="")
    venta = SimpleNamespace(numero="200010010299720", cantidad=Decimal("5"), precio_unitario=10000,
                            linea_total=48440, **base)
    nota = SimpleNamespace(numero="200010010053338", cantidad=Decimal("1"), precio_unitario=9688,
                           linea_total=9688, **base)
    sqls = []

    async def execute(q, p=None):
        sqls.append(str(q))
        r = MagicMock()
        r.scalar.return_value = 1
        r.fetchall.return_value = {1: [venta], 2: [nota]}.get(len(sqls), [])
        return r

    out = await paresa.generate_venta_txt(MagicMock(execute=execute), "c", date(2026, 12, 23))
    assert "codisap IS NOT NULL" not in "".join(sqls)
    assert all("= 'PARAGUAY REFRESCOS'" in s for s in sqls[:2])
    v, n = (linea.split("\t") for linea in out["content"].strip().split("\n"))
    # cajas 5/8 = 0.625 -> 0.62; sin PARCLIE -> 9999; descuento unitario 10000 - 9688
    assert v[4:6] == ["0.62", "9999"]
    assert v[7:12] == ["48440", "10000", "9688", "0", "312"]
    # la nota lleva su propio cliente
    assert n[0] == "1000010010053338" and n[5] == "4264" and n[7] == "-9688"


def test_cargas_sin_cobrador_entran_sin_inventar_cobrador(monkeypatch):
    monkeypatch.setenv("VIAJES_DESDE", "2026-12-01")
    my, _ = _db([[(10,)], [(10,)]])
    monkeypatch.setattr(sync, "_primer_idcaja", lambda my, d: 1)
    monkeypatch.setattr(sync, "get_watermark", lambda pg, e: (0, None))
    my, _ = _db([[(7, 99, 0, date(2026, 12, 2), 0, 1000, None, None, 1)]])
    cajas, _info = sync.ventana_cajas(MagicMock(), my)
    assert cajas[7]["cobr"] is None

    monkeypatch.setattr(sync, "leer_cajas_legacy", lambda *a: {})
    monkeypatch.setattr(sync, "limpiar_formato_antiguo", lambda *a: None)
    monkeypatch.setattr(sync, "_estados", lambda *a: {})
    hechas = {}
    monkeypatch.setattr(sync, "upsert", lambda pg, t, cols, rows, *a, **k: hechas.setdefault(t, list(rows)) and len(rows))
    sync.sync_cajas_ruta(MagicMock(), _db([])[0], cajas, lambda c: f"u{c}" if c else None)
    assert hechas["route_sessions"][0][2] == sync.SIN_COBRADOR


def test_ventana_contable_actualiza_lo_refechado_y_no_borra_sin_lectura(monkeypatch):
    monkeypatch.setenv("CONTAB_DESDE", "2026-10-01")
    fila = (3294003, 11117, 0, "1", None, "x", 500, date(2026, 9, 30), 0, 1)  # el legacy la paso a septiembre
    my, leg = _db([[(3293682,)], [fila]])
    pg, sqls = _db([[("11117", "acc")]])
    sync.sync_contabilidad_ventana(pg, my)
    assert leg[1][1][0] == 3293682 - sync.CONTAB_MARGEN_IDS  # lee por PK desde antes de la ventana
    borrado = next(s for s in sqls if s[0].startswith("DELETE"))
    assert "id = ANY(%s)" in borrado[0] and "IN ('assiento', 'assiento1')" in borrado[0]
    insertada = next(s for s in sqls if s[0].startswith("INSERT"))[1][0]
    assert insertada[4] == date(2026, 9, 30) and insertada[9] == "legacy:3294003"

    pg2, sqls2 = _db([])
    sync.sync_contabilidad_ventana(pg2, _db([[(None,)]])[0])
    assert sqls2 == []


def test_libro_archivado_con_fecha_de_documento_y_sin_el_respaldo_assiento1(monkeypatch):
    monkeypatch.setattr(sync, "get_watermark", lambda pg, e: (0, None))
    monkeypatch.setattr(sync, "set_watermark", lambda *a, **k: None)
    escritas = []
    monkeypatch.setattr(sync, "upsert", lambda pg, t, cols, rows, *a, **k: escritas.extend(rows) or len(rows))
    fila = (7, 11117, 3, "1", date(2023, 12, 30), "a", 100, date(2024, 1, 2), 1, 55)
    my, leidas = _db([[fila]])
    sync.sync_asientos(_db([[("11117", "acc")]])[0], my)
    assert all("FROM assientohist " in s[0] for s in leidas)
    f = dict(zip(sync.ASIENTO_COLS, escritas[0]))
    assert (f["fecha"], f["fecha_doc"], f["tipo"]) == (date(2024, 1, 2), date(2023, 12, 30), "haber")
    assert (f["account_id"], f["grupo_comprobante"], f["legacy_id"]) == ("acc", 55, 7)


def test_rol_contable_repetido_se_queda_con_el_que_tiene_cuenta():
    my, _ = _db([[(1, "Anticipos/Personales", 1131), (33, "Anticipos/Personales", 0)], []])
    pg, sqls = _db([])
    sync.sync_relacionglobal(pg, my)
    assert [s[1][1:4:2] for s in sqls if "accounting_role_mappings" in s[0] and len(s[1]) > 1][-1] == ("anticipos_personales", "1131")


def test_puntos_de_emision_solo_en_uso_y_solo_avanzan():
    hoy = date.today()
    for aprobado_dnit, proximo in ((306459, 306460), (None, 306460), (306470, 306471)):   # nunca repite uno aprobado
        my, _ = _db([[("Factura", "020001001", "17090459"), ("Factura", "020001002", "17090459")],
                     [(200010010306459.0, hoy)], [(200010020038673.0, date(2024, 4, 18))]])
        pg, sqls = _db([[(aprobado_dnit,)]])
        assert sync.sync_puntos_emision(pg, my) == 1
        assert len(sqls) == 2 and sqls[0][1][1:] == ("01", "001001")  # lee el CDC y actualiza el existente; no inserta
        assert "GREATEST(numero_actual, %s)" in sqls[1][0]
        assert sqls[1][1][:4] == (proximo, sync.COMPANY_ID, "001", "001")


def test_enlace_de_documentos_con_su_caja():
    my, _ = _db([[(100, 7)], [(200, 7, 1)]])
    pg, sqls = _db([])
    assert sync.vincular_docs_caja(pg, my, 1, 9) == 2
    filas = sqls[-1][1]
    assert [(f[0], f[1]) for f in filas] == [(7, False), (7, True)]
