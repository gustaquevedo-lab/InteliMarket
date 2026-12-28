import { useEffect, useState } from "react"
import { api } from "../../api"
import { hoyPy } from "../../api/distribuidoraB"
import { formatPYG } from "../../utils/format"

type Datos = Awaited<ReturnType<typeof api.integratedFinance.getDisponibilidades>>
const gris = "text-xs text-slate-500"

/** Cajas y bancos por mes, según el libro (05-25). */
export function Disponibilidades() {
  const hoy = hoyPy()
  const [desde, setDesde] = useState(() => { const d = new Date(hoy + "T12:00:00"); d.setDate(1); d.setMonth(d.getMonth() - 2); return d.toISOString().slice(0, 10) })
  const [hasta, setHasta] = useState(hoy)
  const [datos, setDatos] = useState<Datos | null>(null)
  const [error, setError] = useState("")
  useEffect(() => {
    let vigente = true
    setDatos(null); setError("")
    api.integratedFinance.getDisponibilidades(desde, hasta).then((d) => vigente && setDatos(d)).catch((e) => vigente && setError(e?.message || "No se pudo leer el informe"))
    return () => { vigente = false }
  }, [desde, hasta])
  const suma = (f: (c: Datos["cuentas"][number]) => number) => formatPYG((datos?.cuentas || []).reduce((a, c) => a + f(c), 0))
  const num = "px-3 py-2 text-right tabular-nums whitespace-nowrap"
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className={gris}>Desde<input type="date" value={desde} max={hasta} onChange={(e) => e.target.value && setDesde(e.target.value)} className="input-field mt-1 block" /></label>
        <label className={gris}>Hasta<input type="date" value={hasta} min={desde} onChange={(e) => e.target.value && setHasta(e.target.value)} className="input-field mt-1 block" /></label>
      </div>
      {error ? <p className="text-sm text-red-600">{error}</p> : !datos ? <p className="text-sm text-slate-500">Cargando…</p> : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
          <table className="w-full text-sm">
            <thead className={`bg-slate-50 dark:bg-slate-900 ${gris}`}>
              <tr><th rowSpan={2} className="px-3 py-2 text-left">Cuenta</th><th rowSpan={2} className="px-3 py-2 text-right">Saldo anterior</th>
                {datos.meses.map((m) => <th key={m} colSpan={3} className="border-l border-slate-200 dark:border-slate-800 px-3 py-1 text-center">{m.slice(5)}/{m.slice(0, 4)}</th>)}</tr>
              <tr>{datos.meses.flatMap((m) => ["Entró", "Salió", "Saldo"].map((h) => <th key={m + h} className={`px-3 py-1 text-right ${h === "Entró" ? "border-l border-slate-200 dark:border-slate-800" : ""}`}>{h}</th>))}</tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {datos.cuentas.map((c) => (
                <tr key={c.codigo}><td className="px-3 py-2 min-w-[14rem]"><span className={gris}>{c.codigo}</span> {c.nombre}</td><td className={num}>{formatPYG(c.saldo_anterior)}</td>
                  {datos.meses.flatMap((m) => [<td key={m + "d"} className={num}>{formatPYG(c.meses[m].debe)}</td>, <td key={m + "h"} className={num}>{formatPYG(c.meses[m].haber)}</td>,
                    <td key={m + "s"} className={`${num} font-semibold ${c.meses[m].saldo < 0 ? "text-red-600" : ""}`}>{formatPYG(c.meses[m].saldo)}</td>])}</tr>
              ))}
            </tbody>
            <tfoot className="font-bold"><tr className="border-t border-slate-300"><td className="px-3 py-2">Total</td><td className={num}>{suma((c) => c.saldo_anterior)}</td>
              {datos.meses.flatMap((m) => (["debe", "haber", "saldo"] as const).map((k) => <td key={m + k} className={num}>{suma((c) => c.meses[m][k])}</td>))}</tr></tfoot>
          </table>
        </div>
      )}
    </div>
  )
}
