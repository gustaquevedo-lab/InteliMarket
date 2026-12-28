import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { AlertCircle, CheckCircle, Loader2, Plus, Printer, Trash2 } from "lucide-react"
import { api, COMPANY_ID, type LineaCaja, type PlanillaCaja, type RouteSession } from "../../api"
import { hoyPy } from "../../api/distribuidoraB"
import { usePermissions } from "../../context/PermissionsContext"
import { useToast } from "../../context/ToastContext"
import { formatDate, formatDateTime, formatPYG } from "../../utils/format"
import { imprimirComprobantePersonal } from "../../utils/comprobantePersonal"
import ImprimirFacturasModal from "../sales/ImprimirFacturasModal"
import { AbrirCajaModal, CAMPO, CobroModal, DevolucionModal, FirmaModal, LineaModal, Monto, NotaOtraFacturaModal, PagoProveedorModal, ServicioModal } from "./rendicion/Modales"
import { COMPONENTES, MOVIMIENTOS, TIPOS_LINEA, montosAutorizables, suma } from "./rendicion/tipos"

type Factura = PlanillaCaja["facturas"][number]
type Abierto = { m: "cobro" | "cheque" | "mov" | "servicio" | "abrir" | "nota" | "pago" | "facturas" } | { m: "firma" | "devolucion"; f: Factura } | null

const ESTADO: Record<string, string> = { abierta: "bg-blue-100 text-blue-800", cerrada: "bg-amber-100 text-amber-800" }
const BOTON = "inline-flex items-center gap-1.5 rounded-lg border border-slate-300 dark:border-slate-700 px-3 py-1.5 text-sm font-semibold hover:bg-slate-50 dark:hover:bg-slate-800 print:hidden"
const clave = (id: string) => `rendicion:${id}`
const nombreCaja = (s: RouteSession) => [s.cobrador_nombre || "Sin cobrador", s.patente || (s.trip_id ? "" : "sin carga"), s.estado].filter(Boolean).join(" · ")

function Seccion({ titulo, total, accion, vacio, children }: { titulo: string; total?: number; accion?: ReactNode; vacio?: string; children?: ReactNode }) {
  return (
    <section className={`rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 ${vacio ? "print:hidden" : ""}`}>
      <header className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
        <h2 className="text-sm font-bold">{titulo}{total !== undefined && <span className="ml-2 font-mono font-normal text-slate-500">{formatPYG(total)}</span>}</h2>
        {accion}
      </header>
      {vacio ? <p className="px-4 pb-4 text-sm text-slate-500">{vacio}</p> : <div className="overflow-x-auto border-t border-slate-100 dark:border-slate-800">{children}</div>}
    </section>
  )
}

