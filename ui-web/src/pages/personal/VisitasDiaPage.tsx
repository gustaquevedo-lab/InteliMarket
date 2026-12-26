import { useEffect, useState } from "react"
import { visitasApi, hoyPy } from "../../api/distribuidoraB"
import { formatPYG } from "../../utils/format"

const hora = (s?: string) => s ? new Date(s).toLocaleTimeString("es-PY", { timeZone: "America/Asuncion", hour: "2-digit", minute: "2-digit" }) : "—"

export default function VisitasDiaPage() {
  const [fecha, setFecha] = useState(hoyPy())
  const [filas, setFilas] = useState<any[] | null>(null)
  const [error, setError] = useState("")

  useEffect(() => {
    setFilas(null)
    setError("")
    visitasApi.reporteDiario(fecha).then(setFilas).catch((e) => setError(e?.message || "No se pudo cargar"))
  }, [fecha])

  return (
    <div className="p-4 md:p-6 space-y-4">
      <h1 className="text-2xl font-black">Visitas y pedidos por vendedor</h1>
      <input type="date" className="input-field w-48" value={fecha} onChange={(e) => e.target.value && setFecha(e.target.value)} />
      <p className="text-xs text-gray-400">Solo lo registrado con la app Inteliforce. Los pedidos del sistema anterior no traen el vendedor y no figuran aquí.</p>
      <div className="card p-4 overflow-x-auto">
        {error ? <p className="text-sm text-red-600">{error}</p> : !filas ? <p className="text-sm text-gray-400">Cargando…</p> : !filas.length ? (
          <p className="text-sm text-gray-400 text-center py-6">Sin visitas ni pedidos de la app en esa fecha.</p>
        ) : (
          <table className="w-full text-sm">
            <thead><tr className="text-left text-xs uppercase text-gray-400 border-b">{["Vendedor", "Visitas", "Sin pedido", "Pedidos", "Clientes con pedido", "Total", "Inicio", "Fin", "Motivos de no venta"].map((c) => <th key={c} className="py-2 pr-3">{c}</th>)}</tr></thead>
            <tbody>
              {filas.map((f) => (
                <tr key={f.vendedor_codigo || f.nombre} className="border-b border-gray-100 dark:border-gray-800">
                  <td className="py-1.5 pr-3 font-medium">{f.vendedor_codigo} {f.nombre}</td>
                  <td>{f.visitas}</td><td>{f.sin_pedido}</td><td>{f.pedidos}</td><td>{f.clientes_con_pedido}</td>
                  <td>{formatPYG(f.total_gs)}</td><td>{hora(f.primera)}</td><td>{hora(f.ultima)}</td>
                  <td className="text-xs">{Object.entries(f.motivos).map(([m, n]) => `${m}: ${n}`).join(" · ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
