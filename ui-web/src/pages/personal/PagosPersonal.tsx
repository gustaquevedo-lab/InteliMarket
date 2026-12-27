import { useCallback, useEffect, useState } from "react"
import { pagosPersonalApi, hoyPy, type OrdenPagoPersonal, type PagosPersonal as Datos } from "../../api/distribuidoraB"
import { useToast } from "../../context/ToastContext"
import { useConfirm } from "../../components/ConfirmDialog"
import { formatPYG } from "../../utils/format"

const MEDIO: Record<string, string> = { transferencia: "Transferencia", efectivo: "Efectivo, en sobres", cheque: "Cheque" }
const fecha = (iso?: string | null) => iso ? iso.split("-").reverse().join("/") : ""

/** Pago de lo aprobado en SueldOK. Registra pagos ya hechos en el banco: no transfiere dinero. */
export default function PagosPersonal() {
  const toast = useToast()
  const confirm = useConfirm()
  const [datos, setDatos] = useState<Datos | null>(null)
  const [bancos, setBancos] = useState<any[]>([])
  const [abierta, setAbierta] = useState<string | null>(null)
  const [pago, setPago] = useState({ bank_account_id: "", fecha: hoyPy(), referencia: "" })
  const [busy, setBusy] = useState(false)

  const fallo = useCallback((e: any) => toast.error("No se pudo completar", e?.message), [toast])
  const cargar = useCallback(() => pagosPersonalApi.listar().then(setDatos).catch(fallo), []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    cargar()
    pagosPersonalApi.bancos().then((b) => setBancos(b.filter((x) => x.activo !== false && (x.moneda || "PYG") === "PYG"))).catch(fallo)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const hacer = async (tarea: () => Promise<unknown>) => {
    setBusy(true)
    try { await tarea(); await cargar() } catch (e) { fallo(e) } finally { setBusy(false) }
  }

  const registrar = async (o: OrdenPagoPersonal) => {
    if (!(await confirm({ title: `Registrar el pago de ${formatPYG(o.monto)}`, message: `${o.concepto}, ${MEDIO[o.medio].toLowerCase()}. Queda asentado y descontado del banco con fecha ${fecha(pago.fecha)}. El dinero se transfiere aparte, desde el banco.`, confirmText: "Registrar pago" }))) return
    await hacer(async () => {
      const r = await pagosPersonalApi.pagar(o.id, { ...pago, bank_account_id: pago.bank_account_id || undefined })
      setAbierta(null)
      if (r.sueldok_estado === "error") toast.error("El pago quedó registrado, pero SueldOK no lo recibió", r.mensaje)
      else toast.success("Pago registrado", r.mensaje || (r.sueldok_estado === "avisado" ? "SueldOK ya lo tiene como pagado" : undefined))
    })
  }

  const anular = async (o: OrdenPagoPersonal) => {
    const motivo = window.prompt(`Motivo para anular ${o.numero}, ${o.concepto}`)?.trim()
    if (motivo) await hacer(async () => { const r = await pagosPersonalApi.anular(o.id, motivo); toast.success("Orden anulada", r.aviso || undefined) })
  }

  if (!datos) return <p className="text-sm text-gray-400 py-6">Cargando…</p>
  return (
    <div className="space-y-4 max-w-5xl">
      {datos.aviso && <p className="text-sm text-amber-600 font-bold">{datos.aviso}</p>}
      <div className="card p-4 space-y-2">
        <h3 className="font-bold">Falta preparar</h3>
        {!datos.por_pagar.length && <p className="text-sm text-gray-500">Nada aprobado sin orden de pago. Los sueldos aparecen acá al registrar el cierre del mes.</p>}
        {datos.por_pagar.map((p) => (
          <div key={p.tipo + p.clave} className="flex flex-wrap items-center gap-3 border-b border-gray-100 dark:border-gray-800 py-2 last:border-0">
            <span className="flex-1 min-w-48">{p.concepto}</span>
            <strong className="tabular-nums">{formatPYG(p.monto)}</strong>
            <button className="btn-outline" disabled={busy} onClick={() => hacer(() => pagosPersonalApi.preparar(p.tipo, p.clave))}>Preparar pago</button>
          </div>
        ))}
        {datos.ips.map((i) => <p key={i.periodo_ym} className="text-sm text-gray-500">IPS de {i.periodo_ym}: {formatPYG(i.monto)}, vence el {fecha(i.vence)}. Se paga cargando la factura del IPS en Compras.</p>)}
      </div>

      <div className="card p-4 space-y-2">
        <h3 className="font-bold">Órdenes de pago</h3>
        {!datos.ordenes.length && <p className="text-sm text-gray-500">Todavía no hay órdenes.</p>}
        {datos.ordenes.map((o) => (
          <div key={o.id} className={`border-b border-gray-100 dark:border-gray-800 py-3 last:border-0 ${o.estado === "anulada" ? "opacity-50" : ""}`}>
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex-1 min-w-48">
                <p className="font-bold">{o.concepto}</p>
                <p className="text-sm text-gray-500">{o.numero} · {MEDIO[o.medio]} · {o.personas.length} {o.personas.length === 1 ? "persona" : "personas"}</p>
              </div>
              <strong className="tabular-nums">{formatPYG(o.monto)}</strong>
              <div className="flex gap-3 text-sm font-bold">
                {o.estado === "registrada" && <button className="btn-primary" disabled={busy} onClick={() => { setAbierta(abierta === o.id ? null : o.id); setPago({ bank_account_id: "", fecha: hoyPy(), referencia: "" }) }}>Registrar pago</button>}
                <button className="text-primary" onClick={() => pagosPersonalApi.excel(o).catch(fallo)}>Lista en Excel</button>
                {o.estado !== "anulada" && <button className="text-red-600" disabled={busy} onClick={() => anular(o)}>Anular</button>}
              </div>
            </div>
            {o.estado === "pagada" && <p className="text-sm text-emerald-700">Pagada el {fecha(o.fecha_pago)}{o.banco ? `, ${o.banco}` : ""}{o.referencia ? `, comprobante ${o.referencia}` : ""}.{o.sueldok_estado === "avisado" ? " SueldOK avisado." : ""}</p>}
            {o.estado === "anulada" && <p className="text-sm">Anulada: {o.motivo_anulacion}</p>}
            {o.sueldok_estado === "error" && o.estado === "pagada" && <p className="text-sm text-amber-600">SueldOK no recibió el aviso: {o.sueldok_error}. <button className="font-bold underline" disabled={busy} onClick={() => hacer(async () => { const r = await pagosPersonalApi.avisar(o.id); if (r.sueldok_estado === "error") throw new Error(r.mensaje) })}>Reintentar</button></p>}
            {abierta === o.id && (
              <div className="mt-3 grid gap-3 md:grid-cols-4 items-end">
                {o.monto > 0 && <label className="block md:col-span-2"><span className="input-label">Cuenta de donde salió</span>
                  <select className="input-field" value={pago.bank_account_id} onChange={(e) => setPago({ ...pago, bank_account_id: e.target.value })}>
                    <option value="">Elegir cuenta…</option>
                    {bancos.map((b) => <option key={b.id} value={b.id}>{b.banco} {b.numero_cuenta}</option>)}
                  </select></label>}
                <label className="block"><span className="input-label">Fecha de pago</span><input type="date" max={hoyPy()} className="input-field" value={pago.fecha} onChange={(e) => setPago({ ...pago, fecha: e.target.value })} /></label>
                <label className="block"><span className="input-label">Comprobante</span><input className="input-field" maxLength={100} value={pago.referencia} onChange={(e) => setPago({ ...pago, referencia: e.target.value })} /></label>
                <button className="btn-primary md:col-span-4" disabled={busy || !pago.fecha || (o.monto > 0 && !pago.bank_account_id)} onClick={() => registrar(o)}>Registrar pago de {formatPYG(o.monto)}</button>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
