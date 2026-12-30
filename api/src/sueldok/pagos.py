"""Pago de lo que SueldOK aprueba: sueldos, aguinaldo, liquidaciones y anticipos.

Circuito: planilla -> órdenes por medio de pago -> pago -> aviso a SueldOK. Asientos iguales a los del sistema anterior:
2142 y 2147 contra el banco, y la liquidación por concepto.
"""

import json
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

from sqlalchemy import text

from api.src.common.money import gs
from api.src.employee_accounts import service as cuentas
from api.src.employee_accounts.schemas import MovementCreate
from api.src.financial.schemas import BankTransactionCreate
from api.src.financial.service import create_bank_transaction
from api.src.integrated_finance import libro
from api.src.sueldok import service as sk

OVERVIEW = "/http/api/intelimarket/overview"
MEDIOS = {"transferencia": "bank_transfer", "efectivo": "cash", "cheque": "check"}
RETENCION = "ret:"  # clave de un depósito a un juzgado o a un tercero
_ent = lambda v: int(gs(v or 0))


async def _q(db, sql, **p):
    return await db.execute(text(sql), p)


def _medio(p: dict) -> str:
    m = str(p.get("medio") or "").lower()
    if "cheque" in m:
        return "cheque"
    return "transferencia" if p["banco"] and p["cuenta"] and "efectivo" not in m else "efectivo"


def _persona(it: dict, monto) -> dict:
    return {"nombre": it.get("nombre") or "", "cedula": str(it.get("ci") or ""), "banco": (it.get("bank") or "").strip(),
            "cuenta": str(it.get("bankAccount") or it.get("accountNumber") or "").strip(), "medio": it.get("paymentMethod"), "monto": _ent(monto)}


def _vence_ips(ym: str) -> date:
    return cuentas.add_months(date.fromisoformat(f"{ym}-12"), 1)


# ── Qué hay para pagar ──────────────────────────────────────────────────────

async def _sueldos(db, cid, ym: str) -> dict:
    per = (await _q(db, "SELECT estado, sueldok_response FROM payroll_periods WHERE company_id = :c AND periodo_ym = :ym", c=cid, ym=ym)).first()
    cierre = per and per.sueldok_response
    if not per or per.estado != "cerrado" or not (cierre or {}).get("sueldos_a_pagar"):
        raise ValueError(f"Primero hay que cerrar el mes {ym} con la planilla de SueldOK")
    plan = (await sk._llamar_sueldok("GET", OVERVIEW, params={"periodo": ym})).get("approvedPayroll") or {}
    if plan.get("periodo") != ym or plan.get("type", "monthly") != "monthly" or plan.get("status") not in ("approved", "paid"):
        raise ValueError(f"SueldOK no tiene aprobada la planilla de {ym}")
    # el neto se toma como en el cierre: el más próximo
    personas = [_persona(it, round(it.get("totalNet") or 0)) for it in plan.get("items") or [] if round(it.get("totalNet") or 0) > 0]
    total = sum(p["monto"] for p in personas)
    if total != _ent(cierre["sueldos_a_pagar"]):
        raise ValueError(f"La planilla de SueldOK suma {total} y el mes se cerró con {_ent(cierre['sueldos_a_pagar'])}: cambió después del cierre")
    return {"concepto": f"Sueldos {ym}", "personas": personas, "cuenta": "2142", "sueldok_tipo": "payroll", "sueldok_id": plan["id"]}


async def _aguinaldo(db, cid, anio: str) -> dict:
    ag = (await sk._llamar_sueldok("GET", OVERVIEW)).get("approvedAguinaldo") or {}
    if str(ag.get("year")) != anio:
        raise ValueError(f"SueldOK no tiene aprobado el aguinaldo de {anio}")
    return {"concepto": f"Aguinaldo {anio}", "personas": [_persona(i, i.get("aguinaldoAmount")) for i in ag.get("items") or [] if _ent(i.get("aguinaldoAmount"))],
            "cuenta": "2147", "sueldok_tipo": None, "sueldok_id": ag.get("id")}  # SueldOK no recibe aviso de pago del aguinaldo


