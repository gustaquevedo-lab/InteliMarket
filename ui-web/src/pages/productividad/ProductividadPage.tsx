import { useState, useEffect } from "react"
import { Award, Loader2 } from "lucide-react"
import { api } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"

export default function ProductividadPage() {
  const toast = useToast()
  const [bonos, setBonos] = useState<any[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.sueldok.getProductivityBonuses()
      .then(r => setBonos(r || []))
      .catch((e: any) => toast.error("No se pudo cargar la productividad", e?.message))
      .finally(() => setLoading(false))
  }, [toast])

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold text-gray-900 dark:text-white flex items-center gap-2">
        <Award className="w-6 h-6 text-amber-500" /> Productividad y bonos
      </h1>
      <div className="card p-5">
        {loading ? (
          <Loader2 className="w-5 h-5 animate-spin text-gray-400" />
        ) : bonos.length === 0 ? (
          <p className="text-xs text-gray-400 text-center py-8">No hay datos de productividad. SueldOK no está enviando bonos.</p>
        ) : (
          <table className="w-full text-xs text-left">
            <thead className="text-gray-500 uppercase text-[10px]"><tr><th className="p-2">Colaborador</th><th className="p-2 text-right">Tickets</th><th className="p-2 text-right">Facturación</th><th className="p-2 text-right">Bono</th></tr></thead>
            <tbody>
              {bonos.map((b, i) => (
                <tr key={b.id || i} className="border-t border-gray-100 dark:border-gray-800">
                  <td className="p-2 font-bold">{b.nombre || b.user_nombre}</td>
                  <td className="p-2 text-right font-mono">{b.tickets_atendidos ?? "-"}</td>
                  <td className="p-2 text-right font-mono">{b.facturacion_total != null ? formatPYG(b.facturacion_total) : "-"}</td>
                  <td className="p-2 text-right font-mono">{b.bono != null ? formatPYG(b.bono) : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
