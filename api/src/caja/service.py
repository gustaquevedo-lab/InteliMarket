"""Caja (Cash Register) service"""

from sqlalchemy import select, func, text, or_, and_, delete, case, literal_column, update, Date
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload
from datetime import datetime, timezone, date, timedelta, time
from zoneinfo import ZoneInfo
from decimal import Decimal
import uuid
import base64
import re
import asyncio
import logging

logger = logging.getLogger(__name__)

TZ_ASUNCION = ZoneInfo("America/Asuncion")

def _to_asuncion_tz(dt: datetime | None) -> datetime | None:
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ_ASUNCION)

from api.src.caja.models import (
    CashRegister, CashSession, CashCount, CashRegisterMovement, CashHandoff,
    VaultEntry, VaultDepositApprovalRequest, CashDropRequest,
    TreasuryRemittance, TreasuryRemittanceItem,
    PaymentMethodBankMapping, CashShortageDeductionRequest, CashShortageConfig, CashAdvance,
    CashSessionPaymentAdjustment, CashSessionPunteoItem,
    CashierFundAssignment, VaultPettyFund, VaultPettyFundAudit, CashSurpriseAudit,
)
from api.src.sales.models import Sale, SalePayment
from api.src.pos_terminal_transactions.models import PosTerminalTransaction
from api.src.plugpay.models import PlugpayTransaction
from api.src.financial.models import BankAccount, BankTransaction
from api.src.auth.models import User
from api.src.returns.models import Return
from api.src.common.dates import end_of_day
from api.src.fiscal.models import NotaCreditoDebito
from api.src.cheques.models import Cheque

# Canales de pago oficiales desglosados aceptados en Extra Supermercado
PAYMENT_CHANNEL_DEFINITIONS = [
    ("EFECTIVO_PYG", "Efectivo Gs.", "efectivo", "banknote"),
    ("EFECTIVO_BRL", "Efectivo R$", "efectivo", "banknote"),
    ("EFECTIVO_USD", "Efectivo USD", "efectivo", "banknote"),
    ("BANCARD_DEBITO", "Bancard Tarjeta de Débito", "tarjeta", "credit-card"),
    ("BANCARD_CREDITO", "Bancard Tarjeta de Crédito", "tarjeta", "credit-card"),
    ("BANCARD_QR", "Bancard QR", "qr", "qr-code"),
    ("BANCARD_PIX", "Bancard PIX", "pix", "smartphone"),
    ("DINELCO_DEBITO", "Dinelco Tarjeta de Débito", "tarjeta", "credit-card"),
    ("DINELCO_CREDITO", "Dinelco Tarjeta de Crédito", "tarjeta", "credit-card"),
    ("DINELCO_QR", "Dinelco QR", "qr", "qr-code"),
    ("DINELCO_PIX", "Dinelco PIX", "pix", "smartphone"),
    ("ADELANTO_DINELCO", "Adelanto de Efectivo Dinelco", "tarjeta", "credit-card"),
    ("PLUGPAY_PIX", "Plug Pay PIX", "pix", "smartphone"),
    ("PLUGPAY_CREDITO", "Plug Pay Crédito Parcelado", "credito_parcelado", "calendar"),
    ("EXTRA_CLUB", "Extra Club", "credito", "award"),
    ("TRANSFERENCIA", "Transferencia Bancaria", "transferencia", "landmark"),
    ("CHEQUES", "Cheques", "cheque", "file-check"),
    ("VALE_CONVENIO", "Vales de Compra / Convenio", "vale", "file-check"),
    ("NOTA_CREDITO", "Nota de Crédito (NC)", "nota_credito", "file-text"),
    ("RETENCION_NOMINA", "Retención Nómina de Salarios", "compensacion_interna", "briefcase"),
    ("OTROS", "Otros Medios", "otros", "file-text"),
]

PAYMENT_CHANNEL_MAP = {c[0]: c for c in PAYMENT_CHANNEL_DEFINITIONS}

# 🏛️ Familias / Tipos de Instrumentos Financieros de Tesorería
INSTRUMENT_TYPE_ORDER = [
    ("POS_TARJETAS", "Tarjetas de Débito y Crédito (POS Físicos)", "credit-card", 1),
    ("QR_BILLETERAS", "Billeteras Digitales y Pagos QR", "qr-code", 2),
    ("TRANSFERENCIAS_PIX", "Transferencias SIPAP y PIX Brasil", "landmark", 3),
    ("CREDITO_CASA", "Crédito de la Casa y Fidelización", "award", 4),
    ("DOCUMENTOS_VALOR", "Documentos Físicos de Pago y Cheques", "file-check", 5),
    ("EFECTIVO", "Efectivo Físico en Gaveta", "banknote", 6),
]

CHANNEL_TO_INSTRUMENT_TYPE = {
    "BANCARD_DEBITO": ("POS_TARJETAS", "Tarjetas de Débito y Crédito (POS Físicos)", "credit-card", 1),
    "BANCARD_CREDITO": ("POS_TARJETAS", "Tarjetas de Débito y Crédito (POS Físicos)", "credit-card", 1),
    "DINELCO_DEBITO": ("POS_TARJETAS", "Tarjetas de Débito y Crédito (POS Físicos)", "credit-card", 1),
    "DINELCO_CREDITO": ("POS_TARJETAS", "Tarjetas de Débito y Crédito (POS Físicos)", "credit-card", 1),
    "TARJETA_BANCARD": ("POS_TARJETAS", "Tarjetas de Débito y Crédito (POS Físicos)", "credit-card", 1),
    "TARJETA_DINELCO": ("POS_TARJETAS", "Tarjetas de Débito y Crédito (POS Físicos)", "credit-card", 1),
    "TARJETA": ("POS_TARJETAS", "Tarjetas de Débito y Crédito (POS Físicos)", "credit-card", 1),
    "ADELANTO_DINELCO": ("POS_TARJETAS", "Tarjetas de Débito y Crédito (POS Físicos)", "credit-card", 1),

    "BANCARD_QR": ("QR_BILLETERAS", "Billeteras Digitales y Pagos QR", "qr-code", 2),
    "DINELCO_QR": ("QR_BILLETERAS", "Billeteras Digitales y Pagos QR", "qr-code", 2),
    "QR": ("QR_BILLETERAS", "Billeteras Digitales y Pagos QR", "qr-code", 2),

    "PLUGPAY_PIX": ("TRANSFERENCIAS_PIX", "Transferencias SIPAP y PIX Brasil", "landmark", 3),
    "BANCARD_PIX": ("TRANSFERENCIAS_PIX", "Transferencias SIPAP y PIX Brasil", "landmark", 3),
    "DINELCO_PIX": ("TRANSFERENCIAS_PIX", "Transferencias SIPAP y PIX Brasil", "landmark", 3),
    "PIX": ("TRANSFERENCIAS_PIX", "Transferencias SIPAP y PIX Brasil", "landmark", 3),
    "TRANSFERENCIA": ("TRANSFERENCIAS_PIX", "Transferencias SIPAP y PIX Brasil", "landmark", 3),
    "SIPAP_TRANSF": ("TRANSFERENCIAS_PIX", "Transferencias SIPAP y PIX Brasil", "landmark", 3),

    "EXTRA_CLUB": ("CREDITO_CASA", "Crédito de la Casa y Fidelización", "award", 4),
    "PLUGPAY_CREDITO": ("CREDITO_CASA", "Crédito de la Casa y Fidelización", "award", 4),
    "CREDITO_CLIENTE": ("CREDITO_CASA", "Crédito de la Casa y Fidelización", "award", 4),

    "CHEQUES": ("DOCUMENTOS_VALOR", "Documentos Físicos de Pago y Cheques", "file-check", 5),
    "VALES": ("DOCUMENTOS_VALOR", "Documentos Físicos de Pago y Cheques", "file-check", 5),
    "VALE_CONVENIO": ("DOCUMENTOS_VALOR", "Documentos Físicos de Pago y Cheques", "file-check", 5),
    "NOTA_CREDITO": ("DOCUMENTOS_VALOR", "Documentos Físicos de Pago y Cheques", "file-text", 5),
    "NC": ("DOCUMENTOS_VALOR", "Documentos Físicos de Pago y Cheques", "file-text", 5),
    "OTROS": ("DOCUMENTOS_VALOR", "Documentos Físicos de Pago y Cheques", "file-check", 5),

    "EFECTIVO_PYG": ("EFECTIVO", "Efectivo Físico en Gaveta", "banknote", 6),
    "EFECTIVO_BRL": ("EFECTIVO", "Efectivo Físico en Gaveta", "banknote", 6),
    "EFECTIVO_USD": ("EFECTIVO", "Efectivo Físico en Gaveta", "banknote", 6),
}


# Sesiones históricas del sistema legacy anterior (Supermer) o pruebas accidentales
# que deben excluirse estrictamente del historial de cierres de InteliMarket
LEGACY_SESSION_IDS = [
    uuid.UUID("b3cf7fa8-dba3-4859-90d6-4bbac9e72f1c"),  # Liz Caja 2 legacy 31/08
    uuid.UUID("f8217bfa-484b-419f-a973-f627ad328d99"),  # Nilda Caja 2 legacy 31/08
    uuid.UUID("6552392f-6844-4ba7-9cce-ca792b52a41b"),  # Tomasa Caja 4 legacy 31/08
    uuid.UUID("e93a5246-d1de-4de2-b016-b9bb86de0a15"),  # Zunilda Caja 2 legacy 31/08
    uuid.UUID("0fca771a-860a-4e80-9513-d8ada4f7043d"),  # Tomasa Caja 2 apertura 29 seg cancelada
    uuid.UUID("6680f158-977e-43b1-8316-f0f45c177333"),  # Tomasa Caja 5 (09/09 08:14 - 12:00) apertura fallida sin ventas cobradas (solo 1 cancelada)
]

INTELIMARKET_31_08_SESSION_IDS = [
    uuid.UUID("c64d4688-9c20-45a6-8d45-97a4b6fcca7e"),  # Zunilda Rodriguez (Caja 3)
    uuid.UUID("914e7eaf-23c2-49e6-9ed0-6fa838b9d891"),  # Evelin Herrero (Caja 10 - Esquina)
    uuid.UUID("81225f58-1c20-43b6-9e28-4c5bc0ce6be1"),  # Tomasa (Caja 2)
]


# El proveedor guardado en el pago (ej. "dinelco") solo manda sobre la clasificacion de los cobros POSTERIORES a este instante
# (despliegue del arreglo). Antes, un cobro de Dinelco con el voucher cargado a mano se contaba como Bancard y Tesoreria lo
# reclasificaba a mano en cada cierre (46 ajustes Bancard -> Dinelco en 41 sesiones entre el 30/09 y el 28/10): si el arreglo
# rigiera tambien hacia atras, esas sesiones quedarian con Dinelco contado dos veces (nativo + el ajuste de Tesoreria).
DINELCO_PROVEEDOR_DESDE = datetime(2026, 10, 28, 20, 50, tzinfo=timezone.utc)
_DINELCO_DESDE_SQL = "TIMESTAMPTZ '2026-10-28 20:50:00+00'"  # mismo instante, para los reportes agregados en SQL


def _prov_vigente(proveedor: str | None, fecha: datetime | None) -> str | None:
    """Devuelve el proveedor del pago solo si el cobro es posterior al despliegue del arreglo (ver arriba)."""
    if not proveedor or fecha is None:
        return None
    f = fecha if getattr(fecha, "tzinfo", None) else fecha.replace(tzinfo=timezone.utc)
    return proveedor if f >= DINELCO_PROVEEDOR_DESDE else None


def classify_payment_channel(
    forma_pago: str | None,
    moneda: str | None,
    pos_op: str | None = None,
    pos_nombre: str | None = None,
    plug_op: str | None = None,
    proveedor: str | None = None,
) -> tuple[str, str, str, str]:
    """Clasifica un cobro en su canal específico según la taxonomía oficial de canales de pago.
    Retorna (canal_key, canal_label, tipo_categoria, icon).
    """
    fp = (forma_pago or "").upper().strip()
    mon = (moneda or "PYG").upper().strip()
    pos = (pos_op or "").lower().strip()
    plug = (plug_op or "").lower().strip()
    prov = (proveedor or "").lower().strip()

    if fp in ("EFECTIVO", "CASH") or "EFECTIVO" in fp:
        if mon == "PYG":
            return PAYMENT_CHANNEL_MAP["EFECTIVO_PYG"]
        elif mon == "BRL":
            return PAYMENT_CHANNEL_MAP["EFECTIVO_BRL"]
        elif mon == "USD":
            return PAYMENT_CHANNEL_MAP["EFECTIVO_USD"]
        return PAYMENT_CHANNEL_MAP["EFECTIVO_PYG"]

    # 0b. Formas institucionales y no-bancarias directas (no deben ser pisadas por POS en pagos mixtos)
    if "EXTRA_CLUB" in fp or "CLUB" in fp or "CREDITO_CLIENTE" in fp:
        return PAYMENT_CHANNEL_MAP["EXTRA_CLUB"]

    if "VALE" in fp or "VOUCHER" in fp:
        return PAYMENT_CHANNEL_MAP["VALE_CONVENIO"]

    if "CHEQUE" in fp:
        return PAYMENT_CHANNEL_MAP["CHEQUES"]

    if "TRANSFERENCIA" in fp or "TRANSF" in fp or "SIPAP" in fp:
        return PAYMENT_CHANNEL_MAP["TRANSFERENCIA"]

    # 1. Transacciones PlugPay directas
    if plug == "credito_parcelado" or "PLUGPAY_CREDITO" in fp or "PARCELADO" in fp:
        return PAYMENT_CHANNEL_MAP["PLUGPAY_CREDITO"]
    if plug == "pix" or "PLUGPAY_PIX" in fp:
        return PAYMENT_CHANNEL_MAP["PLUGPAY_PIX"]

    # 1b. El cobro se hizo en Dinelco pero NO hay transaccion de terminal de Dinelco que lo identifique (voucher cargado
    # a mano porque el terminal no respondio): sin esto, una "TARJETA DEBITO" a mano se contaba como Bancard, un QR como
    # Bancard QR y un PIX como PlugPay PIX. El proveedor que quedo en el pago manda sobre la forma de pago.
    if prov == "dinelco" and not pos.startswith("dinelco"):
        if "PIX" in fp:
            return PAYMENT_CHANNEL_MAP["DINELCO_PIX"]
        if "QR" in fp:
            return PAYMENT_CHANNEL_MAP["DINELCO_QR"]
        if "CREDITO" in fp:
            return PAYMENT_CHANNEL_MAP["DINELCO_CREDITO"]
        return PAYMENT_CHANNEL_MAP["DINELCO_DEBITO"]

    # 2. Transacciones POS Terminal registradas (Bancard / Dinelco)
    if pos:
        if pos == "dinelco_pix":
            return PAYMENT_CHANNEL_MAP["DINELCO_PIX"]
        elif pos == "dinelco_qr":
            return PAYMENT_CHANNEL_MAP["DINELCO_QR"]
        elif pos in ("dinelco_venta_debito", "dinelco_venta_social"):
            return PAYMENT_CHANNEL_MAP["DINELCO_DEBITO"]
        elif pos in ("dinelco_venta_credito",):
            return PAYMENT_CHANNEL_MAP["DINELCO_CREDITO"]
        elif pos == "venta_qr_pix":
            return PAYMENT_CHANNEL_MAP["BANCARD_PIX"]
        elif pos in ("venta_qr", "venta_qr_hub", "venta_qr_arg"):
            return PAYMENT_CHANNEL_MAP["BANCARD_QR"]
        elif pos == "venta_debito":
            return PAYMENT_CHANNEL_MAP["BANCARD_DEBITO"]
        elif pos in ("venta_credito", "venta_credito_3cuotas", "venta_credito_12cuotas"):
            return PAYMENT_CHANNEL_MAP["BANCARD_CREDITO"]

    if "DINELCO" in fp:
        if "PIX" in fp:
            return PAYMENT_CHANNEL_MAP["DINELCO_PIX"]
        elif "QR" in fp:
            return PAYMENT_CHANNEL_MAP["DINELCO_QR"]
        elif "CREDITO" in fp:
            return PAYMENT_CHANNEL_MAP["DINELCO_CREDITO"]
        else:
            return PAYMENT_CHANNEL_MAP["DINELCO_DEBITO"]

    if "BANCARD" in fp:
        if "PIX" in fp:
            return PAYMENT_CHANNEL_MAP["BANCARD_PIX"]
        elif "QR" in fp:
            return PAYMENT_CHANNEL_MAP["BANCARD_QR"]
        elif "CREDITO" in fp:
            return PAYMENT_CHANNEL_MAP["BANCARD_CREDITO"]
        else:
            return PAYMENT_CHANNEL_MAP["BANCARD_DEBITO"]

    if "PIX" in fp:
        return PAYMENT_CHANNEL_MAP["PLUGPAY_PIX"]

    if "QR" in fp:
        return PAYMENT_CHANNEL_MAP["BANCARD_QR"]

    if "CREDITO" in fp:
        return PAYMENT_CHANNEL_MAP["BANCARD_CREDITO"]

    if "DEBITO" in fp or "TARJETA" in fp:
        return PAYMENT_CHANNEL_MAP["BANCARD_DEBITO"]

    if "TRANSFERENCIA" in fp or "TRANF" in fp or "SIPAP" in fp:
        return PAYMENT_CHANNEL_MAP["TRANSFERENCIA"]

    if "CHEQUE" in fp or "VALE" in fp:
        return PAYMENT_CHANNEL_MAP["CHEQUES"]

    return PAYMENT_CHANNEL_MAP["OTROS"]



async def list_registers(db: AsyncSession, company_id: str, branch_id: str | None = None) -> list[CashRegister]:
    query = select(CashRegister).where(CashRegister.activo == True, CashRegister.company_id == company_id)
    if branch_id:
        query = query.where(CashRegister.branch_id == branch_id)
    query = query.order_by(CashRegister.nombre)
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_register(db: AsyncSession, register_id: str, company_id: str) -> CashRegister | None:
    result = await db.execute(
        select(CashRegister).where(CashRegister.id == uuid.UUID(register_id), CashRegister.company_id == uuid.UUID(company_id))
    )
    return result.scalar_one_or_none()


async def create_register(db: AsyncSession, data: dict) -> CashRegister:
    register = CashRegister(**data)
    db.add(register)
    await db.flush()
    await db.refresh(register)
    return register


async def update_register(db: AsyncSession, register_id: str, company_id: str, data: dict) -> CashRegister | None:
    register = await get_register(db, register_id, company_id)
    if not register:
        return None
    for key, value in data.items():
        if value is not None:
            setattr(register, key, value)
    await db.flush()
    await db.refresh(register)
    return register


async def delete_register(db: AsyncSession, register_id: str, company_id: str) -> bool:
    register = await get_register(db, register_id, company_id)
    if not register:
        return False
    register.activo = False
    await db.flush()
    return True


async def _generate_auto_close_records(db: AsyncSession, sess: CashSession, ahora_utc: datetime) -> None:
    """Genera CashCount y CashHandoff automáticos para una sesión cerrada de oficio,
    calculando la reconciliación y dejando el reporte de cierre listo para reimpresión."""
    sess.monto_cierre = Decimal("0")
    recon = await get_session_reconciliation_data(db, sess.id)
    esp_total = Decimal(str(recon.get("esperado_total_gs", 0))) if recon else Decimal("0")
    dif_total = Decimal(str(recon.get("diferencia_consolidada_gs", -esp_total))) if recon else -esp_total

    reg_res = await db.execute(select(CashRegister).where(CashRegister.id == sess.register_id))
    reg = reg_res.scalar_one_or_none()

    count = CashCount(
        session_id=sess.id,
        monto_efectivo=Decimal("0"),
        monto_total=Decimal("0"),
        diferencia=dif_total,
        monto_efectivo_usd=Decimal("0"),
        monto_efectivo_brl=Decimal("0"),
        diferencia_usd=Decimal("0"),
        diferencia_brl=Decimal("0"),
        requiere_revision=True,
        observaciones="Cierre automático por cambio de jornada",
    )
    db.add(count)
    await db.flush()

    handoff = CashHandoff(
        company_id=reg.company_id if reg else None,
        session_id=sess.id,
        cash_count_id=count.id,
        entregado_por=sess.user_id,
        entregado_por_nombre=sess.cajero_nombre,
        monto_pyg=Decimal("0"),
        monto_usd=Decimal("0"),
        monto_brl=Decimal("0"),
        requiere_revision=True,
        estado="pendiente",
        observaciones="Cierre automático por cambio de jornada - Pendiente de rendición física en Tesorería",
    )
    db.add(handoff)
    await db.flush()


async def get_open_session(db: AsyncSession, register_id: str) -> CashSession | None:
    result = await db.execute(
        select(CashSession)
        .where(CashSession.register_id == uuid.UUID(register_id))
        .where(CashSession.estado == "abierta")
        .order_by(CashSession.fecha_apertura.desc())
        .limit(1)
    )
    sess = result.scalar_one_or_none()
    if not sess:
        return None
    # Blindaje contra turnos huérfanos de jornadas anteriores:
    # Si la sesión pertenece a un día calendario anterior en America/Asuncion, o lleva >16h abierta:
    ahora_utc = datetime.now(timezone.utc)
    apertura_utc = sess.fecha_apertura
    if apertura_utc.tzinfo is None:
        apertura_utc = apertura_utc.replace(tzinfo=timezone.utc)
    apertura_asuncion = apertura_utc.astimezone(TZ_ASUNCION)
    hoy_asuncion = datetime.now(TZ_ASUNCION).date()

    if apertura_asuncion.date() < hoy_asuncion or (ahora_utc - apertura_utc) > timedelta(hours=16):
        sales_cnt = (
            await db.execute(select(func.count(Sale.id)).where(Sale.session_id == sess.id))
        ).scalar() or 0
        if sales_cnt == 0:
            sess.estado = "sin_movimiento"
            sess.fecha_cierre = sess.fecha_apertura
            sess.observaciones = (sess.observaciones or "") + " [Cierre automático: turno anterior sin ventas]"
        else:
            sess.estado = "cerrada"
            sess.fecha_cierre = ahora_utc
            sess.observaciones = (sess.observaciones or "") + " [Cierre automático por cambio de jornada]"
            await _generate_auto_close_records(db, sess, ahora_utc)
        await db.commit()
        return None
    return sess


async def auto_close_stale_cash_sessions(db: AsyncSession) -> int:
    """Busca y cierra automáticamente todas las sesiones que hayan quedado abiertas
    de días anteriores (según America/Asuncion) o con más de 14 horas de antigüedad.
    Garantiza que ningún turno quede 'en el limbo' y todos aparezcan en el Historial de Cierres."""
    ahora_utc = datetime.now(timezone.utc)
    hoy_asuncion = ahora_utc.astimezone(TZ_ASUNCION).date()
    limite_antiguedad = ahora_utc - timedelta(hours=14)

    stale_res = await db.execute(
        select(CashSession)
        .where(CashSession.estado.in_(["abierta", "pausada"]))
    )
    stale_sessions = list(stale_res.scalars().all())
    cerradas_count = 0

    for sess in stale_sessions:
        ap_dt = sess.fecha_apertura
        if ap_dt.tzinfo is None:
            ap_dt = ap_dt.replace(tzinfo=timezone.utc)
        ap_local = ap_dt.astimezone(TZ_ASUNCION)

        # Si pertenece a un día anterior en Paraguay O tiene >14h abierta
        if ap_local.date() < hoy_asuncion or ap_dt < limite_antiguedad:
            sales_cnt = (
                await db.execute(select(func.count(Sale.id)).where(Sale.session_id == sess.id))
            ).scalar() or 0
            if sales_cnt == 0:
                sess.estado = "sin_movimiento"
                sess.fecha_cierre = sess.fecha_apertura
                sess.observaciones = (sess.observaciones or "") + " [Cierre automático: jornada anterior sin ventas]"
            else:
                sess.estado = "cerrada"
                sess.fecha_cierre = ahora_utc
                sess.observaciones = (sess.observaciones or "") + " [Cierre automático por cambio de jornada]"
                await _generate_auto_close_records(db, sess, ahora_utc)
            cerradas_count += 1
            logger.info(
                f"[AutoCloseScheduler] Sesión {sess.id} ({sess.cajero_nombre}) auto-cerrada a {sess.estado} "
                f"(ventas: {sales_cnt}, apertura: {ap_local.strftime('%Y-%m-%d %H:%M')})"
            )

    if cerradas_count > 0:
        await db.commit()
    return cerradas_count


async def list_sessions(
    db: AsyncSession,
    company_id: str,
    register_id: str | None = None,
    user_id: str | None = None,
    estado: str | None = None,
    fecha_desde: datetime | None = None,
    fecha_hasta: datetime | None = None,
    limit: int | None = None,
    offset: int = 0,
    incluir_sin_movimiento: bool = False,
) -> list[CashSession]:
    # Sin este join+filtro, cualquier usuario autenticado de CUALQUIER
    # empresa podia listar las sesiones de caja de todas las demas (nombre
    # de cajero, montos de apertura/cierre, estado) -- el unico filtro de
    # tenant en este endpoint faltaba por completo.
    query = select(CashSession).join(CashRegister, CashRegister.id == CashSession.register_id).where(
        CashRegister.company_id == uuid.UUID(company_id),
        CashSession.id.not_in(LEGACY_SESSION_IDS),
    )
    if register_id:
        query = query.where(CashSession.register_id == uuid.UUID(register_id))
    if user_id:
        query = query.where(CashSession.user_id == uuid.UUID(user_id))
    if estado:
        query = query.where(CashSession.estado == estado)
    elif not incluir_sin_movimiento:
        query = query.where(CashSession.estado != "sin_movimiento")
    if fecha_desde:
        query = query.where(CashSession.fecha_apertura >= fecha_desde)
    if fecha_hasta:
        query = query.where(CashSession.fecha_apertura <= end_of_day(fecha_hasta))
    query = query.order_by(CashSession.fecha_apertura.desc()).offset(offset)
    if limit is not None:
        query = query.limit(limit)
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_session_with_summary(db: AsyncSession, session_id: str) -> dict | None:
    result = await db.execute(
        select(CashSession).where(CashSession.id == uuid.UUID(session_id))
    )
    session_obj = result.scalar_one_or_none()
    if not session_obj:
        return None

    sales_result = await db.execute(
        select(
            func.count(Sale.id).label("total_ventas"),
            func.coalesce(func.sum(Sale.total), 0).label("total_cobrado"),
            func.coalesce(func.sum(Sale.monto_donacion), 0).label("total_donaciones"),
        ).where(
            Sale.session_id == session_obj.id,
            Sale.fecha >= session_obj.fecha_apertura,
            Sale.estado == "confirmado",
        )
    )
    row = sales_result.first()
    return {
        "session": session_obj,
        "total_ventas": row.total_ventas if row else 0,
        "total_cobrado": row.total_cobrado if row else 0,
        "total_donaciones": row.total_donaciones if row else 0,
    }


async def get_active_user_session(db: AsyncSession, user_id: str) -> dict | None:
    """Busca si el usuario tiene un turno activo ('abierta') o en relevo ('pausada').
    Permite Turno Nómada (retomar en otra caja) y Modelo A (reanudar tras almuerzo).
    """
    result = await db.execute(
        select(CashSession, CashRegister.nombre.label("register_nombre"), CashRegister.codigo.label("register_codigo"))
        .join(CashRegister, CashRegister.id == CashSession.register_id)
        .where(CashSession.user_id == uuid.UUID(user_id))
        .where(CashSession.estado.in_(["abierta", "pausada"]))
        .order_by(CashSession.fecha_apertura.desc())
        .limit(1)
    )
    row = result.first()
    if not row:
        return None

    session_obj = row[0]

    # Blindaje contra turnos huérfanos o de jornadas anteriores:
    # Si la sesión pertenece a un día calendario anterior en America/Asuncion, o lleva >16h abierta:
    ahora_utc = datetime.now(timezone.utc)
    apertura_utc = session_obj.fecha_apertura
    if apertura_utc.tzinfo is None:
        apertura_utc = apertura_utc.replace(tzinfo=timezone.utc)
    apertura_asuncion = apertura_utc.astimezone(TZ_ASUNCION)
    hoy_asuncion = datetime.now(TZ_ASUNCION).date()

    if apertura_asuncion.date() < hoy_asuncion or (ahora_utc - apertura_utc) > timedelta(hours=16):
        sales_cnt = (
            await db.execute(select(func.count(Sale.id)).where(Sale.session_id == session_obj.id))
        ).scalar() or 0
        if sales_cnt == 0:
            session_obj.estado = "sin_movimiento"
            session_obj.fecha_cierre = session_obj.fecha_apertura
            session_obj.observaciones = (session_obj.observaciones or "") + " [Cierre automático: turno anterior sin ventas]"
        else:
            session_obj.estado = "cerrada"
            session_obj.fecha_cierre = ahora_utc
            session_obj.observaciones = (session_obj.observaciones or "") + " [Cierre automático por cambio de jornada]"
            await _generate_auto_close_records(db, session_obj, ahora_utc)
        await db.commit()
        return None

    sales_res = await db.execute(
        select(
            func.count(Sale.id).label("total_ventas"),
            func.coalesce(func.sum(Sale.total), 0).label("total_cobrado"),
        ).where(
            Sale.session_id == session_obj.id,
            Sale.estado == "confirmado",
        )
    )
    sales_row = sales_res.first()

    return {
        "id": str(session_obj.id),
        "register_id": str(session_obj.register_id),
        "register_nombre": row.register_nombre,
        "register_codigo": row.register_codigo,
        "user_id": str(session_obj.user_id),
        "cajero_nombre": session_obj.cajero_nombre,
        "monto_apertura": float(session_obj.monto_apertura or 0),
        "monto_apertura_usd": float(session_obj.monto_apertura_usd or 0),
        "monto_apertura_brl": float(session_obj.monto_apertura_brl or 0),
        "fecha_apertura": session_obj.fecha_apertura.isoformat() if session_obj.fecha_apertura else None,
        "estado": session_obj.estado,
        "total_ventas": sales_row.total_ventas if sales_row else 0,
        "total_cobrado": float(sales_row.total_cobrado if sales_row else 0),
    }


async def pause_session(db: AsyncSession, session_id: str, motivo: str | None = None) -> CashSession | None:
    """Pausa el turno de la cajera (Modelo A: Relevo / Salida a Almuerzo con gaveta extraíble).
    La terminal física queda libre para que otra cajera abra su propio turno.
    """
    result = await db.execute(select(CashSession).where(CashSession.id == uuid.UUID(session_id)))
    session_obj = result.scalar_one_or_none()
    if not session_obj:
        return None
    session_obj.estado = "pausada"
    ts = datetime.now(timezone.utc).isoformat()
    nota = f"[{ts}] ⏸️ TURNO PAUSADO (Relevo / Almuerzo) — Motivo: {motivo or 'Salida a almuerzo / relevo de gaveta'}"
    session_obj.observaciones = f"{session_obj.observaciones}\n{nota}" if session_obj.observaciones else nota
    await db.commit()
    await db.refresh(session_obj)
    return session_obj


async def resume_session(
    db: AsyncSession,
    session_id: str,
    register_id: str | None = None,
    punto_emision: str | None = None,
) -> CashSession | None:
    """Reanuda el turno de la cajera en la terminal física actual (Turno Nómada o Reanudación de Almuerzo)."""
    result = await db.execute(select(CashSession).where(CashSession.id == uuid.UUID(session_id)))
    session_obj = result.scalar_one_or_none()
    if not session_obj:
        return None

    prev_reg = str(session_obj.register_id)
    if register_id and uuid.UUID(str(register_id)) != session_obj.register_id:
        session_obj.register_id = uuid.UUID(str(register_id))

    session_obj.estado = "abierta"
    hora_py = datetime.now(TZ_ASUNCION).strftime("%Y-%m-%d %H:%M:%S")
    nota = f"[{hora_py}] ▶️ TURNO REANUDADO / ACTIVO en Caja {register_id or prev_reg} (Punto {punto_emision or 'N/A'})"
    session_obj.observaciones = f"{session_obj.observaciones}\n{nota}" if session_obj.observaciones else nota
    await db.commit()
    await db.refresh(session_obj)
    return session_obj


async def open_session(db: AsyncSession, data: dict) -> CashSession:
    raw_reg = data.get("cash_register_id") or data.get("caja_id")
    register_id = uuid.UUID(str(raw_reg)) if raw_reg else None
    raw_user = data.get("user_id")
    user_id = uuid.UUID(str(raw_user)) if raw_user else None

    # 1. Si este MISMO usuario ya tiene un turno abierto o pausado, reanudarlo/actualizarlo
    if user_id:
        existing_user_session = await db.execute(
            select(CashSession)
            .where(CashSession.user_id == user_id)
            .where(CashSession.estado.in_(["abierta", "pausada"]))
            .order_by(CashSession.fecha_apertura.desc())
            .limit(1)
        )
        user_sess = existing_user_session.scalar_one_or_none()
        if user_sess:
            user_sess.estado = "abierta"
            if register_id and user_sess.register_id != register_id:
                hora_py = datetime.now(TZ_ASUNCION).strftime("%Y-%m-%d %H:%M:%S")
                nota = f"[{hora_py}] 🔄 Rotación nómada: operando en Caja {register_id}"
                user_sess.observaciones = f"{user_sess.observaciones}\n{nota}" if user_sess.observaciones else nota
                user_sess.register_id = register_id
            if data.get("cajero_nombre"):
                user_sess.cajero_nombre = data.get("cajero_nombre")
            if data.get("monto_apertura") is not None and float(data.get("monto_apertura") or 0) > 0 and float(user_sess.monto_apertura or 0) == 0:
                user_sess.monto_apertura = data.get("monto_apertura")
            await db.flush()
            await db.refresh(user_sess)
            return user_sess

        # 2. Si ya cerró su turno hoy, las sesiones cerradas NUNCA deben reabrirse automáticamente
        # para no destruir ni invalidar el arqueo físico de caja impreso por el cajero.

    # 3. Crear una sesión INDEPENDIENTE y limpia para este cajero (Cajeros Nómadas:
    # cada cajero tiene su propia sesión y gaveta en custodia, independientemente de la terminal física)
    user_res = await db.execute(select(User).where(User.id == user_id)) if user_id else None
    user_obj = user_res.scalar_one_or_none() if user_res else None
    user_rol = (user_obj.rol if user_obj else "").lower()
    cajero_nom = (data.get("cajero_nombre") or (user_obj.nombre if user_obj else "")).lower()
    is_supervisora = (
        user_rol in ["supervisor", "admin", "administrador"]
        or any(s in cajero_nom for s in ["supervisor", "zunilda", "maristela", "admin"])
    )

    # Consultar si la cajera tiene un fondo fijo registrado asignado
    cfa_res = await db.execute(
        select(CashierFundAssignment).where(
            CashierFundAssignment.user_id == user_id,
            CashierFundAssignment.estado == "activo",
        ).limit(1)
    ) if user_id else None
    cfa_obj = cfa_res.scalar_one_or_none() if cfa_res else None

    raw_pyg = data.get("monto_apertura")
    raw_brl = data.get("monto_apertura_brl")
    raw_usd = data.get("monto_apertura_usd", 0)

    if raw_pyg is not None:
        monto_pyg = Decimal(str(raw_pyg))
    elif is_supervisora:
        monto_pyg = Decimal("0")
    elif cfa_obj:
        monto_pyg = Decimal(str(cfa_obj.monto_pyg))
    else:
        monto_pyg = Decimal("500000")

    if raw_brl is not None:
        monto_brl = Decimal(str(raw_brl))
    elif is_supervisora:
        monto_brl = Decimal("0.00")
    elif cfa_obj:
        monto_brl = Decimal(str(cfa_obj.monto_brl))
    else:
        monto_brl = Decimal("300.00")

    session_obj = CashSession(
        register_id=register_id,
        user_id=user_id,
        cajero_nombre=data.get("cajero_nombre") or (user_obj.nombre if user_obj else "Cajero"),
        monto_apertura=monto_pyg,
        monto_apertura_usd=Decimal(str(raw_usd or 0)),
        monto_apertura_brl=monto_brl,
    )
    db.add(session_obj)
    await db.flush()
    await db.refresh(session_obj)
    return session_obj


async def get_effective_exchange_rates_for_session(db: AsyncSession, session_id: uuid.UUID, fecha_apertura: datetime) -> tuple[Decimal, Decimal]:
    """Retorna (tasa_brl, tasa_usd) para la sesión garantizando coherencia absoluta entre el cobro y el arqueo:
    1. Si hubo ventas en moneda extranjera en este turno, calcula la tasa efectiva ponderada
       real con la que ingresó el dinero a la gaveta (SUM(monto_pyg) / SUM(monto)).
    2. Si no hubo ventas en esa divisa en el turno, obtiene la cotización oficial vigente configurada
       por la administración del supermercado en companies.config['currencies'].
    3. Fallback secundario a exchange_rates (fecha de la sesión o anterior más cercana).
    4. Fallback final por defecto de mercado paraguayo (BRL 1.080, USD 5.725).
    """
    f_ref = fecha_apertura.date() if fecha_apertura else datetime.now(timezone.utc).date()

    # ── 1. Tasa efectiva real ponderada de ventas en la sesión ──
    # Si la cajera cobró en BRL o USD, el dinero físico en su gaveta entró exactamente a esa tasa.
    # Valuarlo a otra tasa generaría un sobrante o faltante ficticio e inexistente.
    tasa_brl_ventas: Decimal | None = None
    tasa_usd_ventas: Decimal | None = None

    if session_id:
        try:
            r_ventas = await db.execute(
                text("""
                    SELECT 
                        sp.moneda,
                        SUM(sp.monto_pyg) as sum_pyg,
                        SUM(sp.monto) as sum_divisa
                    FROM sale_payments sp
                    JOIN sales s ON s.id = sp.sale_id
                    WHERE s.session_id = :sid 
                      AND s.estado IN ('confirmado', 'completada', 'completado', 'pagado')
                      AND sp.forma_pago ILIKE '%EFECTIVO%' 
                      AND sp.moneda IN ('BRL', 'USD')
                      AND sp.monto > 0
                    GROUP BY sp.moneda
                """),
                {"sid": session_id}
            )
            for r_mon, s_pyg, s_div in r_ventas.fetchall():
                if s_div and Decimal(str(s_div)) > 0:
                    t_eff = Decimal(str(s_pyg)) / Decimal(str(s_div))
                    if r_mon == "BRL":
                        tasa_brl_ventas = Decimal(str(round(t_eff, 2)))
                    elif r_mon == "USD":
                        tasa_usd_ventas = Decimal(str(round(t_eff, 2)))
        except Exception as e:
            logger.warning("Error calculando tasa efectiva de ventas para sesión %s: %s", session_id, e)

    # ── 2. Cotización oficial configurada por la administración de la empresa (companies.config) ──
    tasa_brl_cfg: Decimal | None = None
    tasa_usd_cfg: Decimal | None = None
    try:
        comp_res = await db.execute(text("SELECT config FROM companies LIMIT 1"))
        comp_row = comp_res.first()
        if comp_row and comp_row[0]:
            cfg_currs = comp_row[0].get("currencies", {})
            if "BRL" in cfg_currs:
                b_val = cfg_currs["BRL"]
                t_b = (b_val.get("venta") or b_val.get("compra") or 0) if isinstance(b_val, dict) else b_val
                if t_b and Decimal(str(t_b)) > 0:
                    tasa_brl_cfg = Decimal(str(t_b))
            if "USD" in cfg_currs:
                u_val = cfg_currs["USD"]
                t_u = (u_val.get("venta") or u_val.get("compra") or 0) if isinstance(u_val, dict) else u_val
                if t_u and Decimal(str(t_u)) > 0:
                    tasa_usd_cfg = Decimal(str(t_u))
    except Exception as e:
        logger.warning("Error leyendo cotizaciones de companies.config: %s", e)

    # ── 3. Fallback a tabla exchange_rates (solo si no se definió en ventas ni en empresa) ──
    tasa_brl_er: Decimal | None = None
    tasa_usd_er: Decimal | None = None
    if tasa_brl_ventas is None and tasa_brl_cfg is None:
        er_b = await db.execute(
            text("""
                SELECT tasa_venta FROM exchange_rates
                WHERE moneda = 'BRL' AND fecha <= :f_ape
                ORDER BY fecha DESC, created_at DESC
                LIMIT 1
            """),
            {"f_ape": f_ref}
        )
        erb = er_b.first()
        if erb and erb[0]:
            tasa_brl_er = Decimal(str(erb[0]))

    if tasa_usd_ventas is None and tasa_usd_cfg is None:
        er_u = await db.execute(
            text("""
                SELECT tasa_venta FROM exchange_rates
                WHERE moneda = 'USD' AND fecha <= :f_ape
                ORDER BY fecha DESC, created_at DESC
                LIMIT 1
            """),
            {"f_ape": f_ref}
        )
        eru = er_u.first()
        if eru and eru[0]:
            tasa_usd_er = Decimal(str(eru[0]))

    # ── 4. Resolución final con prioridades estrictas ──
    # La cotización oficial fijada por la empresa en companies.config rige de forma soberana para el cierre
    tasa_brl = tasa_brl_cfg or tasa_brl_ventas or tasa_brl_er or Decimal("1080.00")
    tasa_usd = tasa_usd_cfg or tasa_usd_ventas or tasa_usd_er or Decimal("5725.00")

    return tasa_brl, tasa_usd


def _format_two_col(left: str, right: str, width: int = 42) -> str:
    space = width - len(left) - len(right)
    if space < 1:
        indent = " " * max(0, width - len(right))
        return f"{left}\n{indent}{right}"
    return left + (" " * space) + right


def generate_cierre_escpos(recon: dict) -> dict:
    """Genera texto formateado y comandos binarios ESC/POS para impresión térmica de arqueo conforme a la Lógica Inmutable de Arqueo."""
    W = 42
    lines = []
    
    # Header
    lines.append("=" * W)
    lines.append("EXTRA SUPERMERCADO MAYORISTA".center(W))
    lines.append("GRUPO SANTA TERESA E.A.S.".center(W))
    lines.append("RUC: 80150377-9".center(W))
    lines.append("TIMBRADO: 18545636".center(W))
    lines.append("=" * W)
    lines.append("CIERRE DE CAJA / ARQUEO".center(W))
    lines.append("-" * W)
    
    # Metadata
    lines.append(f"Cajero/a:   {recon['cajero_nombre']}")
    if len(recon.get("terminales_operadas", [])) > 1:
        pts = ", ".join(f"P.{t['punto']}" for t in recon["terminales_operadas"])
        lines.append(f"Cajas (Nómada): {pts}")
    else:
        lines.append(f"Caja:       {recon['register_nombre']}")
    lines.append(f"Turno ID:   {recon['session_id'][:8].upper()}")
    lines.append(f"Apertura:   {recon['fecha_apertura_str']}")
    lines.append(f"Cierre:     {recon['fecha_cierre_str']}")
    lines.append(f"Cotiz. BRL: 1 R$ = {recon['tasa_brl']:,.0f} Gs.")
    if recon.get('efectivo_usd', 0) > 0 or recon.get('contado_usd', 0) > 0 or recon.get('fondo_usd', 0) > 0:
        lines.append(f"Cotiz. USD: 1 U$ = {recon['tasa_usd']:,.0f} Gs.")
    lines.append("-" * W)
    
    # 1. Fondos de Apertura Certificados en Gaveta (Custodia Continua)
    lines.append("[1. FONDO DE APERTURA EN GAVETA (Custodia)]")
    lines.append(_format_two_col("  Fondo Inicial Gs.:", f"{recon['fondo_pyg']:,.0f} Gs.", W))
    lines.append(_format_two_col("  Fondo Inicial R$ (Vuelto):", f"R$ {recon['fondo_brl']:,.2f}", W))
    if recon.get('fondo_usd', 0) > 0:
        lines.append(_format_two_col("  Fondo Inicial US$:", f"US$ {recon['fondo_usd']:,.2f}", W))
    lines.append("  * Verificado y certificado por Supervisora.")
    lines.append("  * Permanece en gaveta, NO remitido a Tesorería.")
    lines.append("-" * W)

    # 2. Comprobantes de Pago No Efectivo (para cotejo físico individual)
    lines.append("[2. COMPROBANTES DE PAGO NO EFECTIVO]")
    medios_no_ef = [item for item in recon.get("medios_pago_detallados", []) if "EFECTIVO" not in item.get("clave", "")]
    tot_no_ef_gs = sum(item["monto_gs"] for item in medios_no_ef)
    if medios_no_ef:
        for item in medios_no_ef:
            cant = item.get("cantidad", 0)
            cant_str = f" ({cant})" if cant > 0 else ""
            lines.append(_format_two_col(f"  {item['label']}{cant_str}:", item['monto_formateado'], W))
        lines.append("-" * W)
        lines.append(_format_two_col("  Total Comprobantes:", f"{tot_no_ef_gs:,.0f} Gs.", W))
    else:
        lines.append("  (Sin comprobantes no efectivo)")
    # Adelantos de efectivo ("Cobrá tu salario"): no son ventas, pero su voucher es un comprobante y el efectivo que
    # entregaron baja la gaveta -- tienen que estar en el ticket, separados por tipo.
    if recon.get("adelantos_detalle"):
        lines.append("-" * W)
        lines.append("[2B. ADELANTOS DE EFECTIVO (Cobra tu salario)]")
        for d in recon["adelantos_detalle"]:
            lines.append(_format_two_col(f"  {d['label']} ({d['cantidad']}):", f"{d['monto_gs']:,.0f} Gs.", W))
        lines.append(_format_two_col("  Total entregado en efectivo:", f"{recon.get('adelantos_gs', 0):,.0f} Gs.", W))
        if recon.get("adelantos_cargo_cliente_gs", 0) > 0:
            lines.append(_format_two_col("  Comision al cliente (de Dinelco):", f"{recon['adelantos_cargo_cliente_gs']:,.0f} Gs.", W))
        if recon.get("adelantos_comision_gs", 0) > 0:
            lines.append(_format_two_col("  Comision a favor del comercio:", f"{recon['adelantos_comision_gs']:,.0f} Gs.", W))
        lines.append("-" * W)
    tot_dev_gs = recon.get("total_devoluciones_gs", 0)
    if tot_dev_gs > 0:
        lines.append(_format_two_col("  Ventas Brutas:", f"{recon.get('total_ventas_brutas_gs', recon['total_cobrado_gs']):,.0f} Gs.", W))
        lines.append(_format_two_col("  (-) Devoluciones / NC:", f"-{tot_dev_gs:,.0f} Gs.", W))
        lines.append(_format_two_col("TOTAL FACTURADO NETO:", f"{recon['total_cobrado_gs']:,.0f} Gs.", W))
    else:
        lines.append(_format_two_col("TOTAL FACTURADO (Tickets):", f"{recon['total_cobrado_gs']:,.0f} Gs.", W))
    lines.append("-" * W)

    # 3. Efectivo Esperado a Rendir a Tesorería (100% en Guaraníes)
    lines.append("[3. EFECTIVO ESPERADO A RENDIR]")
    if tot_dev_gs > 0:
        lines.append(_format_two_col("  Facturado Neto:", f"{recon['total_cobrado_gs']:,.0f} Gs.", W))
    else:
        lines.append(_format_two_col("  Total Facturado:", f"{recon['total_cobrado_gs']:,.0f} Gs.", W))
    lines.append(_format_two_col("  (-) Medios No Efectivo:", f"-{recon['total_no_efectivo_gs']:,.0f} Gs.", W))
    lines.append(_format_two_col("  (=) Efectivo Ventas:", f"{recon['ventas_ef_total_gs']:,.0f} Gs.", W))
    tot_drops = recon.get('total_drops_gs', 0)
    if tot_drops > 0:
        lines.append(_format_two_col("  (-) Retiros / Drops:", f"-{tot_drops:,.0f} Gs.", W))
    tot_adv = recon.get('adelantos_gs', 0)
    if tot_adv > 0:
        lines.append(_format_two_col(f"  (-) Adelantos ({recon.get('adelantos_cantidad', 0)}):", f"-{tot_adv:,.0f} Gs.", W))
    lines.append(_format_two_col("  >> Esperado a Rendir:", f"{recon['esperado_total_gs']:,.0f} Gs.", W))
    lines.append("-" * W)

    # 4. Arqueo Físico Rendido a Tesorería
    lines.append("[4. ARQUEO FÍSICO RENDIDO A TESORERÍA]")
    lines.append(_format_two_col("  Rendido Guaraníes:", f"{recon['contado_pyg']:,.0f} Gs.", W))
    if recon.get('contado_brl', 0) > 0:
        brl_fmt = f"{recon['contado_brl']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        lines.append(_format_two_col("  Rendido Reales:", f"R$ {brl_fmt}", W))
        lines.append(f"  ({recon['contado_brl_gs']:,.0f} Gs. equiv. a 1:{recon['tasa_brl']:,.0f})")
    if recon.get('contado_usd', 0) > 0:
        usd_fmt = f"{recon['contado_usd']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        lines.append(_format_two_col("  Rendido Dólares:", f"US$ {usd_fmt}", W))
        lines.append(f"  ({recon['contado_usd_gs']:,.0f} Gs. equiv. a 1:{recon['tasa_usd']:,.0f})")
    lines.append("-" * W)
    lines.append(_format_two_col("TOTAL RENDIDO A TESORERÍA:", f"{recon['contado_total_gs']:,.0f} Gs.", W))
    lines.append("=" * W)

    # 5. Conciliación y Dictamen
    dif_ef = float(recon.get('diferencia_consolidada_gs', 0.0))
    va = recon.get('vouchers_audit') or {}
    tiene_auditoria_vouchers = bool(va.get('auditado'))
    dif_vouch = float(va.get('diferencia_vouchers_gs', 0.0)) if tiene_auditoria_vouchers else float(recon.get('diferencia_vouchers_gs', 0.0))
    dif_global = float(recon.get('diferencia_global_turno_gs', dif_ef + dif_vouch))

    signo_ef = "+" if dif_ef > 0 else ""
    signo_v = "+" if dif_vouch > 0 else ""
    signo_g = "+" if dif_global > 0 else ""

    if tiene_auditoria_vouchers and abs(dif_vouch) > 0:
        lines.append(_format_two_col("  Dif. Efectivo Gaveta:", f"{signo_ef}{dif_ef:,.0f} Gs.", W))
        lines.append(_format_two_col("  Dif. Comprobantes:", f"{signo_v}{dif_vouch:,.0f} Gs.", W))
        lines.append("-" * W)
        lines.append(_format_two_col("DIFERENCIA NETA TURNO:", f"{signo_g}{dif_global:,.0f} Gs.", W))
        estado_cuadre = "CUADRADO" if abs(dif_global) < 30000 else ("SOBRANTE" if dif_global > 0 else "FALTANTE")
        lines.append(f"DICTAMEN AUDITORIA: {estado_cuadre}".center(W))
    else:
        lines.append(_format_two_col("DIFERENCIA CONSOLIDADA GS:", f"{signo_ef}{dif_ef:,.0f} Gs.", W))
        estado_cuadre = "CUADRADO" if abs(dif_ef) < 30000 else ("SOBRANTE" if dif_ef > 0 else "FALTANTE")
        lines.append(f"DICTAMEN AUDITORIA: {estado_cuadre}".center(W))
    lines.append("=" * W)

    # Detalle de composición de efectivo rendido
    lines.append("Composicion de Efectivo Rendido:")
    lines.append(f"  * Guaranies: {recon['contado_pyg']:,.0f} Gs.")
    if recon.get('contado_brl', 0) > 0:
        brl_fmt = f"{recon['contado_brl']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        lines.append(f"  * Reales:    R$ {brl_fmt} ({recon['contado_brl_gs']:,.0f} Gs.)")
    if recon.get('contado_usd', 0) > 0:
        usd_fmt = f"{recon['contado_usd']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        lines.append(f"  * Dolares:   US$ {usd_fmt} ({recon['contado_usd_gs']:,.0f} Gs.)")
    lines.append("-" * W)
    lines.append("")
    lines.append("")
    lines.append("Firma Cajero/a:   ________________________")
    lines.append("")
    lines.append("Firma Supervisora: _______________________")
    lines.append("")
    lines.append("")
    
    ticket_text = "\n".join(lines)
    
    # Binario ESC/POS
    ESC = b"\x1b"
    GS = b"\x1d"
    escpos_bytes = bytearray()
    escpos_bytes.extend(ESC + b"@")  # Init
    escpos_bytes.extend(ESC + b"t\x00")  # Code table PC437
    
    for l in lines:
        if "=" in l or "EXTRA SUPERMERCADO" in l or "DIFERENCIA" in l or "TOTAL" in l or "DICTAMEN" in l or "FONDOS" in l or "ARQUEO" in l or "ESPERADO" in l:
            escpos_bytes.extend(ESC + b"E\x01")  # Bold on
            escpos_bytes.extend(l.encode("latin1", errors="replace") + b"\n")
            escpos_bytes.extend(ESC + b"E\x00")  # Bold off
        else:
            escpos_bytes.extend(l.encode("latin1", errors="replace") + b"\n")
            
    escpos_bytes.extend(b"\n\n\n\n")
    escpos_bytes.extend(GS + b"V\x01")  # Partial cut
    
    b64 = base64.b64encode(escpos_bytes).decode("ascii")
    return {
        "ticket_text": ticket_text,
        "ticket_escpos_b64": b64,
    }


async def get_session_reconciliation_data(db: AsyncSession, session_id: str | uuid.UUID) -> dict | None:
    """Calcula la conciliación y arqueo unificado en Guaraníes para una sesión de caja."""
    s_uuid = uuid.UUID(str(session_id))
    result = await db.execute(select(CashSession).where(CashSession.id == s_uuid))
    session_obj = result.scalar_one_or_none()
    if not session_obj:
        return None

    # Datos de caja
    reg_result = await db.execute(select(CashRegister).where(CashRegister.id == session_obj.register_id))
    register_obj = reg_result.scalar_one_or_none()

    # Arqueo existente
    count_result = await db.execute(
        select(CashCount).where(CashCount.session_id == session_obj.id).order_by(CashCount.created_at.desc()).limit(1)
    )
    count_obj = count_result.scalar_one_or_none()

    # Tasas efectivas
    tasa_brl, tasa_usd = await get_effective_exchange_rates_for_session(db, session_obj.id, session_obj.fecha_apertura)

    # Ventas totales y IDs
    sales_res = await db.execute(
        select(Sale.id, Sale.total, Sale.created_at)
        .where(
            Sale.session_id == session_obj.id,
            Sale.estado.in_(["confirmado", "completada", "completado", "pagado", "devuelto"]),
        )
    )
    sales_rows = sales_res.all()
    sale_ids = [r[0] for r in sales_rows]
    total_cobrado_gs = sum(Decimal(str(r[1] or 0)) for r in sales_rows)
    total_ventas_count = len(sales_rows)

    sales_map = {r[0]: Decimal(str(r[1] or 0)) for r in sales_rows}
    # Formas de pago y transacciones vinculadas
    if sale_ids:
        payments_res = await db.execute(
            select(SalePayment)
            .where(SalePayment.sale_id.in_(sale_ids))
            .order_by(SalePayment.fecha.asc())
        )
        payments_rows = list(payments_res.scalars().all())
        sale_payments_map: dict[uuid.UUID, list] = {}
        for p in payments_rows:
            sale_payments_map.setdefault(p.sale_id, []).append(p)

        pos_res = await db.execute(
            select(PosTerminalTransaction).where(PosTerminalTransaction.sale_id.in_(sale_ids), PosTerminalTransaction.exitosa == True)
        )
        pos_rows = list(pos_res.scalars().all())
        pos_by_id = {r.id: r for r in pos_rows}
        pos_by_sale: dict[uuid.UUID, list] = {}
        for r in pos_rows:
            pos_by_sale.setdefault(r.sale_id, []).append(r)
        pos_map = {r.sale_id: r for r in pos_rows}

        try:
            plug_res = await db.execute(
                select(PlugpayTransaction).where(PlugpayTransaction.sale_id.in_(sale_ids), PlugpayTransaction.exitosa == True)
            )
            plug_map = {r.sale_id: r for r in plug_res.scalars().all()}

            # Buscar transacciones PlugPay no vinculadas dentro de la ventana de tiempo de la sesión
            if session_obj and session_obj.fecha_apertura:
                dt_start = session_obj.fecha_apertura - timedelta(minutes=15)
                dt_end = (session_obj.fecha_cierre or datetime.now(timezone.utc)) + timedelta(minutes=15)
                unlinked_plug_res = await db.execute(
                    select(PlugpayTransaction).where(
                        PlugpayTransaction.exitosa == True,
                        PlugpayTransaction.created_at >= dt_start,
                        PlugpayTransaction.created_at <= dt_end,
                    ).order_by(PlugpayTransaction.created_at.asc())
                )
                unlinked_plugs = list(unlinked_plug_res.scalars().all())

                used_plug_ids = set(p.id for p in plug_map.values())
                for sid_item, stot_item, s_fecha in sales_rows:
                    if sid_item in plug_map:
                        continue
                    s_pays = [p for p in payments_rows if p.sale_id == sid_item and (p.forma_pago or "").upper() in ("QR", "PIX", "PLUGPAY_PIX", "PLUGPAY", "PLUG")]
                    for sp in s_pays:
                        sp_monto = Decimal(str(sp.monto or 0))
                        if s_fecha and s_fecha.tzinfo is None:
                            s_fecha = s_fecha.replace(tzinfo=timezone.utc)

                        best_plug = None
                        best_plug_diff = None
                        for pl in unlinked_plugs:
                            if pl.id in used_plug_ids:
                                continue
                            pl_monto = Decimal(str(pl.monto_origen or 0))
                            if abs(pl_monto - sp_monto) < Decimal("1.00"):
                                pl_fecha = pl.created_at
                                if pl_fecha and pl_fecha.tzinfo is None:
                                    pl_fecha = pl_fecha.replace(tzinfo=timezone.utc)
                                diff = abs((s_fecha - pl_fecha).total_seconds()) if s_fecha and pl_fecha else 9999
                                if diff <= 300 and (best_plug_diff is None or diff < best_plug_diff):
                                    best_plug_diff = diff
                                    best_plug = pl

                        if best_plug:
                            plug_map[sid_item] = best_plug
                            used_plug_ids.add(best_plug.id)
                            if best_plug.sale_id is None:
                                best_plug.sale_id = sid_item
        except Exception:
            plug_map = {}
    else:
        payments_rows = []
        sale_payments_map = {}
        pos_rows = []
        pos_by_id = {}
        pos_by_sale = {}
        pos_map = {}
        plug_map = {}

    # Acumuladores de canales desglosados
    channels_accum = {
        ckey: {
            "clave": ckey,
            "label": clabel,
            "tipo": ctipo,
            "icon": cicon,
            "cantidad": 0,
            "monto_orig": Decimal("0"),
            "monto_gs": Decimal("0"),
            "moneda": "PYG" if "PYG" in ckey else ("BRL" if "BRL" in ckey else ("USD" if "USD" in ckey else "PYG")),
        }
        for ckey, clabel, ctipo, cicon in PAYMENT_CHANNEL_DEFINITIONS
    }

    efectivo_pyg = Decimal("0")
    efectivo_brl = Decimal("0")
    efectivo_usd = Decimal("0")

    # Mapeo no colisionable de pagos a su transaccion POS correspondiente
    payment_to_pos: dict[uuid.UUID, PosTerminalTransaction] = {}
    used_pos_ids: set[uuid.UUID] = set()
    for p in payments_rows:
        pos_found = None
        if p.terminal_transaction_id and p.terminal_transaction_id in pos_by_id:
            pos_found = pos_by_id[p.terminal_transaction_id]
            used_pos_ids.add(pos_found.id)
        elif p.sale_id in pos_by_sale:
            candidates = [r for r in pos_by_sale[p.sale_id] if r.id not in used_pos_ids]
            m_p = Decimal(str(p.monto or 0))
            matched = next((r for r in candidates if abs(Decimal(str(r.monto or 0)) - m_p) < Decimal("1.00")), None)
            if matched:
                pos_found = matched
                used_pos_ids.add(pos_found.id)
            elif candidates:
                pos_found = candidates[0]
                used_pos_ids.add(pos_found.id)
        if pos_found:
            payment_to_pos[p.id] = pos_found

    for p in payments_rows:
        pos = payment_to_pos.get(p.id) or pos_map.get(p.sale_id)
        plug = plug_map.get(p.sale_id)
        pos_op = pos.tipo_operacion if pos else None
        pos_nombre = pos.nombre_tarjeta if pos else None
        plug_op = plug.tipo_operacion if plug else None

        ckey, clabel, ctipo, cicon = classify_payment_channel(p.forma_pago, p.moneda, pos_op, pos_nombre, plug_op, _prov_vigente(getattr(p, "proveedor", None), getattr(p, "fecha", None)))
        m_dec = Decimal(str(p.monto or 0))
        mon = (p.moneda or "PYG").upper()

        if ckey == "EFECTIVO_PYG":
            efectivo_pyg += m_dec
        elif ckey == "EFECTIVO_BRL":
            efectivo_brl += m_dec
        elif ckey == "EFECTIVO_USD":
            efectivo_usd += m_dec

        if mon == "PYG":
            m_gs = m_dec
        else:
            s_tot_gs = sales_map.get(p.sale_id, Decimal("0"))
            sibling_pays = sale_payments_map.get(p.sale_id, [])
            sibling_pyg = sum(Decimal(str(sp.monto or 0)) for sp in sibling_pays if (sp.moneda or "PYG").upper() == "PYG")
            sibling_divisas = [sp for sp in sibling_pays if (sp.moneda or "PYG").upper() != "PYG"]
            if s_tot_gs > 0 and len(sibling_divisas) == 1:
                m_gs = max(Decimal("0"), s_tot_gs - sibling_pyg)
            else:
                m_gs = m_dec * tasa_brl if mon == "BRL" else (m_dec * tasa_usd if mon == "USD" else m_dec)

        if ckey not in channels_accum:
            channels_accum[ckey] = {
                "clave": ckey,
                "label": clabel,
                "tipo": ctipo,
                "icon": cicon,
                "cantidad": 0,
                "monto_orig": Decimal("0"),
                "monto_gs": Decimal("0"),
                "moneda": mon,
            }

        channels_accum[ckey]["cantidad"] += 1
        channels_accum[ckey]["monto_orig"] += m_dec
        channels_accum[ckey]["monto_gs"] += m_gs

    # ── Devoluciones aprobadas de las ventas de la sesión ──
    returns_rows = []
    if sale_ids:
        ret_res = await db.execute(
            select(Return, NotaCreditoDebito.numero)
            .outerjoin(NotaCreditoDebito, Return.nota_credito_id == NotaCreditoDebito.id)
            .where(
                Return.sale_id.in_(sale_ids),
                Return.estado.in_(["aprobado", "aprobada", "Aprobado", "APROBADO"]),
            )
            .order_by(Return.fecha.asc())
        )
        returns_rows = ret_res.all()

    # Mapear pagos de cada venta para asociar a qué canal imputar cada devolución
    sale_to_channels: dict[uuid.UUID, list] = {}
    for p in payments_rows:
        pos = payment_to_pos.get(p.id) or pos_map.get(p.sale_id)
        plug = plug_map.get(p.sale_id)
        pos_op = pos.tipo_operacion if pos else None
        pos_nom = pos.nombre_tarjeta if pos else None
        plug_op = plug.tipo_operacion if plug else None
        ckey, _, _, _ = classify_payment_channel(p.forma_pago, p.moneda, pos_op, pos_nom, plug_op, _prov_vigente(getattr(p, "proveedor", None), getattr(p, "fecha", None)))
        if p.sale_id not in sale_to_channels:
            sale_to_channels[p.sale_id] = []
        sale_to_channels[p.sale_id].append(ckey)

    total_devoluciones_gs = Decimal("0")
    devoluciones_list = []
    for ret_obj, nc_num in returns_rows:
        r_tot = Decimal(str(ret_obj.total or 0))
        total_devoluciones_gs += r_tot
        devoluciones_list.append({
            "id": str(ret_obj.id),
            "numero": ret_obj.numero,
            "sale_id": str(ret_obj.sale_id),
            "nota_credito_numero": nc_num or "S/N",
            "motivo": ret_obj.motivo,
            "monto_gs": float(r_tot),
            "fecha": _to_asuncion_tz(ret_obj.fecha).strftime("%d/%m/%Y %H:%M") if ret_obj.fecha else None,
        })
        # Determinar canal a descontar
        cand_channels = sale_to_channels.get(ret_obj.sale_id, [])
        target_ch = None
        for ch in cand_channels:
            if "EFECTIVO" not in ch:
                target_ch = ch
                break
        if not target_ch and cand_channels:
            target_ch = cand_channels[0]
        if not target_ch:
            target_ch = "EXTRA_CLUB" if "extra" in (ret_obj.motivo or "").lower() else "EFECTIVO_PYG"

        if target_ch in channels_accum:
            channels_accum[target_ch]["monto_gs"] -= r_tot
            channels_accum[target_ch]["monto_orig"] -= r_tot
            if target_ch == "EFECTIVO_PYG":
                efectivo_pyg = max(Decimal("0"), efectivo_pyg - r_tot)
        else:
            inst_info = CHANNEL_TO_INSTRUMENT_TYPE.get(target_ch, ("DOCUMENTOS_VALOR", "Documentos de Pago", "file-check", 5))
            channels_accum[target_ch] = {
                "clave": target_ch,
                "label": target_ch.replace("_", " ").title(),
                "tipo": inst_info[0].lower(),
                "icon": inst_info[2],
                "cantidad": 1,
                "monto_orig": -r_tot,
                "monto_gs": -r_tot,
                "moneda": "PYG",
            }

    total_ventas_brutas_gs = total_cobrado_gs
    total_ventas_netas_gs = max(Decimal("0"), total_ventas_brutas_gs - total_devoluciones_gs)
    total_cobrado_gs = total_ventas_netas_gs

    # Desglose detallado: SOLO canales con movimientos ("Si no hay movimientos en los medios de pago, no se listan y punto")
    desglose_detallado = []
    for ckey, clabel, ctipo, cicon in PAYMENT_CHANNEL_DEFINITIONS:
        data = channels_accum.get(ckey)
        if not data or (data["cantidad"] == 0 and data["monto_gs"] == 0):
            continue

        gs_str = f"{data['monto_gs']:,.0f}".replace(",", ".") + " Gs."
        if ckey == "EFECTIVO_PYG":
            fmt = gs_str
        elif ckey == "EFECTIVO_BRL":
            orig_str = f"{data['monto_orig']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            fmt = f"R$ {orig_str} ({gs_str})"
        elif ckey == "EFECTIVO_USD":
            orig_str = f"{data['monto_orig']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            fmt = f"US$ {orig_str} ({gs_str})"
        else:
            fmt = gs_str

        desglose_detallado.append({
            "clave": ckey,
            "label": clabel,
            "tipo": ctipo,
            "icon": cicon,
            "cantidad": data["cantidad"],
            "monto_orig": float(data["monto_orig"]),
            "monto_gs": float(data["monto_gs"]),
            "monto_formateado": fmt,
            "moneda": data["moneda"],
        })

    # Drops confirmados
    drops_res = await db.execute(
        select(CashDropRequest).where(CashDropRequest.session_id == session_obj.id)
    )
    drops = list(drops_res.scalars().all())
    d_pyg = sum(Decimal(str(d.monto_confirmado_pyg or d.monto_pyg or 0)) for d in drops if d.estado == "confirmado")
    d_brl = sum(Decimal(str(d.monto_confirmado_brl or d.monto_brl or 0)) for d in drops if d.estado == "confirmado")
    d_usd = sum(Decimal(str(d.monto_confirmado_usd or d.monto_usd or 0)) for d in drops if d.estado == "confirmado")
    total_drops_gs = d_pyg + (d_brl * tasa_brl) + (d_usd * tasa_usd)

    # Adelantos de efectivo contra tarjeta ("Cobrá tu salario"): plata que salió de la gaveta hacia el cliente,
    # respaldada por un voucher que la procesadora le acredita al comercio. Bajan el efectivo esperado.
    adv_res = await db.execute(select(CashAdvance).where(CashAdvance.session_id == session_obj.id, CashAdvance.estado == "aprobado"))
    adelantos = list(adv_res.scalars().all())
    adelantos_gs = sum((Decimal(str(a.monto or 0)) for a in adelantos), Decimal("0"))
    adelantos_comision_gs = sum((Decimal(str(a.comision_gs or 0)) for a in adelantos if a.comision_activa), Decimal("0"))
    adelantos_cargo_cliente_gs = sum((Decimal(str(a.cargo_cliente_gs or 0)) for a in adelantos), Decimal("0"))
    # Desglose por tipo (Adelanto Dinelco = opcion 2, Red de Pagos = opcion 1) para el ticket, los PDF y los reportes.
    adelantos_detalle = []
    for _op, _label in ((2, "Adelanto Dinelco"), (1, "Adelanto Red de Pagos")):
        _g = [a for a in adelantos if a.opcion == _op]
        if _g:
            adelantos_detalle.append({
                "opcion": _op, "label": _label, "cantidad": len(_g),
                "monto_gs": float(sum((Decimal(str(a.monto or 0)) for a in _g), Decimal("0"))),
                "cargo_cliente_gs": float(sum((Decimal(str(a.cargo_cliente_gs or 0)) for a in _g), Decimal("0"))),
                "comision_gs": float(sum((Decimal(str(a.comision_gs or 0)) for a in _g if a.comision_activa), Decimal("0"))),
            })

    # Reclasificaciones de pagos en Tesorería (ej: venta registrada en POS como Efectivo pero entregada como comprobante SIPAP/Tarjeta, o corregida entre medios no efectivo)
    adj_res = await db.execute(
        select(CashSessionPaymentAdjustment).where(CashSessionPaymentAdjustment.session_id == session_obj.id)
    )
    adjustments_list = list(adj_res.scalars().all())
    total_ajustes_efectivo_a_no_efectivo = sum(
        Decimal(str(a.monto_gs or 0)) for a in adjustments_list if (a.origen_forma_pago or "EFECTIVO").upper() in ["EFECTIVO", "EFECTIVO_PYG"]
    )
    total_ajustes_reclasificados_gs = sum(
        Decimal(str(a.monto_gs or 0)) for a in adjustments_list
    )

    if adjustments_list:
        desglose_by_key = {d["clave"]: d for d in desglose_detallado}
        for a in adjustments_list:
            d_key = a.destino_canal_key
            d_label = a.destino_canal_label
            m_gs_adj = Decimal(str(a.monto_gs or 0))
            o_key = (a.origen_forma_pago or "EFECTIVO").upper()

            # 1. Sumar al canal destino
            if d_key in ["EFECTIVO", "EFECTIVO_PYG"]:
                if "EFECTIVO_PYG" in desglose_by_key:
                    desglose_by_key["EFECTIVO_PYG"]["cantidad"] += 1
                    desglose_by_key["EFECTIVO_PYG"]["monto_gs"] += float(m_gs_adj)
                    desglose_by_key["EFECTIVO_PYG"]["monto_orig"] += float(m_gs_adj)
                    desglose_by_key["EFECTIVO_PYG"]["monto_formateado"] = f"{desglose_by_key['EFECTIVO_PYG']['monto_gs']:,.0f}".replace(",", ".") + " Gs."
                else:
                    item_adj = {
                        "clave": "EFECTIVO_PYG",
                        "label": "Efectivo Gs.",
                        "tipo": "efectivo",
                        "icon": "banknote",
                        "cantidad": 1,
                        "monto_orig": float(m_gs_adj),
                        "monto_gs": float(m_gs_adj),
                        "monto_formateado": f"{float(m_gs_adj):,.0f}".replace(",", ".") + " Gs.",
                        "moneda": "PYG",
                    }
                    desglose_detallado.append(item_adj)
                    desglose_by_key["EFECTIVO_PYG"] = item_adj
                efectivo_pyg += m_gs_adj
            elif d_key in desglose_by_key:
                desglose_by_key[d_key]["cantidad"] += 1
                desglose_by_key[d_key]["monto_gs"] += float(m_gs_adj)
                desglose_by_key[d_key]["monto_orig"] += float(m_gs_adj)
                desglose_by_key[d_key]["monto_formateado"] = f"{desglose_by_key[d_key]['monto_gs']:,.0f}".replace(",", ".") + " Gs."
            else:
                inst_info = CHANNEL_TO_INSTRUMENT_TYPE.get(d_key, ("DOCUMENTOS_VALOR", "Documentos de Pago", "file-check", 5))
                item_adj = {
                    "clave": d_key,
                    "label": d_label,
                    "tipo": inst_info[0].lower(),
                    "icon": inst_info[2],
                    "cantidad": 1,
                    "monto_orig": float(m_gs_adj),
                    "monto_gs": float(m_gs_adj),
                    "monto_formateado": f"{float(m_gs_adj):,.0f}".replace(",", ".") + " Gs.",
                    "moneda": "PYG",
                }
                desglose_detallado.append(item_adj)
                desglose_by_key[d_key] = item_adj

            # 2. Descontar del canal origen
            if o_key in ["EFECTIVO", "EFECTIVO_PYG"]:
                if "EFECTIVO_PYG" in desglose_by_key:
                    desglose_by_key["EFECTIVO_PYG"]["monto_gs"] = max(0.0, desglose_by_key["EFECTIVO_PYG"]["monto_gs"] - float(m_gs_adj))
                    desglose_by_key["EFECTIVO_PYG"]["monto_orig"] = desglose_by_key["EFECTIVO_PYG"]["monto_gs"]
                    desglose_by_key["EFECTIVO_PYG"]["monto_formateado"] = f"{desglose_by_key['EFECTIVO_PYG']['monto_gs']:,.0f}".replace(",", ".") + " Gs."
                efectivo_pyg = max(Decimal("0"), efectivo_pyg - m_gs_adj)
            else:
                # Buscar origen en desglose_by_key (coincidencia exacta o por alias)
                matched_o = None
                if o_key in desglose_by_key:
                    matched_o = o_key
                else:
                    for k in desglose_by_key:
                        if ("DINELCO" in o_key and "DINELCO" in k) or \
                           ("BANCARD" in o_key and "BANCARD" in k) or \
                           ("DEBITO" in o_key and "DEBITO" in k) or \
                           ("CREDITO" in o_key and "CREDITO" in k) or \
                           ("TARJETA" in o_key and ("DEBITO" in k or "CREDITO" in k)) or \
                           ("QR" in o_key and "QR" in k) or \
                           ("PIX" in o_key and "PIX" in k) or \
                           ("EXTRA_CLUB" in o_key and "EXTRA_CLUB" in k):
                            matched_o = k
                            break
                if matched_o and matched_o in desglose_by_key:
                    desglose_by_key[matched_o]["monto_gs"] = max(0.0, desglose_by_key[matched_o]["monto_gs"] - float(m_gs_adj))
                    desglose_by_key[matched_o]["monto_orig"] = max(0.0, desglose_by_key[matched_o]["monto_orig"] - float(m_gs_adj))
                    desglose_by_key[matched_o]["cantidad"] = max(0, desglose_by_key[matched_o]["cantidad"] - 1)
                    desglose_by_key[matched_o]["monto_formateado"] = f"{desglose_by_key[matched_o]['monto_gs']:,.0f}".replace(",", ".") + " Gs."

    # Total recaudado por medios no efectivo desglosados (Tarjetas Débito/Crédito, QR, PIX, etc.)
    total_no_efectivo_gs = sum(
        Decimal(str(d["monto_gs"]))
        for d in desglose_detallado
        if "EFECTIVO" not in d["clave"]
    )
    ventas_ef_total_gs = max(Decimal("0"), total_cobrado_gs - total_no_efectivo_gs)

    # Fondos iniciales (Regla inmutable: cajera no supervisora siempre abre con Gs. 500.000 y R$ 300; supervisoras abren sin inicial)
    user_res = await db.execute(select(User).where(User.id == session_obj.user_id)) if session_obj.user_id else None
    user_obj = user_res.scalar_one_or_none() if user_res else None
    user_rol = (user_obj.rol if user_obj else "").lower()
    cajero_nom = (session_obj.cajero_nombre or "").lower()
    is_supervisora = (
        user_rol in ["supervisor", "admin", "administrador"]
        or any(s in cajero_nom for s in ["supervisor", "zunilda", "maristela", "admin"])
    )

    fondo_pyg = Decimal(str(session_obj.monto_apertura or 0))
    fondo_brl = Decimal(str(session_obj.monto_apertura_brl or 0))
    fondo_usd = Decimal(str(session_obj.monto_apertura_usd or 0))

    if fondo_pyg <= 0 and fondo_brl <= 0:
        if not is_supervisora:
            fondo_pyg = Decimal("500000")
            fondo_brl = Decimal("300.00")

    fondo_brl_gs = fondo_brl * tasa_brl
    fondo_usd_gs = fondo_usd * tasa_usd
    fondo_total_gs = fondo_pyg + fondo_brl_gs + fondo_usd_gs

    # NUEVA REGLA INMUTABLE: El fondo inicial NO es dinero que llega a Tesorería.
    # Se certifica su existencia en gaveta por Supervisora y queda en custodia permanente
    # de la cajera para su siguiente turno.
    # REGLA INMUTABLE: El supermercado vende 100% en Guaraníes (PYG).
    # Las divisas (R$, US$) son exclusivamente medios de pago, no ventas en moneda extranjera.
    # El monto esperado a rendir a Tesorería en Guaraníes es estrictamente:
    # Total Facturado en Ventas - Ventas Cobradas en Medios No Efectivo - Retiros/Drops
    esperado_total_gs = max(Decimal("0"), ventas_ef_total_gs - total_drops_gs) - adelantos_gs
    esp_pyg = max(Decimal("0"), Decimal(str(efectivo_pyg)) - d_pyg) - adelantos_gs
    esp_brl = max(Decimal("0"), Decimal(str(efectivo_brl)) - d_brl)
    esp_usd = max(Decimal("0"), Decimal(str(efectivo_usd)) - d_usd)

    # Arqueo contado: Si Tesorería ya realizó el recuento físico y lo confirmó en Bóveda,
    # se priorizan dichos montos formalmente verificados.
    res_h_conf = await db.execute(
        select(CashHandoff).where(
            CashHandoff.session_id == session_obj.id,
            CashHandoff.estado == "confirmado",
            CashHandoff.monto_confirmado_pyg.isnot(None),
        ).order_by(CashHandoff.created_at.desc()).limit(1)
    )
    h_confirmed = res_h_conf.scalar_one_or_none()

    if h_confirmed:
        contado_pyg = Decimal(str(h_confirmed.monto_confirmado_pyg or 0))
        contado_brl = Decimal(str(h_confirmed.monto_confirmado_brl or 0))
        contado_usd = Decimal(str(h_confirmed.monto_confirmado_usd or 0))
        raw_contado_pyg = contado_pyg
        raw_contado_brl = contado_brl
        raw_contado_usd = contado_usd
        fondo_pyg_en_conteo = False
        fondo_brl_en_conteo = False
    elif count_obj:
        raw_contado_pyg = Decimal(str(count_obj.monto_efectivo if count_obj.monto_efectivo is not None else (session_obj.monto_cierre or 0)))
        raw_contado_brl = Decimal(str(count_obj.monto_efectivo_brl or 0))
        raw_contado_usd = Decimal(str(count_obj.monto_efectivo_usd or 0))

        # Si la cajera contó todo el dinero en gaveta (incluyendo el fondo inicial),
        # el monto neto rendido a Tesorería es descontando el fondo que queda en custodia en gaveta.
        if fondo_pyg > 0 and raw_contado_pyg >= (esp_pyg + (fondo_pyg * Decimal("0.6"))):
            contado_pyg = raw_contado_pyg - fondo_pyg
            fondo_pyg_en_conteo = True
        else:
            contado_pyg = raw_contado_pyg
            fondo_pyg_en_conteo = False

        if fondo_brl > 0 and raw_contado_brl >= (esp_brl + (fondo_brl * Decimal("0.6"))):
            contado_brl = raw_contado_brl - fondo_brl
            fondo_brl_en_conteo = True
        else:
            contado_brl = raw_contado_brl
            fondo_brl_en_conteo = False

        contado_usd = raw_contado_usd
    else:
        raw_contado_pyg = Decimal(str(session_obj.monto_cierre or 0))
        raw_contado_brl = Decimal("0")
        raw_contado_usd = Decimal("0")
        contado_pyg = raw_contado_pyg
        contado_brl = Decimal("0")
        contado_usd = Decimal("0")
        fondo_pyg_en_conteo = False
        fondo_brl_en_conteo = False

    contado_brl_gs = contado_brl * tasa_brl
    contado_usd_gs = contado_usd * tasa_usd
    contado_total_gs = contado_pyg + contado_brl_gs + contado_usd_gs

    # Diferencias por moneda y consolidada
    diferencia_pyg = contado_pyg - esp_pyg
    diferencia_brl = contado_brl - esp_brl
    diferencia_usd = contado_usd - esp_usd
    diferencia_consolidada_gs = contado_total_gs - esperado_total_gs

    ap_loc = _to_asuncion_tz(session_obj.fecha_apertura)
    ci_loc = _to_asuncion_tz(session_obj.fecha_cierre)
    fecha_ap_str = ap_loc.strftime("%d/%m/%Y %H:%M") if ap_loc else "-"
    fecha_ci_str = ci_loc.strftime("%d/%m/%Y %H:%M") if ci_loc else "EN CURSO"

    # Terminales / Puntos de emisión operados en esta sesión nómada
    sales_num_res = await db.execute(
        select(Sale.numero, Sale.total)
        .where(
            Sale.session_id == session_obj.id,
            Sale.estado.in_(["confirmado", "completada", "completado", "pagado"]),
            Sale.numero.isnot(None),
        )
    )
    terms_map: dict[str, dict] = {}
    for num, tot in sales_num_res.all():
        if num and "-" in num:
            parts = num.split("-")
            pto = parts[1] if len(parts) >= 2 else "001"
            if pto not in terms_map:
                terms_map[pto] = {"punto": pto, "tickets": 0, "total": 0.0}
            terms_map[pto]["tickets"] += 1
            terms_map[pto]["total"] += float(tot or 0)
    terminales_operadas = sorted(terms_map.values(), key=lambda x: x["tickets"], reverse=True)

    recon_data = {
        "session_id": str(session_obj.id),
        "register_id": str(session_obj.register_id),
        "register_nombre": register_obj.nombre if register_obj else "Caja",
        "cajero_nombre": session_obj.cajero_nombre or "—",
        "fecha_apertura_str": fecha_ap_str,
        "fecha_cierre_str": fecha_ci_str,
        "estado": session_obj.estado,
        "tasa_brl": float(tasa_brl),
        "tasa_usd": float(tasa_usd),
        "fondo_pyg": float(fondo_pyg),
        "fondo_brl": float(fondo_brl),
        "fondo_usd": float(fondo_usd),
        "fondo_brl_gs": float(fondo_brl_gs),
        "fondo_usd_gs": float(fondo_usd_gs),
        "fondo_total_gs": float(fondo_total_gs),
        "fondo_custodia_certificado": {
            "pyg": float(fondo_pyg),
            "brl": float(fondo_brl),
            "usd": float(fondo_usd),
            "total_gs": float(fondo_total_gs),
            "descripcion": "Fondo certificado en gaveta por Supervisora. Queda en custodia permanente para la próxima sesión y NO ingresa a Tesorería.",
        },
        "total_no_efectivo_gs": float(total_no_efectivo_gs),
        "efectivo_pyg": float(efectivo_pyg),
        "efectivo_brl": float(efectivo_brl),
        "efectivo_usd": float(efectivo_usd),
        "ventas_ef_total_gs": float(ventas_ef_total_gs),
        "drops_pyg": float(d_pyg),
        "drops_brl": float(d_brl),
        "drops_usd": float(d_usd),
        "total_drops_gs": float(total_drops_gs),
        "adelantos_gs": float(adelantos_gs),
        "adelantos_cantidad": len(adelantos),
        "adelantos_comision_gs": float(adelantos_comision_gs),
        "adelantos_cargo_cliente_gs": float(adelantos_cargo_cliente_gs),
        "adelantos_detalle": adelantos_detalle,
        "esp_pyg": float(esp_pyg),
        "esp_brl": float(esp_brl),
        "esp_usd": float(esp_usd),
        "esperado_total_gs": float(esperado_total_gs),
        "raw_contado_pyg": float(raw_contado_pyg),
        "raw_contado_brl": float(raw_contado_brl),
        "raw_contado_usd": float(raw_contado_usd),
        "contado_pyg": float(contado_pyg),
        "contado_brl": float(contado_brl),
        "contado_usd": float(contado_usd),
        "contado_brl_gs": float(contado_brl_gs),
        "contado_usd_gs": float(contado_usd_gs),
        "contado_total_gs": float(contado_total_gs),
        "diferencia_pyg": float(diferencia_pyg),
        "diferencia_brl": float(diferencia_brl),
        "diferencia_usd": float(diferencia_usd),
        "diferencia_consolidada_gs": float(diferencia_consolidada_gs),
        "total_ventas_count": total_ventas_count,
        "total_cobrado_gs": float(total_cobrado_gs),
        "total_ventas_brutas_gs": float(total_ventas_brutas_gs),
        "total_devoluciones_gs": float(total_devoluciones_gs),
        "total_ventas_netas_gs": float(total_ventas_netas_gs),
        "devoluciones": devoluciones_list,
        "total_ajustes_reclasificados_gs": float(total_ajustes_efectivo_a_no_efectivo),
        "ajustes_comprobantes": [
            {
                "id": str(a.id),
                "destino_canal_key": a.destino_canal_key,
                "destino_canal_label": a.destino_canal_label,
                "monto_gs": float(a.monto_gs),
                "nro_comprobante": a.nro_comprobante,
                "banco_entidad": a.banco_entidad,
                "titular": a.titular,
                "ticket_numero": a.ticket_numero,
                "motivo": a.motivo,
                "registrado_por_nombre": a.registrado_por_nombre,
            }
            for a in adjustments_list
        ],
        "terminales_operadas": terminales_operadas,
        "medios_pago_detallados": desglose_detallado,
        "desglose_detallado": desglose_detallado,
    }

    # Consultar auditoría de comprobantes físicos si existe para la sesión
    res_p_items = await db.execute(
        select(CashSessionPunteoItem).where(CashSessionPunteoItem.session_id == session_obj.id)
    )
    punteo_items = list(res_p_items.scalars().all())
    has_punteo_audit = len(punteo_items) > 0
    p_tot_sistema = sum(Decimal(str(it.monto_sistema)) for it in punteo_items)
    p_tot_fisico = sum(Decimal(str(it.monto_fisico)) for it in punteo_items)
    p_dif_vouchers = p_tot_fisico - p_tot_sistema
    p_faltantes = sum(1 for it in punteo_items if it.estado == "faltante")
    p_discrepantes = sum(1 for it in punteo_items if it.estado == "discrepante")
    p_conformes = sum(1 for it in punteo_items if it.estado == "conforme")

    recon_data["vouchers_audit"] = {
        "auditado": has_punteo_audit,
        "auditor_nombre": punteo_items[0].auditor_nombre if has_punteo_audit else None,
        "fecha_audit": _to_asuncion_tz(punteo_items[0].updated_at or punteo_items[0].created_at).strftime("%d/%m/%Y %H:%M") if has_punteo_audit and punteo_items[0].created_at else None,
        "total_vouchers_sistema_gs": float(p_tot_sistema),
        "total_vouchers_fisico_gs": float(p_tot_fisico),
        "diferencia_vouchers_gs": float(p_dif_vouchers),
        "count_conformes": p_conformes,
        "count_faltantes": p_faltantes,
        "count_discrepantes": p_discrepantes,
        "estado_dictamen": "CONFORME" if (p_faltantes == 0 and p_discrepantes == 0 and p_dif_vouchers == 0) else "OBSERVADO",
    }
    recon_data["diferencia_vouchers_gs"] = float(p_dif_vouchers)
    recon_data["diferencia_global_turno_gs"] = float(Decimal(str(diferencia_consolidada_gs)) + p_dif_vouchers)

    escpos = generate_cierre_escpos(recon_data)
    recon_data["ticket_text"] = escpos["ticket_text"]
    recon_data["ticket_escpos_b64"] = escpos["ticket_escpos_b64"]
    return recon_data


async def close_session(
    db: AsyncSession,
    session_id: str,
    monto_cierre_real: Decimal,
    monto_cierre_usd: Decimal = Decimal("0"),
    monto_cierre_brl: Decimal = Decimal("0"),
    observaciones: str | None = None,
    tenant_id: str | None = None,
) -> dict | None:
    result = await db.execute(
        select(CashSession).where(CashSession.id == uuid.UUID(session_id)).with_for_update()
    )
    session_obj = result.scalar_one_or_none()
    if not session_obj or session_obj.estado not in ("abierta", "pausada"):
        return None

    # Verificar si fue una sesión sin ventas ni movimientos
    sales_cnt = (
        await db.execute(select(func.count(Sale.id)).where(Sale.session_id == session_obj.id))
    ).scalar() or 0
    drops_cnt = (
        await db.execute(select(func.count(CashDropRequest.id)).where(CashDropRequest.session_id == session_obj.id))
    ).scalar() or 0

    is_sin_movimiento = (
        sales_cnt == 0
        and drops_cnt == 0
        and (monto_cierre_real == Decimal("0") or monto_cierre_real is None)
        and (monto_cierre_usd == Decimal("0") or monto_cierre_usd is None)
        and (monto_cierre_brl == Decimal("0") or monto_cierre_brl is None)
    )

    # Registrar el cierre
    session_obj.fecha_cierre = datetime.now(timezone.utc)
    session_obj.monto_cierre = monto_cierre_real
    session_obj.observaciones = observaciones
    if is_sin_movimiento:
        session_obj.estado = "sin_movimiento"
        session_obj.observaciones = (observaciones or "") + " [Cierre descartado: sin ventas ni movimientos]"
    else:
        session_obj.estado = "cerrada"
    await db.flush()

    # Conciliación consolidada unificada en Guaraníes
    recon = await get_session_reconciliation_data(db, session_obj.id)
    tasa_brl = Decimal(str(recon["tasa_brl"])) if recon else Decimal("1")
    tasa_usd = Decimal(str(recon["tasa_usd"])) if recon else Decimal("1")

    monto_apertura_pyg = Decimal(str(recon["fondo_pyg"])) if recon else Decimal(str(session_obj.monto_apertura or 0))
    monto_apertura_usd = Decimal(str(recon["fondo_usd"])) if recon else Decimal(str(session_obj.monto_apertura_usd or 0))
    monto_apertura_brl = Decimal(str(recon["fondo_brl"])) if recon else Decimal(str(session_obj.monto_apertura_brl or 0))

    # Monto de cierre esperado consolidado (100% en Guaraníes)
    monto_cierre_esperado_total_gs = Decimal(str(recon["esperado_total_gs"])) if recon else Decimal("0")

    # Total contado declarado consolidado en Guaraníes
    contado_total_gs = Decimal(str(monto_cierre_real)) + (Decimal(str(monto_cierre_brl)) * tasa_brl) + (Decimal(str(monto_cierre_usd)) * tasa_usd)

    # Diferencia unificada en Guaraníes (sin desdoblar faltantes ni sobrantes en moneda extranjera)
    diferencia_consolidada = contado_total_gs - monto_cierre_esperado_total_gs

    register_result = await db.execute(select(CashRegister).where(CashRegister.id == session_obj.register_id))
    register = register_result.scalar_one_or_none()
    requiere_revision = bool(
        register and register.diferencia_maxima_tolerada is not None
        and abs(diferencia_consolidada) > register.diferencia_maxima_tolerada
    )

    diferencia_pyg = Decimal(str(recon["diferencia_pyg"])) if recon else (Decimal(str(monto_cierre_real)) - monto_cierre_esperado_total_gs)
    diferencia_brl = Decimal(str(recon["diferencia_brl"])) if recon else Decimal("0")
    diferencia_usd = Decimal(str(recon["diferencia_usd"])) if recon else Decimal("0")

    count = CashCount(
        session_id=session_obj.id,
        monto_efectivo=monto_cierre_real,
        monto_total=contado_total_gs,
        diferencia=diferencia_consolidada,
        monto_efectivo_usd=monto_cierre_usd,
        monto_efectivo_brl=monto_cierre_brl,
        diferencia_usd=diferencia_usd,
        diferencia_brl=diferencia_brl,
        requiere_revision=requiere_revision,
    )
    db.add(count)
    await db.flush()
    await db.refresh(count)

    if not is_sin_movimiento:
        handoff = CashHandoff(
            company_id=register.company_id if register else None,
            session_id=session_obj.id,
            cash_count_id=count.id,
            entregado_por=session_obj.user_id,
            entregado_por_nombre=session_obj.cajero_nombre,
            monto_pyg=monto_cierre_real,
            monto_usd=monto_cierre_usd,
            monto_brl=monto_cierre_brl,
            requiere_revision=requiere_revision,
            estado="pendiente",
        )
        db.add(handoff)
        await db.flush()
    await db.refresh(session_obj)

    if requiere_revision and tenant_id:
        try:
            from api.src.notifications import service as notifications_service
            await notifications_service.create_notification_for_role(
                db, uuid.UUID(tenant_id), "Administrador",
                title="Descuadre de caja requiere revisión",
                body=f"{session_obj.cajero_nombre or 'Un cajero'} cerró con una diferencia de {diferencia_consolidada:,.0f} Gs. que supera la tolerancia configurada.",
                tipo="alerta_caja",
                link="/caja",
            )
        except Exception:
            pass

    # Obtener reconciliación completa para el ticket de cierre inmediato
    recon = await get_session_reconciliation_data(db, session_obj.id)
    if recon and count:
        count.diferencia = Decimal(str(recon.get("diferencia_consolidada_gs", diferencia_consolidada)))
        count.diferencia_brl = Decimal(str(recon.get("diferencia_brl", 0)))
        count.diferencia_usd = Decimal(str(recon.get("diferencia_usd", 0)))
        count.requiere_revision = bool(
            register and register.diferencia_maxima_tolerada is not None
            and abs(count.diferencia) > register.diferencia_maxima_tolerada
        )
        if not is_sin_movimiento and handoff:
            handoff.requiere_revision = count.requiere_revision
        await db.flush()

    return {
        "session": session_obj,
        "monto_apertura": monto_apertura_pyg,
        "monto_apertura_usd": monto_apertura_usd,
        "monto_apertura_brl": monto_apertura_brl,
        "monto_cierre_esperado": monto_cierre_esperado_total_gs,
        "monto_cierre_esperado_usd": Decimal(str(recon["esp_usd"])) if recon else Decimal("0"),
        "monto_cierre_esperado_brl": Decimal(str(recon["esp_brl"])) if recon else Decimal("0"),
        "diferencia": count.diferencia,
        "diferencia_usd": count.diferencia_usd,
        "diferencia_brl": count.diferencia_brl,
        "requiere_revision": count.requiere_revision,
        "handoff_id": handoff.id,
        "reconciliation": recon,
        "desglose_formas_pago": recon.get("desglose_detallado", []) if recon else [],
        "ticket_text": recon.get("ticket_text") if recon else None,
        "ticket_escpos_b64": recon.get("ticket_escpos_b64") if recon else None,
    }




async def list_register_movements(db: AsyncSession, company_id: str, tipo: str | None = None, limit: int = 100) -> list[dict]:
    query = select(CashRegisterMovement).where(CashRegisterMovement.company_id == uuid.UUID(company_id))
    if tipo:
        query = query.where(CashRegisterMovement.tipo == tipo)
    query = query.order_by(CashRegisterMovement.fecha.desc()).limit(limit)
    result = await db.execute(query)
    return [
        {
            "id": str(m.id),
            "register_id": str(m.register_id),
            "tipo": m.tipo,
            "monto": float(m.monto),
            "moneda": m.moneda,
            "fecha": m.fecha.isoformat(),
            "usuario": m.usuario,
            "observaciones": m.observaciones,
        }
        for m in result.scalars().all()
    ]


async def list_sessions_with_totals(
    db: AsyncSession,
    company_id: str,
    register_id: str | None = None,
    estado: str | None = None,
    limit: int | None = None,
    offset: int = 0,
    fecha_desde=None,
    fecha_hasta=None,
    cajero_nombre: str | None = None,
    user_id: str | None = None,
    search: str | None = None,
    incluir_sin_movimiento: bool = False,
) -> list[dict]:
    """Sesiones con el monto realmente cobrado (ventas confirmadas vinculadas
    a la sesion real) y conciliación consistente."""
    query = select(CashSession).join(CashRegister, CashRegister.id == CashSession.register_id).where(
        CashRegister.company_id == uuid.UUID(company_id),
        CashSession.id.not_in(LEGACY_SESSION_IDS),
    )
    if register_id:
        query = query.where(CashSession.register_id == uuid.UUID(register_id))
    if estado:
        if estado == "cerrada":
            query = query.where(CashSession.estado.in_(["cerrada", "verificada"]))
        elif "," in estado:
            query = query.where(CashSession.estado.in_([e.strip() for e in estado.split(",") if e.strip()]))
        else:
            query = query.where(CashSession.estado == estado)
    elif not incluir_sin_movimiento:
        query = query.where(CashSession.estado != "sin_movimiento")
    if user_id:
        query = query.where(CashSession.user_id == uuid.UUID(user_id))
    if cajero_nombre:
        query = query.where(CashSession.cajero_nombre.ilike(f"%{cajero_nombre.strip()}%"))
    if fecha_desde:
        if isinstance(fecha_desde, str):
            try:
                fecha_desde = datetime.fromisoformat(fecha_desde)
            except Exception:
                pass
        elif isinstance(fecha_desde, date) and not isinstance(fecha_desde, datetime):
            fecha_desde = datetime.combine(fecha_desde, time.min, tzinfo=TZ_ASUNCION)
        query = query.where(CashSession.fecha_apertura >= fecha_desde)
    if fecha_hasta:
        if isinstance(fecha_hasta, str):
            try:
                fecha_hasta = datetime.fromisoformat(fecha_hasta)
            except Exception:
                pass
        elif isinstance(fecha_hasta, date) and not isinstance(fecha_hasta, datetime):
            fecha_hasta = datetime.combine(fecha_hasta, time.max, tzinfo=TZ_ASUNCION)
        query = query.where(CashSession.fecha_apertura <= fecha_hasta)
    if search and search.strip():
        s_clean = search.strip()
        from sqlalchemy import or_, cast, String
        query = query.where(
            or_(
                CashSession.cajero_nombre.ilike(f"%{s_clean}%"),
                CashRegister.nombre.ilike(f"%{s_clean}%"),
                CashRegister.codigo.ilike(f"%{s_clean}%"),
                cast(CashSession.id, String).ilike(f"%{s_clean}%"),
                CashSession.observaciones.ilike(f"%{s_clean}%"),
            )
        )

    query = query.order_by(CashSession.fecha_apertura.desc()).offset(offset)
    if limit is not None:
        query = query.limit(limit)
    result = await db.execute(query)
    sessions = list(result.scalars().all())

    if not sessions:
        return []

    session_ids = [s.id for s in sessions]

    # Batch 1: Total cobrado por sesión (1 sola query agregada para todo el listado)
    cobrado_query = (
        select(Sale.session_id, func.coalesce(func.sum(Sale.total), 0))
        .where(
            Sale.session_id.in_(session_ids),
            Sale.estado.in_(["confirmado", "completada", "completado", "pagado"]),
        )
        .group_by(Sale.session_id)
    )
    cobrado_res = await db.execute(cobrado_query)
    cobrado_map = {row[0]: float(row[1]) for row in cobrado_res.all()}

    # Batch 2: Último CashCount de cada sesión cerrada o verificada (1 sola query con DISTINCT ON)
    closed_session_ids = [s.id for s in sessions if s.estado in ("cerrada", "verificada")]
    counts_map = {}
    handoffs_map = {}
    if closed_session_ids:
        counts_query = (
            select(CashCount)
            .where(CashCount.session_id.in_(closed_session_ids))
            .distinct(CashCount.session_id)
            .order_by(CashCount.session_id, CashCount.created_at.desc())
        )
        counts_res = await db.execute(counts_query)
        for c in counts_res.scalars().all():
            counts_map[c.session_id] = c

        handoffs_query = (
            select(CashHandoff)
            .where(CashHandoff.session_id.in_(closed_session_ids))
            .distinct(CashHandoff.session_id)
            .order_by(CashHandoff.session_id, CashHandoff.created_at.desc())
        )
        handoffs_res = await db.execute(handoffs_query)
        for h in handoffs_res.scalars().all():
            handoffs_map[h.session_id] = h

    # Reconciliación oficial: para listados masivos (historial), usamos counts_map (pre-cargado en 1 query batch).
    # Solo ejecutamos reconciliación profunda si son muy pocas sesiones (<= 3) o si alguna no tiene CashCount asentado.
    recon_map = {}
    if closed_session_ids:
        sessions_needing_recon = [sid for sid in closed_session_ids if sid not in counts_map]
        if len(closed_session_ids) <= 3:
            sessions_needing_recon = closed_session_ids

        if sessions_needing_recon:
            recon_tasks = [get_session_reconciliation_data(db, sid) for sid in sessions_needing_recon]
            recon_results = await asyncio.gather(*recon_tasks, return_exceptions=True)
            for sid, r in zip(sessions_needing_recon, recon_results):
                if isinstance(r, dict):
                    recon_map[sid] = r

    # Pre-cargar cajas registradoras para evitar N+1 en sesiones abiertas
    open_reg_ids = list({s.register_id for s in sessions if s.estado == "abierta" and s.register_id})
    registers_map = {}
    if open_reg_ids:
        reg_res = await db.execute(select(CashRegister).where(CashRegister.id.in_(open_reg_ids)))
        for r in reg_res.scalars().all():
            registers_map[r.id] = r

    out = []
    for s in sessions:
        monto_cobrado = cobrado_map.get(s.id, 0.0)

        cash_drop_alert = False
        cash_drop_warning = False
        cash_drop_threshold_val = None
        efectivo_acumulado = 0.0
        efectivo_usd_acumulado = 0.0
        efectivo_brl_acumulado = 0.0
        if s.estado == "abierta":
            register = registers_map.get(s.register_id)
            if register:
                desde = s.ultimo_cash_drop_at or s.fecha_apertura
                monedas_result = await db.execute(
                    select(SalePayment.moneda, func.coalesce(func.sum(SalePayment.monto), 0))
                    .select_from(SalePayment)
                    .join(Sale, Sale.id == SalePayment.sale_id)
                    .where(
                        Sale.session_id == s.id,
                        Sale.estado.in_(["confirmado", "completada", "completado", "pagado"]),
                        SalePayment.forma_pago == "EFECTIVO",
                        func.date(SalePayment.fecha) >= func.date(desde),
                    )
                    .group_by(SalePayment.moneda)
                )
                por_moneda = {row[0]: float(row[1]) for row in monedas_result.all()}
                efectivo_acumulado = por_moneda.get("PYG", 0.0)
                efectivo_usd_acumulado = por_moneda.get("USD", 0.0)
                efectivo_brl_acumulado = por_moneda.get("BRL", 0.0)
                if register.cash_drop_threshold:
                    cash_drop_threshold_val = float(register.cash_drop_threshold)
                    cash_drop_alert = efectivo_acumulado >= cash_drop_threshold_val
                    cash_drop_warning = (not cash_drop_alert) and efectivo_acumulado >= cash_drop_threshold_val * 0.8

        # Arqueo real y conciliación contable unificada (regla estricta para todas las cajas)
        diferencia = None
        diferencia_usd = None
        diferencia_brl = None
        monto_cierre_esperado = None
        monto_cierre_declarado = None
        recon_obj = recon_map.get(s.id)

        if s.estado in ("cerrada", "verificada"):
            if recon_obj:
                monto_cierre_esperado = float(recon_obj["esperado_total_gs"])
                monto_cierre_declarado = float(recon_obj["contado_total_gs"])
                diferencia = float(recon_obj["diferencia_consolidada_gs"])
                diferencia_usd = float(recon_obj.get("diferencia_usd") or 0.0)
                diferencia_brl = float(recon_obj.get("diferencia_brl") or 0.0)
            else:
                count = counts_map.get(s.id)
                if count:
                    diferencia = float(count.diferencia) if count.diferencia is not None else 0.0
                    diferencia_usd = float(count.diferencia_usd) if count.diferencia_usd is not None else 0.0
                    diferencia_brl = float(count.diferencia_brl) if count.diferencia_brl is not None else 0.0
                    monto_cierre_declarado = float(count.monto_total) if count.monto_total is not None else (float(s.monto_cierre) if s.monto_cierre is not None else 0.0)
                    monto_cierre_esperado = monto_cierre_declarado - diferencia
                else:
                    monto_cierre_declarado = float(s.monto_cierre) if s.monto_cierre is not None else 0.0
                    monto_cierre_esperado = float(efectivo_acumulado)
                    diferencia = 0.0

        h_obj = handoffs_map.get(s.id)
        if h_obj:
            decl_pyg = float(h_obj.monto_confirmado_pyg) if h_obj.monto_confirmado_pyg is not None else (
                float(h_obj.monto_pyg) if h_obj.estado == "confirmado" else (
                    float(recon_obj["contado_pyg"]) if recon_obj else float(h_obj.monto_pyg or 0)
                )
            )
            decl_brl = float(h_obj.monto_confirmado_brl) if h_obj.monto_confirmado_brl is not None else (
                float(h_obj.monto_brl) if h_obj.estado == "confirmado" else (
                    float(recon_obj["contado_brl"]) if recon_obj else float(h_obj.monto_brl or 0)
                )
            )
            handoff_data = {
                "id": str(h_obj.id),
                "estado": h_obj.estado,
                "monto_declarado_pyg": decl_pyg,
                "monto_declarado_brl": decl_brl,
                "monto_confirmado_pyg": float(h_obj.monto_confirmado_pyg) if h_obj.monto_confirmado_pyg is not None else None,
                "monto_confirmado_brl": float(h_obj.monto_confirmado_brl) if h_obj.monto_confirmado_brl is not None else None,
                "discrepancia_confirmacion": h_obj.discrepancia_confirmacion,
                "recibido_por_nombre": h_obj.recibido_por_nombre,
                "fecha_confirmacion": _to_asuncion_tz(h_obj.fecha_confirmacion).strftime("%d/%m/%Y %H:%M") if h_obj.fecha_confirmacion else None,
                "observaciones": h_obj.observaciones,
            }
        else:
            handoff_data = None

        reg_info = registers_map.get(s.register_id)
        out.append({
            "id": str(s.id),
            "register_id": str(s.register_id),
            "register_nombre": reg_info.nombre if reg_info else "Caja",
            "register_codigo": reg_info.codigo if reg_info else "",
            "user_id": str(s.user_id),
            "cajero_nombre": s.cajero_nombre,
            "fecha_apertura": s.fecha_apertura.isoformat() if s.fecha_apertura else None,
            "fecha_cierre": s.fecha_cierre.isoformat() if s.fecha_cierre else None,
            "monto_apertura": float(s.monto_apertura or 0),
            "monto_apertura_brl": float(s.monto_apertura_brl or 0),
            "monto_apertura_usd": float(s.monto_apertura_usd or 0),
            "monto_cierre": monto_cierre_declarado if s.estado in ("cerrada", "verificada") else (float(s.monto_cierre) if s.monto_cierre is not None else None),
            "monto_cierre_esperado": monto_cierre_esperado,
            "diferencia": diferencia,
            "diferencia_usd": diferencia_usd,
            "diferencia_brl": diferencia_brl,
            "monto_cobrado": monto_cobrado,
            "estado": s.estado,
            "cash_drop_alert": cash_drop_alert,
            "cash_drop_warning": cash_drop_warning,
            "cash_drop_threshold": cash_drop_threshold_val,
            "efectivo_acumulado": efectivo_acumulado,
            "efectivo_usd_acumulado": efectivo_usd_acumulado,
            "efectivo_brl_acumulado": efectivo_brl_acumulado,
            "ultimo_cash_drop_at": s.ultimo_cash_drop_at.isoformat() if s.ultimo_cash_drop_at else None,
            "handoff": handoff_data,
            "recon": recon_obj,
            "diferencia_vouchers_gs": recon_obj.get("diferencia_vouchers_gs") if recon_obj else None,
            "diferencia_global_turno_gs": recon_obj.get("diferencia_global_turno_gs") if recon_obj else None,
            "observaciones": s.observaciones,
        })
    return out


async def get_session_sales_detail(db: AsyncSession, session_id: str, company_id: str) -> dict | None:
    """Retorna el detalle completo de las ventas que componen una sesión de caja específica,
    junto con sus medios de pago, clientes, y resumen financiero consistente."""
    s_uuid = uuid.UUID(str(session_id))
    c_uuid = uuid.UUID(str(company_id))

    sess_res = await db.execute(
        select(CashSession, CashRegister)
        .join(CashRegister, CashRegister.id == CashSession.register_id)
        .where(CashSession.id == s_uuid, CashRegister.company_id == c_uuid)
    )
    row = sess_res.first()
    if not row:
        return None
    session_obj, register_obj = row

    # 1. Obtener reconciliación completa y tasas
    recon = await get_session_reconciliation_data(db, session_obj.id)
    tasa_brl = float(recon.get("tasa_brl", 1400.0)) if recon else 1400.0
    tasa_usd = float(recon.get("tasa_usd", 7800.0)) if recon else 7800.0

    # 2. Consultar todas las ventas de la sesión con cliente
    from api.src.customers.models import Customer
    sales_query = (
        select(
            Sale,
            Customer.razon_social.label("cust_razon_social"),
            Customer.nombre_fantasia.label("cust_nombre_fantasia"),
            Customer.ruc.label("cust_ruc"),
            Customer.ci.label("cust_ci"),
        )
        .outerjoin(Customer, Customer.id == Sale.customer_id)
        .where(Sale.session_id == s_uuid)
        .order_by(Sale.fecha.asc())
    )
    sales_res = await db.execute(sales_query)
    sales_rows = sales_res.all()

    sale_ids = [r[0].id for r in sales_rows]

    # 3. Consultar pagos de las ventas
    payments_map: dict[uuid.UUID, list[dict]] = {}
    if sale_ids:
        pay_query = (
            select(SalePayment)
            .where(SalePayment.sale_id.in_(sale_ids))
            .order_by(SalePayment.fecha.asc(), SalePayment.created_at.asc())
        )
        pay_res = await db.execute(pay_query)
        for p in pay_res.scalars().all():
            if p.sale_id not in payments_map:
                payments_map[p.sale_id] = []
            payments_map[p.sale_id].append({
                "forma_pago": p.forma_pago,
                "moneda": p.moneda or "PYG",
                "monto": float(p.monto or 0),
            })

    # 3b. Consultar devoluciones aprobadas de las ventas de la sesión
    returns_by_sale: dict[uuid.UUID, list[dict]] = {}
    total_devoluciones_gs = Decimal("0")
    if sale_ids:
        ret_query = (
            select(Return, NotaCreditoDebito.numero)
            .outerjoin(NotaCreditoDebito, Return.nota_credito_id == NotaCreditoDebito.id)
            .where(
                Return.sale_id.in_(sale_ids),
                Return.estado.in_(["aprobado", "aprobada", "Aprobado", "APROBADO"]),
            )
            .order_by(Return.fecha.asc())
        )
        ret_res = await db.execute(ret_query)
        for ret, nc_num in ret_res.all():
            if ret.sale_id not in returns_by_sale:
                returns_by_sale[ret.sale_id] = []
            r_tot = Decimal(str(ret.total or 0))
            total_devoluciones_gs += r_tot
            returns_by_sale[ret.sale_id].append({
                "id": str(ret.id),
                "numero": ret.numero,
                "nota_credito_numero": nc_num or "S/N",
                "motivo": ret.motivo,
                "total": float(r_tot),
                "fecha": ret.fecha.isoformat() if ret.fecha else None,
            })

    # 4. Consultar conteo de items por venta
    items_count_map: dict[uuid.UUID, int] = {}
    if sale_ids:
        from api.src.sales.models import SaleItem
        ic_query = (
            select(SaleItem.sale_id, func.count(SaleItem.id))
            .where(SaleItem.sale_id.in_(sale_ids))
            .group_by(SaleItem.sale_id)
        )
        ic_res = await db.execute(ic_query)
        for s_id, count_val in ic_res.all():
            items_count_map[s_id] = count_val

    # 5. Formatear detalle de ventas
    sales_list = []
    total_ventas_gs = Decimal("0")
    total_descuentos_gs = Decimal("0")
    total_donaciones_gs = Decimal("0")
    total_iva_10_gs = Decimal("0")
    total_iva_5_gs = Decimal("0")
    total_exenta_gs = Decimal("0")
    confirmadas_count = 0
    anuladas_count = 0
    anuladas_total_gs = Decimal("0")

    for sale, cust_rs, cust_nom_fantasia, cust_ruc, cust_ci in sales_rows:
        is_confirmed = (sale.estado or "").lower() in ["confirmado", "completada", "completado", "pagado"]
        is_cancelled = (sale.estado or "").lower() in ["cancelado", "anulado", "anulada", "devuelto"]

        tot = Decimal(str(sale.total or 0))
        desc = Decimal(str(sale.descuento_total or 0))
        dona = Decimal(str(sale.monto_donacion or 0))

        if is_confirmed:
            total_ventas_gs += tot
            total_descuentos_gs += desc
            total_donaciones_gs += dona
            total_iva_10_gs += Decimal(str(sale.iva_10 or 0))
            total_iva_5_gs += Decimal(str(sale.iva_5 or 0))
            total_exenta_gs += Decimal(str(sale.base_exenta or 0))
            confirmadas_count += 1
        elif is_cancelled:
            anuladas_count += 1
            anuladas_total_gs += tot

        cliente_nombre = cust_rs or cust_nom_fantasia or "Consumidor Final"
        cliente_doc = cust_ruc or cust_ci or "X"

        p_list = payments_map.get(sale.id, [])
        if not p_list:
            fp_resumen = "Sin detalle"
        elif len(p_list) == 1:
            p0 = p_list[0]
            mon_sym = "₲" if p0["moneda"] == "PYG" else ("R$" if p0["moneda"] == "BRL" else "US$")
            fp_resumen = f"{p0['forma_pago']} {mon_sym} {p0['monto']:,.0f}" if p0["moneda"] == "PYG" else f"{p0['forma_pago']} {mon_sym} {p0['monto']:,.2f}"
        else:
            fp_resumen = "Mixto (" + " + ".join(f"{p['forma_pago']} ({p['moneda']})" for p in p_list) + ")"

        fecha_loc = _to_asuncion_tz(sale.fecha)
        sale_devs = returns_by_sale.get(sale.id, [])
        sale_dev_tot = sum(d["total"] for d in sale_devs)
        sale_net_tot = float(tot - Decimal(str(sale_dev_tot)))

        sales_list.append({
            "id": str(sale.id),
            "numero": sale.numero,
            "numero_interno": sale.numero_interno,
            "fecha": sale.fecha.isoformat() if sale.fecha else None,
            "fecha_local": fecha_loc.strftime("%d/%m/%Y %H:%M:%S") if fecha_loc else "-",
            "hora_local": fecha_loc.strftime("%H:%M:%S") if fecha_loc else "-",
            "tipo_comprobante": sale.tipo_comprobante,
            "condicion": sale.condicion,
            "estado": sale.estado,
            "cliente_nombre": cliente_nombre,
            "cliente_ruc": cliente_doc,
            "subtotal": float(sale.subtotal or 0),
            "descuento": float(desc),
            "total": float(tot),
            "total_devuelto": sale_dev_tot,
            "total_neto": sale_net_tot,
            "devoluciones": sale_devs,
            "monto_donacion": float(dona),
            "iva_10": float(sale.iva_10 or 0),
            "iva_5": float(sale.iva_5 or 0),
            "base_exenta": float(sale.base_exenta or 0),
            "items_count": items_count_map.get(sale.id, 0),
            "pagos": p_list,
            "forma_pago_resumen": fp_resumen,
        })

    ap_loc = _to_asuncion_tz(session_obj.fecha_apertura)
    ci_loc = _to_asuncion_tz(session_obj.fecha_cierre)

    total_neto_ventas = total_ventas_gs - total_devoluciones_gs

    return {
        "session": {
            "id": str(session_obj.id),
            "register_id": str(session_obj.register_id),
            "register_nombre": register_obj.nombre if register_obj else "Caja",
            "register_codigo": register_obj.codigo if register_obj else "-",
            "cajero_nombre": session_obj.cajero_nombre or "—",
            "user_id": str(session_obj.user_id) if session_obj.user_id else None,
            "fecha_apertura": session_obj.fecha_apertura.isoformat() if session_obj.fecha_apertura else None,
            "fecha_cierre": session_obj.fecha_cierre.isoformat() if session_obj.fecha_cierre else None,
            "fecha_apertura_local": ap_loc.strftime("%d/%m/%Y %H:%M:%S") if ap_loc else "-",
            "fecha_cierre_local": ci_loc.strftime("%d/%m/%Y %H:%M:%S") if ci_loc else "EN CURSO",
            "estado": session_obj.estado,
            "observaciones": session_obj.observaciones,
        },
        "totales": {
            "total_ventas_gs": float(total_neto_ventas),
            "total_ventas_brutas_gs": float(total_ventas_gs),
            "total_devoluciones_gs": float(total_devoluciones_gs),
            "total_ventas_netas_gs": float(total_neto_ventas),
            "cantidad_ventas": confirmadas_count,
            "ticket_promedio_gs": float(total_neto_ventas / confirmadas_count) if confirmadas_count > 0 else 0.0,
            "total_descuentos_gs": float(total_descuentos_gs),
            "total_donaciones_gs": float(total_donaciones_gs),
            "total_iva_10_gs": float(total_iva_10_gs),
            "total_iva_5_gs": float(total_iva_5_gs),
            "total_exenta_gs": float(total_exenta_gs),
            "cantidad_anuladas": anuladas_count,
            "total_anuladas_gs": float(anuladas_total_gs),
            "fondo_apertura_gs": float(recon.get("fondo_pyg", 0.0)) if recon else float(session_obj.monto_apertura or 0),
            "fondo_apertura_brl": float(recon.get("fondo_brl", 0.0)) if recon else float(session_obj.monto_apertura_brl or 0),
            "fondo_apertura_usd": float(recon.get("fondo_usd", 0.0)) if recon else float(session_obj.monto_apertura_usd or 0),
            "ventas_efectivo_gs": float(recon.get("ventas_ef_total_gs", 0.0)) if recon else 0.0,
            "ventas_no_efectivo_gs": float(recon.get("total_no_efectivo_gs", 0.0)) if recon else 0.0,
            "total_drops_gs": float(recon.get("total_drops_gs", 0.0)) if recon else 0.0,
            "esperado_gaveta_gs": float(recon.get("esperado_total_gs", 0.0)) if recon else 0.0,
            "declarado_gaveta_gs": float(recon.get("contado_total_gs", 0.0)) if recon else 0.0,
            "diferencia_gs": float(recon.get("diferencia_consolidada_gs", 0.0)) if recon else 0.0,
            "tasa_brl": tasa_brl,
            "tasa_usd": tasa_usd,
        },
        "desglose_medios": (recon.get("desglose_detallado") or recon.get("medios_pago_detallados") or []) if recon else [],
        "reconciliation": recon,
        "sales": sales_list,
    }


async def get_session_payment_breakdown(db: AsyncSession, session_id: str) -> dict:
    """Desglose por canal de pago individualizado según la taxonomía oficial de Extra Supermercado.
    Excluye canales sin movimientos."""
    recon = await get_session_reconciliation_data(db, session_id)
    if not recon:
        return {"pyg": [], "otras_monedas": []}

    medios = recon.get("medios_pago_detallados", [])
    tot_gs = float(recon.get("total_cobrado_gs") or 1)

    pyg_list = []
    otras_list = []

    for m in medios:
        mon = m.get("moneda", "PYG")
        m_gs = float(m.get("monto_gs") or 0)
        pct = round((m_gs / tot_gs) * 100, 1) if tot_gs > 0 else 0.0

        item = {
            "forma_pago": m.get("label"),
            "clave": m.get("clave"),
            "cantidad": m.get("cantidad", 0),
            "monto": m_gs,
            "porcentaje": pct,
        }
        if mon == "PYG":
            pyg_list.append(item)
        else:
            item["monto_original"] = float(m.get("monto_orig") or 0)
            item["moneda"] = mon
            otras_list.append(item)

    return {
        "pyg": pyg_list,
        "otras_monedas": otras_list,
    }


async def register_cash_drop(
    db: AsyncSession, session_id: str, monto: Decimal, monto_usd: Decimal = Decimal("0"),
    monto_brl: Decimal = Decimal("0"), observaciones: str | None = None, registrado_por: str | None = None,
) -> CashDropRequest | None:
    """Registra el retiro DECLARADO por la cajera -- ya no entra a boveda de
    forma automatica. Queda pendiente hasta que un supervisor lo confirma con
    su propio recuento (mismo control de doble conteo que ya existe en la
    entrega de cierre de turno via CashHandoff) -- antes el retiro mid-turno
    era el unico movimiento de efectivo sin ningun control de supervisor."""
    result = await db.execute(select(CashSession).where(CashSession.id == uuid.UUID(session_id)))
    session_obj = result.scalar_one_or_none()
    if not session_obj or session_obj.estado != "abierta":
        return None

    register_result = await db.execute(select(CashRegister).where(CashRegister.id == session_obj.register_id))
    register = register_result.scalar_one_or_none()

    request = CashDropRequest(
        company_id=register.company_id if register else None,
        session_id=session_obj.id,
        register_id=session_obj.register_id,
        solicitado_por=uuid.UUID(registrado_por) if registrado_por else session_obj.user_id,
        solicitado_por_nombre=session_obj.cajero_nombre,
        monto_pyg=monto,
        monto_usd=monto_usd,
        monto_brl=monto_brl,
        observaciones=observaciones,
        estado="pendiente",
    )
    db.add(request)
    session_obj.ultimo_cash_drop_at = datetime.now(timezone.utc)
    await db.flush()
    await db.refresh(request)
    if request.company_id:
        try:
            from api.src.events.manager import manager
            await manager.broadcast(str(request.company_id), {
                "type": "cash_drop_requested",
                "request_id": str(request.id),
                "cajero_nombre": request.solicitado_por_nombre,
                "monto_pyg": float(request.monto_pyg or 0),
            })
        except Exception:
            pass
    return request


async def list_cash_drop_requests(db: AsyncSession, company_id: str, estado: str | None = "pendiente") -> list[dict]:
    query = select(CashDropRequest).where(CashDropRequest.company_id == uuid.UUID(company_id))
    if estado:
        query = query.where(CashDropRequest.estado == estado)
    query = query.order_by(CashDropRequest.created_at.desc())
    result = await db.execute(query)
    requests = list(result.scalars().all())

    register_ids = {r.register_id for r in requests if r.register_id}
    register_nombre_by_id: dict = {}
    if register_ids:
        rows = await db.execute(select(CashRegister.id, CashRegister.nombre).where(CashRegister.id.in_(register_ids)))
        register_nombre_by_id = {rid: nombre for rid, nombre in rows.all()}

    return [
        {
            "id": str(r.id),
            "session_id": str(r.session_id),
            "register_nombre": register_nombre_by_id.get(r.register_id),
            "solicitado_por_nombre": r.solicitado_por_nombre,
            "monto_pyg": float(r.monto_pyg or 0),
            "monto_usd": float(r.monto_usd or 0),
            "monto_brl": float(r.monto_brl or 0),
            "observaciones": r.observaciones,
            "estado": r.estado,
            "confirmado_por_nombre": r.confirmado_por_nombre,
            "monto_confirmado_pyg": float(r.monto_confirmado_pyg) if r.monto_confirmado_pyg is not None else None,
            "monto_confirmado_usd": float(r.monto_confirmado_usd) if r.monto_confirmado_usd is not None else None,
            "monto_confirmado_brl": float(r.monto_confirmado_brl) if r.monto_confirmado_brl is not None else None,
            "discrepancia_confirmacion": r.discrepancia_confirmacion,
            "created_at": r.created_at.isoformat(),
            "fecha_confirmacion": r.fecha_confirmacion.isoformat() if r.fecha_confirmacion else None,
        }
        for r in requests
    ]


async def confirm_cash_drop_request(
    db: AsyncSession, request_id: str, company_id: str, confirmado_por: str, confirmado_por_nombre: str,
    monto_confirmado_pyg: Decimal | None = None, monto_confirmado_usd: Decimal | None = None,
    monto_confirmado_brl: Decimal | None = None,
) -> CashDropRequest | str | None:
    user_result = await db.execute(select(User).where(User.id == uuid.UUID(confirmado_por)))
    supervisor = user_result.scalar_one_or_none()
    if not supervisor or not supervisor.activo or (supervisor.rol not in ("admin", "supervisor") and not supervisor.is_superadmin):
        return "forbidden"

    # SELECT ... FOR UPDATE -- las otras 4 funciones de custodia de dinero en
    # este archivo (void_confirmed_cash_drop, confirm_handoff,
    # approve_vault_deposit, reject_vault_deposit) ya bloquean la fila para
    # evitar que dos confirmaciones casi simultaneas del mismo retiro (doble
    # clic, dos supervisores) lean "pendiente" antes de que cualquiera
    # escriba y ambas terminen insertando un CashRegisterMovement + VaultEntry
    # duplicado -- esta era la unica que faltaba.
    result = await db.execute(
        select(CashDropRequest).where(CashDropRequest.id == uuid.UUID(request_id), CashDropRequest.company_id == uuid.UUID(company_id)).with_for_update()
    )
    req = result.scalar_one_or_none()
    if not req or req.estado != "pendiente":
        return None

    register_result = await db.execute(select(CashRegister).where(CashRegister.id == req.register_id))
    register = register_result.scalar_one_or_none()

    m_pyg = monto_confirmado_pyg if monto_confirmado_pyg is not None else req.monto_pyg
    m_usd = monto_confirmado_usd if monto_confirmado_usd is not None else (req.monto_usd or Decimal("0"))
    m_brl = monto_confirmado_brl if monto_confirmado_brl is not None else (req.monto_brl or Decimal("0"))
    discrepancia = bool(m_pyg != (req.monto_pyg or Decimal("0")) or m_usd != (req.monto_usd or Decimal("0")) or m_brl != (req.monto_brl or Decimal("0")))

    req.estado = "confirmado"
    req.confirmado_por = uuid.UUID(confirmado_por)
    req.confirmado_por_nombre = confirmado_por_nombre
    req.monto_confirmado_pyg = m_pyg
    req.monto_confirmado_usd = m_usd
    req.monto_confirmado_brl = m_brl
    req.discrepancia_confirmacion = discrepancia
    req.fecha_confirmacion = datetime.now(timezone.utc)
    await db.flush()

    db.add(CashRegisterMovement(
        company_id=req.company_id,
        register_id=req.register_id,
        tipo="retiro",
        monto=m_pyg,
        moneda="PYG",
        fecha=datetime.now(timezone.utc),
        observaciones=f"Retiro confirmado, sesión {req.session_id}" + (f" — {req.observaciones}" if req.observaciones else ""),
    ))
    db.add(VaultEntry(
        company_id=req.company_id,
        branch_id=register.branch_id if register else None,
        origen="cash_drop",
        monto_pyg=m_pyg,
        monto_usd=m_usd,
        monto_brl=m_brl,
        estado="en_boveda",
        registrado_por=uuid.UUID(confirmado_por),
        observaciones="Discrepancia con lo declarado por la cajera en el retiro" if discrepancia else None,
    ))
    await db.flush()
    await db.refresh(req)
    return req


async def reject_cash_drop_request(db: AsyncSession, request_id: str, company_id: str, motivo: str) -> CashDropRequest | None:
    result = await db.execute(
        select(CashDropRequest).where(CashDropRequest.id == uuid.UUID(request_id), CashDropRequest.company_id == uuid.UUID(company_id))
    )
    req = result.scalar_one_or_none()
    if not req or req.estado != "pendiente":
        return None
    req.estado = "rechazado"
    req.motivo_rechazo = motivo
    req.fecha_confirmacion = datetime.now(timezone.utc)
    await db.flush()
    await db.refresh(req)
    return req


async def void_confirmed_cash_drop(
    db: AsyncSession, request_id: str, company_id: str, anulado_por: str, anulado_por_nombre: str, motivo: str,
) -> CashDropRequest | str | None:
    """Antes, un retiro YA confirmado por un supervisor (con monto mal
    contado, o cargado por error) no tenia forma de deshacerse -- ni la
    CashRegisterMovement ni la VaultEntry que genero confirm_cash_drop_request
    podian anularse, solo corrigiendose a mano en la base. Requiere el mismo
    nivel de autorizacion que confirmar (admin/supervisor), deja el monto
    fuera del saldo de boveda (VaultEntry.estado deja de ser 'en_boveda') y
    dos asientos nuevos (uno en cada ledger) documentando la anulacion en
    vez de borrar el rastro de lo que paso."""
    user_result = await db.execute(select(User).where(User.id == uuid.UUID(anulado_por)))
    supervisor = user_result.scalar_one_or_none()
    if not supervisor or not supervisor.activo or (supervisor.rol not in ("admin", "supervisor") and not supervisor.is_superadmin):
        return "forbidden"

    result = await db.execute(
        select(CashDropRequest)
        .where(CashDropRequest.id == uuid.UUID(request_id), CashDropRequest.company_id == uuid.UUID(company_id))
        .with_for_update()
    )
    req = result.scalar_one_or_none()
    if not req or req.estado != "confirmado":
        return None

    vault_result = await db.execute(
        select(VaultEntry).where(
            VaultEntry.company_id == req.company_id,
            VaultEntry.origen == "cash_drop",
            VaultEntry.estado == "en_boveda",
            VaultEntry.monto_pyg == req.monto_confirmado_pyg,
        ).order_by(VaultEntry.created_at.desc()).limit(1)
    )
    vault_entry = vault_result.scalar_one_or_none()
    if vault_entry:
        vault_entry.estado = "anulado"
        vault_entry.observaciones = f"{vault_entry.observaciones + ' -- ' if vault_entry.observaciones else ''}Anulado por {anulado_por_nombre}: {motivo}"

    req.estado = "anulado"
    req.observaciones = f"{req.observaciones + ' -- ' if req.observaciones else ''}ANULADO por {anulado_por_nombre}: {motivo}"

    db.add(CashRegisterMovement(
        company_id=req.company_id,
        register_id=req.register_id,
        tipo="retiro_anulado",
        monto=req.monto_confirmado_pyg or req.monto_pyg,
        moneda="PYG",
        fecha=datetime.now(timezone.utc),
        observaciones=f"Anulacion de retiro confirmado, sesion {req.session_id} -- {motivo}",
    ))
    await db.flush()
    await db.refresh(req)
    return req


# ── Entregas de efectivo (custodia cajera -> supervisor) ────────────────

async def list_pending_handoffs(db: AsyncSession, company_id: str, estado: str | None = None, limit: int = 100) -> list[dict]:
    """Pese al nombre (mantenido por compatibilidad), lista TODAS las entregas
    por defecto, no solo las pendientes — antes una entrega confirmada
    desaparecia de la lista sin dejar ningun registro visible.

    Antes resolvia session_id -> register_nombre con 2 queries POR FILA (N+1
    real, ~100 queries para 50 entregas) -- con la pantalla de supervisor
    consultando esto cada 15s, el pool de conexiones se agotaba y algunas
    llamadas volvian 500. Se resuelve con un join en batch, una sola vuelta."""
    query = select(CashHandoff).where(CashHandoff.company_id == uuid.UUID(company_id))
    if estado:
        query = query.where(CashHandoff.estado == estado)
    query = query.order_by(CashHandoff.created_at.desc()).limit(limit)
    result = await db.execute(query)
    handoffs = list(result.scalars().all())

    session_ids = {h.session_id for h in handoffs if h.session_id}
    register_by_session: dict = {}
    if session_ids:
        rows = await db.execute(
            select(CashSession.id, CashRegister.nombre)
            .join(CashRegister, CashRegister.id == CashSession.register_id)
            .where(CashSession.id.in_(session_ids))
        )
        register_by_session = {sid: nombre for sid, nombre in rows.all()}

    out = []
    for h in handoffs:
        register_nombre = register_by_session.get(h.session_id)
        out.append({
            "id": str(h.id),
            "session_id": str(h.session_id),
            "register_nombre": register_nombre,
            "entregado_por_nombre": h.entregado_por_nombre,
            "recibido_por_nombre": h.recibido_por_nombre,
            "monto_pyg": float(h.monto_pyg),
            "monto_usd": float(h.monto_usd or 0),
            "monto_brl": float(h.monto_brl or 0),
            "monto_confirmado_pyg": float(h.monto_confirmado_pyg) if h.monto_confirmado_pyg is not None else None,
            "monto_confirmado_usd": float(h.monto_confirmado_usd) if h.monto_confirmado_usd is not None else None,
            "monto_confirmado_brl": float(h.monto_confirmado_brl) if h.monto_confirmado_brl is not None else None,
            "discrepancia_confirmacion": h.discrepancia_confirmacion,
            "requiere_revision": h.requiere_revision,
            "estado": h.estado,
            "created_at": h.created_at.isoformat(),
            "fecha_confirmacion": h.fecha_confirmacion.isoformat() if h.fecha_confirmacion else None,
        })
    return out


async def confirm_handoff(
    db: AsyncSession, handoff_id: str, company_id: str, recibido_por: str, recibido_por_nombre: str,
    monto_confirmado_pyg: Decimal | None = None, monto_confirmado_usd: Decimal | None = None,
    monto_confirmado_brl: Decimal | None = None,
) -> CashHandoff | str | None:
    """El supervisor confirma que recibió el efectivo de la cajera — con su
    propio recuento independiente (no solo aceptar el numero de la cajera),
    que es el control real de doble conteo en el traspaso. A partir de aca la
    responsabilidad del dinero es de tesoreria/boveda, no de la cajera — y se
    genera la entrada real en boveda (antes no existia ningun vinculo).

    Retorna None si no se encontro / ya estaba confirmada / no pertenece a la
    empresa. Retorna "forbidden" (string) si quien confirma no tiene nivel de
    supervisor — se verifica de nuevo aca ademas de en verify-supervisor, para
    que este endpoint no dependa unicamente de que el frontend haya llamado
    a ese paso antes."""
    user_result = await db.execute(select(User).where(User.id == uuid.UUID(recibido_por)))
    supervisor = user_result.scalar_one_or_none()
    if not supervisor or not supervisor.activo or (supervisor.rol not in ("admin", "supervisor") and not supervisor.is_superadmin):
        return "forbidden"

    # FOR UPDATE: dos supervisores confirmando el mismo traspaso casi a la
    # vez no deben generar dos VaultEntry para el mismo efectivo contado una
    # sola vez -- el segundo espera, relee el estado ya "confirmado" y sale
    # por el mismo camino de "ya estaba confirmada" de siempre.
    result = await db.execute(
        select(CashHandoff)
        .where(CashHandoff.id == uuid.UUID(handoff_id), CashHandoff.company_id == uuid.UUID(company_id))
        .with_for_update()
    )
    handoff = result.scalar_one_or_none()
    if not handoff or handoff.estado != "pendiente":
        return None

    session_result = await db.execute(select(CashSession).where(CashSession.id == handoff.session_id))
    session_obj = session_result.scalar_one_or_none()
    branch_id = None
    if session_obj:
        reg_result = await db.execute(select(CashRegister).where(CashRegister.id == session_obj.register_id))
        reg = reg_result.scalar_one_or_none()
        branch_id = reg.branch_id if reg else None

    m_pyg = monto_confirmado_pyg if monto_confirmado_pyg is not None else handoff.monto_pyg
    m_usd = monto_confirmado_usd if monto_confirmado_usd is not None else (handoff.monto_usd or Decimal("0"))
    m_brl = monto_confirmado_brl if monto_confirmado_brl is not None else (handoff.monto_brl or Decimal("0"))
    discrepancia = bool(m_pyg != handoff.monto_pyg or m_usd != (handoff.monto_usd or Decimal("0")) or m_brl != (handoff.monto_brl or Decimal("0")))

    handoff.estado = "confirmado"
    handoff.recibido_por = uuid.UUID(recibido_por)
    handoff.recibido_por_nombre = recibido_por_nombre
    handoff.monto_confirmado_pyg = m_pyg
    handoff.monto_confirmado_usd = m_usd
    handoff.monto_confirmado_brl = m_brl
    handoff.discrepancia_confirmacion = discrepancia
    handoff.fecha_confirmacion = datetime.now(timezone.utc)
    await db.flush()

    # La boveda registra lo que el supervisor efectivamente contó recibir, no
    # lo que la cajera declaró — si hay discrepancia, ese es el monto real
    # que entra a custodia de tesoreria.
    db.add(VaultEntry(
        company_id=handoff.company_id,
        branch_id=branch_id,
        origen="entrega_cajero",
        handoff_id=handoff.id,
        monto_pyg=m_pyg,
        monto_usd=m_usd,
        monto_brl=m_brl,
        estado="en_boveda",
        registrado_por=uuid.UUID(recibido_por),
        observaciones="Discrepancia con lo declarado por la cajera en la entrega" if discrepancia else None,
    ))
    await db.flush()
    await db.refresh(handoff)
    return handoff


# ── Bóveda central ────────────────────────────────────────────────────

async def get_vault_dashboard(db: AsyncSession, company_id: str, fecha_corte: date | None = None) -> dict:
    cid = uuid.UUID(company_id)
    today = date.today()
    is_snapshot = bool(fecha_corte and fecha_corte < today)

    if is_snapshot:
        from zoneinfo import ZoneInfo
        cutoff_dt = datetime(
            fecha_corte.year, fecha_corte.month, fecha_corte.day, 23, 59, 59,
            tzinfo=ZoneInfo("America/Asuncion"),
        ).astimezone(timezone.utc)

        en_boveda = await db.execute(
            select(
                func.coalesce(func.sum(VaultEntry.monto_pyg), 0),
                func.coalesce(func.sum(VaultEntry.monto_usd), 0),
                func.coalesce(func.sum(VaultEntry.monto_brl), 0),
                func.count(),
            ).where(
                VaultEntry.company_id == cid,
                VaultEntry.created_at <= cutoff_dt,
                or_(
                    VaultEntry.estado == "en_boveda",
                    and_(VaultEntry.estado == "depositado", VaultEntry.fecha_deposito > cutoff_dt),
                ),
            )
        )
        pyg, usd, brl, cantidad = en_boveda.first()

        en_custodia = await db.execute(
            select(func.coalesce(func.sum(VaultEntry.monto_pyg), 0))
            .where(VaultEntry.company_id == cid, VaultEntry.estado == "custodia_supervisor", VaultEntry.created_at <= cutoff_dt)
        )
        saldo_custodia = en_custodia.scalar() or 0

        en_transito = await db.execute(
            select(func.coalesce(func.sum(VaultEntry.monto_pyg), 0))
            .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_transito", VaultEntry.created_at <= cutoff_dt)
        )
        saldo_transito = en_transito.scalar() or 0
    else:
        en_boveda = await db.execute(
            select(
                func.coalesce(func.sum(VaultEntry.monto_pyg), 0),
                func.coalesce(func.sum(VaultEntry.monto_usd), 0),
                func.coalesce(func.sum(VaultEntry.monto_brl), 0),
                func.count(),
            ).where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda")
        )
        pyg, usd, brl, cantidad = en_boveda.first()

        # Custodia y Tránsito
        en_custodia = await db.execute(
            select(func.coalesce(func.sum(VaultEntry.monto_pyg), 0))
            .where(VaultEntry.company_id == cid, VaultEntry.estado == "custodia_supervisor")
        )
        saldo_custodia = en_custodia.scalar() or 0

        en_transito = await db.execute(
            select(func.coalesce(func.sum(VaultEntry.monto_pyg), 0))
            .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_transito")
        )
        saldo_transito = en_transito.scalar() or 0

    pendientes = await list_pending_handoffs(db, company_id, estado="pendiente")
    retiros_pendientes = await list_cash_drop_requests(db, company_id, estado="pendiente")

    # Remitos en tránsito
    remitos_res = await db.execute(
        select(TreasuryRemittance)
        .where(TreasuryRemittance.company_id == cid, TreasuryRemittance.estado == "en_transito")
        .order_by(TreasuryRemittance.created_at.desc())
    )
    remitos_transito = [
        {
            "id": str(r.id),
            "numero": r.numero,
            "supervisor_nombre": r.supervisor_nombre,
            "total_sobres": r.total_sobres,
            "total_pyg": float(r.total_pyg),
            "total_usd": float(r.total_usd or 0),
            "total_brl": float(r.total_brl or 0),
            "fecha_envio": r.fecha_envio.isoformat() if r.fecha_envio else None,
            "observaciones": r.observaciones,
        }
        for r in remitos_res.scalars().all()
    ]

    ultimos_result = await db.execute(
        select(VaultEntry).where(VaultEntry.company_id == cid).order_by(VaultEntry.created_at.desc()).limit(20)
    )
    ultimos = [
        {
            "id": str(v.id), "origen": v.origen, "monto_pyg": float(v.monto_pyg),
            "monto_usd": float(v.monto_usd or 0), "monto_brl": float(v.monto_brl or 0),
            "estado": v.estado, "created_at": v.created_at.isoformat(),
            "fecha_deposito": v.fecha_deposito.isoformat() if v.fecha_deposito else None,
        }
        for v in ultimos_result.scalars().all()
    ]

    return {
        "saldo_en_boveda_pyg": float(pyg), "saldo_en_boveda_usd": float(usd), "saldo_en_boveda_brl": float(brl),
        "saldo_en_custodia_supervisor_pyg": float(saldo_custodia),
        "saldo_en_transito_pyg": float(saldo_transito),
        "entradas_en_boveda": int(cantidad),
        "entregas_pendientes": len(pendientes),
        "entregas_pendientes_detalle": pendientes,
        "retiros_pendientes": len(retiros_pendientes),
        "retiros_pendientes_detalle": retiros_pendientes,
        "remitos_pendientes": len(remitos_transito),
        "remitos_pendientes_detalle": remitos_transito,
        "movimientos_recientes": ultimos,
    }



async def list_vault_entries(db: AsyncSession, company_id: str, estado: str | None = None) -> list[dict]:
    query = select(VaultEntry).where(VaultEntry.company_id == uuid.UUID(company_id))
    if estado:
        query = query.where(VaultEntry.estado == estado)
    query = query.order_by(VaultEntry.created_at.desc())
    result = await db.execute(query)
    return [
        {
            "id": str(v.id), "origen": v.origen, "monto_pyg": float(v.monto_pyg),
            "monto_usd": float(v.monto_usd or 0), "monto_brl": float(v.monto_brl or 0),
            "estado": v.estado, "bank_transaction_id": str(v.bank_transaction_id) if v.bank_transaction_id else None,
            "created_at": v.created_at.isoformat(),
        }
        for v in result.scalars().all()
    ]


async def deposit_vault_entries(db: AsyncSession, company_id: str, entry_ids: list[str], bank_transaction_id: str | None, user_id: str | None) -> int:
    """Marca un lote de entradas de boveda como depositadas — el cierre del
    ciclo cajera -> boveda -> banco. Enlazarlas con un bank_transaction real
    es opcional (se puede hacer despues via conciliacion en Bancos)."""
    result = await db.execute(
        select(VaultEntry).where(VaultEntry.id.in_([uuid.UUID(i) for i in entry_ids]), VaultEntry.company_id == uuid.UUID(company_id))
    )
    entries = list(result.scalars().all())
    count = 0
    for e in entries:
        if e.estado != "en_boveda":
            continue
        if (e.monto_brl and e.monto_brl > 0) or (e.monto_usd and e.monto_usd > 0):
            db.add(VaultEntry(
                company_id=uuid.UUID(company_id),
                branch_id=e.branch_id,
                origen=e.origen,
                handoff_id=e.handoff_id,
                monto_pyg=Decimal("0"),
                monto_usd=e.monto_usd or Decimal("0"),
                monto_brl=e.monto_brl or Decimal("0"),
                estado="en_boveda",
                registrado_por=e.registrado_por,
                observaciones=f"Remanente divisa en bóveda tras depósito de lote en PYG (Ref: {e.id})",
            ))
            e.monto_brl = Decimal("0")
            e.monto_usd = Decimal("0")
        e.estado = "depositado"
        e.fecha_deposito = datetime.now(timezone.utc)
        e.bank_transaction_id = uuid.UUID(bank_transaction_id) if bank_transaction_id else None
        e.registrado_por = uuid.UUID(user_id) if user_id else e.registrado_por
        count += 1
    await db.flush()
    return count


# ── Doble aprobación en depósitos grandes a bóveda ───────────────────────
#
# Umbral a partir del cual un depósito a bóveda no se ejecuta de un solo
# paso: queda retenido hasta que Supervisor Y Gerente aprueben (mismo
# patrón que credit_accounts y la corrección de saldo de Bancos). Valor
# inicial razonable, ajustable — no hay un umbral "correcto" único, solo
# uno que empieza a exigir un segundo par de ojos en montos grandes.
VAULT_DEPOSIT_APPROVAL_THRESHOLD = Decimal("10000000")


async def request_or_execute_vault_deposit(
    db: AsyncSession, company_id: str, entry_ids: list[str], bank_transaction_id: str | None, user_id: str | None,
) -> dict:
    result = await db.execute(
        select(VaultEntry).where(
            VaultEntry.id.in_([uuid.UUID(i) for i in entry_ids]),
            VaultEntry.company_id == uuid.UUID(company_id),
            VaultEntry.estado == "en_boveda",
        )
    )
    entries = list(result.scalars().all())
    if not entries:
        return {"error": "Ninguna de las entradas seleccionadas está disponible para depositar"}

    monto_total = sum((e.monto_pyg for e in entries), Decimal("0"))

    if monto_total <= VAULT_DEPOSIT_APPROVAL_THRESHOLD:
        count = await deposit_vault_entries(db, company_id, [str(e.id) for e in entries], bank_transaction_id, user_id)
        return {"deposited": True, "depositadas": count}

    request = VaultDepositApprovalRequest(
        company_id=uuid.UUID(company_id),
        entry_ids=[e.id for e in entries],
        monto_total_pyg=monto_total,
        solicitado_por=uuid.UUID(user_id) if user_id else None,
    )
    db.add(request)
    await db.flush()
    await db.refresh(request)
    return {"pending_approval": True, "request_id": str(request.id), "monto_total_pyg": float(monto_total)}


async def list_vault_deposit_approvals(db: AsyncSession, company_id: str, estado: str | None = "pendiente") -> list[dict]:
    query = select(VaultDepositApprovalRequest).where(VaultDepositApprovalRequest.company_id == uuid.UUID(company_id))
    if estado:
        query = query.where(VaultDepositApprovalRequest.estado == estado)
    query = query.order_by(VaultDepositApprovalRequest.created_at.desc())
    result = await db.execute(query)
    return [
        {
            "id": str(r.id),
            "entry_ids": [str(i) for i in r.entry_ids],
            "monto_total_pyg": float(r.monto_total_pyg),
            "estado": r.estado,
            "aprobado_supervisor_id": str(r.aprobado_supervisor_id) if r.aprobado_supervisor_id else None,
            "aprobado_gerente_id": str(r.aprobado_gerente_id) if r.aprobado_gerente_id else None,
            "created_at": r.created_at.isoformat(),
        }
        for r in result.scalars().all()
    ]


async def approve_vault_deposit(db: AsyncSession, request_id: str, company_id: str, user_id: str, tenant_id: str) -> dict:
    from api.src.rbac.service import get_user_roles

    # FOR UPDATE: dos aprobadores del mismo rol llenando el mismo slot casi
    # a la vez (ej. dos Gerentes) no deben poder pisarse el id el uno al
    # otro -- el segundo espera, relee el slot ya lleno y no vuelve a
    # sobreescribirlo (el UPDATE por PK de SQLAlchemy no distinguia esto).
    result = await db.execute(
        select(VaultDepositApprovalRequest).where(
            VaultDepositApprovalRequest.id == uuid.UUID(request_id),
            VaultDepositApprovalRequest.company_id == uuid.UUID(company_id),
        ).with_for_update()
    )
    request = result.scalar_one_or_none()
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}

    uid = uuid.UUID(user_id)
    roles = {r["role_name"] for r in await get_user_roles(db, uid, uuid.UUID(tenant_id))}

    # Un solo llamado llena UN solo slot. Ademas de exigir que el slot este
    # vacio, se exige que la OTRA persona (si ya aprobo) no sea la misma —
    # sin este segundo chequeo, alguien con Supervisor+Gerente podria
    # llenar los dos slots solo con roles, sin que importe el orden.
    filled_now = None
    if "Supervisor" in roles and not request.aprobado_supervisor_id and request.aprobado_gerente_id != uid:
        request.aprobado_supervisor_id = uid
        request.aprobado_supervisor_at = datetime.now(timezone.utc)
        filled_now = "supervisor"
    elif "Gerente" in roles and not request.aprobado_gerente_id and request.aprobado_supervisor_id != uid:
        request.aprobado_gerente_id = uid
        request.aprobado_gerente_at = datetime.now(timezone.utc)
        filled_now = "gerente"

    if not filled_now:
        return {"error": "No autorizado: se requiere rol Supervisor o Gerente, y tiene que ser una persona distinta a quien ya aprobó"}

    await db.flush()

    completo = bool(request.aprobado_supervisor_id and request.aprobado_gerente_id)
    if completo:
        request.estado = "aprobado"
        await deposit_vault_entries(db, company_id, [str(i) for i in request.entry_ids], None, user_id)
        await db.flush()

    await db.refresh(request)
    return {"success": True, "completo": completo, "request_id": str(request.id)}


async def reject_vault_deposit(db: AsyncSession, request_id: str, company_id: str, user_id: str, tenant_id: str, motivo: str) -> dict:
    from api.src.rbac.service import get_user_roles

    result = await db.execute(
        select(VaultDepositApprovalRequest).where(
            VaultDepositApprovalRequest.id == uuid.UUID(request_id),
            VaultDepositApprovalRequest.company_id == uuid.UUID(company_id),
        ).with_for_update()
    )
    request = result.scalar_one_or_none()
    if not request:
        return {"error": "Solicitud no encontrada"}
    if request.estado != "pendiente":
        return {"error": f"La solicitud ya está en estado '{request.estado}'"}

    roles = {r["role_name"] for r in await get_user_roles(db, uuid.UUID(user_id), uuid.UUID(tenant_id))}
    if "Supervisor" not in roles and "Gerente" not in roles:
        return {"error": "No autorizado: se requiere rol Supervisor o Gerente"}

    request.estado = "rechazado"
    request.rechazado_por = uuid.UUID(user_id)
    request.rechazado_at = datetime.now(timezone.utc)
    request.rechazado_motivo = motivo
    await db.flush()
    await db.refresh(request)
    return {"success": True}


# ── Remitos de Supervisión a Tesorería / Bóveda Central ─────────────────

async def _get_handoffs_metadata_map(db: AsyncSession, handoff_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, str]]:
    """Carga metadatos de cajero, caja y código para una lista de entregas de caja en una sola consulta batch."""
    if not handoff_ids:
        return {}
    q = (
        select(
            CashHandoff.id,
            CashSession.cajero_nombre,
            CashRegister.nombre,
            CashRegister.codigo,
        )
        .outerjoin(CashSession, CashSession.id == CashHandoff.session_id)
        .outerjoin(CashRegister, CashRegister.id == CashSession.register_id)
        .where(CashHandoff.id.in_(handoff_ids))
    )
    res = await db.execute(q)
    return {
        row[0]: {
            "cajero_nombre": row[1] or "—",
            "caja_nombre": row[2] or "Caja Principal",
            "caja_codigo": row[3] or "—",
        }
        for row in res.all()
    }


async def list_supervisor_pending_sobres(db: AsyncSession, company_id: str, supervisor_id: str | None = None) -> list[dict]:
    cid = uuid.UUID(company_id)
    # Buscamos VaultEntry en estado "custodia_supervisor" o "en_boveda" (no asignadas a remitos)
    query = select(VaultEntry).where(
        VaultEntry.company_id == cid,
        VaultEntry.estado.in_(["custodia_supervisor", "en_boveda"]),
    ).order_by(VaultEntry.created_at.desc())

    res = await db.execute(query)
    entries = list(res.scalars().all())

    # Excluir entradas que ya pertenecen a un remito
    rem_items_res = await db.execute(
        select(TreasuryRemittanceItem.vault_entry_id).where(TreasuryRemittanceItem.vault_entry_id.isnot(None))
    )
    used_entry_ids = set(rem_items_res.scalars().all())

    available = [e for e in entries if e.id not in used_entry_ids]

    # Pre-cargar metadatos de cajas y cajeros para todos los sobres (anti-N+1)
    handoff_ids = [e.handoff_id for e in available if e.handoff_id]
    handoff_map = await _get_handoffs_metadata_map(db, handoff_ids)

    results = []
    for e in available:
        tipo_lbl = "sangria" if e.origen == "cash_drop" else ("cierre_turno" if e.origen == "entrega_cajero" else e.origen)
        h_info = handoff_map.get(e.handoff_id, {})
        caja_nombre = h_info.get("caja_nombre", "Caja Principal")
        caja_codigo = h_info.get("caja_codigo", "—")
        cajero_nombre = h_info.get("cajero_nombre", "—")

        results.append({
            "id": str(e.id),
            "tipo_sobre": tipo_lbl,
            "origen": e.origen,
            "monto_pyg": float(e.monto_pyg),
            "monto_usd": float(e.monto_usd or 0),
            "monto_brl": float(e.monto_brl or 0),
            "caja_nombre": caja_nombre,
            "caja_codigo": caja_codigo,
            "cajero_nombre": cajero_nombre,
            "observaciones": e.observaciones,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        })
    return results


async def create_treasury_remittance(
    db: AsyncSession,
    company_id: str,
    supervisor_id: str,
    supervisor_nombre: str,
    item_ids: list[str],
    observaciones: str | None = None,
) -> dict:
    cid = uuid.UUID(company_id)
    sid = uuid.UUID(supervisor_id)
    e_uuids = [uuid.UUID(i) for i in item_ids]

    entries_res = await db.execute(
        select(VaultEntry).where(VaultEntry.id.in_(e_uuids), VaultEntry.company_id == cid)
    )
    entries = list(entries_res.scalars().all())
    if not entries:
        raise ValueError("No se encontraron sobres válidos para incluir en el remito")

    # Generar correlativo REM-YYYYMMDD-XXXX
    today_str = datetime.now(timezone.utc).strftime("%Y%m%d")
    prefix = f"REM-{today_str}-"
    count_res = await db.execute(
        select(func.count()).select_from(TreasuryRemittance).where(
            TreasuryRemittance.company_id == cid,
            TreasuryRemittance.numero.like(f"{prefix}%"),
        )
    )
    count_today = count_res.scalar() or 0
    numero = f"{prefix}{count_today + 1:04d}"

    tot_pyg = sum((e.monto_pyg for e in entries), Decimal("0"))
    tot_usd = sum((e.monto_usd or 0 for e in entries), Decimal("0"))
    tot_brl = sum((e.monto_brl or 0 for e in entries), Decimal("0"))

    remittance = TreasuryRemittance(
        company_id=cid,
        numero=numero,
        supervisor_id=sid,
        supervisor_nombre=supervisor_nombre,
        estado="en_transito",
        total_sobres=len(entries),
        total_pyg=tot_pyg,
        total_usd=tot_usd,
        total_brl=tot_brl,
        fecha_envio=datetime.now(timezone.utc),
        observaciones=observaciones,
    )
    db.add(remittance)
    await db.flush()
    await db.refresh(remittance)

    # Pre-cargar metadatos de cajas y cajeros para todos los sobres del remito (anti-N+1)
    handoff_ids = [e.handoff_id for e in entries if e.handoff_id]
    handoff_map = await _get_handoffs_metadata_map(db, handoff_ids)

    for e in entries:
        tipo_lbl = "sangria" if e.origen == "cash_drop" else ("cierre_turno" if e.origen == "entrega_cajero" else e.origen)
        h_info = handoff_map.get(e.handoff_id, {})
        caja_nombre = h_info.get("caja_nombre", "Caja Principal")
        caja_codigo = h_info.get("caja_codigo", "—")
        cajero_nombre = h_info.get("cajero_nombre", "—")

        it = TreasuryRemittanceItem(
            remittance_id=remittance.id,
            tipo_sobre=tipo_lbl,
            referencia_id=e.handoff_id,
            vault_entry_id=e.id,
            caja_codigo=caja_codigo,
            caja_nombre=caja_nombre,
            cajero_nombre=cajero_nombre,
            monto_pyg=e.monto_pyg,
            monto_usd=e.monto_usd or 0,
            monto_brl=e.monto_brl or 0,
            verificado_tesoreria=False,
            observaciones=e.observaciones,
        )
        db.add(it)
        e.estado = "en_transito"

    await db.flush()
    await db.refresh(remittance)
    return await get_treasury_remittance(db, company_id, str(remittance.id))


async def list_treasury_remittances(db: AsyncSession, company_id: str, estado: str | None = None) -> list[dict]:
    cid = uuid.UUID(company_id)
    query = select(TreasuryRemittance).where(TreasuryRemittance.company_id == cid)
    if estado:
        query = query.where(TreasuryRemittance.estado == estado)
    query = query.order_by(TreasuryRemittance.created_at.desc())

    res = await db.execute(query)
    remittances = list(res.scalars().all())

    return [
        {
            "id": str(r.id),
            "company_id": str(r.company_id),
            "numero": r.numero,
            "supervisor_id": str(r.supervisor_id),
            "supervisor_nombre": r.supervisor_nombre,
            "tesorero_id": str(r.tesorero_id) if r.tesorero_id else None,
            "tesorero_nombre": r.tesorero_nombre,
            "estado": r.estado,
            "total_sobres": r.total_sobres,
            "total_pyg": float(r.total_pyg),
            "total_usd": float(r.total_usd or 0),
            "total_brl": float(r.total_brl or 0),
            "fecha_envio": r.fecha_envio.isoformat() if r.fecha_envio else None,
            "fecha_recepcion": r.fecha_recepcion.isoformat() if r.fecha_recepcion else None,
            "observaciones": r.observaciones,
            "created_at": r.created_at.isoformat(),
            "updated_at": r.updated_at.isoformat(),
        }
        for r in remittances
    ]


async def get_treasury_remittance(db: AsyncSession, company_id: str, remittance_id: str) -> dict | None:
    cid = uuid.UUID(company_id)
    rid = uuid.UUID(remittance_id)

    r_res = await db.execute(
        select(TreasuryRemittance).where(TreasuryRemittance.id == rid, TreasuryRemittance.company_id == cid)
    )
    r = r_res.scalar_one_or_none()
    if not r:
        return None

    items_res = await db.execute(
        select(TreasuryRemittanceItem).where(TreasuryRemittanceItem.remittance_id == rid).order_by(TreasuryRemittanceItem.created_at.asc())
    )
    items = list(items_res.scalars().all())

    # Mapear session_id para cada sobre si viene de CashHandoff o CashDrop
    handoff_ids = [it.referencia_id for it in items if it.referencia_id and it.tipo_sobre == "cierre_turno"]
    drop_ids = [it.referencia_id for it in items if it.referencia_id and it.tipo_sobre == "sangria"]
    session_map: dict[uuid.UUID, str] = {}
    if handoff_ids:
        h_res = await db.execute(select(CashHandoff.id, CashHandoff.session_id).where(CashHandoff.id.in_(handoff_ids)))
        for hid, sid in h_res.all():
            session_map[hid] = str(sid)
    if drop_ids:
        d_res = await db.execute(select(CashDropRequest.id, CashDropRequest.session_id).where(CashDropRequest.id.in_(drop_ids)))
        for did, sid in d_res.all():
            session_map[did] = str(sid)

    return {
        "id": str(r.id),
        "company_id": str(r.company_id),
        "numero": r.numero,
        "supervisor_id": str(r.supervisor_id),
        "supervisor_nombre": r.supervisor_nombre,
        "tesorero_id": str(r.tesorero_id) if r.tesorero_id else None,
        "tesorero_nombre": r.tesorero_nombre,
        "estado": r.estado,
        "total_sobres": r.total_sobres,
        "total_pyg": float(r.total_pyg),
        "total_usd": float(r.total_usd or 0),
        "total_brl": float(r.total_brl or 0),
        "fecha_envio": r.fecha_envio.isoformat() if r.fecha_envio else None,
        "fecha_recepcion": r.fecha_recepcion.isoformat() if r.fecha_recepcion else None,
        "observaciones": r.observaciones,
        "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
        "items": [
            {
                "id": str(it.id),
                "remittance_id": str(it.remittance_id),
                "tipo_sobre": it.tipo_sobre,
                "referencia_id": str(it.referencia_id) if it.referencia_id else None,
                "session_id": session_map.get(it.referencia_id) if it.referencia_id else None,
                "vault_entry_id": str(it.vault_entry_id) if it.vault_entry_id else None,
                "caja_codigo": it.caja_codigo,
                "caja_nombre": it.caja_nombre,
                "cajero_nombre": it.cajero_nombre,
                "monto_pyg": float(it.monto_pyg),
                "monto_usd": float(it.monto_usd or 0),
                "monto_brl": float(it.monto_brl or 0),
                "ticket_numero": it.ticket_numero,
                "verificado_tesoreria": it.verificado_tesoreria,
                "observaciones": it.observaciones,
                "created_at": it.created_at.isoformat(),
            }
            for it in items
        ],
    }


async def receive_treasury_remittance(
    db: AsyncSession,
    company_id: str,
    remittance_id: str,
    tesorero_id: str,
    tesorero_nombre: str,
    observaciones: str | None = None,
) -> dict:
    cid = uuid.UUID(company_id)
    rid = uuid.UUID(remittance_id)

    r_res = await db.execute(
        select(TreasuryRemittance).where(TreasuryRemittance.id == rid, TreasuryRemittance.company_id == cid)
    )
    rem = r_res.scalar_one_or_none()
    if not rem:
        raise ValueError("Remito no encontrado")

    if rem.estado == "recibido_en_boveda":
        return await get_treasury_remittance(db, company_id, remittance_id)

    rem.estado = "recibido_en_boveda"
    rem.tesorero_id = uuid.UUID(tesorero_id)
    rem.tesorero_nombre = tesorero_nombre
    rem.fecha_recepcion = datetime.now(timezone.utc)
    if observaciones:
        rem.observaciones = f"{rem.observaciones + ' -- ' if rem.observaciones else ''}{observaciones}"

    # Marcar items verificados y pasar VaultEntry a "en_boveda" (Consolidación definitiva)
    items_res = await db.execute(
        select(TreasuryRemittanceItem).where(TreasuryRemittanceItem.remittance_id == rid)
    )
    items = list(items_res.scalars().all())
    ve_ids = []
    for it in items:
        it.verificado_tesoreria = True
        if it.vault_entry_id:
            ve_ids.append(it.vault_entry_id)

    if ve_ids:
        await db.execute(
            update(VaultEntry)
            .where(VaultEntry.id.in_(ve_ids))
            .values(estado="en_boveda")
        )

    await db.flush()
    await db.refresh(rem)
    return await get_treasury_remittance(db, company_id, remittance_id)


async def deposit_vault_to_bank(
    db: AsyncSession,
    company_id: str,
    user_id: str | None,
    bank_account_id: str,
    entry_ids: list[str],
    numero_boleta: str,
    transportadora: str | None = None,
    fecha_deposito_str: str | None = None,
    observaciones: str | None = None,
) -> dict:
    cid = uuid.UUID(company_id)
    bid = uuid.UUID(bank_account_id)
    e_uuids = [uuid.UUID(i) for i in entry_ids]

    # 1. Verificar cuenta bancaria destino
    acc_res = await db.execute(select(BankAccount).where(BankAccount.id == bid, BankAccount.company_id == cid))
    acc = acc_res.scalar_one_or_none()
    if not acc:
        raise ValueError("Cuenta bancaria destino no encontrada")

    # 2. Verificar entradas en bóveda
    entries_res = await db.execute(
        select(VaultEntry).where(
            VaultEntry.id.in_(e_uuids),
            VaultEntry.company_id == cid,
            VaultEntry.estado == "en_boveda",
        )
    )
    entries = list(entries_res.scalars().all())
    if not entries:
        raise ValueError("Ninguna de las entradas seleccionadas está disponible en bóveda")

    tot_pyg = sum((e.monto_pyg for e in entries), Decimal("0"))

    # Fecha del depósito
    f_dep = date.today()
    if fecha_deposito_str:
        try:
            f_dep = date.fromisoformat(fecha_deposito_str.split("T")[0])
        except Exception:
            f_dep = date.today()

    # 3. Crear BankTransaction
    desc = f"Depósito Recaudación Bóveda - Boleta #{numero_boleta}" + (f" ({transportadora})" if transportadora else "")
    if observaciones:
        desc += f" - {observaciones}"

    bank_tx = BankTransaction(
        company_id=cid,
        bank_account_id=acc.id,
        fecha=f_dep,
        tipo="credito",
        monto=tot_pyg,
        moneda="PYG",
        categoria="deposito_recaudacion_caja",
        descripcion=desc,
        referencia=numero_boleta,
        conciliado=False,
    )
    db.add(bank_tx)
    await db.flush()
    await db.refresh(bank_tx)

    # 4. Acreditar saldo en la cuenta bancaria
    acc.saldo_actual = (acc.saldo_actual or Decimal("0")) + tot_pyg

    # 5. Marcar VaultEntry como depositado
    now_dt = datetime.now(timezone.utc)
    for e in entries:
        if (e.monto_brl and e.monto_brl > 0) or (e.monto_usd and e.monto_usd > 0):
            db.add(VaultEntry(
                company_id=cid,
                branch_id=e.branch_id,
                origen=e.origen,
                handoff_id=e.handoff_id,
                monto_pyg=Decimal("0"),
                monto_usd=e.monto_usd or Decimal("0"),
                monto_brl=e.monto_brl or Decimal("0"),
                estado="en_boveda",
                registrado_por=e.registrado_por,
                observaciones=f"Remanente divisa en bóveda tras depósito bancario en PYG Boleta #{numero_boleta}",
            ))
            e.monto_brl = Decimal("0")
            e.monto_usd = Decimal("0")
        e.estado = "depositado"
        e.fecha_deposito = now_dt
        e.bank_transaction_id = bank_tx.id
        if user_id:
            e.registrado_por = uuid.UUID(user_id)

    await db.flush()
    return {
        "success": True,
        "monto_total_pyg": float(tot_pyg),
        "entradas_depositadas": len(entries),
        "bank_transaction_id": str(bank_tx.id),
        "banco_nombre": acc.banco,
        "numero_cuenta": acc.numero_cuenta,
        "numero_boleta": numero_boleta,
    }


async def deposit_vault_amount_to_bank(
    db: AsyncSession,
    company_id: str,
    user_id: str | None,
    bank_account_id: str,
    monto_pyg: Decimal | float | int,
    numero_boleta: str,
    transportadora: str | None = None,
    fecha_deposito_str: str | None = None,
    observaciones: str | None = None,
) -> dict:
    cid = uuid.UUID(company_id)
    bid = uuid.UUID(bank_account_id)
    monto_dep = Decimal(str(monto_pyg))
    if monto_dep <= Decimal("0"):
        raise ValueError("El monto a depositar debe ser mayor a 0")

    # 1. Verificar cuenta bancaria destino
    acc_res = await db.execute(select(BankAccount).where(BankAccount.id == bid, BankAccount.company_id == cid))
    acc = acc_res.scalar_one_or_none()
    if not acc:
        raise ValueError("Cuenta bancaria destino no encontrada")

    # 2. Verificar saldo disponible en bóveda
    saldo_boveda_res = await db.execute(
        select(func.coalesce(func.sum(VaultEntry.monto_pyg), 0))
        .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda")
    )
    saldo_boveda = Decimal(str(saldo_boveda_res.scalar() or 0))
    if monto_dep > saldo_boveda:
        raise ValueError(
            f"El monto a depositar (₲ {monto_dep:,.0f}) supera el saldo disponible en bóveda (₲ {saldo_boveda:,.0f})"
        )

    # Fecha del depósito
    f_dep = date.today()
    if fecha_deposito_str:
        try:
            f_dep = date.fromisoformat(fecha_deposito_str.split("T")[0])
        except Exception:
            f_dep = date.today()

    # 3. Crear BankTransaction
    desc = f"Depósito Bóveda a Cuenta - Boleta #{numero_boleta}" + (f" ({transportadora})" if transportadora else "")
    if observaciones:
        desc += f" - {observaciones}"

    bank_tx = BankTransaction(
        company_id=cid,
        bank_account_id=acc.id,
        fecha=f_dep,
        tipo="credito",
        monto=monto_dep,
        moneda="PYG",
        categoria="deposito_recaudacion_caja",
        descripcion=desc,
        referencia=numero_boleta,
        conciliado=False,
    )
    db.add(bank_tx)
    await db.flush()
    await db.refresh(bank_tx)

    # 4. Acreditar saldo en la cuenta bancaria
    acc.saldo_actual = (acc.saldo_actual or Decimal("0")) + monto_dep

    # 5. Registrar salida en Libro Diario de Bóveda (CashRegisterMovement)
    reg_res = await db.execute(
        select(CashRegister).where(CashRegister.company_id == cid).order_by(CashRegister.activo.desc(), CashRegister.created_at.asc()).limit(1)
    )
    main_reg = reg_res.scalar_one_or_none()
    if main_reg:
        user_nombre = "Tesorería"
        if user_id:
            u_res = await db.execute(select(User).where(User.id == uuid.UUID(user_id)))
            u_obj = u_res.scalar_one_or_none()
            if u_obj:
                user_nombre = u_obj.nombre or u_obj.email or "Tesorería"

        db.add(CashRegisterMovement(
            company_id=cid,
            register_id=main_reg.id,
            tipo="retiro",
            monto=monto_dep,
            moneda="PYG",
            fecha=datetime.now(TZ_ASUNCION),
            usuario=user_nombre,
            observaciones=f"Depósito en {acc.banco} ({acc.numero_cuenta or 'Sin cuenta'}) — Boleta #{numero_boleta}" + (f" ({transportadora})" if transportadora else "") + (f" — {observaciones}" if observaciones else ""),
        ))

    # 6. Consumir entradas de bóveda FIFO (únicamente entradas con saldo en Guaraníes)
    entries_res = await db.execute(
        select(VaultEntry)
        .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda", VaultEntry.monto_pyg > 0)
        .order_by(VaultEntry.created_at.asc())
    )
    vault_entries = list(entries_res.scalars().all())

    now_dt = datetime.now(timezone.utc)
    remaining = monto_dep
    entradas_afectadas = 0

    for e in vault_entries:
        if remaining <= Decimal("0"):
            break
        entradas_afectadas += 1
        e_monto = Decimal(str(e.monto_pyg or 0))

        if e_monto <= remaining:
            # Si el sobre contenía Reales o Dólares, no se marcan como depositados en el banco
            if (e.monto_brl and e.monto_brl > 0) or (e.monto_usd and e.monto_usd > 0):
                db.add(VaultEntry(
                    company_id=cid,
                    branch_id=e.branch_id,
                    origen=e.origen,
                    handoff_id=e.handoff_id,
                    monto_pyg=e_monto,
                    monto_usd=Decimal("0"),
                    monto_brl=Decimal("0"),
                    estado="depositado",
                    bank_transaction_id=bank_tx.id,
                    fecha_deposito=now_dt,
                    registrado_por=uuid.UUID(user_id) if user_id else e.registrado_por,
                    observaciones=f"Depósito bancario PYG Boleta #{numero_boleta}",
                ))
                e.monto_pyg = Decimal("0")
                # e continúa en estado 'en_boveda' salvaguardando sus montos en BRL y USD
            else:
                e.estado = "depositado"
                e.fecha_deposito = now_dt
                e.bank_transaction_id = bank_tx.id
                if user_id:
                    e.registrado_por = uuid.UUID(user_id)
            remaining -= e_monto
        else:
            # Fraccionamiento: e_monto > remaining
            db.add(VaultEntry(
                company_id=cid,
                branch_id=e.branch_id,
                origen=e.origen,
                handoff_id=e.handoff_id,
                monto_pyg=remaining,
                monto_usd=Decimal("0"),
                monto_brl=Decimal("0"),
                estado="depositado",
                bank_transaction_id=bank_tx.id,
                fecha_deposito=now_dt,
                registrado_por=uuid.UUID(user_id) if user_id else e.registrado_por,
                observaciones=f"Depósito parcial bancario PYG Boleta #{numero_boleta}",
            ))
            e.monto_pyg = e_monto - remaining
            # e continúa en 'en_boveda' con su remanente en PYG y el 100% de sus Reales y Dólares intactos
            remaining = Decimal("0")
            break

    await db.flush()

    return {
        "success": True,
        "monto_total_pyg": float(monto_dep),
        "entradas_afectadas": entradas_afectadas,
        "saldo_restante_boveda_pyg": float(saldo_boveda - monto_dep),
        "bank_transaction_id": str(bank_tx.id),
        "banco_nombre": acc.banco,
        "numero_cuenta": acc.numero_cuenta,
        "numero_boleta": numero_boleta,
    }



# ── Datos para reportes PDF ────────────────────────────────────────────

async def get_arqueo_diario(db: AsyncSession, company_id: str, fecha_desde: date | datetime, fecha_hasta: date | datetime) -> list[dict]:
    py_tz = ZoneInfo("America/Asuncion")
    if isinstance(fecha_desde, date) and not isinstance(fecha_desde, datetime):
        fecha_desde = datetime.combine(fecha_desde, time.min, tzinfo=py_tz)
    elif isinstance(fecha_desde, datetime) and fecha_desde.tzinfo is None:
        fecha_desde = fecha_desde.replace(tzinfo=py_tz)

    if isinstance(fecha_hasta, date) and not isinstance(fecha_hasta, datetime):
        fecha_hasta = datetime.combine(fecha_hasta, time.max, tzinfo=py_tz)
    elif isinstance(fecha_hasta, datetime) and fecha_hasta.tzinfo is None:
        fecha_hasta = fecha_hasta.replace(tzinfo=py_tz)

    query = (
        select(CashSession, CashCount, CashRegister.nombre)
        .join(CashRegister, CashRegister.id == CashSession.register_id)
        .join(CashCount, CashCount.session_id == CashSession.id)
        .join(User, User.id == CashSession.user_id)
        .where(
            CashRegister.company_id == uuid.UUID(company_id),
            CashSession.estado.in_(["cerrada", "verificada"]),
            CashSession.id.not_in(LEGACY_SESSION_IDS),
            CashSession.fecha_apertura >= fecha_desde,
            CashSession.fecha_apertura <= fecha_hasta,
            or_(
                func.coalesce(
                    (
                        select(func.count(Sale.id))
                        .where(Sale.session_id == CashSession.id)
                        .scalar_subquery()
                    ),
                    0,
                ) > 0,
                func.extract("epoch", CashSession.fecha_cierre - CashSession.fecha_apertura) >= 120,
            ),
        )
        .order_by(CashSession.fecha_apertura.asc())
    )
    result = await db.execute(query)
    rows = result.all()
    if not rows:
        return []

    # 1. Obtener pagos reales registrados por el POS para todas las sesiones del período (fallback)
    session_ids = [session_obj.id for session_obj, _, _ in rows]
    payments_by_session: dict[uuid.UUID, dict] = {}
    adelantos_por_sesion: dict[tuple, float] = {}

    if session_ids:
        _prov_sql_ls = case((SalePayment.fecha >= literal_column(_DINELCO_DESDE_SQL), SalePayment.proveedor), else_=literal_column("NULL::varchar"))
        pay_query = (
            select(
                Sale.session_id,
                SalePayment.forma_pago,
                SalePayment.moneda,
                _prov_sql_ls,
                func.coalesce(func.sum(SalePayment.monto), 0).label("total_monto"),
            )
            .select_from(SalePayment)
            .join(Sale, Sale.id == SalePayment.sale_id)
            .where(
                Sale.session_id.in_(session_ids),
                Sale.estado.in_(["confirmado", "completada", "completado", "pagado"]),
            )
            .group_by(Sale.session_id, SalePayment.forma_pago, SalePayment.moneda, _prov_sql_ls)
        )
        pay_res = await db.execute(pay_query)
        adv_q = await db.execute(
            select(CashAdvance.session_id, CashAdvance.opcion, func.coalesce(func.sum(CashAdvance.monto), 0))
            .where(CashAdvance.session_id.in_(session_ids), CashAdvance.estado == "aprobado")
            .group_by(CashAdvance.session_id, CashAdvance.opcion)
        )
        adelantos_por_sesion = {(sid_, op_): float(m_ or 0) for sid_, op_, m_ in adv_q.all()}
        for sid, fp_raw, mon, prov_raw, monto in pay_res.all():
            if sid not in payments_by_session:
                payments_by_session[sid] = {
                    "bancard": Decimal("0"),
                    "dinelco": Decimal("0"),
                    "qr": Decimal("0"),
                    "pix": Decimal("0"),
                    "transferencia": Decimal("0"),
                    "extra_club": Decimal("0"),
                    "cheque": Decimal("0"),
                    "otro": Decimal("0"),
                    "efectivo_pyg": Decimal("0"),
                    "efectivo_brl": Decimal("0"),
                    "efectivo_usd": Decimal("0"),
                }
            fp = (fp_raw or "").upper()
            # Cobro hecho en Dinelco con voucher cargado a mano: el proveedor manda (si no, contaba como Bancard).
            if (prov_raw or "").lower() == "dinelco" and "EFECTIVO" not in fp and "DINELCO" not in fp:
                fp = f"DINELCO {fp}"
            m = Decimal(str(monto or 0))
            if "EFECTIVO" in fp:
                if mon == "BRL":
                    payments_by_session[sid]["efectivo_brl"] += m
                elif mon == "USD":
                    payments_by_session[sid]["efectivo_usd"] += m
                else:
                    payments_by_session[sid]["efectivo_pyg"] += m
            elif "DINELCO" in fp and "QR" not in fp:
                payments_by_session[sid]["dinelco"] += m
            elif any(t in fp for t in ["BANCARD", "TARJETA", "DEBITO", "CREDITO"]) and "QR" not in fp:
                payments_by_session[sid]["bancard"] += m
            elif "PIX" in fp:
                payments_by_session[sid]["pix"] += m
            elif "QR" in fp:
                payments_by_session[sid]["qr"] += m
            elif "TRANSFERENCIA" in fp or "TRANSF" in fp or "SIPAP" in fp:
                payments_by_session[sid]["transferencia"] += m
            elif "EXTRA_CLUB" in fp or "CLUB" in fp or "CREDITO_CLIENTE" in fp:
                payments_by_session[sid]["extra_club"] += m
            elif "CHEQUE" in fp or "VALE" in fp:
                payments_by_session[sid]["cheque"] += m
            else:
                payments_by_session[sid]["otro"] += m

    # 2. Reconciliaciones oficiales en paralelo con taxonomía canónica completa
    recon_tasks = [get_session_reconciliation_data(db, s_obj.id) for s_obj, _, _ in rows]
    recon_results = await asyncio.gather(*recon_tasks, return_exceptions=True)
    recon_by_session = {}
    for (s_obj, _, _), r in zip(rows, recon_results):
        if isinstance(r, dict):
            recon_by_session[s_obj.id] = r

    # 3. Entregas físicas a tesorería (CashHandoffs) para tomar valores auditados y confirmados en Bóveda
    handoff_res = await db.execute(
        select(CashHandoff)
        .where(CashHandoff.session_id.in_(session_ids))
        .order_by(CashHandoff.created_at.desc())
    )
    handoffs_by_session: dict[uuid.UUID, CashHandoff] = {}
    for h in handoff_res.scalars().all():
        if h.session_id not in handoffs_by_session:
            handoffs_by_session[h.session_id] = h

    out = []
    for session_obj, count, register_nombre in rows:
        pays = payments_by_session.get(session_obj.id, {})
        recon = recon_by_session.get(session_obj.id)
        handoff = handoffs_by_session.get(session_obj.id)

        tasa_brl = float(recon.get("tasa_brl") or 1130) if recon else 1130.0
        tasa_usd = float(recon.get("tasa_usd") or 5840) if recon else 5840.0

        is_verificada = session_obj.estado == "verificada" or (handoff and handoff.estado == "confirmado")
        tiene_confirmacion_tesoreria = handoff and handoff.monto_confirmado_pyg is not None

        # ── 1. Extraer desglose detallado canónico de recon ──
        ch_gs: dict[str, float] = {}
        ch_orig: dict[str, float] = {}
        if recon and recon.get("desglose_detallado"):
            for d in recon["desglose_detallado"]:
                k = d.get("clave")
                if k:
                    ch_gs[k] = float(d.get("monto_gs") or 0)
                    ch_orig[k] = float(d.get("monto_orig") or 0)

        # Retiros / Cash Drops confirmados
        d_pyg = float(recon.get("drops_pyg") or 0) if recon else 0.0
        d_brl = float(recon.get("drops_brl") or 0) if recon else 0.0
        d_usd = float(recon.get("drops_usd") or 0) if recon else 0.0
        total_drops_gs = float(recon.get("total_drops_gs") or 0) if recon else 0.0

        # Canales detallados reales
        m_bancard_deb = ch_gs.get("BANCARD_DEBITO", 0.0)
        m_bancard_cred = ch_gs.get("BANCARD_CREDITO", 0.0)
        m_bancard_qr = ch_gs.get("BANCARD_QR", 0.0)
        m_bancard_pix = ch_gs.get("BANCARD_PIX", 0.0)
        m_dinelco_deb = ch_gs.get("DINELCO_DEBITO", 0.0)
        m_dinelco_cred = ch_gs.get("DINELCO_CREDITO", 0.0)
        m_dinelco_qr = ch_gs.get("DINELCO_QR", 0.0)
        m_dinelco_pix = ch_gs.get("DINELCO_PIX", 0.0)
        m_plugpay_pix = ch_gs.get("PLUGPAY_PIX", 0.0)
        m_plugpay_cred = ch_gs.get("PLUGPAY_CREDITO", 0.0)
        m_extra_club = ch_gs.get("EXTRA_CLUB", 0.0)
        m_transf = ch_gs.get("TRANSFERENCIA", 0.0)
        m_cheque = ch_gs.get("CHEQUES", 0.0) or float(count.monto_cheque or 0)
        m_otro = ch_gs.get("OTROS", 0.0) or float(count.monto_otro or 0)

        # Fallback a pays si recon no tenía desglose
        if not ch_gs and pays:
            m_bancard_deb = float(pays.get("bancard", 0))
            m_dinelco_deb = float(pays.get("dinelco", 0))
            m_bancard_qr = float(pays.get("qr", 0))
            m_plugpay_pix = float(pays.get("pix", 0))
            m_transf = float(pays.get("transferencia", 0))
            m_extra_club = float(pays.get("extra_club", 0))
            m_cheque = float(count.monto_cheque or 0) or float(pays.get("cheque", 0))
            m_otro = float(count.monto_otro or 0) or float(pays.get("otro", 0))

        legacy_tarjeta = float(count.monto_tarjeta or 0)
        if legacy_tarjeta > 0 and (m_bancard_deb + m_bancard_cred + m_dinelco_deb + m_dinelco_cred) == 0:
            m_bancard_deb = legacy_tarjeta

        no_efectivo_pyg = (
            float(recon.get("total_no_efectivo_gs") or 0)
            if recon
            else (m_bancard_deb + m_bancard_cred + m_bancard_qr + m_bancard_pix +
                  m_dinelco_deb + m_dinelco_cred + m_dinelco_qr + m_dinelco_pix +
                  m_plugpay_pix + m_plugpay_cred + m_extra_club + m_transf + m_cheque + m_otro)
        )

        # Efectivo Físico: si Tesorería ya punteó y confirmó el sobre en Bóveda, se toman sus datos oficiales
        if tiene_confirmacion_tesoreria:
            m_ef_pyg = float(handoff.monto_confirmado_pyg or 0)
            m_ef_brl = float(handoff.monto_confirmado_brl or 0)
            m_ef_usd = float(handoff.monto_confirmado_usd or 0)
        elif recon:
            m_ef_pyg = float(recon["contado_pyg"])
            m_ef_brl = float(recon["contado_brl"])
            m_ef_usd = float(recon["contado_usd"])
        else:
            m_ef_pyg = float(count.monto_efectivo or 0)
            m_ef_brl = float(count.monto_efectivo_brl or 0)
            m_ef_usd = float(count.monto_efectivo_usd or 0)

        m_ef_brl_gs = m_ef_brl * tasa_brl
        m_ef_usd_gs = m_ef_usd * tasa_usd
        m_efectivo_total_gs = m_ef_pyg + m_ef_brl_gs + m_ef_usd_gs

        # TOTALES GENERALES DE LA CAJA (Efectivo + Comprobantes Físicos Auditados)
        va = recon.get("vouchers_audit") if recon else None
        dif_vouchers_gs = float(va.get("diferencia_vouchers_gs") or 0) if (va and va.get("auditado")) else 0.0
        no_efectivo_fisico_pyg = no_efectivo_pyg + dif_vouchers_gs

        # Total Rendido = Efectivo físico + Comprobantes físicos auditados (no_efectivo_pyg + dif_vouchers_gs)
        monto_rendido_total = m_efectivo_total_gs + no_efectivo_fisico_pyg

        # Total Esperado = Total neto a justificar en cierre = Efectivo neto esperado en gaveta (restando drops) + No efectivo
        if recon:
            esp_ef_gs = float(recon.get("esperado_total_gs") or 0)
            monto_esperado_total = esp_ef_gs + no_efectivo_pyg
            total_facturado_pyg = float(recon.get("total_cobrado_gs") or 0)
            ventas_ef_total_gs = float(recon.get("ventas_ef_total_gs") or 0)
        else:
            ventas_ef_total_gs = max(0.0, float(count.monto_total or 0) - float(count.diferencia or 0) - no_efectivo_pyg)
            esp_ef_gs = max(0.0, ventas_ef_total_gs - total_drops_gs)
            monto_esperado_total = esp_ef_gs + no_efectivo_pyg
            total_facturado_pyg = ventas_ef_total_gs + no_efectivo_pyg

        diferencia_gs = monto_rendido_total - monto_esperado_total

        fondo_pyg = float(recon.get("fondo_pyg") if recon else (session_obj.monto_apertura or 0))
        fondo_brl = float(recon.get("fondo_brl") if recon else (session_obj.monto_apertura_brl or 0))
        fondo_usd = float(recon.get("fondo_usd") if recon else (session_obj.monto_apertura_usd or 0))

        out.append({
            "session_id": str(session_obj.id),
            "cajero_nombre": session_obj.cajero_nombre or "—",
            "register_nombre": register_nombre or "Caja",
            "fecha_apertura": session_obj.fecha_apertura,
            "fecha_cierre": session_obj.fecha_cierre,
            "monto_apertura": fondo_pyg,
            "monto_apertura_brl": fondo_brl,
            "monto_apertura_usd": fondo_usd,
            "monto_cierre_esperado": monto_esperado_total,
            "monto_cierre": monto_rendido_total,
            "total_facturado_pyg": total_facturado_pyg,
            "ventas_ef_total_gs": ventas_ef_total_gs,
            "total_drops_gs": total_drops_gs,
            "drops_pyg": d_pyg,
            "drops_brl": d_brl,
            "drops_usd": d_usd,
            "no_efectivo_pyg": no_efectivo_pyg,
            "monto_efectivo": m_ef_pyg,
            "monto_efectivo_usd": m_ef_usd,
            "monto_efectivo_usd_gs": m_ef_usd_gs,
            "monto_efectivo_brl": m_ef_brl,
            "monto_efectivo_brl_gs": m_ef_brl_gs,
            "monto_efectivo_total_gs": m_efectivo_total_gs,
            "efectivo_esperado_gs": esp_ef_gs,
            "tasa_brl": tasa_brl,
            "tasa_usd": tasa_usd,
            # Desglose canónico detallado
            "monto_bancard_debito": m_bancard_deb,
            "monto_bancard_credito": m_bancard_cred,
            "monto_bancard_qr": m_bancard_qr,
            "monto_bancard_pix": m_bancard_pix,
            "monto_dinelco_debito": m_dinelco_deb,
            "monto_dinelco_credito": m_dinelco_cred,
            "monto_dinelco_qr": m_dinelco_qr,
            "monto_dinelco_pix": m_dinelco_pix,
            # Adelantos de efectivo entregados en el turno (salida de gaveta), por tipo
            "monto_adelanto_dinelco": adelantos_por_sesion.get((session_obj.id, 2), 0.0),
            "monto_adelanto_red_pagos": adelantos_por_sesion.get((session_obj.id, 1), 0.0),
            "monto_plugpay_pix": m_plugpay_pix,
            "monto_plugpay_credito": m_plugpay_cred,
            "monto_extra_club": m_extra_club,
            "monto_transferencia": m_transf,
            "monto_cheque": m_cheque,
            "monto_otro": m_otro,
            # Compatibilidad agrupada legacy
            "monto_bancard": m_bancard_deb + m_bancard_cred,
            "monto_dinelco": m_dinelco_deb + m_dinelco_cred,
            "monto_qr": m_bancard_qr + m_dinelco_qr,
            "monto_pix": m_plugpay_pix + m_bancard_pix + m_dinelco_pix,
            "monto_tarjeta": m_bancard_deb + m_bancard_cred + m_dinelco_deb + m_dinelco_cred,
            "monto_total": monto_rendido_total,
            "diferencia_vouchers_gs": dif_vouchers_gs,
            "diferencia": diferencia_gs,
            "diferencia_usd": float(count.diferencia_usd or 0),
            "diferencia_brl": float(count.diferencia_brl or 0),
            "requiere_revision": bool(count.requiere_revision or abs(diferencia_gs) > 5000),
            "estado": "verificada" if is_verificada else "cerrada",
            "is_verificada": is_verificada,
            "tesorera_nombre": handoff.recibido_por_nombre if handoff else None,
            "observaciones": count.observaciones or session_obj.observaciones or "",
            "desglose_detallado": recon.get("desglose_detallado", []) if recon else [],
        })
    return out


async def get_vault_movimientos(db: AsyncSession, company_id: str, fecha_desde: datetime, fecha_hasta: datetime) -> list[dict]:
    query = (
        select(VaultEntry)
        .where(
            VaultEntry.company_id == uuid.UUID(company_id),
            VaultEntry.created_at >= fecha_desde,
            VaultEntry.created_at <= end_of_day(fecha_hasta),
        )
        .order_by(VaultEntry.created_at.desc())
    )
    result = await db.execute(query)
    return [
        {
            "origen": v.origen,
            "created_at": v.created_at,
            "monto_pyg": float(v.monto_pyg),
            "estado": v.estado,
            "fecha_deposito": v.fecha_deposito,
        }
        for v in result.scalars().all()
    ]


# ── Performance de cajeros ────────────────────────────────────────────

async def get_cajero_performance(db: AsyncSession, company_id: str) -> list[dict]:
    """Ranking de cajeros por descuadre de caja acumulado, usando datos reales
    de cash_sessions/cash_counts (no hay tabla de turnos/horarios porque el
    legado nunca la tuvo — armar una fabricaria datos que no existen; esto
    se calcula sobre lo que sí hay: cada cierre real y su diferencia)."""
    query = (
        select(
            CashSession.cajero_nombre,
            func.count(CashCount.id).label("total_cierres"),
            func.coalesce(func.sum(CashCount.monto_efectivo), 0).label("monto_total_manejado"),
            func.coalesce(func.sum(func.abs(CashCount.diferencia)), 0).label("diferencia_acumulada"),
            func.count(CashCount.id).filter(CashCount.requiere_revision == True).label("cierres_con_revision"),
            func.max(CashSession.fecha_cierre).label("ultimo_cierre"),
        )
        .select_from(CashSession)
        .join(CashRegister, CashRegister.id == CashSession.register_id)
        .join(CashCount, CashCount.session_id == CashSession.id)
        .where(CashRegister.company_id == uuid.UUID(company_id), CashSession.estado == "cerrada")
        .group_by(CashSession.cajero_nombre)
        .order_by(func.coalesce(func.sum(func.abs(CashCount.diferencia)), 0).desc())
    )
    result = await db.execute(query)
    rows = result.all()
    return [
        {
            "cajero_nombre": r.cajero_nombre or "Sin nombre",
            "total_cierres": r.total_cierres,
            "monto_total_manejado": float(r.monto_total_manejado),
            "diferencia_acumulada": float(r.diferencia_acumulada),
            "diferencia_promedio": float(r.diferencia_acumulada) / r.total_cierres if r.total_cierres else 0.0,
            "cierres_con_revision": r.cierres_con_revision,
            "pct_con_revision": round((r.cierres_con_revision / r.total_cierres) * 100, 1) if r.total_cierres else 0.0,
            "ultimo_cierre": r.ultimo_cierre.isoformat() if r.ultimo_cierre else None,
        }
        for r in rows
    ]


# ── Pre-Cierre y Reportes Individuales ─────────────────────────────────

async def get_session_pre_close_summary(db: AsyncSession, session_id: str) -> dict | None:
    """Resumen previo al cierre para que el cajero pueda visualizar los totales
    por medio de pago, donaciones y retiros antes de ingresar el conteo final."""
    recon = await get_session_reconciliation_data(db, session_id)
    if not recon:
        return None

    # Drops detallados para UI
    cd_res = await db.execute(
        select(CashDropRequest).where(CashDropRequest.session_id == uuid.UUID(session_id)).order_by(CashDropRequest.created_at.asc())
    )
    drops = list(cd_res.scalars().all())
    drops_list = [
        {
            "id": str(d.id),
            "monto_pyg": float(d.monto_pyg or 0),
            "monto_usd": float(d.monto_usd or 0),
            "monto_brl": float(d.monto_brl or 0),
            "monto_confirmado_pyg": float(d.monto_confirmado_pyg) if d.monto_confirmado_pyg is not None else None,
            "monto_confirmado_usd": float(d.monto_confirmado_usd) if d.monto_confirmado_usd is not None else None,
            "monto_confirmado_brl": float(d.monto_confirmado_brl) if d.monto_confirmado_brl is not None else None,
            "estado": d.estado,
            "created_at": d.created_at.isoformat(),
            "confirmado_por_nombre": d.confirmado_por_nombre,
        }
        for d in drops
    ]

    # Medios no efectivo
    medios_no_efectivo = [
        {
            "forma_pago": m["label"],
            "moneda": "PYG",
            "cantidad": 0,
            "monto": m["monto_gs"],
            "total": m["monto_gs"],
        }
        for m in recon["medios_pago_detallados"]
        if "EFECTIVO" not in m.get("clave", "")
    ]

    return {
        "session_id": recon["session_id"],
        "cajero_nombre": recon["cajero_nombre"],
        "register_nombre": recon["register_nombre"],
        "fecha_apertura": recon["fecha_apertura_str"],
        "fecha_cierre": recon["fecha_cierre_str"],
        "monto_apertura": recon["fondo_pyg"],
        "monto_apertura_pyg": recon["fondo_pyg"],
        "monto_apertura_usd": recon["fondo_usd"],
        "monto_apertura_brl": recon["fondo_brl"],
        "fondo_total_gs": recon["fondo_total_gs"],
        "tasa_brl": recon["tasa_brl"],
        "tasa_usd": recon["tasa_usd"],
        "ventas_count": recon["total_ventas_count"],
        "total_ventas_count": recon["total_ventas_count"],
        "total_cobrado_pyg": recon["total_cobrado_gs"],
        "total_donaciones_pyg": 0.0,
        "efectivo_pyg_esperado": recon["efectivo_pyg"],
        "efectivo_usd_esperado": recon["efectivo_usd"],
        "efectivo_brl_esperado": recon["efectivo_brl"],
        "ventas_ef_total_gs": recon["ventas_ef_total_gs"],
        "monto_cierre_esperado_pyg": recon["esperado_total_gs"],
        "monto_cierre_esperado_usd": recon["fondo_usd"],
        "monto_cierre_esperado_brl": recon["fondo_brl"],
        "efectivo_en_gaveta_esperado_pyg": recon["esperado_total_gs"],
        "efectivo_en_gaveta_esperado_usd": recon["fondo_usd"],
        "efectivo_en_gaveta_esperado_brl": recon["fondo_brl"],
        "desglose_formas_pago": recon["medios_pago_detallados"],
        "medios_no_efectivo": medios_no_efectivo,
        "cash_drops": drops_list,
        "total_cash_drops_pyg": recon["total_drops_gs"],
        "total_drops_confirmados_pyg": recon["total_drops_gs"],
        "total_drops_confirmados_usd": 0.0,
        "total_drops_confirmados_brl": 0.0,
        "reconciliation": recon,
        "ticket_text": recon["ticket_text"],
        "ticket_escpos_b64": recon["ticket_escpos_b64"],
    }




async def get_cierre_individual_report_data(db: AsyncSession, session_id: str, company_id: str) -> dict | None:
    """Obtiene los datos completos del cierre de una sesión para el PDF."""
    result = await db.execute(
        select(CashSession).where(CashSession.id == uuid.UUID(session_id))
    )
    s = result.scalar_one_or_none()
    if not s:
        return None

    # Obtener caja
    reg_res = await db.execute(select(CashRegister).where(CashRegister.id == s.register_id))
    reg = reg_res.scalar_one_or_none()
    if reg and str(reg.company_id) != str(company_id):
        return None

    # Arqueo (CashCount)
    count_res = await db.execute(
        select(CashCount).where(CashCount.session_id == s.id).order_by(CashCount.created_at.desc()).limit(1)
    )
    count = count_res.scalar_one_or_none()
    recon = await get_session_reconciliation_data(db, s.id)

    monto_apertura_pyg = float(recon["fondo_pyg"]) if recon else float(s.monto_apertura or 0)
    monto_apertura_usd = float(recon["fondo_usd"]) if recon else float(s.monto_apertura_usd or 0)
    monto_apertura_brl = float(recon["fondo_brl"]) if recon else float(s.monto_apertura_brl or 0)

    monto_cierre_esperado = float(recon["esperado_total_gs"]) if recon else monto_apertura_pyg
    monto_cierre_esperado_usd = float(recon["esp_usd"]) if recon else monto_apertura_usd
    monto_cierre_esperado_brl = float(recon["esp_brl"]) if recon else monto_apertura_brl

    # Breakdown formas de pago
    breakdown = await get_session_payment_breakdown(db, str(s.id))

    # Cash drops
    cd_res = await db.execute(
        select(CashDropRequest).where(CashDropRequest.session_id == s.id).order_by(CashDropRequest.created_at.asc())
    )
    drops = list(cd_res.scalars().all())
    drops_list = [
        {
            "created_at": d.created_at,
            "solicitado_por_nombre": d.solicitado_por_nombre,
            "monto_pyg": float(d.monto_pyg or 0),
            "monto_usd": float(d.monto_usd or 0),
            "monto_brl": float(d.monto_brl or 0),
            "monto_confirmado_pyg": float(d.monto_confirmado_pyg) if d.monto_confirmado_pyg is not None else None,
            "confirmado_por_nombre": d.confirmado_por_nombre,
            "estado": d.estado,
        }
        for d in drops
    ]

    res_h = await db.execute(
        select(CashHandoff).where(CashHandoff.session_id == s.id).order_by(CashHandoff.created_at.desc()).limit(1)
    )
    h_obj = res_h.scalar_one_or_none()
    handoff_dict = {
        "id": str(h_obj.id) if h_obj else None,
        "estado": h_obj.estado if h_obj else "pendiente",
        "monto_declarado_pyg": float(h_obj.monto_pyg) if h_obj and h_obj.monto_pyg is not None else None,
        "monto_declarado_brl": float(h_obj.monto_brl) if h_obj and h_obj.monto_brl is not None else None,
        "monto_declarado_usd": float(h_obj.monto_usd) if h_obj and h_obj.monto_usd is not None else None,
        "monto_confirmado_pyg": float(h_obj.monto_confirmado_pyg) if h_obj and h_obj.monto_confirmado_pyg is not None else None,
        "monto_confirmado_brl": float(h_obj.monto_confirmado_brl) if h_obj and h_obj.monto_confirmado_brl is not None else None,
        "monto_confirmado_usd": float(h_obj.monto_confirmado_usd) if h_obj and h_obj.monto_confirmado_usd is not None else None,
        "discrepancia_confirmacion": h_obj.discrepancia_confirmacion if h_obj else False,
        "recibido_por_nombre": h_obj.recibido_por_nombre if h_obj else None,
        "fecha_confirmacion": _to_asuncion_tz(h_obj.fecha_confirmacion).strftime("%d/%m/%Y %H:%M") if h_obj and h_obj.fecha_confirmacion else None,
        "observaciones": h_obj.observaciones if h_obj else None,
    } if h_obj else None

    session_data = {
        "id": str(s.id),
        "register_nombre": reg.nombre if reg else "Caja",
        "cajero_nombre": s.cajero_nombre or "—",
        "fecha_apertura": s.fecha_apertura,
        "fecha_cierre": s.fecha_cierre,
        "monto_apertura": monto_apertura_pyg,
        "monto_apertura_usd": monto_apertura_usd,
        "monto_apertura_brl": monto_apertura_brl,
        "monto_cierre": float(s.monto_cierre or 0) if s.monto_cierre is not None else 0,
        "monto_cierre_esperado": monto_cierre_esperado,
        "monto_cierre_esperado_usd": monto_cierre_esperado_usd,
        "monto_cierre_esperado_brl": monto_cierre_esperado_brl,
        "efectivo_cobrado_pyg": float(recon["ventas_ef_total_gs"]) if recon else 0.0,
        "efectivo_usd_esperado": float(recon["esp_usd"]) if recon else 0.0,
        "efectivo_brl_esperado": float(recon["esp_brl"]) if recon else 0.0,
        "monto_efectivo_usd": float(recon["contado_usd"]) if recon else (float(count.monto_efectivo_usd or 0) if count else 0),
        "monto_efectivo_brl": float(recon["contado_brl"]) if recon else (float(count.monto_efectivo_brl or 0) if count else 0),
        "diferencia": float(recon["diferencia_consolidada_gs"]) if recon else (float(count.diferencia or 0) if count else 0),
        "diferencia_usd": float(recon["diferencia_usd"]) if recon else (float(count.diferencia_usd or 0) if count else 0),
        "diferencia_brl": float(recon["diferencia_brl"]) if recon else (float(count.diferencia_brl or 0) if count else 0),
        "requiere_revision": count.requiere_revision if count else False,
        "observaciones": s.observaciones,
        "estado": s.estado,
        "recon": recon,
        "handoff": handoff_dict,
    }

    return {
        "session_data": session_data,
        "payments_breakdown": breakdown,
        "cash_drops": drops_list,
    }


async def get_session_punteo_data(db: AsyncSession, session_id: str, company_id: str) -> dict | None:
    """Obtiene los datos completos de arqueo y la lista voucher por voucher para punteo físico."""
    cierre = await get_cierre_individual_report_data(db, session_id, company_id)
    if not cierre:
        return None

    session_data = cierre["session_data"]
    breakdown = cierre["payments_breakdown"]
    medios_dict = breakdown.get("medios_individuales", {})

    cid = uuid.UUID(company_id)
    sid = uuid.UUID(session_id)
    recon = session_data.get("recon") or {}
    tasa_brl = Decimal(str(recon.get("tasa_brl") or breakdown.get("tasa_brl") or 1130))
    tasa_usd = Decimal(str(recon.get("tasa_usd") or breakdown.get("tasa_usd") or 5840))

    # 1. Obtener la sesión para conocer el rango de fechas
    res_sess = await db.execute(select(CashSession).where(CashSession.id == sid))
    session_obj = res_sess.scalar_one_or_none()

    # 2. Obtener todas las transacciones de pago vinculadas con ventas de la sesión
    from api.src.customers.models import Customer
    vouchers_res = await db.execute(
        select(
            SalePayment.id,
            SalePayment.forma_pago,
            SalePayment.moneda,
            SalePayment.monto,
            SalePayment.fecha,
            SalePayment.proveedor.label("proveedor"),
            Sale.id.label("sale_id"),
            Sale.numero.label("numero_venta"),
            Sale.numero_interno,
            Sale.total.label("sale_total"),
            Sale.tipo_comprobante,
            Sale.observaciones.label("sale_obs"),
            Customer.razon_social.label("cliente_nombre"),
        )
        .select_from(SalePayment)
        .join(Sale, Sale.id == SalePayment.sale_id)
        .outerjoin(Customer, Customer.id == Sale.customer_id)
        .where(
            Sale.session_id == sid,
            Sale.estado.in_(["confirmado", "completada", "completado", "pagado", "devuelto"]),
        )
        .order_by(SalePayment.fecha.asc())
    )
    rows = vouchers_res.all()

    # Pre-cargar transacciones POS y PlugPay vinculadas a las ventas para enlace 1:1 sin producto cartesiano
    sale_ids = list({r.sale_id for r in rows if r.sale_id})
    pos_txns_by_sale: dict[uuid.UUID, list[PosTerminalTransaction]] = {}
    if sale_ids:
        res_linked_pos = await db.execute(
            select(PosTerminalTransaction).where(
                PosTerminalTransaction.sale_id.in_(sale_ids),
                PosTerminalTransaction.exitosa == True,
            ).order_by(PosTerminalTransaction.created_at.asc())
        )
        for p in res_linked_pos.scalars().all():
            pos_txns_by_sale.setdefault(p.sale_id, []).append(p)

    plug_txns_by_sale: dict[uuid.UUID, list[PlugpayTransaction]] = {}
    if sale_ids:
        try:
            res_linked_plug = await db.execute(
                select(PlugpayTransaction).where(
                    PlugpayTransaction.sale_id.in_(sale_ids),
                    PlugpayTransaction.exitosa == True,
                ).order_by(PlugpayTransaction.created_at.asc())
            )
            for pl in res_linked_plug.scalars().all():
                plug_txns_by_sale.setdefault(pl.sale_id, []).append(pl)
        except Exception:
            plug_txns_by_sale = {}

    # Agrupar pagos por venta para calcular con exactitud la porción del ticket en Guaraníes
    sale_payments_map: dict[uuid.UUID, list] = {}
    sales_index: dict[str, dict] = {}
    for r in rows:
        if r.sale_id not in sale_payments_map:
            sale_payments_map[r.sale_id] = []
        sale_payments_map[r.sale_id].append(r)

        t_key = r.numero_venta or r.numero_interno or str(r.sale_id)
        if t_key not in sales_index:
            sales_index[t_key] = {
                "sale_id": str(r.sale_id),
                "numero": r.numero_venta,
                "numero_interno": r.numero_interno,
                "total": float(r.sale_total or 0),
                "cliente": r.cliente_nombre or "Consumidor Final",
                "medios": [],
            }
        sales_index[t_key]["medios"].append({
            "forma_pago": r.forma_pago,
            "moneda": r.moneda,
            "monto": float(r.monto or 0),
        })

    # 3. Transacciones POS huérfanas de la sesión (ej. Dinelco o caídas temporales de red antes de vincular sale_id)
    unlinked_pos_txns: list[PosTerminalTransaction] = []
    if session_obj and session_obj.fecha_apertura:
        dt_start = session_obj.fecha_apertura - timedelta(minutes=60)
        dt_end = (session_obj.fecha_cierre or datetime.now(timezone.utc)) + timedelta(minutes=60)
        res_unlinked = await db.execute(
            select(PosTerminalTransaction).where(
                PosTerminalTransaction.company_id == cid,
                PosTerminalTransaction.sale_id == None,
                PosTerminalTransaction.created_at >= dt_start,
                PosTerminalTransaction.created_at <= dt_end,
                PosTerminalTransaction.exitosa == True,
            ).order_by(PosTerminalTransaction.created_at.asc())
        )
        unlinked_pos_txns = list(res_unlinked.scalars().all())

    # 4. Transacciones Bancard QR confirmadas de la ventana de la sesión
    qr_txns = []
    try:
        from api.src.bancard_qr.models import BancardQrTransaction
        if session_obj and session_obj.fecha_apertura:
            dt_start = session_obj.fecha_apertura - timedelta(minutes=60)
            dt_end = (session_obj.fecha_cierre or datetime.now(timezone.utc)) + timedelta(minutes=60)
            res_qr = await db.execute(
                select(BancardQrTransaction).where(
                    BancardQrTransaction.company_id == cid,
                    BancardQrTransaction.status == "confirmed",
                    BancardQrTransaction.created_at >= dt_start,
                    BancardQrTransaction.created_at <= dt_end,
                ).order_by(BancardQrTransaction.created_at.asc())
            )
            qr_txns = list(res_qr.scalars().all())
    except Exception:
        qr_txns = []

    plug_txns = []
    try:
        if session_obj and session_obj.fecha_apertura:
            dt_start = session_obj.fecha_apertura - timedelta(minutes=60)
            dt_end = (session_obj.fecha_cierre or datetime.now(timezone.utc)) + timedelta(minutes=60)
            res_plug = await db.execute(
                select(PlugpayTransaction).where(
                    PlugpayTransaction.exitosa == True,
                    PlugpayTransaction.created_at >= dt_start,
                    PlugpayTransaction.created_at <= dt_end,
                ).order_by(PlugpayTransaction.created_at.asc())
            )
            plug_txns = list(res_plug.scalars().all())
    except Exception:
        plug_txns = []

    vouchers = []
    vouchers_by_channel: dict[str, dict] = {
        ckey: {
            "canal_key": ckey,
            "canal_label": clabel,
            "icon": cicon,
            "total_esperado_gs": 0.0,
            "cantidad_esperada": 0,
            "vouchers": [],
        }
        for ckey, clabel, ctipo, cicon in PAYMENT_CHANNEL_DEFINITIONS
        if "EFECTIVO" not in ckey
    }

    used_pos_ids = set()
    used_qr_ids = set()
    used_plug_ids = set()
    auto_linked_count = 0

    for row in rows:
        fp_raw = (row.forma_pago or "").upper().strip()
        # El efectivo físico se rinde contando billetes en gaveta (Arqueo ciego).
        # El punteo de comprobantes es EXCLUSIVAMENTE para medios no-efectivo (tarjetas, QR, PIX, vales, transferencias).
        if fp_raw in ("EFECTIVO", "CASH") or "EFECTIVO" in fp_raw:
            continue

        mon = (row.moneda or "PYG").upper()
        m_dec = Decimal(str(row.monto or 0))

        # 1. Buscar transacciones asociadas por sale_id y monto (1:1 sin producto cartesiano)
        linked_pos = None
        if row.sale_id in pos_txns_by_sale:
            cand_pos = [p for p in pos_txns_by_sale[row.sale_id] if p.id not in used_pos_ids]
            for p in cand_pos:
                p_monto = Decimal(str(p.monto or 0))
                if abs(p_monto - m_dec) < Decimal("1.00"):
                    linked_pos = p
                    used_pos_ids.add(p.id)
                    break
            if not linked_pos and cand_pos and ("TARJETA" in fp_raw or "BANCARD" in fp_raw or "DINELCO" in fp_raw or "POS" in fp_raw or "DEBITO" in fp_raw or "CREDITO" in fp_raw):
                linked_pos = cand_pos[0]
                used_pos_ids.add(linked_pos.id)

        linked_plug = None
        if row.sale_id in plug_txns_by_sale:
            cand_pl = [pl for pl in plug_txns_by_sale[row.sale_id] if pl.id not in used_plug_ids]
            for pl in cand_pl:
                pl_monto = Decimal(str(pl.monto_origen or 0))
                if abs(pl_monto - m_dec) < Decimal("1.00"):
                    linked_plug = pl
                    used_plug_ids.add(pl.id)
                    break
            if not linked_plug and cand_pl and ("PIX" in fp_raw or "PLUG" in fp_raw or "QR" in fp_raw):
                linked_plug = cand_pl[0]
                used_plug_ids.add(linked_plug.id)

        pos_op = linked_pos.tipo_operacion if linked_pos else None
        pos_nom = linked_pos.nombre_tarjeta if linked_pos else None
        plug_op = linked_plug.tipo_operacion if linked_plug else None
        canal_key, medio_label, _, _ = classify_payment_channel(fp_raw, row.moneda, pos_op, pos_nom, plug_op, _prov_vigente(row.proveedor, row.fecha))

        if mon == "PYG":
            m_gs = m_dec
        else:
            sale_total_gs = Decimal(str(row.sale_total or 0))
            sibling_pays = sale_payments_map.get(row.sale_id, [])
            sibling_pyg = sum(Decimal(str(sp.monto or 0)) for sp in sibling_pays if (sp.moneda or "PYG").upper() == "PYG")
            sibling_divisas = [sp for sp in sibling_pays if (sp.moneda or "PYG").upper() != "PYG"]
            if sale_total_gs > 0 and len(sibling_divisas) == 1:
                m_gs = max(Decimal("0"), sale_total_gs - sibling_pyg)
            else:
                m_gs = m_dec * tasa_brl if mon == "BRL" else (m_dec * tasa_usd if mon == "USD" else m_dec)
        m_gs_float = float(m_gs)

        if canal_key == "EXTRA_CLUB":
            nro_boleta = row.numero_interno or row.numero_venta
            codigo_autorizacion = "CREDITO"
            nsu = None
            tarjeta_marca = "Crédito Extra Club"
            tarjeta_pan = None
            titular = row.cliente_nombre or "Socio Extra Club"
        else:
            nro_boleta = None
            codigo_autorizacion = linked_pos.codigo_autorizacion if linked_pos else None
            nsu = linked_pos.nsu if linked_pos else None
            tarjeta_marca = linked_pos.nombre_tarjeta if linked_pos else None
            tarjeta_pan = linked_pos.pan if linked_pos else None
            titular = linked_pos.nombre_cliente if linked_pos else (row.cliente_nombre or None)

            # A. Si vino un PosTerminalTransaction directamente enlazado:
            if linked_pos and linked_pos.raw_response and isinstance(linked_pos.raw_response, dict):
                raw = linked_pos.raw_response
                nro_boleta = raw.get("nroBoleta") or raw.get("nro_boleta") or raw.get("boleta") or raw.get("ticket_numero")
                if not tarjeta_pan:
                    tarjeta_pan = raw.get("ultimos4") or raw.get("pan")
                if not codigo_autorizacion:
                    codigo_autorizacion = raw.get("codigoAutorizacion") or raw.get("cod_autorizacion")
                if not nsu:
                    nsu = raw.get("nsu") or raw.get("nro_secuencia")

            # Si vino linked_plug directamente enlazado:
            if linked_plug:
                canal_key = "PLUGPAY_PIX"
                medio_label = "Plug Pay PIX"
                nro_boleta = str(linked_plug.id_transacao or "")
                codigo_autorizacion = linked_plug.referencia_interna or str(linked_plug.qr_code_id or "—")
                tarjeta_marca = "Plug Pay (PIX Brasil)"
                val_brl = linked_plug.raw_response.get("valueBRL") if isinstance(linked_plug.raw_response, dict) else None
                titular = f"PIX R$ {val_brl}" if val_brl else "PIX Brasil"

        # B. Si no hay autorización y es tarjeta (Bancard o Dinelco), buscar en unlinked_pos_txns:
        if canal_key != "EXTRA_CLUB" and (not codigo_autorizacion or codigo_autorizacion == "—") and ("TARJETA" in canal_key or "DINELCO" in canal_key or "BANCARD" in canal_key):
            best_match = None
            best_diff = None
            row_fecha = row.fecha
            if row_fecha and row_fecha.tzinfo is None:
                row_fecha = row_fecha.replace(tzinfo=timezone.utc)

            for txn in unlinked_pos_txns:
                if txn.id in used_pos_ids:
                    continue
                txn_monto = Decimal(str(txn.monto or 0))
                if abs(txn_monto - m_dec) < Decimal("1.00"):
                    txn_fecha = txn.created_at
                    if txn_fecha and txn_fecha.tzinfo is None:
                        txn_fecha = txn_fecha.replace(tzinfo=timezone.utc)
                    diff = abs((txn_fecha - row_fecha).total_seconds()) if row_fecha and txn_fecha else 0
                    if best_diff is None or diff < best_diff:
                        best_diff = diff
                        best_match = txn

            if best_match:
                used_pos_ids.add(best_match.id)
                codigo_autorizacion = best_match.codigo_autorizacion
                nsu = best_match.nsu
                tarjeta_marca = best_match.nombre_tarjeta or tarjeta_marca
                tarjeta_pan = best_match.pan or tarjeta_pan
                titular = best_match.nombre_cliente or titular
                if best_match.tipo_operacion:
                    canal_key, medio_label, _, _ = classify_payment_channel(fp_raw, row.moneda, best_match.tipo_operacion, best_match.nombre_tarjeta, None, _prov_vigente(row.proveedor, row.fecha))
                if best_match.raw_response and isinstance(best_match.raw_response, dict):
                    raw = best_match.raw_response
                    nro_boleta = raw.get("nroBoleta") or raw.get("nro_boleta") or raw.get("boleta") or raw.get("ticket_numero")
                    if not tarjeta_pan:
                        tarjeta_pan = raw.get("ultimos4") or raw.get("pan")
                # Auto-reparación permanente del sale_id en base de datos:
                try:
                    best_match.sale_id = row.sale_id
                    db.add(best_match)
                    auto_linked_count += 1
                except Exception:
                    pass

        # C. Si es Bancard QR, buscar en qr_txns por monto y fecha cercana:
        if canal_key == "BANCARD_QR" and (not codigo_autorizacion or codigo_autorizacion == "—"):
            best_qr = None
            best_qr_diff = None
            row_fecha = row.fecha
            if row_fecha and row_fecha.tzinfo is None:
                row_fecha = row_fecha.replace(tzinfo=timezone.utc)

            for q in qr_txns:
                if q.id in used_qr_ids:
                    continue
                q_monto = Decimal(str(q.amount or 0))
                if abs(q_monto - m_dec) < Decimal("1.00"):
                    q_fecha = q.created_at
                    if q_fecha and q_fecha.tzinfo is None:
                        q_fecha = q_fecha.replace(tzinfo=timezone.utc)
                    diff = abs((q_fecha - row_fecha).total_seconds()) if row_fecha and q_fecha else 0
                    if best_qr_diff is None or diff < best_qr_diff:
                        best_qr_diff = diff
                        best_qr = q

            if best_qr:
                used_qr_ids.add(best_qr.id)
                codigo_autorizacion = best_qr.authorization_code
                nro_boleta = best_qr.ticket_number
                nsu = (best_qr.hook_alias or "")[-6:] if best_qr.hook_alias else None
                tarjeta_pan = best_qr.card_last_numbers
                tarjeta_marca = f"Bancard QR ({best_qr.account_type or 'APP'})"
                payer = f"{best_qr.payer_name or ''} {best_qr.payer_lastname or ''}".strip()
                if payer:
                    titular = payer

        # D. Si es Plug Pay (PIX) o si hay transacción PlugPay coincidente:
        if (canal_key in ("PLUGPAY_PIX", "BANCARD_QR") or fp_raw in ("QR", "PIX", "PLUGPAY", "PLUGPAY_PIX")) and (not codigo_autorizacion or codigo_autorizacion == "—"):
            best_plug = None
            best_plug_diff = None
            row_fecha = row.fecha
            if row_fecha and row_fecha.tzinfo is None:
                row_fecha = row_fecha.replace(tzinfo=timezone.utc)

            for pl in plug_txns:
                if pl.id in used_plug_ids:
                    continue
                pl_monto = Decimal(str(pl.monto_origen or 0))
                if abs(pl_monto - m_dec) < Decimal("1.00"):
                    pl_fecha = pl.created_at
                    if pl_fecha and pl_fecha.tzinfo is None:
                        pl_fecha = pl_fecha.replace(tzinfo=timezone.utc)
                    diff = abs((pl_fecha - row_fecha).total_seconds()) if row_fecha and pl_fecha else 9999
                    if diff <= 300 and (best_plug_diff is None or diff < best_plug_diff):
                        best_plug_diff = diff
                        best_plug = pl

            if best_plug:
                used_plug_ids.add(best_plug.id)
                canal_key = "PLUGPAY_PIX"
                medio_label = "Plug Pay PIX"
                nro_boleta = str(best_plug.id_transacao or "")
                codigo_autorizacion = best_plug.referencia_interna or str(best_plug.qr_code_id or "—")
                tarjeta_marca = "Plug Pay (PIX Brasil)"
                val_brl = best_plug.raw_response.get("valueBRL") if isinstance(best_plug.raw_response, dict) else None
                titular = f"PIX R$ {val_brl}" if val_brl else "PIX Brasil"

        # E. Fallback de cupón manual o comprobante escrito en observaciones:
        if not nro_boleta and row.sale_obs:
            m_cup = re.search(r'(?:cupon|cupón|voucher|boleta|comp|nro)[:\s#]*([a-zA-Z0-9\-_]+)', row.sale_obs, re.IGNORECASE)
            if m_cup:
                nro_boleta = m_cup.group(1)

        voucher_item = {
            "id": str(row.id),
            "sale_id": str(row.sale_id),
            "fecha": row.fecha.isoformat() if row.fecha else None,
            "numero_ticket": row.numero_interno or row.numero_venta or "—",
            "tipo_comprobante": row.tipo_comprobante,
            "medio_pago": medio_label,
            "canal_key": canal_key,
            "moneda": mon,
            "monto_original": float(m_dec),
            "monto_gs": m_gs_float,
            "nro_boleta": nro_boleta or "—",
            "codigo_autorizacion": codigo_autorizacion or "—",
            "nsu": nsu or "—",
            "tarjeta_marca": tarjeta_marca or ("Dinelco" if "DINELCO" in canal_key else ("Bancard" if "BANCARD" in canal_key else "—")),
            "tarjeta_pan": f"•••• {tarjeta_pan}" if tarjeta_pan else "—",
            "titular": titular or "—",
        }

        vouchers.append(voucher_item)
        if canal_key in vouchers_by_channel:
            vouchers_by_channel[canal_key]["total_esperado_gs"] += m_gs_float
            vouchers_by_channel[canal_key]["cantidad_esperada"] += 1
            vouchers_by_channel[canal_key]["vouchers"].append(voucher_item)

    # Adelantos de efectivo ("Cobrá tu salario"): no son ventas (no estan en sale_payments) pero su voucher se
    # puntea igual que cualquier tarjeta -- es lo que la procesadora le acredita al comercio.
    try:
        adv_p = await db.execute(select(CashAdvance).where(CashAdvance.session_id == session_obj.id, CashAdvance.estado == "aprobado").order_by(CashAdvance.created_at.asc()))
        for adv in adv_p.scalars().all():
            m_adv = float(adv.monto or 0)
            item_adv = {
                "id": str(adv.id),
                "sale_id": str(adv.sale_id) if adv.sale_id else None,
                "fecha": adv.created_at.isoformat() if adv.created_at else None,
                "numero_ticket": "Adelanto de efectivo",
                "tipo_comprobante": "ADELANTO",
                "medio_pago": "Adelanto de Efectivo Dinelco" + (" (manual)" if adv.origen == "manual" else ""),
                "canal_key": "ADELANTO_DINELCO",
                "moneda": "PYG",
                "monto_original": m_adv,
                "monto_gs": m_adv,
                "nro_boleta": adv.nro_referencia or "—",
                "codigo_autorizacion": adv.codigo_autorizacion or "—",
                "nsu": "—",
                "tarjeta_marca": adv.nombre_tarjeta or "Dinelco",
                "tarjeta_pan": f"•••• {adv.pan_ultimos4}" if adv.pan_ultimos4 else "—",
                "titular": "—",
            }
            vouchers.append(item_adv)
            if "ADELANTO_DINELCO" in vouchers_by_channel:
                vouchers_by_channel["ADELANTO_DINELCO"]["total_esperado_gs"] += m_adv
                vouchers_by_channel["ADELANTO_DINELCO"]["cantidad_esperada"] += 1
                vouchers_by_channel["ADELANTO_DINELCO"]["vouchers"].append(item_adv)
    except Exception:
        pass  # un problema leyendo adelantos no puede tumbar el punteo de las ventas

    if auto_linked_count > 0:
        try:
            await db.commit()
        except Exception:
            pass

    # 5. Inyectar comprobantes reclasificados en Tesorería (Efectivo a Medios No Efectivo)
    adj_res = await db.execute(
        select(CashSessionPaymentAdjustment).where(CashSessionPaymentAdjustment.session_id == sid).order_by(CashSessionPaymentAdjustment.created_at.asc())
    )
    adjustments = list(adj_res.scalars().all())
    adjustments_out = []
    for a in adjustments:
        adj_item = {
            "id": str(a.id),
            "company_id": str(a.company_id),
            "session_id": str(a.session_id),
            "sale_id": str(a.sale_id) if a.sale_id else None,
            "ticket_numero": a.ticket_numero,
            "origen_forma_pago": a.origen_forma_pago,
            "destino_canal_key": a.destino_canal_key,
            "destino_canal_label": a.destino_canal_label,
            "monto_gs": float(a.monto_gs),
            "moneda": a.moneda or "PYG",
            "nro_comprobante": a.nro_comprobante,
            "banco_entidad": a.banco_entidad,
            "titular": a.titular,
            "codigo_autorizacion": a.codigo_autorizacion,
            "motivo": a.motivo,
            "registrado_por_id": str(a.registrado_por_id) if a.registrado_por_id else None,
            "registrado_por_nombre": a.registrado_por_nombre,
            "created_at": _to_asuncion_tz(a.created_at).strftime("%d/%m/%Y %H:%M") if a.created_at else None,
        }
        adjustments_out.append(adj_item)

        m_gs_adj = float(a.monto_gs or 0)
        c_key = a.destino_canal_key
        o_key = (a.origen_forma_pago or "EFECTIVO").upper()
        # Si el destino NO es efectivo, agregarlo como voucher a los comprobantes no efectivo
        if c_key not in ["EFECTIVO", "EFECTIVO_PYG"]:
            voucher_adj = {
                "id": f"adj_{str(a.id)}",
                "adjustment_id": str(a.id),
                "sale_id": str(a.sale_id) if a.sale_id else None,
                "fecha": a.created_at.isoformat() if a.created_at else None,
                "numero_ticket": a.ticket_numero or ("Reclasif. Efectivo" if o_key in ["EFECTIVO", "EFECTIVO_PYG"] else f"Reclasif. {a.origen_forma_pago}"),
                "tipo_comprobante": "Reclasificación Tesorería",
                "medio_pago": a.destino_canal_label,
                "canal_key": c_key,
                "moneda": a.moneda or "PYG",
                "monto_original": m_gs_adj,
                "monto_gs": m_gs_adj,
                "nro_boleta": a.nro_comprobante or "—",
                "codigo_autorizacion": a.codigo_autorizacion or "—",
                "nsu": "—",
                "tarjeta_marca": a.banco_entidad or "Tesorería / Manual",
                "tarjeta_pan": "—",
                "titular": a.titular or "—",
                "es_reclasificado": True,
                "origen_forma_pago": a.origen_forma_pago,
                "banco_entidad": a.banco_entidad,
                "motivo": a.motivo,
            }
            vouchers.append(voucher_adj)
            if c_key in vouchers_by_channel:
                vouchers_by_channel[c_key]["total_esperado_gs"] += m_gs_adj
                vouchers_by_channel[c_key]["cantidad_esperada"] += 1
                vouchers_by_channel[c_key]["vouchers"].append(voucher_adj)
            else:
                inst_info = CHANNEL_TO_INSTRUMENT_TYPE.get(c_key, ("DOCUMENTOS_VALOR", "Documentos de Pago", "file-check", 5))
                vouchers_by_channel[c_key] = {
                    "canal_key": c_key,
                    "canal_label": a.destino_canal_label,
                    "icon": inst_info[2],
                    "total_esperado_gs": m_gs_adj,
                    "cantidad_esperada": 1,
                    "vouchers": [voucher_adj],
                }

        # Si el origen es un medio no efectivo (ej: Dinelco, Tarjeta Débito), remover/descontar del canal origen
        if o_key not in ["EFECTIVO", "EFECTIVO_PYG"]:
            matched_o = None
            if o_key in vouchers_by_channel:
                matched_o = o_key
            else:
                for k in vouchers_by_channel:
                    if ("DINELCO" in o_key and "DINELCO" in k) or \
                       ("BANCARD" in o_key and "BANCARD" in k) or \
                       ("DEBITO" in o_key and "DEBITO" in k) or \
                       ("CREDITO" in o_key and "CREDITO" in k) or \
                       ("TARJETA" in o_key and ("DEBITO" in k or "CREDITO" in k)) or \
                       ("QR" in o_key and "QR" in k) or \
                       ("PIX" in o_key and "PIX" in k) or \
                       ("EXTRA_CLUB" in o_key and "EXTRA_CLUB" in k):
                        matched_o = k
                        break
            if matched_o and matched_o in vouchers_by_channel:
                removed = False
                for orig_v in list(vouchers_by_channel[matched_o]["vouchers"]):
                    matches = False
                    if a.sale_id and orig_v.get("sale_id") == str(a.sale_id):
                        matches = True
                    elif a.ticket_numero and (orig_v.get("numero_ticket") == str(a.ticket_numero) or str(a.ticket_numero) in str(orig_v.get("numero_ticket"))):
                        matches = True
                    elif not orig_v.get("es_reclasificado") and abs(float(orig_v.get("monto_gs", 0)) - m_gs_adj) < 1.0:
                        matches = True
                    if matches:
                        vouchers_by_channel[matched_o]["vouchers"].remove(orig_v)
                        if orig_v in vouchers:
                            vouchers.remove(orig_v)
                        removed = True
                        break
                if removed:
                    vouchers_by_channel[matched_o]["total_esperado_gs"] = max(0.0, vouchers_by_channel[matched_o]["total_esperado_gs"] - m_gs_adj)
                    vouchers_by_channel[matched_o]["cantidad_esperada"] = max(0, vouchers_by_channel[matched_o]["cantidad_esperada"] - 1)

    # 5b. Inyectar comprobantes de Devoluciones y Notas de Crédito que afectan medios no efectivo
    returns_punteo_res = await db.execute(
        select(Return, NotaCreditoDebito.numero, Sale.numero.label("sale_numero"))
        .outerjoin(NotaCreditoDebito, Return.nota_credito_id == NotaCreditoDebito.id)
        .join(Sale, Return.sale_id == Sale.id)
        .where(
            Sale.session_id == sid,
            Return.estado.in_(["aprobado", "aprobada", "Aprobado", "APROBADO"]),
        )
        .order_by(Return.fecha.asc())
    )
    returns_punteo_rows = returns_punteo_res.all()

    for ret_p, nc_num, s_num in returns_punteo_rows:
        m_gs_dev = float(ret_p.total or 0)
        orig_pays = sale_payments_map.get(ret_p.sale_id, [])
        target_ch = None
        target_label = None
        for op in orig_pays:
            op_fp = (op.forma_pago or "").upper().strip()
            if "EFECTIVO" not in op_fp:
                op_pos_op = getattr(op, "pos_tipo_operacion", None)
                op_pos_nom = getattr(op, "nombre_tarjeta", None)
                op_plug_op = getattr(op, "plug_tipo_operacion", None)
                target_ch, target_label, _, _ = classify_payment_channel(op_fp, op.moneda, op_pos_op, op_pos_nom, op_plug_op, _prov_vigente(getattr(op, "proveedor", None), getattr(op, "fecha", None)))
                break

        # Si la venta original se pagó en efectivo:
        # La devolución fue en efectivo físico de gaveta (ya contemplada en el arqueo de billetes).
        # NO genera comprobante físico de pago no-efectivo para cotejar/puntear en Tesorería.
        if not target_ch:
            continue

        voucher_dev = {
            "id": f"dev_{str(ret_p.id)}",
            "return_id": str(ret_p.id),
            "sale_id": str(ret_p.sale_id),
            "fecha": ret_p.fecha.isoformat() if ret_p.fecha else None,
            "numero_ticket": f"NC {nc_num or 'S/N'}",
            "tipo_comprobante": "Nota de Crédito / Devolución",
            "medio_pago": f"{target_label} (Devolución)",
            "canal_key": target_ch,
            "moneda": "PYG",
            "monto_original": -m_gs_dev,
            "monto_gs": -m_gs_dev,
            "nro_boleta": nc_num or str(ret_p.numero),
            "codigo_autorizacion": f"DEV: {ret_p.numero}",
            "nsu": "—",
            "tarjeta_marca": "Nota de Crédito",
            "tarjeta_pan": "—",
            "titular": f"Ref. Factura {s_num or '—'}",
            "es_devolucion": True,
            "motivo": ret_p.motivo,
        }
        vouchers.append(voucher_dev)
        if target_ch in vouchers_by_channel:
            vouchers_by_channel[target_ch]["total_esperado_gs"] = max(0.0, vouchers_by_channel[target_ch]["total_esperado_gs"] - m_gs_dev)
            vouchers_by_channel[target_ch]["vouchers"].append(voucher_dev)

    # 6. Enriquecer vouchers con Tipo de Instrumento y Ordenar
    for v in vouchers:
        ck = v.get("canal_key") or "OTROS"
        inst = CHANNEL_TO_INSTRUMENT_TYPE.get(ck, ("DOCUMENTOS_VALOR", "Documentos Físicos y Cheques", "file-check", 5))
        v["tipo_instrumento_key"] = inst[0]
        v["tipo_instrumento_label"] = inst[1]
        v["tipo_instrumento_icon"] = inst[2]
        v["tipo_instrumento_orden"] = inst[3]

    vouchers.sort(key=lambda v: (
        v.get("tipo_instrumento_orden", 99),
        v.get("canal_key", ""),
        v.get("fecha") or "",
    ))

    summary_por_canal = {
        k: {
            "canal_key": v["canal_key"],
            "label": v["canal_label"],
            "cantidad": v["cantidad_esperada"],
            "monto_gs": v["total_esperado_gs"],
            "icon": v["icon"],
            "tipo_instrumento_key": CHANNEL_TO_INSTRUMENT_TYPE.get(k, ("DOCUMENTOS_VALOR", "Documentos de Pago", "file-check", 5))[0],
            "tipo_instrumento_label": CHANNEL_TO_INSTRUMENT_TYPE.get(k, ("DOCUMENTOS_VALOR", "Documentos de Pago", "file-check", 5))[1],
            "tipo_instrumento_orden": CHANNEL_TO_INSTRUMENT_TYPE.get(k, ("DOCUMENTOS_VALOR", "Documentos de Pago", "file-check", 5))[3],
        }
        for k, v in vouchers_by_channel.items()
        if v["cantidad_esperada"] > 0 or len(v.get("vouchers", [])) > 0
    }
    summary_final = summary_por_canal

    # 7. Construir estructura agrupada por Tipo de Instrumento
    grupos_por_instrumento = []
    for inst_key, inst_label, inst_icon, inst_orden in INSTRUMENT_TYPE_ORDER:
        if inst_key == "EFECTIVO":
            continue
        canales_del_inst = [c for c in summary_por_canal.values() if c.get("tipo_instrumento_key") == inst_key]
        if canales_del_inst:
            tot_inst_gs = sum(c["monto_gs"] for c in canales_del_inst)
            tot_inst_cant = sum(c["cantidad"] for c in canales_del_inst)
            grupos_por_instrumento.append({
                "instrumento_key": inst_key,
                "label": inst_label,
                "icon": inst_icon,
                "orden": inst_orden,
                "total_gs": tot_inst_gs,
                "total_vouchers": tot_inst_cant,
                "canales": canales_del_inst,
            })

    recon = session_data.get("recon") or {}
    contado_neto_pyg = float(recon.get("contado_pyg") if recon.get("contado_pyg") is not None else (session_data.get("monto_cierre") or 0))
    contado_neto_brl = float(recon.get("contado_brl") if recon.get("contado_brl") is not None else (session_data.get("monto_efectivo_brl") or 0))
    contado_neto_usd = float(recon.get("contado_usd") if recon.get("contado_usd") is not None else (session_data.get("monto_efectivo_usd") or 0))

    res_h = await db.execute(
        select(CashHandoff).where(CashHandoff.session_id == sid).order_by(CashHandoff.created_at.desc()).limit(1)
    )
    h_obj = res_h.scalar_one_or_none()

    decl_pyg = float(h_obj.monto_pyg) if (h_obj and h_obj.estado == "confirmado") else contado_neto_pyg
    decl_brl = float(h_obj.monto_brl) if (h_obj and h_obj.estado == "confirmado" and h_obj.monto_brl is not None) else contado_neto_brl
    decl_usd = float(h_obj.monto_usd) if (h_obj and h_obj.estado == "confirmado" and h_obj.monto_usd is not None) else contado_neto_usd

    handoff_dict = {
        "id": str(h_obj.id) if h_obj else None,
        "estado": h_obj.estado if h_obj else "pendiente",
        "monto_declarado_pyg": decl_pyg,
        "monto_declarado_brl": decl_brl,
        "monto_declarado_usd": decl_usd,
        "monto_confirmado_pyg": float(h_obj.monto_confirmado_pyg) if h_obj and h_obj.monto_confirmado_pyg is not None else None,
        "monto_confirmado_brl": float(h_obj.monto_confirmado_brl) if h_obj and h_obj.monto_confirmado_brl is not None else None,
        "monto_confirmado_usd": float(h_obj.monto_confirmado_usd) if h_obj and h_obj.monto_confirmado_usd is not None else None,
        "discrepancia_confirmacion": h_obj.discrepancia_confirmacion if h_obj else False,
        "recibido_por_nombre": h_obj.recibido_por_nombre if h_obj else None,
        "fecha_confirmacion": _to_asuncion_tz(h_obj.fecha_confirmacion).strftime("%d/%m/%Y %H:%M") if h_obj and h_obj.fecha_confirmacion else None,
        "observaciones": h_obj.observaciones if h_obj else None,
    }
    session_data["handoff"] = handoff_dict

    # 8. Consultar auditoría previa de comprobantes persistida
    res_audit = await db.execute(
        select(CashSessionPunteoItem).where(CashSessionPunteoItem.session_id == sid)
    )
    audit_items = list(res_audit.scalars().all())
    audit_map = {item.voucher_id: item for item in audit_items}
    has_audit = len(audit_items) > 0

    tot_vouchers_sistema_gs = Decimal("0")
    tot_vouchers_fisico_gs = Decimal("0")
    count_conformes = 0
    count_faltantes = 0
    count_discrepantes = 0

    for v in vouchers:
        vid = str(v.get("id"))
        v_sis = Decimal(str(v.get("monto_gs") or 0))
        tot_vouchers_sistema_gs += v_sis
        if vid in audit_map:
            it = audit_map[vid]
            v["audit_estado"] = it.estado
            v["monto_fisico"] = float(it.monto_fisico)
            v["diferencia_gs"] = float(it.diferencia_gs)
            v["audit_observacion"] = it.observacion
            tot_vouchers_fisico_gs += Decimal(str(it.monto_fisico))
            if it.estado == "conforme":
                count_conformes += 1
            elif it.estado == "faltante":
                count_faltantes += 1
            elif it.estado == "discrepante":
                count_discrepantes += 1
        else:
            v["audit_estado"] = "conforme"
            v["monto_fisico"] = float(v_sis)
            v["diferencia_gs"] = 0.0
            v["audit_observacion"] = None
            tot_vouchers_fisico_gs += v_sis
            count_conformes += 1

    dif_vouchers_gs = tot_vouchers_fisico_gs - tot_vouchers_sistema_gs
    estado_dictamen = "CONFORME" if (count_faltantes == 0 and count_discrepantes == 0 and dif_vouchers_gs == 0) else "OBSERVADO"

    punteo_audit = {
        "auditado": has_audit,
        "auditor_nombre": audit_items[0].auditor_nombre if has_audit else None,
        "fecha_audit": _to_asuncion_tz(audit_items[0].updated_at or audit_items[0].created_at).strftime("%d/%m/%Y %H:%M") if has_audit and audit_items[0].created_at else None,
        "estado_dictamen": estado_dictamen,
        "total_sistema_gs": float(tot_vouchers_sistema_gs),
        "total_fisico_gs": float(tot_vouchers_fisico_gs),
        "diferencia_vouchers_gs": float(dif_vouchers_gs),
        "count_conformes": count_conformes,
        "count_faltantes": count_faltantes,
        "count_discrepantes": count_discrepantes,
        "items_dict": {
            item.voucher_id: {
                "estado": item.estado,
                "monto_fisico": float(item.monto_fisico),
                "diferencia_gs": float(item.diferencia_gs),
                "observacion": item.observacion,
            }
            for item in audit_items
        },
    }

    # Actualizar canales con totales físicos y diferencias
    for c in vouchers_by_channel.values():
        ch_vouchers = c.get("vouchers") or []
        ch_sis = sum(float(v.get("monto_gs") or 0) for v in ch_vouchers)
        ch_fis = sum(float(v.get("monto_fisico") if v.get("monto_fisico") is not None else (v.get("monto_gs") or 0)) for v in ch_vouchers)
        ch_dif = ch_fis - ch_sis
        ch_faltantes = sum(1 for v in ch_vouchers if v.get("audit_estado") == "faltante")
        ch_discrepantes = sum(1 for v in ch_vouchers if v.get("audit_estado") == "discrepante")
        c["total_esperado_gs"] = ch_sis
        c["cantidad_esperada"] = len(ch_vouchers)
        c["monto_fisico_gs"] = ch_fis
        c["diferencia_gs"] = ch_dif
        c["cant_faltantes"] = ch_faltantes
        c["cant_discrepantes"] = ch_discrepantes
        c["dictamen"] = "CONFORME" if (ch_dif == 0 and ch_faltantes == 0 and ch_discrepantes == 0) else "OBSERVADO"

    for k, v in summary_final.items():
        matching = vouchers_by_channel.get(k)
        if matching:
            v["total_esperado_gs"] = matching["total_esperado_gs"]
            v["cantidad"] = matching["cantidad_esperada"]
            v["monto_gs"] = matching["total_esperado_gs"]
            v["monto_fisico_gs"] = matching["monto_fisico_gs"]
            v["diferencia_gs"] = matching["diferencia_gs"]
            v["dictamen"] = matching["dictamen"]

    for grp in grupos_por_instrumento:
        grp["total_fisico_gs"] = sum(c.get("monto_fisico_gs", c.get("monto_gs", 0)) for c in grp.get("canales", []))
        grp["diferencia_gs"] = grp["total_fisico_gs"] - grp.get("total_gs", 0)

    canales_activos = [c for c in vouchers_by_channel.values() if c["cantidad_esperada"] > 0]

    return {
        "session_data": session_data,
        "recon": recon,
        "handoff": handoff_dict,
        "summary_by_method": summary_final,
        "grupos_por_instrumento": grupos_por_instrumento,
        "adjustments": adjustments_out,
        "total_ajustes_gs": sum(a["monto_gs"] for a in adjustments_out),
        "payments_breakdown": breakdown,
        "vouchers": vouchers,
        "grupos_comprobantes": canales_activos,
        "total_vouchers": len(vouchers),
        "punteo_audit": punteo_audit,
        "total_vouchers_sistema_gs": float(tot_vouchers_sistema_gs),
        "total_vouchers_fisico_gs": float(tot_vouchers_fisico_gs),
        "diferencia_vouchers_gs": float(dif_vouchers_gs),
        "sales_index": sales_index,
    }


async def get_session_acta_verificacion_data(db: AsyncSession, session_id: str, company_id: str) -> dict | None:
    """Obtiene los datos integrales para el Acta de Verificación y Recepción de Tesorería."""
    punteo = await get_session_punteo_data(db, session_id, company_id)
    if not punteo:
        return None
    recon = punteo.get("recon") or await get_session_reconciliation_data(db, session_id)
    return {
        "session_data": punteo["session_data"],
        "recon": recon,
        "punteo_data": punteo,
    }


async def create_payment_adjustment(
    db: AsyncSession,
    session_id: str,
    company_id: str,
    user_id: str,
    user_nombre: str,
    data: dict,
) -> dict:
    """Registra una reclasificación en Tesorería: un pago cobrado como efectivo en el POS
    que físicamente se rindió con un comprobante (Transferencia SIPAP, Voucher POS, etc.)."""
    cid = uuid.UUID(company_id)
    sid = uuid.UUID(session_id)

    res = await db.execute(
        select(CashSession, CashRegister)
        .join(CashRegister, CashRegister.id == CashSession.register_id)
        .where(CashSession.id == sid, CashRegister.company_id == cid)
        .with_for_update(of=CashSession)
    )
    row = res.first()
    if not row:
        raise ValueError("Sesión de caja no encontrada")

    session_obj = getattr(row, "CashSession", None) or row[0]
    register_obj = getattr(row, "CashRegister", None) or row[1]
    caja_nombre = getattr(register_obj, "nombre", None) or getattr(register_obj, "codigo", None) or f"Caja {sid}"

    d_key = data["destino_canal_key"]
    if d_key in ["EFECTIVO", "EFECTIVO_PYG"]:
        d_key = "EFECTIVO_PYG"
        d_label = "Efectivo en Gaveta"
    else:
        d_label = data.get("destino_canal_label")
        if not d_label:
            matched = PAYMENT_CHANNEL_MAP.get(d_key)
            d_label = matched[1] if matched else d_key.replace("_", " ").title()

    m_gs = Decimal(str(data.get("monto_gs") or 0))
    if m_gs <= 0:
        raise ValueError("El monto de la reclasificación debe ser mayor a 0 Gs.")

    origen_fp = (data.get("origen_forma_pago") or "EFECTIVO").upper().strip()

    # 🛡️ Validación de Ticket y Origen Real en POS
    ticket_num = (data.get("ticket_numero") or "").strip()
    sale_id_str = data.get("sale_id")
    if sale_id_str or ticket_num:
        s_query = select(Sale).where(Sale.session_id == sid)
        if sale_id_str:
            try:
                s_query = s_query.where(Sale.id == uuid.UUID(sale_id_str))
            except Exception:
                pass
        else:
            s_query = s_query.where(
                or_(
                    Sale.numero == ticket_num,
                    Sale.numero.ilike(f"%{ticket_num}"),
                    Sale.numero_interno == ticket_num,
                    Sale.numero_interno.ilike(f"%{ticket_num}"),
                )
            ).order_by(Sale.created_at.desc())
        s_res = await db.execute(s_query)
        sale_obj = s_res.scalar_one_or_none()
        if sale_obj:
            data["sale_id"] = str(sale_obj.id)
            if not data.get("ticket_numero"):
                data["ticket_numero"] = sale_obj.numero
            sp_res = await db.execute(select(SalePayment).where(SalePayment.sale_id == sale_obj.id))
            sale_pays = list(sp_res.scalars().all())
            is_cash_sale = any("EFECTIVO" in (p.forma_pago or "").upper() for p in sale_pays)

            # Si la factura fue cobrada en POS como EFECTIVO y se envía un origen no-efectivo:
            if is_cash_sale and origen_fp not in ["EFECTIVO", "EFECTIVO_PYG"]:
                raise ValueError(
                    f"La factura N° {sale_obj.numero} fue cobrada en POS como EFECTIVO. "
                    f"El origen no puede ser '{origen_fp}'. Si el cliente pagó con comprobante físico pero "
                    f"la cajera presionó Efectivo, debe seleccionarse 'Efectivo en Gaveta' como origen para descontar el efectivo esperado."
                )

    # 🛡️ Validación de Origen No Efectivo contra cobros reales del turno
    if origen_fp not in ["EFECTIVO", "EFECTIVO_PYG"]:
        punteo_info = await get_session_punteo_data(db, session_id, company_id)
        if punteo_info:
            summary = punteo_info.get("summary_by_method", {})
            matched_ch = None
            if origen_fp in summary:
                matched_ch = summary[origen_fp]
            else:
                for k, v in summary.items():
                    if (
                        ("DINELCO" in origen_fp and "DINELCO" in k)
                        or ("BANCARD" in origen_fp and "BANCARD" in k)
                        or ("DEBITO" in origen_fp and "DEBITO" in k)
                        or ("CREDITO" in origen_fp and "CREDITO" in k)
                        or ("QR" in origen_fp and "QR" in k)
                        or ("PIX" in origen_fp and "PIX" in k)
                        or ("EXTRA_CLUB" in origen_fp and "EXTRA_CLUB" in k)
                    ):
                        matched_ch = v
                        break

            if not matched_ch or float(matched_ch.get("monto_gs") or 0) <= 0:
                raise ValueError(
                    f"No es posible reclasificar desde '{origen_fp}': este turno no tiene "
                    f"ningún cobro registrado en ese canal electrónico."
                )
            disponible_ch = Decimal(str(matched_ch.get("monto_gs") or 0))
            if m_gs > disponible_ch:
                raise ValueError(
                    f"El monto a reclasificar (₲ {m_gs:,.0f}) supera el total disponible "
                    f"en '{matched_ch.get('label') or origen_fp}' (₲ {disponible_ch:,.0f})."
                )

    # 🎟️ CANJE ATÓMICO DE VALE DE CONVENIO SI EL DESTINO ES VALE_CONVENIO
    voucher_id_str = data.get("voucher_id")
    if d_key == "VALE_CONVENIO":
        from api.src.vouchers.models import InstitutionalVoucher
        from api.src.vouchers.service import normalize_barcode

        voucher = None
        if voucher_id_str:
            try:
                v_uuid = uuid.UUID(str(voucher_id_str))
                v_res = await db.execute(
                    select(InstitutionalVoucher).where(
                        InstitutionalVoucher.id == v_uuid,
                        InstitutionalVoucher.company_id == cid,
                    ).with_for_update()
                )
                voucher = v_res.scalars().first()
            except Exception:
                pass

        if not voucher and data.get("nro_comprobante"):
            comp = data["nro_comprobante"].strip()
            variants = normalize_barcode(comp)
            v_res = await db.execute(
                select(InstitutionalVoucher).where(
                    InstitutionalVoucher.company_id == cid,
                    or_(
                        InstitutionalVoucher.codigo_barras.in_(variants),
                        InstitutionalVoucher.numero_vale.in_(variants),
                    )
                ).with_for_update()
            )
            voucher = v_res.scalars().first()

        if voucher:
            if voucher.estado != "ACTIVO" and voucher.canjeado_en_caja_session_id != sid:
                raise ValueError(f"El vale N° {voucher.numero_vale} ({voucher.convenio_nombre}) ya se encuentra {voucher.estado} previamente.")

            voucher.estado = "CANJEADO"
            voucher.saldo_disponible = Decimal("0")
            voucher.canjeado_en_caja_session_id = sid
            voucher.canjeado_caja_numero = caja_nombre
            voucher.canjeado_por_usuario_id = uuid.UUID(user_id) if user_id else None
            voucher.canjeado_at = datetime.now(timezone.utc)
            voucher.notas = (voucher.notas or "") + f" [Canjeado en Punteo de Caja por reclasificación de efectivo en sesión {sid}]"

            # Asociamos el ID del vale en codigo_autorizacion del ajuste
            data["codigo_autorizacion"] = str(voucher.id)
            if not data.get("nro_comprobante"):
                data["nro_comprobante"] = voucher.codigo_barras
            if not data.get("titular"):
                data["titular"] = voucher.convenio_nombre

    adj = CashSessionPaymentAdjustment(
        company_id=cid,
        session_id=sid,
        sale_id=uuid.UUID(data["sale_id"]) if data.get("sale_id") else None,
        ticket_numero=data.get("ticket_numero"),
        origen_forma_pago=data.get("origen_forma_pago") or "EFECTIVO",
        destino_canal_key=d_key,
        destino_canal_label=d_label,
        monto_gs=m_gs,
        moneda=data.get("moneda") or "PYG",
        nro_comprobante=data.get("nro_comprobante"),
        banco_entidad=data.get("banco_entidad"),
        titular=data.get("titular"),
        codigo_autorizacion=data.get("codigo_autorizacion"),
        motivo=data.get("motivo"),
        registrado_por_id=uuid.UUID(user_id) if user_id else None,
        registrado_por_nombre=user_nombre,
    )
    db.add(adj)
    await db.commit()
    await db.refresh(adj)

    # 🔄 Auto-sincronizar pre-asientos de Bancos si esta sesión ya fue incorporada a Bóveda & Bancos
    chk_bt = await db.execute(
        select(BankTransaction.id).where(
            BankTransaction.company_id == cid,
            BankTransaction.referencia.like(f"ARQUEO-{str(sid)[:8]}-%"),
        ).limit(1)
    )
    if chk_bt.scalar_one_or_none():
        try:
            await incorporate_session_to_vault_and_banks(
                db, str(sid), str(cid),
                str(user_id) if user_id else str(uuid.uuid4()),
                user_nombre or "Tesorería",
                observaciones="Auto-sincronización tras ajuste de reclasificación",
            )
        except Exception as e:
            logger.warning(f"No se pudo auto-sincronizar bancos tras ajuste de reclasificación: {e}")

    return {
        "id": str(adj.id),
        "company_id": str(adj.company_id),
        "session_id": str(adj.session_id),
        "sale_id": str(adj.sale_id) if adj.sale_id else None,
        "ticket_numero": adj.ticket_numero,
        "origen_forma_pago": adj.origen_forma_pago,
        "destino_canal_key": adj.destino_canal_key,
        "destino_canal_label": adj.destino_canal_label,
        "monto_gs": float(adj.monto_gs),
        "moneda": adj.moneda,
        "nro_comprobante": adj.nro_comprobante,
        "banco_entidad": adj.banco_entidad,
        "titular": adj.titular,
        "codigo_autorizacion": adj.codigo_autorizacion,
        "motivo": adj.motivo,
        "registrado_por_id": str(adj.registrado_por_id) if adj.registrado_por_id else None,
        "registrado_por_nombre": adj.registrado_por_nombre,
        "created_at": _to_asuncion_tz(adj.created_at).strftime("%d/%m/%Y %H:%M") if adj.created_at else None,
    }


async def list_payment_adjustments(db: AsyncSession, session_id: str, company_id: str) -> list[dict]:
    cid = uuid.UUID(company_id)
    sid = uuid.UUID(session_id)
    res = await db.execute(
        select(CashSessionPaymentAdjustment)
        .where(CashSessionPaymentAdjustment.session_id == sid, CashSessionPaymentAdjustment.company_id == cid)
        .order_by(CashSessionPaymentAdjustment.created_at.asc())
    )
    adjustments = res.scalars().all()
    return [
        {
            "id": str(a.id),
            "company_id": str(a.company_id),
            "session_id": str(a.session_id),
            "sale_id": str(a.sale_id) if a.sale_id else None,
            "ticket_numero": a.ticket_numero,
            "origen_forma_pago": a.origen_forma_pago,
            "destino_canal_key": a.destino_canal_key,
            "destino_canal_label": a.destino_canal_label,
            "monto_gs": float(a.monto_gs),
            "moneda": a.moneda,
            "nro_comprobante": a.nro_comprobante,
            "banco_entidad": a.banco_entidad,
            "titular": a.titular,
            "codigo_autorizacion": a.codigo_autorizacion,
            "motivo": a.motivo,
            "registrado_por_id": str(a.registrado_por_id) if a.registrado_por_id else None,
            "registrado_por_nombre": a.registrado_por_nombre,
            "created_at": _to_asuncion_tz(a.created_at).strftime("%d/%m/%Y %H:%M") if a.created_at else None,
        }
        for a in adjustments
    ]


async def delete_payment_adjustment(db: AsyncSession, adjustment_id: str, session_id: str, company_id: str, user_id: str | None = None) -> bool:
    cid = uuid.UUID(company_id)
    sid = uuid.UUID(session_id)
    aid = uuid.UUID(adjustment_id)
    res = await db.execute(
        select(CashSessionPaymentAdjustment)
        .where(
            CashSessionPaymentAdjustment.id == aid,
            CashSessionPaymentAdjustment.session_id == sid,
            CashSessionPaymentAdjustment.company_id == cid,
        )
    )
    adj = res.scalar_one_or_none()
    if not adj:
        raise ValueError("Ajuste de reclasificación no encontrado")

    # 🎟️ REACTIVACIÓN DEL VALE SI ERA UN VALE_CONVENIO
    if adj.destino_canal_key == "VALE_CONVENIO":
        from api.src.vouchers.models import InstitutionalVoucher
        voucher_target = None
        if adj.codigo_autorizacion:
            try:
                v_id = uuid.UUID(adj.codigo_autorizacion)
                v_res = await db.execute(
                    select(InstitutionalVoucher).where(
                        InstitutionalVoucher.id == v_id,
                        InstitutionalVoucher.company_id == cid,
                    ).with_for_update()
                )
                voucher_target = v_res.scalars().first()
            except Exception:
                pass

        if not voucher_target and adj.nro_comprobante:
            v_res = await db.execute(
                select(InstitutionalVoucher).where(
                    InstitutionalVoucher.company_id == cid,
                    InstitutionalVoucher.codigo_barras == adj.nro_comprobante,
                ).with_for_update()
            )
            voucher_target = v_res.scalars().first()

        if voucher_target and voucher_target.canjeado_en_caja_session_id == sid:
            voucher_target.estado = "ACTIVO"
            voucher_target.saldo_disponible = voucher_target.monto_inicial
            voucher_target.canjeado_en_caja_session_id = None
            voucher_target.canjeado_at = None
            voucher_target.notas = (voucher_target.notas or "") + " [Reactivado al eliminar reclasificación en punteo]"

    await db.delete(adj)
    await db.commit()

    # 🔄 Auto-sincronizar pre-asientos de Bancos si esta sesión ya fue incorporada a Bóveda & Bancos
    chk_bt = await db.execute(
        select(BankTransaction.id).where(
            BankTransaction.company_id == cid,
            BankTransaction.referencia.like(f"ARQUEO-{str(sid)[:8]}-%"),
        ).limit(1)
    )
    if chk_bt.scalar_one_or_none():
        try:
            await incorporate_session_to_vault_and_banks(
                db, str(sid), str(cid),
                str(user_id) if user_id else str(uuid.uuid4()),
                "Tesorería",
                observaciones="Auto-sincronización tras eliminación de reclasificación",
            )
        except Exception as e:
            logger.warning(f"No se pudo auto-sincronizar bancos tras eliminación de reclasificación: {e}")

    return True


async def list_available_vales_convenio(
    db: AsyncSession,
    company_id: str,
    search: str | None = None,
    convenio: str | None = None,
    limit: int = 60,
) -> list[dict]:
    """Lista los Vales de Convenio institucionales activos disponibles para estirar
    en la reclasificación de cobros en Tesorería y Punteo de Caja."""
    from api.src.vouchers.models import InstitutionalVoucher
    from api.src.vouchers.service import normalize_barcode

    try:
        cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))
    except Exception:
        return []

    query = (
        select(InstitutionalVoucher)
        .where(
            InstitutionalVoucher.company_id == cid,
            InstitutionalVoucher.estado == "ACTIVO",
            InstitutionalVoucher.saldo_disponible > 0,
        )
        .order_by(InstitutionalVoucher.convenio_nombre.asc(), InstitutionalVoucher.numero_vale.asc())
    )

    if convenio:
        query = query.where(InstitutionalVoucher.convenio_nombre.ilike(f"%{convenio.strip()}%"))

    if search:
        s = search.strip()
        variants = normalize_barcode(s)
        conds = [
            InstitutionalVoucher.numero_vale.in_(variants),
            InstitutionalVoucher.codigo_barras.in_(variants),
            InstitutionalVoucher.convenio_nombre.ilike(f"%{s}%"),
        ]
        conds.append(InstitutionalVoucher.cliente_razon_social.ilike(f"%{s}%"))
        conds.append(InstitutionalVoucher.beneficiario_nombre.ilike(f"%{s}%"))
        query = query.where(or_(*conds))

    if limit:
        query = query.limit(limit)

    res = await db.execute(query)
    vouchers = res.scalars().all()

    return [
        {
            "id": str(v.id),
            "convenio_nombre": v.convenio_nombre,
            "cliente_ruc": v.cliente_ruc,
            "cliente_razon_social": v.cliente_razon_social,
            "numero_vale": v.numero_vale,
            "codigo_barras": v.codigo_barras,
            "monto_inicial": float(v.monto_inicial),
            "saldo_disponible": float(v.saldo_disponible),
            "fecha_vencimiento": v.fecha_vencimiento.strftime("%d/%m/%Y") if v.fecha_vencimiento else None,
            "estado": v.estado,
            "beneficiario_nombre": v.beneficiario_nombre,
            "factura_emision_numero": v.factura_emision_numero,
        }
        for v in vouchers
    ]



async def list_emitted_notas_credito(
    db: AsyncSession,
    company_id: str,
    search: str | None = None,
    session_id: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """Lista las Notas de Crédito emitidas en el sistema para facilitar la reclasificación
    de comprobantes en Tesorería y cuadre de caja."""
    try:
        cid = company_id if isinstance(company_id, uuid.UUID) else uuid.UUID(str(company_id))
    except Exception:
        return []

    query = (
        select(
            NotaCreditoDebito.id,
            NotaCreditoDebito.numero,
            NotaCreditoDebito.motivo,
            NotaCreditoDebito.total,
            NotaCreditoDebito.created_at,
            NotaCreditoDebito.estado,
            Sale.id.label("sale_id"),
            Sale.numero.label("sale_numero"),
            Sale.numero_interno.label("sale_numero_interno"),
            Sale.total.label("sale_total"),
            Sale.fecha.label("sale_fecha"),
            CashSession.id.label("session_id"),
            CashSession.cajero_nombre,
            CashRegister.nombre.label("caja_nombre"),
        )
        .select_from(NotaCreditoDebito)
        .join(Sale, Sale.id == NotaCreditoDebito.sale_id)
        .outerjoin(CashSession, CashSession.id == Sale.session_id)
        .outerjoin(CashRegister, CashRegister.id == CashSession.register_id)
        .where(
            NotaCreditoDebito.company_id == cid,
            NotaCreditoDebito.tipo.ilike("%credito%"),
        )
        .order_by(NotaCreditoDebito.created_at.desc())
        .limit(limit)
    )

    if session_id:
        try:
            query = query.where(Sale.session_id == uuid.UUID(session_id))
        except Exception:
            pass

    result = await db.execute(query)
    rows = result.all()

    items = []
    for r in rows:
        dt_py = _to_asuncion_tz(r.created_at)
        fecha_str = dt_py.strftime("%d/%m/%Y %H:%M") if dt_py else ""

        if search:
            s_low = search.lower()
            text_pool = f"{r.numero or ''} {r.motivo or ''} {r.sale_numero or ''} {r.sale_numero_interno or ''} {r.cajero_nombre or ''} {r.caja_nombre or ''}".lower()
            if s_low not in text_pool:
                continue

        items.append({
            "id": str(r.id),
            "numero": r.numero,
            "motivo": r.motivo or "Devolución / Nota de Crédito",
            "total": float(r.total or 0),
            "total_gs": int(r.total or 0),
            "fecha": fecha_str,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "estado": r.estado,
            "sale_id": str(r.sale_id) if r.sale_id else None,
            "sale_numero": r.sale_numero,
            "sale_numero_interno": r.sale_numero_interno,
            "sale_total": float(r.sale_total or 0),
            "session_id": str(r.session_id) if r.session_id else None,
            "cajero_nombre": r.cajero_nombre or "Cajero POS",
            "caja_nombre": r.caja_nombre or "Caja POS",
        })

    return items



async def confirm_session_cash_reception(
    db: AsyncSession,
    session_id: str,
    company_id: str,
    user_id: str,
    user_nombre: str,
    monto_recibido_pyg: Decimal,
    monto_recibido_brl: Decimal = Decimal("0"),
    monto_recibido_usd: Decimal = Decimal("0"),
    observaciones: str | None = None,
    ajustar_declarado: bool = False,
) -> dict:
    """Asienta formalmente el recuento y recepción física del sobre de efectivo en Tesorería.
    Compara lo efectivamente contado en Tesorería contra lo declarado por la cajera/supervisora al cierre."""
    cid = uuid.UUID(company_id)
    sid = uuid.UUID(session_id)

    res = await db.execute(
        select(CashSession, CashRegister)
        .join(CashRegister, CashRegister.id == CashSession.register_id)
        .where(CashSession.id == sid, CashRegister.company_id == cid)
        .with_for_update(of=CashSession)
    )
    row = res.first()
    if not row:
        raise ValueError("Sesión de caja no encontrada")
    session_obj, register = row

    res_h = await db.execute(
        select(CashHandoff).where(CashHandoff.session_id == sid).order_by(CashHandoff.created_at.desc()).limit(1)
    )
    handoff = res_h.scalar_one_or_none()

    recon = await get_session_reconciliation_data(db, sid)
    contado_neto_pyg = Decimal(str(recon["contado_pyg"])) if recon else Decimal(str(session_obj.monto_cierre or 0))
    contado_neto_brl = Decimal(str(recon["contado_brl"])) if recon else Decimal("0")
    contado_neto_usd = Decimal(str(recon["contado_usd"])) if recon else Decimal("0")

    if not handoff:
        count_res = await db.execute(
            select(CashCount).where(CashCount.session_id == sid).order_by(CashCount.created_at.desc()).limit(1)
        )
        count = count_res.scalar_one_or_none()
        m_inicial_pyg = monto_recibido_pyg if ajustar_declarado else contado_neto_pyg
        m_inicial_brl = monto_recibido_brl if ajustar_declarado else contado_neto_brl
        m_inicial_usd = monto_recibido_usd if ajustar_declarado else contado_neto_usd
        if not count:
            count = CashCount(
                session_id=sid,
                monto_efectivo=m_inicial_pyg,
                monto_efectivo_brl=m_inicial_brl,
                monto_efectivo_usd=m_inicial_usd,
                monto_total=m_inicial_pyg,
                diferencia=Decimal("0"),
                observaciones="Arqueo generado automáticamente al recepcionar y asentar sobre de efectivo en Tesorería",
            )
            db.add(count)
            await db.flush()

        handoff = CashHandoff(
            company_id=cid,
            session_id=sid,
            cash_count_id=count.id if count else None,
            entregado_por=session_obj.user_id,
            entregado_por_nombre=session_obj.cajero_nombre,
            monto_pyg=m_inicial_pyg,
            monto_brl=m_inicial_brl,
            monto_usd=m_inicial_usd,
            estado="pendiente",
        )
        db.add(handoff)
        await db.flush()
    elif ajustar_declarado:
        handoff.monto_pyg = monto_recibido_pyg
        handoff.monto_brl = monto_recibido_brl
        handoff.monto_usd = monto_recibido_usd
        session_obj.monto_cierre = monto_recibido_pyg
        count_res = await db.execute(
            select(CashCount).where(CashCount.session_id == sid).order_by(CashCount.created_at.desc()).limit(1)
        )
        count = count_res.scalar_one_or_none()
        if count:
            count.monto_efectivo = monto_recibido_pyg
            count.monto_efectivo_brl = monto_recibido_brl
            count.monto_efectivo_usd = monto_recibido_usd
    elif handoff.estado == "pendiente" and (handoff.monto_pyg is None or handoff.monto_pyg <= 0):
        handoff.monto_pyg = contado_neto_pyg
        handoff.monto_brl = contado_neto_brl
        handoff.monto_usd = contado_neto_usd

    m_decl_pyg = Decimal(str(handoff.monto_pyg or 0))
    m_decl_brl = Decimal(str(handoff.monto_brl or 0))
    m_decl_usd = Decimal(str(handoff.monto_usd or 0))

    dif_pyg = monto_recibido_pyg - m_decl_pyg
    dif_brl = monto_recibido_brl - m_decl_brl
    dif_usd = monto_recibido_usd - m_decl_usd

    discrepancia = bool(dif_pyg != 0 or dif_brl != 0 or dif_usd != 0)

    handoff.monto_confirmado_pyg = monto_recibido_pyg
    handoff.monto_confirmado_brl = monto_recibido_brl
    handoff.monto_confirmado_usd = monto_recibido_usd
    handoff.discrepancia_confirmacion = discrepancia
    try:
        handoff.recibido_por = uuid.UUID(user_id)
    except Exception:
        handoff.recibido_por = None
    handoff.recibido_por_nombre = user_nombre
    handoff.fecha_confirmacion = datetime.now(timezone.utc)
    handoff.observaciones = observaciones
    handoff.estado = "confirmado"
    session_obj.estado = "verificada"

    now_py = datetime.now(TZ_ASUNCION).strftime("%d/%m/%Y %H:%M")
    res_adj = await db.execute(
        select(CashSessionPaymentAdjustment).where(
            CashSessionPaymentAdjustment.session_id == sid,
            CashSessionPaymentAdjustment.origen_forma_pago.in_(["EFECTIVO", "EFECTIVO_PYG"]),
        )
    )
    adj_ef_list = list(res_adj.scalars().all())
    tot_adj_ef_gs = sum(Decimal(str(a.monto_gs or 0)) for a in adj_ef_list)

    entrega_total_pyg = monto_recibido_pyg + tot_adj_ef_gs
    dif_entrega_pyg = entrega_total_pyg - m_decl_pyg

    if dif_pyg == 0 and dif_brl == 0:
        dictamen_txt = "CONFORME (Coincide con lo declarado)"
    elif tot_adj_ef_gs > 0 and abs(dif_entrega_pyg) <= Decimal("5000") and dif_brl == 0:
        dictamen_txt = f"CONFORME (Compensado por voucher en sobre reclasificado: +{tot_adj_ef_gs:,.0f} Gs.)"
    elif dif_pyg < 0 or dif_brl < 0:
        dictamen_txt = f"FALTANTE EN ENTREGA (Vino menos de lo declarado: {dif_pyg:+,.0f} Gs. / {dif_brl:+} R$)"
    else:
        dictamen_txt = f"SOBRANTE EN ENTREGA (Vino más de lo declarado: {dif_pyg:+,.0f} Gs. / {dif_brl:+} R$)"

    nota_rec = (
        f"\n[RECEPCIÓN Y RECUENTO DE EFECTIVO EN TESORERÍA ({now_py}) por {user_nombre}]: "
        f"Declarado: ₲ {float(m_decl_pyg):,.0f} | R$ {float(m_decl_brl):.2f}. "
        f"Recibido Físico: ₲ {float(monto_recibido_pyg):,.0f} | R$ {float(monto_recibido_brl):.2f}."
        f"{f' Vouchers en sobre: ₲ {float(tot_adj_ef_gs):,.0f}.' if tot_adj_ef_gs > 0 else ''} "
        f"Dictamen Custodia: {dictamen_txt}."
    )
    if observaciones:
        nota_rec += f" Obs: {observaciones.strip()}"
    session_obj.observaciones = (session_obj.observaciones or "") + nota_rec

    # ── Asegurar ingreso formal e inmediato en Bóveda Central (VaultEntry) ──
    entrega_key = f"entrega_cajero:{sid}"
    consumed_pyg_res = await db.execute(
        select(func.coalesce(func.sum(VaultEntry.monto_pyg), 0)).where(
            VaultEntry.company_id == cid,
            (
                (VaultEntry.session_entry_key == entrega_key)
                | (VaultEntry.handoff_id == handoff.id)
                | (VaultEntry.observaciones.ilike(f"%{str(sid)[:8]}%"))
            ),
            VaultEntry.origen == "entrega_cajero",
            VaultEntry.estado.in_(["depositado", "egreso_gasto", "pagado_proveedor"]),
        )
    )
    already_consumed_pyg = Decimal(str(consumed_pyg_res.scalar() or 0))
    if already_consumed_pyg > Decimal("0"):
        raise ValueError(
            f"Esta entrega de caja ya tuvo efectivo procesado/depositado en Bóveda (₲ {int(already_consumed_pyg):,}). "
            "No se puede volver a recepcionar ni modificar su monto en Guaraníes para evitar duplicaciones."
        )

    ve_res = await db.execute(
        select(VaultEntry).where(
            VaultEntry.company_id == cid,
            (
                (VaultEntry.session_entry_key == entrega_key)
                | (VaultEntry.handoff_id == handoff.id)
                | (VaultEntry.observaciones.ilike(f"%{str(sid)[:8]}%"))
            ),
            VaultEntry.origen == "entrega_cajero",
        ).order_by(VaultEntry.created_at.asc()).limit(1)
    )
    existing_ve = ve_res.scalar_one_or_none()

    if existing_ve:
        if not existing_ve.session_entry_key:
            existing_ve.session_entry_key = entrega_key
        if existing_ve.estado == "en_boveda":
            existing_ve.monto_pyg = monto_recibido_pyg
            existing_ve.monto_brl = monto_recibido_brl
            existing_ve.monto_usd = monto_recibido_usd
            if user_id:
                try:
                    existing_ve.registrado_por = uuid.UUID(user_id)
                except Exception:
                    pass
    else:
        if monto_recibido_pyg > 0 or monto_recibido_brl > 0 or monto_recibido_usd > 0:
            db.add(VaultEntry(
                company_id=cid,
                branch_id=register.branch_id if register else None,
                origen="entrega_cajero",
                handoff_id=handoff.id,
                monto_pyg=monto_recibido_pyg,
                monto_usd=monto_recibido_usd,
                monto_brl=monto_recibido_brl,
                estado="en_boveda",
                registrado_por=uuid.UUID(user_id) if user_id else None,
                session_entry_key=entrega_key,
                observaciones=f"Recepción y conteo físico en Tesorería [{str(sid)[:8]}] de {session_obj.cajero_nombre} ({register.nombre}). Obs: {observaciones or 'Conforme'}".strip(),
            ))

    await db.commit()
    await db.refresh(handoff)
    await db.refresh(session_obj)

    return {
        "status": "ok",
        "session_id": str(sid),
        "handoff_id": str(handoff.id),
        "monto_declarado_pyg": float(m_decl_pyg),
        "monto_declarado_brl": float(m_decl_brl),
        "monto_confirmado_pyg": float(monto_recibido_pyg),
        "monto_confirmado_brl": float(monto_recibido_brl),
        "diferencia_entrega_gs": float(dif_pyg),
        "diferencia_entrega_brl": float(dif_brl),
        "discrepancia": discrepancia,
        "recibido_por_nombre": user_nombre,
        "fecha_confirmacion": _to_asuncion_tz(handoff.fecha_confirmacion).strftime("%d/%m/%Y %H:%M"),
        "observaciones": observaciones,
        "dictamen": dictamen_txt,
    }


async def save_session_punteo_audit(
    db: AsyncSession,
    session_id: str,
    company_id: str,
    auditor_nombre: str,
    items: list[dict],
    observaciones_dictamen: str | None,
    diferencia_vouchers_gs: Decimal,
    monto_recibido_pyg: Decimal | None = None,
    monto_recibido_brl: Decimal | None = None,
    monto_recibido_usd: Decimal | None = None,
    observaciones_efectivo: str | None = None,
    user_id: str | None = None,
) -> dict:
    """Asienta formalmente el dictamen de auditoría y cotejo físico de comprobantes y efectivo."""
    cid = uuid.UUID(company_id)
    sid = uuid.UUID(session_id)

    res = await db.execute(
        select(CashSession)
        .join(CashRegister, CashRegister.id == CashSession.register_id)
        .where(CashSession.id == sid, CashRegister.company_id == cid)
    )
    session_obj = res.scalar_one_or_none()
    if not session_obj:
        raise ValueError("Sesión de caja no encontrada")

    # Si se proporcionó conteo físico de efectivo de tesorería, registrarlo
    cash_reception_res = None
    if monto_recibido_pyg is not None:
        cash_reception_res = await confirm_session_cash_reception(
            db=db,
            session_id=session_id,
            company_id=company_id,
            user_id=user_id or str(session_obj.user_id),
            user_nombre=auditor_nombre,
            monto_recibido_pyg=monto_recibido_pyg,
            monto_recibido_brl=monto_recibido_brl or Decimal("0"),
            monto_recibido_usd=monto_recibido_usd or Decimal("0"),
            observaciones=observaciones_efectivo,
        )

    # 1. Obtener los vouchers existentes para obtener sus montos de sistema con exactitud
    punteo_raw = await get_session_punteo_data(db, session_id, company_id)
    vouchers_map = {str(v["id"]): v for v in (punteo_raw.get("vouchers") if punteo_raw else [])}

    # 2. Reemplazar atómicamente los ítems de punteo para esta sesión
    await db.execute(
        delete(CashSessionPunteoItem).where(
            CashSessionPunteoItem.session_id == sid,
            CashSessionPunteoItem.company_id == cid,
        )
    )

    tot_sistema_calc = Decimal("0")
    tot_fisico_calc = Decimal("0")
    punteo_items_objs = []

    for it in items:
        vid = str(it.get("voucher_id") or "")
        if not vid:
            continue
        v_info = vouchers_map.get(vid, {})
        m_sis = Decimal(str(v_info.get("monto_gs") if v_info.get("monto_gs") is not None else (it.get("monto_sistema") or 0)))
        st = (it.get("estado") or "conforme").lower()

        if st == "faltante":
            m_fis = Decimal("0")
        elif st == "discrepante":
            m_fis = Decimal(str(it.get("monto_fisico") if it.get("monto_fisico") is not None else m_sis))
        else:  # conforme
            st = "conforme"
            m_fis = m_sis

        dif = m_fis - m_sis
        tot_sistema_calc += m_sis
        tot_fisico_calc += m_fis

        punteo_items_objs.append(
            CashSessionPunteoItem(
                company_id=cid,
                session_id=sid,
                voucher_id=vid,
                estado=st,
                monto_sistema=m_sis,
                monto_fisico=m_fis,
                diferencia_gs=dif,
                observacion=it.get("observacion"),
                auditor_nombre=auditor_nombre,
            )
        )

    if punteo_items_objs:
        db.add_all(punteo_items_objs)

    diferencia_vouchers_real = tot_fisico_calc - tot_sistema_calc
    conformes = [it for it in punteo_items_objs if it.estado == "conforme"]
    faltantes = [it for it in punteo_items_objs if it.estado == "faltante"]
    discrepantes = [it for it in punteo_items_objs if it.estado == "discrepante"]

    now_py = datetime.now(TZ_ASUNCION).strftime("%d/%m/%Y %H:%M")
    estado_dictamen = "CONFORME" if len(faltantes) == 0 and len(discrepantes) == 0 and abs(diferencia_vouchers_real) == 0 else "OBSERVADO"
    nota_audit = (
        f"\n[COTEJO FÍSICO DE COMPROBANTES ({now_py}) por {auditor_nombre}]: "
        f"Dictamen Comprobantes: {estado_dictamen} | Conformes: {len(conformes)}, Faltantes: {len(faltantes)}, Con Discrepancia: {len(discrepantes)}. "
        f"Diferencia Comprobantes: ₲ {float(diferencia_vouchers_real):,.0f} (Físico: ₲ {float(tot_fisico_calc):,.0f} vs Sistema: ₲ {float(tot_sistema_calc):,.0f})."
    )
    if observaciones_dictamen:
        nota_audit += f" Detalle: {observaciones_dictamen.strip()}"

    session_obj.observaciones = (session_obj.observaciones or "") + nota_audit
    session_obj.estado = "verificada"

    # Actualizar CashCount si existe para reflejar el monto físico de vouchers y la diferencia total
    count_res = await db.execute(
        select(CashCount).where(CashCount.session_id == sid).order_by(CashCount.created_at.desc()).limit(1)
    )
    count_obj = count_res.scalar_one_or_none()
    if count_obj:
        count_obj.monto_tarjeta = tot_fisico_calc
        count_obj.monto_total = (
            (count_obj.monto_efectivo or Decimal("0"))
            + tot_fisico_calc
            + (count_obj.monto_transferencia or Decimal("0"))
            + (count_obj.monto_cheque or Decimal("0"))
            + (count_obj.monto_otro or Decimal("0"))
        )
        await db.flush()
        # Recalcular conciliación tras comprobantes físicos y actualizar diferencias y dictamen
        recon = await get_session_reconciliation_data(db, sid)
        if recon:
            dif_cons = Decimal(str(recon.get("diferencia_consolidada_gs", 0)))
            count_obj.diferencia = dif_cons
            count_obj.diferencia_brl = Decimal(str(recon.get("diferencia_brl", 0)))
            count_obj.diferencia_usd = Decimal(str(recon.get("diferencia_usd", 0)))

            reg_res = await db.execute(select(CashRegister).where(CashRegister.id == session_obj.register_id))
            reg_obj = reg_res.scalar_one_or_none()
            tol = (reg_obj.diferencia_maxima_tolerada if reg_obj and reg_obj.diferencia_maxima_tolerada is not None else Decimal("30000"))
            count_obj.requiere_revision = bool(abs(dif_cons) > tol)

            h_res = await db.execute(
                select(CashHandoff).where(CashHandoff.session_id == sid).order_by(CashHandoff.created_at.desc()).limit(1)
            )
            h_obj = h_res.scalar_one_or_none()
            if h_obj:
                h_obj.requiere_revision = count_obj.requiere_revision

    await db.commit()
    await db.refresh(session_obj)

    return {
        "status": "ok",
        "session_id": str(sid),
        "nuevo_estado": "verificada",
        "estado_dictamen": estado_dictamen,
        "conformes": len(conformes),
        "faltantes": len(faltantes),
        "discrepantes": len(discrepantes),
        "total_vouchers_sistema_gs": float(tot_sistema_calc),
        "total_vouchers_fisico_gs": float(tot_fisico_calc),
        "diferencia_vouchers_gs": float(diferencia_vouchers_real),
        "cash_reception": cash_reception_res,
        "observaciones_actualizadas": session_obj.observaciones,
    }


async def update_session_fondo_inicial(
    db: AsyncSession,
    session_id: str,
    company_id: str,
    monto_pyg: Decimal,
    monto_brl: Decimal,
    monto_usd: Decimal,
    motivo: str | None,
    supervisor_user: dict,
) -> CashSession:
    res = await db.execute(
        select(CashSession)
        .join(CashRegister, CashRegister.id == CashSession.register_id)
        .where(CashSession.id == uuid.UUID(session_id), CashRegister.company_id == uuid.UUID(company_id))
    )
    session_obj = res.scalar_one_or_none()
    if not session_obj:
        raise ValueError("Sesión de caja no encontrada")

    old_pyg = float(session_obj.monto_apertura or 0)
    old_brl = float(session_obj.monto_apertura_brl or 0)
    old_usd = float(session_obj.monto_apertura_usd or 0)

    session_obj.monto_apertura = monto_pyg
    session_obj.monto_apertura_brl = monto_brl
    session_obj.monto_apertura_usd = monto_usd

    sup_nombre = supervisor_user.get("user_nombre") or supervisor_user.get("user_email") or "Supervisor"
    nota = f" [Fondo ajustado por {sup_nombre}: ₲ {old_pyg:,.0f} -> ₲ {float(monto_pyg):,.0f}, R$ {old_brl} -> R$ {float(monto_brl)}, US$ {old_usd} -> US$ {float(monto_usd)}]"
    if motivo:
        nota += f" (Motivo: {motivo})"
    session_obj.observaciones = (session_obj.observaciones or "") + nota

    await db.commit()
    await db.refresh(session_obj)
    return session_obj


async def update_session_rendicion(
    db: AsyncSession,
    session_id: str,
    company_id: str,
    monto_cierre_real: Decimal,
    monto_cierre_brl: Decimal = Decimal("0"),
    monto_cierre_usd: Decimal = Decimal("0"),
    motivo: str | None = None,
    supervisor_user: dict | None = None,
) -> dict:
    """Permite al Supervisor / Administrador ajustar el monto de efectivo declarado/rendido en el sobre
    al cierre de la sesión (ej. por error de tipeo del cajero en el POS), actualizando la sesión,
    el arqueo físico (CashCount), la entrega (CashHandoff), y recalculando los esperados y diferencias."""
    cid = uuid.UUID(company_id)
    sid = uuid.UUID(session_id)

    res = await db.execute(
        select(CashSession, CashRegister)
        .join(CashRegister, CashRegister.id == CashSession.register_id)
        .where(CashSession.id == sid, CashRegister.company_id == cid)
        .with_for_update(of=CashSession)
    )
    row = res.first()
    if not row:
        raise ValueError("Sesión de caja no encontrada")
    session_obj, register = row

    old_pyg = float(session_obj.monto_cierre or 0)
    session_obj.monto_cierre = monto_cierre_real

    # Actualizar o crear CashCount
    count_res = await db.execute(
        select(CashCount).where(CashCount.session_id == sid).order_by(CashCount.created_at.desc()).limit(1)
    )
    count = count_res.scalar_one_or_none()
    if count:
        count.monto_efectivo = monto_cierre_real
        count.monto_efectivo_brl = monto_cierre_brl
        count.monto_efectivo_usd = monto_cierre_usd
    else:
        count = CashCount(
            session_id=sid,
            monto_efectivo=monto_cierre_real,
            monto_efectivo_brl=monto_cierre_brl,
            monto_efectivo_usd=monto_cierre_usd,
            monto_total=monto_cierre_real,
            diferencia=Decimal("0"),
        )
        db.add(count)
        await db.flush()

    # Actualizar o crear CashHandoff
    h_res = await db.execute(
        select(CashHandoff).where(CashHandoff.session_id == sid).order_by(CashHandoff.created_at.desc()).limit(1)
    )
    handoff = h_res.scalar_one_or_none()
    if handoff:
        handoff.monto_pyg = monto_cierre_real
        handoff.monto_brl = monto_cierre_brl
        handoff.monto_usd = monto_cierre_usd
        if handoff.monto_confirmado_pyg is not None:
            handoff.discrepancia_confirmacion = bool(
                handoff.monto_confirmado_pyg != handoff.monto_pyg
                or (handoff.monto_confirmado_brl or Decimal("0")) != (handoff.monto_brl or Decimal("0"))
                or (handoff.monto_confirmado_usd or Decimal("0")) != (handoff.monto_usd or Decimal("0"))
            )
    else:
        handoff = CashHandoff(
            company_id=cid,
            session_id=sid,
            cash_count_id=count.id,
            entregado_por=session_obj.user_id,
            entregado_por_nombre=session_obj.cajero_nombre,
            monto_pyg=monto_cierre_real,
            monto_brl=monto_cierre_brl,
            monto_usd=monto_cierre_usd,
            estado="pendiente",
        )
        db.add(handoff)

    # Recalcular reconciliación completa
    await db.flush()
    recon = await get_session_reconciliation_data(db, sid)
    if recon and count:
        tasa_brl = Decimal(str(recon.get("tasa_brl") or 1))
        tasa_usd = Decimal(str(recon.get("tasa_usd") or 1))
        c_tot = monto_cierre_real + (monto_cierre_brl * tasa_brl) + (monto_cierre_usd * tasa_usd)
        count.monto_total = c_tot
        count.diferencia = Decimal(str(recon["diferencia_consolidada_gs"]))
        count.diferencia_brl = Decimal(str(recon["diferencia_brl"]))
        count.diferencia_usd = Decimal(str(recon["diferencia_usd"]))

    sup_nombre = (supervisor_user or {}).get("user_nombre") or (supervisor_user or {}).get("user_email") or "Supervisor"
    now_str = datetime.now(TZ_ASUNCION).strftime("%d/%m/%Y %H:%M")
    nota = f"\n[ARQUEO/RENDICIÓN EN SOBRE AJUSTADO ({now_str}) por {sup_nombre}]: ₲ {old_pyg:,.0f} -> ₲ {float(monto_cierre_real):,.0f}"
    if monto_cierre_brl > 0:
        nota += f" | R$ {float(monto_cierre_brl):.2f}"
    if motivo:
        nota += f" (Motivo: {motivo})"
    session_obj.observaciones = (session_obj.observaciones or "") + nota

    await db.commit()
    await db.refresh(session_obj)

    return {
        "status": "ok",
        "session_id": str(sid),
        "monto_cierre": float(monto_cierre_real),
        "monto_cierre_brl": float(monto_cierre_brl),
        "monto_cierre_usd": float(monto_cierre_usd),
        "recon": recon,
    }


# ── Reportes Especializados de Ventas por Cajero y Medios de Pago ─────

def _parse_range_asuncion(fecha_desde: date | datetime | str, fecha_hasta: date | datetime | str) -> tuple[datetime, datetime]:
    py_tz = ZoneInfo("America/Asuncion")
    if isinstance(fecha_desde, str):
        fecha_desde = date.fromisoformat(fecha_desde.strip())
    if isinstance(fecha_hasta, str):
        fecha_hasta = date.fromisoformat(fecha_hasta.strip())

    if isinstance(fecha_desde, date) and not isinstance(fecha_desde, datetime):
        dt_desde = datetime.combine(fecha_desde, time.min, tzinfo=py_tz)
    elif isinstance(fecha_desde, datetime) and fecha_desde.tzinfo is None:
        dt_desde = fecha_desde.replace(tzinfo=py_tz)
    else:
        dt_desde = fecha_desde

    if isinstance(fecha_hasta, date) and not isinstance(fecha_hasta, datetime):
        dt_hasta = datetime.combine(fecha_hasta, time.max, tzinfo=py_tz)
    elif isinstance(fecha_hasta, datetime) and fecha_hasta.tzinfo is None:
        dt_hasta = fecha_hasta.replace(tzinfo=py_tz)
    else:
        dt_hasta = fecha_hasta

    return dt_desde, dt_hasta


async def get_sales_by_cashier_report(
    db: AsyncSession,
    company_id: str,
    fecha_desde: date | datetime | str,
    fecha_hasta: date | datetime | str,
    cajero_nombre: str | None = None,
) -> dict:
    """Reporte de ventas brutas agrupadas por cajero/usuario para arqueo y control de recaudación."""
    dt_desde, dt_hasta = _parse_range_asuncion(fecha_desde, fecha_hasta)
    comp_uuid = uuid.UUID(company_id)

    cajero_expr = func.coalesce(CashSession.cajero_nombre, User.nombre, 'Sin Cajero Asignado')

    query = (
        select(
            cajero_expr.label("cajero_nombre"),
            func.count(Sale.id).label("cantidad_tickets"),
            func.coalesce(func.sum(Sale.total), 0).label("total_ventas"),
            func.coalesce(func.sum(Sale.descuento_total), 0).label("total_descuentos"),
            func.min(Sale.fecha).label("primera_venta"),
            func.max(Sale.fecha).label("ultima_venta"),
            func.count(func.distinct(Sale.session_id)).label("cantidad_turnos"),
        )
        .select_from(Sale)
        .outerjoin(CashSession, CashSession.id == Sale.session_id)
        .outerjoin(User, User.id == Sale.user_id)
        .where(
            Sale.company_id == comp_uuid,
            Sale.fecha >= dt_desde,
            Sale.fecha <= dt_hasta,
            Sale.estado.in_(["confirmado", "completada", "completado", "pagado"]),
        )
    )

    if cajero_nombre and cajero_nombre.strip():
        query = query.where(cajero_expr.ilike(f"%{cajero_nombre.strip()}%"))

    query = query.group_by(cajero_expr)
    query = query.order_by(func.coalesce(func.sum(Sale.total), 0).desc())

    result = await db.execute(query)
    rows = result.all()

    cajeros = []
    gran_total_ventas = Decimal("0")
    gran_total_tickets = 0
    gran_total_descuentos = Decimal("0")

    for r in rows:
        tot = Decimal(str(r.total_ventas or 0))
        tix = int(r.cantidad_tickets or 0)
        desc = Decimal(str(r.total_descuentos or 0))
        prom = tot / tix if tix > 0 else Decimal("0")

        gran_total_ventas += tot
        gran_total_tickets += tix
        gran_total_descuentos += desc

        cajeros.append({
            "cajero_nombre": r.cajero_nombre,
            "cantidad_tickets": tix,
            "total_ventas": float(tot),
            "total_descuentos": float(desc),
            "ticket_promedio": float(prom),
            "cantidad_turnos": int(r.cantidad_turnos or 0),
            "primera_venta": _to_asuncion_tz(r.primera_venta).isoformat() if r.primera_venta else None,
            "ultima_venta": _to_asuncion_tz(r.ultima_venta).isoformat() if r.ultima_venta else None,
        })

    ticket_promedio_general = float(gran_total_ventas / gran_total_tickets) if gran_total_tickets > 0 else 0.0

    return {
        "fecha_desde": dt_desde.strftime("%Y-%m-%d"),
        "fecha_hasta": dt_hasta.strftime("%Y-%m-%d"),
        "cajero_filtro": cajero_nombre,
        "totales": {
            "total_ventas": float(gran_total_ventas),
            "total_tickets": gran_total_tickets,
            "total_descuentos": float(gran_total_descuentos),
            "ticket_promedio_general": ticket_promedio_general,
            "total_cajeros_activos": len(cajeros),
        },
        "cajeros": cajeros,
    }


async def get_sales_by_payment_method_report(
    db: AsyncSession,
    company_id: str,
    fecha_desde: date | datetime | str,
    fecha_hasta: date | datetime | str,
) -> dict:
    """Reporte de recaudación agrupado por canales de pago desglosados para arqueo y tesorería."""
    dt_desde, dt_hasta = _parse_range_asuncion(fecha_desde, fecha_hasta)
    comp_uuid = uuid.UUID(str(company_id))

    # Proveedor del pago solo desde el despliegue del arreglo (ver DINELCO_PROVEEDOR_DESDE); mismo texto en SELECT y GROUP BY
    _prov_sql = case((SalePayment.fecha >= literal_column(_DINELCO_DESDE_SQL), SalePayment.proveedor), else_=literal_column("NULL::varchar"))

    # Consultar agrupando por forma_pago, moneda, tipo_operacion de POS y PlugPay
    query = (
        select(
            SalePayment.forma_pago,
            SalePayment.moneda,
            _prov_sql.label("proveedor"),
            PosTerminalTransaction.tipo_operacion.label("pos_op"),
            PosTerminalTransaction.nombre_tarjeta.label("pos_nombre"),
            PlugpayTransaction.tipo_operacion.label("plug_op"),
            func.count(SalePayment.id).label("cantidad_operaciones"),
            func.coalesce(func.sum(SalePayment.monto), 0).label("monto_total"),
        )
        .select_from(SalePayment)
        .join(Sale, Sale.id == SalePayment.sale_id)
        .outerjoin(PosTerminalTransaction, and_(PosTerminalTransaction.sale_id == Sale.id, PosTerminalTransaction.exitosa == True))
        .outerjoin(PlugpayTransaction, and_(PlugpayTransaction.sale_id == Sale.id, PlugpayTransaction.exitosa == True))
        .where(
            Sale.company_id == comp_uuid,
            Sale.fecha >= dt_desde,
            Sale.fecha <= dt_hasta,
            Sale.estado.in_(["confirmado", "completada", "completado", "pagado"]),
        )
        .group_by(
            SalePayment.forma_pago,
            SalePayment.moneda,
            _prov_sql,
            PosTerminalTransaction.tipo_operacion,
            PosTerminalTransaction.nombre_tarjeta,
            PlugpayTransaction.tipo_operacion,
        )
    )

    result = await db.execute(query)
    rows = result.all()

    channels_accum = {
        ckey: {
            "key": ckey,
            "label": clabel,
            "moneda": "PYG" if "PYG" in ckey else ("BRL" if "BRL" in ckey else ("USD" if "USD" in ckey else "PYG")),
            "monto": Decimal("0"),
            "operaciones": 0,
        }
        for ckey, clabel, ctipo, cicon in PAYMENT_CHANNEL_DEFINITIONS
    }

    total_recaudado_pyg = Decimal("0")
    total_operaciones = 0
    efectivo_brl_tot = Decimal("0")
    efectivo_usd_tot = Decimal("0")

    for r in rows:
        ckey, clabel, ctipo, cicon = classify_payment_channel(
            r.forma_pago, r.moneda, r.pos_op, r.pos_nombre, r.plug_op, r.proveedor
        )
        m = Decimal(str(r.monto_total or 0))
        ops = int(r.cantidad_operaciones or 0)

        if ckey not in channels_accum:
            channels_accum[ckey] = {
                "key": ckey,
                "label": clabel,
                "moneda": r.moneda or "PYG",
                "monto": Decimal("0"),
                "operaciones": 0,
            }

        channels_accum[ckey]["monto"] += m
        channels_accum[ckey]["operaciones"] += ops
        total_operaciones += ops

        if ckey == "EFECTIVO_BRL":
            efectivo_brl_tot += m
        elif ckey == "EFECTIVO_USD":
            efectivo_usd_tot += m
        elif channels_accum[ckey]["moneda"] == "PYG":
            total_recaudado_pyg += m

    # Solo canales con movimientos ("Si no hay movimientos en los medios de pago, no se listan y punto")
    breakdown = []
    for ckey, clabel, ctipo, cicon in PAYMENT_CHANNEL_DEFINITIONS:
        data = channels_accum.get(ckey)
        if not data or (data["operaciones"] == 0 and data["monto"] == 0):
            continue

        m_val = float(data["monto"])
        pct = float((data["monto"] / total_recaudado_pyg) * 100) if (total_recaudado_pyg > 0 and data["moneda"] == "PYG") else 0.0
        breakdown.append({
            "key": ckey,
            "label": data["label"],
            "moneda": data["moneda"],
            "monto": m_val,
            "operaciones": data["operaciones"],
            "porcentaje": round(pct, 2),
        })

    return {
        "fecha_desde": dt_desde.strftime("%Y-%m-%d"),
        "fecha_hasta": dt_hasta.strftime("%Y-%m-%d"),
        "total_recaudado_pyg": float(total_recaudado_pyg),
        "total_operaciones": total_operaciones,
        "efectivo_brl_recaudado": float(efectivo_brl_tot),
        "efectivo_usd_recaudado": float(efectivo_usd_tot),
        "medios_pago": breakdown,
    }


# ── Mapeo de Medios Electrónicos a Cuentas Bancarias Corrientes ────────

DEFAULT_CANALES = [
    ("BANCARD_DEBITO", "Bancard Tarjeta de Débito"),
    ("BANCARD_CREDITO", "Bancard Tarjeta de Crédito"),
    ("BANCARD_QR", "Cobros QR Bancard"),
    ("BANCARD_PIX", "Bancard PIX"),
    ("DINELCO_DEBITO", "Dinelco Tarjeta de Débito"),
    ("DINELCO_CREDITO", "Dinelco Tarjeta de Crédito"),
    ("DINELCO_QR", "Cobros QR Dinelco"),
    ("DINELCO_PIX", "Dinelco PIX"),
    ("PLUGPAY_PIX", "Plug Pay PIX Brasil"),
    ("PLUGPAY_CREDITO", "Plug Pay Crédito Parcelado"),
    ("TRANSFERENCIA", "Transferencias Bancarias SIPAP"),
    ("ADELANTO_DINELCO", "Adelanto de Efectivo Dinelco (Cobrá tu salario)"),
]


async def list_payment_method_bank_mappings(db: AsyncSession, company_id: str) -> list[dict]:
    """Lista todos los mapeos de medios de pago a cuentas bancarias corrientes.
    Sincroniza y auto-inicializa cualquier canal oficial faltante para la empresa."""
    cid = uuid.UUID(company_id)

    query = (
        select(PaymentMethodBankMapping, BankAccount)
        .outerjoin(BankAccount, BankAccount.id == PaymentMethodBankMapping.bank_account_id)
        .where(PaymentMethodBankMapping.company_id == cid)
        .order_by(PaymentMethodBankMapping.canal_label.asc())
    )
    result = await db.execute(query)
    rows = result.all()

    existing_keys = {m.canal_key for m, _ in rows}
    needs_commit = False
    for k, lbl in DEFAULT_CANALES:
        if k not in existing_keys:
            # defaults coherentes por canal: D+0 para SIPAP/PIX, D+1 para debito/QR, D+2 para credito
            dias_def = 0 if ("TRANSFERENCIA" in k or "PIX" in k) else (2 if "CREDITO" in k else 1)
            pct_def = Decimal("2.80") if "CREDITO" in k else (Decimal("1.50") if "DEBITO" in k else (Decimal("0.80") if "QR" in k else Decimal("1.20")))
            es_adelanto = k == "ADELANTO_DINELCO"
            if es_adelanto:
                # Comision ACTIVA: la procesadora le paga al comercio por el servicio. El monto lo define Dinelco.
                dias_def, pct_def = 1, Decimal("0")
            db.add(PaymentMethodBankMapping(
                company_id=cid,
                canal_key=k,
                canal_label=lbl,
                comision_porcentaje=pct_def,
                comision_fija_gs=Decimal("0"),
                plazo_acreditacion_dias=dias_def,
                tipo_plazo="habiles",
                comision_activa=es_adelanto,
                # Cargo al cliente medido en el terminal Dinelco el 19-oct-2026: max(Gs. 1.000, 1 %). Es de la procesadora.
                cargo_cliente_porcentaje=Decimal("1.0000") if es_adelanto else Decimal("0"),
                cargo_cliente_minimo_gs=Decimal("1000") if es_adelanto else Decimal("0"),
                activo=True,
            ))
            needs_commit = True

    if needs_commit:
        await db.commit()
        result = await db.execute(query)
        rows = result.all()

    out = []
    for mapping, bank in rows:
        # Cheques no ingresan a linkeo bancario automático directo (van a Bóveda Central)
        if mapping.canal_key in ["CHEQUES", "VALES"]:
            continue
        out.append({
            "id": str(mapping.id),
            "canal_key": mapping.canal_key,
            "canal_label": mapping.canal_label,
            "bank_account_id": str(mapping.bank_account_id) if mapping.bank_account_id else None,
            "banco_nombre": bank.banco if bank else None,
            "numero_cuenta": bank.numero_cuenta if bank else None,
            "moneda": bank.moneda if bank else None,
            "comision_porcentaje": float(mapping.comision_porcentaje or 0),
            "comision_fija_gs": float(mapping.comision_fija_gs or 0),
            "plazo_acreditacion_dias": int(mapping.plazo_acreditacion_dias if mapping.plazo_acreditacion_dias is not None else 1),
            "tipo_plazo": mapping.tipo_plazo or "habiles",
            "comision_activa": bool(mapping.comision_activa),
            "cargo_cliente_porcentaje": float(mapping.cargo_cliente_porcentaje or 0),
            "cargo_cliente_minimo_gs": float(mapping.cargo_cliente_minimo_gs or 0),
            "activo": mapping.activo,
        })
    return out


async def update_payment_method_bank_mapping(
    db: AsyncSession,
    company_id: str,
    canal_key: str,
    bank_account_id: str | None,
    activo: bool = True,
    comision_porcentaje: Decimal | None = None,
    comision_fija_gs: Decimal | None = None,
    plazo_acreditacion_dias: int | None = None,
    tipo_plazo: str | None = None,
    comision_activa: bool | None = None,
    cargo_cliente_porcentaje: Decimal | None = None,
    cargo_cliente_minimo_gs: Decimal | None = None,
) -> dict:
    """Actualiza la cuenta bancaria, comisiones de procesadora y plazo de liquidación de un medio de pago."""
    cid = uuid.UUID(company_id)
    bid = uuid.UUID(bank_account_id) if bank_account_id else None

    res = await db.execute(
        select(PaymentMethodBankMapping).where(
            PaymentMethodBankMapping.company_id == cid,
            PaymentMethodBankMapping.canal_key == canal_key,
        )
    )
    mapping = res.scalar_one_or_none()
    if not mapping:
        lbl = dict(DEFAULT_CANALES).get(canal_key, canal_key)
        mapping = PaymentMethodBankMapping(
            company_id=cid,
            canal_key=canal_key,
            canal_label=lbl,
            bank_account_id=bid,
            comision_porcentaje=comision_porcentaje or Decimal("0.00"),
            comision_fija_gs=comision_fija_gs or Decimal("0"),
            plazo_acreditacion_dias=plazo_acreditacion_dias if plazo_acreditacion_dias is not None else 1,
            tipo_plazo=tipo_plazo or "habiles",
            activo=activo,
        )
        db.add(mapping)
    else:
        mapping.bank_account_id = bid
        mapping.activo = activo
        if comision_porcentaje is not None:
            mapping.comision_porcentaje = comision_porcentaje
        if comision_fija_gs is not None:
            mapping.comision_fija_gs = comision_fija_gs
        if plazo_acreditacion_dias is not None:
            mapping.plazo_acreditacion_dias = plazo_acreditacion_dias
        if tipo_plazo is not None:
            mapping.tipo_plazo = tipo_plazo
        if comision_activa is not None:
            mapping.comision_activa = comision_activa
        if cargo_cliente_porcentaje is not None:
            mapping.cargo_cliente_porcentaje = cargo_cliente_porcentaje
        if cargo_cliente_minimo_gs is not None:
            mapping.cargo_cliente_minimo_gs = cargo_cliente_minimo_gs
        mapping.updated_at = datetime.now(timezone.utc)

    # ── RECÁLCULO ACTIVO DE PRE-ASIENTOS PENDIENTES ────────────────────────────
    # Si existen pre-asientos generados por turnos de caja que aún no fueron conciliados
    # con el extracto bancario, se recalculan inmediatamente con la nueva tasa de procesadora.
    recalculated_txs_count = 0
    accounts_to_recalc = set()
    if bid:
        accounts_to_recalc.add(bid)

    pending_res = await db.execute(
        select(BankTransaction).where(
            BankTransaction.company_id == cid,
            BankTransaction.referencia.like(f"ARQUEO-%-{canal_key}"),
            BankTransaction.conciliado == False,
        )
    )
    pending_txs = pending_res.scalars().all()

    for p_tx in pending_txs:
        # Extraer el monto bruto original de la descripción o del punteo
        m_bruto = re.search(r'Bruto:\s*([\d\.,]+)\s*Gs', p_tx.descripcion or "")
        m_gs = None
        if m_bruto:
            s_bruto = m_bruto.group(1).replace(".", "").replace(",", "")
            try:
                m_gs = Decimal(s_bruto)
            except Exception:
                pass

        if not m_gs and p_tx.referencia:
            parts = p_tx.referencia.split("-")
            if len(parts) >= 2:
                short_sid = parts[1]
                sess_q = await db.execute(
                    select(CashSession.id).where(
                        CashSession.company_id == cid,
                        text("cast(id as text) like :p")
                    ).params(p=f"{short_sid}%")
                )
                full_sid = sess_q.scalar_one_or_none()
                if full_sid:
                    p_data = await get_session_punteo_data(db, str(full_sid), str(cid))
                    v_inf = p_data.get("summary_by_method", {}).get(canal_key, {})
                    m_gs = Decimal(str(v_inf.get("monto_gs") or 0))

        if m_gs and m_gs > 0:
            comis_pct = Decimal(str(mapping.comision_porcentaje or 0))
            comis_fija = Decimal(str(mapping.comision_fija_gs or 0))
            retencion_gs = round(m_gs * (comis_pct / Decimal("100"))) + comis_fija
            monto_neto_gs = max(Decimal("0"), m_gs - retencion_gs)

            accounts_to_recalc.add(p_tx.bank_account_id)
            p_tx.monto = monto_neto_gs
            if bid:
                p_tx.bank_account_id = bid
                accounts_to_recalc.add(bid)

            desc_comis = f" (Bruto: {m_gs:,.0f} Gs. | Comis. {comis_pct:.2f}%: -{retencion_gs:,.0f} Gs.)" if retencion_gs > 0 else ""
            m_turno = re.search(r'(Turno\s+.+)', p_tx.descripcion or "")
            turno_str = m_turno.group(1) if m_turno else ""
            p_tx.descripcion = f"Recaudación {mapping.canal_label}{desc_comis} {turno_str}".strip()
            db.add(p_tx)
            recalculated_txs_count += 1

    await db.commit()
    await db.refresh(mapping)

    banco_nombre, num_cuenta, moneda = None, None, None
    if bid:
        b_res = await db.execute(select(BankAccount).where(BankAccount.id == bid))
        b_obj = b_res.scalar_one_or_none()
        if b_obj:
            banco_nombre = b_obj.banco
            num_cuenta = b_obj.numero_cuenta
            moneda = b_obj.moneda

    return {
        "id": str(mapping.id),
        "canal_key": mapping.canal_key,
        "canal_label": mapping.canal_label,
        "bank_account_id": str(bid) if bid else None,
        "banco_nombre": banco_nombre,
        "numero_cuenta": num_cuenta,
        "moneda": moneda,
        "comision_porcentaje": float(mapping.comision_porcentaje or 0),
        "comision_fija_gs": float(mapping.comision_fija_gs or 0),
        "plazo_acreditacion_dias": int(mapping.plazo_acreditacion_dias if mapping.plazo_acreditacion_dias is not None else 1),
        "tipo_plazo": mapping.tipo_plazo or "habiles",
        "comision_activa": bool(mapping.comision_activa),
        "cargo_cliente_porcentaje": float(mapping.cargo_cliente_porcentaje or 0),
        "cargo_cliente_minimo_gs": float(mapping.cargo_cliente_minimo_gs or 0),
        "activo": mapping.activo,
        "recalculated_txs_count": recalculated_txs_count,
    }


async def audit_payment_method_commissions(
    db: AsyncSession,
    company_id: str,
    desde: date | None = None,
    hasta: date | None = None,
) -> dict:
    """Audita y compara en tiempo real las comisiones teóricas contractuales vs la recaudación real de procesadoras."""
    cid = uuid.UUID(company_id)
    d_desde = desde or date(date.today().year, date.today().month, 1)
    d_hasta = hasta or date.today()

    mappings = await list_payment_method_bank_mappings(db, company_id)

    canales_audit: list[dict] = []
    tot_bruto_pos = Decimal("0")
    tot_comis_teorica = Decimal("0")
    tot_neto_esperado = Decimal("0")
    tot_acred_real = Decimal("0")
    tot_desvio_gs = Decimal("0")

    PROCESSOR_PATTERNS = {
        "BANCARD": ["EXTRA SUPERMERCADO", "CREDITOS AUTOMATICO A COMERCIOS", "BANCARD", "CLEARING DE PROCESADORAS"],
        "DINELCO": ["BEPSA", "DINELCO", "CR.COM.BEPSA", "PAGO.QRHUB", "PAGO.BEPSA"],
        "PLUGPAY": ["PLUGPAY", "PAGO.PROVEED.CONTINENTAL | 01236201156", "PLUG PAY"],
        "SIPAP": ["SIPAP", "TRANSF. RECIBIDA WEB", "TRANSFERENCIA RECIBIDA"],
    }

    bank_credits_cache: dict[uuid.UUID, list[BankTransaction]] = {}
    account_ids = {uuid.UUID(m["bank_account_id"]) for m in mappings if m.get("bank_account_id")}
    if account_ids:
        c_res = await db.execute(
            select(BankTransaction).where(
                BankTransaction.company_id == cid,
                BankTransaction.bank_account_id.in_(account_ids),
                BankTransaction.tipo == "credito",
                BankTransaction.fecha >= d_desde,
                BankTransaction.fecha <= d_hasta,
                BankTransaction.categoria != "deposito_recaudacion_caja",
            )
        )
        for tx in c_res.scalars().all():
            bank_credits_cache.setdefault(tx.bank_account_id, []).append(tx)

    for m in mappings:
        canal_key = m["canal_key"]
        tasa_pct = Decimal(str(m.get("comision_porcentaje") or 0))
        fija_gs = Decimal(str(m.get("comision_fija_gs") or 0))
        bank_id_str = m.get("bank_account_id")
        bank_uuid = uuid.UUID(bank_id_str) if bank_id_str else None

        # 1. Transacciones generadas por arqueos / turnos en el rango
        txs_res = await db.execute(
            select(BankTransaction).where(
                BankTransaction.company_id == cid,
                BankTransaction.referencia.like(f"ARQUEO-%-{canal_key}"),
                BankTransaction.fecha >= d_desde,
                BankTransaction.fecha <= d_hasta,
            )
        )
        txs = txs_res.scalars().all()

        bruto_canal = Decimal("0")
        conciliadas_count = 0

        for tx in txs:
            if tx.conciliado:
                conciliadas_count += 1
            m_bruto = re.search(r'Bruto:\s*([\d\.,]+)\s*Gs', tx.descripcion or "")
            if m_bruto:
                s_b = m_bruto.group(1).replace(".", "").replace(",", "")
                try:
                    bruto_canal += Decimal(s_b)
                except Exception:
                    bruto_canal += (tx.monto or Decimal("0"))
            else:
                bruto_canal += (tx.monto or Decimal("0"))

        # Si no hubo arqueos registrados en bank_transactions pero existen transacciones POS en terminales
        if bruto_canal == 0:
            pos_types = []
            if canal_key == "BANCARD_DEBITO":
                pos_types = ["venta_debito"]
            elif canal_key == "BANCARD_CREDITO":
                pos_types = ["venta_credito", "venta_credito_2cuotas", "venta_credito_3cuotas", "venta_credito_6cuotas"]
            elif canal_key == "BANCARD_QR":
                pos_types = ["venta_qr"]
            elif canal_key == "DINELCO_DEBITO":
                pos_types = ["dinelco_venta_debito"]
            elif canal_key == "DINELCO_CREDITO":
                pos_types = ["dinelco_venta_credito"]
            elif canal_key == "DINELCO_QR":
                pos_types = ["dinelco_qr"]
            elif canal_key == "DINELCO_PIX":
                pos_types = ["dinelco_pix"]
            elif canal_key == "PLUGPAY_PIX":
                pos_types = ["venta_qr_pix", "plugpay_pix"]

            if pos_types:
                pos_q = await db.execute(
                    select(func.coalesce(func.sum(PosTerminalTransaction.monto), Decimal("0"))).where(
                        PosTerminalTransaction.company_id == cid,
                        PosTerminalTransaction.tipo_operacion.in_(pos_types),
                        PosTerminalTransaction.exitosa == True,
                        func.cast(PosTerminalTransaction.created_at, Date) >= d_desde,
                        func.cast(PosTerminalTransaction.created_at, Date) <= d_hasta,
                    )
                )
                bruto_canal = pos_q.scalar() or Decimal("0")

        # Comisión teórica activa
        comis_teorica_canal = round(bruto_canal * (tasa_pct / Decimal("100"))) + (fija_gs * len(txs))
        neto_esperado_canal = max(Decimal("0"), bruto_canal - comis_teorica_canal)

        # 2. Créditos bancarios reales para este procesador
        acreditado_real_canal = Decimal("0")
        if bank_uuid and bank_uuid in bank_credits_cache:
            proc_key = "BANCARD" if "BANCARD" in canal_key else ("DINELCO" if "DINELCO" in canal_key else ("PLUGPAY" if "PLUG" in canal_key else "SIPAP"))
            patterns = PROCESSOR_PATTERNS.get(proc_key, [])
            for b_tx in bank_credits_cache[bank_uuid]:
                desc_u = (b_tx.descripcion or "").upper()
                ref_u = (b_tx.referencia or "").upper()
                if any(pat in desc_u or pat in ref_u for pat in patterns):
                    acreditado_real_canal += (b_tx.monto or Decimal("0"))

        # Determinar desvío y estado
        desvio_gs = Decimal("0")
        desvio_pct = Decimal("0")
        if acreditado_real_canal > 0 and bruto_canal > 0:
            comis_real = max(Decimal("0"), bruto_canal - acreditado_real_canal)
            tasa_efectiva = round((comis_real / bruto_canal) * Decimal("100"), 2)
            desvio_gs = comis_real - comis_teorica_canal
            desvio_pct = tasa_efectiva - tasa_pct
            if abs(desvio_pct) <= Decimal("0.05"):
                estado = "CONFORME"
            elif abs(desvio_pct) <= Decimal("0.50"):
                estado = "DESVIO_LEVE"
            elif desvio_pct > Decimal("0.50"):
                estado = "SOBRECOBRO"
            else:
                estado = "FAVORABLE"
        elif acreditado_real_canal == 0 and bruto_canal > 0:
            comis_real = Decimal("0")
            tasa_efectiva = Decimal("0")
            desvio_gs = Decimal("0")
            desvio_pct = Decimal("0")
            estado = "PENDIENTE_EXTRACTO"
        else:
            comis_real = Decimal("0")
            tasa_efectiva = Decimal("0")
            desvio_gs = Decimal("0")
            desvio_pct = Decimal("0")
            estado = "SIN_MOVIMIENTOS"

        tot_bruto_pos += bruto_canal
        tot_comis_teorica += comis_teorica_canal
        tot_neto_esperado += neto_esperado_canal
        tot_acred_real += acreditado_real_canal
        tot_desvio_gs += desvio_gs

        canales_audit.append({
            "canal_key": canal_key,
            "canal_label": m["canal_label"],
            "banco_nombre": m.get("banco_nombre"),
            "numero_cuenta": m.get("numero_cuenta"),
            "tasa_configurada_pct": float(tasa_pct),
            "comision_fija_gs": float(fija_gs),
            "total_bruto_pos": float(bruto_canal),
            "comision_teorica": float(comis_teorica_canal),
            "neto_esperado": float(neto_esperado_canal),
            "total_acreditado_real": float(acreditado_real_canal),
            "comision_real_retenida": float(comis_real),
            "tasa_real_efectiva_pct": float(tasa_efectiva),
            "desvio_monto_gs": float(desvio_gs),
            "desvio_pct": float(desvio_pct),
            "transacciones_count": len(txs),
            "conciliadas_count": conciliadas_count,
            "estado": estado,
        })

    return {
        "desde": d_desde.isoformat(),
        "hasta": d_hasta.isoformat(),
        "total_bruto_pos": float(tot_bruto_pos),
        "total_comision_teorica": float(tot_comis_teorica),
        "total_neto_esperado": float(tot_neto_esperado),
        "total_acreditado_real": float(tot_acred_real),
        "total_desvio_gs": float(tot_desvio_gs),
        "canales": canales_audit,
    }


# ── Adelantos de efectivo contra tarjeta ("Cobrá tu salario") ─────────────

ADELANTO_MAX_GS = Decimal("1500000")             # tope por adelanto (lo fija Dinelco)
ADELANTO_SUPERVISOR_DESDE_GS = Decimal("500000")  # desde este monto pide autorizacion de supervisor
ADELANTO_CANAL = "ADELANTO_DINELCO"
# Cargo al cliente medido en un POS Dinelco el 19-oct-2026: Gs. 1.000 (1.000 y 50.000), Gs. 1.500 (150.000), Gs. 15.000 (1.500.000)
# = max(Gs. 1.000, 1 %). Son los valores por defecto del canal; se pueden cambiar en Caja > comisiones de procesadoras.
ADELANTO_CARGO_CLIENTE_PCT_DEFECTO = Decimal("1")
ADELANTO_CARGO_CLIENTE_MINIMO_DEFECTO = Decimal("1000")


def calcular_cargo_cliente_adelanto(monto: Decimal, porcentaje: Decimal, minimo: Decimal) -> Decimal:
    """Comision que el terminal le cobra al cliente por un adelanto: max(minimo, monto * porcentaje / 100)."""
    if porcentaje <= 0 and minimo <= 0:
        return Decimal("0.00")
    return max(minimo, monto * porcentaje / Decimal("100")).quantize(Decimal("0.01"))


async def _es_supervisor(db: AsyncSession, user: User) -> bool:
    """Misma regla que /auth/verify-supervisor (supervisor / admin / gerente, o rol RBAC equivalente)."""
    from api.src.rbac.models import Role, UserRole
    r = (user.rol or "").lower().strip()
    if "admin" in r or "supervisor" in r or "gerente" in r or user.is_superadmin:
        return True
    res = await db.execute(
        select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
            UserRole.user_id == user.id,
            or_(func.lower(Role.name).like("%admin%"), func.lower(Role.name).like("%supervisor%"), func.lower(Role.name).like("%gerente%")),
        )
    )
    return res.first() is not None


async def register_cash_advance(db: AsyncSession, session_id: str, data: dict, registrado_por: str | None) -> CashAdvance:
    """Registra un adelanto de efectivo ya aprobado por el terminal (o cargado a mano si el terminal fallo).
    Valida tope, supervisor desde ADELANTO_SUPERVISOR_DESDE_GS, y deja la comision ACTIVA calculada con lo que
    este configurado en el canal ADELANTO_DINELCO al momento del adelanto (foto)."""
    res = await db.execute(select(CashSession).where(CashSession.id == uuid.UUID(session_id)))
    sesion = res.scalar_one_or_none()
    if not sesion or sesion.estado != "abierta":
        raise ValueError("La sesión de caja no está abierta.")

    monto = Decimal(str(data["monto"])).quantize(Decimal("1"))
    if monto <= 0:
        raise ValueError("El monto del adelanto debe ser mayor a cero.")
    if monto > ADELANTO_MAX_GS:
        raise ValueError(f"El adelanto máximo por operación es de Gs. {int(ADELANTO_MAX_GS):,}.".replace(",", "."))
    if data.get("opcion") not in (1, 2):
        raise ValueError("Tipo de adelanto inválido (1 = Red de Pagos, 2 = Dinelco).")
    origen = data.get("origen") or "terminal"
    if origen not in ("terminal", "manual"):
        raise ValueError("Origen inválido.")
    autorizacion = (data.get("codigo_autorizacion") or "").strip()
    if not autorizacion:
        # Sin código de autorización no hay voucher que respalde la salida de plata.
        raise ValueError("Falta el código de autorización del voucher.")

    supervisor = None
    if monto >= ADELANTO_SUPERVISOR_DESDE_GS:
        if not data.get("supervisor_id"):
            raise ValueError(f"Un adelanto desde Gs. {int(ADELANTO_SUPERVISOR_DESDE_GS):,} requiere autorización de un supervisor.".replace(",", "."))
        sres = await db.execute(select(User).where(User.id == uuid.UUID(str(data["supervisor_id"]))))
        supervisor = sres.scalar_one_or_none()
        if not supervisor or not supervisor.activo or not await _es_supervisor(db, supervisor):
            raise ValueError("La autorización no es de un supervisor válido.")

    # Doble clic / reintento: el mismo voucher no puede descontar efectivo dos veces.
    dup = await db.execute(select(CashAdvance.id).where(
        CashAdvance.session_id == sesion.id, CashAdvance.codigo_autorizacion == autorizacion, CashAdvance.estado == "aprobado"))
    if dup.first():
        raise ValueError("Ese voucher ya está registrado en esta sesión.")

    reg = await db.execute(select(CashRegister).where(CashRegister.id == sesion.register_id))
    register = reg.scalar_one_or_none()
    company_id = register.company_id if register else None

    # Comision del canal: foto al momento del adelanto.
    pct, fija, activa = Decimal("0"), Decimal("0"), True
    cargo_pct, cargo_min = ADELANTO_CARGO_CLIENTE_PCT_DEFECTO, ADELANTO_CARGO_CLIENTE_MINIMO_DEFECTO
    if company_id:
        mres = await db.execute(select(PaymentMethodBankMapping).where(
            PaymentMethodBankMapping.company_id == company_id, PaymentMethodBankMapping.canal_key == ADELANTO_CANAL))
        m = mres.scalar_one_or_none()
        if m:
            pct, fija, activa = Decimal(str(m.comision_porcentaje or 0)), Decimal(str(m.comision_fija_gs or 0)), bool(m.comision_activa)
            cargo_pct, cargo_min = Decimal(str(m.cargo_cliente_porcentaje or 0)), Decimal(str(m.cargo_cliente_minimo_gs or 0))
    comision = (monto * pct / Decimal("100") + fija).quantize(Decimal("0.01"))
    # Cargo al cliente: lo cobra el terminal y es de la procesadora. En carga manual manda lo impreso en el voucher.
    if data.get("cargo_cliente_gs") is not None and origen == "manual":
        cargo_cliente = max(Decimal("0"), Decimal(str(data["cargo_cliente_gs"]))).quantize(Decimal("0.01"))
    elif data["opcion"] == 2:
        cargo_cliente = calcular_cargo_cliente_adelanto(monto, cargo_pct, cargo_min)
    else:
        # Red de Pagos (opcion 1): el terminal no muestra ni cobra comision al cliente (visto el 19-oct-2026 en un
        # POS de prueba: pide la tarjeta directo). La regla max(1.000, 1 %) es solo del Adelanto Dinelco.
        cargo_cliente = Decimal("0.00")

    adv = CashAdvance(
        company_id=company_id, session_id=sesion.id,
        user_id=uuid.UUID(registrado_por) if registrado_por else sesion.user_id, cajero_nombre=sesion.cajero_nombre,
        punto_emision=data.get("punto_emision"), proveedor="dinelco", opcion=data["opcion"], monto=monto, origen=origen,
        codigo_autorizacion=autorizacion, nro_referencia=data.get("nro_referencia"), issuer_id=data.get("issuer_id"),
        nombre_tarjeta=data.get("nombre_tarjeta"), pan_ultimos4=data.get("pan_ultimos4"), terminal=data.get("terminal"),
        terminal_ip=data.get("terminal_ip"), comision_gs=comision, comision_activa=activa,
        cargo_cliente_gs=cargo_cliente,
        comision_porcentaje=pct, comision_fija_gs=fija, sale_id=data.get("sale_id"),
        supervisor_id=supervisor.id if supervisor else None, supervisor_nombre=supervisor.nombre if supervisor else None,
        estado="aprobado", observaciones=data.get("observaciones"), raw_response=data.get("raw_response"),
    )
    db.add(adv)
    await db.commit()
    await db.refresh(adv)
    return adv


async def list_cash_advances(db: AsyncSession, session_id: str) -> list[CashAdvance]:
    res = await db.execute(select(CashAdvance).where(CashAdvance.session_id == uuid.UUID(session_id)).order_by(CashAdvance.created_at.asc()))
    return list(res.scalars().all())


# ── Configuración y Tratamiento de Faltantes hacia SueldOK ────────────

async def get_cash_shortage_config(db: AsyncSession, company_id: str) -> dict:
    cid = uuid.UUID(company_id)
    res = await db.execute(select(CashShortageConfig).where(CashShortageConfig.company_id == cid))
    cfg = res.scalar_one_or_none()
    if not cfg:
        cfg = CashShortageConfig(
            company_id=cid,
            umbral_aprobacion_gs=Decimal("10000"),
            requerir_aprobacion_siempre=True,
            permitir_cuotas=True,
            max_cuotas=3,
        )
        db.add(cfg)
        await db.commit()
        await db.refresh(cfg)

    return {
        "umbral_aprobacion_gs": float(cfg.umbral_aprobacion_gs),
        "requerir_aprobacion_siempre": bool(cfg.requerir_aprobacion_siempre),
        "permitir_cuotas": bool(cfg.permitir_cuotas),
        "max_cuotas": int(cfg.max_cuotas),
    }


async def update_cash_shortage_config(db: AsyncSession, company_id: str, data: dict) -> dict:
    cid = uuid.UUID(company_id)
    res = await db.execute(select(CashShortageConfig).where(CashShortageConfig.company_id == cid))
    cfg = res.scalar_one_or_none()
    if not cfg:
        cfg = CashShortageConfig(company_id=cid)
        db.add(cfg)

    if data.get("umbral_aprobacion_gs") is not None:
        cfg.umbral_aprobacion_gs = Decimal(str(data["umbral_aprobacion_gs"]))
    if data.get("requerir_aprobacion_siempre") is not None:
        cfg.requerir_aprobacion_siempre = bool(data["requerir_aprobacion_siempre"])
    if data.get("permitir_cuotas") is not None:
        cfg.permitir_cuotas = bool(data["permitir_cuotas"])
    if data.get("max_cuotas") is not None:
        cfg.max_cuotas = int(data["max_cuotas"])

    cfg.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(cfg)
    return {
        "umbral_aprobacion_gs": float(cfg.umbral_aprobacion_gs),
        "requerir_aprobacion_siempre": bool(cfg.requerir_aprobacion_siempre),
        "permitir_cuotas": bool(cfg.permitir_cuotas),
        "max_cuotas": int(cfg.max_cuotas),
    }


# ── Incorporación Integral de Turno a Bóveda y Bancos ──────────────────

async def incorporate_session_to_vault_and_banks(
    db: AsyncSession,
    session_id: str,
    company_id: str,
    user_id: str,
    user_nombre: str,
    observaciones: str | None = None,
) -> dict:
    """Ejecuta el ciclo de vida contable completo tras el cierre/punteo de caja:
    1. Incorpora el efectivo físico contado (PYG, BRL, USD) y cheques a Bóveda Central (VaultEntry).
    2. Registra las acreditaciones esperadas de medios de pago electrónicos en las cuentas corrientes
       bancarias asignadas (BankTransaction en estado pendiente de conciliación).
    3. Si hay faltante de caja, genera la solicitud de deducción en nómina sujeta a aprobación para SueldOK.
    """
    cid = uuid.UUID(company_id)
    sid = uuid.UUID(session_id)

    res = await db.execute(
        select(CashSession, CashCount, CashRegister)
        .join(CashCount, CashCount.session_id == CashSession.id)
        .join(CashRegister, CashRegister.id == CashSession.register_id)
        .where(CashSession.id == sid, CashRegister.company_id == cid)
        .with_for_update(of=CashSession)
    )
    row = res.first()
    if not row:
        raise ValueError("Sesión de caja o arqueo no encontrado")

    session_obj, count_obj, reg = row

    # 1. BÓVEDA CENTRAL: Incorporar efectivo físico contado
    # Priorizar el monto efectivamente verificado y recibido en Tesorería (CashHandoff) si ya fue auditado.
    handoff_res = await db.execute(
        select(CashHandoff).where(CashHandoff.session_id == sid).order_by(CashHandoff.created_at.desc()).limit(1)
    )
    handoff_obj = handoff_res.scalar_one_or_none()

    if handoff_obj and handoff_obj.estado == "confirmado" and handoff_obj.monto_confirmado_pyg is not None:
        m_ef_pyg = Decimal(str(handoff_obj.monto_confirmado_pyg or 0))
        m_ef_brl = Decimal(str(handoff_obj.monto_confirmado_brl or 0))
        m_ef_usd = Decimal(str(handoff_obj.monto_confirmado_usd or 0))
        extra_obs = f" [Efectivo verificado por {handoff_obj.recibido_por_nombre or 'Tesorería'}]"
    else:
        m_ef_pyg = Decimal(str(count_obj.monto_efectivo or 0))
        m_ef_brl = Decimal(str(count_obj.monto_efectivo_brl or 0))
        m_ef_usd = Decimal(str(count_obj.monto_efectivo_usd or 0))
        extra_obs = ""
    m_cheque = Decimal(str(count_obj.monto_cheque or 0))

    vault_entries_creados = []
    # Verificar si ya existe VaultEntry directo para esta sesión (serializado por lock de CashSession + clave única)
    entrega_key = f"entrega_cajero:{sid}"
    ve_query = select(VaultEntry).where(
        VaultEntry.company_id == cid,
        (
            (VaultEntry.session_entry_key == entrega_key)
            | (VaultEntry.handoff_id == handoff_obj.id if handoff_obj else False)
            | (VaultEntry.observaciones.ilike(f"%{str(sid)[:8]}%"))
        ),
        VaultEntry.origen == "entrega_cajero",
    ).order_by(VaultEntry.created_at.asc()).limit(1)
    existing_ve_obj = (await db.execute(ve_query)).scalar_one_or_none()

    if existing_ve_obj:
        if not existing_ve_obj.session_entry_key:
            existing_ve_obj.session_entry_key = entrega_key
        consumed_res = await db.execute(
            select(func.coalesce(func.sum(VaultEntry.monto_pyg), 0)).where(
                VaultEntry.company_id == cid,
                (
                    (VaultEntry.session_entry_key == entrega_key)
                    | (VaultEntry.handoff_id == handoff_obj.id if handoff_obj else False)
                    | (VaultEntry.observaciones.ilike(f"%{str(sid)[:8]}%"))
                ),
                VaultEntry.origen == "entrega_cajero",
                VaultEntry.estado.in_(["depositado", "egreso_gasto", "pagado_proveedor"]),
            )
        )
        already_consumed_pyg = Decimal(str(consumed_res.scalar() or 0))
        if existing_ve_obj.estado == "en_boveda" and already_consumed_pyg <= Decimal("0"):
            existing_ve_obj.monto_pyg = m_ef_pyg
            existing_ve_obj.monto_brl = m_ef_brl
            existing_ve_obj.monto_usd = m_ef_usd
            if handoff_obj and not existing_ve_obj.handoff_id:
                existing_ve_obj.handoff_id = handoff_obj.id
            vault_entries_creados.append({"tipo": "efectivo_actualizado", "pyg": float(m_ef_pyg), "brl": float(m_ef_brl), "usd": float(m_ef_usd)})
    else:
        if m_ef_pyg > 0 or m_ef_brl > 0 or m_ef_usd > 0:
            ve_cash = VaultEntry(
                company_id=cid,
                branch_id=reg.branch_id,
                origen="entrega_cajero",
                handoff_id=handoff_obj.id if handoff_obj else None,
                monto_pyg=m_ef_pyg,
                monto_usd=m_ef_usd,
                monto_brl=m_ef_brl,
                estado="en_boveda",
                registrado_por=uuid.UUID(user_id),
                session_entry_key=entrega_key,
                observaciones=f"Incorporación automática arqueo [{str(sid)[:8]}] de {session_obj.cajero_nombre} ({reg.nombre}).{extra_obs} {observaciones or ''}".strip(),
            )
            db.add(ve_cash)
            vault_entries_creados.append({"tipo": "efectivo", "pyg": float(m_ef_pyg), "brl": float(m_ef_brl), "usd": float(m_ef_usd)})

    if m_cheque > 0:
        cheque_key = f"cheque_caja:{sid}"
        existing_chq_ve = (
            await db.execute(
                select(VaultEntry).where(
                    VaultEntry.company_id == cid,
                    (
                        (VaultEntry.session_entry_key == cheque_key)
                        | (VaultEntry.observaciones.ilike(f"%Cheques en custodia arqueo [{str(sid)[:8]}]%"))
                    ),
                    VaultEntry.origen == "cheque_caja",
                ).limit(1)
            )
        ).scalar_one_or_none()
        if not existing_chq_ve:
            ve_chq = VaultEntry(
                company_id=cid,
                branch_id=reg.branch_id,
                origen="cheque_caja",
                monto_pyg=m_cheque,
                monto_usd=Decimal("0"),
                monto_brl=Decimal("0"),
                estado="en_boveda",
                registrado_por=uuid.UUID(user_id),
                session_entry_key=cheque_key,
                observaciones=f"Cheques en custodia arqueo [{str(sid)[:8]}] de {session_obj.cajero_nombre} ({reg.nombre})",
            )
            db.add(ve_chq)
            vault_entries_creados.append({"tipo": "cheques", "pyg": float(m_cheque), "brl": 0.0, "usd": 0.0})

    # 2. BANCOS: Pre-registro de cobranzas electrónicas en Cuentas Corrientes
    punteo_data = await get_session_punteo_data(db, session_id, company_id)
    summary_methods = punteo_data.get("summary_by_method", {}) if punteo_data else {}

    mappings = await list_payment_method_bank_mappings(db, company_id)
    mapping_by_key = {m["canal_key"]: m for m in mappings if m["activo"] and m["bank_account_id"]}

    bank_transactions_creadas = []
    fecha_trx = session_obj.fecha_cierre.date() if session_obj.fecha_cierre else date.today()

    def _calcular_fecha_acreditacion(f_base: date, dias: int, tipo: str) -> date:
        if dias <= 0:
            return f_base
        res = f_base
        if (tipo or "habiles").lower() == "corridos":
            return res + timedelta(days=dias)
        # Días hábiles (Lunes a Viernes)
        agregados = 0
        while agregados < dias:
            res += timedelta(days=1)
            if res.weekday() < 5:
                agregados += 1
        return res

    ref_codes = [f"ARQUEO-{str(sid)[:8]}-{canal_key}" for canal_key in mapping_by_key.keys()]
    existing_bt_map: dict[str, BankTransaction] = {}
    if ref_codes:
        chk_res = await db.execute(
            select(BankTransaction).where(
                BankTransaction.company_id == cid,
                BankTransaction.referencia.in_(ref_codes),
            )
        )
        existing_bt_map = {bt.referencia: bt for bt in chk_res.scalars().all()}

    for canal_key, map_info in mapping_by_key.items():
        v_info = summary_methods.get(canal_key, {})
        m_gs = Decimal(str(v_info.get("monto_gs") or 0))
        ref_code = f"ARQUEO-{str(sid)[:8]}-{canal_key}"
        existing_bt = existing_bt_map.get(ref_code)

        if m_gs > 0:
            comis_pct = Decimal(str(map_info.get("comision_porcentaje") or 0))
            comis_fija = Decimal(str(map_info.get("comision_fija_gs") or 0))
            retencion_gs = round(m_gs * (comis_pct / Decimal("100"))) + comis_fija
            monto_neto_gs = max(Decimal("0"), m_gs - retencion_gs)
            plazo_d = int(map_info.get("plazo_acreditacion_dias") or 1)
            tipo_plz = map_info.get("tipo_plazo") or "habiles"
            fecha_acred = _calcular_fecha_acreditacion(fecha_trx, plazo_d, tipo_plz)

            desc_comis = f" (Bruto: {m_gs:,.0f} Gs. | Comis. {comis_pct:.2f}%: -{retencion_gs:,.0f} Gs.)" if retencion_gs > 0 else ""
            desc_txt = f"Recaudación {map_info['canal_label']}{desc_comis} Turno {session_obj.cajero_nombre} ({reg.nombre}) - Acred. est.: {fecha_acred.strftime('%d/%m/%Y')}"
            target_bank_id = uuid.UUID(map_info["bank_account_id"])

            if existing_bt and not existing_bt.conciliado:
                await db.delete(existing_bt)

            bank_transactions_creadas.append({
                "banco": map_info.get("banco_nombre"),
                "cuenta": map_info.get("numero_cuenta"),
                "canal": map_info["canal_label"],
                "monto_bruto_gs": float(m_gs),
                "comision_gs": float(retencion_gs),
                "monto_neto_gs": float(monto_neto_gs),
                "fecha_acreditacion": fecha_acred.isoformat(),
                "referencia": ref_code,
            })
        else:
            if existing_bt and not existing_bt.conciliado:
                await db.delete(existing_bt)

    # 3. FALTANTE DE CAJA: Generar solicitud de descuento para SueldOK
    diferencia_gs = float(count_obj.diferencia or 0)
    solicitud_faltante = None
    if diferencia_gs < 0:
        monto_faltante = abs(diferencia_gs)
        cfg = await get_cash_shortage_config(db, company_id)
        if cfg["requerir_aprobacion_siempre"] or monto_faltante >= cfg["umbral_aprobacion_gs"]:
            # Verificar si ya existe solicitud para esta sesión
            chk_req = await db.execute(
                select(CashShortageDeductionRequest).where(
                    CashShortageDeductionRequest.session_id == sid,
                    CashShortageDeductionRequest.company_id == cid,
                )
            )
            existing_req = chk_req.scalar_one_or_none()
            if not existing_req:
                periodo_str = (session_obj.fecha_cierre or datetime.now()).strftime("%Y-%m")
                shortage_req = CashShortageDeductionRequest(
                    company_id=cid,
                    session_id=sid,
                    caja_nombre=reg.nombre,
                    user_id=session_obj.user_id,
                    cajero_nombre=session_obj.cajero_nombre or "Cajero",
                    monto_faltante_gs=Decimal(str(monto_faltante)),
                    estado="pendiente",
                    cuotas=1,
                    monto_cuota_gs=Decimal(str(monto_faltante)),
                    periodo_nomina=periodo_str,
                    observaciones=f"Faltante detectado en arqueo de caja del {session_obj.fecha_cierre.strftime('%d/%m/%Y') if session_obj.fecha_cierre else 'turno'}.",
                )
                db.add(shortage_req)
                solicitud_faltante = {
                    "cajero": session_obj.cajero_nombre,
                    "monto_faltante_gs": monto_faltante,
                    "estado": "pendiente",
                    "periodo": periodo_str,
                }

    # 2b. Las transacciones bancarias de ventas POS se registran como proyecciones
    # pendientes de conciliación (conciliado=False). No se altera saldo_actual aquí para
    # no corromper la cuenta con sumas históricas ciegas; el saldo se consolida con el extracto bancario.

    now_py = datetime.now(TZ_ASUNCION).strftime("%d/%m/%Y %H:%M")
    nota = f"\n[ASENTAMIENTO BÓVEDA & BANCOS ({now_py}) por {user_nombre}]: Bóveda ({len(vault_entries_creados)} entradas), Bancos ({len(bank_transactions_creadas)} transacciones)."
    session_obj.observaciones = (session_obj.observaciones or "") + nota

    await db.commit()

    return {
        "status": "ok",
        "session_id": str(sid),
        "cajero_nombre": session_obj.cajero_nombre,
        "register_nombre": reg.nombre,
        "vault_entries": vault_entries_creados,
        "bank_transactions": bank_transactions_creadas,
        "shortage_request": solicitud_faltante,
    }


# ── Gestión de Faltantes y Sincronización con SueldOK ──────────────────

async def list_cash_shortage_requests(db: AsyncSession, company_id: str, estado: str | None = None) -> list[dict]:
    cid = uuid.UUID(company_id)
    query = select(CashShortageDeductionRequest).where(CashShortageDeductionRequest.company_id == cid)
    if estado:
        query = query.where(CashShortageDeductionRequest.estado == estado)
    query = query.order_by(CashShortageDeductionRequest.created_at.desc())

    res = await db.execute(query)
    rows = list(res.scalars().all())
    return [
        {
            "id": str(r.id),
            "session_id": str(r.session_id),
            "caja_nombre": r.caja_nombre or "Caja",
            "user_id": str(r.user_id),
            "cajero_nombre": r.cajero_nombre,
            "monto_faltante_gs": float(r.monto_faltante_gs),
            "estado": r.estado,
            "resolucion": r.resolucion,
            "cuotas": r.cuotas,
            "monto_cuota_gs": float(r.monto_cuota_gs or r.monto_faltante_gs),
            "periodo_nomina": r.periodo_nomina,
            "sueldok_sync_status": r.sueldok_sync_status,
            "sueldok_sync_id": r.sueldok_sync_id,
            "observaciones": r.observaciones,
            "aprobado_por": r.aprobado_por,
            "aprobado_at": r.aprobado_at.isoformat() if r.aprobado_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


async def resolve_cash_shortage_request(
    db: AsyncSession,
    company_id: str,
    request_id: str,
    accion: str,  # aprobar_nomina | condonar | rechazar
    cuotas: int = 1,
    periodo_nomina: str | None = None,
    observaciones: str | None = None,
    aprobado_por: str = "Gerencia",
) -> dict:
    cid = uuid.UUID(company_id)
    rid = uuid.UUID(request_id)

    res = await db.execute(
        select(CashShortageDeductionRequest).where(
            CashShortageDeductionRequest.id == rid,
            CashShortageDeductionRequest.company_id == cid,
        )
    )
    req = res.scalar_one_or_none()
    if not req:
        raise ValueError("Solicitud de faltante no encontrada")

    cuotas_validas = max(1, cuotas or 1)
    monto_tot = req.monto_faltante_gs
    monto_cuota = Decimal(str(round(float(monto_tot) / cuotas_validas)))

    now_tz = datetime.now(timezone.utc)
    req.aprobado_por = aprobado_por
    req.aprobado_at = now_tz
    if observaciones:
        req.observaciones = f"{req.observaciones + ' | ' if req.observaciones else ''}{observaciones.strip()}"

    sueldok_result = None

    if accion == "aprobar_nomina":
        req.estado = "aprobado_nomina"
        req.resolucion = "descuento_cuotas" if cuotas_validas > 1 else "descuento_1_pago"
        req.cuotas = cuotas_validas
        req.monto_cuota_gs = monto_cuota
        if periodo_nomina:
            req.periodo_nomina = periodo_nomina

        # Sincronizar automáticamente con SueldOK
        from api.src.sueldok.service import sync_cash_shortage_deduction
        payload = {
            "user_id": str(req.user_id),
            "cajero_nombre": req.cajero_nombre,
            "monto_faltante_gs": float(req.monto_faltante_gs),
            "cuotas": cuotas_validas,
            "monto_cuota_gs": float(monto_cuota),
            "periodo_nomina": req.periodo_nomina,
            "session_id": str(req.session_id),
            "caja_nombre": req.caja_nombre,
            "observaciones": req.observaciones,
            "aprobado_por": aprobado_por,
        }
        sueldok_result = await sync_cash_shortage_deduction(db, company_id, payload)
        if sueldok_result.get("status") == "success":
            req.sueldok_sync_status = "confirmado"
            req.sueldok_sync_id = f"SUELDOK-{str(rid)[:8]}"
        else:
            req.sueldok_sync_status = "error"

    elif accion == "condonar":
        req.estado = "condonado"
        req.resolucion = "perdida_empresa"
        req.sueldok_sync_status = "no_aplica"

    elif accion == "rechazar":
        req.estado = "rechazado"
        req.resolucion = "rechazado"
        req.sueldok_sync_status = "no_aplica"

    await db.commit()
    await db.refresh(req)

    return {
        "status": "ok",
        "request_id": str(req.id),
        "estado": req.estado,
        "resolucion": req.resolucion,
        "cuotas": req.cuotas,
        "monto_cuota_gs": float(req.monto_cuota_gs or 0),
        "sueldok_status": req.sueldok_sync_status,
        "sueldok_response": sueldok_result,
    }


# ── Kardex de Bóveda por Moneda Individual ───────────────────────────

async def get_vault_kardex(
    db: AsyncSession,
    company_id: str,
    moneda: str = "PYG",
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
) -> dict:
    """Retorna el extracto/kardex detallado de movimientos de ingreso, egreso
    y saldo acumulado progresivo para una bóveda específica (PYG, BRL, USD o CHEQUES)."""
    cid = uuid.UUID(company_id)
    moneda_upper = (moneda or "PYG").upper()

    if moneda_upper in ("CHEQUE", "CHEQUES"):
        q = (
            select(Cheque)
            .where(Cheque.company_id == cid, Cheque.tipo_cheque == "recibido")
            .order_by(Cheque.created_at.asc())
        )
        res = await db.execute(q)
        cheques = res.scalars().all()

        raw_events = []
        for chq in cheques:
            monto_val = float(chq.monto or 0)
            f_in = chq.created_at or datetime.now(timezone.utc)
            # Evento 1: Ingreso a cartera
            raw_events.append({
                "id": f"ING-{str(chq.id)}",
                "fecha": f_in,
                "tipo": "ingreso",
                "concepto": f"Recepción Cheque #{chq.numero} ({chq.banco_emisor}) - Librador: {chq.librador_nombre or '—'}",
                "origen": "recepcion_cheque",
                "referencia": chq.numero,
                "monto_ingreso": monto_val,
                "monto_egreso": 0.0,
                "estado": chq.estado,
                "usuario": "Caja / Tesorería",
                "observaciones": chq.notas or chq.concepto or "",
                "detalles": {
                    "numero": chq.numero,
                    "banco": chq.banco_emisor,
                    "librador": chq.librador_nombre,
                    "fecha_cobro": chq.fecha_pago.isoformat() if chq.fecha_pago else None,
                    "diferido": chq.diferido,
                },
            })

            # Evento 2: Egreso si ya salió de la cartera (depositado, cobrado, etc.)
            if chq.estado in ("depositado", "cobrado", "rechazado", "anulado"):
                f_egr = chq.updated_at or chq.fecha_pago or f_in
                raw_events.append({
                    "id": f"EGR-{str(chq.id)}",
                    "fecha": f_egr,
                    "tipo": "egreso",
                    "concepto": f"Salida Cheque #{chq.numero} ({chq.banco_emisor}) — {chq.estado.upper()}",
                    "origen": f"cheque_{chq.estado}",
                    "referencia": chq.numero,
                    "monto_ingreso": 0.0,
                    "monto_egreso": monto_val,
                    "estado": chq.estado,
                    "usuario": "Tesorería",
                    "observaciones": f"Cambio de estado en cartera: {chq.estado}",
                    "detalles": {
                        "numero": chq.numero,
                        "banco": chq.banco_emisor,
                        "librador": chq.librador_nombre,
                        "fecha_cobro": chq.fecha_pago.isoformat() if chq.fecha_pago else None,
                        "diferido": chq.diferido,
                    },
                })
    else:
        # Bóveda física en moneda extranjera o moneda local
        q = (
            select(VaultEntry)
            .where(VaultEntry.company_id == cid)
            .order_by(VaultEntry.created_at.asc())
        )
        res = await db.execute(q)
        entries = res.scalars().all()

        u_ids = {e.registrado_por for e in entries if e.registrado_por}
        users_map = {}
        if u_ids:
            u_res = await db.execute(select(User).where(User.id.in_(u_ids)))
            for u in u_res.scalars().all():
                users_map[u.id] = u.nombre or u.email or "Usuario"

        raw_events = []
        for e in entries:
            if moneda_upper == "BRL":
                monto_val = float(e.monto_brl or 0)
            elif moneda_upper == "USD":
                monto_val = float(e.monto_usd or 0)
            else:  # PYG
                monto_val = float(e.monto_pyg or 0)

            if monto_val <= 0 or e.estado == "anulado":
                continue

            user_name = users_map.get(e.registrado_por, "Tesorería")
            origen_label = {
                "entrega_cajero": "Recaudación Cierre de Caja",
                "cobranza_ar": "Cobranza CxC Clientes",
                "ajuste": "Ajuste / Ingreso Inicial Bóveda",
                "canje_divisa": "Ingreso por Canje de Divisa",
                "cheque_caja": "Cheques de Caja",
                "devolucion_cajero": "Devolución Fondo Cajera",
                "reintegro_sencillo": "Reintegro desde Fondo Sencillo",
                "egreso_fondo": "Fondo Extraordinario Bóveda",
                "egreso_gasto": "Ingreso Operativo Bóveda",
                "cash_drop": "Retiro Parcial de Caja (Drop)",
                "factura_admin": "Cobro de Factura en Administración",
                "remanente": "Remanente Custodia Bóveda",
            }.get(e.origen, e.origen.replace("_", " ").title())

            # 1. Ingreso original a Bóveda
            raw_events.append({
                "id": f"ING-{str(e.id)}",
                "fecha": e.created_at,
                "tipo": "ingreso",
                "concepto": f"{origen_label}" + (f" ({e.observaciones})" if e.observaciones else ""),
                "origen": e.origen,
                "referencia": str(e.id)[:8].upper(),
                "monto_ingreso": monto_val,
                "monto_egreso": 0.0,
                "estado": e.estado,
                "usuario": user_name,
                "observaciones": e.observaciones or "",
            })

            # 2. Egreso si ya salió físicamente de Bóveda (depositado, pagado a proveedor, gasto, ajuste o canje de divisas)
            if e.estado in ("depositado", "pagado_proveedor", "egreso_gasto", "ajuste", "asignado_cajero", "fondo_sencillo", "canje_divisa_egreso"):
                f_egr = e.fecha_deposito or e.created_at
                ref_txt = str(e.bank_transaction_id)[:8].upper() if e.bank_transaction_id else str(e.id)[:8].upper()
                if e.estado == "depositado":
                    egreso_concepto = f"Depósito Bancario (Trx #{ref_txt})"
                    origen_egr = "deposito_bancario"
                elif e.estado == "pagado_proveedor":
                    egreso_concepto = "Egreso por Pago a Proveedor" + (f" ({e.observaciones})" if e.observaciones else "")
                    origen_egr = "pagado_proveedor"
                elif e.estado == "egreso_gasto":
                    egreso_concepto = "Egreso por Gasto Directo" + (f" ({e.observaciones})" if e.observaciones else "")
                    origen_egr = "egreso_gasto"
                elif e.estado == "ajuste":
                    egreso_concepto = "Ajuste / Salida Extraordinaria de Bóveda" + (f" ({e.observaciones})" if e.observaciones else "")
                    origen_egr = "ajuste"
                elif e.estado == "asignado_cajero":
                    egreso_concepto = "Salida por Dotación Fondo Cajera" + (f" ({e.observaciones})" if e.observaciones else "")
                    origen_egr = "asignado_cajero"
                elif e.estado == "canje_divisa_egreso":
                    egreso_concepto = "Salida por Canje de Divisas" + (f" ({e.observaciones})" if e.observaciones else "")
                    origen_egr = "canje_divisa"
                else:
                    egreso_concepto = "Traspaso a Fondo de Sencillo" + (f" ({e.observaciones})" if e.observaciones else "")
                    origen_egr = "fondo_sencillo"

                raw_events.append({
                    "id": f"EGR-{str(e.id)}",
                    "fecha": f_egr,
                    "tipo": "egreso",
                    "concepto": egreso_concepto,
                    "origen": origen_egr,
                    "referencia": ref_txt,
                    "monto_ingreso": 0.0,
                    "monto_egreso": monto_val,
                    "estado": e.estado,
                    "usuario": user_name,
                    "observaciones": e.observaciones or "",
                })

    # Ordenar cronológicamente. Si la fecha coincide, los ingresos van primero que los egresos.
    raw_events.sort(key=lambda x: (x["fecha"] if isinstance(x["fecha"], datetime) else datetime.min, 0 if x["tipo"] == "ingreso" else 1))

    saldo = 0.0
    kardex = []
    tot_ing = 0.0
    tot_egr = 0.0

    for ev in raw_events:
        saldo += (ev["monto_ingreso"] - ev["monto_egreso"])
        ev["saldo_acumulado"] = round(saldo, 2) if moneda_upper in ("BRL", "USD") else int(saldo)
        tot_ing += ev["monto_ingreso"]
        tot_egr += ev["monto_egreso"]

        f_dt = ev["fecha"]
        f_date = f_dt.date() if isinstance(f_dt, datetime) else f_dt
        if fecha_desde and f_date < fecha_desde:
            continue
        if fecha_hasta and f_date > fecha_hasta:
            continue

        ev["fecha_str"] = ev["fecha"].isoformat() if isinstance(ev["fecha"], datetime) else str(ev["fecha"])
        kardex.append(ev)

    # Devolver lo más reciente primero para el listado en tabla
    kardex.reverse()

    return {
        "moneda": moneda_upper,
        "saldo_actual": round(saldo, 2) if moneda_upper in ("BRL", "USD") else int(saldo),
        "total_ingresos": round(tot_ing, 2) if moneda_upper in ("BRL", "USD") else int(tot_ing),
        "total_egresos": round(tot_egr, 2) if moneda_upper in ("BRL", "USD") else int(tot_egr),
        "cantidad_movimientos": len(kardex),
        "movimientos": kardex,
    }


# ── FONDOS INICIALES DE CAJERAS & SENCILLO EN BÓVEDA ─────────────────────────

async def _deduct_from_vault_fifo(
    db: AsyncSession,
    company_id: uuid.UUID,
    monto_pyg: Decimal,
    monto_brl: Decimal,
    estado_terminal: str,
    observaciones: str,
    user_id: uuid.UUID | None,
):
    """Consume entradas de bóveda FIFO para Pyg y Brl, salvaguardando monedas cruzadas."""
    now_dt = datetime.now(timezone.utc)
    if monto_pyg > Decimal("0"):
        res_pyg = await db.execute(
            select(func.coalesce(func.sum(VaultEntry.monto_pyg), 0))
            .where(VaultEntry.company_id == company_id, VaultEntry.estado == "en_boveda")
        )
        saldo_pyg = Decimal(str(res_pyg.scalar() or 0))
        if monto_pyg > saldo_pyg:
            raise ValueError(
                f"Saldo insuficiente en Bóveda Central. Disponible: ₲ {saldo_pyg:,.0f} | Requerido: ₲ {monto_pyg:,.0f}"
            )
        entries_res = await db.execute(
            select(VaultEntry)
            .where(VaultEntry.company_id == company_id, VaultEntry.estado == "en_boveda", VaultEntry.monto_pyg > 0)
            .order_by(VaultEntry.created_at.asc())
        )
        remaining = monto_pyg
        for e in entries_res.scalars().all():
            if remaining <= Decimal("0"):
                break
            e_monto = Decimal(str(e.monto_pyg or 0))
            if e_monto <= remaining:
                if (e.monto_brl and e.monto_brl > 0) or (e.monto_usd and e.monto_usd > 0):
                    db.add(VaultEntry(
                        company_id=company_id,
                        branch_id=e.branch_id,
                        origen=e.origen,
                        handoff_id=e.handoff_id,
                        monto_pyg=e_monto,
                        monto_usd=Decimal("0"),
                        monto_brl=Decimal("0"),
                        estado=estado_terminal,
                        fecha_deposito=now_dt,
                        registrado_por=user_id or e.registrado_por,
                        observaciones=observaciones,
                    ))
                    e.monto_pyg = Decimal("0")
                else:
                    e.estado = estado_terminal
                    e.fecha_deposito = now_dt
                    e.observaciones = observaciones
                    if user_id:
                        e.registrado_por = user_id
                remaining -= e_monto
            else:
                db.add(VaultEntry(
                    company_id=company_id,
                    branch_id=e.branch_id,
                    origen=e.origen,
                    handoff_id=e.handoff_id,
                    monto_pyg=remaining,
                    monto_usd=Decimal("0"),
                    monto_brl=Decimal("0"),
                    estado=estado_terminal,
                    fecha_deposito=now_dt,
                    registrado_por=user_id or e.registrado_por,
                    observaciones=observaciones,
                ))
                e.monto_pyg = e_monto - remaining
                remaining = Decimal("0")

    if monto_brl > Decimal("0"):
        res_brl = await db.execute(
            select(func.coalesce(func.sum(VaultEntry.monto_brl), 0))
            .where(VaultEntry.company_id == company_id, VaultEntry.estado == "en_boveda")
        )
        saldo_brl = Decimal(str(res_brl.scalar() or 0))
        if monto_brl > saldo_brl:
            raise ValueError(
                f"Saldo en Reales insuficiente en Bóveda Central. Disponible: R$ {saldo_brl:,.2f} | Requerido: R$ {monto_brl:,.2f}"
            )
        entries_brl = await db.execute(
            select(VaultEntry)
            .where(VaultEntry.company_id == company_id, VaultEntry.estado == "en_boveda", VaultEntry.monto_brl > 0)
            .order_by(VaultEntry.created_at.asc())
        )
        rem_brl = monto_brl
        for e in entries_brl.scalars().all():
            if rem_brl <= Decimal("0"):
                break
            e_brl = Decimal(str(e.monto_brl or 0))
            if e_brl <= rem_brl:
                if (e.monto_pyg and e.monto_pyg > 0) or (e.monto_usd and e.monto_usd > 0):
                    db.add(VaultEntry(
                        company_id=company_id,
                        branch_id=e.branch_id,
                        origen=e.origen,
                        handoff_id=e.handoff_id,
                        monto_pyg=Decimal("0"),
                        monto_usd=Decimal("0"),
                        monto_brl=e_brl,
                        estado=estado_terminal,
                        fecha_deposito=now_dt,
                        registrado_por=user_id or e.registrado_por,
                        observaciones=observaciones,
                    ))
                    e.monto_brl = Decimal("0")
                else:
                    e.estado = estado_terminal
                    e.fecha_deposito = now_dt
                    e.observaciones = observaciones
                    if user_id:
                        e.registrado_por = user_id
                rem_brl -= e_brl
            else:
                db.add(VaultEntry(
                    company_id=company_id,
                    branch_id=e.branch_id,
                    origen=e.origen,
                    handoff_id=e.handoff_id,
                    monto_pyg=Decimal("0"),
                    monto_usd=Decimal("0"),
                    monto_brl=rem_brl,
                    estado=estado_terminal,
                    fecha_deposito=now_dt,
                    registrado_por=user_id or e.registrado_por,
                    observaciones=observaciones,
                ))
                e.monto_brl = e_brl - rem_brl
                rem_brl = Decimal("0")


async def list_cashier_fund_assignments(db: AsyncSession, company_id: str) -> list[dict]:
    cid = uuid.UUID(company_id)
    res = await db.execute(
        select(CashierFundAssignment)
        .where(CashierFundAssignment.company_id == cid)
        .order_by(CashierFundAssignment.estado.asc(), CashierFundAssignment.cajero_nombre.asc())
    )
    items = res.scalars().all()
    return [
        {
            "id": str(i.id),
            "user_id": str(i.user_id),
            "cajero_nombre": i.cajero_nombre,
            "monto_pyg": float(i.monto_pyg),
            "monto_brl": float(i.monto_brl),
            "monto_usd": float(i.monto_usd),
            "estado": i.estado,
            "fecha_asignacion": i.fecha_asignacion.isoformat() if i.fecha_asignacion else None,
            "asignado_por": str(i.asignado_por) if i.asignado_por else None,
            "observaciones": i.observaciones,
            "created_at": i.created_at.isoformat() if i.created_at else None,
        }
        for i in items
    ]


async def assign_cashier_fund(
    db: AsyncSession,
    company_id: str,
    data: dict,
    admin_user: dict,
) -> dict:
    cid = uuid.UUID(company_id)
    uid = uuid.UUID(str(data["user_id"]))
    admin_id = uuid.UUID(str(admin_user["id"])) if admin_user.get("id") else None

    # Obtener nombre del usuario
    u_res = await db.execute(select(User).where(User.id == uid))
    user_obj = u_res.scalar_one_or_none()
    if not user_obj:
        raise ValueError("Usuario cajero no encontrado")
    cajero_nombre = user_obj.nombre or user_obj.email or "Cajero"

    monto_pyg = Decimal(str(data.get("monto_pyg") or 500000))
    monto_brl = Decimal(str(data.get("monto_brl") or 300.00))
    monto_usd = Decimal(str(data.get("monto_usd") or 0.00))
    debitar = data.get("debitar_de_boveda", True)
    obs = data.get("observaciones") or f"Dotación fondo inicial asignado a {cajero_nombre}"

    # Si se pide debitar de bóveda, extraer de la recaudación corriente
    if debitar:
        await _deduct_from_vault_fifo(
            db=db,
            company_id=cid,
            monto_pyg=monto_pyg,
            monto_brl=monto_brl,
            estado_terminal="asignado_cajero",
            observaciones=f"Dotación fondo inicial a cajera {cajero_nombre}",
            user_id=admin_id,
        )
        # Registrar salida en CashRegisterMovement
        reg_res = await db.execute(
            select(CashRegister).where(CashRegister.company_id == cid).order_by(CashRegister.activo.desc()).limit(1)
        )
        main_reg = reg_res.scalar_one_or_none()
        if main_reg and monto_pyg > Decimal("0"):
            db.add(CashRegisterMovement(
                company_id=cid,
                register_id=main_reg.id,
                tipo="retiro",
                monto=monto_pyg,
                moneda="PYG",
                fecha=datetime.now(TZ_ASUNCION),
                usuario=admin_user.get("nombre") or "Administración",
                observaciones=f"Dotación fondo inicial permanente cajera {cajero_nombre}",
            ))

    # Guardar o actualizar asignación
    cfa_res = await db.execute(
        select(CashierFundAssignment).where(
            CashierFundAssignment.company_id == cid,
            CashierFundAssignment.user_id == uid,
        )
    )
    cfa = cfa_res.scalar_one_or_none()
    if cfa:
        cfa.monto_pyg = monto_pyg
        cfa.monto_brl = monto_brl
        cfa.monto_usd = monto_usd
        cfa.estado = "activo"
        cfa.fecha_asignacion = datetime.now(timezone.utc)
        cfa.asignado_por = admin_id
        cfa.observaciones = obs
        cfa.cajero_nombre = cajero_nombre
    else:
        cfa = CashierFundAssignment(
            company_id=cid,
            user_id=uid,
            cajero_nombre=cajero_nombre,
            monto_pyg=monto_pyg,
            monto_brl=monto_brl,
            monto_usd=monto_usd,
            estado="activo",
            fecha_asignacion=datetime.now(timezone.utc),
            asignado_por=admin_id,
            observaciones=obs,
        )
        db.add(cfa)

    await db.flush()
    await db.refresh(cfa)
    return {
        "id": str(cfa.id),
        "user_id": str(cfa.user_id),
        "cajero_nombre": cfa.cajero_nombre,
        "monto_pyg": float(cfa.monto_pyg),
        "monto_brl": float(cfa.monto_brl),
        "monto_usd": float(cfa.monto_usd),
        "estado": cfa.estado,
        "observaciones": cfa.observaciones,
    }


async def return_cashier_fund(
    db: AsyncSession,
    company_id: str,
    assignment_id: str,
    data: dict,
    admin_user: dict,
) -> dict:
    cid = uuid.UUID(company_id)
    aid = uuid.UUID(assignment_id)
    admin_id = uuid.UUID(str(admin_user["id"])) if admin_user.get("id") else None

    cfa_res = await db.execute(
        select(CashierFundAssignment).where(
            CashierFundAssignment.id == aid,
            CashierFundAssignment.company_id == cid,
        )
    )
    cfa = cfa_res.scalar_one_or_none()
    if not cfa:
        raise ValueError("Asignación de fondo no encontrada")

    monto_pyg = Decimal(str(data.get("monto_pyg") or cfa.monto_pyg))
    monto_brl = Decimal(str(data.get("monto_brl") or cfa.monto_brl))
    monto_usd = Decimal(str(data.get("monto_usd") or 0.00))
    desactivar = data.get("desactivar_asignacion", True)
    ingresar_a_boveda = data.get("ingresar_a_boveda", True)
    obs = data.get("observaciones") or f"Devolución de fondo inicial de cajera {cfa.cajero_nombre}"

    if ingresar_a_boveda and (monto_pyg > 0 or monto_brl > 0 or monto_usd > 0):
        # Reingreso a la recaudación de bóveda central
        db.add(VaultEntry(
            company_id=cid,
            origen="devolucion_cajero",
            monto_pyg=monto_pyg,
            monto_brl=monto_brl,
            monto_usd=monto_usd,
            estado="en_boveda",
            registrado_por=admin_id,
            observaciones=f"Devolución fondo inicial cajera {cfa.cajero_nombre} — {obs}",
        ))
        # Registrar entrada en CashRegisterMovement
        reg_res = await db.execute(
            select(CashRegister).where(CashRegister.company_id == cid).order_by(CashRegister.activo.desc()).limit(1)
        )
        main_reg = reg_res.scalar_one_or_none()
        if main_reg and monto_pyg > Decimal("0"):
            db.add(CashRegisterMovement(
                company_id=cid,
                register_id=main_reg.id,
                tipo="entrada",
                monto=monto_pyg,
                moneda="PYG",
                fecha=datetime.now(TZ_ASUNCION),
                usuario=admin_user.get("nombre") or "Administración",
                observaciones=f"Devolución fondo inicial cajera {cfa.cajero_nombre} — {obs}",
            ))

    if desactivar:
        cfa.estado = "inactivo"
        cfa.monto_pyg = Decimal("0")
        cfa.monto_brl = Decimal("0.00")
        cfa.monto_usd = Decimal("0.00")
    else:
        cfa.monto_pyg = max(Decimal("0"), cfa.monto_pyg - monto_pyg)
        cfa.monto_brl = max(Decimal("0"), cfa.monto_brl - monto_brl)
        cfa.monto_usd = max(Decimal("0"), cfa.monto_usd - monto_usd)

    cfa.observaciones = obs
    await db.flush()
    await db.refresh(cfa)
    return {
        "id": str(cfa.id),
        "cajero_nombre": cfa.cajero_nombre,
        "monto_pyg": float(cfa.monto_pyg),
        "monto_brl": float(cfa.monto_brl),
        "monto_usd": float(cfa.monto_usd),
        "estado": cfa.estado,
        "observaciones": cfa.observaciones,
    }


async def get_vault_petty_fund(db: AsyncSession, company_id: str) -> dict:
    cid = uuid.UUID(company_id)
    res = await db.execute(select(VaultPettyFund).where(VaultPettyFund.company_id == cid))
    fund = res.scalar_one_or_none()
    if not fund:
        fund = VaultPettyFund(
            company_id=cid,
            nombre="Fondo Permanente de Sencillo Bóveda",
            monto_objetivo_pyg=Decimal("3800000"),
            saldo_actual_pyg=Decimal("3800000"),
            monto_objetivo_brl=Decimal("0.00"),
            saldo_actual_brl=Decimal("0.00"),
            activo=True,
        )
        db.add(fund)
        await db.flush()
        await db.refresh(fund)

    return {
        "id": str(fund.id),
        "company_id": str(fund.company_id),
        "nombre": fund.nombre,
        "monto_objetivo_pyg": float(fund.monto_objetivo_pyg),
        "saldo_actual_pyg": float(fund.saldo_actual_pyg),
        "monto_objetivo_brl": float(fund.monto_objetivo_brl),
        "saldo_actual_brl": float(fund.saldo_actual_brl),
        "activo": fund.activo,
        "updated_at": fund.updated_at.isoformat() if fund.updated_at else None,
    }


async def adjust_vault_petty_fund(
    db: AsyncSession,
    company_id: str,
    data: dict,
    admin_user: dict,
) -> dict:
    cid = uuid.UUID(company_id)
    admin_id = uuid.UUID(str(admin_user["id"])) if admin_user.get("id") else None

    fund_res = await db.execute(select(VaultPettyFund).where(VaultPettyFund.company_id == cid))
    fund = fund_res.scalar_one_or_none()
    if not fund:
        fund = VaultPettyFund(company_id=cid, nombre="Fondo Permanente de Sencillo Bóveda")
        db.add(fund)
        await db.flush()

    monto = Decimal(str(data.get("monto_ajuste_pyg") or 0))
    tipo = data.get("tipo", "aumento")  # "aumento" | "disminucion"
    afectar_boveda = data.get("afectar_boveda_recaudacion", True)
    motivo = data.get("motivo") or ("Ajuste de fondo permanente de sencillo" if tipo == "aumento" else "Disminución de fondo permanente de sencillo")

    if monto <= Decimal("0"):
        raise ValueError("El monto de ajuste debe ser mayor a 0")

    reg_res = await db.execute(
        select(CashRegister).where(CashRegister.company_id == cid).order_by(CashRegister.activo.desc()).limit(1)
    )
    main_reg = reg_res.scalar_one_or_none()

    if tipo == "aumento":
        if afectar_boveda:
            # Deduce de la recaudación de bóveda central
            await _deduct_from_vault_fifo(
                db=db,
                company_id=cid,
                monto_pyg=monto,
                monto_brl=Decimal("0"),
                estado_terminal="fondo_sencillo",
                observaciones=f"Traspaso a Fondo Permanente de Sencillo: {motivo}",
                user_id=admin_id,
            )
            if main_reg:
                db.add(CashRegisterMovement(
                    company_id=cid,
                    register_id=main_reg.id,
                    tipo="retiro",
                    monto=monto,
                    moneda="PYG",
                    fecha=datetime.now(TZ_ASUNCION),
                    usuario=admin_user.get("nombre") or "Administración",
                    observaciones=f"Traspaso a Fondo Permanente de Sencillo: {motivo}",
                ))
        fund.saldo_actual_pyg = (fund.saldo_actual_pyg or Decimal("0")) + monto
        fund.monto_objetivo_pyg = fund.saldo_actual_pyg

    elif tipo == "disminucion":
        if monto > fund.saldo_actual_pyg:
            raise ValueError(f"El monto a disminuir (₲ {monto:,.0f}) supera el saldo actual del fondo de sencillo (₲ {fund.saldo_actual_pyg:,.0f})")
        if afectar_boveda:
            # Reingresa a la masa de recaudación de bóveda
            db.add(VaultEntry(
                company_id=cid,
                origen="reintegro_sencillo",
                monto_pyg=monto,
                monto_brl=Decimal("0"),
                monto_usd=Decimal("0"),
                estado="en_boveda",
                registrado_por=admin_id,
                observaciones=f"Reintegro desde Fondo Permanente de Sencillo: {motivo}",
            ))
            if main_reg:
                db.add(CashRegisterMovement(
                    company_id=cid,
                    register_id=main_reg.id,
                    tipo="entrada",
                    monto=monto,
                    moneda="PYG",
                    fecha=datetime.now(TZ_ASUNCION),
                    usuario=admin_user.get("nombre") or "Administración",
                    observaciones=f"Reintegro desde Fondo Permanente de Sencillo: {motivo}",
                ))
        fund.saldo_actual_pyg = max(Decimal("0"), fund.saldo_actual_pyg - monto)
        fund.monto_objetivo_pyg = fund.saldo_actual_pyg

    fund.updated_at = datetime.now(timezone.utc)
    await db.flush()
    await db.refresh(fund)

    return {
        "id": str(fund.id),
        "saldo_actual_pyg": float(fund.saldo_actual_pyg),
        "monto_objetivo_pyg": float(fund.monto_objetivo_pyg),
        "tipo": tipo,
        "monto_ajustado": float(monto),
        "motivo": motivo,
    }


async def audit_vault_petty_fund(
    db: AsyncSession,
    company_id: str,
    data: dict,
    admin_user: dict,
) -> dict:
    cid = uuid.UUID(company_id)
    admin_id = uuid.UUID(str(admin_user["id"])) if admin_user.get("id") else None
    admin_nombre = admin_user.get("nombre") or admin_user.get("email") or "Administrador"

    fund_res = await db.execute(select(VaultPettyFund).where(VaultPettyFund.company_id == cid))
    fund = fund_res.scalar_one_or_none()
    if not fund:
        fund = VaultPettyFund(company_id=cid, nombre="Fondo Permanente de Sencillo Bóveda")
        db.add(fund)
        await db.flush()

    esperado = fund.saldo_actual_pyg or Decimal("0")
    contado = Decimal(str(data.get("monto_contado_pyg") or 0))
    diferencia = contado - esperado

    if diferencia == Decimal("0"):
        resultado = "cuadrado"
    elif diferencia < Decimal("0"):
        resultado = "faltante"
    else:
        resultado = "sobrante"

    audit = VaultPettyFundAudit(
        company_id=cid,
        fund_id=fund.id,
        auditado_por=admin_id,
        auditado_por_nombre=admin_nombre,
        fecha=datetime.now(timezone.utc),
        monto_esperado_pyg=esperado,
        monto_contado_pyg=contado,
        diferencia_pyg=diferencia,
        desglose=data.get("desglose"),
        resultado=resultado,
        observaciones=data.get("observaciones"),
    )
    db.add(audit)

    if data.get("ajustar_saldo"):
        fund.saldo_actual_pyg = contado
        fund.updated_at = datetime.now(timezone.utc)

    await db.flush()
    await db.refresh(audit)

    return {
        "id": str(audit.id),
        "fecha": audit.fecha.isoformat(),
        "auditado_por_nombre": audit.auditado_por_nombre,
        "monto_esperado_pyg": float(audit.monto_esperado_pyg),
        "monto_contado_pyg": float(audit.monto_contado_pyg),
        "diferencia_pyg": float(audit.diferencia_pyg),
        "resultado": audit.resultado,
        "saldo_actualizado_pyg": float(fund.saldo_actual_pyg),
        "observaciones": audit.observaciones,
    }


async def list_vault_petty_fund_audits(db: AsyncSession, company_id: str) -> list[dict]:
    cid = uuid.UUID(company_id)
    res = await db.execute(
        select(VaultPettyFundAudit)
        .where(VaultPettyFundAudit.company_id == cid)
        .order_by(VaultPettyFundAudit.fecha.desc())
        .limit(50)
    )
    items = res.scalars().all()
    return [
        {
            "id": str(a.id),
            "fecha": a.fecha.isoformat() if a.fecha else None,
            "auditado_por_nombre": a.auditado_por_nombre,
            "monto_esperado_pyg": float(a.monto_esperado_pyg),
            "monto_contado_pyg": float(a.monto_contado_pyg),
            "diferencia_pyg": float(a.diferencia_pyg),
            "resultado": a.resultado,
            "desglose": a.desglose,
            "observaciones": a.observaciones,
        }
        for a in items
    ]


async def execute_surprise_audit(
    db: AsyncSession,
    company_id: str,
    session_id: str,
    data: dict,
    auditor_user: dict,
) -> dict:
    cid = uuid.UUID(company_id)
    sid = uuid.UUID(session_id)

    sess_res = await db.execute(select(CashSession).where(CashSession.id == sid))
    sess = sess_res.scalar_one_or_none()
    if not sess:
        raise ValueError("Sesión de caja no encontrada")

    if sess.estado != "abierta":
        raise ValueError(f"Solo se pueden realizar arqueos sorpresa en turnos abiertos (estado actual: {sess.estado})")

    fondo_pyg = Decimal(str(sess.monto_apertura or 0))
    fondo_brl = Decimal(str(sess.monto_apertura_brl or 0))
    fondo_usd = Decimal(str(sess.monto_apertura_usd or 0))

    # Ventas cobradas en efectivo hasta este minuto
    desde = sess.fecha_apertura
    monedas_result = await db.execute(
        select(SalePayment.moneda, func.coalesce(func.sum(SalePayment.monto), 0))
        .select_from(SalePayment)
        .join(Sale, Sale.id == SalePayment.sale_id)
        .where(
            Sale.session_id == sid,
            Sale.estado.in_(["confirmado", "completada", "completado", "pagado"]),
            SalePayment.forma_pago == "EFECTIVO",
            Sale.fecha >= desde,
        )
        .group_by(SalePayment.moneda)
    )
    ventas_ef = {row[0]: Decimal(str(row[1])) for row in monedas_result.all()}
    ef_pyg = ventas_ef.get("PYG", Decimal("0"))
    ef_brl = ventas_ef.get("BRL", Decimal("0"))
    ef_usd = ventas_ef.get("USD", Decimal("0"))

    # Retiros/Drops confirmados en esta sesión
    drops_res = await db.execute(
        select(
            func.coalesce(func.sum(CashDropRequest.monto_pyg), 0),
            func.coalesce(func.sum(CashDropRequest.monto_brl), 0),
            func.coalesce(func.sum(CashDropRequest.monto_usd), 0),
        ).where(
            CashDropRequest.session_id == sid,
            CashDropRequest.estado == "confirmado",
        )
    )
    d_pyg, d_brl, d_usd = [Decimal(str(v)) for v in drops_res.first()]

    # Adelantos de efectivo contra tarjeta (Dinelco)
    adv_res = await db.execute(
        select(func.coalesce(func.sum(CashAdvance.monto), 0))
        .where(
            CashAdvance.session_id == sid,
            CashAdvance.estado == "aprobado",
        )
    )
    adelantos_pyg = Decimal(str(adv_res.scalar() or 0))

    # Esperados físicos en gaveta al minuto exacto
    esp_pyg = max(Decimal("0"), fondo_pyg + ef_pyg - d_pyg - adelantos_pyg)
    esp_brl = max(Decimal("0"), fondo_brl + ef_brl - d_brl)
    esp_usd = max(Decimal("0"), fondo_usd + ef_usd - d_usd)

    contado_pyg = Decimal(str(data.get("monto_contado_pyg") or 0))
    contado_brl = Decimal(str(data.get("monto_contado_brl") or 0))
    contado_usd = Decimal(str(data.get("monto_contado_usd") or 0))

    dif_pyg = contado_pyg - esp_pyg
    dif_brl = contado_brl - esp_brl
    dif_usd = contado_usd - esp_usd

    if dif_pyg == 0 and dif_brl == 0 and dif_usd == 0:
        resultado = "cuadrado"
    elif dif_pyg < 0 or dif_brl < 0 or dif_usd < 0:
        resultado = "faltante"
    else:
        resultado = "sobrante"

    auditor_id = uuid.UUID(str(auditor_user["id"])) if auditor_user.get("id") else None
    auditor_nombre = auditor_user.get("nombre") or auditor_user.get("email") or "Auditoría"

    audit = CashSurpriseAudit(
        session_id=sid,
        company_id=cid,
        auditor_id=auditor_id,
        auditor_nombre=auditor_nombre,
        cajero_nombre=sess.cajero_nombre or "Cajero",
        fecha=datetime.now(timezone.utc),
        monto_esperado_pyg=esp_pyg,
        monto_contado_pyg=contado_pyg,
        diferencia_pyg=dif_pyg,
        monto_esperado_brl=esp_brl,
        monto_contado_brl=contado_brl,
        diferencia_brl=dif_brl,
        monto_esperado_usd=esp_usd,
        monto_contado_usd=contado_usd,
        diferencia_usd=dif_usd,
        desglose=data.get("desglose"),
        resultado=resultado,
        observaciones=data.get("observaciones"),
    )
    db.add(audit)
    await db.flush()
    await db.refresh(audit)

    return {
        "id": str(audit.id),
        "session_id": str(sid),
        "cajero_nombre": audit.cajero_nombre,
        "auditor_nombre": audit.auditor_nombre,
        "fecha": audit.fecha.isoformat(),
        "esperado_pyg": float(esp_pyg),
        "contado_pyg": float(contado_pyg),
        "diferencia_pyg": float(dif_pyg),
        "esperado_brl": float(esp_brl),
        "contado_brl": float(contado_brl),
        "diferencia_brl": float(dif_brl),
        "esperado_usd": float(esp_usd),
        "contado_usd": float(contado_usd),
        "diferencia_usd": float(dif_usd),
        "fondo_pyg": float(fondo_pyg),
        "fondo_brl": float(fondo_brl),
        "ventas_efectivo_pyg": float(ef_pyg),
        "ventas_efectivo_brl": float(ef_brl),
        "drops_pyg": float(d_pyg),
        "adelantos_pyg": float(adelantos_pyg),
        "resultado": resultado,
        "observaciones": audit.observaciones,
    }


async def list_surprise_audits(
    db: AsyncSession,
    company_id: str,
    session_id: str | None = None,
) -> list[dict]:
    cid = uuid.UUID(company_id)
    query = select(CashSurpriseAudit).where(CashSurpriseAudit.company_id == cid)
    if session_id:
        query = query.where(CashSurpriseAudit.session_id == uuid.UUID(session_id))
    query = query.order_by(CashSurpriseAudit.fecha.desc()).limit(100)
    res = await db.execute(query)
    items = res.scalars().all()
    return [
        {
            "id": str(a.id),
            "session_id": str(a.session_id),
            "fecha": a.fecha.isoformat() if a.fecha else None,
            "cajero_nombre": a.cajero_nombre,
            "auditor_nombre": a.auditor_nombre,
            "monto_esperado_pyg": float(a.monto_esperado_pyg),
            "monto_contado_pyg": float(a.monto_contado_pyg),
            "diferencia_pyg": float(a.diferencia_pyg),
            "monto_esperado_brl": float(a.monto_esperado_brl),
            "monto_contado_brl": float(a.monto_contado_brl),
            "diferencia_brl": float(a.diferencia_brl),
            "resultado": a.resultado,
            "desglose": a.desglose,
            "observaciones": a.observaciones,
        }
        for a in items
    ]


async def exchange_vault_currency(
    db: AsyncSession,
    company_id: str,
    user_id: str | None,
    moneda_origen: str,
    monto_origen: Decimal,
    moneda_destino: str,
    cotizacion: Decimal,
    monto_destino: Decimal | None = None,
    entidad_motivo: str | None = None,
    observaciones: str | None = None,
) -> dict:
    """Canje / Transferencia de divisas entre saldos de Bóveda Central con cotización pactada."""
    cid = uuid.UUID(company_id)
    uid = uuid.UUID(user_id) if user_id else None
    mon_orig = moneda_origen.upper().strip()
    mon_dest = moneda_destino.upper().strip()

    valid_currencies = {"PYG", "BRL", "USD"}
    if mon_orig not in valid_currencies or mon_dest not in valid_currencies:
        raise ValueError("Monedas soportadas: PYG, BRL, USD")
    if mon_orig == mon_dest:
        raise ValueError("La moneda origen y destino deben ser distintas")
    if monto_origen <= Decimal("0"):
        raise ValueError("El monto origen debe ser mayor a 0")
    if cotizacion <= Decimal("0"):
        raise ValueError("La cotización debe ser mayor a 0")

    # Redondeo de montos según moneda
    if mon_orig == "PYG":
        monto_origen = Decimal(int(monto_origen))
    else:
        monto_origen = Decimal(str(round(float(monto_origen), 2)))

    # Cálculo automático de monto_destino si no se especifica o es <= 0
    if not monto_destino or monto_destino <= Decimal("0"):
        if mon_dest == "PYG":
            # BRL -> PYG o USD -> PYG: monto_destino = round(monto_origen * cotizacion)
            monto_destino = Decimal(int(round(float(monto_origen) * float(cotizacion))))
        elif mon_orig == "PYG":
            # PYG -> BRL o PYG -> USD: monto_destino = round(monto_origen / cotizacion, 2)
            monto_destino = Decimal(str(round(float(monto_origen) / float(cotizacion), 2)))
        elif mon_orig == "USD" and mon_dest == "BRL":
            monto_destino = Decimal(str(round(float(monto_origen) * float(cotizacion), 2)))
        elif mon_orig == "BRL" and mon_dest == "USD":
            monto_destino = Decimal(str(round(float(monto_origen) / float(cotizacion), 2)))
        else:
            monto_destino = Decimal(str(round(float(monto_origen) * float(cotizacion), 2)))
    else:
        if mon_dest == "PYG":
            monto_destino = Decimal(int(monto_destino))
        else:
            monto_destino = Decimal(str(round(float(monto_destino), 2)))

    if monto_destino <= Decimal("0"):
        raise ValueError("El monto resultante en moneda destino debe ser mayor a 0")

    # 1. Verificar saldo disponible en Bóveda para la moneda origen
    col_map = {
        "PYG": VaultEntry.monto_pyg,
        "BRL": VaultEntry.monto_brl,
        "USD": VaultEntry.monto_usd,
    }
    target_col = col_map[mon_orig]

    saldo_res = await db.execute(
        select(func.coalesce(func.sum(target_col), 0))
        .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda")
    )
    saldo_disponible = Decimal(str(saldo_res.scalar() or 0))

    if monto_origen > saldo_disponible:
        raise ValueError(
            f"Saldo insuficiente en Bóveda Central para {mon_orig}. Disponible: {saldo_disponible:,.2f} | Solicitado: {monto_origen:,.2f}"
        )

    # 2. Consumir entradas FIFO de Bóveda para moneda origen
    entries_res = await db.execute(
        select(VaultEntry)
        .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda", target_col > 0)
        .order_by(VaultEntry.created_at.asc())
    )
    entries = entries_res.scalars().all()
    remaining = monto_origen
    now_dt = datetime.now(timezone.utc)
    obs_egreso = f"Canje a {mon_dest} (Cotiz: {cotizacion} | {entidad_motivo or 'Canje interno'})"
    if observaciones:
        obs_egreso += f" - {observaciones}"

    branch_id_default = None

    for e in entries:
        if remaining <= Decimal("0"):
            break
        if not branch_id_default and e.branch_id:
            branch_id_default = e.branch_id

        e_monto = Decimal(str(getattr(e, f"monto_{mon_orig.lower()}") or 0))
        if e_monto <= remaining:
            # Si el registro tiene saldo en otras monedas, preservamos el registro en_boveda y creamos el egreso desdoblado
            has_other_currencies = any(
                Decimal(str(getattr(e, f"monto_{cur.lower()}") or 0)) > 0
                for cur in ("PYG", "BRL", "USD") if cur != mon_orig
            )
            if has_other_currencies:
                db.add(VaultEntry(
                    company_id=cid,
                    branch_id=e.branch_id,
                    origen=e.origen,
                    handoff_id=e.handoff_id,
                    monto_pyg=e_monto if mon_orig == "PYG" else Decimal("0"),
                    monto_usd=e_monto if mon_orig == "USD" else Decimal("0"),
                    monto_brl=e_monto if mon_orig == "BRL" else Decimal("0"),
                    estado="canje_divisa_egreso",
                    fecha_deposito=now_dt,
                    registrado_por=uid or e.registrado_por,
                    observaciones=obs_egreso,
                ))
                setattr(e, f"monto_{mon_orig.lower()}", Decimal("0"))
            else:
                e.estado = "canje_divisa_egreso"
                e.fecha_deposito = now_dt
                e.observaciones = f"{obs_egreso} -- {e.observaciones or ''}".strip(" -")
                if uid:
                    e.registrado_por = uid
            remaining -= e_monto
        else:
            # Fraccionamiento: e_monto > remaining
            db.add(VaultEntry(
                company_id=cid,
                branch_id=e.branch_id,
                origen=e.origen,
                handoff_id=e.handoff_id,
                monto_pyg=remaining if mon_orig == "PYG" else Decimal("0"),
                monto_usd=remaining if mon_orig == "USD" else Decimal("0"),
                monto_brl=remaining if mon_orig == "BRL" else Decimal("0"),
                estado="canje_divisa_egreso",
                fecha_deposito=now_dt,
                registrado_por=uid or e.registrado_por,
                observaciones=obs_egreso,
            ))
            setattr(e, f"monto_{mon_orig.lower()}", e_monto - remaining)
            remaining = Decimal("0")
            break

    # 3. Registrar entrada de Bóveda para la moneda destino
    obs_ingreso = f"Canje desde {monto_origen} {mon_orig} (Cotiz: {cotizacion} | {entidad_motivo or 'Canje interno'})"
    if observaciones:
        obs_ingreso += f" - {observaciones}"

    entry_ingreso = VaultEntry(
        company_id=cid,
        branch_id=branch_id_default,
        origen="canje_divisa",
        handoff_id=None,
        monto_pyg=monto_destino if mon_dest == "PYG" else Decimal("0"),
        monto_usd=monto_destino if mon_dest == "USD" else Decimal("0"),
        monto_brl=monto_destino if mon_dest == "BRL" else Decimal("0"),
        estado="en_boveda",
        fecha_deposito=None,
        registrado_por=uid,
        observaciones=obs_ingreso,
    )
    db.add(entry_ingreso)

    # 4. Registrar asientos contables en CashRegisterMovement (Libro Diario de Bóveda)
    reg_res = await db.execute(
        select(CashRegister).where(CashRegister.company_id == cid).order_by(CashRegister.activo.desc()).limit(1)
    )
    main_reg = reg_res.scalar_one_or_none()

    user_name = "Tesorería"
    if uid:
        u_res = await db.execute(select(User).where(User.id == uid))
        u_obj = u_res.scalar_one_or_none()
        if u_obj:
            user_name = u_obj.nombre or u_obj.email or "Tesorería"

    if main_reg:
        # Movimiento de retiro (moneda origen)
        db.add(CashRegisterMovement(
            company_id=cid,
            register_id=main_reg.id,
            tipo="retiro",
            monto=monto_origen,
            moneda=mon_orig,
            fecha=now_dt,
            usuario=user_name,
            observaciones=obs_egreso,
        ))
        # Movimiento de entrada (moneda destino)
        db.add(CashRegisterMovement(
            company_id=cid,
            register_id=main_reg.id,
            tipo="entrada",
            monto=monto_destino,
            moneda=mon_dest,
            fecha=now_dt,
            usuario=user_name,
            observaciones=obs_ingreso,
        ))

    await db.flush()

    # 5. Obtener saldos finales consolidados de Bóveda
    sal_pyg = await db.execute(
        select(func.coalesce(func.sum(VaultEntry.monto_pyg), 0))
        .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda")
    )
    sal_brl = await db.execute(
        select(func.coalesce(func.sum(VaultEntry.monto_brl), 0))
        .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda")
    )
    sal_usd = await db.execute(
        select(func.coalesce(func.sum(VaultEntry.monto_usd), 0))
        .where(VaultEntry.company_id == cid, VaultEntry.estado == "en_boveda")
    )

    return {
        "success": True,
        "message": f"Canje exitoso de {monto_origen:,.2f} {mon_orig} por {monto_destino:,.2f} {mon_dest} a cotización {cotizacion}",
        "canje": {
            "moneda_origen": mon_orig,
            "monto_origen": float(monto_origen),
            "moneda_destino": mon_dest,
            "monto_destino": float(monto_destino),
            "cotizacion": float(cotizacion),
            "entidad_motivo": entidad_motivo,
            "fecha": now_dt.isoformat(),
            "usuario": user_name,
        },
        "saldos_actualizados": {
            "pyg": int(sal_pyg.scalar() or 0),
            "brl": float(sal_brl.scalar() or 0),
            "usd": float(sal_usd.scalar() or 0),
        }
    }







