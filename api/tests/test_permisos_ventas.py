"""Permisos de pedidos, viajes y anulación; asiento, clientes y plazo (frente E)."""

import logging
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.src.credit_accounts import service as credito
from api.src.customers import router as cust_router
from api.src.customers import service as cust_service
from api.src.returns import router as ret_router
from api.src.sales import router as sales_router
from api.src.sales import service as sales_service
from api.src.sales_orders import permisos
from api.src.sales_orders import router as so_router
from api.src.sales_orders import service as so_service
from api.src.sales_orders.schemas import SalesOrderCreate
from api.src.viajes import router as viajes_router

USER = {"id": str(uuid.uuid4()), "sub": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4()), "company_id": str(uuid.uuid4())}


def _estricto(monkeypatch, valor=True, permisos_usuario=()):
    monkeypatch.setattr(permisos, "regla_empresa", AsyncMock(return_value=valor))
    monkeypatch.setattr(permisos, "get_effective_permissions", AsyncMock(return_value=list(permisos_usuario)))


def _resultado(obj):
    res = MagicMock()
    res.scalar_one_or_none.return_value = obj
    return AsyncMock(execute=AsyncMock(return_value=res))


def _pedido(**kw):
    base = dict(id=uuid.uuid4(), company_id=uuid.uuid4(), estado="pendiente_aprobacion",
                retencion_motivo=None, user_id=uuid.uuid4())
    return SimpleNamespace(**{**base, **kw})


@pytest.mark.asyncio
@pytest.mark.parametrize("nivel,pasa", [(1, False), (2, True)])
async def test_pedido_retenido_exige_el_nivel_de_la_solicitud(monkeypatch, nivel, pasa):
    _estricto(monkeypatch, permisos_usuario=["orders:manage"])
    solicitud = SimpleNamespace(estado="rechazado", nivel_requerido=2)
    monkeypatch.setattr(permisos, "solicitud_de_credito", AsyncMock(return_value=solicitud))
    monkeypatch.setattr(credito, "resolve_user_approval_level", AsyncMock(return_value=nivel))
    if pasa:
        assert await permisos.resolver_retenido(AsyncMock(), USER, _pedido(), "aprobado") is False
    else:
        with pytest.raises(HTTPException) as e:
            await permisos.resolver_retenido(AsyncMock(), USER, _pedido(), "aprobado")
        assert e.value.status_code == 403


@pytest.mark.asyncio
async def test_status_aprobado_con_solicitud_pendiente_pasa_por_la_bandeja(monkeypatch):
    _estricto(monkeypatch, permisos_usuario=["orders:manage"])
    pedido = _pedido(retencion_motivo="mora")
    monkeypatch.setattr(so_service, "get_order", AsyncMock(return_value=pedido))
    monkeypatch.setattr(permisos, "solicitud_de_credito",
                        AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4(), estado="pendiente")))
    bandeja = AsyncMock(return_value={"error": "No autorizado: requiere nivel Gerente"})
    monkeypatch.setattr(credito, "approve_credit_request", bandeja)
    directo = AsyncMock()
    monkeypatch.setattr(so_service, "change_order_status", directo)
    with pytest.raises(HTTPException) as e:
        await so_router.change_order_status(str(pedido.id), "aprobado", None, AsyncMock(), USER)
    assert e.value.status_code == 403
    bandeja.assert_awaited_once()
    directo.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("estricto,permitido", [(True, False), (False, True)])
async def test_cambio_de_estado_solo_exige_permiso_en_empresas_estrictas(monkeypatch, estricto, permitido):
    _estricto(monkeypatch, estricto)
    pedido = _pedido(estado="aprobado")
    monkeypatch.setattr(so_service, "get_order", AsyncMock(return_value=pedido))
    cambio = AsyncMock(return_value=pedido)
    monkeypatch.setattr(so_service, "change_order_status", cambio)
    llamada = so_router.change_order_status(str(pedido.id), "en_preparacion", None, AsyncMock(), USER)
    if permitido:
        assert await llamada is pedido
        assert cambio.await_args.kwargs["aprobado_por"] == USER["id"]
    else:
        with pytest.raises(HTTPException):
            await llamada
        cambio.assert_not_awaited()


