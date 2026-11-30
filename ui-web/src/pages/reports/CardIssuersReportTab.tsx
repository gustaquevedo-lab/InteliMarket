import React, { useState, useEffect, useCallback, useMemo } from "react"
import {
  CreditCard, Building2, ChevronDown, Download, FileSpreadsheet, FileText,
  Loader2, Search, RefreshCcw
} from "lucide-react"
import { api } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"

interface Props {
  fechaDesde: string
  fechaHasta: string
}

export default function CardIssuersReportTab({ fechaDesde, fechaHasta }: Props) {
  const toast = useToast()
  const [loading, setLoading] = useState(false)
  const [exportingXlsx, setExportingXlsx] = useState(false)
  const [exportingPdf, setExportingPdf] = useState(false)
  const [modalidad, setModalidad] = useState<string>("todos")
  const [search, setSearch] = useState("")
  const [data, setData] = useState<Awaited<ReturnType<typeof api.reports.salesByCardIssuer>> | null>(null)
  const [expandedBanks, setExpandedBanks] = useState<Set<string>>(new Set())

  const fetchData = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api.reports.salesByCardIssuer({
        fecha_desde: fechaDesde,
        fecha_hasta: fechaHasta,
        modalidad: modalidad === "todos" ? undefined : modalidad,
      })
      setData(res)
    } catch (err: any) {
      toast.error("Error al cargar reporte", err?.message || "No se pudo consultar ventas por emisor")
    } finally {
      setLoading(false)
    }
  }, [fechaDesde, fechaHasta, modalidad, toast])

  useEffect(() => {
    fetchData()
  }, [fetchData])

  const filteredEmisores = useMemo(() => {
    const list = data?.emisores || []
    const q = search.trim().toLowerCase()
    if (!q) return list
    return list.filter(em =>
      em.banco_emisor.toLowerCase().includes(q) ||
      em.productos.some(p => p.nombre_tarjeta.toLowerCase().includes(q))
    )
  }, [data, search])

  const handleExportXlsx = async () => {
    setExportingXlsx(true)
    try {
      await api.reports.downloadSalesByCardIssuerXlsx({
        fecha_desde: fechaDesde,
        fecha_hasta: fechaHasta,
        modalidad: modalidad === "todos" ? undefined : modalidad,
      })
    } catch (err: any) {
      toast.error("Error al exportar Excel", err?.message || "No se pudo descargar")
    } finally {
      setExportingXlsx(false)
    }
  }

  const handleExportPdf = async () => {
    setExportingPdf(true)
    try {
      await api.reports.downloadSalesByCardIssuerPdf({
        fecha_desde: fechaDesde,
        fecha_hasta: fechaHasta,
        modalidad: modalidad === "todos" ? undefined : modalidad,
      })
    } catch (err: any) {
      toast.error("Error al exportar PDF", err?.message || "No se pudo descargar")
    } finally {
      setExportingPdf(false)
    }
  }

  const toggleBank = (bank: string) => {
    setExpandedBanks(prev => {
      const next = new Set(prev)
      if (next.has(bank)) next.delete(bank)
      else next.add(bank)
      return next
    })
  }

  const res = data?.resumen

  return (
    <div className="space-y-5">
      {/* Barra de controles */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 flex-wrap">
          {([
            { id: "todos", label: "Todos (Tarjetas + QR)" },
            { id: "credito", label: "Tarjeta Crédito" },
            { id: "debito", label: "Tarjeta Débito" },
            { id: "qr", label: "QR Bancard / Dinelco" },
          ] as const).map(m => (
            <button
              key={m.id}
              type="button"
              onClick={() => setModalidad(m.id)}
              className={`px-3 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer ${
                modalidad === m.id
                  ? "bg-purple-600 text-white shadow-sm"
                  : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200"
              }`}
            >
              {m.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="Buscar banco o tarjeta (ej. Interfisa)..."
              className="input-field pl-8 pr-3 py-1.5 text-xs w-64"
            />
          </div>
          <button
            type="button"
            onClick={fetchData}
            disabled={loading}
            className="px-3 py-1.5 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 text-slate-700 dark:text-slate-200 text-xs font-bold flex items-center gap-1.5"
          >
            <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Actualizar</span>
          </button>
          <button
            type="button"
            onClick={handleExportXlsx}
            disabled={exportingXlsx || !data}
            className="px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-50"
          >
            {exportingXlsx ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileSpreadsheet className="w-3.5 h-3.5" />}
            <span>Excel</span>
          </button>
          <button
            type="button"
            onClick={handleExportPdf}
            disabled={exportingPdf || !data}
            className="px-3 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-50"
          >
            {exportingPdf ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}
            <span>PDF</span>
          </button>
        </div>
      </div>

      {/* 4 KPIs */}
      {res && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4">
            <span className="text-[11px] font-bold uppercase text-slate-400">Total Tarjetas & QR</span>
            <p className="text-xl font-black font-mono text-slate-900 dark:text-white mt-1">{formatPYG(res.total_monto)}</p>
            <span className="text-[11px] text-slate-500">{res.total_operaciones.toLocaleString("es-PY")} operaciones · {res.cantidad_emisores} emisores</span>
          </div>
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4">
            <span className="text-[11px] font-bold uppercase text-blue-600 dark:text-blue-400">Tarjeta Crédito</span>
            <p className="text-xl font-black font-mono text-blue-700 dark:text-blue-300 mt-1">{formatPYG(res.total_credito)}</p>
            <span className="text-[11px] text-slate-500">{res.total_monto > 0 ? ((res.total_credito / res.total_monto) * 100).toFixed(1) : "0.0"}% del total</span>
          </div>
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4">
            <span className="text-[11px] font-bold uppercase text-emerald-600 dark:text-emerald-400">Tarjeta Débito</span>
            <p className="text-xl font-black font-mono text-emerald-700 dark:text-emerald-300 mt-1">{formatPYG(res.total_debito)}</p>
            <span className="text-[11px] text-slate-500">{res.total_monto > 0 ? ((res.total_debito / res.total_monto) * 100).toFixed(1) : "0.0"}% del total</span>
          </div>
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4">
            <span className="text-[11px] font-bold uppercase text-purple-600 dark:text-purple-400">Pagos QR</span>
            <p className="text-xl font-black font-mono text-purple-700 dark:text-purple-300 mt-1">{formatPYG(res.total_qr)}</p>
            <span className="text-[11px] text-slate-500">{res.total_monto > 0 ? ((res.total_qr / res.total_monto) * 100).toFixed(1) : "0.0"}% del total</span>
          </div>
        </div>
      )}

      {/* Tabla principal agrupada por Banco / Emisor con filas anidadas */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 overflow-hidden shadow-sm">
        {loading ? (
          <div className="flex justify-center py-12">
            <Loader2 className="w-7 h-7 animate-spin text-purple-600" />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead className="bg-slate-50 dark:bg-slate-800/80 text-slate-600 dark:text-slate-300 font-bold border-b border-slate-200 dark:border-slate-700">
                <tr>
                  <th className="p-3">Banco / Entidad Emisora</th>
                  <th className="p-3 text-right">Ops.</th>
                  <th className="p-3 text-right">Crédito</th>
                  <th className="p-3 text-right">Débito</th>
                  <th className="p-3 text-right">QR</th>
                  <th className="p-3 text-right">Total Cobrado</th>
                  <th className="p-3 text-center">Participación</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {filteredEmisores.map(em => {
                  const isOpen = expandedBanks.has(em.banco_emisor)
                  return (
                    <React.Fragment key={em.banco_emisor}>
                      <tr
                        onClick={() => toggleBank(em.banco_emisor)}
                        className={`cursor-pointer transition-colors ${isOpen ? "bg-purple-50/60 dark:bg-purple-950/20" : "hover:bg-slate-50 dark:hover:bg-slate-800/40"}`}
                        title="Click para ver el detalle por producto de tarjeta"
                      >
                        <td className="p-3 font-bold text-slate-900 dark:text-white flex items-center gap-2">
                          <ChevronDown className={`w-3.5 h-3.5 text-slate-400 transition-transform ${isOpen ? "rotate-0 text-purple-600" : "-rotate-90"}`} />
                          <Building2 className="w-3.5 h-3.5 text-purple-500 shrink-0" />
                          <span>{em.banco_emisor}</span>
                          <span className="text-[10px] font-mono font-normal px-1.5 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-500">
                            {em.productos.length} tipos
                          </span>
                        </td>
                        <td className="p-3 text-right font-mono text-slate-600 dark:text-slate-300">{em.operaciones.toLocaleString("es-PY")}</td>
                        <td className="p-3 text-right font-mono text-blue-700 dark:text-blue-300 whitespace-nowrap">{formatPYG(em.monto_credito)}</td>
                        <td className="p-3 text-right font-mono text-emerald-700 dark:text-emerald-300 whitespace-nowrap">{formatPYG(em.monto_debito)}</td>
                        <td className="p-3 text-right font-mono text-purple-700 dark:text-purple-300 whitespace-nowrap">{formatPYG(em.monto_qr)}</td>
                        <td className="p-3 text-right font-mono font-black text-slate-900 dark:text-white whitespace-nowrap">{formatPYG(em.total)}</td>
                        <td className="p-3 text-center">
                          <div className="flex items-center justify-center gap-2">
                            <div className="w-16 bg-slate-200 dark:bg-slate-700 rounded-full h-1.5 overflow-hidden">
                              <div className="bg-purple-600 h-1.5 rounded-full" style={{ width: `${Math.min(em.participacion_pct, 100)}%` }} />
                            </div>
                            <span className="font-mono text-[11px] font-bold text-slate-600 dark:text-slate-300">{em.participacion_pct.toFixed(1)}%</span>
                          </div>
                        </td>
                      </tr>

                      {isOpen && (
                        <tr className="bg-slate-50/90 dark:bg-slate-900/70">
                          <td colSpan={7} className="p-3 pl-8 border-l-4 border-purple-500">
                            <div className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden bg-white dark:bg-slate-900">
                              <table className="w-full text-left text-[11px] border-collapse">
                                <thead className="bg-slate-100/80 dark:bg-slate-800/80 text-slate-500 font-bold">
                                  <tr>
                                    <th className="p-2">Tarjeta / Producto (POS)</th>
                                    <th className="p-2">Modalidad</th>
                                    <th className="p-2">Procesadora</th>
                                    <th className="p-2 text-right">Ops.</th>
                                    <th className="p-2 text-right">Total Cobrado</th>
                                    <th className="p-2 text-right">% del Banco</th>
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                  {em.productos.map((p, i) => (
                                    <tr key={`${p.nombre_tarjeta}-${p.modalidad}-${i}`} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                                      <td className="p-2 font-semibold text-slate-800 dark:text-slate-200 flex items-center gap-1.5">
                                        <CreditCard className="w-3 h-3 text-slate-400" />
                                        <span>{p.nombre_tarjeta}</span>
                                      </td>
                                      <td className="p-2 uppercase font-bold text-[10px]">
                                        <span className={`px-1.5 py-0.5 rounded ${
                                          p.modalidad === "credito"
                                            ? "bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-300"
                                            : p.modalidad === "debito"
                                            ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300"
                                            : "bg-purple-100 text-purple-800 dark:bg-purple-900/40 dark:text-purple-300"
                                        }`}>
                                          {p.modalidad}
                                        </span>
                                      </td>
                                      <td className="p-2 uppercase text-slate-500 font-mono">{p.proveedor}</td>
                                      <td className="p-2 text-right font-mono text-slate-600 dark:text-slate-300">{p.operaciones.toLocaleString("es-PY")}</td>
                                      <td className="p-2 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">{formatPYG(p.total)}</td>
                                      <td className="p-2 text-right font-mono text-slate-500">{p.participacion_pct.toFixed(1)}%</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  )
                })}
                {filteredEmisores.length === 0 && (
                  <tr>
                    <td colSpan={7} className="p-8 text-center text-slate-400">
                      No se encontraron cobros con tarjeta o QR en el período seleccionado.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