async def _funcionario(db, cid, ci) -> dict:
    # a quien se liquida ya se lo puede haber dado de baja en el padrón
    for e in (await _q(db, "SELECT codigo, nombre, cedula FROM employees WHERE company_id = :c AND cedula IS NOT NULL ORDER BY activo DESC, created_at DESC", c=cid)).mappings():
        if sk._solo_digitos(e["cedula"]) == sk._solo_digitos(ci) != "":
            return dict(e)
    raise ValueError(f"La cédula {ci} no está en el padrón de funcionarios")


def lineas_liquidacion(liq: dict) -> list:
    """Cuentas de las liquidaciones de 2026. Un preaviso negativo es el que se le descuenta a quien no avisó."""
    n = lambda k: round(liq.get(k) or 0)
    nombre, desc = liq.get("nombre"), n("descuentoComercial") + n("descuentoAnticipos") + n("descuentosVarios")
    lineas = [("4222", "debe", n("proporcionalSalario"), f"Salario {nombre}, liquidación"), ("4229", "debe", n("vacaciones"), f"Vacaciones {nombre}, liquidación"),
              ("4226", "debe", n("preaviso") + n("indemnizacion"), f"Preaviso e indemnización {nombre}, liquidación"),
              ("2147", "debe", n("aguinaldo"), f"Aguinaldo proporcional {nombre}, liquidación"), ("2141", "haber", n("proporcionalIps"), f"IPS {nombre}, liquidación"),
              ("1131", "haber", desc, f"Descuentos {nombre}, liquidación")]
    dif = sum(m if t == "debe" else -m for _, t, m, _ in lineas) - n("montoNeto")
    if dif:
        raise ValueError(f"La liquidación de {nombre} tiene {-dif} sin concepto: revisala en SueldOK")
    return [x for x in lineas if x[2]]


async def _liquidacion(db, cid, clave: str) -> dict:
    ov = await sk._llamar_sueldok("GET", OVERVIEW)
    liq = next((x for x in ov.get("liquidations") or [] if x["id"] == clave), None)
    if not liq:
        raise ValueError("Esa liquidación ya no está en SueldOK")
    if round(liq.get("montoNeto") or 0) < 0:
        raise ValueError(f"La liquidación de {liq['nombre']} da negativa: no hay nada que pagar")
    lineas = lineas_liquidacion(liq)
    emp = await _funcionario(db, cid, liq.get("ci"))
    movs = (await _q(db, f"""SELECT id::text, CASE WHEN signo = 'debito' THEN monto ELSE -monto END AS m FROM employee_account_movements
                            WHERE company_id = :c AND employee_codigo = :e AND NOT cerrado AND {cuentas._VIGENTE}""", c=cid, e=emp["codigo"])).all()
    debe, desc = sum(int(m.m) for m in movs), sum(x[2] for x in lineas if x[0] == "1131")
    if debe != desc:
        raise ValueError(f"{liq['nombre']} debe {debe} en la cuenta del personal y la liquidación le descuenta {desc}: corregilo en SueldOK")
    return {"concepto": f"Liquidación final {liq['nombre']}", "personas": [_persona(liq, liq.get("montoNeto"))], "lineas": lineas,
            "movimientos": [m.id for m in movs], "sueldok_tipo": "liquidation", "sueldok_id": clave}


async def _eventos() -> list[dict]:
    r = await sk._llamar_sueldok("GET", "/http/api/financial/pending-disbursements", params={"limit": 500})
    return [e for e in r.get("events") or [] if e.get("entityType") in ("advance", "loan")]


async def _retenciones(db, cid) -> list[dict]:
    """Embargos y convenios con terceros que la planilla del mes abierto le retiene a cada uno: la empresa los deposita.

    Como en el sistema anterior, el depósito va contra Anticipos al personal (1131) y el cierre del mes lo descuenta."""
    ym = (await _q(db, "SELECT min(periodo_ym) FROM payroll_periods WHERE company_id = :c AND estado <> 'cerrado'", c=cid)).scalar()
    if not ym:
        return []
    plan = (await sk._llamar_sueldok("GET", OVERVIEW, params={"periodo": ym})).get("approvedPayroll") or {}
    if plan.get("periodo") != ym or plan.get("type", "monthly") != "monthly" or plan.get("status") not in ("approved", "paid"):
        return []
    return [r for it in plan.get("items") or [] for r in retenciones_de(it, plan, ym)]