@pytest.mark.asyncio
async def test_crear_pedido_no_permite_nacer_aprobado_ni_saltar_el_credito(monkeypatch):
    _estricto(monkeypatch)
    crear = AsyncMock(return_value="ok")
    monkeypatch.setattr(so_service, "create_order", crear)
    linea = [{"product_id": uuid.uuid4(), "cantidad": 1, "precio_unitario": 1000}]
    with pytest.raises(ValidationError):  # 02-19: un pedido sin productos no entra
        SalesOrderCreate(company_id=uuid.uuid4(), items=[])
    cuerpo = SalesOrderCreate(company_id=uuid.uuid4(), items=linea, estado="aprobado")
    with pytest.raises(HTTPException):
        await so_router.create_order(cuerpo, AsyncMock(), USER)
    cuerpo = SalesOrderCreate(company_id=uuid.uuid4(), items=linea, evaluar_credito=False)
    assert await so_router.create_order(cuerpo, AsyncMock(), USER) == "ok"
    assert crear.await_args.args[1].evaluar_credito is True
    assert str(cuerpo.user_id) == USER["id"]


@pytest.mark.asyncio
async def test_viaje_propio_sin_permiso_y_ajeno_bloqueado(monkeypatch):
    _estricto(monkeypatch)
    confirmar = AsyncMock(return_value="ok")
    monkeypatch.setattr(viajes_router.service, "confirm_stop", confirmar)
    args = (str(uuid.uuid4()), str(uuid.uuid4()), MagicMock(), USER["company_id"])
    propio = SimpleNamespace(cobrador_id=uuid.UUID(USER["id"]), chofer_id=None)
    assert await viajes_router.confirm_stop(*args, _resultado(propio), USER) == "ok"
    ajeno = SimpleNamespace(cobrador_id=uuid.uuid4(), chofer_id=None)
    with pytest.raises(HTTPException):
        await viajes_router.confirm_stop(*args, _resultado(ajeno), USER)
    with pytest.raises(HTTPException):
        await viajes_router.create_trip(MagicMock(), AsyncMock(), USER)
    assert confirmar.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("perms,motivo,codigo", [((), "error de carga", 403), (("sales:cancel",), "  ", 400)])
async def test_anular_exige_permiso_y_motivo(monkeypatch, perms, motivo, codigo):
    _estricto(monkeypatch, permisos_usuario=perms)
    monkeypatch.setattr(sales_service, "get_sale", AsyncMock(return_value=SimpleNamespace(company_id=uuid.uuid4())))
    anular = AsyncMock()
    monkeypatch.setattr(sales_service, "cancel_sale", anular)
    with pytest.raises(HTTPException) as e:
        await sales_router.cancel_sale(str(uuid.uuid4()), motivo, AsyncMock(), USER)
    assert e.value.status_code == codigo
    anular.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("sifen", ["aprobado", "sin_respuesta"])
async def test_no_anula_factura_con_cdc_aprobado(monkeypatch, sifen):
    _estricto(monkeypatch)
    venta = SimpleNamespace(estado="confirmado", tipo_comprobante="factura", cdc="0" * 44, sifen_estado=sifen, company_id=uuid.uuid4())
    monkeypatch.setattr(sales_service, "get_sale", AsyncMock(return_value=venta))
    with pytest.raises(ValueError, match="CDC"):
        await sales_service.cancel_sale(AsyncMock(), "x", motivo="m")
    assert venta.estado == "confirmado"


@pytest.mark.asyncio
async def test_asiento_fallido_queda_registrado_y_no_tumba_la_venta(monkeypatch, caplog):
    monkeypatch.setattr(sales_router, "generate_sale_entry", AsyncMock(side_effect=RuntimeError("sin cuenta")))
    db = AsyncMock()
    with caplog.at_level(logging.ERROR, logger="intelimarket.sales"):
        await sales_router._asentar_venta(db, SimpleNamespace(id=uuid.uuid4()))
    assert "asiento" in caplog.text and "sin cuenta" in caplog.text
    db.rollback.assert_awaited_once()
    db.refresh.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("movimientos", [True, False])
