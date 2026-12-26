import { useState, useEffect, useMemo, useCallback } from "react"
import { createPortal } from "react-dom"
import { useNavigate } from "react-router-dom"
import {
  TrendingUp, TrendingDown, DollarSign, ShoppingCart, Package, Users,
  AlertTriangle, ArrowUpRight, ArrowDownRight, Clock, ChevronRight,
  Sparkles, RefreshCw, BarChart3, PieChart as PieChartIcon, ShieldAlert,
  Truck, CheckCircle2, Building2, Flame, Layers, Box, Scale, Calendar,
  ArrowRight, Activity, Wallet, Cpu, Bell, CheckCircle, ArrowUpDown,
  Zap, FileText, Download, ExternalLink, HelpCircle, Heart,
  X, Search, ArrowLeft, Loader2, Eye, Edit2, Check
} from "lucide-react"
import {
  ResponsiveContainer, AreaChart, Area, BarChart, Bar, ComposedChart, Line,
  PieChart, Pie, Cell, XAxis, YAxis, Tooltip, CartesianGrid, Legend
} from "recharts"
import { api, type Sale, type PurchaseOrder, type SupplierInvoice, type ProductSection, type Category, type Product360Response } from "../api"
import { useAuth } from "../context/AuthContext"
import { useToast } from "../context/ToastContext"
import { formatPYG, formatDate, formatCurrency, getTodayAsuncion } from "../utils/format"
import Product360Modal from "./products/Product360Modal"

type TimeRange = "hoy" | "ayer" | "7d" | "30d" | "mes" | "custom"

function shiftAsuncionDate(isoDate: string, deltaDays: number): string {
  const [y, m, d] = isoDate.split("-").map(Number)
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays))
  return dt.toISOString().slice(0, 10)
}

function computeDateRange(range: TimeRange, customFrom?: string, customTo?: string) {
  const todayStr = getTodayAsuncion()
  const dayOfMonth = Number(todayStr.slice(8, 10)) || 1

  if (range === "custom" && customFrom && customTo) {
    const [fy, fm, fd] = customFrom.split("-").map(Number)
    const [ty, tm, td] = customTo.split("-").map(Number)
    const fromUtc = Date.UTC(fy, fm - 1, fd)
    const toUtc = Date.UTC(ty, tm - 1, td)
    const dias = Math.max(1, Math.round((toUtc - fromUtc) / 86400000) + 1)
    return {
      fecha_desde: customFrom,
      fecha_hasta: customTo,
      label: customFrom === customTo ? customFrom : `${customFrom} a ${customTo}`,
      dias,
      agrupar: dias === 1 ? "hora" : "dia",
    }
  }

  if (range === "hoy") {
    return { fecha_desde: todayStr, fecha_hasta: todayStr, label: "Hoy", dias: 1, agrupar: "hora" }
  }
  if (range === "ayer") {
    const yesterdayStr = shiftAsuncionDate(todayStr, -1)
    return { fecha_desde: yesterdayStr, fecha_hasta: yesterdayStr, label: "Ayer", dias: 1, agrupar: "hora" }
  }
  if (range === "7d") {
    return { fecha_desde: shiftAsuncionDate(todayStr, -6), fecha_hasta: todayStr, label: "Últimos 7 Días", dias: 7, agrupar: "dia" }
  }
  if (range === "mes") {
    const firstOfMonth = `${todayStr.slice(0, 8)}01`
    return {
      fecha_desde: firstOfMonth,
      fecha_hasta: todayStr,
      label: "Este Mes",
      dias: dayOfMonth,
      agrupar: dayOfMonth === 1 ? "hora" : "dia",
    }
  }
  return { fecha_desde: shiftAsuncionDate(todayStr, -29), fecha_hasta: todayStr, label: "Últimos 30 Días", dias: 30, agrupar: "dia" }
}