def retenciones_de(it: dict, plan: dict, ym: str) -> list[dict]:
    ci = sk._solo_digitos(it.get("ci"))
    suyas = lambda k: [x for x in plan.get(k) or [] if sk._solo_digitos(x.get("ci")) == ci and x.get("status") == "active"]
    fila = lambda que, para, clave, monto, dato: {"clave": f"{RETENCION}{ym}:{ci}:{clave}", "ym": ym, "ci": it.get("ci"), "nombre": it.get("nombre") or "",
                                                  "concepto": f"{que} {it.get('nombre') or ''} {ym}", "para": para, "dato": dato, "monto": monto}
    r = []
    if _ent(it.get("judicialDeduction")):
        j = suyas("judicialDeductions")
        r.append(fila("Retención judicial", ", ".join(x["courtName"] for x in j if x.get("courtName")) or "Juzgado", "judicial", _ent(it["judicialDeduction"]),
                      ", ".join(f"Exp. {x['causeNumber']}" for x in j if x.get("causeNumber")) or "Ver oficio"))
    otros = suyas("otherDeductions")
    # solo lo que es de un tercero con nombre y suma lo descontado; lo demás queda como diferencia para revisar
    if _ent(it.get("otherDeduction")) and otros and all(x.get("thirdPartyName") for x in otros) and sum(_ent(x.get("amount")) for x in otros) == _ent(it["otherDeduction"]):
        r += [fila(f"Descuento {x['thirdPartyName']}", x["thirdPartyName"], x["id"], _ent(x["amount"]), x.get("invoiceReference") or x.get("description") or "Convenio") for x in otros]
    return r


async def _retencion(db, cid, clave: str) -> dict:
    x = next((r for r in await _retenciones(db, cid) if r["clave"] == clave), None)
    if not x:
        raise ValueError("Esa retención ya no está en la planilla aprobada del mes abierto")
    emp = await _funcionario(db, cid, x["ci"])
    vence = (await _q(db, "SELECT fecha_fin FROM payroll_periods WHERE company_id = :c AND periodo_ym = :ym", c=cid, ym=x["ym"])).scalar()
    return {"concepto": x["concepto"], "personas": [{"nombre": emp["nombre"], "cedula": emp["cedula"], "banco": x["para"], "cuenta": x["dato"], "medio": "transferencia",
                                                     "monto": x["monto"], "codigo": emp["codigo"], "cuotas": 1, "vence": vence.isoformat(), "tercero": x["para"]}],
            "cuenta": "1131", "sueldok_tipo": None, "sueldok_id": clave}  # SueldOK no espera aviso


async def _anticipo(db, cid, clave: str) -> dict:
    if clave.startswith(RETENCION):
        return await _retencion(db, cid, clave)
    ev = next((e for e in await _eventos() if e["entityId"] == clave), None)
    if not ev or not ev.get("employee"):
        raise ValueError("Ese anticipo ya no está pendiente en SueldOK")
    e = ev["employee"]
    emp = await _funcionario(db, cid, e.get("ci"))
    cuotas = 1
    if ev["entityType"] == "loan":
        # el evento no trae las cuotas en un campo: SueldOK las escribe en la nota, "Préstamo en cuotas (6 cuotas): ..."
        try:
            cuotas = int(ev["notes"].split("(", 1)[1].split(" ", 1)[0])
        except (KeyError, IndexError, ValueError, AttributeError):
            raise ValueError(f"SueldOK no informa en cuántas cuotas es el préstamo de {emp['nombre']}")
    vacio = lambda v: "" if str(v or "").startswith("No registrad") else v
    p = _persona({"nombre": emp["nombre"], "ci": emp["cedula"], "bank": vacio(e.get("bankName")), "bankAccount": vacio(e.get("accountNumber"))}, ev.get("amount"))
    return {"concepto": f"{'Préstamo' if cuotas > 1 else 'Anticipo'} {emp['nombre']}", "personas": [{**p, "codigo": emp["codigo"], "cuotas": cuotas}],
            "cuenta": "1131", "sueldok_tipo": ev["entityType"], "sueldok_id": clave}


_ARMAR = {"sueldos": _sueldos, "aguinaldo": _aguinaldo, "liquidacion": _liquidacion, "anticipo": _anticipo}


