from datetime import date, datetime, timezone
from decimal import Decimal
import io
import uuid
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException
import openpyxl

from api.src.actividades.models import Actividad, ActividadTramo, ActividadAplicacion, ActividadRendicion
from api.src.actividades.rendicion import (
    obtener_previa_rendicion,
    cerrar_rendicion,
    recupero_por_cuenta,
    generar_excel_rendicion,
)
from api.src.financial.models import SupplierCreditNote
from api.src.financial.schemas import SupplierCreditNoteCreate
from api.src.purchases.models import Supplier


def _notas(*valores):
    r = MagicMock()
    r.fetchall.return_value = [MagicMock(valor=Decimal(v), fecha=date(2026, 11, 5),
                                         _mapping={"id": f"nc{i}", "numero": str(i), "cliente": "CLIENTE", "repetida": False}) for i, v in enumerate(valores, 1)]
    return r


@pytest.mark.asyncio
async def test_obtener_previa_rendicion_calcula_totales_correctamente():
    company_id = uuid.uuid4()
    supplier_id = uuid.uuid4()
    ciclo = "202610"

    act_escala = Actividad(
        id=uuid.uuid4(),
        company_id=company_id,
        supplier_id=supplier_id,
        nombre="Promo Escala 10%",
        tipo="escala",
        ciclo=ciclo,
        presupuesto=Decimal("500000"),
        consumido=Decimal("80000"),
    )
    act_bonif = Actividad(
        id=uuid.uuid4(),
        company_id=company_id,
        supplier_id=supplier_id,
        nombre="Promo Bonif 10+1",
        tipo="bonificacion",
        ciclo=ciclo,
        presupuesto=Decimal("300000"),
        consumido=Decimal("50000"),
    )

    db = AsyncMock()

    # 1. existing_rendicion -> None
    res_existing = MagicMock()
    res_existing.scalar_one_or_none.return_value = None

    # 2. acts -> [act_escala, act_bonif]
    res_acts = MagicMock()
    res_acts.scalars.return_value.all.return_value = [act_escala, act_bonif]

    # 3. apps group_by
    row_escala = MagicMock(actividad_id=act_escala.id, cant=2, descuentos=Decimal("80000"), total_valor=Decimal("80000"))
    row_bonif = MagicMock(actividad_id=act_bonif.id, cant=1, descuentos=Decimal("0"), total_valor=Decimal("50000"))
    res_apps = MagicMock()
    res_apps.all.return_value = [row_escala, row_bonif]

    # 4. supplier
    sup = Supplier(id=supplier_id, razon_social="ARCOR PARAGUAY S.A.")
    res_sup = MagicMock()
    res_sup.scalar_one_or_none.return_value = sup

    # 4b. plan de cuentas: las actividades no tienen cuenta cargada
    res_plan = MagicMock()
    res_plan.scalars.return_value.all.return_value = []

    db.execute.side_effect = [res_existing, res_acts, res_apps, res_plan, _notas(), res_sup]

    previa = await obtener_previa_rendicion(db, company_id, supplier_id, ciclo)

    assert previa["supplier_id"] == str(supplier_id)
    assert previa["supplier_nombre"] == "ARCOR PARAGUAY S.A."
    assert previa["ciclo"] == ciclo
    assert previa["puede_cerrar"] is True
    assert previa["total_descuentos"] == 80000.0
    assert previa["total_bonificaciones"] == 50000.0
    assert previa["total_rendicion"] == 130000.0
    assert previa["cantidad_aplicaciones"] == 3
    assert len(previa["actividades"]) == 2
    assert [(c["cuenta"], c["sugerido"]) for c in previa["cuentas"]] == [("", 130000)]


