import { useState, useEffect, useCallback } from "react"
import { Building2, RefreshCcw } from "lucide-react"
import { api, type Branch, type Warehouse } from "../../api"
import { useToast } from "../../context/ToastContext"

export default function BranchesPage() {
  const toast = useToast()
  const [loading, setLoading] = useState(true)
  const [branches, setBranches] = useState<Branch[]>([])
  const [depositos, setDepositos] = useState<Warehouse[]>([])

  const cargar = useCallback(async () => {
    setLoading(true)
    try {
      const [b, w] = await Promise.all([api.branches.list(), api.warehouses.list()])
      setBranches(b || [])
      setDepositos(w || [])
    } catch (e: any) {
      toast.error("No se pudieron cargar las sucursales", e?.message)
    } finally {
      setLoading(false)
    }
  }, [toast])

  useEffect(() => { cargar() }, [cargar])

  const tabla = (titulo: string, filas: any[]) => (
    <div className="card p-5">
      <h2 className="text-base font-bold text-gray-900 dark:text-white mb-3">{titulo} ({filas.length})</h2>
      {filas.length === 0 ? <p className="text-xs text-gray-400">{loading ? "Cargando..." : "Sin registros."}</p> : (
        <table className="w-full text-xs text-left">
          <thead className="text-gray-500 uppercase text-[10px]"><tr><th className="p-2">Código</th><th className="p-2">Nombre</th><th className="p-2">Dirección</th></tr></thead>
          <tbody>
            {filas.map(f => (
              <tr key={f.id} className="border-t border-gray-100 dark:border-gray-800">
                <td className="p-2 font-mono">{f.codigo || "-"}</td>
                <td className="p-2 font-bold">{f.nombre}</td>
                <td className="p-2">{[f.direccion, f.ciudad].filter(Boolean).join(", ") || "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )

  return (
    <div className="space-y-6 pb-16">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-extrabold text-gray-900 dark:text-white flex items-center gap-2">
          <Building2 className="w-6 h-6 text-teal-500" /> Sucursales y depósitos
        </h1>
        <button onClick={cargar} disabled={loading} className="btn-ghost text-xs flex items-center gap-1.5">
          <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} /> Actualizar
        </button>
      </div>
      {tabla("Sucursales", branches)}
      {tabla("Depósitos", depositos)}
    </div>
  )
}
