import React, { useState, useEffect, useCallback, useMemo } from "react"
import { useNavigate } from "react-router-dom"
import {
  TrendingUp, DollarSign, RefreshCcw, FileSpreadsheet,
  ShieldCheck, Percent, ArrowUpRight, Calendar
} from "lucide-react"
import { api } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"

const MESES = [
  { id: 1, nombre: "Enero" },
  { id: 2, nombre: "Febrero" },
  { id: 3, nombre: "Marzo" },
  { id: 4, nombre: "Abril" },
  { id: 5, nombre: "Mayo" },
  { id: 6, nombre: "Junio" },
  { id: 7, nombre: "Julio" },
  { id: 8, nombre: "Agosto" },
  { id: 9, nombre: "Septiembre" },
  { id: 10, nombre: "Octubre" },
  { id: 11, nombre: "Noviembre" },
  { id: 12, nombre: "Diciembre" },
]

const ANIOS = [2025, 2026, 2027]

export default function ExecutiveReportPage() {
  const toast = useToast()
  const navigate = useNavigate()
  const now = new Date()
  const [selectedMonth, setSelectedMonth] = useState(now.getMonth() + 1)
  const [selectedYear, setSelectedYear] = useState(now.getFullYear())
  const [closingData, setClosingData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [exporting, setExporting] = useState(false)

  const fetchPlData = useCallback(async () => {
    setLoading(true)
    try {
      const json = await api.financial.closing.getSummary(selectedMonth, selectedYear, "80150377-9")
      if (json && json.kpis) {
        setClosingData(json)
      } else {
        throw new Error("Respuesta inválida del servidor")
      }
    } catch (err: any) {
      console.error("[ExecutiveReportPage] Error al cargar P&L:", err)
      toast.error("Error de carga", err?.message || "No se pudo consultar el Estado de Resultados real")
    } finally {
      setLoading(false)
    }
  }, [selectedMonth, selectedYear, toast])

  useEffect(() => {
    fetchPlData()
  }, [fetchPlData])

  const handleExportExcel = async () => {
    setExporting(true)
    try {
      await api.financial.closing.downloadExcel(selectedMonth, selectedYear, "80150377-9")
      toast.success("P&L Exportado", "Se descargó el Estado de Resultados consolidado en Excel (.xlsx)")
    } catch (err: any) {
      toast.error("Error al exportar", err?.message || "No se pudo descargar el Excel")
    } finally {
      setExporting(false)
    }
  }

  const pl = useMemo(() => {
    const kpis = closingData?.kpis || {}
    const cogs = closingData?.cogs || {}
    const fin = closingData?.financieros || {}

    const ventas = Number(kpis.ventas_netas || 0)
    const cmv = Number(cogs.total_cmv || 0)
    const margenBruto = Number(kpis.utilidad_bruta || 0)
    const opex = Number(kpis.total_opex || 0)
    const ebitda = Number(closingData?.ebitda || kpis.ebitda || 0)
    const gastosFinancieros = Number(fin.total_gastos || 0)
    const difCambioNeta = Number(fin.diferencia_cambio_neta || 0)
    const resultadoNeto = Number(closingData?.resultado_neto || kpis.resultado_neto || 0)

    const pct = (val: number) => (ventas > 0 ? (val / ventas) * 100 : 0)

    return {
      ventas,
      cmv,
      cmvPct: Number(cogs.pct_sobre_ventas ?? pct(cmv)),
      margenBruto,
      margenBrutoPct: Number(kpis.margen_bruto_pct ?? pct(margenBruto)),
      opex,
      opexPct: Number(kpis.absorcion_opex_pct ?? pct(opex)),
      ebitda,
      ebitdaPct: Number(kpis.ebitda_pct ?? pct(ebitda)),
      gastosFinancieros,
      gastosFinancierosPct: pct(gastosFinancieros),
      difCambioNeta,
      difCambioNetaPct: pct(difCambioNeta),
      resultadoNeto,
      resultadoNetoPct: Number(kpis.resultado_neto_pct ?? pct(resultadoNeto)),
    }
  }, [closingData])

  const opexBreakdown = useMemo(() => {
    const nominaTotal = Number(closingData?.nomina?.total_costo_laboral || 0)
    const opexObj = closingData?.opex || {}
    const ocupacion = Number(opexObj.ocupacion_servicios?.total || 0)
    const mantenimiento = Number(opexObj.mantenimiento_infraestructura?.total || 0)
    const logistica = Number(opexObj.logistica_operacion?.total || 0)
    const administracion = Number(opexObj.administracion_tecnologia?.total || 0)

    const total = nominaTotal + ocupacion + mantenimiento + logistica + administracion
    const calcPct = (m: number) => (total > 0 ? Number(((m / total) * 100).toFixed(1)) : 0)

    return [
      { rubro: "Nómina & Cargas Sociales (SueldOK)", monto: nominaTotal, pct: calcPct(nominaTotal), color: "#3b82f6" },
      { rubro: "Ocupación, Seguros y Servicios (ANDE / Internet)", monto: ocupacion, pct: calcPct(ocupacion), color: "#10b981" },
      { rubro: "Mantenimiento e Infraestructura", monto: mantenimiento, pct: calcPct(mantenimiento), color: "#f59e0b" },
      { rubro: "Logística e Insumos Salón", monto: logistica, pct: calcPct(logistica), color: "#8b5cf6" },
      { rubro: "Administración, Cartelería y Gestión", monto: administracion, pct: calcPct(administracion), color: "#ec4899" },
    ]
  }, [closingData])

  const mesNombre = MESES.find((m) => m.id === selectedMonth)?.nombre || `Mes ${selectedMonth}`

  return (
    <div className="space-y-6 animate-fade-in-up pb-16">
      {/* ── LUXURY COMMAND DECK HEADER ── */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950/90 text-white p-7 border border-indigo-500/20 shadow-2xl shadow-indigo-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-indigo-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-1/3 -mb-20 w-60 h-60 bg-purple-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-indigo-600 via-purple-600 to-pink-500 border border-indigo-400/30 text-white flex items-center justify-center shadow-lg shadow-indigo-500/25">
                  <TrendingUp className="w-7 h-7" />
                </div>
                <span className="absolute -bottom-1 -right-1 flex h-4 w-4">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-indigo-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-4 w-4 bg-indigo-500 border-2 border-slate-950"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="text-[10px] font-extrabold tracking-widest text-indigo-400 uppercase bg-indigo-500/10 px-2.5 py-0.5 rounded-md border border-indigo-500/20">
                    DIRECCIÓN EJECUTIVA · C-LEVEL
                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    P&L Conectado al Cierre Mensual Real
                  </span>
                </div>
                <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                  Reportes Gerenciales & Estado de Resultados (P&L)
                </h1>
                <p className="text-xs text-slate-400 font-medium mt-0.5">
                  Consolidado real devengado de Extra Supermercado Mayorista ({mesNombre} {selectedYear})
                </p>
              </div>
            </div>

            {/* Micro pills */}
            <div className="flex items-center gap-2.5 pt-1 text-[11px] text-slate-300 flex-wrap">
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono">
                🏢 Extra Supermercado Mayorista · GRUPO SANTA TERESA E.A.S. (RUC 80150377-9)
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-emerald-400">
                📈 EBITDA {pl.ebitdaPct.toFixed(2)}% ({formatPYG(pl.ebitda)})
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-purple-300">
                💰 Resultado Neto {formatPYG(pl.resultadoNeto)}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5 self-start lg:self-auto flex-wrap">
            <div className="flex items-center gap-1.5 bg-slate-800/90 border border-slate-700 rounded-2xl px-3 py-1.5">
              <Calendar className="w-3.5 h-3.5 text-indigo-400" />
              <select
                value={selectedMonth}
                onChange={(e) => setSelectedMonth(Number(e.target.value))}
                className="bg-transparent text-xs font-bold text-white outline-none cursor-pointer"
              >
                {MESES.map((m) => (
                  <option key={m.id} value={m.id} className="bg-slate-900 text-white">
                    {m.nombre}
                  </option>
                ))}
              </select>
              <select
                value={selectedYear}
                onChange={(e) => setSelectedYear(Number(e.target.value))}
                className="bg-transparent text-xs font-bold text-slate-300 outline-none cursor-pointer"
              >
                {ANIOS.map((y) => (
                  <option key={y} value={y} className="bg-slate-900 text-white">
                    {y}
                  </option>
                ))}
              </select>
            </div>

            <button
              onClick={fetchPlData}
              disabled={loading}
              className="flex items-center gap-1.5 px-4 py-2.5 rounded-2xl border border-slate-700 bg-slate-800/80 text-xs font-bold text-slate-200 hover:bg-slate-700 transition cursor-pointer shadow-sm disabled:opacity-50"
            >
              <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
              Sincronizar
            </button>
            <button
              onClick={handleExportExcel}
              disabled={exporting || loading}
              className="flex items-center gap-2 px-5 py-2.5 rounded-2xl bg-gradient-to-r from-indigo-600 via-purple-600 to-pink-600 hover:from-indigo-500 hover:to-pink-500 text-white text-xs font-black shadow-lg shadow-indigo-500/25 transition cursor-pointer active:scale-95 disabled:opacity-50"
            >
              <FileSpreadsheet className="w-4 h-4" />
              {exporting ? "Exportando..." : "Exportar P&L"}
            </button>
          </div>
        </div>
      </div>

      {/* ── KPI CARDS ── */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* KPI 1 */}
        <div className="relative overflow-hidden rounded-2xl p-4 bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
          <div className="h-1 w-full bg-gradient-to-r from-blue-500 to-indigo-500 absolute top-0 left-0" />
          <div className="flex items-center justify-between mb-1">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Ventas Netas Mensuales</span>
            <div className="p-2 rounded-xl bg-blue-50 dark:bg-blue-950/50 text-blue-600">
              <DollarSign className="w-4 h-4" />
            </div>
          </div>
          <p className="text-2xl font-black font-mono text-blue-600 dark:text-blue-400">
            {formatPYG(pl.ventas)}
          </p>
          <div className="flex items-center justify-between text-xs text-slate-400 mt-2 pt-2 border-t border-slate-100 dark:border-slate-800">
            <span>CMV Real: <strong className="text-slate-700 dark:text-slate-200 font-mono">{pl.cmvPct.toFixed(2)}%</strong></span>
            <span className="text-blue-600 font-bold font-mono">{closingData?.kpis?.tickets_auditados?.toLocaleString() || 0} tickets</span>
          </div>
        </div>

        {/* KPI 2 */}
        <div className="relative overflow-hidden rounded-2xl p-4 bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
          <div className="h-1 w-full bg-gradient-to-r from-emerald-500 to-teal-500 absolute top-0 left-0" />
          <div className="flex items-center justify-between mb-1">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Margen Bruto Comercial</span>
            <div className="p-2 rounded-xl bg-emerald-50 dark:bg-emerald-950/50 text-emerald-600">
              <Percent className="w-4 h-4" />
            </div>
          </div>
          <p className="text-2xl font-black font-mono text-emerald-600 dark:text-emerald-400">
            {formatPYG(pl.margenBruto)}
          </p>
          <div className="flex items-center justify-between text-xs text-slate-400 mt-2 pt-2 border-t border-slate-100 dark:border-slate-800">
            <span>Rentabilidad Bruta: <strong className="text-slate-700 dark:text-slate-200 font-mono">{pl.margenBrutoPct.toFixed(2)}%</strong></span>
            <span className="text-emerald-600 font-bold font-mono">Neto c/ Rebates</span>
          </div>
        </div>

        {/* KPI 3 */}
        <div className="relative overflow-hidden rounded-2xl p-4 bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
          <div className="h-1 w-full bg-gradient-to-r from-purple-500 to-pink-500 absolute top-0 left-0" />
          <div className="flex items-center justify-between mb-1">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">EBITDA Operativo</span>
            <div className="p-2 rounded-xl bg-purple-50 dark:bg-purple-950/50 text-purple-600">
              <TrendingUp className="w-4 h-4" />
            </div>
          </div>
          <p className={`text-2xl font-black font-mono ${pl.ebitda >= 0 ? "text-purple-600 dark:text-purple-400" : "text-rose-600 dark:text-rose-400"}`}>
            {formatPYG(pl.ebitda)}
          </p>
          <div className="flex items-center justify-between text-xs text-slate-400 mt-2 pt-2 border-t border-slate-100 dark:border-slate-800">
            <span>Margen EBITDA: <strong className="text-slate-700 dark:text-slate-200 font-mono">{pl.ebitdaPct.toFixed(2)}%</strong></span>
            <span className="text-purple-600 font-bold font-mono">OPEX {pl.opexPct.toFixed(1)}%</span>
          </div>
        </div>

        {/* KPI 4 */}
        <div className="relative overflow-hidden rounded-2xl p-4 bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
          <div className="h-1 w-full bg-gradient-to-r from-amber-500 to-orange-500 absolute top-0 left-0" />
          <div className="flex items-center justify-between mb-1">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Resultado Neto del Mes</span>
            <div className="p-2 rounded-xl bg-amber-50 dark:bg-amber-950/50 text-amber-600">
              <ShieldCheck className="w-4 h-4" />
            </div>
          </div>
          <p className={`text-2xl font-black font-mono ${pl.resultadoNeto >= 0 ? "text-amber-600 dark:text-amber-400" : "text-rose-600 dark:text-rose-400"}`}>
            {formatPYG(pl.resultadoNeto)}
          </p>
          <div className="flex items-center justify-between text-xs text-slate-400 mt-2 pt-2 border-t border-slate-100 dark:border-slate-800">
            <span>Margen Neto: <strong className="text-slate-700 dark:text-slate-200 font-mono">{pl.resultadoNetoPct.toFixed(2)}%</strong></span>
            <button
              onClick={() => navigate("/cierre-mensual")}
              className="text-indigo-600 dark:text-indigo-400 hover:underline font-bold inline-flex items-center gap-0.5 cursor-pointer"
            >
              Ver Cierre <ArrowUpRight className="w-3 h-3" />
            </button>
          </div>
        </div>
      </div>

      {/* ── CUADRO DE P&L & GRÁFICO OPEX ── */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Tabla P&L Estructurada */}
        <div className="lg:col-span-2 p-5 rounded-2xl bg-white dark:bg-slate-800/90 border border-slate-200 dark:border-slate-700/60 shadow-sm space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
            <div>
              <h2 className="text-base font-black text-gray-900 dark:text-white">Estado de Resultados Consolidado (P&L)</h2>
              <p className="text-xs text-gray-400">Datos auditados en vivo desde el motor de Cierre Mensual</p>
            </div>
            <span className="text-xs font-mono font-bold text-emerald-600">{mesNombre} {selectedYear}</span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <tbody className="divide-y divide-gray-100 dark:divide-slate-700/60">
                <tr className="font-bold text-gray-900 dark:text-white">
                  <td className="py-2.5">(=) Ventas Netas Facturadas (Cajas POS)</td>
                  <td className="py-2.5 text-right font-mono">{formatPYG(pl.ventas)}</td>
                  <td className="py-2.5 text-right font-mono text-gray-400">100.0%</td>
                </tr>
                <tr className="text-rose-600 dark:text-rose-400">
                  <td className="py-2.5 pl-4">(-) Costo de Mercadería Vendida Neto (CMV c/ Rebates y MP)</td>
                  <td className="py-2.5 text-right font-mono">-{formatPYG(pl.cmv)}</td>
                  <td className="py-2.5 text-right font-mono">{pl.cmvPct.toFixed(2)}%</td>
                </tr>
                <tr className="bg-emerald-50/50 dark:bg-emerald-950/30 font-black text-emerald-800 dark:text-emerald-300">
                  <td className="py-2.5 pl-2">(=) Margen Comercial Bruto</td>
                  <td className="py-2.5 text-right font-mono text-sm">{formatPYG(pl.margenBruto)}</td>
                  <td className="py-2.5 text-right font-mono">{pl.margenBrutoPct.toFixed(2)}%</td>
                </tr>
                <tr className="text-amber-600 dark:text-amber-400">
                  <td className="py-2.5 pl-4">(-) Gastos Operativos Totales (Nómina + OPEX)</td>
                  <td className="py-2.5 text-right font-mono">-{formatPYG(pl.opex)}</td>
                  <td className="py-2.5 text-right font-mono">{pl.opexPct.toFixed(2)}%</td>
                </tr>
                <tr className="bg-purple-50/50 dark:bg-purple-950/30 font-black text-purple-800 dark:text-purple-300">
                  <td className="py-2.5 pl-2">(=) EBITDA Operativo</td>
                  <td className="py-2.5 text-right font-mono text-sm">{formatPYG(pl.ebitda)}</td>
                  <td className="py-2.5 text-right font-mono">{pl.ebitdaPct.toFixed(2)}%</td>
                </tr>
                <tr className="text-rose-500">
                  <td className="py-2.5 pl-4">(-) Gastos Financieros & Comisiones Bancarias/POS</td>
                  <td className="py-2.5 text-right font-mono">-{formatPYG(pl.gastosFinancieros)}</td>
                  <td className="py-2.5 text-right font-mono">{pl.gastosFinancierosPct.toFixed(2)}%</td>
                </tr>
                <tr className="text-emerald-600 dark:text-emerald-400">
                  <td className="py-2.5 pl-4">(+) Ganancia Neta por Diferencia de Cambio</td>
                  <td className="py-2.5 text-right font-mono">
                    {pl.difCambioNeta >= 0 ? `+${formatPYG(pl.difCambioNeta)}` : formatPYG(pl.difCambioNeta)}
                  </td>
                  <td className="py-2.5 text-right font-mono">{pl.difCambioNetaPct.toFixed(2)}%</td>
                </tr>
                <tr className="bg-amber-50/70 dark:bg-amber-950/40 font-black text-amber-900 dark:text-amber-200 border-t-2 border-amber-300 dark:border-amber-700">
                  <td className="py-3 pl-2 text-sm">(=) RESULTADO NETO DEL EJERCICIO</td>
                  <td className={`py-3 text-right font-mono text-base ${pl.resultadoNeto >= 0 ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"}`}>
                    {formatPYG(pl.resultadoNeto)}
                  </td>
                  <td className="py-3 text-right font-mono text-sm font-bold">{pl.resultadoNetoPct.toFixed(2)}%</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        {/* Gráfico OpEx */}
        <div className="p-5 rounded-2xl bg-white dark:bg-slate-800/90 border border-slate-200 dark:border-slate-700/60 shadow-sm space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
            <div>
              <h2 className="text-sm font-black text-gray-900 dark:text-white">Composición del OpEx Real</h2>
              <p className="text-xs text-gray-400">Total: {formatPYG(pl.opex)} / mes</p>
            </div>
          </div>

          <div className="space-y-3 pt-2">
            {opexBreakdown.map((item, idx) => (
              <div key={idx} className="space-y-1">
                <div className="flex items-center justify-between text-xs gap-2">
                  <span className="font-bold text-gray-800 dark:text-gray-200">{item.rubro}</span>
                  <span className="font-mono font-black whitespace-nowrap">{formatPYG(item.monto)}</span>
                </div>
                <div className="w-full h-2 rounded-full bg-gray-100 dark:bg-slate-700 overflow-hidden">
                  <div className="h-full rounded-full" style={{ width: `${Math.min(100, item.pct)}%`, backgroundColor: item.color }} />
                </div>
                <div className="text-right text-[10px] font-mono text-gray-400">{item.pct}% del gasto total</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
