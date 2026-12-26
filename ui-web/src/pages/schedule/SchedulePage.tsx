import { useState, useEffect } from "react"
import { Calendar, Loader2 } from "lucide-react"
import { api } from "../../api"
import { useToast } from "../../context/ToastContext"

const DIAS = ["lun", "mar", "mie", "jue", "vie", "sab", "dom"] as const

export default function SchedulePage() {
  const toast = useToast()
  const [staff, setStaff] = useState<any[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.sueldok.getShifts()
      .then((r: any) => setStaff(r?.staff_cuadrante || []))
      .catch((e: any) => toast.error("No se pudieron cargar los turnos", e?.message))
      .finally(() => setLoading(false))
  }, [toast])

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold text-gray-900 dark:text-white flex items-center gap-2">
        <Calendar className="w-6 h-6 text-amber-500" /> Turnos y cuadrante semanal
      </h1>
      <div className="card p-5">
        {loading ? (
          <Loader2 className="w-5 h-5 animate-spin text-gray-400" />
        ) : staff.length === 0 ? (
          <p className="text-xs text-gray-400 text-center py-8">No hay turnos cargados. SueldOK no está enviando el cuadrante.</p>
        ) : (
          <table className="w-full text-xs text-left">
            <thead className="text-gray-500 uppercase text-[10px]">
              <tr><th className="p-2">Colaborador</th><th className="p-2">Rol</th>{DIAS.map(d => <th key={d} className="p-2 text-center">{d}</th>)}<th className="p-2 text-right">Hs extra</th></tr>
            </thead>
            <tbody>
              {staff.map(s => (
                <tr key={s.id || s.user_id} className="border-t border-gray-100 dark:border-gray-800">
                  <td className="p-2 font-bold">{s.nombre || s.user_nombre}</td>
                  <td className="p-2">{s.rol}</td>
                  {DIAS.map(d => <td key={d} className="p-2 text-center">{s[d] || "-"}</td>)}
                  <td className="p-2 text-right font-mono">{s.hs_extras ?? "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
