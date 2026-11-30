import { useState, useEffect, useCallback } from "react"
import {
  BarChart3, DollarSign, Percent, AlertTriangle, Shield,
  Target, AlertCircle, Sparkles, FileText, RefreshCw,
  Plus, CheckCircle2, X, Search, PackageMinus, Loader2
} from "lucide-react"
import { api, client, COMPANY_ID } from "../../api/index"
import { formatPYG, getTodayAsuncion } from "../../utils/format"
import { useToast } from "../../context/ToastContext"

type MotivoMerma =
  | "caducidad_vencimiento"
  | "rotura_manipulacion"
  | "deshidratacion_frio"
  | "perdida_desconocida"

const MOTIVOS_MERMA: { value: MotivoMerma; label: string }[] = [
  { value: "caducidad_vencimiento", label: "Caducidad / Vencimiento de Lote" },
  { value: "rotura_manipulacion", label: "Rotura / Daño de Manipulación" },
  { value: "deshidratacion_frio", label: "Deshidratación / Pérdida en Frío" },
  { value: "perdida_desconocida", label: "Diferencia Física / Pérdida Desconocida" },
]

function getDefaultDateFrom(): string {
  const today = getTodayAsuncion()
  const [y, m, d] = today.split("-").map(Number)
  const dt = new Date(Date.UTC(y, m - 1, d))
  dt.setUTCDate(dt.getUTCDate() - 30)
  return dt.toISOString().slice(0, 10)
}