async def test_borrar_cliente_con_movimientos_lo_inactiva(monkeypatch, movimientos):
    _estricto(monkeypatch)
    cliente = SimpleNamespace(id=uuid.uuid4(), company_id=uuid.uuid4(), activo=True)
    monkeypatch.setattr(cust_service, "get_customer", AsyncMock(return_value=cliente))
    monkeypatch.setattr(cust_service, "tiene_movimientos", AsyncMock(return_value=movimientos))
    db = AsyncMock()
    assert await cust_service.delete_customer(db, str(cliente.id)) is True
    assert cliente.activo is (not movimientos)
    assert db.delete.await_count == (0 if movimientos else 1)


@pytest.mark.asyncio
async def test_ruc_repetido_avisa_solo_si_la_empresa_lo_permite(monkeypatch):
    monkeypatch.setattr(cust_service, "get_customer_by_ruc",
                        AsyncMock(return_value=SimpleNamespace(razon_social="Otro")))
    monkeypatch.setattr(cust_service, "create_customer", AsyncMock(return_value=SimpleNamespace()))
    cuerpo = SimpleNamespace(ruc="44444401-7", company_id=uuid.uuid4(), precio_politica=0, credito_preventa_habilitado=False)
    _estricto(monkeypatch, False)
    with pytest.raises(HTTPException):
        await cust_router.create_customer(cuerpo, AsyncMock(), USER)
    _estricto(monkeypatch, True)
    assert "44444401-7" in (await cust_router.create_customer(cuerpo, AsyncMock(), USER)).aviso


@pytest.mark.asyncio
async def test_devolucion_exige_nivel_para_aprobar_y_rechazar(monkeypatch):
    monkeypatch.setattr(credito, "resolve_user_approval_level", AsyncMock(return_value=0))
    for llamada in (ret_router.approve_return("x", None, AsyncMock(), USER),
                    ret_router.reject_return("x", None, None, AsyncMock(), USER)):
        with pytest.raises(HTTPException) as e:
            await llamada
        assert e.value.status_code == 403


@pytest.mark.asyncio
async def test_plazo_8_15_30_o_el_del_cliente(monkeypatch):
    monkeypatch.setattr(credito, "get_credit_account_by_customer",
                        AsyncMock(return_value=SimpleNamespace(dias_plazo=20)))
    for dias in (8, 15, 30, 20):
        await so_service.validar_plazo(AsyncMock(), "c", "cli", "credito", dias)
    for condicion, dias in (("credito", 45), ("contado", 15)):
        with pytest.raises(ValueError):
            await so_service.validar_plazo(AsyncMock(), "c", "cli", condicion, dias)


@pytest.mark.asyncio
async def test_oficina_escribe_el_plazo(monkeypatch):
    """32 y 45 días son de uso diario en Pedidos.exe; el vendedor sigue con 8/15/30."""
    monkeypatch.setattr(credito, "get_credit_account_by_customer", AsyncMock(return_value=None))
    for dias in (1, 32, 45, 90):
        await so_service.validar_plazo(AsyncMock(), "c", "cli", "credito", dias, libre=True)
    for dias, libre in ((0, True), (91, True), (32, False)):
        with pytest.raises(ValueError):
            await so_service.validar_plazo(AsyncMock(), "c", "cli", "credito", dias, libre=libre)


