import { useCallback, useEffect, useState } from "react"
import { Loader2 } from "lucide-react"
import { api, type LineaPendiente } from "../../api"
import { Modal } from "../../components/Modal"

const n = (v: number) => Number(v).toLocaleString("es-PY")
const dia = (f: string) => new Date(f).toLocaleDateString("es-PY", { timeZone: "America/Asuncion" })
const grupo = (l: LineaPendiente) => [l.customer_id, l.warehouse_id, l.condicion, l.plazo_dias].join("|")

/** Lo que un pedido no pudo llevar por falta de mercadería (regla 01-09): se vuelve a cargar como pedido o se quita. */
export default function PendientesModal({ onClose, onCambio }: { onClose: () => void; onCambio: () => void }) {
  const [filas, setFilas] = useState<LineaPendiente[] | null>(null)
  const [elegidas, setElegidas] = useState<string[]>([])
  const [soloHay, setSoloHay] = useState(false)
  const [ocupado, setOcupado] = useState(false)
  const [error, setError] = useState("")
  const [aviso, setAviso] = useState("")

  const cargar = useCallback(
    () => api.salesOrders.pendientes().then(setFilas).catch((e) => setError(e?.message || "No se pudieron leer los pendientes")),
    [])
  useEffect(() => { cargar() }, [cargar])

  const hacer = async (accion: () => Promise<string>) => {
    setOcupado(true); setError(""); setAviso("")
    try { setAviso(await accion()); setElegidas([]); onCambio() }
    catch (e) { setError((e as Error)?.message || "No se pudo completar") }
    await cargar()
    setOcupado(false)
  }
  const reincorporar = () => hacer(async () => {
    const p = await api.salesOrders.reincorporarPendientes(elegidas)
    return `Se creó el pedido ${p.numero}${p.estado === "pendiente_aprobacion" ? ", que espera aprobación" : ""}.`
  })
  const quitar = () => {
    if (window.confirm(`¿Quitar ${elegidas.length} de la lista de pendientes?`))
      hacer(async () => `Se quitaron ${(await api.salesOrders.quitarPendientes(elegidas)).quitadas}.`)
  }

  const visibles = (filas ?? []).filter((f) => !soloHay || f.disponible >= f.cantidad)
  const actual = filas?.find((f) => f.id === elegidas[0])
  const marcar = (f: LineaPendiente) => setElegidas((e) => e.includes(f.id) ? e.filter((x) => x !== f.id) : [...e, f.id])

  return (
    <Modal open onClose={onClose} title="Pendientes por falta de mercadería" size="xl">
      <div className="space-y-4 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-gray-600 dark:text-gray-300">Lo que los vendedores pidieron y no había. Se guarda 30 días.</p>
          <label className="flex items-center gap-2 text-gray-700 dark:text-gray-200">
            <input type="checkbox" name="solo_hay" checked={soloHay} onChange={(e) => { setSoloHay(e.target.checked); setElegidas([]) }} /> Solo lo que ya hay
          </label>
        </div>
        {error && <p className="text-red-600">{error}</p>}
        {aviso && <p className="text-emerald-700 dark:text-emerald-400">{aviso}</p>}
        {!error && !filas && <Loader2 className="h-5 w-5 animate-spin text-gray-400" />}
        {filas && !visibles.length && <p className="py-6 text-center text-gray-500">No hay nada pendiente.</p>}
        {!!visibles.length && (
          <div className="max-h-[55vh] overflow-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-200 text-left text-xs text-gray-500 dark:border-gray-700">
                  <th className="py-2 pr-2" /><th className="px-2">Cliente</th><th className="px-2">Producto</th>
                  <th className="px-2 text-right">Pidió</th><th className="px-2 text-right">Hay</th><th className="px-2 text-right">Precio</th><th className="pl-2">Fecha</th>
                </tr>
              </thead>
              <tbody>
                {visibles.map((f) => (
                  <tr key={f.id} className="border-b border-gray-100 align-top dark:border-gray-800">
                    <td className="py-2 pr-2">
                      <input type="checkbox" aria-label={`Elegir ${f.nombre} de ${f.cliente}`} checked={elegidas.includes(f.id)}
                        disabled={ocupado || (!!actual && grupo(actual) !== grupo(f))} onChange={() => marcar(f)} />
                    </td>
                    <td className="px-2 py-2">
                      <span className="font-medium text-gray-900 dark:text-white">{f.cliente}</span>
                      <div className="text-xs text-gray-500">Vendedor {f.vendedor_codigo ?? "—"} · {f.condicion === "credito" ? `${f.plazo_dias ?? 15} días` : "contado"}</div>
                    </td>
                    <td className="px-2 py-2 text-gray-700 dark:text-gray-200">{f.nombre} <span className="text-gray-500">({f.sku})</span></td>
                    <td className="px-2 py-2 text-right font-mono">{n(f.cantidad)}</td>
                    <td className={`px-2 py-2 text-right font-mono font-bold ${f.disponible >= f.cantidad ? "text-emerald-600" : "text-red-600"}`}>{n(f.disponible)}</td>
                    <td className="px-2 py-2 text-right font-mono">{n(f.precio_unitario - f.descuento_unitario)}</td>
                    <td className="py-2 pl-2 text-gray-500">{dia(f.fecha)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="flex flex-wrap items-center justify-end gap-3">
          <span className="mr-auto text-xs text-gray-500">{elegidas.length ? `${elegidas.length} elegidas de ${actual?.cliente}` : "Elegí líneas de un cliente"}</span>
          <button onClick={quitar} disabled={ocupado || !elegidas.length} className="rounded-lg border border-gray-300 px-4 py-2 font-medium disabled:opacity-40 dark:border-gray-600">Quitar</button>
          <button onClick={reincorporar} disabled={ocupado || !elegidas.length} className="rounded-lg bg-amber-500 px-4 py-2 font-semibold text-slate-950 disabled:opacity-40">Volver a cargar</button>
        </div>
      </div>
    </Modal>
  )
}