async def listar(db, cid) -> dict:
    """Las órdenes hechas y lo que SueldOK aprobó y todavía no tiene orden."""
    ordenes = [_salida(r) for r in (await _q(db, """SELECT o.*, b.banco, b.numero_cuenta FROM payroll_payment_orders o LEFT JOIN bank_accounts b ON b.id = o.bank_account_id
                                                     WHERE o.company_id = :c ORDER BY o.created_at DESC, o.medio LIMIT 200""", c=cid)).mappings()]
    con_orden = {(r.tipo, r.clave) for r in await _q(db, "SELECT DISTINCT tipo, clave FROM payroll_payment_orders WHERE company_id = :c AND estado <> 'anulada'", c=cid)}
    porpagar, ips = [], []
    for r in await _q(db, """SELECT periodo_ym, sueldok_response AS x FROM payroll_periods WHERE company_id = :c AND estado = 'cerrado'
                             AND sueldok_response->>'sueldos_a_pagar' IS NOT NULL ORDER BY periodo_ym""", c=cid):
        porpagar.append({"tipo": "sueldos", "clave": r.periodo_ym, "concepto": f"Sueldos {r.periodo_ym}", "monto": _ent(r.x["sueldos_a_pagar"])})
        if _vence_ips(r.periodo_ym) >= cuentas.hoy_py() - timedelta(days=15):
            ips.append({"periodo_ym": r.periodo_ym, "monto": _ent(r.x.get("ips_total")), "vence": _vence_ips(r.periodo_ym).isoformat()})
    aviso = None
    try:
        ov, ev = await sk._llamar_sueldok("GET", OVERVIEW), await _eventos()
        ag = ov.get("approvedAguinaldo") or {}
        if ag.get("status") == "approved":
            porpagar.append({"tipo": "aguinaldo", "clave": str(ag["year"]), "concepto": f"Aguinaldo {ag['year']}", "monto": _ent(ag.get("totalAguinaldo"))})
        porpagar += [{"tipo": "liquidacion", "clave": x["id"], "concepto": f"Liquidación final {x.get('nombre')}", "monto": _ent(x.get("montoNeto"))}
                     for x in ov.get("liquidations") or [] if not x.get("payoutConfirmed")]
        porpagar += [{"tipo": "anticipo", "clave": e["entityId"], "concepto": f"{'Préstamo' if e['entityType'] == 'loan' else 'Anticipo'} {(e.get('employee') or {}).get('name', '')}",
                      "monto": _ent(e.get("amount"))} for e in ev]
        porpagar += [{"tipo": "anticipo", "clave": r["clave"], "concepto": r["concepto"], "monto": r["monto"]} for r in await _retenciones(db, cid)]
    except sk.SueldokNoResponde as e:
        aviso = f"{e}. Solo se muestran los sueldos cerrados y las órdenes ya hechas."
    return {"por_pagar": [p for p in porpagar if (p["tipo"], p["clave"]) not in con_orden and p["monto"] >= 0], "ordenes": ordenes, "ips": ips, "aviso": aviso}


def _salida(r) -> dict:
    return {"id": str(r["id"]), "banco": f"{r['banco']} {r['numero_cuenta']}" if r.get("banco") else None, "monto": int(r["monto"]),
            "fecha_pago": r["fecha_pago"].isoformat() if r["fecha_pago"] else None,
            **{k: r[k] for k in ("numero", "tipo", "clave", "medio", "concepto", "personas", "estado", "referencia", "sueldok_estado", "sueldok_error", "motivo_anulacion")}}


# ── Órdenes ─────────────────────────────────────────────────────────────────