@pytest.mark.asyncio
async def test_plazo_registrado_o_autorizado(monkeypatch):
    """Vale el plazo registrado del cliente; uno mayor lo tiene que autorizar alguien en ese pedido."""
    cuenta = AsyncMock(return_value=SimpleNamespace(dias_plazo=20))
    monkeypatch.setattr(credito, "get_credit_account_by_customer", cuenta)
    controlar = so_service.controlar_plazo
    assert await controlar(AsyncMock(), "c", "cli", "credito", None) == (20, None)
    assert await controlar(AsyncMock(), "c", "cli", "credito", 8) == (8, None)
    plazo, ret = await controlar(AsyncMock(), "c", "cli", "credito", 32)
    assert plazo == 32 and ret["codigo"] == "plazo" and ret["plazo_cliente"] == 20
    assert await controlar(AsyncMock(), "c", "cli", "contado", None) == (None, None)
    for condicion, dias in (("credito", 0), ("credito", 91), ("contado", 15)):
        with pytest.raises(ValueError):
            await controlar(AsyncMock(), "c", "cli", condicion, dias)
    cuenta.return_value = SimpleNamespace(dias_plazo=0)  # 0 = sin plazo cargado
    assert await controlar(AsyncMock(), "c", "cli", "credito", None) == (15, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("credito_ok", [True, False])
async def test_pedido_con_plazo_mayor_queda_en_la_bandeja(monkeypatch, credito_ok):
    from decimal import Decimal
    from api.src.sales_orders.schemas import SalesOrderCreate
    monkeypatch.setattr(credito, "get_credit_account_by_customer", AsyncMock(return_value=SimpleNamespace(dias_plazo=15)))
    monkeypatch.setattr(credito, "evaluate_credit_control", AsyncMock(return_value={
        "ok": credito_ok, "codigo": "limite", "mensaje": "Supera el límite", "tipo_credito": "S", "saldo_utilizado": Decimal(0)}))
    monkeypatch.setattr(credito, "get_approval_tiers_config", AsyncMock(return_value=None))
    solicitud = AsyncMock()
    monkeypatch.setattr(credito, "create_approval_request", solicitud)
    monkeypatch.setattr(so_service.permisos, "regla_empresa", AsyncMock(return_value=True))
    monkeypatch.setattr(so_service, "generate_order_number", AsyncMock(return_value="PV-1"))
    db = AsyncMock()
    db.add = MagicMock()

    def datos(plazo):
        return SalesOrderCreate(company_id=uuid.uuid4(), customer_id=uuid.uuid4(), condicion="credito", plazo_dias=plazo,
                                usar_precios_servidor=False, estado="aprobado",
                                items=[{"product_id": uuid.uuid4(), "cantidad": 1, "precio_unitario": 1000, "iva_tasa": 10}])

    # Ni la oficina se salta la autorización.
    o = await so_service.create_order(db, datos(30), plazo_libre=True)
    assert o.plazo_dias == 30 and o.estado == "pendiente_aprobacion" and "plazo" in o.retencion_motivo
    ultimo = solicitud.call_args.kwargs
    assert ultimo["motivo"] == "plazo" and "30 días" in ultimo["detalle"]["mensaje"]
    assert ("Supera el límite" in ultimo["detalle"]["mensaje"]) is (not credito_ok)
    if credito_ok:
        o = await so_service.create_order(db, datos(None))
        assert o.plazo_dias == 15 and o.estado == "aprobado"


@pytest.mark.asyncio
@pytest.mark.parametrize("estricto,cambio,estado", [
    (True, {}, "aprobado"),                                                # pasa los controles: listo para cargar
    (True, {"estado": "borrador"}, "borrador"),                            # guardado como borrador a propósito
    (True, {"usar_precios_servidor": False}, "pendiente_aprobacion"),      # precio puesto a mano
    (True, {"descuento": 100}, "pendiente_aprobacion"),                    # descuento sin actividad
    (False, {}, "borrador"),                                               # Supermercado sigue igual
])
async def test_pedido_de_oficina_que_pasa_los_controles_queda_para_cargar(monkeypatch, estricto, cambio, estado):
    from decimal import Decimal
    monkeypatch.setattr(credito, "evaluate_credit_control", AsyncMock(return_value={"ok": True}))
    monkeypatch.setattr(so_service.permisos, "regla_empresa", AsyncMock(return_value=estricto))
    monkeypatch.setattr(so_service, "generate_order_number", AsyncMock(return_value="PV-1"))
    monkeypatch.setattr(so_service, "reserve_stock_for_order", AsyncMock())
    monkeypatch.setattr(so_service, "controlar_plazo", AsyncMock(return_value=(None, None)))
    p, cambio = uuid.uuid4(), dict(cambio)
    monkeypatch.setattr(so_service, "resolve_customer_product_prices", AsyncMock(return_value={p: Decimal(1000)}))
    linea = {"product_id": p, "cantidad": 1, "precio_unitario": 1, "iva_tasa": 10, "descuento_unitario": cambio.pop("descuento", 0)}
    db = AsyncMock()
    db.add = MagicMock()
    o = await so_service.create_order(db, SalesOrderCreate(
        company_id=uuid.uuid4(), customer_id=uuid.uuid4(), warehouse_id=uuid.uuid4(), items=[linea], **cambio))
    assert o.estado == estado


@pytest.mark.asyncio
async def test_no_se_cancela_un_pedido_que_esta_en_un_camion(monkeypatch):
    _estricto(monkeypatch, permisos_usuario=["orders:manage"])
    pedido = _pedido(estado="aprobado")
    monkeypatch.setattr(so_service, "get_order", AsyncMock(return_value=pedido))
    monkeypatch.setattr(so_service, "carga_del_pedido", AsyncMock(return_value="ACH 026"))
    cambio = AsyncMock()
    monkeypatch.setattr(so_service, "change_order_status", cambio)
    with pytest.raises(HTTPException) as e:
        await so_router.change_order_status(str(pedido.id), "cancelado", None, AsyncMock(), USER)
    assert "ACH 026" in e.value.detail
    cambio.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("metodo,ruta,permiso", [
    ("POST", "/api/v1/vault/deposit", "ruta_caja:deposit"), ("PATCH", "/api/v1/cheques/x/estado", "credit:approve"),
    ("PUT", "/api/v1/sales/x", "orders:manage"), ("POST", "/api/v1/returns", "viajes:operate"),
    ("POST", "/api/v1/sales-agent/apply-price", "price_lists:write"), ("POST", "/api/v1/security/api-keys", "companies:write"),
    ("POST", "/api/v1/purchase-rfqs/x/award", "purchases:create"), ("POST", "/api/v1/companies/x/payment-methods", "accounting:write"),
])
async def test_accion_delicada_pide_su_permiso(monkeypatch, metodo, ruta, permiso):
    for estricto, propios, pasa in ((True, ("customers:view", "orders:create"), False), (True, (permiso,), True), (False, (), True)):
        _estricto(monkeypatch, estricto, propios)
        if pasa:
            await permisos.exigir_modulo(AsyncMock(), USER, metodo, ruta)
        else:
            with pytest.raises(HTTPException) as e:
                await permisos.exigir_modulo(AsyncMock(), USER, metodo, ruta)
            assert e.value.status_code == 403


@pytest.mark.asyncio
async def test_pedido_nuevo_y_lecturas_siguen_abiertos(monkeypatch):
    _estricto(monkeypatch, True, ("orders:create",))
    for metodo, ruta in (("POST", "/api/v1/sales-orders"), ("GET", "/api/v1/sales/x"), ("POST", "/api/v1/inteliforce/orders")):
        await permisos.exigir_modulo(AsyncMock(), USER, metodo, ruta)


@pytest.mark.asyncio
@pytest.mark.parametrize("estricto,nivel,propia,codigo", [(True, 0, False, 403), (True, 1, True, 403), (True, 1, False, None), (False, 0, False, None)])
async def test_solicitud_de_supervisor_la_resuelve_quien_tiene_nivel(monkeypatch, estricto, nivel, propia, codigo):
    from api.src.supervisor_requests import router as sup
    from api.src.supervisor_requests.schemas import SupervisorAuthRequestResolve

    pedido = SimpleNamespace(company_id=USER["company_id"], cajero_id=USER["id"] if propia else uuid.uuid4())
    resolver = AsyncMock(return_value=pedido)
    monkeypatch.setattr(sup, "regla_empresa", AsyncMock(return_value=estricto))
    monkeypatch.setattr(sup, "resolve_user_approval_level", AsyncMock(return_value=nivel))
    monkeypatch.setattr(sup.service, "get_request", AsyncMock(return_value=pedido))
    monkeypatch.setattr(sup.service, "resolve_request", resolver)
    otro = uuid.uuid4()
    llamada = sup.resolve_request("x", SupervisorAuthRequestResolve(aprobado=True, resuelto_por=otro, resuelto_por_nombre="Otra"), AsyncMock(), USER)
    if codigo:
        with pytest.raises(HTTPException) as e:
            await llamada
        assert e.value.status_code == codigo and not resolver.called
    else:
        await llamada
        assert str(resolver.call_args.args[2].resuelto_por) == (USER["id"] if estricto else str(otro))
