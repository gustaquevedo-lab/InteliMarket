import { useState, useEffect, useMemo } from "react"
import {
  DollarSign, Plus, Search, Loader2, X, CheckCircle, Clock,
  Percent, Users, RefreshCw, Check, AlertCircle, Edit, Trash2,
  TrendingUp, Award, FileText, Zap, ChevronRight, Sparkles, Filter,
  Target, Package, Send
} from "lucide-react"
import {
  api, API_BASE, COMPANY_ID,
  type CommissionRule, type SalesCommission, type TenantUser,
  type SectionTrackingRow, type CashierProductSummary, type Product,
  type SectionScaleItem, type SectionMemberInfo
} from "../../api"
import { useToast } from "../../context/ToastContext"
import { useConfirm } from "../../components/ConfirmDialog"
import { formatPYG, formatDate } from "../../utils/format"
import CurrencyInput from "../../components/CurrencyInput"
import ProductSearchPicker from "../products/ProductSearchPicker"

function currentPeriodoPY(): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Asuncion",
    year: "numeric",
    month: "2-digit",
  }).formatToParts(new Date())
  const y = parts.find(p => p.type === "year")?.value || "2026"
  const m = parts.find(p => p.type === "month")?.value || "01"
  return `${y}-${m}`
}

type RuleForm = {
  nombre: string
  tipo: string
  vendedor_id: string
  porcentaje: number | null
  monto_fijo: number | null
  aplica_a: string
  producto_ids: string[]
  monto_minimo: number | null
  monto_maximo: number | null
  valido_desde: string
  valido_hasta: string
}

type SectionForm = {
  meta_venta: number
  meta_rentabilidad_pct: number
  escalas: SectionScaleItem[]
  activo: boolean
  members: SectionMemberInfo[]
}

type CommissionSummary = {
  vendedor_id: string | null
  vendedor_nombre: string
  sector?: string
  total_ventas: number
  total_comisiones: number
  cantidad_operaciones: number
  pendiente_pago: number
}

const emptyRuleForm: RuleForm = {
  nombre: "",
  tipo: "porcentaje",
  vendedor_id: "",
  porcentaje: 1.5,
  monto_fijo: null,
  aplica_a: "total",
  producto_ids: [],
  monto_minimo: null,
  monto_maximo: null,
  valido_desde: "",
  valido_hasta: "",
}

const defaultScales: SectionScaleItem[] = [
  { min_cumplimiento_pct: 80, porcentaje_comision: 0.5 },
  { min_cumplimiento_pct: 100, porcentaje_comision: 1.0 },
  { min_cumplimiento_pct: 120, porcentaje_comision: 1.5 },
]