async def preparar(db, cid, tipo: str, clave: str, user_id=None) -> list[dict]:
    """Una orden por medio de pago: transferencia, efectivo y cheque."""
    if tipo not in _ARMAR:
        raise ValueError("Tipo de pago desconocido")
    await _q(db, "SELECT pg_advisory_xact_lock(hashtext(:k))", k=f"pago_sueldos:{cid}")
    if (await _q(db, "SELECT 1 FROM payroll_payment_orders WHERE company_id = :c AND tipo = :t AND clave = :k AND estado <> 'anulada'", c=cid, t=tipo, k=clave)).first():
        raise ValueError("Ya tiene órdenes de pago")
    d = await _ARMAR[tipo](db, cid, clave)
    if not d["personas"]:
        raise ValueError("No hay nada que pagar")
    grupos: dict[str, list] = {}
    for p in d["personas"]:
        grupos.setdefault(_medio(p), []).append({k: v for k, v in p.items() if k != "medio"})
    pref = f"PS-{cuentas.hoy_py():%Y%m%d}-"
    n = (await _q(db, "SELECT count(*) FROM payroll_payment_orders WHERE company_id = :c AND numero LIKE :p", c=cid, p=pref + "%")).scalar()
    hechas = []
    for medio, gente in sorted(grupos.items(), reverse=True):
        n += 1
        monto = sum(p["monto"] for p in gente)
        lineas = d.get("lineas") or [(d["cuenta"], "debe", monto, d["concepto"])]
        fila = dict(c=cid, n=f"{pref}{n:03d}", t=tipo, k=clave, m=medio, con=d["concepto"][:300], mo=monto, p=json.dumps(gente), li=json.dumps(lineas),
                    mv=json.dumps(d.get("movimientos") or []), st=d["sueldok_tipo"], si=d["sueldok_id"], se="sin_avisar" if d["sueldok_tipo"] else "no_corresponde", u=user_id)
        await _q(db, """INSERT INTO payroll_payment_orders (company_id, numero, tipo, clave, medio, concepto, monto, personas, lineas, movimientos, sueldok_tipo, sueldok_id, sueldok_estado, created_by)
                        VALUES (:c, :n, :t, :k, :m, :con, :mo, CAST(:p AS jsonb), CAST(:li AS jsonb), CAST(:mv AS jsonb), :st, :si, :se, :u)""", **fila)
        hechas.append({"numero": fila["n"], "medio": medio, "monto": monto, "personas": len(gente)})
    return hechas


async def _orden(db, cid, oid):
    o = (await _q(db, "SELECT * FROM payroll_payment_orders WHERE id = :i AND company_id = :c FOR UPDATE", i=oid, c=cid)).mappings().first()
    if not o:
        raise ValueError("Orden de pago no encontrada")
    return o


async def _banco(db, cid, bank_id, o, fecha, tipo: str, detalle: str):
    await create_bank_transaction(db, str(cid), str(bank_id), BankTransactionCreate(
        fecha=fecha, tipo=tipo, monto=Decimal(int(o["monto"])), descripcion=f"{detalle} {o['numero']}"[:300], referencia=o["numero"], categoria="sueldos"))


async def _ajustar_aguinaldo(db, cid, o, fecha):
    """Lo provisionado en el año (2147) nunca da igual a lo aprobado: la diferencia va a 42221, como hace el legacy al pagarlo."""
    total = (await _q(db, "SELECT sum(monto) FROM payroll_payment_orders WHERE company_id = :c AND tipo = 'aguinaldo' AND clave = :k AND estado <> 'anulada'", c=cid, k=o["clave"])).scalar()
    doc = sk.uuid.uuid5(sk.uuid.NAMESPACE_URL, f"ajuste_aguinaldo:{cid}:{o['clave']}")
    if await libro.existe(db, cid, "ajuste_aguinaldo", str(doc)):
        return
    prov = (await _q(db, """SELECT COALESCE(sum(CASE WHEN e.tipo = 'haber' THEN e.monto ELSE -e.monto END), 0) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id = e.account_id
                            WHERE e.company_id = :c AND a.codigo_legacy = '2147' AND e.origen_legacy IS DISTINCT FROM 'assientohist' AND COALESCE(e.fecha_doc, e.fecha) <= :f""", c=cid, f=fecha)).scalar()
    dif = int(total) - int(prov)
    await libro.asentar(db, cid, "ajuste_aguinaldo", str(doc), fecha, f"Ajuste de provisión, aguinaldo {o['clave']}", [("42221", "debe", dif), ("2147", "haber", dif)])


