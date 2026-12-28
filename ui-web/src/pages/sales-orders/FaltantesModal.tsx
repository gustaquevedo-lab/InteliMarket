import { useEffect, useState } from "react"
import { Loader2 } from "lucide-react"
import { api, type FaltanteDePedido } from "../../api"
import { Modal } from "../../components/Modal"

const n = (v: number) => Number(v).toLocaleString("es-PY")

/** Lo pedido y sin facturar contra la existencia de cada depósito (regla 02-18). */
export default function FaltantesModal({ onClose }: { onClose: () => void }) {
  const [todo, setTodo] = useState(false)
  const [filas, setFilas] = useState<FaltanteDePedido[] | null>(null)
  const [error, setError] = useState("")
  useEffect(() => {
    let vivo = true
    setFilas(null); setError("")
    api.salesOrders.faltantes(todo).then((f) => vivo && setFilas(f)).catch((e) => vivo && setError(e?.message || "No se pudo leer el informe"))
    return () => { vivo = false }
  }, [todo])

  return (
    <Modal open onClose={onClose} title="Faltantes de los pedidos" size="xl">
      <div className="space-y-4 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-gray-600 dark:text-gray-300">Pedidos sin facturar contra la existencia de su depósito.</p>
          <label className="flex items-center gap-2 text-gray-700 dark:text-gray-200">
            <input type="checkbox" name="todo" checked={todo} onChange={(e) => setTodo(e.target.checked)} /> Ver también lo que alcanza
          </label>
        </div>
        {error && <p className="text-red-600">{error}</p>}
        {!error && !filas && <Loader2 className="h-5 w-5 animate-spin text-gray-400" />}
        {filas?.length === 0 && <p className="py-6 text-center text-gray-500">{todo ? "No hay pedidos sin facturar." : "Alcanza la mercadería para todos los pedidos."}</p>}
        {!!filas?.length && (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-200 text-left text-xs text-gray-500 dark:border-gray-700">
                  <th className="py-2 pr-3">Producto</th><th className="px-3">Depósito</th><th className="px-3 text-right">Pedido</th>
                  <th className="px-3 text-right">Existencia</th><th className="pl-3 text-right">Falta</th>
                </tr>
              </thead>
              <tbody>
                {filas.map((f) => (
                  <tr key={f.warehouse_id + f.product_id} className="border-b border-gray-100 align-top dark:border-gray-800">
                    <td className="py-2 pr-3">
                      <span className="font-medium text-gray-900 dark:text-white">{f.nombre}</span> <span className="text-gray-500">({f.sku})</span>
                      {f.detalle.map((d) => (
                        <div key={d.numero} className="text-xs text-gray-500">{d.numero} · {d.cliente || "sin cliente"} · {n(d.cantidad)}{d.estado === "pendiente_aprobacion" ? " · retenido" : ""}</div>
                      ))}
                    </td>
                    <td className="px-3 py-2 text-gray-600 dark:text-gray-300">{f.deposito}</td>
                    <td className="px-3 py-2 text-right font-mono">{n(f.pedido)}</td>
                    <td className="px-3 py-2 text-right font-mono">{n(f.existencia)}</td>
                    <td className={`py-2 pl-3 text-right font-mono font-bold ${f.faltante > 0 ? "text-red-600" : "text-gray-400"}`}>{n(f.faltante)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Modal>
  )
}