@pytest.mark.asyncio
async def test_cerrar_rendicion_crea_asiento_y_vincula_aplicaciones():
    company_id = uuid.uuid4()
    supplier_id = uuid.uuid4()
    user_id = uuid.uuid4()
    ciclo = "202610"

    act = Actividad(
        id=uuid.uuid4(),
        company_id=company_id,
        supplier_id=supplier_id,
        nombre="Promo Escala 5%",
        tipo="escala",
        ciclo=ciclo,
        presupuesto=Decimal("200000"),
        consumido=Decimal("60000"),
        cuenta_contable="1152",
    )

    app1 = ActividadAplicacion(
        id=uuid.uuid4(),
        company_id=company_id,
        actividad_id=act.id,
        sale_id=uuid.uuid4(),
        descuento_monto=Decimal("35000"),
        valor=Decimal("35000"),
        rendicion_id=None,
    )
    app2 = ActividadAplicacion(
        id=uuid.uuid4(),
        company_id=company_id,
        actividad_id=act.id,
        sale_id=uuid.uuid4(),
        descuento_monto=Decimal("25000"),
        valor=Decimal("25000"),
        rendicion_id=None,
    )

    db = AsyncMock()

    # 1. existing_rendicion -> None
    res_existing = MagicMock()
    res_existing.scalar_one_or_none.return_value = None

    # 2. acts
    res_acts = MagicMock()
    res_acts.scalars.return_value.all.return_value = [act]

    # 3. apps
    res_apps = MagicMock()
    res_apps.scalars.return_value.all.return_value = [app1, app2]

    # 4. cuentas del plan
    res_plan = MagicMock()
    res_plan.scalars.return_value.all.return_value = [
        MagicMock(id=uuid.uuid4(), codigo="1152"), MagicMock(id=uuid.uuid4(), codigo="3132")]

    # 6. period
    period = MagicMock(id=uuid.uuid4())

    # 7. supplier
    sup = Supplier(id=supplier_id, razon_social="ARCOR PARAGUAY S.A.")
    res_sup = MagicMock()
    res_sup.scalar_one_or_none.return_value = sup

    db.execute.side_effect = [
        res_existing,
        res_acts,
        res_apps,
        res_plan,
        res_sup,
    ]

    with patch("api.src.actividades.rendicion._resolve_period_for_manual", return_value=period), \
         patch("api.src.actividades.rendicion.post_accounting_entry", new=AsyncMock(return_value={"entry": MagicMock(id=uuid.uuid4())})) as mock_post:

        res = await cerrar_rendicion(db, company_id, supplier_id, ciclo, user_id)

        assert res["success"] is True
        assert res["total_rendicion"] == 60000.0
        assert res["aplicaciones_vinculadas"] == 2
        assert res["estado"] == "cerrada"
        assert app1.rendicion_id is not None
        assert app2.rendicion_id == app1.rendicion_id
        # Se generaron 2 partidas contables (Debe y Haber)
        assert mock_post.call_count == 2


@pytest.mark.asyncio
async def test_cerrar_rendicion_duplicada_lanza_409():
    company_id = uuid.uuid4()
    supplier_id = uuid.uuid4()
    ciclo = "202610"

    existing_rend = ActividadRendicion(
        id=uuid.uuid4(),
        company_id=company_id,
        supplier_id=supplier_id,
        ciclo=ciclo,
        estado="cerrada",
    )

    db = AsyncMock()
    res_existing = MagicMock()
    res_existing.scalar_one_or_none.return_value = existing_rend
    db.execute.return_value = res_existing

    with pytest.raises(HTTPException) as exc:
        await cerrar_rendicion(db, company_id, supplier_id, ciclo, uuid.uuid4())
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_nota_credito_proveedor_concilia_rendicion():
    from api.src.financial.service import create_supplier_credit_note

    company_id = uuid.uuid4()
    supplier_id = uuid.uuid4()
    rendicion_id = uuid.uuid4()

    rendicion = ActividadRendicion(
        id=rendicion_id,
        company_id=company_id,
        supplier_id=supplier_id,
        ciclo="202610",
        total_rendicion=Decimal("100000"),
        monto=Decimal("100000"),
        estado="cerrada",
    )

    db = AsyncMock()

    # 1. find supplier
    sup = Supplier(id=supplier_id, company_id=company_id, razon_social="ARCOR")
    res_sup = MagicMock()
    res_sup.scalar_one_or_none.return_value = sup

    # 2. find rendicion
    res_rend = MagicMock()
    res_rend.scalar_one_or_none.return_value = rendicion

    # 3. prev_nc sum -> 0
    res_nc_sum = MagicMock()
    res_nc_sum.scalar.return_value = Decimal("0")

    # 4. _get_company_info query
    res_comp = MagicMock()
    res_comp.first.return_value = None

    db.execute.side_effect = [res_sup, res_rend, res_nc_sum, res_comp]

    data = SupplierCreditNoteCreate(
        supplier_id=str(supplier_id),
        numero="NC-001-001-000001",
        timbrado="12345678",
        fecha=date.today(),
        monto=100000.0,
        motivo="Liquidacion recupero actividades 202610",
        rendicion_id=str(rendicion_id),
    )

    note = await create_supplier_credit_note(db, str(company_id), data)
    assert note["rendicion_id"] == str(rendicion_id)
    assert rendicion.estado == "conciliada"