export default function Dashboard() {
  const { user } = useAuth()
  const toast = useToast()
  const navigate = useNavigate()

  const [timeRange, setTimeRange] = useState<TimeRange>("mes")
  const [customFrom, setCustomFrom] = useState<string>("")
  const [customTo, setCustomTo] = useState<string>("")
  const [showCustomPicker, setShowCustomPicker] = useState(false)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)

  const [companyInfo, setCompanyInfo] = useState<any>(null)
  const [salesSummary, setSalesSummary] = useState<any>(null)
  const [salesByCat, setSalesByCat] = useState<any[]>([])
  const [salesByProd, setSalesByProd] = useState<any[]>([])
  const [salesPeriodData, setSalesPeriodData] = useState<any[]>([])
  const [chartComparisonData, setChartComparisonData] = useState<any[]>([])
  const [replenishmentData, setReplenishmentData] = useState<any>(null)
  const [financialDash, setFinancialDash] = useState<any>(null)
  const [recentOrders, setRecentOrders] = useState<PurchaseOrder[]>([])
  const [lowStockItems, setLowStockItems] = useState<any[]>([])
  const [agingData, setAgingData] = useState<any>(null)
  const [periodLoading, setPeriodLoading] = useState(false)

  // Tarjetas de inteligencia real, con motor propio ya existente en el
  // backend (demand_forecast / customer360) -- antes el "AI Executive
  // Briefing" mostraba texto fijo (+12.4%, 18.5 dias, +40%) sin ningun
  // calculo detras. Ahora son datos reales o la tarjeta no se muestra.
  const [anomalies, setAnomalies] = useState<any[]>([])
  const [churnDashboard, setChurnDashboard] = useState<any>(null)
  const [purchaseSuggestions, setPurchaseSuggestions] = useState<any[]>([])
  const [donationsStats, setDonationsStats] = useState<any>(null)

  // Drill-down Mix de Ventas (Sección -> Categoría/Línea -> Productos)
  const [mixModalOpen, setMixModalOpen] = useState(false)
  const [mixModalLevel, setMixModalLevel] = useState<"categories" | "products">("categories")
  const [mixLoading, setMixLoading] = useState(false)
  const [mixSearch, setMixSearch] = useState("")
  const [selectedSection, setSelectedSection] = useState<{ section_id: string; seccion: string } | null>(null)
  const [sectionCategoriesData, setSectionCategoriesData] = useState<any>(null)
  const [selectedCategory, setSelectedCategory] = useState<{ categoria_id: string; categoria: string } | null>(null)
  const [categoryProductsData, setCategoryProductsData] = useState<any>(null)
  const [mixSections, setMixSections] = useState<ProductSection[]>([])
  const [mixCategories, setMixCategories] = useState<Category[]>([])
  const [editingCatId, setEditingCatId] = useState<string | null>(null)
  const [editingCatSectionId, setEditingCatSectionId] = useState<string>("")
  const [savingCatSection, setSavingCatSection] = useState(false)
  const [editingProdId, setEditingProdId] = useState<string | null>(null)
  const [editProdSectionId, setEditProdSectionId] = useState<string>("")
  const [editProdCategoryId, setEditProdCategoryId] = useState<string>("")
  const [savingProdCat, setSavingProdCat] = useState(false)
  const [selectedProduct360Id, setSelectedProduct360Id] = useState<string | null>(null)
  const [product360Data, setProduct360Data] = useState<Product360Response | null>(null)
  const [loading360, setLoading360] = useState(false)

  // Cache en memoria para transiciones instantáneas (0ms)
  const cacheRef = useMemo(() => new Map<string, { summary: any; byCat: any[]; byProd: any[]; period: any[]; comparison: any[] }>(), [])

  // 1. Carga rápida exclusiva de Ventas según período (80-150ms)
  const loadSalesData = useCallback(async (currentRange: TimeRange, showSpinner = false, cf?: string, ct?: string) => {
    const cacheKey = currentRange === "custom" ? `custom:${cf}:${ct}` : currentRange
    // Si ya existe en caché, aplicar inmediatamente para latencia 0
    const cached = cacheRef.get(cacheKey)
    if (cached) {
      setSalesSummary(cached.summary)
      setSalesByCat(cached.byCat)
      setSalesByProd(cached.byProd)
      setSalesPeriodData(cached.period)
      setChartComparisonData(cached.comparison || [])
    }

    if (showSpinner || !cached) setPeriodLoading(true)
    const { fecha_desde, fecha_hasta, agrupar } = computeDateRange(currentRange, cf, ct)

    try {
      const [summaryRes, byCatRes, byProdRes, periodRes, comparisonRes] = await Promise.allSettled([
        api.reports.salesSummary({ fecha_desde, fecha_hasta }),
        api.reports.salesBySection({ fecha_desde, fecha_hasta }),
        api.reports.salesByProduct({ fecha_desde, fecha_hasta, limit: 6 }),
        api.reports.salesByPeriod({ fecha_desde, fecha_hasta, agrupar_por: agrupar }),
        api.reports.salesChartComparison({ fecha_desde, fecha_hasta, agrupar_por: agrupar }),
      ])

      const newSummary = summaryRes.status === "fulfilled" ? summaryRes.value : cached?.summary || null
      const newByCat = byCatRes.status === "fulfilled" ? byCatRes.value || [] : cached?.byCat || []
      const newByProd = byProdRes.status === "fulfilled" ? byProdRes.value || [] : cached?.byProd || []
      const newPeriod = periodRes.status === "fulfilled" ? periodRes.value || [] : cached?.period || []
      const newComparison = comparisonRes.status === "fulfilled" ? comparisonRes.value?.series || [] : cached?.comparison || []

      setSalesSummary(newSummary)
      setSalesByCat(newByCat)
      setSalesByProd(newByProd)
      setSalesPeriodData(newPeriod)
      setChartComparisonData(newComparison)

      // Guardar en caché
      cacheRef.set(cacheKey, { summary: newSummary, byCat: newByCat, byProd: newByProd, period: newPeriod, comparison: newComparison })
    } catch (e: any) {
      console.error("Error al cargar ventas dashboard:", e)
    } finally {
      setPeriodLoading(false)
      setLoading(false)
      setRefreshing(false)
    }
  }, [cacheRef, toast])

  // 2. Carga única de estado operativo general (no bloquea los períodos)
  const loadStaticData = useCallback(async () => {
    try {
      const [replenishRes, finRes, ordersRes, lowStockRes, agingRes, companyRes, anomaliesRes, churnRes, suggestRes, donationsRes] = await Promise.allSettled([
        api.purchases.smartReplenishmentPreview({ dias_cobertura: 30, limit: 100 }),
        api.financial.dashboard(),
        api.purchases.listPOs(),
        api.stock.lowStock(),
        api.accountsReceivable.aging(),
        api.companies.list(),
        api.demandForecast.listAnomalies((user as any)?.company_id || "00000000-0000-0000-0000-000000000010", undefined, undefined),
        api.customer360.getDashboard((user as any)?.company_id || "00000000-0000-0000-0000-000000000010"),
        api.demandForecast.listPurchaseSuggestions((user as any)?.company_id || "00000000-0000-0000-0000-000000000010", "pendiente", 5),
        api.donaciones.getStats(),
      ])

      if (replenishRes.status === "fulfilled") setReplenishmentData(replenishRes.value)
      if (finRes.status === "fulfilled") setFinancialDash(finRes.value)
      if (ordersRes.status === "fulfilled") setRecentOrders(ordersRes.value || [])
      if (lowStockRes.status === "fulfilled") setLowStockItems(lowStockRes.value || [])
      if (agingRes.status === "fulfilled") setAgingData(agingRes.value)
      if (companyRes.status === "fulfilled") setCompanyInfo((companyRes.value || [])[0] || null)
      if (anomaliesRes.status === "fulfilled") setAnomalies((anomaliesRes.value || []).filter((a: any) => !a.reviewed).slice(0, 3))
      if (churnRes.status === "fulfilled") setChurnDashboard(churnRes.value)
      if (suggestRes.status === "fulfilled") setPurchaseSuggestions(suggestRes.value || [])
      if (donationsRes.status === "fulfilled") setDonationsStats(donationsRes.value)
    } catch {}
  }, [user])

  useEffect(() => {
    loadSalesData(timeRange)
    loadStaticData()
  }, [])

  const handlePeriodChange = (newRange: TimeRange) => {
    setTimeRange(newRange)
    setShowCustomPicker(newRange === "custom")
    // Limpiar datos del período anterior para que no se vea stale mientras carga
    setChartComparisonData([])
    setSalesPeriodData([])
    if (newRange !== "custom") loadSalesData(newRange, true)
  }

  const applyCustomRange = () => {
    if (!customFrom || !customTo) {
      toast.warning("Rango incompleto", "Elija una fecha de inicio y una de fin.")
      return
    }
    setTimeRange("custom")
    setChartComparisonData([])
    setSalesPeriodData([])
    loadSalesData("custom", true, customFrom, customTo)
  }

  const handleManualRefresh = () => {
    setRefreshing(true)
    cacheRef.clear()
    loadSalesData(timeRange, true, customFrom, customTo)
    loadStaticData()
  }

  // ---------------------------------------------------------------------------
  // MÉTRICAS PROCESADAS & KPIS HERO (DATOS REALES NEMUHA SINCRONIZADOS)
  // ---------------------------------------------------------------------------
  const totalVentasMonto = useMemo(() => {
    if (salesSummary?.monto_total !== undefined) return Number(salesSummary.monto_total)
    if (salesSummary?.total_monto !== undefined) return Number(salesSummary.total_monto)
    return 0
  }, [salesSummary])

  const totalTickets = useMemo(() => {
    if (salesSummary?.total_ventas !== undefined) return Number(salesSummary.total_ventas)
    return 0
  }, [salesSummary])

  const ticketPromedio = useMemo(() => {
    if (salesSummary?.ticket_promedio !== undefined && Number(salesSummary.ticket_promedio) > 0) {
      return Math.round(Number(salesSummary.ticket_promedio))
    }
    if (totalTickets > 0) return Math.round(totalVentasMonto / totalTickets)
    return 0
  }, [salesSummary, totalVentasMonto, totalTickets])

  const totalItems = useMemo(() => {
    if (salesSummary?.total_items !== undefined) return Number(salesSummary.total_items)
    return 0
  }, [salesSummary])

  const canastaMedia = useMemo(() => {
    if (totalTickets > 0 && totalItems > 0) {
      return (totalItems / totalTickets).toFixed(1)
    }
    return "0.0"
  }, [totalTickets, totalItems])

  const margenBrutoGs = useMemo(() => {
    if (salesSummary?.margen_bruto_gs !== undefined) return Number(salesSummary.margen_bruto_gs)
    return Math.round(totalVentasMonto * 0.22)
  }, [salesSummary, totalVentasMonto])

  const margenBrutoPct = useMemo(() => {
    if (salesSummary?.margen_bruto_pct !== undefined) return Number(salesSummary.margen_bruto_pct)
    if (totalVentasMonto > 0) return Number(((margenBrutoGs / totalVentasMonto) * 100).toFixed(2))
    return 0
  }, [salesSummary, margenBrutoGs, totalVentasMonto])

  const costoTotalMercaderias = useMemo(() => {
    if (salesSummary?.costo_total !== undefined) return Number(salesSummary.costo_total)
    return Math.max(0, totalVentasMonto - margenBrutoGs)
  }, [salesSummary, totalVentasMonto, margenBrutoGs])

  const saldoBancos = useMemo(() => {
    return Number(financialDash?.cash_flow?.saldo_bancario ?? financialDash?.saldo_bancos ?? 0)
  }, [financialDash])

  const saldoBoveda = useMemo(() => {
    return Number(financialDash?.cash_flow?.disponibilidad_boveda ?? 0)
  }, [financialDash])

  const saldoLiquidezTotal = useMemo(() => {
    if (financialDash?.cash_flow?.disponibilidad_total !== undefined && financialDash?.cash_flow?.disponibilidad_total !== null) {
      return Number(financialDash.cash_flow.disponibilidad_total)
    }
    const suma = saldoBancos + saldoBoveda
    return suma > 0 ? suma : Number(financialDash?.total_disponible || 0)
  }, [financialDash, saldoBancos, saldoBoveda])

  const totalQuiebresIA = Number(replenishmentData?.total_quiebres ?? lowStockItems.length ?? 0)
  const totalBajosIA = Number(replenishmentData?.total_bajos ?? 0)
  const montoOrdenSugeridaIA = Number(replenishmentData?.monto_total_estimado ?? 0)

  // ---------------------------------------------------------------------------
  // DATOS PARA GRÁFICOS RECHARTS (ESTÉTICA DE CLASE MUNDIAL & REACTIVO A PERÍODO)
  // ---------------------------------------------------------------------------
  // Construcción reactiva de la serie de ventas reales y Curva de Rentabilidad Bruta en Gs
  // Serie real de ventas vs semana pasada / meta -- antes "semana_pasada" y
  // "meta" eran monto*0.92 y monto*1.1 (inventado, sin ningun dato real
  // detras). El backend ya tenia un endpoint (chart-comparison) que calcula
  // esto con datos reales (mismo dia de la semana anterior, y el mismo
  // periodo del mes pasado x1.10 como meta) -- nunca se llamaba desde aca.
  const salesTrendData = useMemo(() => {
    if (chartComparisonData && chartComparisonData.length > 0) {
      return chartComparisonData.map((d: any) => {
        const monto = Number(d.actual || 0)
        const ticketsCount = Number(d.tickets || 0)
        return {
          label: d.label || "",
          fecha: d.dia || "",
          actual: monto,
          venta_real: monto,
          meta: Number(d.meta || 0),
          mes_pasado: Number(d.mes_pasado ?? d.semana_pasada ?? 0),
          semana_pasada: Number(d.semana_pasada || 0),
          rentabilidad_real: Number(d.rentabilidad_real || 0),
          rentabilidad_meta: Number(d.rentabilidad_meta || 0),
          margen_pct: Number(d.margen_pct || 0),
          tickets: ticketsCount,
          transacciones: ticketsCount,
          ticket_promedio: ticketsCount > 0 ? Math.round(monto / ticketsCount) : 0,
        }
      })
    }
    // Mientras carga (o si el endpoint de comparacion falla), se muestra al
    // menos la venta real -- sin inventar semana pasada ni meta.
    if (salesPeriodData && salesPeriodData.length > 0) {
      return salesPeriodData.map((d: any) => {
        const monto = Number(d.monto || d.venta_real || d.total || 0)
        const ticketsCount = Number(d.cantidad || d.tickets || d.transacciones || 0)
        return {
          label: d.periodo ? String(d.periodo).slice(-5) : d.label || "",
          fecha: d.periodo || d.fecha || "",
          actual: monto,
          venta_real: monto,
          meta: 0,
          mes_pasado: 0,
          semana_pasada: 0,
          rentabilidad_real: 0,
          rentabilidad_meta: 0,
          margen_pct: 0,
          tickets: ticketsCount,
          transacciones: ticketsCount,
          ticket_promedio: ticketsCount > 0 ? Math.round(monto / ticketsCount) : 0,
        }
      })
    }
    return []
  }, [chartComparisonData, salesPeriodData])

  const ensureMixCatalogs = useCallback(async () => {
    if (mixSections.length > 0 && mixCategories.length > 0) return
    try {
      const [secs, cats] = await Promise.all([api.sections.list(), api.categories.list()])
      setMixSections(secs || [])
      setMixCategories(cats || [])
    } catch {
      // Silencioso; si falla, reintenta en próxima apertura
    }
  }, [mixSections.length, mixCategories.length])

  const openSectionDrilldown = useCallback(async (sectionId: string, sectionName: string) => {
    setSelectedSection({ section_id: sectionId, seccion: sectionName })
    setSelectedCategory(null)
    setCategoryProductsData(null)
    setEditingCatId(null)
    setEditingProdId(null)
    setMixModalLevel("categories")
    setMixSearch("")
    setMixModalOpen(true)
    setMixLoading(true)
    ensureMixCatalogs()
    try {
      const { fecha_desde, fecha_hasta } = computeDateRange(timeRange, customFrom, customTo)
      const res = await api.reports.salesBySectionCategories(sectionId, { fecha_desde, fecha_hasta })
      setSectionCategoriesData(res)
    } catch (e: any) {
      console.error("Error cargando categorías de sección:", e)
      toast.error("Error al cargar categorías", e?.message || "No se pudo consultar el detalle")
    } finally {
      setMixLoading(false)
    }
  }, [timeRange, customFrom, customTo, toast, ensureMixCatalogs])

  const openCategoryDrilldown = useCallback(async (categoryId: string, categoryName: string) => {
    setSelectedCategory({ categoria_id: categoryId, categoria: categoryName })
    setEditingProdId(null)
    setMixModalLevel("products")
    setMixSearch("")
    setMixLoading(true)
    ensureMixCatalogs()
    try {
      const { fecha_desde, fecha_hasta } = computeDateRange(timeRange, customFrom, customTo)
      const res = await api.reports.salesByCategoryProducts(categoryId, { fecha_desde, fecha_hasta })
      setCategoryProductsData(res)
    } catch (e: any) {
      console.error("Error cargando productos de categoría:", e)
      toast.error("Error al cargar productos", e?.message || "No se pudo consultar el detalle")
    } finally {
      setMixLoading(false)
    }
  }, [timeRange, customFrom, customTo, toast, ensureMixCatalogs])

  const openProduct360 = useCallback(async (productId: string) => {
    setSelectedProduct360Id(productId)
    setLoading360(true)
    try {
      const res = await api.products.get360(productId)
      setProduct360Data(res)
    } catch (e: any) {
      toast.error("Error al cargar Ficha 360°", e?.message || "No se pudo obtener el detalle del producto")
      setSelectedProduct360Id(null)
      setProduct360Data(null)
    } finally {
      setLoading360(false)
    }
  }, [toast])

  const handleSaveCategorySection = async (categoryId: string) => {
    setSavingCatSection(true)
    try {
      await api.categories.update(categoryId, { section_id: editingCatSectionId || null } as any)
      toast.success("Sección actualizada", "La categoría fue reasignada correctamente.")
      setEditingCatId(null)
      // Refrescar catálogos, drilldown y mix del dashboard
      const [cats, secs] = await Promise.all([api.categories.list(), api.sections.list()])
      setMixCategories(cats || [])
      setMixSections(secs || [])
      cacheRef.clear()
      loadSalesData(timeRange, false, customFrom, customTo)
      if (selectedSection) {
        const { fecha_desde, fecha_hasta } = computeDateRange(timeRange, customFrom, customTo)
        const res = await api.reports.salesBySectionCategories(selectedSection.section_id, { fecha_desde, fecha_hasta })
        setSectionCategoriesData(res)
      }
    } catch (e: any) {
      toast.error("Error al mover categoría", e?.message || "No se pudo actualizar la sección")
    } finally {
      setSavingCatSection(false)
    }
  }

  const handleSaveProductCategory = async (productId: string) => {
    if (!editProdCategoryId) {
      toast.warning("Seleccioná una categoría", "Elegí la categoría destino para el producto.")
      return
    }
    setSavingProdCat(true)
    try {
      await api.products.update(productId, { categoria_id: editProdCategoryId })
      toast.success("Producto reclasificado", "Se actualizaron la sección y categoría del producto.")
      setEditingProdId(null)
      cacheRef.clear()
      loadSalesData(timeRange, false, customFrom, customTo)
      const { fecha_desde, fecha_hasta } = computeDateRange(timeRange, customFrom, customTo)
      if (selectedCategory) {
        const resProd = await api.reports.salesByCategoryProducts(selectedCategory.categoria_id, { fecha_desde, fecha_hasta })
        setCategoryProductsData(resProd)
      }
      if (selectedSection) {
        const resSec = await api.reports.salesBySectionCategories(selectedSection.section_id, { fecha_desde, fecha_hasta })
        setSectionCategoriesData(resSec)
      }
    } catch (e: any) {
      toast.error("Error al reclasificar producto", e?.message || "No se pudo actualizar el producto")
    } finally {
      setSavingProdCat(false)
    }
  }

  const categoryMixData = useMemo(() => {
    if (!salesByCat || salesByCat.length === 0) return []
    const colors = ["#6366f1", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6", "#06b6d4", "#f97316", "#14b8a6", "#64748b", "#ef4444", "#84cc16", "#0ea5e9"]
    const totalMonto = salesByCat.reduce((acc: number, c: any) => acc + Number(c.monto || c.total || 0), 0) || 1
    return salesByCat.map((c: any, i: number) => {
      const val = Number(c.monto || c.total || 0)
      return {
        section_id: c.section_id || "sin-seccion",
        name: c.seccion || c.categoria || c.name || "Sección",
        value: val,
        percentage: ((val / totalMonto) * 100).toFixed(1),
        color: colors[i % colors.length],
      }
    })
  }, [salesByCat])

  // IA Insight calculado en tiempo real sobre el mix de ventas (100% dinámico y legible en modo claro y oscuro)
  const categoryAIInsight = useMemo(() => {
    if (!categoryMixData || categoryMixData.length === 0) {
      return {
        badge: "Monitoreo",
        text: "Recopilando transacciones POS del período para análisis de comportamiento por sector.",
        color: "text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/60",
        badgeColor: "text-slate-600 dark:text-slate-300 bg-slate-200/60 dark:bg-slate-700/60",
      }
    }
    const top = categoryMixData[0]
    const topPct = parseFloat(top.percentage)

    if (topPct >= 35) {
      return {
        badge: "Alta Concentración",
        text: `El sector '${top.name}' concentra el ${top.percentage}% de las ventas. Recomendación: activar cross-selling en góndolas vecinas para elevar ticket medio.`,
        color: "text-amber-950 dark:text-amber-100 border-amber-300 dark:border-amber-500/30 bg-amber-50 dark:bg-amber-500/10",
        badgeColor: "text-amber-700 dark:text-amber-300 bg-amber-100 dark:bg-amber-500/20",
      }
    }
    if (top.name.toLowerCase().includes("carn") || top.name.toLowerCase().includes("bebid") || top.name.toLowerCase().includes("pares")) {
      return {
        badge: "Tracción Clave",
        text: `'${top.name}' lidera el mix con ${top.percentage}%. Sugerencia: mantener reposición ágil en frío y cabeceras para evitar quiebres en picos de caja.`,
        color: "text-indigo-950 dark:text-indigo-100 border-indigo-200 dark:border-indigo-500/30 bg-indigo-50/80 dark:bg-indigo-500/10",
        badgeColor: "text-indigo-700 dark:text-indigo-300 bg-indigo-100 dark:bg-indigo-500/20",
      }
    }
    return {
      badge: "Mix Equilibrado",
      text: `Distribución balanceada de facturación. '${top.name}' lidera con ${top.percentage}%, manteniendo márgenes estables en el período.`,
      color: "text-emerald-950 dark:text-emerald-100 border-emerald-300 dark:border-emerald-500/30 bg-emerald-50 dark:bg-emerald-500/10",
      badgeColor: "text-emerald-700 dark:text-emerald-300 bg-emerald-100 dark:bg-emerald-500/20",
    }
  }, [categoryMixData])

  // KPIs de resumen ejecutivo del gráfico de ventas y rentabilidad
  const chartSummaryKPIs = useMemo(() => {
    if (!salesTrendData || salesTrendData.length === 0) {
      return {
        totalActual: totalVentasMonto,
        totalMesPasado: 0,
        totalSemanaPasada: 0,
        totalMeta: 0,
        totalMargenReal: margenBrutoGs,
        totalMargenMeta: Math.round(totalVentasMonto * 0.22),
        pctVsMesPasado: 0,
        pctVsSemanaPasada: 0,
        pctMetaAlcanzada: 0,
        margenRealPct: margenBrutoPct,
        totalTickets: Number(salesSummary?.cantidad_ventas || 0),
        ticketPromedio: Number(salesSummary?.ticket_promedio || 0),
      }
    }
    const totActual = salesTrendData.reduce((acc: number, r: any) => acc + Number(r.actual || 0), 0)
    const totMes = salesTrendData.reduce((acc: number, r: any) => acc + Number(r.mes_pasado || 0), 0)
    const totSemana = salesTrendData.reduce((acc: number, r: any) => acc + Number(r.semana_pasada || 0), 0)
    const totMeta = salesTrendData.reduce((acc: number, r: any) => acc + Number(r.meta || 0), 0)
    const totMargenReal = salesTrendData.reduce((acc: number, r: any) => acc + Number(r.rentabilidad_real || 0), 0)
    const totMargenMeta = salesTrendData.reduce((acc: number, r: any) => acc + Number(r.rentabilidad_meta || 0), 0)
    const totTickets = salesTrendData.reduce((acc: number, r: any) => acc + Number(r.tickets || 0), 0)

    const pctVsMes = totMes > 0 ? ((totActual - totMes) / totMes) * 100 : 0
    const pctVsSemana = totSemana > 0 ? ((totActual - totSemana) / totSemana) * 100 : 0
    const pctMeta = totMeta > 0 ? (totActual / totMeta) * 100 : 0
    const avgTicket = totTickets > 0 ? Math.round(totActual / totTickets) : Number(salesSummary?.ticket_promedio || 0)
    const mPct = totActual > 0 ? Number(((totMargenReal / totActual) * 100).toFixed(1)) : margenBrutoPct

    return {
      totalActual: totActual || totalVentasMonto,
      totalMesPasado: totMes,
      totalSemanaPasada: totSemana,
      totalMeta: totMeta,
      totalMargenReal: totMargenReal || margenBrutoGs,
      totalMargenMeta: totMargenMeta || Math.round(totActual * 0.22),
      pctVsMesPasado: Number(pctVsMes.toFixed(1)),
      pctVsSemanaPasada: Number(pctVsSemana.toFixed(1)),
      pctMetaAlcanzada: Number(pctMeta.toFixed(1)),
      margenRealPct: mPct,
      totalTickets: totTickets || Number(salesSummary?.cantidad_ventas || 0),
      ticketPromedio: avgTicket,
    }
  }, [salesTrendData, totalVentasMonto, margenBrutoGs, margenBrutoPct, salesSummary])

  const activeRangeMeta = useMemo(
    () => computeDateRange(timeRange, customFrom, customTo),
    [timeRange, customFrom, customTo]
  )
  const isHourlyChart =
    activeRangeMeta.agrupar === "hora" ||
    Boolean(salesTrendData.length > 0 && String(salesTrendData[0]?.label || "").includes(":"))
  const showExplicitDots = salesTrendData.length > 0 && salesTrendData.length <= 3

  const topMovers = useMemo(() => {
    if (salesByProd && salesByProd.length > 0) {
      return salesByProd.slice(0, 5)
    }
    return []
  }, [salesByProd])

  return (
    <div className="space-y-6 pb-20 max-w-full overflow-hidden">
      {/* ──────────────────────────────────────────────────────────────────────────
          HEADER EJECUTIVO & CONTEXT BAR
      ────────────────────────────────────────────────────────────────────────── */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 bg-white dark:bg-slate-800/90 p-4 sm:p-6 rounded-2xl border border-slate-200 dark:border-slate-700/60 shadow-sm">
        <div className="min-w-0">
          <div className="flex items-center gap-2 mb-1.5 flex-wrap">
            <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 flex items-center gap-1">
              <Sparkles className="w-3 h-3 text-indigo-500 shrink-0" /> Centro de Comando Ejecutivo • Sincronizado
            </span>
            <span className="text-xs text-gray-500 dark:text-gray-400 font-mono">
              {companyInfo?.nombre_fantasia || companyInfo?.razon_social || "Panel de Control"}
            </span>
          </div>
          <h1 className="text-xl sm:text-2xl font-black tracking-tight text-gray-900 dark:text-white flex items-center gap-2.5 sm:gap-3">
            <Cpu className="w-6 h-6 sm:w-7 sm:h-7 text-indigo-600 dark:text-indigo-400 shrink-0" />
            <span>Panel de Control Estratégico</span>
          </h1>
          <p className="text-xs text-gray-500 dark:text-gray-400 mt-1 max-w-3xl">
            Monitoreo en tiempo real de ventas, pedidos, cobranzas, alertas predictivas de stock y tesorería consolidada.
          </p>
        </div>

        <div className="w-full lg:w-auto flex flex-col items-stretch lg:items-end gap-2.5 min-w-0">
          <div className="flex items-stretch sm:items-center gap-2 w-full lg:w-auto min-w-0">
            <div
              role="group"
              aria-label="Selector de período"
              className="flex-1 lg:flex-initial min-w-0 bg-slate-100 dark:bg-slate-700/60 p-1 rounded-xl grid grid-cols-3 sm:flex items-center gap-1 border border-slate-200 dark:border-slate-600 text-xs font-bold"
            >
              {(["hoy", "ayer", "7d", "30d", "mes"] as TimeRange[]).map((r) => (
                <button
                  key={r}
                  type="button"
                  onClick={() => handlePeriodChange(r)}
                  className={`px-2 sm:px-3 py-1.5 rounded-lg transition-all whitespace-nowrap text-center justify-center ${
                    timeRange === r
                      ? "bg-indigo-600 text-white shadow-xs"
                      : "text-slate-600 dark:text-slate-300 hover:bg-white/60 dark:hover:bg-slate-600"
                  }`}
                >
                  {r === "7d" ? "7 Días" : r === "30d" ? "30 Días" : r === "mes" ? "Este Mes" : r === "ayer" ? "Ayer" : "Hoy"}
                </button>
              ))}
              <button
                type="button"
                onClick={() => setShowCustomPicker(v => !v)}
                className={`px-2 sm:px-3 py-1.5 rounded-lg transition-all flex items-center justify-center gap-1 whitespace-nowrap ${
                  timeRange === "custom"
                    ? "bg-indigo-600 text-white shadow-xs"
                    : "text-slate-600 dark:text-slate-300 hover:bg-white/60 dark:hover:bg-slate-600"
                }`}
              >
                <Calendar className="w-3.5 h-3.5 shrink-0" /> Rango
              </button>
            </div>

            <button
              type="button"
              onClick={handleManualRefresh}
              disabled={refreshing}
              aria-label="Actualizar datos en vivo"
              className="px-2.5 py-2.5 rounded-xl bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-200 hover:bg-slate-200 dark:hover:bg-slate-600 transition-colors flex items-center justify-center text-xs font-bold border border-slate-200 dark:border-slate-600 shrink-0"
              title="Actualizar datos en vivo"
            >
              <RefreshCw className={`w-4 h-4 ${refreshing ? "animate-spin text-indigo-600" : ""}`} />
            </button>
          </div>

          {showCustomPicker && (
            <div className="w-full lg:w-auto flex flex-col sm:flex-row sm:items-center gap-2 bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-700 rounded-xl p-2.5">
              <div className="grid grid-cols-1 sm:flex items-center gap-2 w-full sm:w-auto">
                <div className="flex items-center gap-2 w-full sm:w-auto">
                  <span className="text-[11px] font-bold text-slate-500 w-12 sm:hidden shrink-0">Desde</span>
                  <input
                    type="date"
                    aria-label="Fecha desde"
                    value={customFrom}
                    onChange={(e) => setCustomFrom(e.target.value)}
                    className="w-full sm:w-auto min-w-0 bg-white dark:bg-slate-800 border border-slate-300 dark:border-slate-600 rounded-lg px-2.5 py-1.5 text-xs text-slate-900 dark:text-white outline-none"
                  />
                </div>
                <span className="hidden sm:inline text-xs text-slate-400 text-center">a</span>
                <div className="flex items-center gap-2 w-full sm:w-auto">
                  <span className="text-[11px] font-bold text-slate-500 w-12 sm:hidden shrink-0">Hasta</span>
                  <input
                    type="date"
                    aria-label="Fecha hasta"
                    value={customTo}
                    onChange={(e) => setCustomTo(e.target.value)}
                    className="w-full sm:w-auto min-w-0 bg-white dark:bg-slate-800 border border-slate-300 dark:border-slate-600 rounded-lg px-2.5 py-1.5 text-xs text-slate-900 dark:text-white outline-none"
                  />
                </div>
              </div>
              <button
                type="button"
                onClick={applyCustomRange}
                className="w-full sm:w-auto px-3.5 py-2 sm:py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold shrink-0"
              >
                Aplicar
              </button>
            </div>
          )}
        </div>
      </div>

      {/* ──────────────────────────────────────────────────────────────────────────
          AI EXECUTIVE BRIEFING (CENTRO DE INTELIGENCIA PREDICTIVA)
      ────────────────────────────────────────────────────────────────────────── */}
      <div className="p-5 rounded-2xl bg-gradient-to-r from-indigo-900/90 via-slate-900 to-slate-900 text-white border border-indigo-500/30 shadow-lg relative overflow-hidden">
        <div className="absolute right-0 top-0 translate-x-12 -translate-y-8 w-64 h-64 bg-indigo-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 mb-4 border-b border-slate-700/60 pb-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-indigo-600/40 border border-indigo-400/30 text-indigo-300">
              <Sparkles className="w-5 h-5" />
            </div>
            <div>
              <h3 className="font-extrabold text-sm text-white flex items-center gap-2">
                Executive AI Briefing — Diagnóstico Operativo & Oportunidades
              </h3>
              <span className="text-[11px] text-indigo-200/70">
                Modelos de Demanda & Analítica Sincronizada en Tiempo Real
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-bold bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
              <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
              Agentes Inteligentes Operando
            </span>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          {/* Quiebre preventivo -- ya era real (replenishmentData), se mantiene */}
          <div
            onClick={() => navigate("/purchases")}
            className="p-3.5 rounded-xl bg-white/5 border border-white/10 space-y-1 cursor-pointer hover:bg-white/10 hover:border-white/20 transition-colors"
          >
            <div className="text-[10px] uppercase font-bold text-indigo-300 tracking-wider flex items-center justify-between gap-1.5">
              <span className="flex items-center gap-1.5"><ShieldAlert className="w-3.5 h-3.5 text-red-400" /> Quiebre Preventivo</span>
              <ChevronRight className="w-3.5 h-3.5 text-slate-500" />
            </div>
            <p className="text-xs text-slate-200">
              <strong className="text-red-400">{totalQuiebresIA} productos</strong> en quiebre inminente (&lt;3 días stock). Orden sugerida lista para emitir.
            </p>
          </div>

          {/* Anomalias -- motor real de deteccion estadistica (demand_forecast),
              existia en el backend pero nunca se mostraba en ningun lado. */}
          <div
            onClick={() => navigate("/demand-forecast")}
            className="p-3.5 rounded-xl bg-white/5 border border-white/10 space-y-1 cursor-pointer hover:bg-white/10 hover:border-white/20 transition-colors"
          >
            <div className="text-[10px] uppercase font-bold text-indigo-300 tracking-wider flex items-center justify-between gap-1.5">
              <span className="flex items-center gap-1.5"><Activity className="w-3.5 h-3.5 text-amber-400" /> Anomalías Detectadas por IA</span>
              <ChevronRight className="w-3.5 h-3.5 text-slate-500" />
            </div>
            {anomalies.length > 0 ? (
              <p className="text-xs text-slate-200">
                <strong className="text-amber-300">{anomalies.length} sin revisar.</strong> {anomalies[0]?.descripcion || anomalies[0]?.tipo || "Ver detalle en Demanda & Forecast."}
              </p>
            ) : (
              <p className="text-xs text-slate-400">Sin anomalías pendientes de revisión en el período.</p>
            )}
          </div>

          {/* Clientes en riesgo de fuga -- scoring RFM/churn real (customer360),
              con boton directo a las campañas de recuperacion ya existentes. */}
          <div
            onClick={() => navigate("/customer360")}
            className="p-3.5 rounded-xl bg-white/5 border border-white/10 space-y-1 cursor-pointer hover:bg-white/10 hover:border-white/20 transition-colors"
          >
            <div className="text-[10px] uppercase font-bold text-indigo-300 tracking-wider flex items-center justify-between gap-1.5">
              <span className="flex items-center gap-1.5"><Users className="w-3.5 h-3.5 text-red-400" /> Clientes en Riesgo de Fuga</span>
              <ChevronRight className="w-3.5 h-3.5 text-slate-500" />
            </div>
            {churnDashboard ? (
              <p className="text-xs text-slate-200">
                <strong className="text-red-400">{churnDashboard.high_risk_churn ?? 0} clientes</strong> con score de fuga alto.
                {churnDashboard.active_recovery_campaigns > 0 ? ` ${churnDashboard.active_recovery_campaigns} campañas de recuperación activas.` : " Sin campaña de recuperación activa todavía."}
              </p>
            ) : (
              <p className="text-xs text-slate-400">Cargando scoring de clientes...</p>
            )}
          </div>

          {/* Sugerencia de compra IA -- reposicion real ya calculada
              (replenishmentData / demand_forecast), antes solo alimentaba
              un numero en el KPI 5, sin mostrar la recomendacion en si. */}
          <div
            onClick={() => navigate("/purchases")}
            className="p-3.5 rounded-xl bg-white/5 border border-white/10 space-y-1 cursor-pointer hover:bg-white/10 hover:border-white/20 transition-colors"
          >
            <div className="text-[10px] uppercase font-bold text-indigo-300 tracking-wider flex items-center justify-between gap-1.5">
              <span className="flex items-center gap-1.5"><Package className="w-3.5 h-3.5 text-emerald-400" /> Sugerencia de Compra IA</span>
              <ChevronRight className="w-3.5 h-3.5 text-slate-500" />
            </div>
            {purchaseSuggestions.length > 0 ? (
              <p className="text-xs text-slate-200">
                <strong className="text-emerald-400">{purchaseSuggestions[0]?.producto_nombre || purchaseSuggestions[0]?.product_name || "Producto"}</strong>: reponer {Math.round(Number(purchaseSuggestions[0]?.cantidad_sugerida || 0))} unidades según demanda proyectada.
              </p>
            ) : montoOrdenSugeridaIA > 0 ? (
              <p className="text-xs text-slate-200">
                Orden sugerida por <strong className="text-emerald-400">{formatPYG(montoOrdenSugeridaIA)}</strong> lista para revisar en Compras.
              </p>
            ) : (
              <p className="text-xs text-slate-400">Sin sugerencias de compra pendientes.</p>
            )}
          </div>
        </div>
      </div>

      {/* ──────────────────────────────────────────────────────────────────────────
          HERO KPIS DE CLASE MUNDIAL (TIPOGRAFÍA UNIFICADA MONOSPACE EXTRABOLD)
      ────────────────────────────────────────────────────────────────────────── */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        {/* KPI 1: Ventas */}
        <div className="card p-5 bg-white dark:bg-slate-800/90 border-slate-200 dark:border-slate-700/60 border-l-4 border-l-emerald-500 hover:shadow-md hover:-translate-y-0.5 transition-all flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[11px] font-bold uppercase tracking-wider text-gray-500">
                {timeRange === "hoy"
                  ? "Ventas de Hoy"
                  : timeRange === "ayer"
                  ? "Ventas de Ayer"
                  : timeRange === "7d"
                  ? "Ventas Últimos 7 Días"
                  : timeRange === "mes"
                  ? "Ventas Este Mes"
                  : timeRange === "custom"
                  ? activeRangeMeta.dias === 1
                    ? `Ventas (${activeRangeMeta.fecha_desde.split("-").reverse().join("/")})`
                    : "Ventas del Rango"
                  : "Ventas Últimos 30 Días"}
              </span>
              <div className="p-2 rounded-xl bg-emerald-50 dark:bg-emerald-900/30 text-emerald-600 dark:text-emerald-400">
                <DollarSign className="w-4 h-4" />
              </div>
            </div>
            <p className="text-base sm:text-lg font-black font-mono tracking-tight truncate text-gray-900 dark:text-white">
              {formatPYG(totalVentasMonto)}
            </p>
            <div className="mt-2 space-y-0.5 text-[11px] text-gray-500 dark:text-gray-400">
              <div className="flex items-center justify-between gap-2">
                <span>Contado Efectivo</span>
                <span className="font-mono font-bold text-gray-700 dark:text-gray-200">{formatPYG(salesSummary?.ventas_contado_efectivo || 0)}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span>Otros Medios</span>
                <span className="font-mono font-bold text-gray-700 dark:text-gray-200">{formatPYG(salesSummary?.ventas_otros_medios || 0)}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span>Crédito (Extra Club)</span>
                <span className="font-mono font-bold text-amber-600 dark:text-amber-400">{formatPYG(salesSummary?.ventas_credito || 0)}</span>
              </div>
            </div>
            {salesTrendData.length >= 2 && (
              <div className="h-8 -mx-1 mt-1">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={salesTrendData} margin={{ top: 2, right: 0, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="sparkVentas" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor="#10b981" stopOpacity={0.35} />
                        <stop offset="100%" stopColor="#10b981" stopOpacity={0} />
                      </linearGradient>
                    </defs>
                    <Area type="monotone" dataKey="actual" stroke="#10b981" strokeWidth={1.5} fill="url(#sparkVentas)" isAnimationActive={false} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>
          <div className="flex items-center justify-between text-xs text-gray-400 mt-2 pt-2 border-t border-slate-100 dark:border-slate-700/60">
            <span>Tickets: <strong className="text-gray-700 dark:text-gray-200 font-mono">{totalTickets.toLocaleString()}</strong></span>
            {chartSummaryKPIs.totalMesPasado > 0 && (
              <span className={`font-bold font-mono flex items-center gap-0.5 ${chartSummaryKPIs.pctVsMesPasado >= 0 ? "text-emerald-600" : "text-red-600"}`}>
                {chartSummaryKPIs.pctVsMesPasado >= 0 ? <ArrowUpRight className="w-3.5 h-3.5" /> : <ArrowDownRight className="w-3.5 h-3.5" />}
                {chartSummaryKPIs.pctVsMesPasado >= 0 ? "+" : ""}{chartSummaryKPIs.pctVsMesPasado}% vs mes ant.
              </span>
            )}
          </div>
        </div>

        {/* KPI 2: Margen Bruto Comercial (Gs. y %) */}
        <div className="card p-5 bg-white dark:bg-slate-800/90 border-slate-200 dark:border-slate-700/60 border-l-4 border-l-teal-500 hover:shadow-md hover:-translate-y-0.5 transition-all flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[11px] font-bold uppercase tracking-wider text-gray-500">Margen Bruto</span>
              <div className="p-2 rounded-xl bg-teal-50 dark:bg-teal-900/30 text-teal-600 dark:text-teal-400">
                <TrendingUp className="w-4 h-4" />
              </div>
            </div>
            <div className="flex items-baseline justify-between gap-1 flex-wrap">
              <p className="text-base sm:text-lg font-black font-mono tracking-tight truncate text-teal-600 dark:text-teal-400">
                {formatPYG(margenBrutoGs)}
              </p>
              <span className="inline-flex items-center px-2 py-0.5 rounded-lg text-xs font-black font-mono bg-teal-100 text-teal-800 dark:bg-teal-950/60 dark:text-teal-300 border border-teal-200 dark:border-teal-800">
                {margenBrutoPct.toFixed(1)}%
              </span>
            </div>
            <div className="mt-2 space-y-0.5 text-[11px] text-gray-500 dark:text-gray-400">
              <div className="flex items-center justify-between gap-2">
                <span>Facturación</span>
                <span className="font-mono font-bold text-gray-700 dark:text-gray-200">{formatPYG(totalVentasMonto)}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span>Costo Mercadería</span>
                <span className="font-mono font-bold text-gray-700 dark:text-gray-200">{formatPYG(costoTotalMercaderias)}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span>Meta Rentab. (22%)</span>
                <span className="font-mono font-bold text-teal-600 dark:text-teal-400">{formatPYG(Math.round(totalVentasMonto * 0.22))}</span>
              </div>
            </div>
            {salesTrendData.length >= 2 && (
              <div className="h-8 -mx-1 mt-1">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={salesTrendData} margin={{ top: 2, right: 0, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="sparkMargen" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor="#14b8a6" stopOpacity={0.35} />
                        <stop offset="100%" stopColor="#14b8a6" stopOpacity={0} />
                      </linearGradient>
                    </defs>
                    <Area type="monotone" dataKey="rentabilidad_real" stroke="#14b8a6" strokeWidth={1.5} fill="url(#sparkMargen)" isAnimationActive={false} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>
          <div className="flex items-center justify-between text-xs text-gray-400 mt-2 pt-2 border-t border-slate-100 dark:border-slate-700/60">
            <span>Meta: <strong className="text-gray-700 dark:text-gray-200 font-mono">22.0%</strong></span>
            <span className={`font-bold font-mono ${margenBrutoPct >= 22 ? "text-emerald-600" : "text-amber-600 dark:text-amber-400"}`}>
              {margenBrutoPct >= 22 ? `+${(margenBrutoPct - 22).toFixed(1)} pp` : `${(margenBrutoPct - 22).toFixed(1)} pp vs meta`}
            </span>
          </div>
        </div>

        {/* KPI 3: Ticket Promedio */}
        <div className="card p-5 bg-white dark:bg-slate-800/90 border-slate-200 dark:border-slate-700/60 border-l-4 border-l-indigo-500 hover:shadow-md hover:-translate-y-0.5 transition-all flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[11px] font-bold uppercase tracking-wider text-gray-500">Ticket Promedio</span>
              <div className="p-2 rounded-xl bg-indigo-50 dark:bg-indigo-900/30 text-indigo-600 dark:text-indigo-400">
                <ShoppingCart className="w-4 h-4" />
              </div>
            </div>
            <p className="text-base sm:text-lg font-black font-mono tracking-tight truncate text-indigo-600 dark:text-indigo-400">
              {formatPYG(ticketPromedio)}
            </p>
            <div className="mt-2 space-y-0.5 text-[11px] text-gray-500 dark:text-gray-400">
              <div className="flex items-center justify-between gap-2">
                <span>Tickets Emitidos</span>
                <span className="font-mono font-bold text-gray-700 dark:text-gray-200">{totalTickets.toLocaleString()}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span>Unidades Vendidas</span>
                <span className="font-mono font-bold text-gray-700 dark:text-gray-200">{Math.round(totalItems).toLocaleString()} un.</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span>Canasta Media</span>
                <span className="font-mono font-bold text-indigo-600 dark:text-indigo-400">{canastaMedia} un./tkt</span>
              </div>
            </div>
            {salesTrendData.length >= 2 && (
              <div className="h-8 -mx-1 mt-1">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={salesTrendData} margin={{ top: 2, right: 0, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="sparkTicket" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor="#6366f1" stopOpacity={0.35} />
                        <stop offset="100%" stopColor="#6366f1" stopOpacity={0} />
                      </linearGradient>
                    </defs>
                    <Area type="monotone" dataKey="ticket_promedio" stroke="#6366f1" strokeWidth={1.5} fill="url(#sparkTicket)" isAnimationActive={false} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>
          <div className="flex items-center justify-between text-xs text-gray-400 mt-2 pt-2 border-t border-slate-100 dark:border-slate-700/60">
            <span>Prom. día: <strong className="text-gray-700 dark:text-gray-200 font-mono">{formatPYG(chartSummaryKPIs.ticketPromedio)}</strong></span>
            <button
              onClick={() => navigate("/sales")}
              className="text-[11px] font-bold text-indigo-600 hover:underline flex items-center gap-0.5"
            >
              Ver ventas <ArrowRight className="w-3 h-3" />
            </button>
          </div>
        </div>

        {/* KPI 4: Liquidez Total */}
        {(() => {
          const baseLiq = saldoBancos + saldoBoveda
          const pctBancos = baseLiq > 0 ? Math.round((saldoBancos / baseLiq) * 100) : 0
          const pctBoveda = baseLiq > 0 ? 100 - pctBancos : 0
          const totalCxc = Number(agingData?.total_cartera ?? agingData?.total_pendiente ?? 0)
          return (
            <div className="card p-5 bg-white dark:bg-slate-800/90 border-slate-200 dark:border-slate-700/60 border-l-4 border-l-blue-500 hover:shadow-md hover:-translate-y-0.5 transition-all flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-gray-500">Caja & Bancos</span>
                  <div className="p-2 rounded-xl bg-blue-50 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400">
                    <Wallet className="w-4 h-4" />
                  </div>
                </div>
                <p className="text-base sm:text-lg font-black font-mono tracking-tight truncate text-blue-600 dark:text-blue-400">
                  {formatPYG(saldoLiquidezTotal)}
                </p>
                <div className="mt-2 space-y-0.5 text-[11px] text-gray-500 dark:text-gray-400">
                  <div className="flex items-center justify-between gap-2">
                    <span>Bancos ({pctBancos}%)</span>
                    <strong className="text-gray-700 dark:text-gray-200 font-mono whitespace-nowrap">{formatPYG(saldoBancos)}</strong>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span>Bóveda ({pctBoveda}%)</span>
                    <strong className="text-gray-700 dark:text-gray-200 font-mono whitespace-nowrap">{formatPYG(saldoBoveda)}</strong>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span>Por Cobrar (CxC)</span>
                    <strong className="text-blue-600 dark:text-blue-400 font-mono whitespace-nowrap">{formatPYG(totalCxc)}</strong>
                  </div>
                </div>
                <div className="mt-3 space-y-1">
                  <div className="h-2 w-full rounded-full bg-slate-100 dark:bg-slate-700 overflow-hidden flex">
                    <div className="bg-blue-500 h-full transition-all" style={{ width: `${pctBancos}%` }} />
                    <div className="bg-emerald-500 h-full transition-all" style={{ width: `${pctBoveda}%` }} />
                  </div>
                  <div className="flex items-center justify-between text-[10px] text-gray-400 font-mono">
                    <span className="flex items-center gap-1"><span className="w-1.5 h-1.5 rounded-full bg-blue-500 inline-block" />Banco</span>
                    <span className="flex items-center gap-1"><span className="w-1.5 h-1.5 rounded-full bg-emerald-500 inline-block" />Bóveda</span>
                  </div>
                </div>
              </div>
              <div className="flex items-center justify-between text-xs text-gray-400 mt-2 pt-2 border-t border-slate-100 dark:border-slate-700/60">
                <span>Liquidez inmediata</span>
                <button
                  onClick={() => navigate("/boveda")}
                  className="text-[11px] font-bold text-blue-600 hover:underline flex items-center gap-0.5"
                >
                  Tesorería <ArrowRight className="w-3 h-3" />
                </button>
              </div>
            </div>
          )
        })()}

        {/* KPI 5: Alertas de Stock IA */}
        {(() => {
          const totalAlertas = totalQuiebresIA + totalBajosIA
          const pctCriticos = totalAlertas > 0 ? Math.round((totalQuiebresIA / totalAlertas) * 100) : 0
          const pctBajos = totalAlertas > 0 ? 100 - pctCriticos : 0
          const topAlertaNombre = purchaseSuggestions[0]?.producto_nombre || purchaseSuggestions[0]?.product_name || lowStockItems[0]?.nombre || "Sin quiebres críticos"
          return (
            <div className="card p-5 bg-white dark:bg-slate-800/90 border-slate-200 dark:border-slate-700/60 border-l-4 border-l-red-500 hover:shadow-md hover:-translate-y-0.5 transition-all flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-gray-500">Riesgo Quiebre IA</span>
                  <div className="p-2 rounded-xl bg-red-50 dark:bg-red-950/40 text-red-600 dark:text-red-400">
                    <AlertTriangle className="w-4 h-4" />
                  </div>
                </div>
                <div className="flex items-baseline justify-between gap-1">
                  <p className="text-base sm:text-lg font-black font-mono tracking-tight truncate text-red-600 dark:text-red-400">
                    {totalAlertas}
                  </p>
                  <span className="text-[11px] font-bold font-mono text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950/40 px-2 py-0.5 rounded-lg border border-red-200 dark:border-red-900">
                    {totalQuiebresIA} críticos
                  </span>
                </div>
                <div className="mt-2 space-y-0.5 text-[11px] text-gray-500 dark:text-gray-400">
                  <div className="flex items-center justify-between gap-2">
                    <span>Quiebre Crítico</span>
                    <span className="font-mono font-bold text-red-600 dark:text-red-400">{totalQuiebresIA} prod.</span>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span>Stock Bajo</span>
                    <span className="font-mono font-bold text-amber-600 dark:text-amber-400">{totalBajosIA} prod.</span>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span>Reposición Est.</span>
                    <span className="font-mono font-bold text-gray-700 dark:text-gray-200">{formatPYG(montoOrdenSugeridaIA)}</span>
                  </div>
                </div>
                <div className="mt-3 space-y-1">
                  <div className="h-2 w-full rounded-full bg-slate-100 dark:bg-slate-700 overflow-hidden flex">
                    <div className="bg-red-500 h-full transition-all" style={{ width: `${pctCriticos}%` }} />
                    <div className="bg-amber-400 h-full transition-all" style={{ width: `${pctBajos}%` }} />
                  </div>
                  <div className="flex items-center justify-between text-[10px] text-gray-400 font-mono">
                    <span className="flex items-center gap-1"><span className="w-1.5 h-1.5 rounded-full bg-red-500 inline-block" />Críticos ({pctCriticos}%)</span>
                    <span className="flex items-center gap-1"><span className="w-1.5 h-1.5 rounded-full bg-amber-400 inline-block" />Bajos ({pctBajos}%)</span>
                  </div>
                </div>
              </div>
              <div className="flex items-center justify-between gap-2 text-xs text-gray-400 mt-2 pt-2 border-t border-slate-100 dark:border-slate-700/60">
                <span className="truncate text-[11px] text-gray-500 dark:text-gray-400" title={topAlertaNombre}>{topAlertaNombre}</span>
                <button
                  onClick={() => navigate("/purchases")}
                  className="text-[11px] font-bold text-indigo-600 hover:underline flex items-center gap-0.5 shrink-0"
                >
                  Pedir IA <ArrowRight className="w-3 h-3" />
                </button>
              </div>
            </div>
          )
        })()}
      </div>

      {/* ──────────────────────────────────────────────────────────────────────────
          CENTRO DE GRÁFICOS Y ANALÍTICA AVANZADA (RECHARTS)
      ────────────────────────────────────────────────────────────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* GRÁFICO 1: Curva Doble Sincronizada — Facturación + Rentabilidad Bruta en ₲ vs Meta IA (2 Cols) */}
        <div className="card p-6 bg-white dark:bg-slate-800/90 border-slate-200 dark:border-slate-700/60 shadow-sm lg:col-span-2 flex flex-col justify-between space-y-4">
          <div className="space-y-4">
            {/* Header del Bloque Superior */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 dark:border-slate-700/60 pb-3">
              <div>
                <h3 className="font-extrabold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                  <BarChart3 className="w-4 h-4 text-indigo-500" />
                  Facturación: Período Actual vs Mes Pasado vs Meta
                </h3>
                <p className="text-xs text-gray-400 mt-0.5">
                  Ventas reales en cajas POS · Comparativa mismo período mes pasado · Meta = mes pasado +10%
                </p>
              </div>

              <div className="flex items-center gap-3 text-xs font-bold flex-wrap">
                <span className="flex items-center gap-1.5 text-indigo-600 dark:text-indigo-400">
                  <span className="w-3 h-[3px] rounded-full bg-indigo-600 inline-block" /> Venta Real
                </span>
                <span className="flex items-center gap-1.5 text-emerald-500">
                  <span className="w-3 h-[2px] rounded-full bg-emerald-400 inline-block" style={{borderTop: '2px dashed #34d399'}} /> Mes Pasado
                </span>
                <span className="flex items-center gap-1.5 text-amber-400">
                  <span className="w-3 h-3 rounded-sm bg-amber-400/40 inline-block" /> Meta (+10%)
                </span>
              </div>
            </div>

            {/* Gráfico 1: Facturación */}
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={salesTrendData} margin={{ top: 5, right: 10, left: 0, bottom: 0 }}>
                  <defs>
                    <linearGradient id="actualAreaGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#6366f1" stopOpacity={0.18} />
                      <stop offset="95%" stopColor="#6366f1" stopOpacity={0.0} />
                    </linearGradient>
                    {/* Filtros de brillo fosforescente para las líneas */}
                    <filter id="glowIndigo" x="-30%" y="-30%" width="160%" height="160%">
                      <feGaussianBlur stdDeviation="3.5" result="coloredBlur" />
                      <feMerge>
                        <feMergeNode in="coloredBlur" />
                        <feMergeNode in="coloredBlur" />
                        <feMergeNode in="SourceGraphic" />
                      </feMerge>
                    </filter>
                    <filter id="glowEmerald" x="-30%" y="-30%" width="160%" height="160%">
                      <feGaussianBlur stdDeviation="2.5" result="coloredBlur" />
                      <feMerge>
                        <feMergeNode in="coloredBlur" />
                        <feMergeNode in="SourceGraphic" />
                      </feMerge>
                    </filter>
                    <filter id="glowAmber" x="-30%" y="-30%" width="160%" height="160%">
                      <feGaussianBlur stdDeviation="2.5" result="coloredBlur" />
                      <feMerge>
                        <feMergeNode in="coloredBlur" />
                        <feMergeNode in="SourceGraphic" />
                      </feMerge>
                    </filter>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#33415520" />
                  <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748b" }} axisLine={false} tickLine={false} />
                  <YAxis
                    tickFormatter={(val) => `${(val / 1000000).toFixed(0)}M`}
                    tick={{ fontSize: 10, fill: "#64748b" }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    formatter={(val: any, name: string) => {
                      if (val === null || val === undefined) return ["En curso / Sin ventas", "Venta Real"]
                      return [
                        formatPYG(Number(val)),
                        name === "meta" ? "★ Meta (+10% mes ant.)" : name === "mes_pasado" ? "Mes Pasado (mismo período)" : "Venta Real"
                      ]
                    }}
                    labelFormatter={(lbl: any) => `${isHourlyChart ? "Tramo Horario: " : "Fecha: "}${lbl}`}
                    contentStyle={{ backgroundColor: "#1e293b", borderColor: "#334155", borderRadius: "12px", color: "#fff", fontSize: "12px" }}
                    cursor={{ stroke: "#6366f120", strokeWidth: 20 }}
                  />
                  <Bar dataKey="meta" name="meta" fill="#fbbf24" opacity={0.25} radius={[3, 3, 0, 0]} barSize={isHourlyChart ? 12 : 20} />
                  <Line
                    type="monotone"
                    dataKey="mes_pasado"
                    name="mes_pasado"
                    stroke="#34d399"
                    strokeWidth={2}
                    strokeDasharray="5 3"
                    dot={showExplicitDots ? { r: 3.5, fill: "#34d399" } : false}
                    activeDot={{ r: 4, fill: "#34d399", filter: "url(#glowEmerald)" }}
                    style={{ filter: "url(#glowEmerald)" }}
                  />
                  <Line
                    type="monotone"
                    dataKey="actual"
                    name="actual"
                    stroke="#818cf8"
                    strokeWidth={3}
                    dot={showExplicitDots ? { r: 4, fill: "#818cf8", stroke: "#fff", strokeWidth: 1.5 } : false}
                    connectNulls={false}
                    activeDot={{ r: 5, fill: "#818cf8", stroke: "#fff", strokeWidth: 2, filter: "url(#glowIndigo)" }}
                    style={{ filter: "url(#glowIndigo)" }}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>

            {/* Header del Gráfico 2: Rentabilidad en Gs */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-t border-slate-100 dark:border-slate-700/60 pt-3">
              <div className="flex items-center gap-2">
                <TrendingUp className="w-4 h-4 text-emerald-500" />
                <span className="font-extrabold text-xs text-gray-900 dark:text-white uppercase tracking-wide">
                  Curva de Rentabilidad Bruta en Guaraníes (₲)
                </span>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-900/40 text-emerald-600 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
                  Margen Real vs Meta IA 22%
                </span>
              </div>

              <div className="flex items-center gap-3 text-[11px] font-bold">
                <span className="flex items-center gap-1.5 text-emerald-500">
                  <span className="w-3 h-3 rounded-full bg-emerald-500 inline-block shadow-xs" /> Margen Bruto Real (₲)
                </span>
                <span className="flex items-center gap-1.5 text-amber-500">
                  <span className="w-3 h-[2px] rounded-full bg-amber-400 inline-block" style={{borderTop: '2px dashed #f59e0b'}} /> Meta Rentabilidad IA (22%)
                </span>
              </div>
            </div>

            {/* Gráfico 2: Curva de Rentabilidad con Glow Esmeralda y Meta Ámbar */}
            <div className="h-36 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={salesTrendData} margin={{ top: 5, right: 10, left: 0, bottom: 0 }}>
                  <defs>
                    <linearGradient id="marginGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#10b981" stopOpacity={0.28} />
                      <stop offset="95%" stopColor="#10b981" stopOpacity={0.0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#33415520" />
                  <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748b" }} axisLine={false} tickLine={false} />
                  <YAxis
                    tickFormatter={(val) => `${(val / 1000000).toFixed(0)}M`}
                    tick={{ fontSize: 10, fill: "#64748b" }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    formatter={(val: any, name: string, item: any) => {
                      if (val === null || val === undefined) return ["En curso", "Margen Real"]
                      const pct = item?.payload?.margen_pct || 0
                      if (name === "rentabilidad_real") {
                        return [`${formatPYG(Number(val))} (${pct}%)`, "Margen Bruto Real"]
                      }
                      return [formatPYG(Number(val)), "Meta Rentabilidad IA (22%)"]
                    }}
                    labelFormatter={(lbl: any) => `${isHourlyChart ? "Horario: " : "Fecha: "}${lbl}`}
                    contentStyle={{ backgroundColor: "#1e293b", borderColor: "#334155", borderRadius: "12px", color: "#fff", fontSize: "12px" }}
                    cursor={{ stroke: "#10b98120", strokeWidth: 20 }}
                  />
                  {/* Meta Rentabilidad IA: línea punteada ámbar */}
                  <Line
                    type="monotone"
                    dataKey="rentabilidad_meta"
                    name="rentabilidad_meta"
                    stroke="#f59e0b"
                    strokeWidth={2}
                    strokeDasharray="4 4"
                    dot={showExplicitDots ? { r: 3.5, fill: "#f59e0b" } : false}
                    activeDot={{ r: 4, fill: "#f59e0b", filter: "url(#glowAmber)" }}
                    style={{ filter: "url(#glowAmber)" }}
                  />
                  {/* Margen Real en ₲: línea sólida esmeralda con área degradé */}
                  <Area
                    type="monotone"
                    dataKey="rentabilidad_real"
                    name="rentabilidad_real"
                    stroke="#10b981"
                    strokeWidth={2.5}
                    fillOpacity={1}
                    fill="url(#marginGrad)"
                    connectNulls={false}
                    dot={showExplicitDots ? { r: 4, fill: "#10b981", stroke: "#fff", strokeWidth: 1.5 } : false}
                    activeDot={{ r: 5, fill: "#10b981", stroke: "#fff", strokeWidth: 2, filter: "url(#glowEmerald)" }}
                    style={{ filter: "url(#glowEmerald)" }}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* KPI Footer para balancear la tarjeta y eliminar el GAP inferior */}
          <div className="border-t border-slate-100 dark:border-slate-700/60 pt-3 grid grid-cols-1 sm:grid-cols-3 gap-3">
            {/* Bloque 1: Facturación vs Mes Pasado */}
            <div className="bg-slate-50 dark:bg-slate-900/40 p-2.5 rounded-xl border border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <div>
                <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wider block leading-none">
                  Ventas Acumuladas
                </span>
                <span className="font-mono text-sm font-bold text-gray-900 dark:text-white mt-1 block">
                  {formatPYG(chartSummaryKPIs.totalActual)}
                </span>
              </div>
              {chartSummaryKPIs.totalMesPasado > 0 && (
                <span className={`text-[10px] font-bold px-2 py-0.5 rounded-md flex items-center gap-0.5 ${
                  chartSummaryKPIs.pctVsMesPasado >= 0
                    ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300"
                    : "bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300"
                }`}>
                  {chartSummaryKPIs.pctVsMesPasado >= 0 ? "+" : ""}{chartSummaryKPIs.pctVsMesPasado}% vs mes ant.
                </span>
              )}
            </div>

            {/* Bloque 2: Margen Bruto Real Acumulado */}
            <div className="bg-slate-50 dark:bg-slate-900/40 p-2.5 rounded-xl border border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <div>
                <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wider block leading-none">
                  Margen Bruto Real
                </span>
                <span className="font-mono text-sm font-bold text-emerald-600 dark:text-emerald-400 mt-1 block">
                  {formatPYG(chartSummaryKPIs.totalMargenReal)}
                </span>
              </div>
              <span className="text-[10px] font-bold px-2 py-0.5 rounded-md bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300">
                {chartSummaryKPIs.margenRealPct}% real
              </span>
            </div>

            {/* Bloque 3: Ticket Promedio y Volumen */}
            <div className="bg-slate-50 dark:bg-slate-900/40 p-2.5 rounded-xl border border-slate-100 dark:border-slate-800 flex items-center justify-between">
              <div>
                <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wider block leading-none">
                  Ticket Promedio
                </span>
                <span className="font-mono text-sm font-bold text-gray-900 dark:text-white mt-1 block">
                  {formatPYG(chartSummaryKPIs.ticketPromedio)}
                </span>
              </div>
              <span className="text-[10px] text-gray-500 dark:text-gray-400 font-mono font-medium">
                {chartSummaryKPIs.totalTickets.toLocaleString("es-PY")} tix
              </span>
            </div>
          </div>
        </div>

        {/* GRÁFICO 2: Mix de Ventas por Sección con Drill-down (1 Col) */}
        <div className="card p-6 bg-white dark:bg-slate-800/90 border-slate-200 dark:border-slate-700/60 shadow-sm space-y-4 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700/60 pb-3">
              <div>
                <h3 className="font-extrabold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                  <PieChartIcon className="w-4 h-4 text-indigo-500" />
                  Mix de Ventas por Sección
                </h3>
                <p className="text-xs text-gray-400 mt-0.5">
                  Clic en una sección para ver categorías y productos.
                </p>
              </div>
              {categoryMixData.length > 0 && (
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-indigo-50 dark:bg-indigo-900/40 text-indigo-600 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800">
                  {categoryMixData.length} secciones
                </span>
              )}
            </div>

            {categoryMixData.length > 0 ? (
              <>
                <div className="h-44 w-full flex items-center justify-center my-1 relative">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={categoryMixData.slice(0, 7)}
                        cx="50%"
                        cy="50%"
                        innerRadius={50}
                        outerRadius={72}
                        paddingAngle={3}
                        dataKey="value"
                        className="cursor-pointer"
                        onClick={(entry: any) => {
                          if (entry?.section_id) {
                            openSectionDrilldown(entry.section_id, entry.name)
                          }
                        }}
                      >
                        {categoryMixData.slice(0, 7).map((entry, index) => (
                          <Cell key={`cell-${index}`} fill={entry.color} stroke="#1e293b" strokeWidth={1.5} className="cursor-pointer" />
                        ))}
                      </Pie>
                      <Tooltip
                        formatter={(val: any) => [formatPYG(Number(val)), "Facturación"]}
                        contentStyle={{ backgroundColor: "#1e293b", borderColor: "#334155", borderRadius: "12px", color: "#fff", fontSize: "12px" }}
                      />
                    </PieChart>
                  </ResponsiveContainer>
                  {/* Centro del Donut */}
                  <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                    <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wider leading-none">Líder</span>
                    <span className="text-sm font-black text-indigo-600 dark:text-indigo-400 mt-0.5">
                      {categoryMixData[0]?.percentage}%
                    </span>
                  </div>
                </div>

                <div className="space-y-1.5 pt-1 max-h-60 overflow-y-auto pr-1">
                  {categoryMixData.map((c, i) => (
                    <button
                      key={c.section_id || i}
                      type="button"
                      onClick={() => openSectionDrilldown(c.section_id, c.name)}
                      className="w-full text-left space-y-1 p-1.5 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-700/50 transition-colors cursor-pointer group"
                    >
                      <div className="flex items-center justify-between text-xs">
                        <div className="flex items-center gap-1.5 truncate max-w-[165px]">
                          <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: c.color }} />
                          <span className="text-gray-700 dark:text-gray-300 font-medium truncate text-[11px] group-hover:text-indigo-600 dark:group-hover:text-indigo-300">
                            {c.name}
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <span className="text-[10px] font-bold text-gray-400">{c.percentage}%</span>
                          <span className="font-mono font-bold text-gray-900 dark:text-white text-[11px] whitespace-nowrap">
                            {formatPYG(c.value)}
                          </span>
                          <ChevronRight className="w-3 h-3 text-gray-400 group-hover:text-indigo-500 transition-colors" />
                        </div>
                      </div>
                      <div className="w-full bg-slate-100 dark:bg-slate-700/50 h-1.5 rounded-full overflow-hidden">
                        <div
                          className="h-full rounded-full transition-all duration-500"
                          style={{ width: `${Math.min(100, Math.max(3, parseFloat(c.percentage)))}%`, backgroundColor: c.color }}
                        />
                      </div>
                    </button>
                  ))}
                </div>
              </>
            ) : (
              <div className="py-12 text-center text-xs text-gray-400">
                Sin movimientos registrados en este período.
              </div>
            )}
          </div>

          {/* Tarjeta de IA Insight con contraste dinámico claro/oscuro */}
          <div className={`p-3 rounded-xl border text-xs flex items-start gap-2.5 mt-2 transition-colors ${categoryAIInsight.color}`}>
            <Sparkles className="w-4 h-4 shrink-0 mt-0.5 text-indigo-600 dark:text-indigo-400 animate-pulse" />
            <div className="leading-snug">
              <div className="flex items-center gap-1.5 mb-1">
                <span className="text-[10px] font-extrabold uppercase tracking-wider text-indigo-700 dark:text-indigo-300">
                  IA Insight
                </span>
                <span className={`text-[9px] font-bold px-1.5 py-0.2 rounded-md ${categoryAIInsight.badgeColor}`}>
                  {categoryAIInsight.badge}
                </span>
              </div>
              <p className="text-gray-800 dark:text-gray-200 text-[11px] font-medium leading-relaxed">
                {categoryAIInsight.text}
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* ──────────────────────────────────────────────────────────────────────────
          PANELES ESTRATÉGICOS: TOP MOVERS & ESTADO OPERATIVO EN VIVO
      ────────────────────────────────────────────────────────────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* PANEL 1: Top 5 Productos Más Vendidos (2 Cols) */}
        <div className="card p-6 bg-white dark:bg-slate-800/90 border-slate-200 dark:border-slate-700/60 shadow-sm lg:col-span-2 space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700/60 pb-3">
            <div>
              <h3 className="font-extrabold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                <Flame className="w-4 h-4 text-amber-500" />
                Top Productos Líderes en Facturación (Top Movers)
              </h3>
              <p className="text-xs text-gray-400 mt-0.5">
                Artículos de mayor rotación y contribución al margen.
              </p>
            </div>

            <button
              onClick={() => navigate("/reports")}
              className="text-xs font-bold text-indigo-600 dark:text-indigo-400 hover:underline flex items-center gap-1"
            >
              Ver Ranking Completo <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="overflow-x-auto w-full">
            <table className="w-full text-left text-xs min-w-[550px]">
              <thead className="bg-slate-50 dark:bg-slate-900/60 text-gray-500 font-bold uppercase text-[10px] tracking-wider border-b border-slate-200 dark:border-slate-700">
                <tr>
                  <th className="p-2.5">Producto</th>
                  <th className="p-2.5 text-right">Volumen</th>
                  <th className="p-2.5 text-right">Monto Total</th>
                  <th className="p-2.5 text-right">Margen %</th>
                  <th className="p-2.5 text-center">Estado</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-700/50">
                {topMovers.map((p, idx) => (
                  <tr key={idx} className="hover:bg-slate-50/80 dark:hover:bg-slate-700/30 transition-colors">
                    <td className="p-2.5">
                      <div className="font-bold text-gray-900 dark:text-white line-clamp-1">{p.producto}</div>
                      <div className="text-[10px] text-gray-400 font-mono">SKU: {p.sku || "—"}</div>
                    </td>
                    <td className="p-2.5 text-right font-mono font-bold text-gray-700 dark:text-gray-200">
                      {Number(p.cantidad || 0).toLocaleString()} un.
                    </td>
                    <td className="p-2.5 text-right font-mono font-extrabold text-gray-900 dark:text-white">
                      {formatPYG(p.monto || 0)}
                    </td>
                    <td className="p-2.5 text-right font-mono font-bold text-emerald-600">
                      {Number(p.margen || 25).toFixed(1)}%
                    </td>
                    <td className="p-2.5 text-center">
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">
                        <CheckCircle2 className="w-3 h-3 text-emerald-500" /> Líder
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* PANEL 2: Accesos Tácticos & Flujo Operativo en Vivo (1 Col) */}
        <div className="card p-6 bg-white dark:bg-slate-800/90 border-slate-200 dark:border-slate-700/60 shadow-sm space-y-4">
          <div className="border-b border-slate-100 dark:border-slate-700/60 pb-3">
            <h3 className="font-extrabold text-sm text-gray-900 dark:text-white flex items-center gap-2">
              <Zap className="w-4 h-4 text-indigo-500" />
              Operaciones & Accesos Rápidos
            </h3>
            <p className="text-xs text-gray-400 mt-0.5">
              Atajos directos a los módulos centrales del supermercado.
            </p>
          </div>

          <div className="space-y-2.5">
            <button
              onClick={() => navigate("/purchases")}
              className="w-full p-3 rounded-xl bg-gradient-to-r from-indigo-50 to-indigo-100/60 dark:from-indigo-950/40 dark:to-slate-800 border border-indigo-200 dark:border-indigo-800/60 text-left hover:shadow-xs transition-all flex items-center justify-between"
            >
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-indigo-600 text-white">
                  <Sparkles className="w-4 h-4" />
                </div>
                <div>
                  <h4 className="text-xs font-bold text-gray-900 dark:text-white">Asistente IA de Compras</h4>
                  <p className="text-[11px] text-gray-500">Sugerencia por días de stock ({totalQuiebresIA} alertas)</p>
                </div>
              </div>
              <ChevronRight className="w-4 h-4 text-indigo-500" />
            </button>

            <button
              onClick={() => navigate("/pos")}
              className="w-full p-3 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 text-left transition-all flex items-center justify-between"
            >
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-emerald-600 text-white">
                  <ShoppingCart className="w-4 h-4" />
                </div>
                <div>
                  <h4 className="text-xs font-bold text-gray-900 dark:text-white">Terminal POS de Caja</h4>
                  <p className="text-[11px] text-gray-500">Cobro rápido y facturación SIFEN</p>
                </div>
              </div>
              <ChevronRight className="w-4 h-4 text-gray-400" />
            </button>

            <button
              onClick={() => navigate("/caja")}
              className="w-full p-3 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 text-left transition-all flex items-center justify-between"
            >
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-amber-600 text-white">
                  <Wallet className="w-4 h-4" />
                </div>
                <div>
                  <h4 className="text-xs font-bold text-gray-900 dark:text-white">Gestión de Cajas & Bóveda</h4>
                  <p className="text-[11px] text-gray-500">Arqueos, retiros y conciliación</p>
                </div>
              </div>
              <ChevronRight className="w-4 h-4 text-gray-400" />
            </button>

            <button
              onClick={() => navigate("/caja")}
              className="w-full p-3 rounded-xl bg-gradient-to-r from-rose-50 to-amber-50 dark:from-rose-950/40 dark:to-amber-950/30 border border-rose-200 dark:border-rose-800/60 text-left hover:shadow-xs transition-all flex items-center justify-between"
            >
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-rose-600 text-white shadow-xs">
                  <Heart className="w-4 h-4 fill-white" />
                </div>
                <div>
                  <h4 className="text-xs font-bold text-gray-900 dark:text-white">RSE · Abre tu corazón</h4>
                  <p className="text-[11px] text-rose-700 dark:text-rose-300 font-medium">
                    {formatPYG(donationsStats?.total_recaudado_pyg || 0)} ({donationsStats?.progreso_meta_pct || 0}% meta Amor y Esperanza)
                  </p>
                </div>
              </div>
              <ChevronRight className="w-4 h-4 text-rose-500" />
            </button>

            <button
              onClick={() => navigate("/inventory")}
              className="w-full p-3 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 text-left transition-all flex items-center justify-between"
            >
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-lg bg-purple-600 text-white">
                  <Package className="w-4 h-4" />
                </div>
                <div>
                  <h4 className="text-xs font-bold text-gray-900 dark:text-white">Inventario & Lotes</h4>
                  <p className="text-[11px] text-gray-500">11.250 productos y vencimientos</p>
                </div>
              </div>
              <ChevronRight className="w-4 h-4 text-gray-400" />
            </button>
          </div>
        </div>
      </div>
      {/* MODAL DRILL-DOWN: SECCIÓN -> CATEGORÍAS/LÍNEAS -> PRODUCTOS */}
      {mixModalOpen && createPortal(
        <div className="fixed inset-0 z-[110] flex items-center justify-center bg-slate-950/70 backdrop-blur-sm p-4" onClick={() => setMixModalOpen(false)}>
          <div className="w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800" onClick={(e) => e.stopPropagation()}>
            {/* Cabecera fija */}
            <div className="shrink-0 flex items-center justify-between gap-3 px-6 py-4 border-b border-slate-200 dark:border-slate-800">
              <div className="flex items-center gap-3 min-w-0">
                {mixModalLevel === "products" && (
                  <button
                    type="button"
                    onClick={() => {
                      setMixModalLevel("categories")
                      setMixSearch("")
                    }}
                    className="p-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 transition"
                    title="Volver a categorías"
                  >
                    <ArrowLeft className="w-4 h-4" />
                  </button>
                )}
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
                    <span>{selectedSection?.seccion || "Sección"}</span>
                    {mixModalLevel === "products" && selectedCategory && (
                      <>
                        <ChevronRight className="w-3 h-3" />
                        <span className="truncate">{selectedCategory.categoria}</span>
                      </>
                    )}
                  </div>
                  <h3 className="text-base font-extrabold text-slate-900 dark:text-white truncate">
                    {mixModalLevel === "categories"
                      ? `Categorías / Líneas — ${selectedSection?.seccion || ""}`
                      : `Productos Vendidos — ${selectedCategory?.categoria || ""}`}
                  </h3>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setMixModalOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Cuerpo scrolleable */}
            <div className="flex-1 overflow-y-auto p-6 space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="relative flex-1 max-w-sm">
                  <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-400" />
                  <input
                    type="text"
                    value={mixSearch}
                    onChange={(e) => setMixSearch(e.target.value)}
                    placeholder={mixModalLevel === "categories" ? "Buscar categoría o línea..." : "Buscar producto o código..."}
                    className="w-full pl-9 pr-3 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                  />
                </div>
                <div className="text-xs text-slate-500 font-mono">
                  Total:{" "}
                  <strong className="text-slate-900 dark:text-white whitespace-nowrap">
                    {formatPYG(
                      mixModalLevel === "categories"
                        ? Number(sectionCategoriesData?.monto_total || 0)
                        : Number(categoryProductsData?.monto_total || 0)
                    )}
                  </strong>
                </div>
              </div>

              {mixLoading ? (
                <div className="py-12 flex items-center justify-center">
                  <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
                </div>
              ) : mixModalLevel === "categories" ? (
                <div className="divide-y divide-slate-100 dark:divide-slate-800 border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden">
                  {(sectionCategoriesData?.categorias || [])
                    .filter((c: any) => !mixSearch.trim() || String(c.categoria || "").toLowerCase().includes(mixSearch.trim().toLowerCase()))
                    .map((c: any) => {
                      const isEditingCat = editingCatId === c.categoria_id
                      return (
                        <div
                          key={c.categoria_id}
                          onClick={() => {
                            if (!isEditingCat) openCategoryDrilldown(c.categoria_id, c.categoria)
                          }}
                          className="w-full text-left px-4 py-3 hover:bg-indigo-50/50 dark:hover:bg-slate-800/60 transition flex flex-col gap-2 cursor-pointer group"
                        >
                          <div className="flex items-center justify-between gap-4">
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center gap-2">
                                <span className="font-bold text-xs text-slate-900 dark:text-white truncate group-hover:text-indigo-600 dark:group-hover:text-indigo-300">
                                  {c.categoria}
                                </span>
                                <span className="text-[10px] font-mono text-slate-400">
                                  {Number(c.cantidad || 0).toLocaleString("es-PY")} un.
                                </span>
                              </div>
                              <div className="w-full max-w-md bg-slate-100 dark:bg-slate-800 h-1.5 rounded-full overflow-hidden mt-1.5">
                                <div
                                  className="h-full bg-indigo-500 rounded-full"
                                  style={{ width: `${Math.min(100, Math.max(2, Number(c.porcentaje || 0)))}%` }}
                                />
                              </div>
                            </div>
                            <div className="flex items-center gap-2.5 shrink-0">
                              {c.categoria_id !== "sin-categoria" && (
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation()
                                    if (isEditingCat) {
                                      setEditingCatId(null)
                                    } else {
                                      const catObj = mixCategories.find(mc => mc.id === c.categoria_id)
                                      setEditingCatId(c.categoria_id)
                                      setEditingCatSectionId(catObj?.section_id || (selectedSection?.section_id !== "sin-seccion" ? selectedSection?.section_id || "" : ""))
                                    }
                                  }}
                                  className="px-2 py-1 rounded-lg text-[10px] font-bold bg-slate-100 hover:bg-indigo-100 text-slate-600 hover:text-indigo-700 dark:bg-slate-800 dark:hover:bg-indigo-950/60 dark:text-slate-300 transition flex items-center gap-1"
                                  title="Cambiar sección de esta categoría"
                                >
                                  <Edit2 className="w-3 h-3" />
                                  <span className="hidden sm:inline">Sección</span>
                                </button>
                              )}
                              <span className="text-xs font-mono font-bold text-slate-500">{c.porcentaje}%</span>
                              <span className="text-xs font-mono font-extrabold text-slate-900 dark:text-white whitespace-nowrap">
                                {formatPYG(Number(c.monto || 0))}
                              </span>
                              <ChevronRight className="w-4 h-4 text-slate-400 group-hover:text-indigo-500" />
                            </div>
                          </div>

                          {isEditingCat && (
                            <div
                              onClick={(e) => e.stopPropagation()}
                              className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100 dark:border-slate-800"
                            >
                              <span className="text-[11px] font-bold text-slate-500">Mover categoría a sección:</span>
                              <select
                                value={editingCatSectionId}
                                onChange={(e) => setEditingCatSectionId(e.target.value)}
                                className="text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1 text-slate-900 dark:text-white"
                              >
                                <option value="">Sin Sección</option>
                                {mixSections.map(s => (
                                  <option key={s.id} value={s.id}>{s.nombre}</option>
                                ))}
                              </select>
                              <button
                                type="button"
                                disabled={savingCatSection}
                                onClick={() => handleSaveCategorySection(c.categoria_id)}
                                className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-indigo-600 hover:bg-indigo-700 text-white flex items-center gap-1 disabled:opacity-50"
                              >
                                {savingCatSection ? <Loader2 className="w-3 h-3 animate-spin" /> : <Check className="w-3 h-3" />}
                                Guardar
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditingCatId(null)}
                                className="px-2 py-1 rounded-lg text-[11px] font-bold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
                              >
                                Cancelar
                              </button>
                            </div>
                          )}
                        </div>
                      )
                    })}
                  {(sectionCategoriesData?.categorias || []).length === 0 && (
                    <div className="py-10 text-center text-xs text-slate-400">No hay categorías con ventas en este período.</div>
                  )}
                </div>
              ) : (
                <div className="overflow-x-auto border border-slate-200 dark:border-slate-800 rounded-xl">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 dark:bg-slate-800/80 text-[10px] font-bold uppercase text-slate-500">
                      <tr>
                        <th className="py-2.5 px-3">Producto / Código</th>
                        <th className="py-2.5 px-3 text-right">Cant.</th>
                        <th className="py-2.5 px-3 text-right">Monto</th>
                        <th className="py-2.5 px-3 text-right">Stock Actual</th>
                        <th className="py-2.5 px-3 text-right">Part. %</th>
                        <th className="py-2.5 px-3 text-right">Sección / Categoría</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800 font-mono">
                      {(categoryProductsData?.productos || [])
                        .filter((p: any) => {
                          if (!mixSearch.trim()) return true
                          const q = mixSearch.trim().toLowerCase()
                          return (
                            String(p.nombre || "").toLowerCase().includes(q) ||
                            String(p.codigo_barra || "").toLowerCase().includes(q) ||
                            String(p.sku || "").toLowerCase().includes(q)
                          )
                        })
                        .map((p: any) => {
                          const isEditingProd = editingProdId === p.product_id
                          const stk = Number(p.stock_actual ?? 0)
                          const filteredCats = editProdSectionId
                            ? mixCategories.filter(mc => (mc.section_id || "") === editProdSectionId)
                            : mixCategories
                          return (
                            <tr
                              key={p.product_id}
                              onClick={() => {
                                if (!isEditingProd) openProduct360(p.product_id)
                              }}
                              className="hover:bg-indigo-50/50 dark:hover:bg-indigo-950/20 cursor-pointer group transition-colors"
                              title="Clic para abrir Ficha 360° del producto"
                            >
                              <td className="py-2.5 px-3 font-sans">
                                <div className="flex items-center gap-1.5">
                                  <span className="font-bold text-slate-900 dark:text-white group-hover:text-indigo-600 dark:group-hover:text-indigo-400">
                                    {p.nombre}
                                  </span>
                                  <Eye className="w-3.5 h-3.5 text-indigo-500 opacity-0 group-hover:opacity-100 shrink-0 transition-opacity" />
                                </div>
                                {(p.codigo_barra || p.sku) && (
                                  <div className="text-[10px] font-mono text-slate-400">{p.codigo_barra || p.sku}</div>
                                )}
                              </td>
                              <td className="py-2.5 px-3 text-right text-slate-700 dark:text-slate-300 whitespace-nowrap">
                                {Number(p.cantidad || 0).toLocaleString("es-PY")}
                              </td>
                              <td className="py-2.5 px-3 text-right font-bold text-slate-900 dark:text-white whitespace-nowrap">
                                {formatPYG(Number(p.monto || 0))}
                              </td>
                              <td className="py-2.5 px-3 text-right whitespace-nowrap">
                                <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                  stk <= 0
                                    ? "bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                                    : stk <= 5
                                      ? "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
                                      : "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                                }`}>
                                  {stk.toLocaleString("es-PY")} {p.unidad_medida || "UN"}
                                </span>
                              </td>
                              <td className="py-2.5 px-3 text-right text-indigo-600 dark:text-indigo-400 font-bold whitespace-nowrap">
                                {p.porcentaje}%
                              </td>
                              <td
                                className="py-2.5 px-3 text-right font-sans"
                                onClick={(e) => e.stopPropagation()}
                              >
                                {isEditingProd ? (
                                  <div className="flex flex-col items-end gap-1.5 min-w-[210px]">
                                    <select
                                      value={editProdSectionId}
                                      onChange={(e) => {
                                        const secId = e.target.value
                                        setEditProdSectionId(secId)
                                        const firstCat = mixCategories.find(mc => !secId || (mc.section_id || "") === secId)
                                        setEditProdCategoryId(firstCat ? firstCat.id : "")
                                      }}
                                      className="w-full text-[11px] rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-slate-900 dark:text-white"
                                    >
                                      <option value="">Todas las secciones</option>
                                      {mixSections.map(s => (
                                        <option key={s.id} value={s.id}>{s.nombre}</option>
                                      ))}
                                    </select>
                                    <select
                                      value={editProdCategoryId}
                                      onChange={(e) => setEditProdCategoryId(e.target.value)}
                                      className="w-full text-[11px] rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-slate-900 dark:text-white"
                                    >
                                      <option value="">Seleccionar categoría...</option>
                                      {filteredCats.map(cat => (
                                        <option key={cat.id} value={cat.id}>{cat.nombre}</option>
                                      ))}
                                    </select>
                                    <div className="flex items-center gap-1">
                                      <button
                                        type="button"
                                        disabled={savingProdCat}
                                        onClick={() => handleSaveProductCategory(p.product_id)}
                                        className="px-2 py-0.5 rounded-md text-[10px] font-bold bg-indigo-600 hover:bg-indigo-700 text-white flex items-center gap-1 disabled:opacity-50"
                                      >
                                        {savingProdCat ? <Loader2 className="w-3 h-3 animate-spin" /> : <Check className="w-3 h-3" />}
                                        Guardar
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => setEditingProdId(null)}
                                        className="px-2 py-0.5 rounded-md text-[10px] font-bold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
                                      >
                                        Cancelar
                                      </button>
                                    </div>
                                  </div>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setEditingProdId(p.product_id)
                                      setEditProdSectionId(p.section_id || "")
                                      setEditProdCategoryId(p.categoria_id || "")
                                    }}
                                    className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[10px] font-bold bg-slate-100 hover:bg-indigo-100 text-slate-600 hover:text-indigo-700 dark:bg-slate-800 dark:hover:bg-indigo-950/60 dark:text-slate-300 transition whitespace-nowrap"
                                    title="Modificar sección y categoría de este producto"
                                  >
                                    <Edit2 className="w-3 h-3" />
                                    <span>{p.section_nombre || "Sin Sección"} / {p.categoria_nombre || "Sin Cat."}</span>
                                  </button>
                                )}
                              </td>
                            </tr>
                          )
                        })}
                    </tbody>
                  </table>
                  {(categoryProductsData?.productos || []).length === 0 && (
                    <div className="py-10 text-center text-xs text-slate-400">No hay productos con ventas en este período.</div>
                  )}
                </div>
              )}
            </div>

            {/* Pie fijo */}
            <div className="shrink-0 flex items-center justify-between gap-3 px-6 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
              {mixModalLevel === "products" ? (
                <button
                  type="button"
                  onClick={() => {
                    setMixModalLevel("categories")
                    setMixSearch("")
                    setEditingProdId(null)
                  }}
                  className="px-3.5 py-2 rounded-xl text-xs font-bold bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-700 flex items-center gap-1.5"
                >
                  <ArrowLeft className="w-3.5 h-3.5" /> Volver a Categorías
                </button>
              ) : (
                <span className="text-[11px] text-slate-500">Clic en una categoría para ver sus productos</span>
              )}
              {mixModalLevel === "products" && (
                <span className="text-[11px] text-indigo-600 dark:text-indigo-400 font-semibold hidden sm:inline">
                  Clic en un producto para abrir Ficha 360°
                </span>
              )}
              <button
                type="button"
                onClick={() => setMixModalOpen(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold bg-indigo-600 hover:bg-indigo-700 text-white transition"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>,
        document.body
      )}

      {/* Modal Ficha 360° del Producto */}
      {selectedProduct360Id && product360Data && !loading360 && (
        <Product360Modal
          data={product360Data}
          onClose={() => {
            setSelectedProduct360Id(null)
            setProduct360Data(null)
          }}
        />
      )}
      {selectedProduct360Id && loading360 && (
        <div className="fixed inset-0 z-[9999] bg-slate-950/70 backdrop-blur-sm flex items-center justify-center">
          <div className="bg-white dark:bg-slate-900 rounded-2xl p-8 flex flex-col items-center gap-3 shadow-2xl">
            <Loader2 className="w-8 h-8 text-indigo-500 animate-spin" />
            <p className="text-sm font-bold text-slate-600 dark:text-slate-300">Cargando Ficha 360°...</p>
          </div>
        </div>
      )}
    </div>
  )
}
