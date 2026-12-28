import { useState, useEffect, useCallback } from "react"
import { Download, Loader2 } from "lucide-react"
import { paresaApi, type ParesaResumen } from "../../api/distribuidoraA"
import { useToast } from "../../context/ToastContext"
import { formatPYG, formatDate, getTodayAsuncion } from "../../utils/format"

const ARCHIVOS = [
  { tipo: "venta", label: "Ventas", porFecha: true },
  { tipo: "caja_unitaria", label: "Ventas en caja unitaria", porFecha: true },
  { tipo: "control_caja", label: "Control de caja (con encabezado)", porFecha: true },
  { tipo: "notas_credito", label: "Ventas y notas de crédito, cajas sin redondear", porFecha: true },
  { tipo: "clientes", label: "Clientes", porFecha: false },
  { tipo: "articulos", label: "Artículos", porFecha: false },
  { tipo: "vendedores", label: "Vendedores", porFecha: false },
  { tipo: "equipos_frio", label: "Equipos de frío", porFecha: false },
]

export default function ParesaPage() {
  const toast = useToast()
  const [fecha, setFecha] = useState(getTodayAsuncion)
  const [modo, setModo] = useState("fecha_cierre")
  const [resumen, setResumen] = useState<Record<string, ParesaResumen>>({})
  const [lotes, setLotes] = useState<any[]>([])
  const [busy, setBusy] = useState("")

  const cargarLotes = useCallback(() => {
    paresaApi.lotes().then(setLotes).catch((e: any) => toast.error("No se pudo cargar el historial", e?.message))
  }, [toast])
  useEffect(() => { cargarLotes() }, [cargarLotes])

  const generar = async (tipo: string, porFecha: boolean, descargar: boolean) => {
    setBusy(tipo)
    const params = porFecha ? { fecha, modo } : {}
    try {
      const r = await paresaApi.resumen(tipo, params)
      setResumen(prev => ({ ...prev, [tipo]: r }))
      if (descargar) {
        if (!r.filas) toast.info("Sin datos", "No hay filas para generar este archivo.")
        else await paresaApi.descargar(tipo, params, r.filename)
      }
      if (porFecha) cargarLotes()
    } catch (e: any) {
      toast.error("No se pudo generar el archivo", e?.message)
    } finally {
      setBusy("")
    }
  }

  return (
    <div className="space-y-6 pb-16">
      <div>
        <h1 className="text-2xl font-extrabold text-gray-900 dark:text-white">Archivos PARESA</h1>
        <p className="text-xs text-gray-500 mt-1">Generar un archivo de ventas registra el lote de esa fecha.</p>
      </div>

      <div className="card p-5 flex gap-3 flex-wrap items-end text-xs">
        <label>Fecha de cierre<input type="date" className="input-field" value={fecha} onChange={e => { setFecha(e.target.value); setResumen({}) }} /></label>
        <label>Modo
          <select className="input-field" value={modo} onChange={e => { setModo(e.target.value); setResumen({}) }}>
            <option value="fecha_cierre">Por fecha de cierre</option>
            <option value="historico">Lote ya generado</option>
          </select>
        </label>
      </div>

      <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
        {ARCHIVOS.map(a => {
          const r = resumen[a.tipo]
          return (
            <div key={a.tipo} className="card p-4 space-y-3 text-xs">
              <h2 className="font-bold text-sm text-gray-900 dark:text-white">{a.label}</h2>
              {r ? (
                <div className="space-y-1 font-mono">
                  <div>{r.filas} filas</div>
                  {r.monto_total !== undefined && <div>Monto: {formatPYG(r.monto_total)}</div>}
                  {r.cajas_total !== undefined && <div>Cajas: {r.cajas_total.toLocaleString("es-PY")}</div>}
                  {r.nc_filas !== undefined && <div>Líneas de nota de crédito: {r.nc_filas}</div>}
                </div>
              ) : <div className="text-gray-400">Sin generar</div>}
              <div className="flex gap-2">
                <button disabled={!!busy} className="btn-ghost text-xs" onClick={() => generar(a.tipo, a.porFecha, false)}>Ver totales</button>
                <button disabled={!!busy} className="btn-primary text-xs flex items-center gap-1" onClick={() => generar(a.tipo, a.porFecha, true)}>
                  {busy === a.tipo ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />} Descargar TXT
                </button>
              </div>
            </div>
          )
        })}
      </div>

      <div className="card p-5">
        <h2 className="text-base font-bold text-gray-900 dark:text-white mb-3">Lotes generados</h2>
        {lotes.length === 0 ? <p className="text-xs text-gray-400">Todavía no hay lotes.</p> : (
          <table className="w-full text-xs text-left">
            <thead className="text-gray-500 uppercase text-[10px]"><tr><th className="p-2">Fecha de cierre</th><th className="p-2">Archivo</th><th className="p-2 text-right">Filas</th><th className="p-2 text-right">Monto</th><th className="p-2 text-right">Cajas</th></tr></thead>
            <tbody>
              {lotes.map(l => (
                <tr key={l.id} className="border-t border-gray-100 dark:border-gray-800">
                  <td className="p-2">{formatDate(`${l.fecha_cierre}T12:00:00`)}</td>
                  <td className="p-2">{l.nombre_archivo}</td>
                  <td className="p-2 text-right font-mono">{l.filas}</td>
                  <td className="p-2 text-right font-mono">{formatPYG(l.monto_total)}</td>
                  <td className="p-2 text-right font-mono">{Number(l.cajas_total || 0).toLocaleString("es-PY")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