@pytest.mark.asyncio
async def test_generar_excel_rendicion_crea_resumen_y_detalle():
    company_id = uuid.uuid4()
    supplier_id = uuid.uuid4()
    rendicion_id = uuid.uuid4()

    rendicion = ActividadRendicion(
        id=rendicion_id,
        company_id=company_id,
        supplier_id=supplier_id,
        ciclo="202610",
        total_descuentos=Decimal("40000"),
        total_bonificaciones=Decimal("15000"),
        total_rendicion=Decimal("55000"),
        monto=Decimal("55000"),
        estado="cerrada",
        cerrada_at=datetime.now(timezone.utc),
    )

    sup = Supplier(id=supplier_id, razon_social="NESTLE PARAGUAY S.A.")

    row_sum = MagicMock(
        nombre="Promo Oblea 10%",
        tipo="escala",
        referencia_proveedor="202610NESOBL",
        lineas=1,
        presupuesto=Decimal("200000"),
        consumido=Decimal("55000"),
        descuentos=Decimal("40000"),
        total_valor=Decimal("40000"),
    )

    row_det = MagicMock(
        fecha=datetime(2026, 10, 20, 10, 0, 0),
        numero_factura="001-001-0001234",
        cliente_ruc="80012345-6",
        cliente_nombre="Despensa San Cayetano",
        actividad_nombre="Promo Oblea 10%",
        actividad_tipo="escala",
        producto_sku="WAFER-CHOCO-40",
        producto_nombre="Oblea Chocolate 40u",
        item_cantidad=Decimal("2.0"),
        item_precio=Decimal("200000"),
        costo_venta=None,
        costo_producto=Decimal("150000.40"),
        referencia="7891",
        actividad_codigo="202610NESOBL",
        descuento_monto=Decimal("40000"),
        unidades_bonificadas=Decimal("0"),
        valor=Decimal("40000"),
    )

    db = AsyncMock()

    # 1. rendicion
    res_rend = MagicMock()
    res_rend.scalar_one_or_none.return_value = rendicion
    # 2. supplier
    res_sup = MagicMock()
    res_sup.scalar_one_or_none.return_value = sup
    # 3. summary
    res_sum = MagicMock()
    res_sum.all.return_value = [row_sum]
    # 4. detail
    res_det = MagicMock()
    res_det.all.return_value = [row_det]

    db.execute.side_effect = [res_rend, _notas(5000), res_sup, res_sum, res_det]

    excel_bytes = await generar_excel_rendicion(db, rendicion_id)
    assert len(excel_bytes) > 0

    wb = openpyxl.load_workbook(io.BytesIO(excel_bytes))
    assert "Resumen" in wb.sheetnames
    assert "Detalle" in wb.sheetnames
    assert [c.value for c in wb["Notas de crédito"][2]] == ["1", "05/11/2026", "CLIENTE", 5000]

    ws_resumen = wb["Resumen"]
    assert "RENDICIÓN DE ACTIVIDADES" in str(ws_resumen["A1"].value)
    assert "NESTLE PARAGUAY S.A." in str(ws_resumen["A2"].value)

    ws_detalle = wb["Detalle"]
    fila = dict(zip([c.value for c in ws_detalle[1]], [c.value for c in ws_detalle[2]]))
    assert fila["Factura Nro"] == "001-001-0001234"
    assert fila["Cliente"] == "Despensa San Cayetano"
    assert (fila["Fecha"], fila["Ciclo"], fila["Referencia Vendida"]) == ("20/10/2026", "202610", "7891")
    # costo hacia arriba; total vendido = precio x cantidad, antes del descuento
    assert (fila["Precio Lista Distribuidor"], fila["Total Vendido"], fila["Descuento"]) == (150001, 400000, 40000)
    assert fila["Código de la Actividad"] == "202610NESOBL"
    assert ws_detalle.cell(row=3, column=13).value == 40000


def _act(cuenta, participacion, **kw):
    return Actividad(id=uuid.uuid4(), nombre=f"ACT {cuenta}", tipo="escala", cuenta_contable=cuenta,
                     participacion=participacion, **kw)


def test_recupero_por_cuenta_aplica_la_participacion_de_cada_actividad():
    """Noviembre de 2026, cuenta 1151 del legacy: 80 %, 100 %, 50 %, 1 % y 0 % (08-18)."""
    acts = [_act("1151", Decimal(p)) for p in (80, 100, 50, 1, 0)] + [_act("11526", Decimal(80))]
    valores = dict(zip([a.id for a in acts], (233021011, 16755054, 511384, 39015773, 4650386, 1196217)))
    c = {x["cuenta"]: x for x in recupero_por_cuenta(acts, valores)}
    assert c["1151"]["descontado"] == 293953608
    assert c["1151"]["sugerido"] == 186416809 + 16755054 + 255692 + 390158
    assert c["11526"]["sugerido"] == 956974  # 956.973,6 hacia arriba


