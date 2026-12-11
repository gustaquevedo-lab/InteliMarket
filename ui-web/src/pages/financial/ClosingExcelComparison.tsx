import { useEffect, useState } from "react"
import { RefreshCw, AlertTriangle, CheckCircle2, Info, Scale, FileSpreadsheet } from "lucide-react"
import { api } from "../../api"
import { formatPYG } from "../../utils/format"

export function ClosingExcelComparison() {
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const loadComparison = async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api.financial.closing.getExcelComparison()
      setData(res)
    } catch (err: any) {
      setError(err?.message || "No se pudo cargar el comparativo Excel vs BD")
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadComparison()
  }, [])

  if (loading) {
    return (
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-12 text-center space-y-3">
        <RefreshCw className="w-7 h-7 animate-spin text-indigo-500 mx-auto" />
        <p className="text-xs font-semibold text-slate-500">
          Cruzando Cierre Reconstruido Enero–Julio 2026 (Excel) contra Base de Datos en vivo...
        </p>
      </div>
    )
  }

  if (error || !data) {
    return (
      <div className="bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-800 rounded-2xl p-6 text-center space-y-3">
        <AlertTriangle className="w-7 h-7 text-rose-500 mx-auto" />
        <p className="text-xs font-bold text-rose-700 dark:text-rose-300">{error || "Sin datos"}</p>
        <button
          type="button"
          onClick={loadComparison}
          className="px-4 py-2 rounded-xl bg-rose-600 text-white text-xs font-bold cursor-pointer"
        >
          Reintentar
        </button>
      </div>
    )
  }

  const acumEx = data.acumulado?.excel || {}
  const acumBd = data.acumulado?.bd || {}
  const acumDiff = data.acumulado?.diferencia || {}
  const bal = data.balance_julio_excel || {}
  const pasBd = data.pasivos_vivos_bd || {}

  return (
    <div className="space-y-6">
      {/* Banner Fuente de Verdad */}
      <div className="bg-gradient-to-r from-indigo-950 via-slate-900 to-slate-900 text-white rounded-2xl p-5 border border-indigo-500/30 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2 text-xs font-bold text-indigo-300">
            <FileSpreadsheet className="w-4 h-4" />
            <span>{data.fuente_verdad}</span>
          </div>
          <h3 className="text-base font-extrabold">
            Comparativo Enero–Julio 2026: Excel (Fuente de Verdad) vs. Base de Datos
          </h3>
          <p className="text-xs text-slate-300">
            Vista de auditoría 100% no destructiva: compara los saldos del Excel oficial contra los cálculos en vivo de PostgreSQL.
          </p>
        </div>
        <button
          type="button"
          onClick={loadComparison}
          className="px-4 py-2 rounded-xl bg-white/10 hover:bg-white/20 text-xs font-bold flex items-center gap-2 self-start md:self-auto cursor-pointer transition"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Recalcular cruce
        </button>
      </div>

      {/* Diagnóstico */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {(data.diagnostico || []).map((d: any, idx: number) => {
          const isOk = d.severidad === "ok"
          const isWarn = d.severidad === "warning"
          return (
            <div
              key={idx}
              className={`p-4 rounded-2xl border flex items-start gap-3 ${
                isOk
                  ? "bg-emerald-50/70 dark:bg-emerald-950/20 border-emerald-200 dark:border-emerald-800/60"
                  : isWarn
                  ? "bg-amber-50/70 dark:bg-amber-950/20 border-amber-200 dark:border-amber-800/60"
                  : "bg-indigo-50/70 dark:bg-indigo-950/20 border-indigo-200 dark:border-indigo-800/60"
              }`}
            >
              {isOk ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
              ) : isWarn ? (
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              ) : (
                <Info className="w-4 h-4 text-indigo-600 shrink-0 mt-0.5" />
              )}
              <div className="space-y-0.5 text-xs">
                <p className="font-extrabold text-slate-900 dark:text-white">{d.titulo}</p>
                <p className="text-slate-600 dark:text-slate-300 leading-relaxed">{d.detalle}</p>
              </div>
            </div>
          )
        })}
      </div>

      {/* Tabla Comparativa Mes a Mes (Estado de Resultados) */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 overflow-hidden shadow-sm">
        <div className="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
          <h4 className="text-sm font-extrabold text-slate-900 dark:text-white">
            Estado de Resultados Enero–Julio 2026 (Excel vs. BD en vivo)
          </h4>
          <span className="text-[11px] text-slate-500">Diferencia = BD − Excel</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 dark:bg-slate-800/80 text-slate-500 dark:text-slate-400 font-bold border-b border-slate-200 dark:border-slate-800">
              <tr>
                <th className="px-3.5 py-2.5">Mes</th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">Ventas Excel</th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">Ventas BD</th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">CMV Excel</th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">CMV BD</th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">Gastos+RRHH Excel</th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">Gastos+RRHH BD</th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">Res. Neto Excel</th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">Res. Neto BD</th>
                <th className="px-3 py-2.5 text-right whitespace-nowrap">Brecha Neto</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
              {(data.meses || []).map((row: any) => (
                <tr key={row.mes} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                  <td className="px-3.5 py-2.5 font-bold text-slate-900 dark:text-white whitespace-nowrap">
                    {row.mes_nombre}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap">{formatPYG(row.excel.ventas)}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-emerald-700 dark:text-emerald-400 whitespace-nowrap">{formatPYG(row.bd.ventas)}</td>
                  <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap">{formatPYG(row.excel.cmv)}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-slate-600 dark:text-slate-300 whitespace-nowrap">{formatPYG(row.bd.cmv)}</td>
                  <td className="px-3 py-2.5 text-right font-mono whitespace-nowrap">{formatPYG(row.excel.total_gastos)}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-amber-700 dark:text-amber-400 whitespace-nowrap">{formatPYG(row.bd.total_gastos)}</td>
                  <td className={`px-3 py-2.5 text-right font-mono font-bold whitespace-nowrap ${row.excel.resultado_neto >= 0 ? "text-emerald-600" : "text-rose-600"}`}>
                    {formatPYG(row.excel.resultado_neto)}
                  </td>
                  <td className={`px-3 py-2.5 text-right font-mono font-bold whitespace-nowrap ${row.bd.resultado_neto >= 0 ? "text-emerald-600" : "text-rose-600"}`}>
                    {formatPYG(row.bd.resultado_neto)}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono font-semibold text-amber-600 dark:text-amber-400 whitespace-nowrap">
                    {formatPYG(row.diferencia.resultado_neto)}
                  </td>
                </tr>
              ))}
              <tr className="bg-slate-100/90 dark:bg-slate-800 font-black border-t-2 border-slate-300 dark:border-slate-700">
                <td className="px-3.5 py-3 text-slate-900 dark:text-white whitespace-nowrap">TOTAL ENE–JUL</td>
                <td className="px-3 py-3 text-right font-mono whitespace-nowrap">{formatPYG(acumEx.ventas)}</td>
                <td className="px-3 py-3 text-right font-mono text-emerald-700 dark:text-emerald-400 whitespace-nowrap">{formatPYG(acumBd.ventas)}</td>
                <td className="px-3 py-3 text-right font-mono whitespace-nowrap">{formatPYG(acumEx.cmv)}</td>
                <td className="px-3 py-3 text-right font-mono whitespace-nowrap">{formatPYG(acumBd.cmv)}</td>
                <td className="px-3 py-3 text-right font-mono whitespace-nowrap">{formatPYG(acumEx.total_gastos)}</td>
                <td className="px-3 py-3 text-right font-mono text-amber-700 dark:text-amber-400 whitespace-nowrap">{formatPYG(acumBd.total_gastos)}</td>
                <td className="px-3 py-3 text-right font-mono text-rose-600 whitespace-nowrap">{formatPYG(acumEx.resultado_neto)}</td>
                <td className="px-3 py-3 text-right font-mono text-rose-600 whitespace-nowrap">{formatPYG(acumBd.resultado_neto)}</td>
                <td className="px-3 py-3 text-right font-mono text-amber-600 whitespace-nowrap">{formatPYG(acumDiff.resultado_neto)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      {/* Balance General al 31/07 (Excel) vs. Pasivos Vivos Clasificados en BD */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-5 space-y-3">
          <div className="flex items-center gap-2">
            <Scale className="w-4 h-4 text-indigo-600" />
            <h4 className="text-sm font-extrabold text-slate-900 dark:text-white">
              Balance General al 31/07/2026 (Excel Oficial)
            </h4>
          </div>
          <div className="grid grid-cols-2 gap-3 text-xs">
            <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 space-y-1.5">
              <p className="text-[10px] font-black uppercase text-slate-400">Activo Total</p>
              <p className="text-base font-black font-mono text-slate-900 dark:text-white">{formatPYG(bal.activo?.total_activo || 0)}</p>
              <p className="text-[11px] text-slate-500">Disponible: {formatPYG(bal.activo?.disponible || 0)}</p>
              <p className="text-[11px] text-slate-500">Stock: {formatPYG(bal.activo?.stock || 0)}</p>
              <p className="text-[11px] text-slate-500">CxC / Vales: {formatPYG(bal.activo?.cuentas_por_cobrar || 0)}</p>
              <p className="text-[11px] text-slate-500">Activo Fijo: {formatPYG(bal.activo?.activo_fijo || 0)}</p>
            </div>
            <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 space-y-1.5">
              <p className="text-[10px] font-black uppercase text-slate-400">Pasivo Total</p>
              <p className="text-base font-black font-mono text-rose-600">{formatPYG(bal.pasivo?.total_pasivo || 0)}</p>
              <p className="text-[11px] text-slate-500">Prov. Comerciales: {formatPYG(bal.pasivo?.proveedores_comerciales || 0)}</p>
              <p className="text-[11px] text-slate-500">Préstamo Gonzalito: {formatPYG(bal.pasivo?.prestamo_gonzalito || 0)}</p>
              <p className="text-[11px] text-slate-500">Chacomer Minitruck: {formatPYG(bal.pasivo?.chacomer_minitruck || 0)}</p>
              <p className="text-[11px] text-slate-500">CxP Varias/Gastos: {formatPYG(bal.pasivo?.cxp_varias_gastos || 0)}</p>
              <p className="text-[11px] text-slate-500">Cheques Diferidos: {formatPYG(bal.pasivo?.cheques_diferidos || 0)}</p>
            </div>
          </div>
        </div>

        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-5 space-y-3">
          <h4 className="text-sm font-extrabold text-slate-900 dark:text-white">
            Pasivos Vivos Clasificados Hoy en Base de Datos
          </h4>
          <p className="text-xs text-slate-500">
            Desglose actual en PostgreSQL aplicando la separación de Préstamo Gonzalito, Inversión Chacomer y Gastos Casa Gonzalito (sin borrar comprobantes).
          </p>
          <div className="space-y-2 text-xs">
            {[
              { label: "Proveedores Comerciales (Mercadería)", item: pasBd.comercial, color: "text-slate-900 dark:text-white" },
              { label: "Préstamo Gonzalito / Parte Relacionada", item: pasBd.prestamo, color: "text-purple-600 dark:text-purple-400" },
              { label: "Financiación Inversión (Chacomer Minitruck)", item: pasBd.inversion, color: "text-indigo-600 dark:text-indigo-400" },
              { label: "Gastos / CxP a Reclasificar (Casa Gonzalito)", item: pasBd.gasto_operativo, color: "text-amber-600 dark:text-amber-400" },
              { label: "Cheques Diferidos Emitidos", item: pasBd.cheques_diferidos, color: "text-blue-600 dark:text-blue-400" },
            ].map((row, i) => (
              <div key={i} className="flex items-center justify-between p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-800">
                <div>
                  <span className="font-bold text-slate-800 dark:text-slate-200 block">{row.label}</span>
                  <span className="text-[10px] text-slate-400">{row.item?.count || 0} registros vigentes</span>
                </div>
                <span className={`font-mono font-black text-sm whitespace-nowrap ${row.color}`}>
                  {formatPYG(row.item?.monto || 0)}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
