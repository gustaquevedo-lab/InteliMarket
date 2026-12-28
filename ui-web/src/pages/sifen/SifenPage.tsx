import { useState, useEffect, useCallback } from "react"
import { ShieldCheck, Download, RefreshCcw, Loader2 } from "lucide-react"
import { api, COMPANY_ID } from "../../api"
import { rg90Api, libroComprasApi } from "../../api/distribuidoraA"
import DocumentosSinAprobar from "./DocumentosSinAprobar"
import { useToast } from "../../context/ToastContext"
import { formatPYG, formatDate, getTodayAsuncion } from "../../utils/format"

type Totales = Awaited<ReturnType<typeof rg90Api.ventas>>

export default function SifenPage() {
  const toast = useToast()
  const [loading, setLoading] = useState(true)
  const [company, setCompany] = useState<any>(null)
  const [status, setStatus] = useState<any>(null)
  const [desde, setDesde] = useState(() => `${getTodayAsuncion().slice(0, 7)}-01`)
  const [hasta, setHasta] = useState(getTodayAsuncion)
  const [totales, setTotales] = useState<Totales | null>(null)
  const [compras, setCompras] = useState<Awaited<ReturnType<typeof libroComprasApi.resumen>> | null>(null)
  const [busy, setBusy] = useState(false)

  const cargar = useCallback(async () => {
    setLoading(true)
    try {
      const [companies, st] = await Promise.all([api.companies.list(), api.fiscal.status(COMPANY_ID)])
      const lista = (companies || []) as any[]
      setCompany(lista.find(c => c.id === COMPANY_ID) || lista[0] || null)
      setStatus(st)
    } catch (e: any) {
      toast.error("No se pudo cargar la información fiscal", e?.message)
    } finally {
      setLoading(false)
    }
  }, [toast])

  useEffect(() => { cargar() }, [cargar])

  const run = async (fn: () => Promise<unknown>, titulo: string) => {
    setBusy(true)
    try { await fn() }
    catch (e: any) { toast.error(titulo, e?.message) }
    finally { setBusy(false) }
  }

  const rango = { fecha_desde: desde, fecha_hasta: hasta }
  const puntos: any[] = status?.puntos_emision || []

  return (
    <div className="space-y-6 pb-16">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div>
          <h1 className="text-2xl font-extrabold text-gray-900 dark:text-white flex items-center gap-2">
            <ShieldCheck className="w-6 h-6 text-emerald-500" /> Facturación fiscal
          </h1>
          <p className="text-xs text-gray-500 mt-1">
            {company ? `${company.razon_social || company.nombre || ""}${company.ruc ? ` · RUC ${company.ruc}` : ""}` : ""}
            {status?.modo_emision ? ` · Modo de emisión: ${status.modo_emision}` : ""}
          </p>
        </div>
        <button onClick={cargar} disabled={loading} className="btn-ghost text-xs flex items-center gap-1.5">
          <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} /> Actualizar
        </button>
      </div>

      <div className="card p-5 space-y-3">
        <h2 className="text-base font-bold text-gray-900 dark:text-white">Puntos de expedición y timbrados</h2>
        {loading ? (
          <Loader2 className="w-5 h-5 animate-spin text-gray-400" />
        ) : puntos.length === 0 ? (
          <p className="text-xs text-gray-400 py-4 text-center">No hay puntos de expedición activos configurados.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-gray-500 uppercase text-[10px]">
                <tr><th className="p-2">Punto</th><th className="p-2">Documento</th><th className="p-2 text-right">Número actual</th><th className="p-2 text-right">Disponibles</th><th className="p-2">Timbrado</th><th className="p-2">Vence</th></tr>
              </thead>
              <tbody>
                {puntos.map(p => (
                  <tr key={`${p.establecimiento}-${p.punto_emision}-${p.tipo_documento}`} className="border-t border-gray-100 dark:border-gray-800">
                    <td className="p-2 font-mono font-bold">{p.establecimiento}-{p.punto_emision}</td>
                    <td className="p-2">{p.tipo_documento}</td>
                    <td className="p-2 text-right font-mono">{p.numero_actual}</td>
                    <td className="p-2 text-right font-mono">{p.disponibles}</td>
                    <td className="p-2 font-mono">{p.timbrado_numero}</td>
                    <td className={`p-2 ${p.timbrado_vencido ? "text-red-600 font-bold" : ""}`}>{formatDate(p.timbrado_fecha_fin)}{p.timbrado_vencido ? " (vencido)" : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <DocumentosSinAprobar />

      <div className="card p-5 space-y-4">
        <h2 className="text-base font-bold text-gray-900 dark:text-white">Libro IVA Ventas (RG 90)</h2>
        <div className="flex items-end gap-3 flex-wrap text-xs">
          <label>Desde<input type="date" className="input-field" value={desde} onChange={e => { setDesde(e.target.value); setTotales(null); setCompras(null) }} /></label>
          <label>Hasta<input type="date" className="input-field" value={hasta} onChange={e => { setHasta(e.target.value); setTotales(null); setCompras(null) }} /></label>
          <button disabled={busy} className="btn-primary text-xs" onClick={() => run(async () => setTotales(await rg90Api.ventas(rango)), "No se pudo consultar el libro")}>Consultar</button>
          <button disabled={busy} className="btn-ghost text-xs flex items-center gap-1" onClick={() => run(() => rg90Api.descargar("xlsx", rango), "No se pudo exportar")}><Download className="w-3.5 h-3.5" /> Excel</button>
          <button disabled={busy} className="btn-ghost text-xs flex items-center gap-1" onClick={() => run(() => rg90Api.descargar("zip", rango), "No se pudo exportar")}><Download className="w-3.5 h-3.5" /> ZIP</button>
        </div>
        {totales && (totales.total_registros === 0 ? (
          <p className="text-xs text-gray-400">Sin comprobantes en el período.</p>
        ) : (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
            <div>Comprobantes<p className="text-lg font-bold font-mono">{totales.total_registros}</p></div>
            <div>Total<p className="text-lg font-bold font-mono">{formatPYG(totales.total_general)}</p></div>
            <div>IVA 10%<p className="text-lg font-bold font-mono">{formatPYG(totales.total_iva_10)}</p></div>
            <div>IVA 5%<p className="text-lg font-bold font-mono">{formatPYG(totales.total_iva_5)}</p></div>
          </div>
        ))}
        {!!totales?.rangos?.length && (
          <details className="text-xs" data-panel="numeracion-usada">
            <summary className="cursor-pointer font-semibold">Numeración usada por día</summary>
            <p className="text-gray-500 my-1">Cuando la numeración salta se abre otro renglón; «sin usar» son los números que no aparecen en todo el período. Gravadas sin IVA; las notas de crédito van en negativo.</p>
            <div className="overflow-x-auto">
              <table className="w-full text-left">
                <thead><tr className="text-gray-500">{["Fecha", "Tipo", "Primer número", "Último número", "Cant.", "Exentas", "Gravadas 5%", "IVA 5%", "Gravadas 10%", "IVA 10%", "Total"].map((h, i) => <th key={h} className={`p-1 ${i > 3 ? "text-right" : ""}`}>{h}</th>)}</tr></thead>
                <tbody>
                  {totales.rangos.map((r, i) => (
                    <tr key={i} className="border-t border-gray-100 dark:border-gray-800">
                      <td className="p-1 whitespace-nowrap">{r.fecha}</td><td className="p-1">{r.tipo}</td>
                      <td className="p-1 whitespace-nowrap font-mono">{r.desde}{r.salto > 0 && <span className="block font-sans text-amber-600">{r.salto === 1 ? "1 número sin usar antes" : `${r.salto} números sin usar antes`}</span>}</td>
                      <td className="p-1 whitespace-nowrap font-mono">{r.hasta}</td><td className="p-1 text-right">{r.cantidad}</td>
                      {[r.exenta, r.gravada_5, r.iva_5, r.gravada_10, r.iva_10, r.total].map((n, j) => <td key={j} className="p-1 text-right whitespace-nowrap font-mono">{formatPYG(n)}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        )}
        {!!totales?.a_revisar?.length && (
          <div className="text-xs" data-panel="libro-a-revisar">
            <p className="font-semibold text-amber-600 mb-1">Revisar antes de declarar: {totales.a_revisar.length} comprobantes</p>
            <table className="w-full text-left">
              <tbody>
                {totales.a_revisar.map((r, i) => (
                  <tr key={i} className="border-t border-gray-100 dark:border-gray-800">
                    <td className="p-1">{r.fecha_emision}</td><td className="p-1">{r.tipo_comprobante_label} {r.numero_comprobante}</td>
                    <td className="p-1">{r.nombre_comprador}</td><td className="p-1 text-right font-mono">{formatPYG(r.total)}</td><td className="p-1">{r.motivo}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card p-5 space-y-4">
        <h2 className="text-base font-bold text-gray-900 dark:text-white">Libro IVA Compras</h2>
        <p className="text-xs text-gray-500">Mismo período, por fecha de la factura del proveedor. No incluye notas de crédito recibidas.</p>
        <div className="flex gap-3 text-xs">
          <button disabled={busy} className="btn-primary text-xs" onClick={() => run(async () => setCompras(await libroComprasApi.resumen(rango)), "No se pudo consultar el libro de compras")}>Consultar compras</button>
          <button disabled={busy} className="btn-ghost text-xs flex items-center gap-1" onClick={() => run(() => libroComprasApi.descargar(rango), "No se pudo exportar")}><Download className="w-3.5 h-3.5" /> Excel compras</button>
        </div>
        {compras && (
          <>
            <div className="grid grid-cols-2 md:grid-cols-5 gap-3 text-xs">
              <div>Facturas<p className="text-lg font-bold font-mono">{compras.total_operaciones}</p></div>
              <div>Total<p className="text-lg font-bold font-mono">{formatPYG(compras.total_general)}</p></div>
              <div>IVA 10%<p className="text-lg font-bold font-mono">{formatPYG(compras.total_iva_10)}</p></div>
              <div>IVA 5%<p className="text-lg font-bold font-mono">{formatPYG(compras.total_iva_5)}</p></div>
              <div>Exentas<p className="text-lg font-bold font-mono">{formatPYG(compras.total_exento)}</p></div>
            </div>
            {compras.sin_desglose > 0 && <p className="text-xs text-amber-600">{compras.sin_desglose} facturas sin desglose de IVA guardado.</p>}
          </>
        )}
      </div>
    </div>
  )
}
