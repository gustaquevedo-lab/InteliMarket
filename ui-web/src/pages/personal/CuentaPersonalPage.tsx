import { useCallback, useEffect, useState } from "react"
import { personalApi, hoyPy, type SaldoPersona, type Movimiento } from "../../api/distribuidoraB"
import type { Funcionario } from "../../api"
import { imprimirComprobantePersonal } from "../../utils/comprobantePersonal"
import { imprimirListado } from "../../utils/hojasStock"
import { useToast } from "../../context/ToastContext"
import { useConfirm } from "../../components/ConfirmDialog"
import { formatDate, formatPYG } from "../../utils/format"
import { gs } from "../../utils/money"
import PagosPersonal from "./PagosPersonal"

const TABS = [["saldos", "Saldos por persona"], ["resumen", "Resumen del período"], ["extracto", "Extracto"], ["alta", "Cargar movimiento"], ["sueldok", "SueldOK"], ["pagos", "Pagos"]] as const
type Tab = (typeof TABS)[number][0]
const TIPOS = [["anticipo", "Anticipo"], ["consumo", "Consumo"], ["tercero", "Descuento de tercero"], ["faltante", "Faltante"], ["sobrante", "Sobrante (a favor)"]]
const CIERRE_DEBE = [["sueldos_jornales", "Sueldos y jornales"], ["personal_superior", "Personal superior"], ["comisiones", "Comisiones"], ["aporte_patronal", "Aporte patronal"], ["saldos_negativos_total", "Saldos negativos"]]
const CIERRE_HABER = [["ips_total", "IPS"], ["anticipos_descontados", "Anticipos descontados"], ["sueldos_a_pagar", "Sueldos a pagar"]]

