import { useEffect, useState } from "react"
import { ChevronLeft, ChevronRight, Download } from "lucide-react"
import { paresaApi, type ParesaAvance } from "../../api/distribuidoraA"
import { metasApi } from "../../api/distribuidoraB"
import { useToast } from "../../context/ToastContext"
import { formatDate, formatDecimal, getTodayAsuncion } from "../../utils/format"

const uc = (v: number | null | undefined) => formatDecimal(v ?? 0, 2)
const moverMes = (mes: string, n: number) => {
  const total = Number(mes.slice(0, 4)) * 12 + Number(mes.slice(5)) - 1 + n
  return `${Math.floor(total / 12)}-${String((total % 12) + 1).padStart(2, "0")}`
}

function descargar(nombre: string, filas: (string | number)[][]) {
  const csv = filas.map(f => f.map(v => typeof v === "number" ? String(v).replace(".", ",") : `"${v.replace(/"/g, '""')}"`).join(";")).join("\r\n")
  const url = URL.createObjectURL(new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" }))
  const a = document.createElement("a")
  a.href = url
  a.download = nombre
  a.click()
  URL.revokeObjectURL(url)
}

export default function AvanceParesaPage() {
  const toast = useToast()
  const [mes, setMes] = useState(() => getTodayAsuncion().slice(0, 7))
  const [vendedor, setVendedor] = useState("")
  const [vendedores, setVendedores] = useState<{ codigo: string; nombre: string }[]>([])
  const [datos, setDatos] = useState<ParesaAvance | null>(null)
  const [cargando, setCargando] = useState(true)

  useEffect(() => {
    metasApi.listReps()
      .then(reps => setVendedores(reps.filter(r => r.funcionario_codigo && r.activo && r.rol === "vendedor")
        .map(r => ({ codigo: r.funcionario_codigo, nombre: r.nombre })).sort((a, b) => a.nombre.localeCompare(b.nombre))))
      .catch(() => setVendedores([]))
  }, [])

  useEffect(() => {
    let vigente = true
    setCargando(true)
    paresaApi.avance(mes, vendedor || undefined)
      .then(r => { if (vigente) setDatos(r) })
      .catch((e: any) => { if (vigente) { setDatos(null); toast.error("No se pudo calcular el avance", e?.message) } })
      .finally(() => { if (vigente) setCargando(false) })
    return () => { vigente = false }
  }, [mes, vendedor, toast])

  const empresa = !vendedor
  const total = datos?.total
  const bajar = () => {
    if (!datos) return
    descargar(`avance_paresa_${mes}${vendedor ? `_${vendedor}` : ""}.csv`, [
      ["Línea", "Meta", "Ventas", "Devoluciones", "Venta neta", "Logro %", "Falta", ...(empresa ? ["Compras", "Stock hoy"] : [])],
      ...[...datos.lineas, datos.total].map(l => [l.linea, l.meta, l.ventas, l.devoluciones, l.neto, l.logro_pct ?? "", l.falta, ...(empresa ? [l.compras ?? 0, l.stock ?? 0] : [])]),
      [],
      ["Fecha", "Día", "Ventas", "Devoluciones", "Venta neta", ...(empresa ? ["Compras"] : [])],
      ...datos.dias.map(d => [d.fecha, d.dia, d.ventas, d.devoluciones, d.neto, ...(empresa ? [d.compras ?? 0] : [])]),
    ])
  }

  return (
    <div className="space-y-6 pb-16">
      <div>
        <h1 className="text-2xl font-extrabold text-gray-900 dark:text-white">Avance PARESA</h1>
        <p className="text-xs text-gray-500 mt-1">En cajas unitarias. Las compras van por la fecha de la factura de PARESA. No cuenta las notas por descuento.</p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <button onClick={() => setMes(moverMes(mes, -1))} className="btn-outline" aria-label="Mes anterior"><ChevronLeft className="w-4 h-4" /></button>
        <input type="month" className="input-field w-44" aria-label="Mes" value={mes} onChange={e => e.target.value && setMes(e.target.value)} />
        <button onClick={() => setMes(moverMes(mes, 1))} className="btn-outline" aria-label="Mes siguiente"><ChevronRight className="w-4 h-4" /></button>
        <select className="input-field w-64" aria-label="Vendedor" value={vendedor} onChange={e => setVendedor(e.target.value)}>
          <option value="">Toda la empresa</option>
          {vendedores.map(v => <option key={v.codigo} value={v.codigo}>{v.nombre} ({v.codigo})</option>)}
        </select>
        <button onClick={bajar} disabled={!datos || cargando} className="btn-ghost text-xs flex items-center gap-1"><Download className="w-3.5 h-3.5" /> Excel</button>
      </div>

      {cargando ? <p className="text-sm text-gray-400 py-10 text-center">Calculando…</p> : !datos || !total ? null : (
        <>
          <div className="card p-5 overflow-x-auto">
            <h2 className="text-base font-bold text-gray-900 dark:text-white mb-3">Por línea</h2>
            <table className="w-full text-xs text-left" data-tabla="lineas">
              <thead className="text-gray-500 uppercase text-[10px]"><tr>
                <th className="p-2">Línea</th>
                {["Meta", "Ventas", "Devol.", "Neto", "Logro", "Falta", ...(empresa ? ["Compras", "Stock hoy"] : [])].map(t => <th key={t} className="p-2 text-right">{t}</th>)}
              </tr></thead>
              <tbody>
                {[...datos.lineas, total].map((l, i) => (
                  <tr key={l.linea} className={`border-t border-gray-100 dark:border-gray-800 ${i === datos.lineas.length ? "font-bold" : ""}`}>
                    <td className="p-2">{l.linea}</td>
                    <td className="p-2 text-right font-mono">{l.meta ? uc(l.meta) : "—"}</td>
                    <td className="p-2 text-right font-mono">{uc(l.ventas)}</td>
                    <td className="p-2 text-right font-mono">{uc(l.devoluciones)}</td>
                    <td className="p-2 text-right font-mono">{uc(l.neto)}</td>
                    <td className="p-2 text-right font-mono">{l.logro_pct === null ? "sin meta" : `${formatDecimal(l.logro_pct, 1)} %`}</td>
                    <td className="p-2 text-right font-mono">{l.meta ? uc(l.falta) : "—"}</td>
                    {empresa && <td className="p-2 text-right font-mono">{uc(l.compras)}</td>}
                    {empresa && <td className="p-2 text-right font-mono">{uc(l.stock)}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="card p-5 overflow-x-auto">
            <h2 className="text-base font-bold text-gray-900 dark:text-white mb-3">Por día</h2>
            {datos.dias.length === 0 ? <p className="text-xs text-gray-400">Sin movimientos en el mes.</p> : (
              <table className="w-full text-xs text-left" data-tabla="dias">
                <thead className="text-gray-500 uppercase text-[10px]"><tr>
                  <th className="p-2">Fecha</th><th className="p-2">Día</th>
                  {["Ventas", "Devol.", "Neto", ...(empresa ? ["Compras"] : [])].map(t => <th key={t} className="p-2 text-right">{t}</th>)}
                </tr></thead>
                <tbody>
                  {datos.dias.map(d => (
                    <tr key={d.fecha} className="border-t border-gray-100 dark:border-gray-800">
                      <td className="p-2">{formatDate(`${d.fecha}T12:00:00`)}</td><td className="p-2">{d.dia}</td>
                      <td className="p-2 text-right font-mono">{uc(d.ventas)}</td>
                      <td className="p-2 text-right font-mono">{uc(d.devoluciones)}</td>
                      <td className="p-2 text-right font-mono">{uc(d.neto)}</td>
                      {empresa && <td className="p-2 text-right font-mono">{uc(d.compras)}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
    </div>
  )
}