export default function CommissionsPage() {
  const toast = useToast()
  const confirm = useConfirm()

  const [activeTab, setActiveTab] = useState<"sections" | "cashier_products" | "summary" | "commissions" | "rules">("sections")
  const [periodo, setPeriodo] = useState<string>(() => currentPeriodoPY())
  const [rules, setRules] = useState<CommissionRule[]>([])
  const [commissions, setCommissions] = useState<SalesCommission[]>([])
  const [summary, setSummary] = useState<CommissionSummary[]>([])
  const [sectionsTracking, setSectionsTracking] = useState<SectionTrackingRow[]>([])
  const [cashierProducts, setCashierProducts] = useState<CashierProductSummary[]>([])
  const [users, setUsers] = useState<TenantUser[]>([])

  const [search, setSearch] = useState("")
  const [statusFilter, setStatusFilter] = useState("todos")
  const [sectorFilter, setSectorFilter] = useState("todos")
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [calculating, setCalculating] = useState(false)
  const [calculatingSections, setCalculatingSections] = useState(false)
  const [exportingSueldok, setExportingSueldok] = useState(false)
  const [payingBatch, setPayingBatch] = useState(false)

  // Modales
  const [showRuleModal, setShowRuleModal] = useState(false)
  const [editingRule, setEditingRule] = useState<CommissionRule | null>(null)
  const [ruleForm, setRuleForm] = useState<RuleForm>(emptyRuleForm)
  const [pickedProduct, setPickedProduct] = useState<Product | null>(null)
  const [ruleProductsMap, setRuleProductsMap] = useState<Record<string, string>>({})
  const [savingRule, setSavingRule] = useState(false)
  const [payingId, setPayingId] = useState<string | null>(null)

  const [showSectionModal, setShowSectionModal] = useState(false)
  const [editingSection, setEditingSection] = useState<SectionTrackingRow | null>(null)
  const [sectionForm, setSectionForm] = useState<SectionForm>({
    meta_venta: 0,
    meta_rentabilidad_pct: 20,
    escalas: defaultScales,
    activo: true,
    members: [],
  })
  const [savingSection, setSavingSection] = useState(false)

  const fetchData = async (targetPeriodo = periodo) => {
    setLoading(true)
    try {
      const [rulesData, commsData, summaryData, usersData, secData, cpData] = await Promise.allSettled([
        api.commissions.rules.list(),
        api.commissions.list({}),
        api.commissions.summary(),
        api.auth.users.list(),
        api.commissions.sections.tracking(targetPeriodo),
        api.commissions.cashierProductsSummary(targetPeriodo),
      ])

      if (rulesData.status === "fulfilled") setRules(rulesData.value || [])
      if (commsData.status === "fulfilled") setCommissions(commsData.value || [])
      if (summaryData.status === "fulfilled") setSummary(summaryData.value || [])
      if (usersData.status === "fulfilled") setUsers(usersData.value || [])
      if (secData.status === "fulfilled") setSectionsTracking(secData.value?.sections || [])
      if (cpData.status === "fulfilled") setCashierProducts(cpData.value || [])
    } catch {
      toast.error("Error", "No se pudieron cargar los datos de comisiones")
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchData(periodo)
  }, [periodo])

  const handleRefresh = async () => {
    setRefreshing(true)
    await fetchData(periodo)
    setRefreshing(false)
  }

  const handleCalculateBatch = async () => {
    setCalculating(true)
    try {
      const res: any = await api.commissions.calculateBatch()
      if (res?.calculadas > 0 || res?.anuladas > 0) {
        toast.success(
          "Cálculo Completado",
          `Calculadas: ${res.calculadas || 0} (${formatPYG(res.monto_total_comisiones || 0)})${res.anuladas ? ` · Revertidas: ${res.anuladas}` : ""}`
        )
      } else {
        toast.info("Al Día", "Todas las ventas confirmadas ya tienen sus comisiones calculadas")
      }
      fetchData(periodo)
    } catch {
      toast.error("Error", "No se pudo ejecutar el cálculo de comisiones")
    } finally {
      setCalculating(false)
    }
  }

  const handleCalculateSections = async (sectionId?: string) => {
    setCalculatingSections(true)
    try {
      const res = await api.commissions.sections.calculate(periodo, sectionId)
      if (res.calculadas > 0) {
        toast.success("Comisiones de Sección Generadas", `${res.calculadas} registros por ${formatPYG(res.monto_total_comisiones)}`)
      } else {
        toast.info("Sin Novedades", "No hay secciones nuevas con meta cumplida pendientes de generar en este período")
      }
      fetchData(periodo)
    } catch {
      toast.error("Error", "No se pudieron generar las comisiones de sección")
    } finally {
      setCalculatingSections(false)
    }
  }

  const handleExportSueldok = async () => {
    const ok = await confirm({
      title: "Enviar Comisiones a SueldOK",
      message: `¿Consolidar y marcar como enviadas a SueldOK todas las comisiones pendientes del período ${periodo}?`,
      confirmText: "Enviar a SueldOK",
      variant: "info",
    })
    if (!ok) return
    setExportingSueldok(true)
    try {
      const res = await api.commissions.exportSueldok(periodo)
      if (res.exportadas > 0) {
        toast.success("Enviado a SueldOK", `${res.exportadas} comisiones consolidadas por ${formatPYG(res.monto_total)}`)
      } else {
        toast.info("Sin Pendientes", `No hay comisiones pendientes para exportar en ${periodo}`)
      }
      fetchData(periodo)
    } catch {
      toast.error("Error", "No se pudo exportar a SueldOK")
    } finally {
      setExportingSueldok(false)
    }
  }

  const openSectionConfigModal = (sec: SectionTrackingRow) => {
    setEditingSection(sec)
    setSectionForm({
      meta_venta: sec.meta_venta || 0,
      meta_rentabilidad_pct: sec.meta_rentabilidad_pct || 20,
      escalas: sec.escalas?.length ? sec.escalas : defaultScales,
      activo: sec.activo,
      members: sec.members?.length ? sec.members : [],
    })
    setShowSectionModal(true)
  }

  const handleSaveSectionConfig = async () => {
    if (!editingSection) return
    const totalSplit = sectionForm.members.reduce((s, m) => s + Number(m.porcentaje_reparto || 0), 0)
    if (totalSplit > 100) {
      toast.error("Validación", "La suma de % de reparto del equipo no puede superar 100%")
      return
    }
    setSavingSection(true)
    try {
      await api.commissions.sections.upsertConfig(editingSection.section_id, sectionForm)
      toast.success("Sección Configurada", `Parámetros guardados para ${editingSection.section_nombre}`)
      setShowSectionModal(false)
      fetchData(periodo)
    } catch {
      toast.error("Error", "No se pudo guardar la configuración de la sección")
    } finally {
      setSavingSection(false)
    }
  }

  const openCreateRuleModal = (defaultTipo: "porcentaje" | "monto_fijo_producto" = "porcentaje") => {
    setEditingRule(null)
    setRuleForm({
      ...emptyRuleForm,
      tipo: defaultTipo,
      porcentaje: defaultTipo === "monto_fijo_producto" ? 0 : 1.5,
      monto_fijo: defaultTipo === "monto_fijo_producto" ? 2000 : null,
    })
    setPickedProduct(null)
    setShowRuleModal(true)
  }

  const openEditRuleModal = (r: CommissionRule) => {
    setEditingRule(r)
    setRuleForm({
      nombre: r.nombre || "",
      tipo: r.tipo || "porcentaje",
      vendedor_id: r.vendedor_id || "",
      porcentaje: r.porcentaje ?? 0,
      monto_fijo: r.monto_fijo ?? null,
      aplica_a: r.aplica_a || "total",
      producto_ids: r.producto_ids || [],
      monto_minimo: r.monto_minimo ?? null,
      monto_maximo: r.monto_maximo ?? null,
      valido_desde: r.valido_desde || "",
      valido_hasta: r.valido_hasta || "",
    })
    setPickedProduct(null)
    setShowRuleModal(true)
  }

  const handleSaveRule = async () => {
    if (!ruleForm.nombre.trim()) {
      toast.error("Validación", "Ingresá un nombre para la regla")
      return
    }
    if (ruleForm.tipo === "monto_fijo_producto") {
      if (!ruleForm.monto_fijo || ruleForm.monto_fijo <= 0) {
        toast.error("Validación", "El monto fijo por unidad debe ser mayor a 0")
        return
      }
      if (!ruleForm.producto_ids.length) {
        toast.error("Validación", "Seleccioná al menos un producto (ej. Telebingo)")
        return
      }
    }
    setSavingRule(true)
    try {
      const payload: Partial<CommissionRule> = {
        nombre: ruleForm.nombre.trim(),
        tipo: ruleForm.tipo,
        vendedor_id: ruleForm.vendedor_id || undefined,
        porcentaje: ruleForm.tipo === "monto_fijo_producto" ? 0 : Number(ruleForm.porcentaje || 0),
        monto_fijo: ruleForm.tipo === "monto_fijo_producto" ? Number(ruleForm.monto_fijo || 0) : null,
        aplica_a: ruleForm.tipo === "monto_fijo_producto" ? "producto" : ruleForm.aplica_a,
        producto_ids: ruleForm.producto_ids.length ? ruleForm.producto_ids : undefined,
        valido_desde: ruleForm.valido_desde || undefined,
        valido_hasta: ruleForm.valido_hasta || undefined,
      }
      if (editingRule) {
        await api.commissions.rules.update(editingRule.id, payload)
        toast.success("Regla Actualizada", "Los cambios se aplicarán a las nuevas ventas")
      } else {
        await api.commissions.rules.create(payload)
        toast.success("Regla Creada", "La regla de comisión quedó activa")
      }
      setShowRuleModal(false)
      fetchData(periodo)
    } catch {
      toast.error("Error", "No se pudo guardar la regla de comisión")
    } finally {
      setSavingRule(false)
    }
  }

  const handleDeleteRule = async (r: CommissionRule) => {
    const ok = await confirm({
      title: "Eliminar Regla",
      message: `¿Eliminar la regla "${r.nombre}"?`,
      confirmText: "Eliminar",
      variant: "danger",
    })
    if (!ok) return
    try {
      await api.commissions.rules.delete(r.id)
      toast.success("Eliminada", "Regla eliminada")
      fetchData(periodo)
    } catch {
      toast.error("Error", "No se pudo eliminar la regla")
    }
  }

  // KPIs
  const kpis = useMemo(() => {
    const valid = commissions.filter(c => c.estado !== "anulada")
    const totalComisiones = valid.reduce((sum, c) => sum + Number(c.monto_comision || 0), 0)
    const pendientePago = valid.filter(c => c.estado !== "pagada" && c.estado !== "enviada_sueldok").reduce((sum, c) => sum + Number(c.monto_comision || 0), 0)
    const pagadas = valid.filter(c => c.estado === "pagada" || c.estado === "enviada_sueldok").reduce((sum, c) => sum + Number(c.monto_comision || 0), 0)
    const vendedoresActivos = summary.filter(s => s.total_comisiones > 0).length

    return { totalComisiones, pendientePago, pagadas, vendedoresActivos }
  }, [commissions, summary])

  const availableSectors = useMemo(() => {
    const set = new Set<string>()
    summary.forEach(s => { if (s.sector) set.add(s.sector) })
    commissions.forEach((c: any) => { if (c.sector) set.add(c.sector) })
    return Array.from(set).sort()
  }, [summary, commissions])

  const filteredSummary = useMemo(() => {
    return summary.filter(s => {
      if (sectorFilter !== "todos" && (s.sector || "General") !== sectorFilter) return false
      if (search.trim() && !(s.vendedor_nombre || "").toLowerCase().includes(search.trim().toLowerCase())) return false
      return true
    })
  }, [summary, sectorFilter, search])

  const filteredCommissions = useMemo(() => {
    return commissions.filter((c: any) => {
      if (sectorFilter !== "todos" && (c.sector || "General") !== sectorFilter) return false
      if (statusFilter === "pendiente" && c.estado === "pagada") return false
      if (statusFilter === "pagada" && c.estado !== "pagada") return false
      if (search.trim()) {
        const q = search.trim().toLowerCase()
        const hay = `${c.vendedor_nombre || ""} ${c.sale_numero || ""} ${c.sector || ""}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [commissions, sectorFilter, statusFilter, search])

  const pendingForSelectedSector = useMemo(() => {
    return filteredSummary.reduce((sum, s) => sum + Number(s.pendiente_pago || 0), 0)
  }, [filteredSummary])

  const handlePayCommission = async (id: string) => {
    setPayingId(id)
    try {
      await api.commissions.pay(id)
      toast.success("Comisión Pagada", "Se registró el pago de la comisión")
      fetchData()
    } catch {
      toast.error("Error", "No se pudo registrar el pago")
    } finally {
      setPayingId(null)
    }
  }

  const handlePayBatch = async (opts: { sector?: string; vendedor_id?: string; label: string; monto: number }) => {
    if (opts.monto <= 0) return
    const ok = await confirm({
      title: "Confirmar Pago de Comisiones",
      message: `¿Registrar el pago de todas las comisiones pendientes de ${opts.label} por ${formatPYG(opts.monto)}?`,
      confirmText: "Confirmar Pago",
      variant: "info",
    })
    if (!ok) return

    setPayingBatch(true)
    try {
      const token = localStorage.getItem("access_token")
      const res = await fetch(`${API_BASE}/v1/companies/${COMPANY_ID}/commissions/pay-batch`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          ...(opts.sector ? { sector: opts.sector } : {}),
          ...(opts.vendedor_id ? { vendedor_id: opts.vendedor_id } : {}),
        }),
      })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      toast.success("Pago Registrado", `Se pagaron ${data.pagadas || 0} comisiones por ${formatPYG(data.monto_total || 0)}`)
      fetchData()
    } catch {
      toast.error("Error", "No se pudo procesar el pago agrupado de comisiones")
    } finally {
      setPayingBatch(false)
    }
  }

  return (
    <div className="space-y-6 animate-fade-in-up pb-16">
      {/* 🌟 LUXURY COMMAND DECK HEADER */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-amber-950/90 text-white p-7 border border-amber-500/20 shadow-2xl shadow-amber-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-amber-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-1/3 -mb-20 w-60 h-60 bg-orange-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-amber-600 to-orange-500 border border-amber-400/30 text-white flex items-center justify-center shadow-lg shadow-amber-500/25">
                  <Award className="w-7 h-7" />
                </div>
                <span className="absolute -bottom-1 -right-1 flex h-4 w-4">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-4 w-4 bg-amber-500 border-2 border-slate-950"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="text-[10px] font-extrabold tracking-widest text-amber-400 uppercase bg-amber-500/10 px-2.5 py-0.5 rounded-md border border-amber-500/20">
                    INCENTIVOS & METAS · COMISIONES DE VENTA
                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-orange-500/20 text-orange-300 border border-orange-500/30">
                    <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
                    {kpis.vendedoresActivos} Vendedores / Cajeros con Comisión
                  </span>
                </div>
                <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                  Comisiones por Ventas & Rendimiento
                </h1>
                <p className="text-xs text-slate-400 font-medium mt-0.5">
                  Reglas de incentivos, liquidación automática por ticket y control de comisiones pendientes de pago
                </p>
              </div>
            </div>

            {/* Micro pills de estado */}
            <div className="flex items-center gap-2.5 pt-1 text-[11px] text-slate-300 flex-wrap">
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono">
                🏢 Extra Supermercado (Central)
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-amber-400">
                💰 Pendiente: {formatPYG(kpis.pendientePago)}
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-emerald-400">
                ✅ Pagadas: {formatPYG(kpis.pagadas)}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5 self-start lg:self-auto flex-wrap">
            <input
              type="month"
              value={periodo}
              onChange={(e) => setPeriodo(e.target.value || currentPeriodoPY())}
              aria-label="Período"
              className="px-3 py-2 rounded-xl text-xs font-bold text-white bg-slate-800/90 border border-slate-700 focus:outline-none focus:ring-2 focus:ring-amber-400"
            />
            <button
              onClick={handleRefresh}
              disabled={refreshing}
              className="px-4 py-2.5 rounded-xl text-xs font-bold text-slate-300 hover:text-white bg-slate-800/80 hover:bg-slate-750 border border-slate-700/80 backdrop-blur-md transition flex items-center gap-2 shadow-sm"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`} />
              Recargar
            </button>

            <button
              onClick={handleExportSueldok}
              disabled={exportingSueldok || kpis.pendientePago <= 0}
              className="px-4 py-2.5 rounded-xl text-xs font-bold text-emerald-200 hover:text-white bg-emerald-900/60 hover:bg-emerald-800/80 border border-emerald-500/40 disabled:opacity-50 transition flex items-center gap-2 shadow-sm"
            >
              {exportingSueldok ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
              Enviar a SueldOK
            </button>

            <button
              onClick={handleCalculateBatch}
              disabled={calculating}
              className="px-5 py-2.5 rounded-xl text-xs font-bold text-slate-950 bg-gradient-to-r from-amber-400 to-orange-300 hover:from-amber-300 hover:to-orange-200 transition shadow-lg shadow-amber-500/25 flex items-center gap-2"
            >
              {calculating ? <Loader2 className="w-4 h-4 animate-spin" /> : <Zap className="w-4 h-4" />}
              Liquidar Caja/Tickets
            </button>
          </div>
        </div>

        {/* 📊 BARRA DE KPIS EJECUTIVOS */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mt-6 pt-6 border-t border-slate-800/80">
          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Total Comisiones</span>
              <span className="text-[10px] font-bold text-amber-400">Generado</span>
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-amber-400">
              {formatPYG(kpis.totalComisiones)}
            </p>
            <p className="text-[11px] text-slate-400">Histórico de incentivos</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Pendiente de Pago</span>
              <span className="text-[10px] font-bold text-rose-400">A liquidar</span>
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-rose-400">
              {formatPYG(kpis.pendientePago)}
            </p>
            <p className="text-[11px] text-slate-400">A liquidar a vendedores</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Comisiones Pagadas</span>
              <span className="text-[10px] font-bold text-emerald-400">Cancelado</span>
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-emerald-400">
              {formatPYG(kpis.pagadas)}
            </p>
            <p className="text-[11px] text-slate-400">Pagos completados</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Vendedores Activos</span>
              <span className="text-[10px] font-mono text-blue-400">Equipo</span>
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-blue-300">
              {kpis.vendedoresActivos}
            </p>
            <p className="text-[11px] text-slate-400">Cajeros y comisionistas</p>
          </div>
        </div>
      </div>

      {/* 🧭 NAVEGACIÓN GLASSMORPHISM POR PESTAÑAS */}
      <div className="bg-slate-100 dark:bg-slate-800/80 backdrop-blur-md p-1.5 rounded-2xl border border-slate-200 dark:border-slate-700/80 flex flex-wrap gap-1.5 shadow-sm">
        {[
          { id: "sections", label: "Metas por Sección", icon: Target, count: sectionsTracking.length },
          { id: "cashier_products", label: "Productos en Caja", icon: Package, count: cashierProducts.length },
          { id: "summary", label: "Resumen por Vendedor / Cajero", icon: Users, count: summary.length },
          { id: "commissions", label: "Historial de Comisiones", icon: FileText, count: commissions.length },
          { id: "rules", label: "Reglas de Comisión", icon: Percent, count: rules.length },
        ].map((t) => {
          const Icon = t.icon
          const active = activeTab === t.id
          return (
            <button
              key={t.id}
              onClick={() => setActiveTab(t.id as any)}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold whitespace-nowrap transition-all ${
                active
                  ? "bg-white dark:bg-slate-900 text-amber-600 dark:text-amber-400 shadow-sm ring-1 ring-slate-200 dark:ring-slate-700 font-extrabold"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-white/50 dark:hover:bg-slate-800"
              }`}
            >
              <Icon className="w-4 h-4" />
              <span>{t.label}</span>
              <span className={`px-1.5 py-0.5 rounded-full text-[10px] font-extrabold ${
                active ? "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300" : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300"
              }`}>
                {t.count}
              </span>
            </button>
          )
        })}
      </div>

      {/* ══════════════════════ TAB: METAS POR SECCIÓN ══════════════════════ */}
      {activeTab === "sections" && (
        <div className="space-y-4">
          <div className="bg-white dark:bg-slate-900 p-4 rounded-3xl border border-slate-200 dark:border-slate-800 shadow-sm flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-extrabold text-slate-900 dark:text-white">
                Seguimiento de Ventas, Rentabilidad y Metas por Sección ({periodo})
              </h2>
              <p className="text-xs text-slate-500">
                Configurá la meta de venta, rentabilidad mínima %, escalas de cumplimiento y equipo responsable por sección.
              </p>
            </div>
            <button
              onClick={() => handleCalculateSections()}
              disabled={calculatingSections}
              className="px-4 py-2.5 rounded-2xl bg-amber-600 hover:bg-amber-700 disabled:opacity-50 text-white font-extrabold text-xs flex items-center gap-2 shadow-md shadow-amber-500/20"
            >
              {calculatingSections ? <Loader2 className="w-4 h-4 animate-spin" /> : <Zap className="w-4 h-4" />}
              Generar Comisiones de Sección ({periodo})
            </button>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {loading ? (
              <div className="col-span-full p-12 text-center text-slate-400 bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800">
                <Loader2 className="w-6 h-6 animate-spin mx-auto mb-2 text-amber-500" />
                Cargando métricas por sección...
              </div>
            ) : sectionsTracking.length === 0 ? (
              <div className="col-span-full p-12 text-center text-slate-400 bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800">
                No hay secciones activas registradas en Productos.
              </div>
            ) : (
              sectionsTracking.map((sec) => {
                const pctBar = Math.min(100, Math.max(0, sec.cumplimiento_venta_pct || 0))
                return (
                  <div key={sec.section_id} className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl p-5 shadow-sm space-y-4">
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <div className="flex items-center gap-2 flex-wrap">
                          <h3 className="text-base font-black text-slate-900 dark:text-white">{sec.section_nombre}</h3>
                          {sec.ya_calculada ? (
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-500/10 text-emerald-600 border border-emerald-500/20">
                              Liquidada ({sec.estado_liquidacion})
                            </span>
                          ) : sec.configurado ? (
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-blue-500/10 text-blue-600 border border-blue-500/20">
                              Meta Configurada
                            </span>
                          ) : (
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-slate-100 dark:bg-slate-800 text-slate-500">
                              Sin Meta
                            </span>
                          )}
                        </div>
                        <p className="text-[11px] text-slate-500 mt-0.5">
                          {sec.tickets} tickets · Utilidad Bruta: <span className="font-mono font-bold text-slate-700 dark:text-slate-300 whitespace-nowrap">{formatPYG(sec.utilidad_bruta)}</span>
                        </p>
                      </div>
                      <button
                        onClick={() => openSectionConfigModal(sec)}
                        className="px-3 py-1.5 rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200 flex items-center gap-1.5"
                      >
                        <Edit className="w-3.5 h-3.5" />
                        Configurar
                      </button>
                    </div>

                    <div className="grid grid-cols-3 gap-3 text-xs">
                      <div className="bg-slate-50 dark:bg-slate-800/60 p-3 rounded-2xl">
                        <span className="text-[10px] font-bold text-slate-400 uppercase">Venta Real / Meta</span>
                        <p className="font-mono font-black text-slate-900 dark:text-white whitespace-nowrap mt-0.5">{formatPYG(sec.venta_neta)}</p>
                        <p className="text-[11px] text-slate-500 font-mono whitespace-nowrap">Meta: {formatPYG(sec.meta_venta)}</p>
                      </div>
                      <div className="bg-slate-50 dark:bg-slate-800/60 p-3 rounded-2xl">
                        <span className="text-[10px] font-bold text-slate-400 uppercase">Rentabilidad</span>
                        <p className={`font-mono font-black mt-0.5 ${sec.cumplimiento_rentabilidad ? "text-emerald-600" : "text-rose-500"}`}>
                          {sec.rentabilidad_pct.toFixed(1)}%
                        </p>
                        <p className="text-[11px] text-slate-500">Mín: {sec.meta_rentabilidad_pct.toFixed(1)}%</p>
                      </div>
                      <div className="bg-slate-50 dark:bg-slate-800/60 p-3 rounded-2xl">
                        <span className="text-[10px] font-bold text-slate-400 uppercase">Comisión Est.</span>
                        <p className="font-mono font-black text-amber-600 dark:text-amber-400 whitespace-nowrap mt-0.5">{formatPYG(sec.comision_total_estimada)}</p>
                        <p className="text-[11px] text-slate-500">Tramo: {sec.tramo_comision_pct}%</p>
                      </div>
                    </div>

                    <div>
                      <div className="flex justify-between text-[11px] font-bold mb-1">
                        <span className="text-slate-500">Cumplimiento de Venta</span>
                        <span className="font-mono text-slate-800 dark:text-slate-200">{sec.cumplimiento_venta_pct.toFixed(1)}%</span>
                      </div>
                      <div className="w-full h-2 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                        <div
                          className={`h-full rounded-full transition-all ${sec.comision_total_estimada > 0 ? "bg-emerald-500" : "bg-amber-500"}`}
                          style={{ width: `${pctBar}%` }}
                        />
                      </div>
                    </div>

                    {sec.members.length > 0 && (
                      <div className="pt-2 border-t border-slate-100 dark:border-slate-800 space-y-1.5">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Equipo & Reparto</span>
                        <div className="flex flex-wrap gap-2">
                          {sec.members.map((m) => (
                            <span key={m.user_id} className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-slate-100 dark:bg-slate-800 text-[11px] font-semibold text-slate-700 dark:text-slate-200">
                              <span>{m.nombre || "Usuario"}</span>
                              <span className="text-slate-400">({m.porcentaje_reparto}%)</span>
                              <span className="font-mono font-bold text-amber-600 dark:text-amber-400 whitespace-nowrap">
                                {formatPYG(m.monto_estimado || 0)}
                              </span>
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )
              })
            )}
          </div>
        </div>
      )}

      {/* ══════════════════════ TAB: PRODUCTOS EN CAJA (TELEBINGO, ETC.) ══════════════════════ */}
      {activeTab === "cashier_products" && (
        <div className="space-y-4">
          <div className="bg-white dark:bg-slate-900 p-4 rounded-3xl border border-slate-200 dark:border-slate-800 shadow-sm flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-extrabold text-slate-900 dark:text-white">
                Comisiones Fijas por Producto en Caja ({periodo})
              </h2>
              <p className="text-xs text-slate-500">
                Monto fijo modificable por unidad vendida (ej. Telebingo). Se acredita a la cajera y se revierte si el ticket se anula.
              </p>
            </div>
            <button
              onClick={() => openCreateRuleModal("monto_fijo_producto")}
              className="px-4 py-2.5 rounded-2xl bg-amber-600 hover:bg-amber-700 text-white font-extrabold text-xs flex items-center gap-2 shadow-md shadow-amber-500/20"
            >
              <Plus className="w-4 h-4" />
              Nuevo Producto con Monto Fijo
            </button>
          </div>

          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl overflow-hidden shadow-sm">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 dark:bg-slate-800/80 uppercase text-[10px] font-black tracking-wider text-slate-400 border-b border-slate-200 dark:border-slate-800">
                  <tr>
                    <th className="p-4">Cajera</th>
                    <th className="p-4">Producto</th>
                    <th className="p-4 text-right">Unidades</th>
                    <th className="p-4 text-right">Monto Fijo Actual</th>
                    <th className="p-4 text-right">Total Generado</th>
                    <th className="p-4 text-right">Pendiente</th>
                    <th className="p-4 text-center">Acciones</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-medium">
                  {cashierProducts.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="p-12 text-center text-slate-400">
                        No hay comisiones de productos en caja registradas para {periodo}. Configurá un producto (ej. Telebingo) y ejecutá "Liquidar Caja/Tickets".
                      </td>
                    </tr>
                  ) : (
                    cashierProducts.map((row, idx) => {
                      const matchingRule = rules.find(r => r.id === row.rule_id)
                      return (
                        <tr key={`${row.vendedor_id}-${row.product_id}-${idx}`} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40">
                          <td className="p-4 font-bold text-slate-900 dark:text-white">{row.cajera_nombre}</td>
                          <td className="p-4 font-semibold text-slate-700 dark:text-slate-300">{row.producto_nombre}</td>
                          <td className="p-4 text-right font-mono font-bold">{row.unidades}</td>
                          <td className="p-4 text-right font-mono font-bold text-blue-600 dark:text-blue-400 whitespace-nowrap">
                            {formatPYG(row.monto_fijo_actual)}
                          </td>
                          <td className="p-4 text-right font-mono font-black text-amber-600 dark:text-amber-400 whitespace-nowrap">
                            {formatPYG(row.total_comision)}
                          </td>
                          <td className="p-4 text-right font-mono font-bold text-rose-500 whitespace-nowrap">
                            {formatPYG(row.pendiente_pago)}
                          </td>
                          <td className="p-4 text-center">
                            <div className="flex items-center justify-center gap-2">
                              {matchingRule && (
                                <button
                                  onClick={() => openEditRuleModal(matchingRule)}
                                  className="px-2.5 py-1 rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-200 font-bold text-[11px]"
                                >
                                  Editar Monto
                                </button>
                              )}
                              {row.pendiente_pago > 0 && row.vendedor_id && (
                                <button
                                  onClick={() =>
                                    handlePayBatch({
                                      vendedor_id: row.vendedor_id!,
                                      label: `${row.cajera_nombre} (${row.producto_nombre})`,
                                      monto: row.pendiente_pago,
                                    })
                                  }
                                  disabled={payingBatch}
                                  className="px-3 py-1 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-[11px]"
                                >
                                  Pagar
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* 🔍 FILTRO POR SECTOR Y BÚSQUEDA (Resumen y Listado) */}
      {(activeTab === "summary" || activeTab === "commissions") && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl p-4 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                value={search}
                onChange={e => setSearch(e.target.value)}
                placeholder="Buscar vendedor o comprobante..."
                className="pl-9 pr-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-xs w-60 focus:outline-none focus:ring-2 focus:ring-amber-500/30"
              />
            </div>

            <div className="flex items-center gap-2">
              <Filter className="w-3.5 h-3.5 text-slate-400" />
              <select
                value={sectorFilter}
                onChange={e => setSectorFilter(e.target.value)}
                className="px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-amber-500/30"
              >
                <option value="todos">Todos los Sectores</option>
                {availableSectors.map(sec => (
                  <option key={sec} value={sec}>{sec}</option>
                ))}
              </select>
            </div>

            {activeTab === "commissions" && (
              <select
                value={statusFilter}
                onChange={e => setStatusFilter(e.target.value)}
                className="px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-amber-500/30"
              >
                <option value="todos">Todos los Estados</option>
                <option value="pendiente">Pendientes</option>
                <option value="pagada">Pagadas</option>
              </select>
            )}
          </div>

          {pendingForSelectedSector > 0 && (
            <button
              onClick={() =>
                handlePayBatch({
                  sector: sectorFilter !== "todos" ? sectorFilter : undefined,
                  label: sectorFilter !== "todos" ? `sector ${sectorFilter}` : "todos los sectores",
                  monto: pendingForSelectedSector,
                })
              }
              disabled={payingBatch}
              className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-extrabold flex items-center gap-2 shadow-sm transition self-start md:self-auto"
            >
              {payingBatch ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle className="w-3.5 h-3.5" />}
              <span>
                {sectorFilter !== "todos" ? `Pagar Sector (${sectorFilter})` : "Pagar Todas las Pendientes"} · {formatPYG(pendingForSelectedSector)}
              </span>
            </button>
          )}
        </div>
      )}

      {/* ══════════════════════ TAB 1: RESUMEN POR VENDEDOR ══════════════════════ */}
      {activeTab === "summary" && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl overflow-hidden shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800/80 uppercase text-[10px] font-black tracking-wider text-slate-400 border-b border-slate-200 dark:border-slate-800">
                <tr>
                  <th className="p-4">Vendedor / Cajero</th>
                  <th className="p-4">Sector</th>
                  <th className="p-4 text-center">Operaciones</th>
                  <th className="p-4 text-right">Total Ventas</th>
                  <th className="p-4 text-right">Comisión Acumulada</th>
                  <th className="p-4 text-right">Pendiente Pago</th>
                  <th className="p-4 text-center">Rendimiento</th>
                  <th className="p-4 text-center">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-medium">
                {loading ? (
                  <tr>
                    <td colSpan={8} className="p-12 text-center text-slate-400">
                      <Loader2 className="w-6 h-6 animate-spin mx-auto mb-2 text-amber-500" />
                      <span>Cargando comisiones por vendedor...</span>
                    </td>
                  </tr>
                ) : filteredSummary.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="p-12 text-center text-slate-400">
                      No hay datos de comisiones acumuladas.
                    </td>
                  </tr>
                ) : (
                  filteredSummary.map((s, idx) => (
                    <tr key={idx} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors">
                      <td className="p-4 font-bold text-slate-900 dark:text-white">
                        {s.vendedor_nombre || "Vendedor General"}
                      </td>
                      <td className="p-4">
                        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border border-indigo-500/20 whitespace-nowrap">
                          {s.sector || "General"}
                        </span>
                      </td>
                      <td className="p-4 text-center font-mono text-slate-600 dark:text-slate-300">
                        {s.cantidad_operaciones}
                      </td>
                      <td className="p-4 text-right font-mono font-bold text-slate-800 dark:text-slate-200">
                        {formatPYG(s.total_ventas)}
                      </td>
                      <td className="p-4 text-right font-mono font-black text-amber-600 dark:text-amber-400">
                        {formatPYG(s.total_comisiones)}
                      </td>
                      <td className="p-4 text-right font-mono font-black text-rose-600 dark:text-rose-400">
                        {formatPYG(s.pendiente_pago)}
                      </td>
                      <td className="p-4 text-center">
                        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20">
                          {s.total_ventas > 0 ? `${((s.total_comisiones / s.total_ventas) * 100).toFixed(1)}% tasa efec.` : "—"}
                        </span>
                      </td>
                      <td className="p-4 text-center">
                        {s.pendiente_pago > 0 && s.vendedor_id && (
                          <button
                            onClick={() =>
                              handlePayBatch({
                                vendedor_id: s.vendedor_id!,
                                label: `${s.vendedor_nombre} (${s.sector || "General"})`,
                                monto: s.pendiente_pago,
                              })
                            }
                            disabled={payingBatch}
                            className="px-3 py-1 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-[11px] shadow-sm transition whitespace-nowrap"
                          >
                            Pagar
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ══════════════════════ TAB 2: HISTORIAL DE COMISIONES ══════════════════════ */}
      {activeTab === "commissions" && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl overflow-hidden shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800/80 uppercase text-[10px] font-black tracking-wider text-slate-400 border-b border-slate-200 dark:border-slate-800">
                <tr>
                  <th className="p-4">Fecha</th>
                  <th className="p-4">Comprobante</th>
                  <th className="p-4">Vendedor</th>
                  <th className="p-4">Sector</th>
                  <th className="p-4 text-right">Venta Base</th>
                  <th className="p-4 text-center">Tasa</th>
                  <th className="p-4 text-right">Comisión</th>
                  <th className="p-4 text-center">Estado</th>
                  <th className="p-4 text-center">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-medium">
                {loading ? (
                  <tr>
                    <td colSpan={9} className="p-12 text-center text-slate-400">
                      <Loader2 className="w-6 h-6 animate-spin mx-auto mb-2 text-amber-500" />
                      <span>Cargando historial de comisiones...</span>
                    </td>
                  </tr>
                ) : filteredCommissions.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="p-12 text-center text-slate-400">
                      No hay comisiones registradas.
                    </td>
                  </tr>
                ) : (
                  filteredCommissions.map((c) => (
                    <tr key={c.id} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors">
                      <td className="p-4 text-slate-500 font-mono text-[11px]">{formatDate((c as any).created_at || (c as any).fecha)}</td>
                      <td className="p-4 font-mono font-bold text-blue-600 dark:text-blue-400">#{(c as any).sale_numero || (c as any).sale?.numero || c.sale_id?.slice(0, 8)}</td>
                      <td className="p-4 font-bold text-slate-900 dark:text-white">{(c as any).vendedor?.nombre || (c as any).vendedor_nombre || "Vendedor"}</td>
                      <td className="p-4">
                        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border border-indigo-500/20 whitespace-nowrap">
                          {(c as any).sector || "General"}
                        </span>
                      </td>
                      <td className="p-4 text-right font-mono font-bold text-slate-800 dark:text-slate-200">{formatPYG(Number((c as any).base_calculo ?? (c as any).monto_base ?? 0))}</td>
                      <td className="p-4 text-center font-mono font-bold text-slate-600 dark:text-slate-400">{(c as any).porcentaje ?? (c as any).porcentaje_aplicado ?? 1.5}%</td>
                      <td className="p-4 text-right font-mono font-black text-amber-600 dark:text-amber-400">{formatPYG(Number(c.monto_comision || 0))}</td>
                      <td className="p-4 text-center">
                        <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold ${
                          c.estado === "pagada"
                            ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20"
                            : "bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20"
                        }`}>
                          {c.estado === "pagada" ? "Pagada" : "Pendiente"}
                        </span>
                      </td>
                      <td className="p-4 text-center">
                        {c.estado !== "pagada" && (
                          <button
                            onClick={() => handlePayCommission(c.id)}
                            disabled={payingId === c.id}
                            className="px-3 py-1 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-[11px] shadow-sm transition"
                          >
                            {payingId === c.id ? <Loader2 className="w-3 h-3 animate-spin" /> : "Pagar"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ══════════════════════ TAB 3: REGLAS DE COMISIÓN ══════════════════════ */}
      {activeTab === "rules" && (
        <div className="space-y-4">
          <div className="bg-white dark:bg-slate-900 p-4 rounded-3xl border border-slate-200 dark:border-slate-800 shadow-sm flex flex-wrap items-center justify-between gap-2">
            <button
              onClick={() => openCreateRuleModal("porcentaje")}
              className="px-5 py-2.5 rounded-2xl bg-amber-600 hover:bg-amber-700 text-white font-extrabold text-xs flex items-center gap-2 shadow-md shadow-amber-500/20"
            >
              <Plus className="w-4 h-4" />
              Nueva Regla de Comisión
            </button>
            <button
              onClick={() => openCreateRuleModal("monto_fijo_producto")}
              className="px-5 py-2.5 rounded-2xl bg-slate-800 hover:bg-slate-700 text-white font-extrabold text-xs flex items-center gap-2"
            >
              <Package className="w-4 h-4" />
              Nueva Regla Producto en Caja (Telebingo)
            </button>
          </div>

          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl overflow-hidden shadow-sm">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 dark:bg-slate-800/80 uppercase text-[10px] font-black tracking-wider text-slate-400 border-b border-slate-200 dark:border-slate-800">
                  <tr>
                    <th className="p-4">Regla</th>
                    <th className="p-4">Vendedor / Alcance</th>
                    <th className="p-4 text-center">Tipo</th>
                    <th className="p-4 text-right">Valor</th>
                    <th className="p-4 text-center">Estado</th>
                    <th className="p-4 text-center">Acciones</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-medium">
                  {rules.map((r) => (
                    <tr key={r.id} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40">
                      <td className="p-4 font-bold text-slate-900 dark:text-white">{r.nombre}</td>
                      <td className="p-4 text-slate-500">{r.vendedor_nombre || (r.vendedor_id ? "Vendedor Asignado" : "General (Todos los cajeros)")}</td>
                      <td className="p-4 text-center uppercase text-[10px] font-mono">
                        {r.tipo === "monto_fijo_producto" ? "Monto Fijo / Producto" : r.tipo}
                      </td>
                      <td className="p-4 text-right font-mono font-black text-amber-600 dark:text-amber-400 whitespace-nowrap">
                        {r.tipo === "monto_fijo_producto" ? `${formatPYG(r.monto_fijo || 0)} / u.` : `${r.porcentaje}%`}
                      </td>
                      <td className="p-4 text-center">
                        <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold ${r.activo !== false ? "bg-emerald-500/10 text-emerald-600" : "bg-slate-200 text-slate-500"}`}>
                          {r.activo !== false ? "Activa" : "Inactiva"}
                        </span>
                      </td>
                      <td className="p-4 text-center">
                        <div className="flex items-center justify-center gap-2">
                          <button
                            onClick={() => openEditRuleModal(r)}
                            className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-600 dark:text-slate-300"
                            title="Editar regla"
                          >
                            <Edit className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleDeleteRule(r)}
                            className="p-1.5 rounded-lg hover:bg-rose-50 dark:hover:bg-rose-950 text-rose-500"
                            title="Eliminar regla"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ══════════════════════ MODAL: CONFIGURAR META Y EQUIPO DE SECCIÓN ══════════════════════ */}
      {showSectionModal && editingSection && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
            <div className="shrink-0 px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
              <div>
                <h3 className="text-base font-black text-slate-900 dark:text-white">
                  Parámetros de Sección: {editingSection.section_nombre}
                </h3>
                <p className="text-xs text-slate-500">Meta mensual, rentabilidad mínima, escalas y reparto de comisión</p>
              </div>
              <button onClick={() => setShowSectionModal(false)} className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-6 space-y-5 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Meta de Venta Mensual</label>
                  <CurrencyInput
                    value={sectionForm.meta_venta}
                    onChangeValue={(num) => setSectionForm({ ...sectionForm, meta_venta: num })}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 font-mono font-bold"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Rentabilidad Mínima (%)</label>
                  <input
                    type="number"
                    step="0.5"
                    min="0"
                    max="100"
                    value={sectionForm.meta_rentabilidad_pct}
                    onChange={(e) => setSectionForm({ ...sectionForm, meta_rentabilidad_pct: Number(e.target.value || 0) })}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 font-mono font-bold"
                  />
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-extrabold text-slate-800 dark:text-slate-200">Escalas de Cumplimiento (% Venta → % Comisión)</span>
                  <button
                    type="button"
                    onClick={() => setSectionForm({ ...sectionForm, escalas: [...sectionForm.escalas, { min_cumplimiento_pct: 100, porcentaje_comision: 1 }] })}
                    className="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 font-bold text-[11px]"
                  >
                    + Tramo
                  </button>
                </div>
                <div className="space-y-2">
                  {sectionForm.escalas.map((esc, i) => (
                    <div key={i} className="grid grid-cols-5 gap-2 items-center">
                      <div className="col-span-2">
                        <input
                          type="number"
                          min="0"
                          value={esc.min_cumplimiento_pct}
                          onChange={(e) => {
                            const next = [...sectionForm.escalas]
                            next[i] = { ...next[i], min_cumplimiento_pct: Number(e.target.value || 0) }
                            setSectionForm({ ...sectionForm, escalas: next })
                          }}
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 font-mono"
                          placeholder="% Meta"
                        />
                      </div>
                      <div className="col-span-2">
                        <input
                          type="number"
                          step="0.1"
                          min="0"
                          max="100"
                          value={esc.porcentaje_comision}
                          onChange={(e) => {
                            const next = [...sectionForm.escalas]
                            next[i] = { ...next[i], porcentaje_comision: Number(e.target.value || 0) }
                            setSectionForm({ ...sectionForm, escalas: next })
                          }}
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 font-mono"
                          placeholder="% Comisión"
                        />
                      </div>
                      <button
                        type="button"
                        onClick={() => setSectionForm({ ...sectionForm, escalas: sectionForm.escalas.filter((_, idx) => idx !== i) })}
                        className="p-1.5 rounded-lg text-rose-500 hover:bg-rose-50 dark:hover:bg-rose-950 justify-self-center"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-extrabold text-slate-800 dark:text-slate-200">Responsables y Escala de Reparto (Máx. 100%)</span>
                  <button
                    type="button"
                    onClick={() => {
                      const firstUser = users[0]?.id || ""
                      setSectionForm({
                        ...sectionForm,
                        members: [...sectionForm.members, { user_id: firstUser, rol_en_seccion: "Responsable", porcentaje_reparto: 100 }],
                      })
                    }}
                    className="px-2.5 py-1 rounded-lg bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-300 font-bold text-[11px]"
                  >
                    + Asignar Responsable
                  </button>
                </div>
                {sectionForm.members.map((m, i) => (
                  <div key={i} className="grid grid-cols-12 gap-2 items-center">
                    <select
                      value={m.user_id}
                      onChange={(e) => {
                        const next = [...sectionForm.members]
                        next[i] = { ...next[i], user_id: e.target.value }
                        setSectionForm({ ...sectionForm, members: next })
                      }}
                      className="col-span-5 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
                    >
                      {users.map(u => (
                        <option key={u.id} value={u.id}>{u.nombre}</option>
                      ))}
                    </select>
                    <input
                      type="text"
                      value={m.rol_en_seccion}
                      onChange={(e) => {
                        const next = [...sectionForm.members]
                        next[i] = { ...next[i], rol_en_seccion: e.target.value }
                        setSectionForm({ ...sectionForm, members: next })
                      }}
                      className="col-span-4 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
                      placeholder="Rol (ej. Encargado)"
                    />
                    <input
                      type="number"
                      min="1"
                      max="100"
                      value={m.porcentaje_reparto}
                      onChange={(e) => {
                        const next = [...sectionForm.members]
                        next[i] = { ...next[i], porcentaje_reparto: Number(e.target.value || 0) }
                        setSectionForm({ ...sectionForm, members: next })
                      }}
                      className="col-span-2 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 font-mono"
                      placeholder="%"
                    />
                    <button
                      type="button"
                      onClick={() => setSectionForm({ ...sectionForm, members: sectionForm.members.filter((_, idx) => idx !== i) })}
                      className="col-span-1 p-1.5 rounded-lg text-rose-500 hover:bg-rose-50 justify-self-center"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            </div>

            <div className="shrink-0 px-6 py-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex justify-end gap-2">
              <button
                onClick={() => setShowSectionModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-800"
              >
                Cancelar
              </button>
              <button
                onClick={handleSaveSectionConfig}
                disabled={savingSection}
                className="px-5 py-2 rounded-xl text-xs font-extrabold bg-amber-600 hover:bg-amber-700 text-white flex items-center gap-2"
              >
                {savingSection && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                Guardar Configuración
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ══════════════════════ MODAL: CREAR / EDITAR REGLA DE COMISIÓN ══════════════════════ */}
      {showRuleModal && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-lg max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
            <div className="shrink-0 px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
              <h3 className="text-base font-black text-slate-900 dark:text-white">
                {editingRule ? "Editar Regla de Comisión" : "Nueva Regla de Comisión"}
              </h3>
              <button onClick={() => setShowRuleModal(false)} className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-6 space-y-4 text-xs">
              <div>
                <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Nombre de la Regla</label>
                <input
                  type="text"
                  value={ruleForm.nombre}
                  onChange={(e) => setRuleForm({ ...ruleForm, nombre: e.target.value })}
                  placeholder="Ej. Comisión Telebingo Cajeras"
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Tipo</label>
                  <select
                    value={ruleForm.tipo}
                    onChange={(e) => setRuleForm({ ...ruleForm, tipo: e.target.value })}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
                  >
                    <option value="porcentaje">Porcentaje sobre Venta</option>
                    <option value="monto_fijo_producto">Monto Fijo por Producto (Caja)</option>
                  </select>
                </div>

                {ruleForm.tipo === "monto_fijo_producto" ? (
                  <div>
                    <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Monto Fijo por Unidad</label>
                    <CurrencyInput
                      value={ruleForm.monto_fijo}
                      onChangeValue={(num) => setRuleForm({ ...ruleForm, monto_fijo: num })}
                      className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 font-mono font-bold"
                    />
                  </div>
                ) : (
                  <div>
                    <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Porcentaje (%)</label>
                    <input
                      type="number"
                      step="0.1"
                      min="0"
                      max="100"
                      value={ruleForm.porcentaje ?? 0}
                      onChange={(e) => setRuleForm({ ...ruleForm, porcentaje: Number(e.target.value || 0) })}
                      className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 font-mono font-bold"
                    />
                  </div>
                )}
              </div>

              {ruleForm.tipo === "monto_fijo_producto" && (
                <div className="space-y-2">
                  <label className="block font-bold text-slate-700 dark:text-slate-300">Productos Incluidos (ej. Telebingo)</label>
                  <ProductSearchPicker
                    selectedProduct={pickedProduct}
                    onSelect={(p) => {
                      setPickedProduct(p)
                      setRuleProductsMap((prev) => ({ ...prev, [p.id]: p.nombre }))
                      if (!ruleForm.producto_ids.includes(p.id)) {
                        setRuleForm({ ...ruleForm, producto_ids: [...ruleForm.producto_ids, p.id] })
                      }
                    }}
                    onClear={() => setPickedProduct(null)}
                    placeholder="Buscar Telebingo o producto de caja..."
                  />
                  {ruleForm.producto_ids.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {ruleForm.producto_ids.map((pid) => (
                        <span key={pid} className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-100 dark:bg-amber-950 text-amber-800 dark:text-amber-300 font-bold text-[11px]">
                          <span>{ruleProductsMap[pid] || pid.slice(0, 8)}</span>
                          <button
                            type="button"
                            onClick={() => setRuleForm({ ...ruleForm, producto_ids: ruleForm.producto_ids.filter(id => id !== pid) })}
                          >
                            <X className="w-3 h-3" />
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}

              <div>
                <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">Cajera / Vendedor (opcional)</label>
                <select
                  value={ruleForm.vendedor_id}
                  onChange={(e) => setRuleForm({ ...ruleForm, vendedor_id: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800"
                >
                  <option value="">Todos los cajeros / vendedores</option>
                  {users.map(u => (
                    <option key={u.id} value={u.id}>{u.nombre}</option>
                  ))}
                </select>
              </div>
            </div>

            <div className="shrink-0 px-6 py-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex justify-end gap-2">
              <button
                onClick={() => setShowRuleModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-800"
              >
                Cancelar
              </button>
              <button
                onClick={handleSaveRule}
                disabled={savingRule}
                className="px-5 py-2 rounded-xl text-xs font-extrabold bg-amber-600 hover:bg-amber-700 text-white flex items-center gap-2"
              >
                {savingRule && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                Guardar Regla
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
