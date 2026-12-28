import { useEffect, useState } from "react"
import { Loader2 } from "lucide-react"
import { api, type NotaPorMotivo } from "../../api"
import { formatPYG } from "../../utils/format"

const hoy = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
const CAMPO = "rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"

/** Notas de crédito aprobadas entre dos días, por motivo: primero mercadería, después descuentos. */
export function NotasPorMotivo({ nombre }: { nombre: (codigo: string) => string }) {
  const [desde, setDesde] = useState(hoy().slice(0, 8) + "01")
  const [hasta, setHasta] = useState(hoy())
  const [filas, setFilas] = useState<NotaPorMotivo[] | null>(null)
  const [error, setError] = useState("")

  useEffect(() => {
    if (!desde || !hasta) return
    let vivo = true
    setFilas(null); setError("")
    api.returns.porMotivo(desde, hasta).then((f) => vivo && setFilas(f)).catch((e) => vivo && setError(e?.message || "No se pudo leer el informe"))
    return () => { vivo = false }
  }, [desde, hasta])

  const total = (f: NotaPorMotivo[], c: "cantidad" | "total") => f.reduce((a, x) => a + Number(x[c]), 0)
  return (
    <div className="space-y-4 rounded-3xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-xs font-bold text-slate-500">Desde<br /><input type="date" name="motivo-desde" className={CAMPO} value={desde} max={hasta} onChange={(e) => setDesde(e.target.value)} /></label>
        <label className="text-xs font-bold text-slate-500">Hasta<br /><input type="date" name="motivo-hasta" className={CAMPO} value={hasta} min={desde} onChange={(e) => setHasta(e.target.value)} /></label>
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
      {!filas && !error && <Loader2 className="h-5 w-5 animate-spin text-slate-400" />}
      {filas?.length === 0 && <p className="text-sm text-slate-500">No hay notas aprobadas en esas fechas.</p>}
      {!!filas?.length && [false, true].map((d) => {
        const grupo = filas.filter((f) => f.es_descuento === d)
        return !!grupo.length && (
          <table key={String(d)} className="w-full text-sm">
            <thead className="text-xs text-slate-500"><tr>
              <th className="p-2 text-left">{d ? "Descuentos" : "Devolución de mercadería"}</th><th className="w-32 p-2 text-right">Notas</th><th className="w-48 p-2 text-right">Monto</th>
            </tr></thead>
            <tbody>{grupo.map((f) => (
              <tr key={f.codigo} data-motivo={f.codigo} className="border-t border-slate-100 dark:border-slate-800">
                <td className="p-2">{f.nombre || nombre(f.codigo)}</td>
                <td className="p-2 text-right font-mono">{Number(f.cantidad).toLocaleString("es-PY")}</td>
                <td className="p-2 text-right font-mono">{formatPYG(f.total)}</td>
              </tr>))}
              <tr className="border-t border-slate-300 font-bold dark:border-slate-700">
                <td className="p-2">Total</td><td className="p-2 text-right font-mono">{total(grupo, "cantidad").toLocaleString("es-PY")}</td><td className="p-2 text-right font-mono">{formatPYG(total(grupo, "total"))}</td>
              </tr></tbody>
          </table>)
      })}
    </div>
  )
}