async def _cerrar(acts, valores, plan, montos=None, post=None, notas=None, disponibles=None):
    apps = [ActividadAplicacion(id=uuid.uuid4(), actividad_id=a.id, descuento_monto=Decimal(v), valor=Decimal(v))
            for a, v in zip(acts, valores)]
    r = [MagicMock() for _ in range(5)]
    r[0].scalar_one_or_none.return_value = None
    r[1].scalars.return_value.all.return_value = acts
    r[2].scalars.return_value.all.return_value = apps
    r[3].scalars.return_value.all.return_value = [MagicMock(id=uuid.uuid4(), codigo=c) for c in plan]
    r[4].scalar_one_or_none.return_value = Supplier(razon_social="GLORIA")
    db = AsyncMock()
    db.add = MagicMock()
    if notas:
        r += [_notas(*disponibles)]
    db.execute.side_effect = [*r[:3], *r[5:], *r[3:5], MagicMock(), MagicMock()] if notas else r
    post = post or AsyncMock(return_value={"entry": MagicMock(id=uuid.uuid4())})
    ids = {c: m.id for c, m in zip(plan, r[3].scalars.return_value.all.return_value)}
    with patch("api.src.actividades.rendicion._resolve_period_for_manual", return_value=MagicMock(id=uuid.uuid4())), \
         patch("api.src.actividades.rendicion.post_accounting_entry", new=post):
        res = await cerrar_rendicion(db, uuid.uuid4(), uuid.uuid4(), "202611", uuid.uuid4(), montos, notas)
    cod = {str(v): k for k, v in ids.items()}
    return res, [(cod[x.args[1].account_id], x.args[1].tipo, x.args[1].monto, str(x.args[1].fecha)) for x in post.call_args_list]


@pytest.mark.asyncio
async def test_cerrar_asienta_cada_cuenta_y_respeta_el_monto_escrito():
    acts = [_act("1151", Decimal(80)), _act("11517", Decimal(100)), _act("11512", Decimal(0))]
    res, lineas = await _cerrar(acts, (1000, 500, 300), ["1151", "3131", "11517", "31315", "31111"], {"1151": Decimal(900)})
    assert lineas == [
        ("1151", "debe", 900.0, "2026-11-30"), ("3131", "haber", 900.0, "2026-11-30"),
        ("11517", "debe", 500.0, "2026-11-30"), ("31315", "haber", 500.0, "2026-11-30"),
    ]
    assert (res["total_rendicion"], res["total_recuperar"]) == (1800.0, 1400.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("cuenta,plan,montos,error", [
    (None, ["31111"], None, "Falta la cuenta contable"),
    ("1151", ["31111"], None, "No está en el plan"),
    ("1151", ["1151", "3131"], {"1152": Decimal(5)}, "no válido"),
    ("1151", ["1151", "3131"], {"1151": Decimal(-5)}, "no válido"),
])
async def test_no_cierra_si_no_puede_asentar(cuenta, plan, montos, error):
    with pytest.raises(HTTPException) as e:
        await _cerrar([_act(cuenta, Decimal(100))], (1000,), plan, montos)
    assert error in e.value.detail


@pytest.mark.asyncio
async def test_periodo_cerrado_frena_el_cierre():
    with pytest.raises(HTTPException) as e:
        await _cerrar([_act("1151", Decimal(100))], (1000,), ["1151", "3131"], None,
                      AsyncMock(return_value={"error": "El período 11/2026 está cerrado"}))
    assert e.value.status_code == 409


@pytest.mark.asyncio
async def test_las_notas_elegidas_se_suman_a_la_cuenta_principal():
    """Agosto de 2026: descuentos en factura mas notas de credito por acuerdo (08-18)."""
    acts = [_act("1151", Decimal(100)), _act("11517", Decimal(100))]
    plan = ["1151", "3131", "11517", "31315", "31111"]
    res, _ = await _cerrar(acts, (210536204, 500), plan, notas=["nc1"], disponibles=(184075466, 7))
    assert res["total_recuperar"] == 210536204 + 500 + 184075466


@pytest.mark.asyncio
async def test_no_reclama_una_nota_que_ya_no_esta_disponible():
    with pytest.raises(HTTPException) as e:
        await _cerrar([_act("1151", Decimal(100))], (1000,), ["1151", "3131"], notas=["otra"], disponibles=(5,))
    assert e.value.status_code == 409


def test_lo_que_devuelve_el_proveedor_salda_primero_lo_mas_viejo():
    """08-20: la bonificación de la compra acredita la cuenta; lo que queda es de las últimas rendiciones."""
    from api.src.actividades.rendicion import repartir_saldo
    reclamos = [("oct", "1151", 540), ("nov", "1151", 219), ("nov", "11512", 12)]
    assert repartir_saldo(reclamos, {"1151": 300, "11512": 0}) == {"nov": 219, "oct": 81}
    assert repartir_saldo(reclamos, {"1151": 5000, "11512": 12}) == {"nov": 231, "oct": 540}
    assert repartir_saldo(reclamos, {"1151": -7}) == {"nov": 0, "oct": 0}  # devolvió de más