export default function ShrinkagePage() {
  const toast = useToast()
  const [tab, setTab] = useState<"dashboard" | "alertas" | "recomendaciones" | "libro_bajas">("dashboard")
  const [loading, setLoading] = useState(true)

  // Rango de fechas en America/Asuncion
  const [fechaDesde, setFechaDesde] = useState<string>(getDefaultDateFrom)
  const [fechaHasta, setFechaHasta] = useState<string>(getTodayAsuncion)

  // Datos reales del Backend
  const [dashboardData, setDashboardData] = useState<any>(null)
  const [alerts, setAlerts] = useState<any[]>([])
  const [recommendations, setRecommendations] = useState<any[]>([])
  const [records, setRecords] = useState<any[]>([])

  // Acciones en curso
  const [resolvingId, setResolvingId] = useState<string | null>(null)
  const [applyingId, setApplyingId] = useState<string | null>(null)

  // Modal de Registro de Merma Real
  const [showModal, setShowModal] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [warehouses, setWarehouses] = useState<any[]>([])
  const [warehouseId, setWarehouseId] = useState("")
  const [productSearch, setProductSearch] = useState("")
  const [productOptions, setProductOptions] = useState<any[]>([])
  const [searchingProducts, setSearchingProducts] = useState(false)
  const [selectedProduct, setSelectedProduct] = useState<any | null>(null)
  const [cantidad, setCantidad] = useState("1")
  const [motivo, setMotivo] = useState<MotivoMerma>("caducidad_vencimiento")
  const [sector, setSector] = useState("")
  const [observaciones, setObservaciones] = useState("")
  const [lotId, setLotId] = useState<string | null>(null)

  const loadShrinkageData = useCallback(async () => {
    setLoading(true)
    try {
      const [dash, alt, rec, recs] = await Promise.allSettled([
        client.get<any>("/v1/shrinkage/dashboard", {
          company_id: COMPANY_ID,
          fecha_desde: fechaDesde,
          fecha_hasta: fechaHasta,
        }),
        api.shrinkage.listAlerts(COMPANY_ID, { is_resolved: false }),
        api.shrinkage.listRecommendations(COMPANY_ID),
        api.shrinkage.listRecords(COMPANY_ID, fechaDesde, fechaHasta),
      ])

      if (dash.status === "fulfilled" && dash.value) setDashboardData(dash.value)
      if (alt.status === "fulfilled" && Array.isArray(alt.value)) setAlerts(alt.value)
      if (rec.status === "fulfilled" && Array.isArray(rec.value)) setRecommendations(rec.value)
      if (recs.status === "fulfilled" && Array.isArray(recs.value)) setRecords(recs.value)
    } catch (e: any) {
      toast.error("Error al cargar mermas", e.message)
    } finally {
      setLoading(false)
    }
  }, [fechaDesde, fechaHasta, toast])

  useEffect(() => {
    loadShrinkageData()
  }, [loadShrinkageData])

  // Cargar depósitos al abrir modal por primera vez
  useEffect(() => {
    if (!showModal || warehouses.length > 0) return
    api.warehouses.list().then((list) => {
      const arr = Array.isArray(list) ? list : []
      setWarehouses(arr)
      if (arr.length > 0 && !warehouseId) setWarehouseId(arr[0].id)
    }).catch(() => {})
  }, [showModal, warehouses.length, warehouseId])

  // Búsqueda de productos para registrar merma
  useEffect(() => {
    if (!showModal) return
    const q = productSearch.trim()
    if (q.length < 2) {
      setProductOptions([])
      return
    }
    const timer = setTimeout(async () => {
      setSearchingProducts(true)
      try {
        const res = await api.products.list({ search: q, activo: true, limit: 15 })
        setProductOptions(Array.isArray(res) ? res : [])
      } catch {
        setProductOptions([])
      } finally {
        setSearchingProducts(false)
      }
    }, 250)
    return () => clearTimeout(timer)
  }, [showModal, productSearch])

  const openRegisterModal = (prefill?: any) => {
    if (prefill) {
      setSelectedProduct({
        id: prefill.product_id,
        nombre: prefill.product_nombre,
        sku: prefill.sku,
        costo_promedio: prefill.costo_unitario,
      })
      if (prefill.warehouse_id) setWarehouseId(prefill.warehouse_id)
      setLotId(prefill.lot_id || null)
      setCantidad(String(prefill.stock_gondola || 1))
      setMotivo("caducidad_vencimiento")
      setSector("Góndola / FEFO")
      setObservaciones(`Baja por alerta de lote ${prefill.lote || ""}`.trim())
    } else {
      setSelectedProduct(null)
      setLotId(null)
      setProductSearch("")
      setProductOptions([])
      setCantidad("1")
      setMotivo("caducidad_vencimiento")
      setSector("")
      setObservaciones("")
    }
    setShowModal(true)
  }

  const handleRegisterShrinkage = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedProduct) {
      toast.error("Producto requerido", "Seleccioná un producto del catálogo")
      return
    }
    if (!warehouseId) {
      toast.error("Depósito requerido", "Seleccioná un depósito o sucursal")
      return
    }
    const cantNum = parseFloat(cantidad)
    if (!Number.isFinite(cantNum) || cantNum <= 0) {
      toast.error("Cantidad inválida", "La cantidad debe ser mayor a 0")
      return
    }

    setSubmitting(true)
    try {
      const res = await client.post<any>("/v1/shrinkage/records", {
        company_id: COMPANY_ID,
        warehouse_id: warehouseId,
        product_id: selectedProduct.id,
        cantidad: cantNum,
        motivo,
        sector: sector.trim() || undefined,
        observaciones: observaciones.trim(),
        lot_id: lotId || undefined,
      })
      toast.success(
        `Merma registrada (${res.codigo})`,
        `${res.product_nombre}: impacto ${formatPYG(res.impacto_financiero_gs)} · Stock restante: ${res.stock_restante}`
      )
      setShowModal(false)
      await loadShrinkageData()
    } catch (err: any) {
      toast.error("Error al registrar merma", err?.message || "No se pudo completar la baja")
    } finally {
      setSubmitting(false)
    }
  }

  const handleResolveAlert = async (alertId: string) => {
    setResolvingId(alertId)
    try {
      await api.shrinkage.resolveAlert(COMPANY_ID, alertId)
      toast.success("Alerta resuelta", "La alerta fue marcada como resuelta")
      setAlerts((prev) => prev.filter((a) => a.id !== alertId))
    } catch (err: any) {
      toast.error("Error al resolver alerta", err?.message || "No se pudo resolver")
    } finally {
      setResolvingId(null)
    }
  }

  const handleApplyRecommendation = async (recId: string) => {
    setApplyingId(recId)
    try {
      await api.shrinkage.applyRecommendation(COMPANY_ID, recId)
      toast.success("Recomendación aplicada", "Se registró la aplicación en prevención de pérdidas")
      await loadShrinkageData()
    } catch (err: any) {
      toast.error("Error al aplicar", err?.message || "No se pudo aplicar la recomendación")
    } finally {
      setApplyingId(null)
    }
  }

  const kpis = dashboardData?.kpis || {
    merma_total_gs: 0,
    merma_tasa_pct: 0,
    tasa_meta_pct: 2.0,
    total_ventas_gs: 0,
    total_inventario_costo_gs: 0,
    ahorro_prevencion_gs: 0,
    causa_principal: "Sin registros",
    causa_principal_pct: 0,
    total_bajas: 0,
  }

  const descomp = dashboardData?.descomposicion || {
    caducidad_vencimiento: { monto: 0, pct: 0 },
    rotura_manipulacion: { monto: 0, pct: 0 },
    deshidratacion_frio: { monto: 0, pct: 0 },
    perdida_desconocida: { monto: 0, pct: 0 },
  }

  const categoriesCrit = dashboardData?.categorias_criticas || []

  return (
    <div className="space-y-6 animate-fade-in-up pb-16">
      {/* HEADER */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-rose-950/90 text-white p-7 border border-rose-500/20 shadow-2xl shadow-rose-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-rose-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-1/3 -mb-20 w-60 h-60 bg-pink-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-rose-600 to-pink-500 border border-rose-400/30 text-white flex items-center justify-center shadow-lg shadow-rose-500/25">
                  <AlertTriangle className="w-7 h-7" />
                </div>
                <span className="absolute -bottom-1 -right-1 flex h-4 w-4">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-rose-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-4 w-4 bg-rose-500 border-2 border-slate-950"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="text-[10px] font-extrabold tracking-widest text-rose-400 uppercase bg-rose-500/10 px-2.5 py-0.5 rounded-md border border-rose-500/20">
                    PREVENCIÓN DE PÉRDIDAS · CONTROL DE MERMA & FEFO
                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-pink-500/20 text-pink-300 border border-pink-500/30">
                    <span className="w-1.5 h-1.5 rounded-full bg-rose-400 animate-pulse" />
                    Tasa de Merma: {kpis.merma_tasa_pct}% (Meta &lt; {kpis.tasa_meta_pct}%)
                  </span>
                </div>
                <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                  Control de Mermas & Prevención de Pérdidas
                </h1>
                <p className="text-xs text-slate-400 font-medium mt-0.5">
                  Monitoreo de caducidad, roturas en góndola, deshidratación de carnes/frescos y libro de bajas fiscales DNIT
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2.5 pt-1 text-[11px] text-slate-300 flex-wrap">
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono">
                Extra Supermercado (Central)
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-rose-300">
                {alerts.length} alertas FEFO activas
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-emerald-400">
                {records.length} bajas en el período
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5 self-start lg:self-auto flex-wrap">
            <input
              type="date"
              value={fechaDesde}
              onChange={(e) => setFechaDesde(e.target.value)}
              className="px-3 py-2 rounded-xl text-xs font-mono bg-slate-800/80 border border-slate-700/80 text-slate-200"
              aria-label="Fecha desde"
            />
            <input
              type="date"
              value={fechaHasta}
              onChange={(e) => setFechaHasta(e.target.value)}
              className="px-3 py-2 rounded-xl text-xs font-mono bg-slate-800/80 border border-slate-700/80 text-slate-200"
              aria-label="Fecha hasta"
            />
            <button
              onClick={loadShrinkageData}
              disabled={loading}
              className="px-4 py-2.5 rounded-xl text-xs font-bold text-slate-300 hover:text-white bg-slate-800/80 hover:bg-slate-700 border border-slate-700/80 transition flex items-center gap-2 shadow-sm"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin text-rose-400" : ""}`} />
              Recalcular
            </button>
            <button
              onClick={() => openRegisterModal()}
              className="px-4 py-2.5 rounded-xl text-xs font-extrabold text-white bg-rose-600 hover:bg-rose-500 border border-rose-400/30 transition flex items-center gap-2 shadow-lg shadow-rose-900/30"
            >
              <Plus className="w-4 h-4" />
              Registrar Merma
            </button>
          </div>
        </div>

        {/* BARRA DE KPIS REALES */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mt-6 pt-6 border-t border-slate-800/80">
          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Merma Acumulada</span>
              <DollarSign className="w-4 h-4 text-rose-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-rose-400">
              {formatPYG(kpis.merma_total_gs)}
            </p>
            <p className="text-[11px] text-slate-400">Sobre {formatPYG(kpis.total_ventas_gs)} en ventas</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Tasa de Merma</span>
              <Percent className="w-4 h-4 text-amber-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-amber-400">
              {kpis.merma_tasa_pct}%
            </p>
            <p className={`text-[11px] font-semibold ${kpis.merma_tasa_pct <= kpis.tasa_meta_pct ? "text-emerald-400" : "text-rose-400"}`}>
              {kpis.merma_tasa_pct <= kpis.tasa_meta_pct ? `✓ Tolerable (<${kpis.tasa_meta_pct}%)` : `⚠ Sobre meta (${kpis.tasa_meta_pct}%)`}
            </p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Causa Principal</span>
              <AlertCircle className="w-4 h-4 text-purple-400" />
            </div>
            <p className="text-lg font-black tracking-tight text-purple-300 truncate" title={kpis.causa_principal}>
              {kpis.causa_principal} <span className="text-xs font-mono text-slate-400">({kpis.causa_principal_pct}%)</span>
            </p>
            <p className="text-[11px] text-slate-400">{kpis.total_bajas} bajas en Kardex</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Ahorro Prevención</span>
              <Shield className="w-4 h-4 text-emerald-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-emerald-400">
              {formatPYG(kpis.ahorro_prevencion_gs)}
            </p>
            <p className="text-[11px] text-slate-400">Inventario costo: {formatPYG(kpis.total_inventario_costo_gs)}</p>
          </div>
        </div>
      </div>

      {/* PESTAÑAS */}
      <div className="bg-slate-100 dark:bg-slate-800/80 backdrop-blur-md p-1.5 rounded-2xl border border-slate-200 dark:border-slate-700/80 flex flex-wrap gap-1.5 shadow-sm">
        {[
          { id: "dashboard", label: "Desglose por Causa & Sección", icon: BarChart3 },
          { id: "alertas", label: "Alertas de Vencimiento FEFO", icon: AlertTriangle, count: alerts.length },
          { id: "recomendaciones", label: "Acciones & Prevención IA", icon: Target, count: recommendations.length },
          { id: "libro_bajas", label: "Libro de Bajas Fiscal (DNIT)", icon: FileText, count: records.length },
        ].map((t) => {
          const Icon = t.icon
          const active = tab === t.id
          return (
            <button
              key={t.id}
              onClick={() => setTab(t.id as any)}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold whitespace-nowrap transition-all ${
                active
                  ? "bg-white dark:bg-slate-900 text-rose-600 dark:text-rose-400 shadow-sm ring-1 ring-slate-200 dark:ring-slate-700 font-extrabold"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-white/50 dark:hover:bg-slate-800"
              }`}
            >
              <Icon className="w-4 h-4" />
              <span>{t.label}</span>
              {t.count !== undefined && (
                <span className={`px-1.5 py-0.5 rounded-full text-[10px] font-extrabold ${
                  active ? "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300" : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300"
                }`}>
                  {t.count}
                </span>
              )}
            </button>
          )
        })}
      </div>

      {/* TAB 1: DASHBOARD DE CAUSAS */}
      {tab === "dashboard" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl p-5 space-y-4 shadow-sm">
            <h3 className="font-extrabold text-sm text-slate-900 dark:text-white uppercase flex items-center justify-between">
              <span>Desglose por Causa Declarada</span>
              <span className="text-[10px] text-slate-400 font-mono">Total: {formatPYG(kpis.merma_total_gs)}</span>
            </h3>

            <div className="space-y-3">
              {[
                { causa: "Caducidad / Vencimiento de Lote", pct: descomp.caducidad_vencimiento.pct, monto: descomp.caducidad_vencimiento.monto, color: "bg-rose-500" },
                { causa: "Rotura / Daño de Manipulación", pct: descomp.rotura_manipulacion.pct, monto: descomp.rotura_manipulacion.monto, color: "bg-amber-500" },
                { causa: "Deshidratación / Pérdida en Frío", pct: descomp.deshidratacion_frio.pct, monto: descomp.deshidratacion_frio.monto, color: "bg-blue-500" },
                { causa: "Diferencia Física / Pérdida Desconocida", pct: descomp.perdida_desconocida.pct, monto: descomp.perdida_desconocida.monto, color: "bg-purple-500" },
              ].map((c) => (
                <div key={c.causa} className="space-y-1.5 text-xs">
                  <div className="flex justify-between font-bold">
                    <span className="text-slate-700 dark:text-slate-300">{c.causa}</span>
                    <span className="font-mono text-slate-900 dark:text-white">{formatPYG(c.monto)} ({c.pct}%)</span>
                  </div>
                  <div className="w-full bg-slate-100 dark:bg-slate-800 rounded-full h-2 overflow-hidden">
                    <div className={`${c.color} h-2 rounded-full`} style={{ width: `${Math.min(100, c.pct)}%` }} />
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl p-5 space-y-4 shadow-sm">
            <h3 className="font-extrabold text-sm text-slate-900 dark:text-white uppercase flex items-center justify-between">
              <span>Merma por Sección / Góndola</span>
              <span className="text-[10px] text-slate-400 font-mono">Tasa Media: {kpis.merma_tasa_pct}%</span>
            </h3>

            <div className="space-y-2.5">
              {categoriesCrit.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-400 bg-slate-50 dark:bg-slate-800/40 rounded-2xl border border-dashed border-slate-200 dark:border-slate-800">
                  Sin mermas registradas en el período seleccionado
                </div>
              ) : (
                categoriesCrit.map((d: any) => (
                  <div key={d.category} className="p-3 bg-slate-50 dark:bg-slate-800/60 rounded-2xl flex items-center justify-between text-xs">
                    <div>
                      <p className="font-extrabold text-slate-900 dark:text-white">{d.category}</p>
                      <span className="text-[10px] text-slate-400">
                        Pérdida real: {formatPYG(d.monto_merma_gs)} · {d.cantidad_bajas || 0} bajas
                      </span>
                    </div>
                    <div className="text-right">
                      <span className="font-mono font-bold text-slate-900 dark:text-white">{d.tasa_merma_pct}%</span>
                      <span className={`block text-[10px] font-black uppercase ${
                        d.nivel === "critico" ? "text-rose-500" : d.nivel === "alto" ? "text-amber-500" : "text-emerald-500"
                      }`}>
                        {d.nivel === "critico" ? "Atención" : d.nivel === "alto" ? "Revisar" : "Normal"}
                      </span>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: ALERTAS FEFO REALES */}
      {tab === "alertas" && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl overflow-hidden shadow-sm">
          <div className="p-4 bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
            <h3 className="font-black text-xs text-slate-700 dark:text-slate-300 uppercase">
              Lotes con Vencimiento Crítico (Próximos 7 días) & Alertas Activas
            </h3>
            <span className="text-xs text-slate-400 font-mono">{alerts.length} alertas activas</span>
          </div>

          {alerts.length === 0 ? (
            <div className="p-10 text-center text-xs text-slate-400">
              No hay alertas FEFO pendientes ni lotes críticos próximos a vencer.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs min-w-[780px]">
                <thead className="bg-slate-50 dark:bg-slate-800/60 text-slate-400 font-bold uppercase text-[10px] border-b border-slate-200 dark:border-slate-800">
                  <tr>
                    <th className="p-4">Producto & SKU</th>
                    <th className="p-4">Lote</th>
                    <th className="p-4">Fecha Vto.</th>
                    <th className="p-4 text-right">Stock Lote</th>
                    <th className="p-4 text-right">Costo Unitario</th>
                    <th className="p-4 text-right">Valor en Riesgo</th>
                    <th className="p-4 text-center">Acción Sugerida</th>
                    <th className="p-4 text-right">Gestión</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-medium">
                  {alerts.map((item) => (
                    <tr key={item.id} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition">
                      <td className="p-4">
                        <p className="font-extrabold text-slate-900 dark:text-white">{item.product_nombre}</p>
                        <span className="text-[10px] font-mono text-slate-400">SKU: {item.sku || "—"}</span>
                      </td>
                      <td className="p-4 font-mono text-slate-600 dark:text-slate-300 font-bold">{item.lote}</td>
                      <td className="p-4 font-mono text-rose-500 font-bold">
                        {item.fecha_vencimiento} ({item.dias_restantes} d)
                      </td>
                      <td className="p-4 text-right font-mono font-black text-slate-900 dark:text-white">{item.stock_gondola} un</td>
                      <td className="p-4 text-right font-mono text-slate-600 dark:text-slate-300">{formatPYG(item.costo_unitario)}</td>
                      <td className="p-4 text-right font-mono font-bold text-rose-500">{formatPYG(item.valor_riesgo_gs)}</td>
                      <td className="p-4 text-center">
                        <span className="px-3 py-1 rounded-xl text-[10px] font-black bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20 uppercase">
                          {item.accion_sugerida}
                        </span>
                      </td>
                      <td className="p-4 text-right">
                        <div className="inline-flex items-center gap-2">
                          {item.product_id && (
                            <button
                              onClick={() => openRegisterModal(item)}
                              className="px-2.5 py-1.5 rounded-lg text-[11px] font-bold bg-rose-500/10 text-rose-600 dark:text-rose-400 hover:bg-rose-500/20 transition"
                              title="Registrar baja de stock"
                            >
                              Dar de Baja
                            </button>
                          )}
                          <button
                            onClick={() => handleResolveAlert(item.id)}
                            disabled={resolvingId === item.id}
                            className="px-2.5 py-1.5 rounded-lg text-[11px] font-bold bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/20 transition inline-flex items-center gap-1 disabled:opacity-50"
                          >
                            {resolvingId === item.id ? (
                              <Loader2 className="w-3 h-3 animate-spin" />
                            ) : (
                              <CheckCircle2 className="w-3.5 h-3.5" />
                            )}
                            Resolver
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: RECOMENDACIONES */}
      {tab === "recomendaciones" && (
        recommendations.length === 0 ? (
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl p-10 text-center text-xs text-slate-400">
            No hay recomendaciones pendientes registradas en la base de datos.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {recommendations.map((rec) => (
              <div key={rec.id} className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl p-5 space-y-3 shadow-sm flex flex-col justify-between">
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-emerald-600">
                      <Sparkles className="w-5 h-5" />
                      <h4 className="font-extrabold text-sm text-slate-900 dark:text-white uppercase">{rec.titulo}</h4>
                    </div>
                    <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                      rec.is_applied ? "bg-emerald-500/10 text-emerald-600" : "bg-amber-500/10 text-amber-600"
                    }`}>
                      {rec.estado}
                    </span>
                  </div>
                  <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">{rec.descripcion}</p>
                </div>
                <div className="flex items-center justify-between gap-3 pt-2">
                  <div className="p-2.5 bg-emerald-500/10 rounded-xl border border-emerald-500/20 text-xs text-emerald-700 dark:text-emerald-300 font-bold">
                    Impacto: ~{formatPYG(rec.impacto_estimado_gs)} / mes
                  </div>
                  {!rec.is_applied && (
                    <button
                      onClick={() => handleApplyRecommendation(rec.id)}
                      disabled={applyingId === rec.id}
                      className="px-3 py-2 rounded-xl text-xs font-bold bg-emerald-600 hover:bg-emerald-500 text-white transition disabled:opacity-50"
                    >
                      {applyingId === rec.id ? "Aplicando..." : "Aplicar"}
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )
      )}

      {/* TAB 4: LIBRO DE BAJAS REAL */}
      {tab === "libro_bajas" && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl overflow-hidden shadow-sm">
          <div className="p-4 bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between flex-wrap gap-3">
            <div>
              <h3 className="font-black text-xs text-slate-700 dark:text-slate-300 uppercase">
                Acta de Bajas y Mercaderías Inutilizadas (Art. 33 Ley 6380/19)
              </h3>
              <p className="text-[11px] text-slate-400 mt-0.5">
                Registros reales de merma descontados de stock y asentados en Kardex
              </p>
            </div>
            <button
              onClick={() => openRegisterModal()}
              className="px-4 py-2 rounded-xl text-xs font-bold text-white bg-rose-600 hover:bg-rose-500 shadow-sm flex items-center gap-2"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Nueva Baja</span>
            </button>
          </div>

          {records.length === 0 ? (
            <div className="p-10 text-center text-xs text-slate-400">
              No hay bajas registradas en el período ({fechaDesde} al {fechaHasta}).
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs min-w-[780px]">
                <thead className="bg-slate-50 dark:bg-slate-800/60 text-slate-400 font-bold uppercase text-[10px] border-b border-slate-200 dark:border-slate-800">
                  <tr>
                    <th className="p-4">Nº Acta</th>
                    <th className="p-4">Fecha</th>
                    <th className="p-4">Producto & SKU</th>
                    <th className="p-4">Motivo / Sector</th>
                    <th className="p-4">Depósito</th>
                    <th className="p-4 text-right">Cant.</th>
                    <th className="p-4 text-right">Costo Total</th>
                    <th className="p-4 text-center">Estado</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-medium">
                  {records.map((acta) => (
                    <tr key={`${acta.id}-${acta.product_id}`} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition">
                      <td className="p-4 font-mono font-bold text-slate-900 dark:text-white">{acta.numero_acta}</td>
                      <td className="p-4 text-slate-500 font-mono whitespace-nowrap">{acta.fecha}</td>
                      <td className="p-4">
                        <p className="font-bold text-slate-900 dark:text-white">{acta.product_nombre}</p>
                        <span className="text-[10px] font-mono text-slate-400">{acta.sku || "—"} · {acta.categoria}</span>
                      </td>
                      <td className="p-4">
                        <p className="text-slate-700 dark:text-slate-300 font-semibold">{acta.motivo_label}</p>
                        {acta.observaciones && (
                          <span className="text-[10px] text-slate-400">{acta.observaciones}</span>
                        )}
                      </td>
                      <td className="p-4 text-slate-600 dark:text-slate-300">{acta.deposito}</td>
                      <td className="p-4 text-right font-mono font-bold text-slate-900 dark:text-white">{acta.cantidad}</td>
                      <td className="p-4 text-right font-mono font-bold text-rose-600 dark:text-rose-400 whitespace-nowrap">
                        {formatPYG(acta.costo_total)}
                      </td>
                      <td className="p-4 text-center">
                        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-emerald-500/10 text-emerald-600 border border-emerald-500/20 uppercase">
                          {acta.estado}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* MODAL CANÓNICO DE REGISTRO DE MERMA */}
      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
          <form
            onSubmit={handleRegisterShrinkage}
            className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 w-full max-w-lg max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl"
          >
            {/* Cabecera fija */}
            <div className="shrink-0 px-5 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="w-9 h-9 rounded-xl bg-rose-500/10 text-rose-500 flex items-center justify-center">
                  <PackageMinus className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-extrabold text-sm text-slate-900 dark:text-white">Registrar Merma de Stock</h3>
                  <p className="text-[11px] text-slate-400">Descuenta stock real y asienta movimiento en Kardex</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowModal(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Cuerpo scrolleable */}
            <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
              <div>
                <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Depósito / Sucursal *</label>
                <select
                  value={warehouseId}
                  onChange={(e) => setWarehouseId(e.target.value)}
                  required
                  className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                >
                  <option value="">Seleccionar depósito...</option>
                  {warehouses.map((w) => (
                    <option key={w.id} value={w.id}>{w.nombre}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Producto *</label>
                {selectedProduct ? (
                  <div className="p-3 rounded-xl bg-rose-500/5 border border-rose-500/20 flex items-center justify-between gap-2">
                    <div>
                      <p className="font-extrabold text-slate-900 dark:text-white">{selectedProduct.nombre}</p>
                      <span className="text-[10px] font-mono text-slate-500">
                        SKU: {selectedProduct.sku || "—"} · Costo prom: {formatPYG(selectedProduct.costo_promedio || selectedProduct.ultimo_costo || 0)}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => { setSelectedProduct(null); setLotId(null) }}
                      className="text-[11px] font-bold text-rose-600 hover:underline"
                    >
                      Cambiar
                    </button>
                  </div>
                ) : (
                  <div className="space-y-1.5">
                    <div className="relative">
                      <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        value={productSearch}
                        onChange={(e) => setProductSearch(e.target.value)}
                        placeholder="Buscar por nombre, SKU o código de barras..."
                        className="w-full pl-8 pr-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                      />
                    </div>
                    {searchingProducts && <p className="text-[11px] text-slate-400">Buscando...</p>}
                    {productOptions.length > 0 && (
                      <div className="max-h-40 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-700 divide-y divide-slate-100 dark:divide-slate-800">
                        {productOptions.map((p) => (
                          <button
                            key={p.id}
                            type="button"
                            onClick={() => { setSelectedProduct(p); setProductOptions([]) }}
                            className="w-full text-left px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-center justify-between"
                          >
                            <span className="font-bold text-slate-800 dark:text-slate-200">{p.nombre}</span>
                            <span className="font-mono text-[10px] text-slate-400">{p.sku}</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Cantidad *</label>
                  <input
                    type="number"
                    step="0.001"
                    min="0.001"
                    value={cantidad}
                    onChange={(e) => setCantidad(e.target.value)}
                    required
                    className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 font-mono text-slate-900 dark:text-white"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Motivo *</label>
                  <select
                    value={motivo}
                    onChange={(e) => setMotivo(e.target.value as MotivoMerma)}
                    className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                  >
                    {MOTIVOS_MERMA.map((m) => (
                      <option key={m.value} value={m.value}>{m.label}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Sector / Góndola</label>
                <input
                  type="text"
                  value={sector}
                  onChange={(e) => setSector(e.target.value)}
                  placeholder="Ej. Carnicería, Lácteos, Panadería, Depósito..."
                  className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                />
              </div>

              <div>
                <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Observación</label>
                <textarea
                  rows={2}
                  value={observaciones}
                  onChange={(e) => setObservaciones(e.target.value)}
                  placeholder="Detalle de la baja o número de lote..."
                  className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                />
              </div>
            </div>

            {/* Pie fijo */}
            <div className="shrink-0 px-5 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex items-center justify-end gap-2.5">
              <button
                type="button"
                onClick={() => setShowModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-200/70 dark:hover:bg-slate-800"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="px-4 py-2 rounded-xl text-xs font-extrabold text-white bg-rose-600 hover:bg-rose-500 disabled:opacity-50 inline-flex items-center gap-2"
              >
                {submitting && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                Confirmar Baja
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