export default function RendicionesPage() {
  const toast = useToast()
  const { hasPermission } = usePermissions()
  const opera = hasPermission("ruta_caja:operate")
  const [sucursales, setSucursales] = useState<{ codigo: string; nombre: string }[]>([])
  useEffect(() => { api.distribuidora.rutaCaja.sucursales().then(setSucursales).catch(() => {}) }, [])
  const [fecha, setFecha] = useState(hoyPy())
  const [cajas, setCajas] = useState<RouteSession[]>([])
  const [sid, setSid] = useState("")
  const [caja, setCaja] = useState<RouteSession | null>(null)
  const [plan, setPlan] = useState<PlanillaCaja | null>(null)
  const [cargando, setCargando] = useState(true)
  const [error, setError] = useState("")
  const [lineas, setLineas] = useState<LineaCaja[]>([])
  const [efectivo, setEfectivo] = useState(0)
  const [motivo, setMotivo] = useState("")
  const [abierto, setAbierto] = useState<Abierto>(null)
  const [ocupado, setOcupado] = useState(false)

  // Al cambiar rápido de día o de caja, la respuesta de la anterior no debe pisar a la elegida.
  const actual = useRef({ sid, fecha })
  actual.current = { sid, fecha }

  const verCajas = useCallback(async (elegir?: string) => {
    setCargando(true); setError("")
    try {
      const l = await api.distribuidora.rutaCaja.listSessions({ company_id: COMPANY_ID, fecha })
      if (actual.current.fecha !== fecha) return
      l.sort((a, b) => a.estado.localeCompare(b.estado) || (a.cobrador_nombre || "").localeCompare(b.cobrador_nombre || ""))
      setCajas(l)
      setSid((s) => (elegir && l.some((x) => x.id === elegir) ? elegir : l.some((x) => x.id === s) ? s : l[0]?.id || ""))
    } catch (e: any) {
      if (actual.current.fecha !== fecha) return
      setCajas([]); setSid(""); setError(e?.message || "No se pudieron leer las cajas")
    } finally {
      if (actual.current.fecha === fecha) setCargando(false)
    }
  }, [fecha])
  useEffect(() => { verCajas() }, [verCajas])

  const verCaja = useCallback(async (id: string) => {
    const [c, p] = await Promise.all([api.distribuidora.rutaCaja.getSession(id), api.distribuidora.rutaCaja.planilla(id)])
    if (actual.current.sid === id) { setCaja(c); setPlan(p) }
    return { c, p }
  }, [])

  // Lo cargado a mano se guarda en esta computadora hasta enviarlo: la autorización previa la da otra persona y puede tardar.
  useEffect(() => {
    setCaja(null); setPlan(null); setLineas([]); setEfectivo(0); setMotivo("")
    if (!sid) return
    let vivo = true
    verCaja(sid).then(({ c, p }) => {
      if (!vivo) return
      let b: { lineas: LineaCaja[]; efectivo: number } | null = null
      try { b = JSON.parse(localStorage.getItem(clave(sid)) || "null") } catch { /* borrador ilegible: se empieza de nuevo */ }
      if (c.estado === "abierta" && b) { setLineas(b.lineas || []); setEfectivo(b.efectivo || 0) }
      else { setLineas(p.items); setEfectivo(Number(c.liquidation?.efectivo_declarado || 0)) }
    }).catch((e) => vivo && setError(e?.message || "No se pudo leer la caja"))
    return () => { vivo = false }
  }, [sid, verCaja])

  const borrador = (l: LineaCaja[], e: number) => { setLineas(l); setEfectivo(e); localStorage.setItem(clave(sid), JSON.stringify({ lineas: l, efectivo: e })) }
  const recargar = () => { verCaja(sid).catch((e) => toast.error("No se pudo actualizar la caja", e?.message)) }

  const anularCobro = async (c: PlanillaCaja["cobros"][number]) => {
    const motivo = window.prompt(`Se anula el cobro de ${formatPYG(c.monto)} a ${c.cliente} y la deuda vuelve a quedar pendiente. ¿Por qué se anula?`)?.trim()
    if (!motivo) return
    setOcupado(true)
    try { await api.accountsReceivable.voidPayment(c.id, motivo); toast.success("Cobro anulado"); recargar() }
    catch (e: any) { toast.error("No se pudo anular el cobro", e?.message) }
    finally { setOcupado(false) }
  }

  const cobradorNombre = cajas.find((c) => c.id === sid)?.cobrador_nombre
  const editable = caja?.estado === "abierta" && opera
  const abiertaAun = caja?.estado === "abierta"
  const cheques = lineas.filter((l) => l.tipo === "cheque")
  const movs = lineas.filter((l) => l.tipo !== "cheque")
  const otrasNotas = (plan?.devoluciones || []).filter((d) => d.estado !== "pendiente" && !plan!.facturas.some((f) => f.sale_id === d.sale_id))

  const cuenta = useMemo(() => {
    const r: Record<string, number> = { ...(caja?.rendicion || {}) }
    if (!abiertaAun) return { r, debe: Number(caja?.liquidation?.efectivo_esperado ?? r.total ?? 0) }
    const comp: Record<string, string> = { gasto: "gastos", otro_ingreso: "otros_ingresos", deposito: "depositos", anticipo: "anticipos", pago_proveedor: "pagos_proveedores", pagare_entregado: "pagares", cheque_devuelto: "cheques_devueltos", cobro_cheque_plazo: "cobros_cheques_plazo", cobro_cheque_devuelto: "cobros_cheques_devueltos", cobro_pagare: "cobros_pagares" }
    let debe = Number(r.total || 0)
    for (const m of MOVIMIENTOS) { const s = suma(movs, m.tipo); r[comp[m.tipo]] = Number(r[comp[m.tipo]] || 0) + s; debe += m.signo * s }
    return { r, debe }
  }, [caja, lineas, abiertaAun])

  const chequesTotal = abiertaAun ? suma(cheques) + (plan?.cobros || []).filter((c) => c.forma_pago === "cheque").reduce((a, c) => a + c.monto, 0) : Number(caja?.liquidation?.cheques_declarado || 0)
  const diferencia = efectivo + chequesTotal - cuenta.debe
  const montos = montosAutorizables(movs, efectivo, plan?.descuentos)
  const pideAut = Object.values(montos).some((m) => m > 0)
  const aut = plan?.autorizacion
  const coincide = !!aut && Object.keys(montos).every((k) => Number(aut.montos?.[k] || 0) === montos[k])
  const autorizada = !pideAut || (aut?.estado === "autorizada" && coincide)
  const pasada = Math.abs(diferencia) > (plan?.max_diferencia ?? 100000)
  const vacia = abiertaAun && !lineas.length && !efectivo && !chequesTotal && !Object.values(cuenta.r).some(Number)
  const conMotivo = pasada || vacia

  const hacer = async (f: () => Promise<unknown>, listo: string) => {
    setOcupado(true)
    try { await f(); toast.success(listo) } catch (e: any) { toast.error("No se pudo completar", e?.message); recargar() } finally { setOcupado(false) }
  }
  const pedirAut = () => hacer(async () => {
    const detalle = movs.filter((l) => MOVIMIENTOS.find((m) => m.tipo === l.tipo)?.aut).map((l) => `${TIPOS_LINEA[l.tipo]}: ${l.concepto || ""} ${formatPYG(l.monto)}${l.account_code ? ` (cta. ${l.account_code} ${l.account_name || ""})` : ""}`).join("\n")
    await api.distribuidora.rutaCaja.requestAuth(sid, { ...montos, observaciones: detalle || undefined })
    await verCaja(sid)
  }, "Autorización pedida")
  const enviar = () => hacer(async () => {
    await api.distribuidora.rutaCaja.closeSession(sid, {
      efectivo_declarado: efectivo, cheques_declarado: chequesTotal, pagares_declarado: 0, nc_aplicadas: 0, descuentos_autorizados: 0,
      diferencia_aprobada_motivo: conMotivo ? motivo.trim() || undefined : undefined,
      items: lineas.map(({ cliente: _c, ...l }) => ({ ...l, numero: l.numero || "", banco: l.banco || undefined, customer_id: l.customer_id || undefined, vencimiento: l.vencimiento || undefined, account_code: l.account_code || undefined, account_name: l.account_name || undefined, concepto: l.concepto || undefined, check_id: l.check_id || undefined, supplier_invoice_id: l.supplier_invoice_id || undefined })),
    })
    localStorage.removeItem(clave(sid))
    await Promise.all([verCaja(sid), verCajas(sid)])
  }, "Rendición enviada")

  const liq = caja?.liquidation
  const quitar = (l: LineaCaja) => editable && <button type="button" title="Quitar" className="text-red-500 hover:text-red-700 print:hidden" onClick={() => borrador(lineas.filter((x) => x !== l), efectivo)}><Trash2 className="h-4 w-4" /></button>

  return (
    <div className="mx-auto max-w-7xl space-y-4 p-4">
      <style>{"@media print { @page { size: A4; margin: 10mm } header.z-40, .fixed { display: none !important } }"}</style>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold">Rendición de caja{caja?.legacy_caja_id ? ` N° ${caja.legacy_caja_id}` : ""}</h1>
          {caja && <p className="text-sm text-slate-500">{nombreCaja({ ...caja, cobrador_nombre: cobradorNombre, patente: cajas.find((c) => c.id === sid)?.patente })} · abierta {formatDateTime(caja.opened_at)} · {sucursales.find((s) => s.codigo === (caja.sucursal || "1"))?.nombre || `sucursal ${caja.sucursal || "1"}`}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2 print:hidden">
          <input name="fecha" type="date" value={fecha} onChange={(e) => e.target.value && setFecha(e.target.value)} className={`${CAMPO} !w-auto`} />
          <select name="caja" value={sid} onChange={(e) => setSid(e.target.value)} disabled={!cajas.length} className={`${CAMPO} !w-auto max-w-xs`}>
            {!cajas.length && <option value="">Sin cajas</option>}
            {cajas.map((c) => <option key={c.id} value={c.id}>{nombreCaja(c)}</option>)}
          </select>
          {caja && sucursales.length > 1 && hasPermission("ruta_caja:authorize") && (
            <select name="sucursal" aria-label="Sucursal de la caja" title="Sucursal de la caja" value={caja.sucursal || "1"} className={`${CAMPO} !w-auto`}
              onChange={(e) => { const n = e.target.value; hacer(async () => { await api.distribuidora.rutaCaja.cambiarSucursal(sid, n); await verCaja(sid) }, "Sucursal cambiada") }}>
              {sucursales.map((s) => <option key={s.codigo} value={s.codigo}>{s.nombre}</option>)}
            </select>
          )}
          {opera && <button type="button" className={BOTON} onClick={() => setAbierto({ m: "abrir" })}><Plus className="h-4 w-4" /> Abrir caja</button>}
          {caja && <button type="button" className={BOTON} onClick={() => setAbierto({ m: "facturas" })}><Printer className="h-4 w-4" /> Facturas</button>}
          {caja && <button type="button" className={BOTON} onClick={() => window.print()}><Printer className="h-4 w-4" /> Imprimir</button>}
        </div>
      </div>

      {error && <div className="flex gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800"><AlertCircle className="h-5 w-5 shrink-0" />{error}</div>}
      {cargando || (sid && !caja && !error) ? <div className="flex h-40 items-center justify-center"><Loader2 className="h-8 w-8 animate-spin text-slate-400" /></div>
        : !caja || !plan ? !error && <div className="rounded-lg border border-slate-200 bg-slate-50 dark:bg-slate-900 p-6 text-center text-sm text-slate-500">No hay cajas del {formatDate(fecha)}. La de una carga se abre sola al facturarla.</div>
        : (
          <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
            <div className="space-y-4">
              {liq && ["observada", "rechazada"].includes(liq.estado) && abiertaAun && (
                <div className="rounded-lg border border-orange-200 bg-orange-50 p-3 text-sm text-orange-800"><b>Rendición {liq.estado}.</b> {liq.observaciones || "Sin nota."} Corregila y volvé a enviarla.</div>
              )}
              <Seccion titulo={`Facturas de la carga (${plan.facturas.length})`} total={cuenta.r.facturas || 0} vacio={plan.facturas.length ? undefined : "Esta caja no tiene facturas de una carga."}
                accion={editable && <button type="button" className={BOTON} onClick={() => setAbierto({ m: "servicio" })}><Plus className="h-4 w-4" /> Factura de servicio</button>}>
                <table className="w-full text-sm">
                  <thead className="text-xs text-slate-500"><tr><th className="px-4 py-2 text-left">Factura</th><th className="px-2 py-2 text-left">Cliente</th><th className="px-2 py-2 text-right">Total</th><th className="px-4 py-2 text-right">Cómo se pagó</th></tr></thead>
                  <tbody>{plan.facturas.map((f) => (
                    <tr key={f.sale_id} data-factura={f.numero} data-codigo={f.codigo} className="border-t border-slate-100 dark:border-slate-800">
                      <td className="whitespace-nowrap px-4 py-2 font-mono text-xs">{f.numero}</td>
                      <td className="px-2 py-2">{f.cliente || "Sin cliente"}</td>
                      <td className="whitespace-nowrap px-2 py-2 text-right font-mono">{formatPYG(f.total)}{f.devuelto > 0 && <div className="text-xs text-orange-700">devolvió {formatPYG(f.devuelto)}</div>}{f.aplicado > 0 && <div className="text-xs text-orange-700">descontado de otras notas {formatPYG(f.aplicado)}</div>}</td>
                      <td className="whitespace-nowrap px-4 py-2 text-right">
                        {f.condicion === "credito" ? <span className="text-xs font-semibold text-violet-700">A crédito{f.forma_pago === "cheque_plazo" && ", con cheque a plazo"}</span> : f.firmado != null ? <span className="text-xs font-semibold text-violet-700">Firmada {formatPYG(f.firmado)}</span>
                          : editable && f.devuelto < f.total ? <button type="button" className="text-xs font-semibold text-blue-600 hover:underline print:hidden" onClick={() => setAbierto({ m: "firma", f })}>Firmó</button> : <span className="text-xs text-slate-500">Contado</span>}
                        {f.forma_pago === "cheque_dia" && <span className="ml-2 text-xs text-slate-500">con cheque al día</span>}
                        {editable && f.devuelto < f.total && <button type="button" className="ml-3 text-xs font-semibold text-blue-600 hover:underline print:hidden" onClick={() => setAbierto({ m: "devolucion", f })}>Devolvió</button>}
                      </td>
                    </tr>))}</tbody>
                </table>
              </Seccion>

              {plan.devoluciones.some((d) => d.estado === "pendiente") && <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">Falta aprobar en Devoluciones: {plan.devoluciones.filter((d) => d.estado === "pendiente").map((d) => `${d.numero} (${formatPYG(d.total)})`).join(", ")}. Mientras tanto no se descuenta de la caja.</div>}

              <Seccion titulo="Notas de crédito de otras facturas" total={otrasNotas.reduce((a, d) => a + d.total, 0)} vacio={otrasNotas.length ? undefined : "Sin notas de facturas entregadas en otra carga."}
                accion={editable && <button type="button" className={BOTON} onClick={() => setAbierto({ m: "nota" })}><Plus className="h-4 w-4" /> Nota de crédito</button>}>
                <table className="w-full text-sm"><tbody>{otrasNotas.map((d) => (
                  <tr key={d.id} data-nota={d.numero} className="border-t border-slate-100 dark:border-slate-800 first:border-0"><td className="px-4 py-2">{d.cliente}<div className="text-xs text-slate-500">{d.numero} · factura {d.factura}</div></td><td className="px-4 py-2 text-right font-mono">{formatPYG(d.total)}</td></tr>))}</tbody></table>
              </Seccion>

              <Seccion titulo="Cobros a clientes" total={plan.cobros.reduce((a, c) => a + c.monto, 0)} vacio={plan.cobros.length ? undefined : "Sin cobros de facturas anteriores."}
                accion={editable && <button type="button" className={BOTON} onClick={() => setAbierto({ m: "cobro" })}><Plus className="h-4 w-4" /> Cobro</button>}>
                <table className="w-full text-sm"><tbody>{plan.cobros.map((c) => (
                  <tr key={c.id} className="border-t border-slate-100 dark:border-slate-800 first:border-0"><td className="px-4 py-2">{c.cliente}<div className="text-xs text-slate-500">{c.documentos}</div></td><td className="px-2 py-2 text-xs capitalize">{c.forma_pago}</td><td className="px-4 py-2 text-right font-mono">{formatPYG(c.monto)}</td>
                    {editable && <td className="w-20 px-3 text-right print:hidden"><button type="button" disabled={ocupado} className="text-xs font-semibold text-red-600 hover:underline disabled:opacity-50" onClick={() => anularCobro(c)}>Anular</button></td>}</tr>))}</tbody></table>
              </Seccion>

              <Seccion titulo="Cheques recibidos por facturas de contado" total={suma(cheques)} vacio={cheques.length ? undefined : "Sin cheques."}
                accion={editable && <button type="button" className={BOTON} onClick={() => setAbierto({ m: "cheque" })}><Plus className="h-4 w-4" /> Cheque</button>}>
                <table className="w-full text-sm"><tbody>{cheques.map((l, i) => (
                  <tr key={i} className="border-t border-slate-100 dark:border-slate-800 first:border-0"><td className="px-4 py-2">{l.cliente || l.concepto}<div className="text-xs text-slate-500">{l.banco} N° {l.numero}</div></td><td className="px-2 py-2 text-xs">Se cobra el {formatDate(l.vencimiento)}</td><td className="px-2 py-2 text-right font-mono">{formatPYG(l.monto)}</td><td className="w-10 px-3">{quitar(l)}</td></tr>))}</tbody></table>
              </Seccion>

              <Seccion titulo="Gastos, depósitos y otros movimientos" vacio={movs.length ? undefined : "Sin otros movimientos."}
                accion={editable && <div className="flex gap-2"><button type="button" className={BOTON} onClick={() => setAbierto({ m: "pago" })}><Plus className="h-4 w-4" /> Pago a proveedor</button><button type="button" className={BOTON} onClick={() => setAbierto({ m: "mov" })}><Plus className="h-4 w-4" /> Movimiento</button></div>}>
                <table className="w-full text-sm"><tbody>{movs.map((l, i) => (
                  <tr key={i} className="border-t border-slate-100 dark:border-slate-800 first:border-0"><td className="px-4 py-2">{l.funcionario ? `${l.funcionario}: ` : ""}{l.concepto || TIPOS_LINEA[l.tipo] || l.tipo}<div className="text-xs text-slate-500">{TIPOS_LINEA[l.tipo] || l.tipo}{l.numero && l.numero !== "S/N" ? ` · N° ${l.numero}` : ""}{l.account_code ? ` · ${l.account_code} ${l.account_name || ""}` : ""}{l.employee_codigo ? ` · se descuenta ${(l.cuotas || 1) > 1 ? `en ${l.cuotas} cuotas ` : ""}desde el ${formatDate(l.vencimiento)}` : ""}</div>
                    {l.employee_codigo && <button type="button" className="text-xs font-semibold text-blue-600 hover:underline print:hidden" onClick={() => { if (!imprimirComprobantePersonal({ codigo: l.employee_codigo, nombre: l.funcionario, tipo: "Anticipo a personal", concepto: l.concepto, monto: l.monto, fecha: caja.fecha, descuentaDesde: l.vencimiento, cuotas: l.cuotas })) toast.error("El navegador bloqueó la ventana del comprobante") }}>Comprobante para firmar</button>}</td><td className="whitespace-nowrap px-2 py-2 text-right font-mono">{(MOVIMIENTOS.find((m) => m.tipo === l.tipo)?.signo ?? -1) * l.monto > 0 ? "+" : "−"} {formatPYG(Math.abs(l.monto))}</td><td className="w-10 px-3">{quitar(l)}</td></tr>))}</tbody></table>
              </Seccion>
            </div>

            <aside className="h-fit space-y-4 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-4 lg:sticky lg:top-4">
              <div className="flex items-center justify-between"><h2 className="font-bold">Cuenta de la caja</h2><span className={`rounded px-2 py-0.5 text-xs font-semibold ${ESTADO[caja.estado] || "bg-slate-100"}`}>{caja.estado}</span></div>
              <dl className="space-y-1 text-sm">
                {COMPONENTES.filter(([k]) => Number(cuenta.r[k] || 0) !== 0).map(([k, label, signo]) => (
                  <div key={k} className="flex justify-between gap-2"><dt className="text-slate-600 dark:text-slate-300">{label}</dt><dd className="whitespace-nowrap font-mono">{signo > 0 ? "+" : "−"} {formatPYG(cuenta.r[k])}</dd></div>))}
                <div className="flex justify-between border-t border-slate-200 dark:border-slate-700 pt-2 font-bold"><dt>Tiene que entregar</dt><dd data-dato="debe" className="font-mono">{formatPYG(cuenta.debe)}</dd></div>
              </dl>
              <div className="space-y-2 text-sm">
                <div className="flex items-center justify-between gap-3"><label htmlFor="efectivo" className="font-semibold">Efectivo</label>
                  {editable ? <div className="w-44"><Monto name="efectivo" negativo value={efectivo} onChange={(n) => borrador(lineas, n)} /></div> : <span className="font-mono">{formatPYG(efectivo)}</span>}</div>
                <div className="flex justify-between"><span className="font-semibold">Cheques</span><span className="font-mono">{formatPYG(chequesTotal)}</span></div>
                <div className={`flex justify-between rounded-lg p-2 font-bold ${diferencia === 0 ? "bg-emerald-50 text-emerald-800" : diferencia < 0 ? "bg-red-50 text-red-700" : "bg-amber-50 text-amber-800"}`}>
                  <span>{diferencia === 0 ? "Sin diferencia" : diferencia < 0 ? "Falta" : "Sobra"}</span><span data-dato="diferencia" className="font-mono">{formatPYG(Math.abs(diferencia))}</span></div>
              </div>
              {editable && (
                <div className="space-y-3 print:hidden">
                  {pideAut && (autorizada ? <p className="flex gap-2 text-sm text-emerald-700"><CheckCircle className="h-4 w-4 shrink-0" /> Movimientos autorizados{aut?.autorizado_por ? ` por ${aut.autorizado_por}` : ""}.</p>
                    : aut?.estado === "pendiente" && coincide ? <div className="text-sm text-amber-800">Esperando que un supervisor autorice los movimientos. <button type="button" className="font-semibold text-blue-600 hover:underline" onClick={recargar}>Actualizar</button></div>
                    : <div className="space-y-2"><p className="text-sm text-slate-600 dark:text-slate-300">{aut && !coincide ? "Los montos cambiaron desde el último pedido de autorización." : "Los gastos, anticipos, ingresos y pagos los autoriza otra persona antes de cerrar."}</p>
                        <button type="button" disabled={ocupado} onClick={pedirAut} className="w-full rounded-lg border border-amber-400 bg-amber-50 py-2 text-sm font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50">Pedir autorización</button></div>)}
                  {conMotivo && <div><label className="mb-1 block text-xs font-bold text-red-700">{vacia ? "La caja no tiene movimientos" : `La diferencia pasa de ${formatPYG(plan.max_diferencia)}`}: la cierra un gerente, con motivo</label><input name="motivo" className={CAMPO} value={motivo} onChange={(e) => setMotivo(e.target.value)} /></div>}
                  <button type="button" disabled={ocupado || !autorizada || (conMotivo && !motivo.trim())} onClick={enviar} className="flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 py-2.5 text-sm font-bold text-white hover:bg-blue-700 disabled:opacity-50">{ocupado && <Loader2 className="h-4 w-4 animate-spin" />} Enviar rendición</button>
                  <button type="button" disabled={ocupado} className={`${BOTON} w-full justify-center`} onClick={() => hacer(async () => { await api.distribuidora.rutaCaja.virtualClose(sid); await verCaja(sid); setTimeout(() => window.print(), 300) }, "Cierre virtual registrado")}>Cierre virtual e imprimir</button>
                </div>
              )}
              {!abiertaAun && liq && <p className="text-sm">{liq.estado === "autorizada" ? <span className="flex gap-2 text-emerald-700"><CheckCircle className="h-4 w-4" /> Rendición autorizada</span> : "Enviada. Falta que otro supervisor la autorice en Liquidaciones."}</p>}
              {caja.cierre_virtual_at && <p className="text-xs text-slate-500">Cierre virtual: {formatDateTime(caja.cierre_virtual_at)}. No rinde la caja.</p>}
            </aside>
            <div className="hidden print:flex justify-around gap-10 pt-20 text-center text-sm" data-panel="firmas">
              {["Cajero", cobradorNombre || "Cobrador"].map((n, i) => <div key={i} className="w-64 border-t border-black pt-1">{n}<div className="text-xs">{i ? "Cobrador" : "Firma y aclaración"}</div></div>)}
            </div>
          </div>
        )}

      {caja && abierto?.m === "cobro" && <CobroModal session={caja} onClose={() => setAbierto(null)} onDone={recargar} />}
      {caja && abierto?.m === "firma" && <FirmaModal session={caja} factura={abierto.f} onClose={() => setAbierto(null)} onDone={recargar} />}
      {caja && abierto?.m === "devolucion" && <DevolucionModal session={caja} factura={abierto.f} onClose={() => setAbierto(null)} onDone={recargar} />}
      {caja && plan && abierto?.m === "nota" && <NotaOtraFacturaModal session={caja} propias={plan.facturas} onClose={() => setAbierto(null)} onDone={recargar} />}
      {caja && abierto?.m === "facturas" && <ImprimirFacturasModal de={{ session_id: caja.id }} titulo={`Caja del ${formatDate(fecha)}`} onClose={() => setAbierto(null)} />}
      {caja && abierto?.m === "servicio" && <ServicioModal session={caja} onClose={() => setAbierto(null)} onDone={recargar} />}
      {caja && (abierto?.m === "cheque" || abierto?.m === "mov") && <LineaModal cheque={abierto.m === "cheque"} session={caja} onClose={() => setAbierto(null)} onAdd={(l) => borrador([...lineas, l], efectivo)} />}
      {caja && abierto?.m === "pago" && <PagoProveedorModal cargadas={lineas} onClose={() => setAbierto(null)} onAdd={(l) => borrador([...lineas, ...l], efectivo)} />}
      {abierto?.m === "abrir" && <AbrirCajaModal fecha={fecha} onClose={() => setAbierto(null)} onOpened={(id) => verCajas(id)} />}
    </div>
  )
}
