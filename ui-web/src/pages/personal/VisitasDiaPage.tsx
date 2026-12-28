import { Fragment, useEffect, useState } from "react"
import { visitasApi, hoyPy } from "../../api/distribuidoraB"
import { formatNumber, formatPYG } from "../../utils/format"

const hora = (s?: string) => s ? new Date(s).toLocaleTimeString("es-PY", { timeZone: "America/Asuncion", hour: "2-digit", minute: "2-digit", hour12: false }) : "—"
const ESTADOS: Record<string, [string, string]> = {
  pedido: ["Con pedido", "text-emerald-600"],
  sin_pedido: ["Sin pedido", "text-amber-600"],
  no_visitado: ["No visitado", "text-red-600"],
}
const COLUMNAS = ["Vendedor", "Clientes del día", "Con pedido", "Sin pedido", "No visitados", "Efectividad", "Pedidos", "Total", "Inicio", "Fin", "Motivos de no venta"]

function Clientes({ repId, fecha }: { repId: string; fecha: string }) {
  const [filas, setFilas] = useState<any[] | null>(null)
  const [error, setError] = useState("")
  const [estado, setEstado] = useState("")

  useEffect(() => {
    visitasApi.clientesDelDia(repId, fecha).then(setFilas).catch((e) => setError(e?.message || "No se pudo cargar"))
  }, [repId, fecha])

  if (error) return <p className="text-sm text-red-600">{error}</p>
  if (!filas) return <p className="text-sm text-gray-400">Cargando…</p>
  return (
    <div className="space-y-2">
      <select className="input-field w-48" aria-label="Estado" value={estado} onChange={(e) => setEstado(e.target.value)}>
        <option value="">Todos ({filas.length})</option>
        {Object.entries(ESTADOS).map(([k, [n]]) => <option key={k} value={k}>{n} ({filas.filter((f) => f.estado === k).length})</option>)}
      </select>
      <div className="max-h-96 overflow-auto">
        <table className="w-full text-xs">
          <thead><tr className="text-left uppercase text-gray-400">{["Cliente", "Estado", "Llegada", "Salida", "Total", "Motivo", "Distancia"].map((c) => <th key={c} className="py-1 pr-3">{c}</th>)}</tr></thead>
          <tbody>
            {filas.filter((f) => !estado || f.estado === estado).map((f) => (
              <tr key={f.codigo} className="border-t border-gray-100 dark:border-gray-800">
                <td className="py-1 pr-3">{f.codigo} {f.cliente}{!f.en_ruta && <span className="text-gray-400"> · fuera de la ruta</span>}</td>
                <td className={ESTADOS[f.estado][1]}>{ESTADOS[f.estado][0]}</td>
                <td>{hora(f.entrada)}</td><td>{hora(f.salida)}</td>
                <td>{f.total_gs ? formatPYG(f.total_gs) : "—"}</td><td>{f.motivo || "—"}</td>
                <td>{f.distancia_m != null ? `${formatNumber(f.distancia_m)} m` : f.estado === "pedido" && !f.con_gps ? "Sin GPS" : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default function VisitasDiaPage() {
  const [fecha, setFecha] = useState(hoyPy())
  const [filas, setFilas] = useState<any[] | null>(null)
  const [error, setError] = useState("")
  const [abierto, setAbierto] = useState("")

  useEffect(() => {
    setFilas(null)
    setError("")
    setAbierto("")
    visitasApi.reporteDiario(fecha).then(setFilas).catch((e) => setError(e?.message || "No se pudo cargar"))
  }, [fecha])

  return (
    <div className="p-4 md:p-6 space-y-4">
      <h1 className="text-2xl font-black">Visitas y pedidos por vendedor</h1>
      <input type="date" className="input-field w-48" value={fecha} onChange={(e) => e.target.value && setFecha(e.target.value)} />
      <p className="text-xs text-gray-400">Solo lo registrado con la app Inteliforce. La efectividad es clientes con pedido sobre clientes del día. Tocá un vendedor para ver sus clientes.</p>
      <div className="card p-4 overflow-x-auto">
        {error ? <p className="text-sm text-red-600">{error}</p> : !filas ? <p className="text-sm text-gray-400">Cargando…</p> : !filas.length ? (
          <p className="text-sm text-gray-400 text-center py-6">Sin rutas, visitas ni pedidos de la app en esa fecha.</p>
        ) : (
          <table className="w-full text-sm">
            <thead><tr className="text-left text-xs uppercase text-gray-400 border-b">{COLUMNAS.map((c) => <th key={c} className="py-2 pr-3">{c}</th>)}</tr></thead>
            <tbody>
              {filas.map((f) => (
                <Fragment key={f.sales_rep_id}>
                  <tr className="border-b border-gray-100 dark:border-gray-800">
                    <td className="py-1.5 pr-3 font-medium">
                      <button className="text-left hover:underline" aria-expanded={abierto === f.sales_rep_id} onClick={() => setAbierto(abierto === f.sales_rep_id ? "" : f.sales_rep_id)}>
                        {f.vendedor_codigo} {f.nombre}
                      </button>
                    </td>
                    <td>{f.clientes_dia}</td><td>{f.clientes_con_pedido}</td><td>{f.sin_pedido}</td><td>{f.no_visitados}</td>
                    <td>{f.efectividad.toLocaleString("es-PY")} %</td><td>{f.pedidos}</td>
                    <td className="whitespace-nowrap">{formatPYG(f.total_gs)}</td><td>{hora(f.primera)}</td><td>{hora(f.ultima)}</td>
                    <td className="text-xs">{Object.entries(f.motivos).map(([m, n]) => `${m}: ${n}`).join(" · ") || "—"}</td>
                  </tr>
                  {abierto === f.sales_rep_id && <tr><td colSpan={COLUMNAS.length} className="p-3 bg-gray-50 dark:bg-gray-900"><Clientes repId={f.sales_rep_id} fecha={fecha} /></td></tr>}
                </Fragment>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
