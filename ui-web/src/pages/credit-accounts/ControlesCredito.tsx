import { useState, useEffect, useCallback } from "react"
import { creditoControlesApi } from "../../api/distribuidoraA"
import { usePermissions } from "../../context/PermissionsContext"
import { useToast } from "../../context/ToastContext"
import { formatPYG, formatDate } from "../../utils/format"
import CustomerSearchInput from "../../components/CustomerSearchInput"
import { gs } from "../../utils/money"
import { FichaCreditoCliente } from "./FichaCredito"

const VACIO = { customer_id: "", numero: "", banco: "", monto: "", fecha_cheque: "" }

export default function ControlesCredito() {
  const toast = useToast()
  const { hasPermission } = usePermissions()
  const puede = hasPermission("customers:credit_limit")
  const [niveles, setNiveles] = useState({ encargado_max: "", gerente_max: "" })
  const [autorizaciones, setAutorizaciones] = useState<any[]>([])
  const [cheque, setCheque] = useState(VACIO)
  const [motivo, setMotivo] = useState("")
  const [tipos, setTipos] = useState<string[]>(["L", "S", "D"])
  const [busy, setBusy] = useState(false)

  const cargar = useCallback(async () => {
    try {
      const [n, a] = await Promise.all([creditoControlesApi.niveles(), creditoControlesApi.autorizaciones("pendiente")])
      setNiveles({ encargado_max: String(n.encargado_max), gerente_max: String(n.gerente_max) })
      setAutorizaciones(a)
    } catch (e: any) {
      toast.error("No se pudieron cargar los controles de crédito", e?.message)
    }
  }, [toast])
  useEffect(() => { cargar() }, [cargar])

  const run = async (fn: () => Promise<string>) => {
    setBusy(true)
    try { toast.success("Listo", await fn()); await cargar() }
    catch (e: any) { toast.error("No se pudo completar", e?.message) }
    finally { setBusy(false) }
  }

  return (
    <div className="space-y-6 text-xs">
      <div className="card p-5 space-y-3">
        <h3 className="text-base font-bold text-gray-900 dark:text-white">Autorización previa de cheques</h3>
        {puede && (
          <form className="flex flex-wrap gap-2 items-end" onSubmit={e => {
            e.preventDefault()
            run(async () => {
              await creditoControlesApi.autorizar({ ...cheque, monto: gs(Number(cheque.monto)), banco: cheque.banco || null, fecha_cheque: cheque.fecha_cheque || null })
              setCheque(VACIO)
              return "Cheque autorizado"
            })
          }}>
            <div className="w-full max-w-md"><CustomerSearchInput label="Cliente" required customerId={cheque.customer_id || undefined}
              onSelectCustomer={c => setCheque(q => ({ ...q, customer_id: c.id }))} onClear={() => setCheque(q => ({ ...q, customer_id: "" }))} /></div>
            <label>Número<input required className="input-field" value={cheque.numero} onChange={e => setCheque({ ...cheque, numero: e.target.value })} /></label>
            <label>Banco<input className="input-field" value={cheque.banco} onChange={e => setCheque({ ...cheque, banco: e.target.value })} /></label>
            <label>Monto (Gs)<input required type="number" min="1" className="input-field font-mono" value={cheque.monto} onChange={e => setCheque({ ...cheque, monto: e.target.value })} /></label>
            <label>Fecha del cheque<input type="date" className="input-field" value={cheque.fecha_cheque} onChange={e => setCheque({ ...cheque, fecha_cheque: e.target.value })} /></label>
            <button className="btn-primary text-xs" disabled={busy}>Autorizar</button>
          </form>
        )}
        {puede && cheque.customer_id && <FichaCreditoCliente customerId={cheque.customer_id} />}
        {autorizaciones.length === 0 ? <p className="text-gray-400">No hay autorizaciones pendientes.</p> : (
          <table className="w-full text-left">
            <thead className="text-gray-500 uppercase text-[10px]"><tr><th className="p-2">Fecha</th><th className="p-2">Cliente</th><th className="p-2">Cheque</th><th className="p-2 text-right">Monto</th><th /></tr></thead>
            <tbody>
              {autorizaciones.map(a => (
                <tr key={a.id} className="border-t border-gray-100 dark:border-gray-800">
                  <td className="p-2">{formatDate(a.created_at)}</td>
                  <td className="p-2">{a.customer_name}</td>
                  <td className="p-2">{a.numero}{a.banco ? ` · ${a.banco}` : ""}</td>
                  <td className="p-2 text-right font-mono">{formatPYG(Number(a.monto))}</td>
                  <td className="p-2 text-right">{puede && <button className="text-red-600" disabled={busy} onClick={() => confirm(`¿Anular la autorización del cheque ${a.numero}?`) && run(async () => { await creditoControlesApi.anular(a.id); return "Autorización anulada" })}>Anular</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card p-5 space-y-3">
        <h3 className="text-base font-bold text-gray-900 dark:text-white">Montos por nivel de aprobación</h3>
        <form className="flex flex-wrap gap-3 items-end" onSubmit={e => {
          e.preventDefault()
          run(async () => {
            await creditoControlesApi.guardarNiveles({ encargado_max: gs(Number(niveles.encargado_max)), gerente_max: gs(Number(niveles.gerente_max)) })
            return "Montos guardados"
          })
        }}>
          <label>Encargado hasta (Gs)<input required type="number" min="0" disabled={!puede} className="input-field font-mono" value={niveles.encargado_max} onChange={e => setNiveles({ ...niveles, encargado_max: e.target.value })} /></label>
          <label>Gerente hasta (Gs)<input required type="number" min="0" disabled={!puede} className="input-field font-mono" value={niveles.gerente_max} onChange={e => setNiveles({ ...niveles, gerente_max: e.target.value })} /></label>
          <span className="text-gray-500">Por encima del monto de Gerente aprueba Director.</span>
          {puede && <button className="btn-primary text-xs" disabled={busy}>Guardar</button>}
        </form>
      </div>

      {puede && (
        <div className="card p-5 space-y-3">
          <h3 className="text-base font-bold text-red-600">Suspensión masiva de crédito</h3>
          <p className="text-gray-500">Pasa a "N" (sin crédito) todas las cuentas de los tipos marcados, en toda la empresa.</p>
          <div className="flex gap-4">
            {["L", "S", "D", "C"].map(t => (
              <label key={t} className="flex items-center gap-1"><input type="checkbox" checked={tipos.includes(t)} onChange={e => setTipos(prev => e.target.checked ? [...prev, t] : prev.filter(x => x !== t))} /> Tipo {t}</label>
            ))}
          </div>
          <input className="input-field" placeholder="Motivo (obligatorio)" value={motivo} onChange={e => setMotivo(e.target.value)} />
          <button className="btn-ghost text-xs text-red-600" disabled={busy || !motivo.trim() || tipos.length === 0}
            onClick={() => confirm(`Se suspenderá el crédito de todas las cuentas tipo ${tipos.join(", ")}. ¿Continuar?`) && run(async () => {
              const r = await creditoControlesApi.suspenderMasivo(motivo.trim(), tipos)
              setMotivo("")
              return `${r.afectados} cuentas suspendidas`
            })}>
            Suspender crédito
          </button>
        </div>
      )}
    </div>
  )
}