function Tabla({ cabecera, filas }: { cabecera: string[]; filas: React.ReactNode[][] }) {
  if (!filas.length) return <p className="text-sm text-gray-400 py-6 text-center">Sin datos.</p>
  return (
    <div className="overflow-x-auto max-h-[60vh]">
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs uppercase text-gray-400 border-b">{cabecera.map((c) => <th key={c} className="py-2 pr-3">{c}</th>)}</tr></thead>
        <tbody>{filas.map((f, i) => <tr key={i} className="border-b border-gray-100 dark:border-gray-800">{f.map((c, j) => <td key={j} className="py-1.5 pr-3">{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  )
}

export default function CuentaPersonalPage() {
  const toast = useToast()
  const confirm = useConfirm()
  const [tab, setTab] = useState<Tab>("saldos")
  const [periodo, setPeriodo] = useState(hoyPy().slice(0, 7))
  const [saldos, setSaldos] = useState<SaldoPersona[]>([])
  const [saldoTotal, setSaldoTotal] = useState(0)
  const [resumen, setResumen] = useState<any>(null)
  const [soloPendientes, setSoloPendientes] = useState(true)
  const [persona, setPersona] = useState<SaldoPersona | null>(null)
  const [extracto, setExtracto] = useState<any>(null)
  const [mesExtracto, setMesExtracto] = useState("")
  const [movs, setMovs] = useState<Movimiento[]>([])
  const [busy, setBusy] = useState(false)
  const [alta, setAlta] = useState({ employee_codigo: "", employee_nombre: "", tipo: "anticipo", monto: "", cuotas: "1", fecha_vencimiento: hoyPy(), concepto: "", tercero_nombre: "" })
  const [gente, setGente] = useState<Funcionario[]>([])
  const [nuevo, setNuevo] = useState({ codigo: "", nombre: "", cedula: "" })
  const [envio, setEnvio] = useState<any>(null)
  const [cierre, setCierre] = useState<Record<string, string>>({})
  const [planilla, setPlanilla] = useState<any>(null)
  const [negativos, setNegativos] = useState<{ employee_codigo: string; monto: string }[]>([])
  const [cierreRes, setCierreRes] = useState<any>(null)

  const fallo = useCallback((e: any) => toast.error("No se pudo completar", e?.message), [toast])

  const cargar = useCallback(() => {
    personalApi.saldos().then((r) => { setSaldos(r.items); setSaldoTotal(r.saldo_total_gs) }).catch(fallo)
    if (tab === "resumen") personalApi.resumen(periodo, soloPendientes).then(setResumen).catch(fallo)
    if (tab === "alta" || tab === "extracto") personalApi.funcionarios().then(setGente).catch(fallo)
    if (tab === "sueldok") personalApi.movimientos(periodo).then(setMovs).catch(fallo)
    if (tab === "extracto" && persona) {
      personalApi.extracto({
        employee_codigo: persona.employee_codigo || undefined,
        cedula: persona.employee_codigo ? undefined : persona.cedula,
        periodo_ym: mesExtracto || undefined,
        solo_pendientes: soloPendientes,
      }).then(setExtracto).catch(fallo)
    }
  }, [tab, periodo, soloPendientes, persona, mesExtracto]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { setEnvio(null); setCierreRes(null); setPlanilla(null); setCierre({}); setNegativos([]); cargar() }, [cargar])

  const verExtracto = (codigo: string) => {
    const p = saldos.find((s) => s.employee_codigo === codigo)
    const g = gente.find((x) => x.codigo === codigo)
    setPersona(p || { employee_codigo: codigo, employee_nombre: g?.nombre || "", cedula: "", saldo_gs: 0, filas: 0 })
    setExtracto(null)
    setTab("extracto")
  }

  const plata = (n: number) => (n ? Number(n).toLocaleString("es-PY") : "")
  const imprimir = (ok: boolean) => { if (!ok) toast.error("El navegador bloqueó la ventana de impresión") }
  const imprimirExtracto = () => imprimir(imprimirListado("Extracto de cuenta del funcionario",
    [`${persona?.employee_codigo || persona?.cedula} ${persona?.employee_nombre}`, `${mesExtracto ? `Período ${mesExtracto}` : "Todos los períodos"}${soloPendientes ? ", solo pendientes" : ""}`],
    ["Período", "Fecha", "Vence", "Concepto", "Débito", "Crédito"],
    extracto.movimientos.map((m: Movimiento) => [m.periodo_ym, formatDate(m.fecha || ""), formatDate(m.fecha_vencimiento || ""), m.concepto, m.signo === "debito" ? plata(m.monto) : "", m.signo === "credito" ? plata(m.monto) : ""]), 4,
    ["", "", "", `Saldo ${formatPYG(extracto.saldo_neto_descontar_gs)}`, plata(extracto.total_debitos_gs), plata(extracto.total_creditos_gs)], ["Recibí conforme"]))
  const imprimirResumen = () => imprimir(imprimirListado(`Situación del personal ${periodo}`, [soloPendientes ? "Solo lo pendiente" : "Todos los movimientos del período"],
    ["Código", "Funcionario", "Anticipos", "Consumos", "Terceros", "Faltantes", "Sobrantes", "Neto"],
    resumen.items.map((r: any) => [r.employee_codigo || r.cedula, r.employee_nombre, ...[r.anticipos_gs, r.consumos_gs, r.terceros_gs, r.faltantes_gs, r.sobrantes_gs, r.saldo_neto_gs].map(plata)]), 2,
    ["", `${resumen.items.length} funcionarios`, ...["anticipos_gs", "consumos_gs", "terceros_gs", "faltantes_gs", "sobrantes_gs", "saldo_neto_gs"].map((k) => plata(resumen.items.reduce((t: number, r: any) => t + r[k], 0)))]))

  const guardar = async () => {
    const monto = gs(Number(alta.monto))
    const cuotas = Number(alta.cuotas) || 1
    if (!alta.employee_codigo.trim() || monto <= 0 || alta.concepto.trim().length < 2) {
      toast.error("Faltan datos", "Código de funcionario, monto y concepto son obligatorios")
      return
    }
    if (!(await confirm({ title: "Cargar movimiento", message: `${alta.employee_codigo} ${alta.employee_nombre}: ${formatPYG(monto)} en ${cuotas} cuota(s).`, confirmText: "Cargar" }))) return
    setBusy(true)
    try {
      const r = await personalApi.alta({ ...alta, monto, cuotas, employee_codigo: alta.employee_codigo.trim(), tercero_nombre: alta.tercero_nombre || undefined })
      toast.success("Movimiento cargado", r.movimientos.map((m: any) => `${m.periodo_ym}: ${formatPYG(m.monto)}`).join(" · "))
      setAlta({ ...alta, monto: "", cuotas: "1", concepto: "" })
      cargar()
    } catch (e) { fallo(e) } finally { setBusy(false) }
  }

  const crearFuncionario = async () => {
    setBusy(true)
    try {
      const f = await personalApi.nuevoFuncionario({ codigo: nuevo.codigo.trim(), nombre: nuevo.nombre.trim(), cedula: nuevo.cedula.trim() || undefined })
      toast.success("Funcionario agregado", `${f.codigo} ${f.nombre}`)
      setNuevo({ codigo: "", nombre: "", cedula: "" })
      setAlta({ ...alta, employee_codigo: f.codigo, employee_nombre: f.nombre })
      cargar()
    } catch (e) { fallo(e) } finally { setBusy(false) }
  }

  const anular = async (m: Movimiento) => {
    const motivo = window.prompt(`Motivo de la anulación de ${formatPYG(m.monto)}`)?.trim()
    if (!motivo) return
    try {
      await personalApi.anular(m.id, motivo)
      toast.success("Movimiento anulado")
      cargar()
    } catch (e) { fallo(e) }
  }

  const enviar = async (dryRun: boolean) => {
    if (!dryRun && !(await confirm({ title: "Enviar a SueldOK", message: `Enviar las novedades de ${periodo}.`, confirmText: "Enviar" }))) return
    setBusy(true)
    try {
      setEnvio(await personalApi.enviarNovedades(periodo, dryRun))
      personalApi.movimientos(periodo).then(setMovs).catch(fallo)
    } catch (e: any) {
      setEnvio({ status: "error", message: e?.message })
    } finally { setBusy(false) }
  }

  const traerPlanilla = async () => {
    setBusy(true)
    try {
      const p = await personalApi.planilla(periodo)
      setPlanilla(p)
      setCierre(p.diferencias.length ? {} : Object.fromEntries(Object.entries(p.cierre).filter(([k]) => k !== "saldos_negativos_detalle").map(([k, v]) => [k, String(v)])))
      setNegativos(p.diferencias.length ? [] : p.cierre.saldos_negativos_detalle.map((n: any) => ({ employee_codigo: n.employee_codigo, monto: String(n.monto) })))
    } catch (e) { setPlanilla(null); fallo(e) } finally { setBusy(false) }
  }

  const sumar = (campos: string[][]) => campos.reduce((s, [k]) => s + gs(Number(cierre[k])), 0)
  const aguinaldo = gs(Number(cierre.aguinaldo_provision))
  const debe = sumar(CIERRE_DEBE) + aguinaldo
  const haber = sumar(CIERRE_HABER) + aguinaldo

  const cerrar = async () => {
    if (!(await confirm({ title: `Cerrar el período ${periodo}`, message: "Genera el asiento de sueldos y cierra los movimientos. No se puede deshacer desde esta pantalla.", confirmText: "Cerrar período", variant: "danger" }))) return
    setBusy(true)
    try {
      const body: Record<string, unknown> = {}
      for (const [k, v] of Object.entries(cierre)) body[k] = gs(Number(v))
      body.saldos_negativos_detalle = negativos.filter((n) => n.employee_codigo && Number(n.monto) > 0).map((n) => ({ employee_codigo: n.employee_codigo, monto: gs(Number(n.monto)) }))
      setCierreRes(await personalApi.recibirCierre(periodo, body))
      personalApi.movimientos(periodo).then(setMovs).catch(fallo)
    } catch (e: any) {
      setCierreRes({ estado: "error", message: e?.message })
    } finally { setBusy(false) }
  }

  const porEstado = movs.reduce<Record<string, number>>((a, m) => {
    const k = m.sueldok_sync_status || "pendiente"
    a[k] = (a[k] || 0) + 1
    return a
  }, {})
  const errorSync = movs.find((m) => m.sueldok_error)?.sueldok_error
  const campo = (label: string, el: React.ReactNode) => <label className="block"><span className="input-label">{label}</span>{el}</label>

  return (
    <div className="p-4 md:p-6 space-y-4">
      <h1 className="text-2xl font-black">Cuenta corriente del personal</h1>
      <div className="flex flex-wrap gap-2 items-center">
        {TABS.map(([id, label]) => <button key={id} onClick={() => setTab(id)} className={tab === id ? "btn-primary" : "btn-outline"}>{label}</button>)}
        {(tab === "resumen" || tab === "sueldok") && <input type="month" className="input-field w-44" value={periodo} onChange={(e) => e.target.value && setPeriodo(e.target.value)} />}
        {(tab === "resumen" || tab === "extracto") && (
          <label className="text-sm flex items-center gap-1"><input type="checkbox" checked={soloPendientes} onChange={(e) => setSoloPendientes(e.target.checked)} /> Solo pendientes</label>
        )}
      </div>

      {tab === "saldos" && (
        <div className="card p-4">
          <p className="text-sm mb-2">Saldo a descontar (todo lo no cerrado, incluidas cuotas futuras): <strong>{formatPYG(saldoTotal)}</strong></p>
          <Tabla cabecera={["Código", "Funcionario", "Períodos abiertos", "Saldo", ""]} filas={saldos.map((s) => [
            s.employee_codigo || s.cedula, s.employee_nombre, `${s.desde_ym} a ${s.hasta_ym}`, formatPYG(s.saldo_gs),
            <button className="text-primary font-bold" onClick={() => verExtracto(s.employee_codigo)}>Extracto</button>,
          ])} />
        </div>
      )}

      {tab === "resumen" && resumen && (
        <div className="card p-4">
          <button className="btn-outline float-right" onClick={imprimirResumen}>Imprimir</button>
          <p className="text-sm mb-2">{resumen.funcionarios} funcionarios · débitos {formatPYG(resumen.total_debitos_gs)} · créditos {formatPYG(resumen.total_creditos_gs)} · <strong>neto {formatPYG(resumen.saldo_neto_gs)}</strong></p>
          <Tabla cabecera={["Código", "Funcionario", "Anticipos", "Consumos", "Terceros", "Faltantes", "Sobrantes", "Neto"]} filas={resumen.items.map((r: any) => [
            <button className="text-primary font-bold" onClick={() => verExtracto(r.employee_codigo)}>{r.employee_codigo || r.cedula}</button>,
            r.employee_nombre, formatPYG(r.anticipos_gs), formatPYG(r.consumos_gs), formatPYG(r.terceros_gs), formatPYG(r.faltantes_gs), formatPYG(r.sobrantes_gs), formatPYG(r.saldo_neto_gs),
          ])} />
        </div>
      )}

      {tab === "extracto" && (
        <div className="card p-4 space-y-2">
          <div className="flex flex-wrap gap-2 items-center">
            <select name="funcionario-extracto" className="input-field max-w-md" value={persona?.employee_codigo || ""} onChange={(e) => verExtracto(e.target.value)}>
              <option value="">Elegir funcionario…</option>
              {saldos.map((s) => <option key={s.employee_codigo || s.cedula} value={s.employee_codigo}>{s.employee_codigo} {s.employee_nombre}</option>)}
              {gente.filter((g) => !saldos.some((s) => s.employee_codigo === g.codigo)).map((g) => <option key={g.codigo} value={g.codigo}>{g.codigo} {g.nombre}</option>)}
            </select>
            <input type="month" name="mes-extracto" className="input-field w-44" title="Vacío: todos los períodos" value={mesExtracto} onChange={(e) => setMesExtracto(e.target.value)} />
            {persona && extracto && <button className="btn-outline" onClick={imprimirExtracto}>Imprimir</button>}
          </div>
          {persona && extracto && (
            <>
              <p className="text-sm">Débitos {formatPYG(extracto.total_debitos_gs)} · créditos {formatPYG(extracto.total_creditos_gs)} · <strong>saldo {formatPYG(extracto.saldo_neto_descontar_gs)}</strong></p>
              <Tabla cabecera={["Período", "Vence", "Tipo", "Concepto", "Débito", "Crédito", ""]} filas={extracto.movimientos.map((m: Movimiento) => [
                m.periodo_ym, m.fecha_vencimiento, m.tipo, m.concepto,
                m.signo === "debito" ? formatPYG(m.monto) : "", m.signo === "credito" ? formatPYG(m.monto) : "",
                <span className="flex gap-3 whitespace-nowrap">
                  <button className="text-primary font-bold" onClick={() => { if (!imprimirComprobantePersonal({ codigo: m.employee_codigo, nombre: m.employee_nombre, tipo: TIPOS.find(([v]) => v === m.tipo)?.[1] || m.tipo, concepto: m.concepto, monto: m.monto, fecha: m.fecha, descuentaDesde: m.fecha_vencimiento })) toast.error("El navegador bloqueó la ventana del comprobante") }}>Comprobante</button>
                  {m.cerrado ? <span className="text-gray-400">cerrado</span> : <button className="text-red-600 font-bold" onClick={() => anular(m)}>Anular</button>}
                </span>,
              ])} />
            </>
          )}
        </div>
      )}

      {tab === "alta" && (
        <div className="card p-4 grid grid-cols-1 md:grid-cols-2 gap-3 max-w-2xl">
          {campo("Código de funcionario", <>
            <input className="input-field" list="personas" value={alta.employee_codigo} onChange={(e) => {
              const p = gente.find((s) => s.codigo === e.target.value)
              setAlta({ ...alta, employee_codigo: e.target.value, employee_nombre: p?.nombre || "" })
            }} />
            <datalist id="personas">{gente.map((s) => <option key={s.codigo} value={s.codigo}>{s.nombre}</option>)}</datalist>
          </>)}
          {campo("Nombre", <input className="input-field" value={alta.employee_nombre} onChange={(e) => setAlta({ ...alta, employee_nombre: e.target.value })} />)}
          {campo("Tipo", <select className="input-field" value={alta.tipo} onChange={(e) => setAlta({ ...alta, tipo: e.target.value })}>{TIPOS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>)}
          {alta.tipo === "tercero" && campo("Tercero", <input className="input-field" value={alta.tercero_nombre} onChange={(e) => setAlta({ ...alta, tercero_nombre: e.target.value })} />)}
          {campo("Monto total (Gs)", <input type="number" min={1} className="input-field" value={alta.monto} onChange={(e) => setAlta({ ...alta, monto: e.target.value })} />)}
          {campo("Cuotas", <input type="number" min={1} max={24} className="input-field" value={alta.cuotas} onChange={(e) => setAlta({ ...alta, cuotas: e.target.value })} />)}
          {campo("Primer vencimiento", <input type="date" className="input-field" value={alta.fecha_vencimiento} onChange={(e) => setAlta({ ...alta, fecha_vencimiento: e.target.value })} />)}
          {campo("Concepto", <input className="input-field" value={alta.concepto} onChange={(e) => setAlta({ ...alta, concepto: e.target.value })} />)}
          <button className="btn-primary md:col-span-2" disabled={busy} onClick={guardar}>Cargar movimiento</button>
          <details className="md:col-span-2 border-t border-gray-100 dark:border-gray-800 pt-3">
            <summary className="cursor-pointer text-sm font-bold">El funcionario es nuevo y no está en la lista</summary>
            <div className="mt-3 grid gap-3 md:grid-cols-4">
              <input className="input-field" placeholder="Código" maxLength={20} value={nuevo.codigo} onChange={(e) => setNuevo({ ...nuevo, codigo: e.target.value })} />
              <input className="input-field" placeholder="Nombre y apellido" maxLength={150} value={nuevo.nombre} onChange={(e) => setNuevo({ ...nuevo, nombre: e.target.value })} />
              <input className="input-field" placeholder="Cédula" maxLength={30} value={nuevo.cedula} onChange={(e) => setNuevo({ ...nuevo, cedula: e.target.value })} />
              <button className="btn-outline" disabled={busy || !nuevo.codigo.trim() || nuevo.nombre.trim().length < 3} onClick={crearFuncionario}>Agregar funcionario</button>
            </div>
          </details>
        </div>
      )}

      {tab === "pagos" && <PagosPersonal />}

      {tab === "sueldok" && (
        <div className="space-y-4 max-w-5xl">
          <div className="card p-4 space-y-2">
            <h3 className="font-bold">Novedades de {periodo}</h3>
            <p className="text-sm">{movs.length ? Object.entries(porEstado).map(([k, n]) => `${n} ${k}`).join(" · ") : "Sin movimientos en el período."}</p>
            {errorSync && <p className="text-sm text-red-600">Último error: {errorSync}</p>}
            <div className="flex gap-2">
              <button className="btn-outline" disabled={busy} onClick={() => enviar(true)}>Ver qué se enviará</button>
              <button className="btn-primary" disabled={busy} onClick={() => enviar(false)}>Enviar a SueldOK</button>
            </div>
            {envio && (envio.status === "enviado" && envio.synced
              ? <p className="text-sm text-emerald-700 font-bold">Enviado: SueldOK respondió correctamente. Lote {envio.batch_id}, {envio.employees_count} funcionarios. En SueldOK hay que seleccionar estos descuentos antes de calcular la planilla.</p>
              : <p className={`text-sm font-bold ${envio.status === "error" ? "text-red-600" : "text-amber-600"}`}>
                  {envio.dry_run ? `Vista previa, no se envió nada: ${envio.employees_count} funcionarios.` : `${envio.status === "error" ? "Error" : "Pendiente, SueldOK no confirmó"}: ${envio.message || ""}`}
                </p>)}
            {envio?.sin_encontrar?.length > 0 && <Tabla cabecera={["No está en SueldOK", "Cédula", "Descuento"]} filas={envio.sin_encontrar.map((n: any) => [`${n.employee_codigo} ${n.employee_nombre}`, n.cedula, formatPYG(n.monto)])} />}
            {envio?.a_favor?.length > 0 && <p className="text-sm text-amber-600">A favor del funcionario, cargar en SueldOK como bonificación: {envio.a_favor.map((n: any) => `${n.employee_codigo} ${n.employee_nombre} ${formatPYG(n.monto)}`).join(", ")}</p>}
            {envio?.dry_run && <Tabla cabecera={["Funcionario", "A descontar", "Anticipos", "Cuotas", "Consumos", "Terceros", "Faltantes", "Sobrantes", "Saldo anterior"]} filas={envio.payload.novedades.map((n: any) => [
              `${n.employee_codigo} ${n.employee_nombre}`, formatPYG(n.descuento_gs), formatPYG(n.anticipos_gs), formatPYG(n.cuotas_gs), formatPYG(n.consumos_gs), formatPYG(n.terceros_gs), formatPYG(n.faltantes_gs), formatPYG(n.sobrantes_gs), formatPYG(n.saldo_negativo_anterior_gs),
            ])} />}
          </div>

          <div className="card p-4 space-y-3">
            <h3 className="font-bold">Recibir cierre de {periodo}</h3>
            <p className="text-sm text-gray-500">Con la planilla aprobada en SueldOK, traela y revisá los totales. Solo se admite desde el último día del período.</p>
            <button className="btn-outline" disabled={busy} onClick={traerPlanilla}>Traer planilla de SueldOK</button>
            {planilla && (planilla.diferencias.length
              ? <><p className="text-sm text-red-600 font-bold">{planilla.diferencias.length} funcionarios no coinciden con la cuenta del personal. Resolvelos y volvé a traer la planilla.</p>
                <Tabla cabecera={["Funcionario", "Cédula", "Cuenta del personal", "SueldOK", "Qué pasa"]} filas={planilla.diferencias.map((d: any) => [d.nombre, d.cedula, formatPYG(d.cuenta_personal), d.sueldok === null ? "No está en la planilla" : formatPYG(d.sueldok), d.motivo || ""])} /></>
              : <p className="text-sm text-emerald-700 font-bold">Planilla de {planilla.funcionarios} funcionarios, sin diferencias.</p>)}
            <div className="grid grid-cols-2 gap-3">
              {[...CIERRE_DEBE, ...CIERRE_HABER, ["aguinaldo_provision", "Provisión de aguinaldo"]].map(([k, l]) => (
                <div key={k}>{campo(l, <input type="number" min={0} className="input-field" value={cierre[k] || ""} onChange={(e) => setCierre({ ...cierre, [k]: e.target.value })} />)}</div>
              ))}
            </div>
            {negativos.map((n, i) => (
              <div key={i} className="flex gap-2">
                <input className="input-field" placeholder="Código con saldo negativo" value={n.employee_codigo} onChange={(e) => setNegativos(negativos.map((x, j) => j === i ? { ...x, employee_codigo: e.target.value } : x))} />
                <input type="number" className="input-field" placeholder="Monto Gs" value={n.monto} onChange={(e) => setNegativos(negativos.map((x, j) => j === i ? { ...x, monto: e.target.value } : x))} />
              </div>
            ))}
            <button className="text-sm text-primary font-bold" onClick={() => setNegativos([...negativos, { employee_codigo: "", monto: "" }])}>+ Saldo negativo a arrastrar</button>
            <p className={`text-sm ${debe === haber ? "" : "text-red-600"}`}>Debe {formatPYG(debe)} · Haber {formatPYG(haber)}</p>
            <button className="btn-primary" disabled={busy || debe === 0 || debe !== haber} onClick={cerrar}>Registrar cierre</button>
            {cierreRes && (cierreRes.estado === "cerrado"
              ? <p className="text-sm text-emerald-700 font-bold">Período cerrado, ya se puede pagar en la pestaña Pagos. {cierreRes.asiento_posteado ? "Asiento contable generado." : "El asiento contable NO se generó."}</p>
              : <p className="text-sm text-red-600 font-bold">No se cerró: {cierreRes.message}</p>)}
          </div>
        </div>
      )}
    </div>
  )
}