async def pagar(db, cid, oid, bank_account_id: str | None, fecha: date, referencia: str, user_id=None) -> dict:
    """Registra el pago ya hecho en el banco: no mueve dinero. O queda todo (banco, asiento, cuenta del funcionario) o nada."""
    o = await _orden(db, cid, oid)
    if o["estado"] != "registrada":
        raise ValueError(f"La orden {o['numero']} está {o['estado']}")
    if fecha > cuentas.hoy_py():
        raise ValueError("La fecha de pago no puede ser futura")
    monto = int(o["monto"])
    lineas = [tuple(x) for x in o["lineas"]]
    if monto:
        b = bank_account_id and (await _q(db, "SELECT account_code, moneda FROM bank_accounts WHERE id = :i AND company_id = :c AND activo", i=bank_account_id, c=cid)).first()
        if not b:
            raise ValueError("Elegí la cuenta bancaria de donde salió el dinero")
        if (b.moneda or "PYG") != "PYG" or not b.account_code:
            raise ValueError("Esa cuenta no es en guaraníes o no tiene cuenta contable")
        lineas.append((str(b.account_code).strip(), "haber", monto, f"{o['concepto']}, {o['medio']}"))
        await _banco(db, cid, bank_account_id, o, fecha, "debito", o["concepto"])
    if await libro.libro_activo(db, cid):
        try:
            if o["tipo"] == "aguinaldo":
                await _ajustar_aguinaldo(db, cid, o, fecha)
            await libro.asentar(db, cid, "pago_personal", str(o["id"]), fecha, o["concepto"], lineas, numero=o["numero"])
        except (libro.CuentaFaltante, libro.PeriodoCerrado) as e:
            raise ValueError(str(e))
    movs = list(o["movimientos"])
    if o["tipo"] == "anticipo":
        p = o["personas"][0]
        if p.get("vence"):  # una retención se descuenta en su mes, aunque se deposite después
            vence = date.fromisoformat(p["vence"])
            if await cuentas.fecha_en_periodo_abierto(db, cid, vence) != vence:
                raise ValueError("El mes de esa retención ya está cerrado: anulá la orden")
        else:
            vence = await cuentas.fecha_en_periodo_abierto(db, cid, fecha)
        # SueldOK lo descuenta solo: la referencia evita mandárselo de nuevo como deuda
        r = await cuentas.create_movement(db, str(cid), MovementCreate(
            employee_codigo=p["codigo"], employee_nombre=p["nombre"], cedula=p["cedula"], tipo="anticipo", monto=monto, cuotas=p["cuotas"], fecha=fecha,
            fecha_vencimiento=vence, tercero_nombre=p.get("tercero"), concepto=f"{o['concepto']} ({o['numero']})", referencia=sk.DE_SUELDOK + o["sueldok_id"]),
            created_by=user_id, skip_venc_check=True)
        movs = [m["id"] for m in r["movimientos"]]
    elif o["tipo"] == "liquidacion" and movs:
        n = (await _q(db, f"UPDATE employee_account_movements SET cerrado = true, cerrado_at = now() WHERE company_id = :c AND id = ANY(CAST(:m AS uuid[])) AND NOT cerrado AND {cuentas._VIGENTE}",
                      c=cid, m=movs)).rowcount
        if n != len(movs):
            raise ValueError("La cuenta del funcionario cambió después de armar la orden: anulala y armala de nuevo")
    if o["tipo"] == "liquidacion":
        codigo = (await _funcionario(db, cid, o["personas"][0]["cedula"]))["codigo"]
        if (await _q(db, f"SELECT 1 FROM employee_account_movements WHERE company_id = :c AND employee_codigo = :e AND NOT cerrado AND {cuentas._VIGENTE} LIMIT 1", c=cid, e=codigo)).first():
            raise ValueError("La cuenta del funcionario cambió después de armar la orden: anulala y armala de nuevo")
    await _q(db, """UPDATE payroll_payment_orders SET estado = 'pagada', bank_account_id = :b, fecha_pago = :f, referencia = :r, paid_by = :u, movimientos = CAST(:mv AS jsonb), updated_at = now() WHERE id = :i""",
             b=bank_account_id if monto else None, f=fecha, r=(referencia or "").strip()[:100] or None, u=user_id, mv=json.dumps(movs), i=oid)
    return {"numero": o["numero"], "estado": "pagada"}


