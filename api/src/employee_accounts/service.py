"""Servicio de cuenta corriente del personal (Etapa 3.1: reglas 10-01..10-06, 10-12, 10-23, 04-12)."""
from __future__ import annotations

import calendar
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.money import gs
from api.src.employee_accounts.schemas import BatchMovementCreate, MovementCreate, TIPOS_VALIDOS


_DEFAULT_SIGNO = {
    "anticipo": "debito",
    "consumo": "debito",
    "tercero": "debito",
    "faltante": "debito",
    "saldo_negativo_anterior": "debito",
    "ips": "debito",
    "descuento_sueldo": "debito",
    "sobrante": "credito",
    "sueldo": "credito",
    "bonificacion": "credito",
    "saldo_cobrar": "credito",
}


def hoy_py() -> date:
    return datetime.now(ZoneInfo("America/Asuncion")).date()


# Una anulación deja el original (anulado=true) y su contramovimiento (anulado=false,
# con contramovimiento_id). Ambos quedan fuera de saldos: si no, se restaba dos veces.
_VIGENTE = "anulado = false AND contramovimiento_id IS NULL"


def compute_installments(monto: int, cuotas: int) -> list[int]:
    """Regla 10-03 (exacta legacy):
    Cuota = monto / n truncado a multiplos de 10.000; la primera lleva el resto.
    Todos enteros y sum(result) == monto.
    Ej.: 4.101.067 / 4 -> [1.041.067, 1.020.000, 1.020.000, 1.020.000].
         2.503.250 / 5 -> [503.250, 500.000, 500.000, 500.000, 500.000].
    """
    m = int(gs(monto))
    n = max(1, int(cuotas))
    if n == 1:
        return [m]
    base = (m // n // 10000) * 10000
    if base <= 0:
        base = m // n
    primera = m - base * (n - 1)
    return [primera] + [base] * (n - 1)


def add_months(d: date, months: int) -> date:
    """Suma meses respetando ultimo dia de mes."""
    m_idx = (d.month - 1) + months
    year = d.year + m_idx // 12
    month = (m_idx % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def date_to_ym(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def validate_vencimiento_not_too_old(venc: date, today: Optional[date] = None) -> None:
    """Regla 10-02: no se admite vencimiento anterior a hoy menos 10 dias."""
    ref = today or hoy_py()
    if venc < (ref - timedelta(days=10)):
        raise ValueError(
            f"Fecha de vencimiento {venc.isoformat()} no puede ser anterior a {(ref - timedelta(days=10)).isoformat()} (regla 10 dias)."
        )


async def _ensure_open_period(db: AsyncSession, company_id: str, periodo_ym: str) -> str:
    """Devuelve periodo_id; rechaza si el periodo esta cerrado (10-03, 10-11)."""
    row = (await db.execute(
        text("SELECT id, estado FROM payroll_periods WHERE company_id = :cid AND periodo_ym = :ym"),
        {"cid": company_id, "ym": periodo_ym},
    )).first()
    if row:
        if row.estado == "cerrado":
            raise ValueError(f"El período de nómina {periodo_ym} ya está cerrado.")
        return str(row.id)
    year, month = int(periodo_ym[:4]), int(periodo_ym[5:7])
    last_day = calendar.monthrange(year, month)[1]
    f_ini = date(year, month, 1)
    f_fin = date(year, month, last_day)
    pid = uuid.uuid4()
    await db.execute(
        text("""
            INSERT INTO payroll_periods (id, company_id, periodo_ym, nombre, fecha_inicio, fecha_fin, estado)
            VALUES (:id, :cid, :ym, :nom, :fini, :ffin, 'abierto')
            ON CONFLICT (company_id, periodo_ym) DO NOTHING
        """),
        {"id": str(pid), "cid": company_id, "ym": periodo_ym, "nom": periodo_ym, "fini": f_ini, "ffin": f_fin},
    )
    row2 = (await db.execute(
        text("SELECT id, estado FROM payroll_periods WHERE company_id = :cid AND periodo_ym = :ym"),
        {"cid": company_id, "ym": periodo_ym},
    )).first()
    if row2 and row2.estado == "cerrado":
        raise ValueError(f"El período de nómina {periodo_ym} ya está cerrado.")
    return str(row2.id) if row2 else str(pid)


async def fecha_en_periodo_abierto(db: AsyncSession, company_id: str, d: date) -> date:
    """La misma fecha o, si su mes ya se liquidó, el primer día del próximo mes abierto."""
    while (await db.execute(
        text("SELECT 1 FROM payroll_periods WHERE company_id = :cid AND periodo_ym = :ym AND estado = 'cerrado'"),
        {"cid": str(company_id), "ym": date_to_ym(d)},
    )).first():
        d = add_months(d.replace(day=1), 1)
    return d


async def list_employees(db: AsyncSession, company_id: str) -> list[dict]:
    """Padrón de funcionarios; primero los que tuvieron movimientos en los últimos 90 días."""
    rows = (await db.execute(text("""
        SELECT e.codigo, e.nombre, e.cedula,
               EXISTS (SELECT 1 FROM employee_account_movements m WHERE m.company_id = e.company_id
                         AND m.employee_codigo = e.codigo AND m.fecha >= CURRENT_DATE - 90) AS reciente
        FROM employees e WHERE e.company_id = :cid AND e.activo
        ORDER BY reciente DESC, e.nombre"""), {"cid": str(company_id)})).mappings().all()
    return [dict(r) for r in rows]


async def get_employee(db: AsyncSession, company_id: str, codigo: str, solo_activo: bool = True) -> Optional[dict]:
    r = (await db.execute(
        text("SELECT codigo, nombre, cedula FROM employees WHERE company_id = :cid AND codigo = :cod AND (activo OR NOT :solo)"),
        {"cid": str(company_id), "cod": codigo, "solo": solo_activo})).mappings().first()
    return dict(r) if r else None


async def completar_persona(db: AsyncSession, company_id: str, data: MovementCreate) -> None:
    """Código, nombre y cédula salen del padrón: sin cédula, SueldOK recibiría a la misma persona dos veces."""
    if not data.employee_codigo:
        return
    p = await get_employee(db, company_id, data.employee_codigo.strip())
    if not p:
        raise ValueError(f"No hay un funcionario activo con el código {data.employee_codigo.strip()}. Si es nuevo, agregalo primero.")
    data.employee_codigo, data.employee_nombre, data.cedula = p["codigo"], p["nombre"], p["cedula"]


async def get_employee_by_user(db: AsyncSession, company_id: str, user_id: str) -> Optional[dict]:
    """Funcionario de un usuario: por el padrón o por su ficha de vendedor o cobrador."""
    r = (await db.execute(text("""
        SELECT codigo, nombre, cedula FROM employees
        WHERE company_id = :cid AND (user_id = :uid OR codigo IN (
            SELECT funcionario_codigo FROM sales_reps WHERE company_id = :cid AND user_id = :uid))
        ORDER BY activo DESC, (user_id = :uid) DESC NULLS LAST, codigo DESC LIMIT 1"""), {"cid": str(company_id), "uid": str(user_id)})).mappings().first()
    return dict(r) if r else None


async def padron(db: AsyncSession, company_id: str) -> list[dict]:
    """Todo el personal con su cargo, sucursal y depósito, y lo que hizo en los últimos 90 días (11-07)."""
    rows = (await db.execute(text("""
        SELECT e.codigo, e.nombre, e.cedula, e.activo, e.cargo, e.sucursal, e.warehouse_id, w.nombre AS deposito, e.vinculo, e.telefono, e.fecha_ingreso,
               EXISTS (SELECT 1 FROM users u WHERE u.id = e.user_id AND u.activo) AS usuario,
               EXISTS (SELECT 1 FROM sales_reps s WHERE s.company_id = e.company_id AND s.funcionario_codigo = e.codigo AND s.activo AND s.rol = 'vendedor') AS vendedor,
               e.user_id IN (SELECT cobrador_id FROM route_sessions WHERE company_id = :cid AND fecha >= CURRENT_DATE - 90) AS cobrador,
               e.user_id IN (SELECT chofer_id FROM trips WHERE company_id = :cid AND fecha >= CURRENT_DATE - 90 AND chofer_id IS NOT NULL) AS chofer,
               e.user_id IN (SELECT ayudante_id FROM trips WHERE company_id = :cid AND fecha >= CURRENT_DATE - 90 AND ayudante_id IS NOT NULL) AS ayudante
        FROM employees e LEFT JOIN warehouses w ON w.id = e.warehouse_id
        WHERE e.company_id = :cid ORDER BY e.activo DESC, e.nombre"""), {"cid": str(company_id)})).mappings()
    tareas = ("vendedor", "cobrador", "chofer", "ayudante")
    return [{k: v for k, v in r.items() if k not in tareas} | {"tareas": [t for t in tareas if r[t]]} for r in rows]


async def _cedula_libre(db: AsyncSession, company_id: str, cedula: Optional[str], codigo: str) -> None:
    """Como en el legacy, dos personas activas no comparten cédula. Se compara sin puntos ni espacios."""
    if not cedula:
        return
    otro = (await db.execute(text("""
        SELECT codigo, nombre FROM employees WHERE company_id = :cid AND activo AND codigo <> :cod
          AND regexp_replace(cedula, '\\W', '', 'g') = regexp_replace(:ci, '\\W', '', 'g') LIMIT 1"""),
        {"cid": str(company_id), "cod": codigo, "ci": cedula})).first()
    if otro:
        raise ValueError(f"La cédula {cedula} ya es de {otro.nombre} (código {otro.codigo})")


def _limpios(datos: dict) -> dict:
    return {k: (v.strip() or None) if isinstance(v, str) else v for k, v in datos.items()}


async def create_employee(db: AsyncSession, company_id: str, datos: dict) -> dict:
    datos = _limpios(datos)
    await _cedula_libre(db, company_id, datos.get("cedula"), datos["codigo"])
    r = (await db.execute(text(f"""
        INSERT INTO employees (company_id, {', '.join(datos)}) VALUES (:cid, {', '.join(':' + k for k in datos)})
        ON CONFLICT (company_id, codigo) DO NOTHING RETURNING codigo, nombre, cedula"""), {"cid": str(company_id), **datos})).mappings().first()
    if not r:
        raise ValueError(f"Ya hay un funcionario con el código {datos['codigo']}")
    return dict(r)


async def update_employee(db: AsyncSession, company_id: str, codigo: str, datos: dict) -> None:
    datos = _limpios(datos)
    actual = await get_employee(db, company_id, codigo, solo_activo=False)
    if not actual:
        raise LookupError(f"No hay un funcionario con el código {codigo}")
    if datos.get("activo", True):
        await _cedula_libre(db, company_id, datos.get("cedula", actual["cedula"]), codigo)
    if datos:
        await db.execute(text(f"UPDATE employees SET {', '.join(f'{k} = :{k}' for k in datos)} WHERE company_id = :cid AND codigo = :cod"),
                         {"cid": str(company_id), "cod": codigo, **datos})


async def create_movement(
    db: AsyncSession,
    company_id: str,
    data: MovementCreate,
    created_by: Optional[str] = None,
    skip_venc_check: bool = False,
    liquidation_id: Optional[str] = None,
) -> dict:
    """Crea movimiento (o plan de cuotas) en employee_account_movements y devuelve comprobante."""
    if data.tipo not in TIPOS_VALIDOS:
        raise ValueError(f"Tipo inválido: {data.tipo}. Válidos: {', '.join(TIPOS_VALIDOS)}")
    if not (data.employee_user_id or data.employee_codigo or data.cedula):
        raise ValueError("Debe identificar al funcionario por employee_user_id, employee_codigo o cedula.")

    signo = (data.signo or _DEFAULT_SIGNO.get(data.tipo, "debito")).lower()
    if signo not in ("debito", "credito"):
        raise ValueError("signo debe ser 'debito' o 'credito'")

    hoy = hoy_py()
    fecha_mov = data.fecha or hoy
    primer_venc = data.fecha_vencimiento or fecha_mov
    if not skip_venc_check and data.tipo in ("anticipo", "consumo", "tercero"):
        validate_vencimiento_not_too_old(primer_venc, today=hoy)

    cuotas_montos = compute_installments(data.monto, data.cuotas)
    plan_id = str(uuid.uuid4()) if data.cuotas > 1 else None
    created_rows: list[dict] = []

    for idx, monto_cuota in enumerate(cuotas_montos, start=1):
        venc = add_months(primer_venc, idx - 1)
        ym = date_to_ym(venc)
        periodo_id = await _ensure_open_period(db, company_id, ym)
        concepto_cuota = (
            f"{data.concepto}-Cuota #{idx} de {data.cuotas}"
            if data.cuotas > 1
            else data.concepto
        )
        mid = str(uuid.uuid4())
        await db.execute(
            text("""
                INSERT INTO employee_account_movements
                    (id, company_id, employee_user_id, employee_codigo, employee_nombre, cedula,
                     tipo, signo, monto, route_session_id, liquidation_id, concepto, referencia, tercero_nombre,
                     periodo_id, periodo_ym, fecha, fecha_vencimiento, cuota_numero, cuota_total, plan_id,
                     cerrado, anulado, sueldok_synced, sueldok_sync_status, created_by)
                VALUES
                    (:id, :cid, :euid, :ecod, :enom, :ci,
                     :tipo, :signo, :monto, :rsid, :liq, :conc, :ref, :terc,
                     :pid, :ym, :fecha, :fvenc, :cn, :ct, :plan,
                     false, false, false, 'pendiente', :cby)
            """),
            {
                "id": mid,
                "cid": company_id,
                "euid": data.employee_user_id,
                "ecod": data.employee_codigo,
                "enom": data.employee_nombre,
                "ci": data.cedula,
                "tipo": data.tipo,
                "signo": signo,
                "monto": monto_cuota,
                "rsid": data.route_session_id,
                "liq": liquidation_id,
                "conc": concepto_cuota,
                "ref": data.referencia,
                "terc": data.tercero_nombre,
                "pid": periodo_id,
                "ym": ym,
                "fecha": fecha_mov,
                "fvenc": venc,
                "cn": idx,
                "ct": data.cuotas,
                "plan": plan_id,
                "cby": created_by,
            },
        )
        created_rows.append({
            "id": mid,
            "periodo_ym": ym,
            "fecha_vencimiento": venc.isoformat(),
            "cuota": f"{idx}/{data.cuotas}",
            "monto": monto_cuota,
            "concepto": concepto_cuota,
            "signo": signo,
            "tipo": data.tipo,
        })

    await db.flush()
    return {
        "plan_id": plan_id,
        "monto_total": int(gs(data.monto)),
        "cuotas": data.cuotas,
        "movimientos": created_rows,
        "comprobante": {
            "fecha": fecha_mov.isoformat(),
            "funcionario_codigo": data.employee_codigo,
            "funcionario_nombre": data.employee_nombre,
            "cedula": data.cedula,
            "tipo": data.tipo,
            "signo": signo,
            "tercero_nombre": data.tercero_nombre,
            "referencia": data.referencia,
            "total_gs": int(gs(data.monto)),
            "plan_cuotas": created_rows,
            "firmas": ["Hecho por", "Autorizado por", "Recibí conforme"],
        },
    }


async def create_movements_batch(
    db: AsyncSession,
    company_id: str,
    batch: BatchMovementCreate,
    created_by: Optional[str] = None,
) -> dict:
    results = []
    for item in batch.items:
        await completar_persona(db, company_id, item)
        results.append(await create_movement(db, company_id, item, created_by=created_by))
    return {"creados": len(results), "items": results}


async def cancel_movement(
    db: AsyncSession,
    company_id: str,
    movement_id: str,
    motivo: str,
    user_id: str,
) -> dict:
    """Regla 10-06: anulación con contramovimiento sin pisar el monto original."""
    if not (motivo or "").strip():
        raise ValueError("El motivo de anulación es obligatorio.")

    row = (await db.execute(
        text("""
            SELECT id, employee_user_id, employee_codigo, employee_nombre, cedula,
                   tipo, signo, monto, route_session_id, concepto, referencia, tercero_nombre,
                   periodo_id, periodo_ym, fecha, fecha_vencimiento, cerrado, anulado
            FROM employee_account_movements
            WHERE id = :id AND company_id = :cid
        """),
        {"id": movement_id, "cid": company_id},
    )).first()
    if not row:
        raise ValueError("Movimiento no encontrado.")
    if row.cerrado:
        raise ValueError("No se puede anular un movimiento de un período ya cerrado.")
    if row.anulado:
        raise ValueError("El movimiento ya está anulado.")

    contra_id = str(uuid.uuid4())
    contra_signo = "credito" if row.signo == "debito" else "debito"
    now_utc = datetime.now(timezone.utc)

    await db.execute(
        text("""
            INSERT INTO employee_account_movements
                (id, company_id, employee_user_id, employee_codigo, employee_nombre, cedula,
                 tipo, signo, monto, route_session_id, concepto, referencia, tercero_nombre,
                 periodo_id, periodo_ym, fecha, fecha_vencimiento, cuota_numero, cuota_total,
                 cerrado, anulado, contramovimiento_id, sueldok_synced, sueldok_sync_status, created_by)
            VALUES
                (:id, :cid, :euid, :ecod, :enom, :ci,
                 :tipo, :signo, :monto, :rsid, :conc, :ref, :terc,
                 :pid, :ym, :fecha, :fvenc, 1, 1,
                 false, false, :orig_id, false, 'pendiente', :cby)
        """),
        {
            "id": contra_id,
            "cid": company_id,
            "euid": row.employee_user_id,
            "ecod": row.employee_codigo,
            "enom": row.employee_nombre,
            "ci": row.cedula,
            "tipo": row.tipo,
            "signo": contra_signo,
            "monto": int(row.monto),
            "rsid": row.route_session_id,
            "conc": f"Anulación: {motivo.strip()} (orig: {row.concepto or ''})"[:300],
            "ref": row.referencia,
            "terc": row.tercero_nombre,
            "pid": row.periodo_id,
            "ym": row.periodo_ym,
            "fecha": hoy_py(),
            "fvenc": row.fecha_vencimiento,
            "orig_id": str(row.id),
            "cby": user_id,
        },
    )
    await db.execute(
        text("""
            UPDATE employee_account_movements
            SET anulado = true, anulado_por = :uid, anulado_motivo = :mot,
                anulado_at = :at, contramovimiento_id = :cid_contra
            WHERE id = :id AND company_id = :cid
        """),
        {"uid": user_id, "mot": motivo.strip(), "at": now_utc, "cid_contra": contra_id, "id": str(row.id), "cid": company_id},
    )
    await db.flush()
    return {
        "movement_id": str(row.id),
        "contramovimiento_id": contra_id,
        "monto_original_preservado": int(row.monto),
        "signo_contra": contra_signo,
        "anulado": True,
        "motivo": motivo.strip(),
    }


async def list_movements(
    db: AsyncSession,
    company_id: str,
    periodo_ym: Optional[str] = None,
    employee_codigo: Optional[str] = None,
    cedula: Optional[str] = None,
    tipo: Optional[str] = None,
    cerrado: Optional[bool] = None,
    tercero_nombre: Optional[str] = None,
    include_anulados: bool = False,
    limit: int = 500,
) -> list[dict]:
    conds = ["company_id = :cid"]
    params: dict = {"cid": company_id, "lim": limit}
    if not include_anulados:
        conds.append(_VIGENTE)
    if periodo_ym:
        conds.append("periodo_ym = :ym")
        params["ym"] = periodo_ym
    if employee_codigo:
        conds.append("employee_codigo = :ecod")
        params["ecod"] = employee_codigo
    if cedula:
        conds.append("cedula = :ci")
        params["ci"] = cedula
    if tipo:
        conds.append("tipo = :tipo")
        params["tipo"] = tipo
    if cerrado is not None:
        conds.append("cerrado = :cerr")
        params["cerr"] = cerrado
    if tercero_nombre:
        conds.append("tercero_nombre ILIKE :terc")
        params["terc"] = f"%{tercero_nombre}%"

    rows = (await db.execute(
        text(f"""
            SELECT id, employee_user_id, employee_codigo, employee_nombre, cedula,
                   tipo, signo, monto, periodo_ym, fecha, fecha_vencimiento,
                   cuota_numero, cuota_total, plan_id, route_session_id,
                   concepto, referencia, tercero_nombre, cerrado, anulado,
                   anulado_motivo, contramovimiento_id, sueldok_sync_status,
                   sueldok_synced, sueldok_error, created_at
            FROM employee_account_movements
            WHERE {' AND '.join(conds)}
            ORDER BY COALESCE(fecha_vencimiento, fecha) DESC, created_at DESC
            LIMIT :lim
        """),
        params,
    )).mappings().all()
    out = []
    for r in rows:
        d = dict(r)
        d["id"] = str(d["id"])
        for k in ("employee_user_id", "plan_id", "route_session_id", "contramovimiento_id"):
            if d.get(k) is not None:
                d[k] = str(d[k])
        for k in ("fecha", "fecha_vencimiento", "created_at"):
            if d.get(k) is not None:
                d[k] = d[k].isoformat()
        d["monto"] = int(d["monto"] or 0)
        out.append(d)
    return out


async def get_employee_statement(
    db: AsyncSession,
    company_id: str,
    employee_codigo: Optional[str] = None,
    cedula: Optional[str] = None,
    periodo_ym: Optional[str] = None,
    solo_pendientes: bool = False,
) -> dict:
    """Regla 10-23: extracto por funcionario y período (débitos, créditos, saldo neto)."""
    if not (employee_codigo or cedula):
        raise ValueError("Indique employee_codigo o cedula.")
    movs = await list_movements(
        db,
        company_id,
        periodo_ym=periodo_ym,
        employee_codigo=employee_codigo,
        cedula=cedula,
        cerrado=False if solo_pendientes else None,
        include_anulados=False,
        limit=2000,
    )
    total_debitos = sum(m["monto"] for m in movs if m["signo"] == "debito")
    total_creditos = sum(m["monto"] for m in movs if m["signo"] == "credito")
    por_tipo: dict[str, int] = {}
    for m in movs:
        signed = m["monto"] if m["signo"] == "debito" else -m["monto"]
        por_tipo[m["tipo"]] = por_tipo.get(m["tipo"], 0) + signed
    return {
        "employee_codigo": employee_codigo,
        "cedula": cedula,
        "periodo_ym": periodo_ym,
        "cantidad": len(movs),
        "total_debitos_gs": total_debitos,
        "total_creditos_gs": total_creditos,
        "saldo_neto_descontar_gs": total_debitos - total_creditos,
        "por_tipo": por_tipo,
        "movimientos": movs,
    }


async def get_period_summary(
    db: AsyncSession,
    company_id: str,
    periodo_ym: str,
    solo_pendientes: bool = True,
) -> dict:
    """Regla 10-23: situación del mes agrupada por funcionario."""
    cerr_filter = "AND cerrado = false" if solo_pendientes else ""
    rows = (await db.execute(
        text(f"""
            SELECT
                COALESCE(employee_codigo, '') AS employee_codigo,
                COALESCE(MAX(employee_nombre), '') AS employee_nombre,
                COALESCE(MAX(cedula), '') AS cedula,
                COUNT(*) AS filas,
                COALESCE(SUM(CASE WHEN tipo='anticipo' AND signo='debito' THEN monto ELSE 0 END), 0) AS anticipos_gs,
                COALESCE(SUM(CASE WHEN tipo='faltante' AND signo='debito' THEN monto ELSE 0 END), 0) AS faltantes_gs,
                COALESCE(SUM(CASE WHEN tipo='sobrante' AND signo='credito' THEN monto ELSE 0 END), 0) AS sobrantes_gs,
                COALESCE(SUM(CASE WHEN tipo='consumo' AND signo='debito' THEN monto ELSE 0 END), 0) AS consumos_gs,
                COALESCE(SUM(CASE WHEN tipo='tercero' AND signo='debito' THEN monto ELSE 0 END), 0) AS terceros_gs,
                COALESCE(SUM(CASE WHEN tipo='saldo_negativo_anterior' AND signo='debito' THEN monto ELSE 0 END), 0) AS saldo_anterior_gs,
                COALESCE(SUM(CASE WHEN signo='debito' THEN monto ELSE 0 END), 0) AS total_debitos_gs,
                COALESCE(SUM(CASE WHEN signo='credito' THEN monto ELSE 0 END), 0) AS total_creditos_gs
            FROM employee_account_movements
            WHERE company_id = :cid
              AND periodo_ym = :ym
              AND {_VIGENTE}
              {cerr_filter}
            GROUP BY COALESCE(employee_codigo, ''), CASE WHEN employee_codigo IS NULL THEN COALESCE(cedula, employee_user_id::text) END
            ORDER BY total_debitos_gs DESC
        """),
        {"cid": company_id, "ym": periodo_ym},
    )).mappings().all()
    items = []
    tot_filas = 0
    tot_deb = 0
    tot_cred = 0
    for r in rows:
        deb = int(r["total_debitos_gs"] or 0)
        cred = int(r["total_creditos_gs"] or 0)
        filas = int(r["filas"] or 0)
        tot_filas += filas
        tot_deb += deb
        tot_cred += cred
        items.append({
            "employee_codigo": r["employee_codigo"],
            "employee_nombre": r["employee_nombre"],
            "cedula": r["cedula"],
            "filas": filas,
            "anticipos_gs": int(r["anticipos_gs"] or 0),
            "faltantes_gs": int(r["faltantes_gs"] or 0),
            "sobrantes_gs": int(r["sobrantes_gs"] or 0),
            "consumos_gs": int(r["consumos_gs"] or 0),
            "terceros_gs": int(r["terceros_gs"] or 0),
            "saldo_anterior_gs": int(r["saldo_anterior_gs"] or 0),
            "total_debitos_gs": deb,
            "total_creditos_gs": cred,
            "saldo_neto_gs": deb - cred,
        })
    return {
        "periodo_ym": periodo_ym,
        "solo_pendientes": solo_pendientes,
        "funcionarios": len(items),
        "total_filas": tot_filas,
        "total_debitos_gs": tot_deb,
        "total_creditos_gs": tot_cred,
        "saldo_neto_gs": tot_deb - tot_cred,
        "items": items,
    }


async def get_terceros_summary(db: AsyncSession, company_id: str, periodo_ym: str) -> dict:
    """Resumen de descuentos a favor de terceros (CREDIPORA, VALE EXTRA, CANTINA, etc.)."""
    rows = (await db.execute(
        text(f"""
            SELECT COALESCE(NULLIF(trim(tercero_nombre), ''), 'SIN_TERCERO') AS tercero,
                   COUNT(*) AS cantidad,
                   COUNT(DISTINCT COALESCE(NULLIF(cedula, ''), employee_codigo)) AS funcionarios,
                   COALESCE(SUM(CASE WHEN signo='debito' THEN monto ELSE -monto END), 0) AS total_gs
            FROM employee_account_movements
            WHERE company_id = :cid
              AND periodo_ym = :ym
              AND {_VIGENTE}
              AND (tipo = 'tercero' OR NULLIF(trim(tercero_nombre), '') IS NOT NULL)
            GROUP BY 1
            ORDER BY total_gs DESC
        """),
        {"cid": company_id, "ym": periodo_ym},
    )).mappings().all()
    items = [
        {
            "tercero": r["tercero"],
            "cantidad": int(r["cantidad"] or 0),
            "funcionarios": int(r["funcionarios"] or 0),
            "total_gs": int(r["total_gs"] or 0),
        }
        for r in rows
    ]
    return {"periodo_ym": periodo_ym, "total_gs": sum(i["total_gs"] for i in items), "items": items}


async def get_balances(db: AsyncSession, company_id: str) -> dict:
    """Saldo por persona: todo lo no cerrado de todos los períodos (incluye cuotas futuras)."""
    rows = (await db.execute(
        text(f"""
            SELECT
                COALESCE(employee_codigo, '') AS employee_codigo,
                COALESCE(MAX(employee_nombre), '') AS employee_nombre,
                COALESCE(MAX(cedula), '') AS cedula,
                COALESCE(SUM(CASE WHEN signo='debito' THEN monto ELSE -monto END), 0) AS saldo_gs,
                COUNT(*) AS filas,
                MIN(periodo_ym) AS desde_ym,
                MAX(periodo_ym) AS hasta_ym
            FROM employee_account_movements
            WHERE company_id = :cid AND cerrado = false AND {_VIGENTE}
            GROUP BY COALESCE(employee_codigo, ''), CASE WHEN employee_codigo IS NULL THEN COALESCE(cedula, employee_user_id::text) END
            ORDER BY saldo_gs DESC
        """),
        {"cid": company_id},
    )).mappings().all()
    items = [{**dict(r), "saldo_gs": int(r["saldo_gs"] or 0), "filas": int(r["filas"] or 0)} for r in rows]
    return {"saldo_total_gs": sum(i["saldo_gs"] for i in items), "items": items}