async def avisar(db, cid, oid) -> dict:
    """Le confirma a SueldOK el pago. Va después de guardar: si SueldOK no responde, el pago queda igual y se reintenta."""
    o = await _orden(db, cid, oid)
    if o["estado"] != "pagada" or not o["sueldok_tipo"]:
        return {"sueldok_estado": o["sueldok_estado"]}
    grupo = dict(c=cid, t=o["tipo"], k=o["clave"])
    if (await _q(db, "SELECT 1 FROM payroll_payment_orders WHERE company_id = :c AND tipo = :t AND clave = :k AND estado = 'registrada'", **grupo)).first():
        return {"sueldok_estado": "sin_avisar", "mensaje": "Se avisa a SueldOK cuando estén pagadas todas las órdenes"}
    estado, error = "avisado", None
    try:
        r = await sk._llamar_sueldok("POST", "/http/api/financial/confirm", json={
            "entityType": o["sueldok_tipo"], "entityId": o["sueldok_id"], "status": "confirmed", "externalReference": o["numero"],
            "paymentVoucher": o["referencia"] or o["numero"], "paymentMethod": MEDIOS[o["medio"]]})
        if not r.get("success"):
            estado, error = "error", str(r.get("error") or "SueldOK no confirmó")[:300]
    except sk.SueldokNoResponde as e:
        estado, error = "error", str(e)[:300]
    await _q(db, "UPDATE payroll_payment_orders SET sueldok_estado = :s, sueldok_error = :e, updated_at = now() WHERE company_id = :c AND tipo = :t AND clave = :k AND estado = 'pagada'", s=estado, e=error, **grupo)
    return {"sueldok_estado": estado, "mensaje": error}


async def anular(db, cid, oid, motivo: str, user_id: str) -> dict:
    motivo = (motivo or "").strip()
    if not motivo:
        raise ValueError("El motivo de anulación es obligatorio")
    o = await _orden(db, cid, oid)
    if o["estado"] == "anulada":
        raise ValueError(f"La orden {o['numero']} ya está anulada")
    if o["estado"] == "pagada":
        if o["bank_account_id"]:
            await _banco(db, cid, o["bank_account_id"], o, cuentas.hoy_py(), "credito", "Anulación")
        if await libro.revertir(db, cid, "pago_personal", str(o["id"])) is False:
            raise ValueError("No se pudo revertir el asiento: revisá si el mes contable está cerrado")
        if o["tipo"] == "anticipo":
            for m in o["movimientos"]:
                await cuentas.cancel_movement(db, str(cid), m, motivo, user_id)
        elif o["tipo"] == "liquidacion" and o["movimientos"]:
            if (await _q(db, """SELECT 1 FROM employee_account_movements m JOIN payroll_periods p ON p.company_id = m.company_id AND p.periodo_ym = m.periodo_ym
                                WHERE m.company_id = :c AND m.id = ANY(CAST(:m AS uuid[])) AND p.estado = 'cerrado' LIMIT 1""", c=cid, m=list(o["movimientos"]))).first():
                raise ValueError("El mes de esos descuentos ya está cerrado: no se puede anular")
            await _q(db, "UPDATE employee_account_movements SET cerrado = false, cerrado_at = NULL WHERE company_id = :c AND id = ANY(CAST(:m AS uuid[]))", c=cid, m=list(o["movimientos"]))
    await _q(db, "UPDATE payroll_payment_orders SET estado = 'anulada', motivo_anulacion = :m, updated_at = now() WHERE id = :i", m=motivo[:300], i=oid)
    return {"numero": o["numero"], "estado": "anulada",
            "aviso": "SueldOK ya lo tenía como pagado y no admite volver atrás: al pagarlo de nuevo se actualiza la referencia." if o["sueldok_estado"] == "avisado" else None}


async def excel(db, cid, oid) -> tuple[str, bytes]:
    """Lista para cargar en el banco o para firmar los sobres."""
    from openpyxl import Workbook
    o = (await _q(db, "SELECT numero, concepto, medio, monto, personas FROM payroll_payment_orders WHERE id = :i AND company_id = :c", i=oid, c=cid)).first()
    if not o:
        raise ValueError("Orden de pago no encontrada")
    wb = Workbook()
    ws = wb.active
    ws.title = o.numero
    limpio = lambda v: "'" + v if v.startswith(("=", "+", "-", "@")) else v
    ws.append([o.numero, limpio(o.concepto), o.medio])
    ws.append(["Cédula", "Nombre", "Banco", "Cuenta", "Importe", "Firma"])
    for p in sorted(o.personas, key=lambda x: x["nombre"]):
        ws.append([*(limpio(str(p[k])) for k in ("cedula", "nombre", "banco", "cuenta")), p["monto"], None])
    ws.append(["TOTAL", None, None, None, int(o.monto)])
    for col, ancho in zip("ABCDEF", (18, 38, 24, 22, 16, 30)):
        ws.column_dimensions[col].width = ancho
    for f in ws.iter_rows(min_row=3, min_col=5, max_col=5):
        f[0].number_format = "#,##0"
    buf = BytesIO()
    wb.save(buf)
    return o.numero, buf.getvalue()
