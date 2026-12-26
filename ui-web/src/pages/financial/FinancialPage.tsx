import { Fragment, useState, useEffect, useMemo } from "react"
import Supplier360Modal from "../purchases/Supplier360Modal"
import CustomCashFlowView from "./CustomCashFlowView"
import { api, type SupplierInvoice, type Budget, type PaymentRun, type CashFlowProjection, type CashFlowDashboard, type FinancialDashboard, type BankAccount } from "../../api"
import { formatPYG, formatDate, getTodayAsuncion, getAsuncionDateStr } from "../../utils/format"
import { useToast } from "../../context/ToastContext"
import { useAuth } from "../../context/AuthContext"
import CurrencyInput from "../../components/CurrencyInput"
import SupplierSearchInput from "../../components/SupplierSearchInput"
import {
  Search, Plus, Loader2, DollarSign, Building2, Landmark, PiggyBank, TrendingUp,
  BarChart3, CheckCircle, XCircle, AlertTriangle, Receipt, FileText, Calendar, Clock,
  ArrowUpRight, ArrowDownRight, Eye, Trash2, CreditCard, Ban, FileSpreadsheet,
  FileDown, RefreshCw, Sparkles, Filter, ChevronRight, ChevronDown, CheckCircle2, AlertCircle,
  Layers, ShieldCheck, Check, Phone, ArrowRight, HelpCircle, Download,
  Upload, Paperclip, ExternalLink, Wallet, ArrowLeft, CheckSquare, Square,
  PackageMinus, Truck, Printer, Users, CheckCheck, FileCheck, CalendarClock,
  LayoutGrid, ListFilter, CornerDownRight, Handshake, Banknote, X, RotateCcw,
  Lock, ShieldAlert, Archive
} from "lucide-react"
import {
  AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
  ReferenceLine, BarChart, Bar, Legend, Cell, PieChart as RechartsPie, Pie
} from "recharts"

const FALLBACK_COMPANY_ID = "00000000-0000-0000-0000-000000000010"

type Tab = "dashboard" | "ap" | "pagos" | "cashflow" | "presupuestos" | "credit_notes"

export const FORMAS_PAGO_ACORDADAS_OPCIONES = [
  { id: "cheque_diferido", label: "Cheque Diferido", icon: "🧾" },
  { id: "cheque_al_dia", label: "Cheque al Día", icon: "💵" },
  { id: "transferencia_sipap", label: "Transferencia SIPAP", icon: "🏦" },
  { id: "efectivo", label: "Efectivo / Bóveda", icon: "💰" },
  { id: "fondo_fijo", label: "Fondo Fijo / Caja Chica", icon: "📦" },
]

export const TIPOS_ACUERDO_PAGO = [
  { id: "credito_factura", label: "Crédito contra Factura" },
  { id: "credito_cheque", label: "Crédito contra Cheque Diferido" },
  { id: "mixto", label: "Mixto (Factura + Cheque)" },
  { id: "contado", label: "Contado / Inmediato" },
  { id: "anticipado", label: "Anticipado" },
]

const MOTIVOS_NC = [
  { id: "devolucion_rotura", label: "Devolución por Rotura / Daño Físico", defaultImpact: "recuperacion_merma" },
  { id: "devolucion_vencimiento", label: "Devolución por Vencimiento / Caducidad", defaultImpact: "recuperacion_merma" },
  { id: "diferencia_precio", label: "Diferencia de Precio Pactado vs Facturado", defaultImpact: "otros_ingresos" },
  { id: "error_facturacion", label: "Error de Facturación / Ítems No Solicitados", defaultImpact: "otros_ingresos" },
  { id: "faltante_recepcion", label: "Faltante en Recepción de Mercadería", defaultImpact: "recuperacion_merma" },
  { id: "descuento_acordado", label: "Descuento Comercial Acordado a Posteriori", defaultImpact: "otros_ingresos" },
  { id: "flete_no_pactado", label: "Flete o Gasto No Pactado Reclamado", defaultImpact: "otros_ingresos" },
  { id: "bonificacion_volumen", label: "Bonificación / Rebaja por Volumen de Compra", defaultImpact: "otros_ingresos" },
]

const RUBROS_SUPERMERCADO = [
  { id: "carnes", label: "Carnicería & Aves", color: "#ef4444" },
  { id: "lacteos", label: "Lácteos & Fiambrería", color: "#3b82f6" },
  { id: "panificados", label: "Panadería & Confitería", color: "#f59e0b" },
  { id: "frutas", label: "Frutas & Verduras", color: "#10b981" },
  { id: "bebidas", label: "Bebidas & Licores", color: "#8b5cf6" },
  { id: "almacen", label: "Almacén Seco & Despensa", color: "#ec4899" },
  { id: "limpieza", label: "Limpieza & Perfumería", color: "#06b6d4" },
  { id: "otros", label: "Servicios & Otros", color: "#64748b" },
]

export default function FinancialPage() {
  const [tab, setTab] = useState<Tab>("dashboard")
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [dashboard, setDashboard] = useState<any>(null)
  const [invoices, setInvoices] = useState<SupplierInvoice[]>([])
  const [budgets, setBudgets] = useState<Budget[]>([])
  const [paymentRuns, setPaymentRuns] = useState<PaymentRun[]>([])
  const [cashFlow, setCashFlow] = useState<CashFlowProjection[]>([])
  const [cashFlowDashboard, setCashFlowDashboard] = useState<CashFlowDashboard | null>(null)
  const [cashFlowHorizonte, setCashFlowHorizonte] = useState<14 | 30 | 60 | 90>(30)
  const [cashFlowLoading, setCashFlowLoading] = useState(false)
  const [cashFlowSaldoBancario, setCashFlowSaldoBancario] = useState<number | null>(null)
  const [cashflowSubTab, setCashflowSubTab] = useState<"personalizado" | "estandar">("personalizado")
  const [customCashFlow, setCustomCashFlow] = useState<any>(null)
  const [customCashFlowLoading, setCustomCashFlowLoading] = useState(false)
  const [customDias, setCustomDias] = useState<number>(30)
  const [customColchon, setCustomColchon] = useState<number>(50_000_000)
  const [colchonModalOpen, setColchonModalOpen] = useState(false)
  const [colchonInputVal, setColchonInputVal] = useState<number>(50_000_000)
  const [alertConfig, setAlertConfig] = useState<{ activo: boolean; dias_horizonte: number; telefono: string | null } | null>(null)
  const [savingAlertConfig, setSavingAlertConfig] = useState(false)
  const [aging, setAging] = useState<any[]>([])
  const [creditNotes, setCreditNotes] = useState<any[]>([])
  const [supplierReturns, setSupplierReturns] = useState<any[]>([])
  const [paymentQueue, setPaymentQueue] = useState<any>(null)
  const [apApprovals, setApApprovals] = useState<any[]>([])
  const [banks, setBanks] = useState<BankAccount[]>([])
  const [funds, setFunds] = useState<any[]>([])
  const [supplierNcRequests, setSupplierNcRequests] = useState<any[]>([])

  const { user } = useAuth()
  const companyId = (user as any)?.company_id || FALLBACK_COMPANY_ID

  // Filtros y Búsqueda AP
  const [apViewMode, setApViewMode] = useState<"cards" | "table">("cards")
  const [selectedSupplierId, setSelectedSupplierId] = useState<string | null>(null)
  const [apSupplierSearch, setApSupplierSearch] = useState("")
  const [apSupplierFilter, setApSupplierFilter] = useState<"todos" | "con_vencidas" | "con_cheques_diferidos" | "con_nc" | "con_devoluciones">("todos")
  const [apSupplierSort, setApSupplierSort] = useState<"deuda_desc" | "facturas_deuda_desc" | "cheques_desc" | "vencimiento_asc" | "nombre_asc" | "facturas_desc">("deuda_desc")
  const [selectedOpInvoiceIds, setSelectedOpInvoiceIds] = useState<Set<string>>(new Set())
  const [selectedOpCreditNoteIds, setSelectedOpCreditNoteIds] = useState<Set<string>>(new Set())
  const [selectedOpReturnIds, setSelectedOpReturnIds] = useState<Set<string>>(new Set())
  const [opObservaciones, setOpObservaciones] = useState("")
  const [creatingOp, setCreatingOp] = useState(false)
  const [generatingProformaPdf, setGeneratingProformaPdf] = useState(false)
  const [supermerReturns, setSupermerReturns] = useState<any[]>([])
  const [detailDocFilter, setDetailDocFilter] = useState<"todos" | "facturas" | "notas_credito" | "devoluciones" | "cheques">("todos")
  const [detailDocSearch, setDetailDocSearch] = useState("")

  // Cheques diferidos en cartera y Acuerdos Comerciales de Proveedores
  const [allCheques, setAllCheques] = useState<any[]>([])
  const [editingAgreementsSupplier, setEditingAgreementsSupplier] = useState<any | null>(null)
  const [showReclassifyModal, setShowReclassifyModal] = useState(false)
  const [reclassifyFilter, setReclassifyFilter] = useState<"especiales" | "todos">("especiales")
  const [reclassifyingId, setReclassifyingId] = useState<string | null>(null)
  const [reclassifyNotes, setReclassifyNotes] = useState<Record<string, string>>({})
  const [savingAgreements, setSavingAgreements] = useState(false)
  const [agreementsForm, setAgreementsForm] = useState({
    plazo_credito_factura_dias: 0,
    plazo_credito_cheque_dias: 0,
    formas_pago_acordadas: [] as string[],
    acuerdo_pago_tipo: "credito_factura",
    acuerdo_pago_notas: "",
  })
  const [viewingChequesSupplier, setViewingChequesSupplier] = useState<any | null>(null)
  const [selectedDayCheques, setSelectedDayCheques] = useState<{ fecha: string; dia_nombre: string; isToday: boolean; total: number } | null>(null)

  const dayChequesList = useMemo(() => {
    if (!selectedDayCheques) return []
    const { fecha, isToday } = selectedDayCheques
    return allCheques.filter((c: any) => {
      const estado = (c.estado || "").toLowerCase()
      const isActivo = estado === "pendiente" || estado === "entregado" || estado === "emitido"
      if (!isActivo) return false
      const fp = (c.fecha_pago || "").slice(0, 10)
      if (isToday) {
        return fp <= fecha
      }
      return fp === fecha
    })
  }, [allCheques, selectedDayCheques])

  const [search, setSearch] = useState("")
  const [filterEstado, setFilterEstado] = useState("todos")
  const [filterRubro, setFilterRubro] = useState("todos")
  const [filterSupplier, setFilterSupplier] = useState("todos")
  const [filterFechaCorte, setFilterFechaCorte] = useState("")
  const [expandedInvoiceId, setExpandedInvoiceId] = useState<string | null>(null)
  const [selected360SupplierId, setSelected360SupplierId] = useState<string | null>(null)
  const [selected360SupplierNombre, setSelected360SupplierNombre] = useState<string | null>(null)

  // Modales AP y Pagos
  const [showInvoiceForm, setShowInvoiceForm] = useState(false)
  const [showPayModal, setShowPayModal] = useState<SupplierInvoice | null>(null)
  const [payForm, setPayForm] = useState({
    monto: "",
    payment_method: "transferencia",
    bank_account_id: "",
    petty_cash_fund_id: "",
    fecha_pago: getTodayAsuncion(),
    referencia: "",
    retencion_iva: "0",
    retencion_renta: "0",
  })
  const [submittingPayment, setSubmittingPayment] = useState(false)

  // Modal para Cargar / Resolver SNC con Nota de Crédito Recibida del Proveedor
  const [showResolveNcModal, setShowResolveNcModal] = useState(false)
  const [selectedNcRequestForResolve, setSelectedNcRequestForResolve] = useState<any | null>(null)
  const [resolvingNc, setResolvingNc] = useState(false)
  const [sncBannerTab, setSncBannerTab] = useState<"pendientes" | "resueltas">("pendientes")
  const [resolveNcForm, setResolveNcForm] = useState({
    nc_recibida_numero: "",
    nc_recibida_timbrado: "",
    nc_recibida_monto: 0,
    nc_recibida_fecha: getTodayAsuncion(),
    nc_recibida_cdc: "",
    observaciones: "",
  })
  const [resolveNcItems, setResolveNcItems] = useState<Array<{
    id: string
    numero: string
    timbrado: string
    monto: number
    fecha: string
    cdc: string
  }>>([])

  // Modal de Cargar NC sobre Devolución Física (acepta cuotas parciales)
  const [showReturnNcModal, setShowReturnNcModal] = useState(false)
  const [selectedReturnForNc, setSelectedReturnForNc] = useState<any | null>(null)
  const [savingReturnNc, setSavingReturnNc] = useState(false)
  const [returnNcForm, setReturnNcForm] = useState({
    numero: "",
    timbrado: "",
    monto: 0,
    fecha: getTodayAsuncion(),
    cdc: "",
    motivo: "",
    observaciones: "",
  })

  const handleOpenReturnNcModal = (ret: any) => {
    setSelectedReturnForNc(ret)
    const totalOriginal = Number(ret.valor_total_estimado || ret.monto_original || ret.monto || 0)
    const yaReconocido = Number(ret.nota_credito_monto || 0)
    const perdida = Number(ret.monto_perdida || 0)
    const saldoPend = Number(ret.saldo_pendiente ?? Math.max(0, totalOriginal - yaReconocido - perdida))
    setReturnNcForm({
      numero: "",
      timbrado: "",
      monto: saldoPend > 0 ? saldoPend : totalOriginal,
      fecha: getTodayAsuncion(),
      cdc: "",
      motivo: `Devolución ${ret.codigo || "DEV"}`,
      observaciones: "",
    })
    setShowReturnNcModal(true)
  }

  const handleSaveReturnNc = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedReturnForNc) return
    if (!returnNcForm.numero.trim()) {
      toast.warning("Número requerido", "Ingrese el número de la Nota de Crédito.")
      return
    }
    if (!returnNcForm.timbrado.trim()) {
      toast.warning("Timbrado requerido", "Ingrese el timbrado de la Nota de Crédito.")
      return
    }
    if (Number(returnNcForm.monto) <= 0) {
      toast.warning("Monto requerido", "El monto de la Nota de Crédito debe ser mayor a 0.")
      return
    }

    setSavingReturnNc(true)
    try {
      await api.supplierReturns.addCreditNote(selectedReturnForNc.id, {
        numero: returnNcForm.numero.trim(),
        timbrado: returnNcForm.timbrado.trim(),
        monto: Number(returnNcForm.monto),
        fecha: returnNcForm.fecha || getTodayAsuncion(),
        cdc: returnNcForm.cdc.trim() || undefined,
        motivo: returnNcForm.motivo.trim() || undefined,
        observaciones: returnNcForm.observaciones.trim() || undefined,
      })
      toast.success("Nota de Crédito Registrada", `Se acreditó ${formatPYG(returnNcForm.monto)} a la devolución ${selectedReturnForNc.codigo || ""}.`)
      setShowReturnNcModal(false)
      fetchAll()
    } catch (e: any) {
      toast.error("Error al registrar Nota de Crédito", e.message)
    } finally {
      setSavingReturnNc(false)
    }
  }

  const handleOpenResolveNcModal = (snc: any) => {
    setSelectedNcRequestForResolve(snc)
    const montoReclamado = Number(snc.monto_reclamado || 0)
    const montoPrevio = snc.estado === "entregada_parcial" ? Number(snc.nc_recibida_monto || 0) : 0
    const rem = Math.max(0, montoReclamado - montoPrevio)
    const montoInicial = rem > 0 ? rem : montoReclamado

    setResolveNcItems([
      {
        id: Math.random().toString(36).substring(2, 9),
        numero: "",
        timbrado: "",
        monto: montoInicial,
        fecha: getTodayAsuncion(),
        cdc: "",
      }
    ])
    setResolveNcForm({
      nc_recibida_numero: "",
      nc_recibida_timbrado: "",
      nc_recibida_monto: montoInicial,
      nc_recibida_fecha: getTodayAsuncion(),
      nc_recibida_cdc: "",
      observaciones: "",
    })
    setShowResolveNcModal(true)
  }

  const handleDismissSnc = async (snc: any) => {
    if (!window.confirm(`¿Deseas archivar la solicitud ${snc.numero_solicitud || "SNC"} y pasarla al histórico? (Útil si la factura original ya fue pagada sin deducción).`)) {
      return
    }
    try {
      await api.purchases.dismissSupplierNcRequest(snc.id)
      toast.success(`Solicitud ${snc.numero_solicitud || "SNC"} archivada en histórico`)
      fetchAll()
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || "Error al archivar SNC")
    }
  }

  const handleSaveResolveNc = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedNcRequestForResolve) return
    if (resolveNcItems.length === 0) {
      toast.warning("Nota de Crédito requerida", "Debe agregar al menos una Nota de Crédito.")
      return
    }

    for (let i = 0; i < resolveNcItems.length; i++) {
      const item = resolveNcItems[i]
      if (!item.numero.trim()) {
        toast.warning("Número requerido", `Ingrese el número de la Nota de Crédito #${i + 1}.`)
        return
      }
      if (!item.timbrado.trim()) {
        toast.warning("Timbrado requerido", `Ingrese el timbrado de la Nota de Crédito #${i + 1}.`)
        return
      }
      if (Number(item.monto) <= 0) {
        toast.warning("Monto requerido", `El monto de la Nota de Crédito #${i + 1} debe ser mayor a 0.`)
        return
      }
    }

    setResolvingNc(true)
    try {
      const res = await api.purchases.resolveSupplierNcRequest(selectedNcRequestForResolve.id, {
        notas_credito: resolveNcItems.map(it => ({
          numero: it.numero.trim(),
          timbrado: it.timbrado.trim(),
          monto: Number(it.monto),
          fecha: it.fecha,
          cdc: it.cdc.trim() || undefined,
        })),
        observaciones: resolveNcForm.observaciones.trim() || undefined,
        user_id: user?.id,
      })
      toast.success("Notas de Crédito Aplicadas", res.mensaje || "Se actualizó el saldo y se liberó la factura para Tesorería.")
      setShowResolveNcModal(false)
      fetchAll()
    } catch (e: any) {
      toast.error("Error al aplicar Nota de Crédito", e.message)
    } finally {
      setResolvingNc(false)
    }
  }

  // Payment Run Builder (Lotes de Pago Masivo)
  const [showPaymentRunWizard, setShowPaymentRunWizard] = useState(false)
  const [runStep, setRunStep] = useState<1 | 2 | 3>(1)
  const [runForm, setRunForm] = useState({
    nombre: `Lote de Pago ${getTodayAsuncion()}`,
    fecha_programada: getTodayAsuncion(),
    metodo_pago: "transferencia",
    bank_account_id: "",
  })
  const [selectedInvoiceIds, setSelectedInvoiceIds] = useState<Set<string>>(new Set())
  const [submittingRun, setSubmittingRun] = useState(false)
  const [activeRunDetail, setActiveRunDetail] = useState<any | null>(null)

  // Presupuestos
  const [showBudgetForm, setShowBudgetForm] = useState(false)
  const [budgetForm, setBudgetForm] = useState({
    nombre: "",
    periodo: getTodayAsuncion().slice(0, 7),
    categoria: "Almacén",
    monto_presupuestado: "",
    area: "salon",
    tipo: "egreso",
  })
  const [budgetFilterPeriodo, setBudgetFilterPeriodo] = useState(getTodayAsuncion().slice(0, 7))

  // Exportar PnL
  const [exportingPnl, setExportingPnl] = useState(false)

  // ── Notas de Crédito & Billetera a Favor (Fase 4) ──
  const [allSuppliers, setAllSuppliers] = useState<any[]>([])
  const [showNCModal, setShowNCModal] = useState(false)
  const [ncForm, setNcForm] = useState({
    supplier_id: "",
    numero: "",
    timbrado: "",
    numero_factura_origen: "",
    fecha: getTodayAsuncion(),
    fecha_recepcion: getTodayAsuncion(),
    monto: "",
    motivo: "",
    motivo_categoria: "devolucion_rotura",
    impacto_contable: "recuperacion_merma",
    archivo_adjunto_path: "",
    observaciones: "",
  })
  const [uploadingNCFile, setUploadingNCFile] = useState(false)
  const [uploadedFileName, setUploadedFileName] = useState("")
  const [submittingNC, setSubmittingNC] = useState(false)

  // Aplicación a Factura
  const [showApplyModal, setShowApplyModal] = useState<any | null>(null)
  const [applyForm, setApplyForm] = useState({
    invoice_id: "",
    monto: "",
    observaciones: "",
  })
  const [submittingApply, setSubmittingApply] = useState(false)

  // Historial de Aplicaciones
  const [showApplicationsModal, setShowApplicationsModal] = useState<any | null>(null)
  const [applicationsList, setApplicationsList] = useState<any[]>([])
  const [loadingApplications, setLoadingApplications] = useState(false)

  // Modal KPI: Listado y Detalle de Notas de Crédito
  const [showNcKpiModal, setShowNcKpiModal] = useState(false)
  const [ncKpiSearch, setNcKpiSearch] = useState("")
  const [ncKpiFilterSaldo, setNcKpiFilterSaldo] = useState<"todas" | "pendientes" | "agotadas">("todas")
  const [ncKpiFilterTipo, setNcKpiFilterTipo] = useState<"todos" | "devoluciones" | "acuerdos" | "promociones" | "faltantes" | "diferencias" | "otros">("todos")
  const [ncKpiFilterImpacto, setNcKpiFilterImpacto] = useState<string>("todos")
  const [selectedNcDetail, setSelectedNcDetail] = useState<any | null>(null)
  const [ncDetailApplications, setNcDetailApplications] = useState<any[]>([])
  const [loadingNcDetailApps, setLoadingNcDetailApps] = useState(false)

  // Modal KPI: Deuda Total Compuesta (Facturas + Cheques Diferidos en Tránsito)
  const [showDeudaCompuestaModal, setShowDeudaCompuestaModal] = useState(false)
  const [deudaCompuestaTab, setDeudaCompuestaTab] = useState<"cheques" | "financiera" | "facturas">("cheques")
  const [deudaCompuestaSearch, setDeudaCompuestaSearch] = useState("")

  // Filtros pestaña NC
  const [ncSearch, setNcSearch] = useState("")
  const [ncFilterSupplier, setNcFilterSupplier] = useState("todos")
  const [ncFilterMotivo, setNcFilterMotivo] = useState("todos")
  const [ncFilterImpacto, setNcFilterImpacto] = useState("todos")
  const [ncFilterSaldo, setNcFilterSaldo] = useState<"pendientes" | "todas" | "agotadas">("pendientes")
  const [fechaDesde, setFechaDesde] = useState<string>("")
  const [fechaHasta, setFechaHasta] = useState<string>(() => getTodayAsuncion())

  const toast = useToast()

  const fetchAll = async () => {
    setLoading(true)
    try {
      const corteParam = fechaHasta && fechaHasta < getTodayAsuncion() ? fechaHasta : undefined
      const [
        dashData,
        invData,
        agingData,
        runsData,
        cfData,
        budData,
        cnData,
        retData,
        pqData,
        apprData,
        banksData,
        supsData,
        fundsData,
        smerRetData,
        chqsData,
        sncReqData,
        cfDashData,
        customCfData,
      ] = await Promise.allSettled([
        api.financial.apDashboard({ fecha_corte: corteParam }),
        api.financial.invoices.list(
          corteParam
            ? { fecha_corte: corteParam }
            : {
                desde: fechaDesde || undefined,
                hasta: fechaHasta || undefined,
              }
        ),
        api.financial.aging({ fecha_corte: corteParam }).catch(() => ({ por_supplier: [] })),
        api.financial.paymentRuns.list(),
        api.financial.cashFlow.list(),
        api.financial.budgets.list(),
        api.financial.creditNotes.list ? api.financial.creditNotes.list() : api.financial.creditNotes().catch(() => []),
        api.financial.supplierReturns().catch(() => []),
        api.financial.paymentQueue().catch(() => null),
        api.financial.apApprovals.list("pendiente").catch(() => []),
        api.financial.banks.list().catch(() => []),
        api.purchases.suppliers().catch(() => []),
        api.expenses.funds.list().catch(() => []),
        api.supplierReturns.list().catch(err => {
          console.error("Error al cargar devoluciones de proveedores:", err)
          return []
        }),
        api.cheques.list({ limit: 5000 }).catch(() => []),
        api.purchases.listSupplierNcRequests().catch(() => []),
        api.financial.cashFlow.dashboard().catch(() => null),
        api.financial.cashFlow.custom({ dias: 30, colchon: 50000000 }).catch(() => null),
      ])

      if (dashData.status === "fulfilled") setDashboard(dashData.value)
      if (invData.status === "fulfilled") setInvoices(invData.value)
      if (agingData.status === "fulfilled") setAging((agingData.value as any)?.por_supplier || [])
      if (runsData.status === "fulfilled") {
        const sortedRuns = Array.isArray(runsData.value) ? [...runsData.value].sort((a: any, b: any) => new Date(b.fecha_programada || b.created_at || 0).getTime() - new Date(a.fecha_programada || a.created_at || 0).getTime()) : []
        setPaymentRuns(sortedRuns)
      }
      if (cfData.status === "fulfilled") setCashFlow(cfData.value)
      if (cfDashData.status === "fulfilled" && cfDashData.value) {
        setCashFlowDashboard(cfDashData.value)
        if (Array.isArray(cfDashData.value.proyecciones) && cfDashData.value.proyecciones.length > 0) {
          setCashFlow(cfDashData.value.proyecciones)
        }
      }
      if (customCfData.status === "fulfilled" && customCfData.value) setCustomCashFlow(customCfData.value)
      if (budData.status === "fulfilled") setBudgets(budData.value)
      if (cnData.status === "fulfilled") setCreditNotes(cnData.value)
      if (retData.status === "fulfilled") setSupplierReturns(retData.value)
      if (pqData.status === "fulfilled") setPaymentQueue(pqData.value)
      if (apprData.status === "fulfilled") setApApprovals(apprData.value)
      if (banksData.status === "fulfilled") setBanks(banksData.value)
      if (supsData.status === "fulfilled") setAllSuppliers(supsData.value || [])
      if (fundsData.status === "fulfilled") setFunds(fundsData.value || [])
      if (smerRetData.status === "fulfilled") setSupermerReturns(Array.isArray(smerRetData.value) ? smerRetData.value : [])
      if (chqsData.status === "fulfilled") setAllCheques(Array.isArray(chqsData.value) ? chqsData.value : [])
      if (sncReqData.status === "fulfilled") setSupplierNcRequests(Array.isArray(sncReqData.value) ? sncReqData.value : [])
    } catch {
      toast.error("Error", "No se pudieron sincronizar los datos financieros")
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }

  const refreshCashFlow = async () => {
    setCashFlowLoading(true)
    try {
      const [cfRes, dashRes] = await Promise.all([
        api.financial.cashFlow.list(),
        api.financial.cashFlow.dashboard(),
      ])
      if (Array.isArray(cfRes)) setCashFlow(cfRes)
      if (dashRes) setCashFlowDashboard(dashRes)
      toast.success("Flujo de Caja Actualizado", "Pronóstico sincronizado con ventas de salón y compromisos en vivo")
    } catch {
      toast.error("Error", "No se pudo actualizar el pronóstico de flujo de caja")
    } finally {
      setCashFlowLoading(false)
    }
  }

  const fetchCustomCashFlow = async (dias = customDias, colchon = customColchon) => {
    setCustomCashFlowLoading(true)
    try {
      const res = await api.financial.cashFlow.custom({ dias, colchon })
      setCustomCashFlow(res)
      toast.success("Flujo Personalizado Actualizado", "Sincronizado con ventas, OPs en fila y acreditaciones 48h")
    } catch {
      toast.error("Error", "No se pudo actualizar el flujo de caja personalizado")
    } finally {
      setCustomCashFlowLoading(false)
    }
  }

  const handleUploadNCFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setUploadingNCFile(true)
    try {
      const res = await api.financial.creditNotes.uploadAttachment(file)
      setNcForm(prev => ({ ...prev, archivo_adjunto_path: res.url }))
      setUploadedFileName(file.name)
      toast.success("Archivo subido", `Comprobante adjuntado: ${file.name}`)
    } catch (err: any) {
      toast.error("Error al subir", err.message || "No se pudo subir el archivo")
    } finally {
      setUploadingNCFile(false)
    }
  }

  const handleCreateNC = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!ncForm.supplier_id) return toast.error("Campo requerido", "Seleccione un proveedor")
    if (!ncForm.numero) return toast.error("Campo requerido", "Ingrese el número de la Nota de Crédito")
    if (!ncForm.monto || Number(ncForm.monto) <= 0) return toast.error("Monto inválido", "El monto debe ser mayor a 0")
    if (!ncForm.motivo) return toast.error("Campo requerido", "Ingrese la descripción del motivo")

    setSubmittingNC(true)
    try {
      await api.financial.creditNotes.create({
        supplier_id: ncForm.supplier_id,
        numero: ncForm.numero,
        timbrado: ncForm.timbrado || undefined,
        numero_factura_origen: ncForm.numero_factura_origen || undefined,
        fecha: ncForm.fecha,
        fecha_recepcion: ncForm.fecha_recepcion || ncForm.fecha,
        motivo: ncForm.motivo,
        motivo_categoria: ncForm.motivo_categoria,
        impacto_contable: ncForm.impacto_contable,
        archivo_adjunto_path: ncForm.archivo_adjunto_path || undefined,
        monto: Number(ncForm.monto),
        moneda: "PYG",
        observaciones: ncForm.observaciones || undefined,
      })
      toast.success("Nota de Crédito Registrada", "Se incorporó al saldo a favor de la empresa")
      setShowNCModal(false)
      setNcForm({
        supplier_id: "",
        numero: "",
        timbrado: "",
        numero_factura_origen: "",
        fecha: getTodayAsuncion(),
        fecha_recepcion: getTodayAsuncion(),
        monto: "",
        motivo: "",
        motivo_categoria: "devolucion_rotura",
        impacto_contable: "recuperacion_merma",
        archivo_adjunto_path: "",
        observaciones: "",
      })
      setUploadedFileName("")
      fetchAll()
    } catch (err: any) {
      toast.error("Error al registrar", err.message || "No se pudo crear la Nota de Crédito")
    } finally {
      setSubmittingNC(false)
    }
  }

  const handleOpenApplyModal = (nc: any) => {
    setShowApplyModal(nc)
    const supInvoices = invoices.filter(i => i.supplier_id === nc.supplier_id && Number(i.saldo_pendiente || 0) > 0)
    const firstInv = supInvoices[0]
    const saldoNC = Number(nc.saldo_disponible !== undefined ? nc.saldo_disponible : nc.monto)
    const initMonto = firstInv ? Math.min(saldoNC, Number(firstInv.saldo_pendiente || 0)) : saldoNC
    setApplyForm({
      invoice_id: firstInv ? firstInv.id : "",
      monto: String(initMonto),
      observaciones: `Aplicación de NC ${nc.numero} a Factura`,
    })
  }

  const handleApplyNC = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!showApplyModal) return
    if (!applyForm.invoice_id) return toast.error("Campo requerido", "Seleccione una factura pendiente")
    if (!applyForm.monto || Number(applyForm.monto) <= 0) return toast.error("Monto inválido", "El monto a aplicar debe ser mayor a 0")

    setSubmittingApply(true)
    try {
      await api.financial.creditNotes.apply(showApplyModal.id, {
        invoice_id: applyForm.invoice_id,
        monto: Number(applyForm.monto),
        observaciones: applyForm.observaciones || undefined,
      })
      toast.success("Saldo Aplicado Exitosamente", "La factura ha sido amortizada con la Nota de Crédito")
      setShowApplyModal(null)
      fetchAll()
    } catch (err: any) {
      toast.error("Error al aplicar", err.message || "No se pudo aplicar la Nota de Crédito")
    } finally {
      setSubmittingApply(false)
    }
  }

  const [archivingNc, setArchivingNc] = useState(false)

  const handleArchiveCreditNotes = async (ncIds: string[], customMotivo?: string) => {
    if (!ncIds || ncIds.length === 0) return
    const count = ncIds.length
    const confirmMsg = count === 1 
      ? "¿Desea desvincular esta Nota de Crédito de la cartera activa?\n\nSu saldo disponible quedará en 0 y se conservará como histórico, sin volver a restar del saldo pendiente ni generar ruido en pagos."
      : `¿Desea desvincular ${count} Notas de Crédito seleccionadas de la cartera activa?\n\nSu saldo disponible quedará en 0 y se conservarán como histórico, sin restar del monedero ni de pagos futuros.`

    if (!window.confirm(confirmMsg)) return

    setArchivingNc(true)
    try {
      const res = await api.financial.creditNotes.archiveBatch(
        ncIds,
        customMotivo || "Liquidado históricamente / Desvinculado de cartera activa"
      )
      toast.success("Notas de Crédito Archivadas", res.mensaje || `Se desvincularon ${res.archivadas} NCs exitosamente.`)
      // Limpiar selección de las NCs archivadas
      setSelectedOpCreditNoteIds(prev => {
        const next = new Set(prev)
        ncIds.forEach(id => next.delete(id))
        return next
      })
      await fetchAll()
    } catch (err: any) {
      toast.error("Error al desvincular NCs", err?.message || "No se pudieron archivar las Notas de Crédito.")
    } finally {
      setArchivingNc(false)
    }
  }

  const [archivingReturn, setArchivingReturn] = useState(false)

  const handleArchiveReturn = async (ret: any) => {
    if (!ret) return
    const codigo = ret.codigo || ret.numero_solicitud || "DEV"
    const isSnc = ret.tipo_origen === "solicitud_nc"
    const confirmMsg = isSnc
      ? `¿Deseas archivar la solicitud de NC ${codigo} y pasarla al histórico?\n\nDejará de descontar del saldo del proveedor.`
      : `¿Deseas anular / archivar la devolución ${codigo}?\n\nPasará a estado anulado y dejará de afectar el saldo del proveedor.`
    if (!window.confirm(confirmMsg)) return

    setArchivingReturn(true)
    try {
      if (isSnc) {
        await api.purchases.dismissSupplierNcRequest(ret.id)
      } else {
        await api.supplierReturns.cancel(ret.id)
      }
      toast.success("Devolución / Reclamo Anulado", `${codigo} fue anulado/archivado exitosamente.`)
      setSelectedOpReturnIds(prev => {
        const next = new Set(prev)
        next.delete(ret.id)
        return next
      })
      await fetchAll()
    } catch (err: any) {
      toast.error("Error al anular devolución", err?.response?.data?.detail || err?.message || "No se pudo anular el registro.")
    } finally {
      setArchivingReturn(false)
    }
  }

  const handleArchiveReturnsBatch = async (returnIds: string[]) => {
    if (!returnIds || returnIds.length === 0 || !currentSelectedSupplier) return
    const msg = `¿Desea anular / archivar estas ${returnIds.length} devoluciones / reclamos seleccionados?\n\nDejarán de afectar el saldo deudor del proveedor.`
    if (!window.confirm(msg)) return

    setArchivingReturn(true)
    try {
      let count = 0
      for (const id of returnIds) {
        const retObj = currentSelectedSupplier.devolucionesPendientes.find((r: any) => String(r.id) === String(id))
        if (retObj?.tipo_origen === "solicitud_nc") {
          await api.purchases.dismissSupplierNcRequest(id)
        } else {
          await api.supplierReturns.cancel(id)
        }
        count++
      }
      toast.success("Devoluciones Archivadas", `Se anularon/archivaron ${count} registros exitosamente.`)
      setSelectedOpReturnIds(new Set())
      await fetchAll()
    } catch (err: any) {
      toast.error("Error en lote", err?.response?.data?.detail || err?.message || "Ocurrió un error al procesar las devoluciones.")
    } finally {
      setArchivingReturn(false)
    }
  }

  const handleViewApplications = async (nc: any) => {
    setShowApplicationsModal(nc)
    setLoadingApplications(true)
    try {
      const data = await api.financial.creditNotes.applications(nc.id)
      setApplicationsList(Array.isArray(data) ? data : [])
    } catch {
      setApplicationsList([])
    } finally {
      setLoadingApplications(false)
    }
  }

  const handleOpenNcKpiModal = () => {
    setSelectedNcDetail(null)
    setNcDetailApplications([])
    setNcKpiSearch("")
    setNcKpiFilterSaldo("todas")
    setNcKpiFilterTipo("todos")
    setNcKpiFilterImpacto("todos")
    setShowNcKpiModal(true)
  }

  const handleSelectNcDetail = async (nc: any) => {
    setSelectedNcDetail(nc)
    setNcDetailApplications([])
    if (nc._source === "supplier_return") {
      setLoadingNcDetailApps(false)
      return
    }
    setLoadingNcDetailApps(true)
    try {
      const data = await api.financial.creditNotes.applications(nc.id)
      setNcDetailApplications(Array.isArray(data) ? data : [])
    } catch {
      setNcDetailApplications([])
    } finally {
      setLoadingNcDetailApps(false)
    }
  }

  useEffect(() => {
    fetchAll()
  }, [fechaDesde, fechaHasta])

  const handleExportPnl = async () => {
    setExportingPnl(true)
    try {
      await api.gerencial.exportPnlPdf()
      toast.success("Descargado", "Estado de Resultados generado en PDF")
    } catch (e: any) {
      toast.error("Error", e.message || "No se pudo exportar el Estado de Resultados")
    } finally {
      setExportingPnl(false)
    }
  }

  // Lista de proveedores únicos para el filtro
  const availableSuppliers = useMemo(() => {
    const map = new Map<string, string>()
    invoices.forEach(inv => {
      if (inv.supplier_id && inv.supplier_nombre) {
        map.set(inv.supplier_id, inv.supplier_nombre)
      }
    })
    return Array.from(map.entries()).map(([id, nombre]) => ({ id, nombre })).sort((a, b) => a.nombre.localeCompare(b.nombre))
  }, [invoices])

  // Filtrado de Facturas AP
  const filteredInvoices = useMemo(() => {
    return invoices.filter(inv => {
      const matchSearch =
        !search ||
        inv.numero_factura?.toLowerCase().includes(search.toLowerCase()) ||
        inv.supplier_nombre?.toLowerCase().includes(search.toLowerCase()) ||
        inv.timbrado?.includes(search) ||
        inv.purchase_order_numero?.toLowerCase().includes(search.toLowerCase()) ||
        Boolean((inv as any).oc_numero && (inv as any).oc_numero.toLowerCase().includes(search.toLowerCase()))

      const isPendiente = !!inv.estado && ["pendiente", "aprobada", "parcial", "retenida_discrepancia"].includes(inv.estado) && Number(inv.saldo_pendiente ?? inv.total ?? 0) > 0
      const isVencida = isPendiente && !!inv.fecha_vencimiento && new Date(inv.fecha_vencimiento) < new Date()
      let matchEstado = true
      if (filterEstado === "pendiente") matchEstado = isPendiente
      if (filterEstado === "pagada") matchEstado = inv.estado === "pagada" || inv.estado === "pagado" || Number(inv.saldo_pendiente ?? 0) <= 0
      if (filterEstado === "vencida") matchEstado = !!isVencida

      let matchSupplier = true
      if (filterSupplier !== "todos") {
        matchSupplier = inv.supplier_id === filterSupplier
      }

      let matchCorte = true
      if (filterFechaCorte && inv.fecha_emision) {
        matchCorte = String(inv.fecha_emision).slice(0, 10) <= filterFechaCorte
      }

      return matchSearch && matchEstado && matchSupplier && matchCorte
    }).sort((a, b) => {
      const dateA = new Date(a.fecha_emision || a.created_at || 0).getTime()
      const dateB = new Date(b.fecha_emision || b.created_at || 0).getTime()
      return dateB - dateA
    })
  }, [invoices, search, filterEstado, filterSupplier, filterFechaCorte])

  // Métricas Clave de Proveedores (Calculadas desde el Backend Completo)
  const totalDeudaAP = useMemo(() => {
    if (dashboard?.total_pendiente != null) return Number(dashboard.total_pendiente)
    return invoices
      .filter(i => !!i.estado && ["pendiente", "aprobada", "parcial", "retenida_discrepancia"].includes(i.estado) && Number(i.saldo_pendiente ?? i.total ?? 0) > 0)
      .reduce((sum, i) => sum + Number(i.saldo_pendiente ?? i.total ?? 0), 0)
  }, [dashboard, invoices])

  const facturasVencidas = useMemo(() => {
    const todayStr = getTodayAsuncion()
    const refDate = fechaHasta && fechaHasta < todayStr ? fechaHasta : todayStr
    return invoices.filter(i => !!i.estado && ["pendiente", "aprobada", "parcial", "retenida_discrepancia"].includes(i.estado) && Number(i.saldo_pendiente ?? i.total ?? 0) > 0 && i.fecha_vencimiento && i.fecha_vencimiento < refDate)
  }, [invoices, fechaHasta])

  const montoVencidoAP = useMemo(() => {
    if (dashboard?.total_vencido != null) return Number(dashboard.total_vencido)
    return facturasVencidas.reduce((sum, i) => sum + Number(i.saldo_pendiente ?? i.total ?? 0), 0)
  }, [dashboard, facturasVencidas])

  const pasivosResumen = useMemo(() => {
    const res = {
      comercial: 0,
      prestamo: 0,
      inversion: 0,
      gasto_operativo: 0,
      especialesCount: 0,
    }
    invoices.forEach((inv) => {
      if (!inv.estado || !["pendiente", "aprobada", "parcial", "retenida_discrepancia"].includes(inv.estado)) return
      const saldo = Number(inv.saldo_pendiente ?? inv.total ?? 0)
      if (saldo <= 0) return
      const clasif = (inv.clasificacion_pasivo || "comercial") as keyof typeof res
      if (clasif === "prestamo" || clasif === "inversion" || clasif === "gasto_operativo") {
        res[clasif] += saldo
        res.especialesCount += 1
      } else {
        res.comercial += saldo
      }
    })
    return res
  }, [invoices])

  const cantFacturasPendientes = useMemo(() => {
    return dashboard?.facturas_pendientes ?? invoices.filter(i => !!i.estado && ["pendiente", "aprobada", "parcial", "retenida_discrepancia"].includes(i.estado) && Number(i.saldo_pendiente ?? i.total ?? 0) > 0).length
  }, [dashboard, invoices])

  const facturasPendientesLista = useMemo(() => {
    return invoices
      .filter(i => !!i.estado && ["pendiente", "aprobada", "parcial", "retenida_discrepancia"].includes(i.estado) && Number(i.saldo_pendiente ?? i.total ?? 0) > 0)
      .sort((a, b) => {
        const da = a.fecha_vencimiento ? new Date(a.fecha_vencimiento).getTime() : Number.MAX_SAFE_INTEGER
        const db = b.fecha_vencimiento ? new Date(b.fecha_vencimiento).getTime() : Number.MAX_SAFE_INTEGER
        return da - db
      })
  }, [invoices])

  const chequesDiferidosTransito = useMemo(() => {
    const todayStr = getTodayAsuncion()
    const isSnap = Boolean(fechaHasta && fechaHasta < todayStr)
    return allCheques
      .filter(c => {
        const estado = String(c.estado || "pendiente").toLowerCase()
        const fEmision = String(c.fecha_emision || "").slice(0, 10)
        const fPago = String(c.fecha_pago || "").slice(0, 10)
        if (isSnap && fEmision && fEmision > fechaHasta) return false
        const isNoCompensado = isSnap
          ? (estado === "pendiente" || estado === "entregado" || (estado === "cobrado" && fPago > fechaHasta))
          : (estado === "pendiente" || estado === "entregado")
        const isDiferido = Boolean(
          c.diferido ||
          (c.fecha_pago && c.fecha_emision && fPago > fEmision)
        )
        return isNoCompensado && isDiferido && Number(c.monto || 0) > 0
      })
      .sort((a, b) => {
        const da = a.fecha_pago ? new Date(a.fecha_pago).getTime() : Number.MAX_SAFE_INTEGER
        const db = b.fecha_pago ? new Date(b.fecha_pago).getTime() : Number.MAX_SAFE_INTEGER
        return da - db
      })
  }, [allCheques, fechaHasta])

  const totalChequesDiferidosTransito = useMemo(() => {
    return chequesDiferidosTransito.reduce((sum, c) => sum + Number(c.monto || 0), 0)
  }, [chequesDiferidosTransito])

  const chequesDiferidosComerciales = useMemo(() => {
    return chequesDiferidosTransito.filter(c => (c.clasificacion_pasivo || "comercial") === "comercial")
  }, [chequesDiferidosTransito])

  const chequesDiferidosFinancieros = useMemo(() => {
    return chequesDiferidosTransito.filter(c => c.clasificacion_pasivo === "financiera" || c.clasificacion_pasivo === "prestamo")
  }, [chequesDiferidosTransito])

  const totalChequesDiferidosComerciales = useMemo(() => {
    return chequesDiferidosComerciales.reduce((sum, c) => sum + Number(c.monto || 0), 0)
  }, [chequesDiferidosComerciales])

  const totalChequesDiferidosFinancieros = useMemo(() => {
    return chequesDiferidosFinancieros.reduce((sum, c) => sum + Number(c.monto || 0), 0)
  }, [chequesDiferidosFinancieros])

  const deudaTotalCompuesta = useMemo(() => {
    return totalDeudaAP + totalChequesDiferidosTransito
  }, [totalDeudaAP, totalChequesDiferidosTransito])

  const cantFacturasVencidas = useMemo(() => {
    return dashboard?.facturas_vencidas ?? facturasVencidas.length
  }, [dashboard, facturasVencidas])

  const allCreditNotesWithReturns = useMemo(() => {
    const existingKeys = new Set(
      creditNotes
        .filter(c => c.supplier_id && c.numero)
        .map(c => `${c.supplier_id}::${String(c.numero).trim().toLowerCase()}`)
    )
    const base = creditNotes.map(c => ({ ...c, _source: "credit_note" as const }))
    const returnsMapped = supplierReturns
      .filter(ret => {
        if (ret.estado === "anulado") return false
        const obs = (ret.observaciones || "").toUpperCase()
        if (obs.includes("[ANULADO]") || obs.includes("[ARCHIVADO]") || obs.includes("[CONSOLIDADO EN")) return false
        const ncNum = ret.numero_nota_credito ? String(ret.numero_nota_credito).trim().toLowerCase() : ""
        if (ncNum && ret.supplier_id && existingKeys.has(`${ret.supplier_id}::${ncNum}`)) {
          return false
        }
        return Number(ret.monto || 0) > 0
      })
      .map(ret => ({
        id: `ret-${ret.id}`,
        _rawId: ret.id,
        _source: "supplier_return" as const,
        supplier_id: ret.supplier_id,
        supplier_nombre: ret.supplier_nombre,
        numero: ret.numero_nota_credito || "DEV-LEGACY",
        numero_factura_origen: ret.numero_factura_origen,
        timbrado: null,
        fecha: ret.fecha,
        fecha_recepcion: ret.fecha,
        motivo: ret.observaciones || "Devolución a Proveedor (Legacy)",
        motivo_categoria: "devolucion",
        impacto_contable: "devolucion_credito",
        archivo_adjunto_path: null,
        monto: Number(ret.monto || 0),
        saldo_disponible: 0,
        moneda: ret.moneda || "PYG",
        observaciones: ret.observaciones,
      }))
    return [...base, ...returnsMapped]
  }, [creditNotes, supplierReturns])

  const totalNotasCredito = useMemo(() => {
    return allCreditNotesWithReturns.reduce((sum, c) => sum + Number(c.monto || 0), 0)
  }, [allCreditNotesWithReturns])

  const totalSaldoDisponibleNC = useMemo(() => {
    return creditNotes.reduce((sum, c) => sum + Number(c.saldo_disponible !== undefined ? c.saldo_disponible : c.monto || 0), 0)
  }, [creditNotes])

  const filteredCreditNotes = useMemo(() => {
    return creditNotes.filter(cn => {
      const matchSearch =
        !ncSearch ||
        cn.numero?.toLowerCase().includes(ncSearch.toLowerCase()) ||
        cn.numero_factura_origen?.toLowerCase().includes(ncSearch.toLowerCase()) ||
        cn.supplier_nombre?.toLowerCase().includes(ncSearch.toLowerCase()) ||
        cn.motivo?.toLowerCase().includes(ncSearch.toLowerCase())

      const matchSupplier = ncFilterSupplier === "todos" || cn.supplier_id === ncFilterSupplier
      const matchMotivo = ncFilterMotivo === "todos" || cn.motivo_categoria === ncFilterMotivo
      const matchImpacto = ncFilterImpacto === "todos" || cn.impacto_contable === ncFilterImpacto
      const saldo = Number(cn.saldo_disponible !== undefined ? cn.saldo_disponible : cn.monto)
      const matchSaldo = ncFilterSaldo === "todas"
        ? true
        : ncFilterSaldo === "pendientes"
          ? (saldo > 0 && !cn.cancelado)
          : (saldo <= 0 || Boolean(cn.cancelado))

      return matchSearch && matchSupplier && matchMotivo && matchImpacto && matchSaldo
    }).sort((a, b) => {
      const dateA = new Date(a.fecha || a.created_at || 0).getTime()
      const dateB = new Date(b.fecha || b.created_at || 0).getTime()
      return dateB - dateA
    })
  }, [creditNotes, ncSearch, ncFilterSupplier, ncFilterMotivo, ncFilterImpacto, ncFilterSaldo])

  const classifyCreditNoteType = (cn: any): {
    id: "devoluciones" | "acuerdos" | "promociones" | "faltantes" | "diferencias" | "otros"
    label: string
    badgeClass: string
  } => {
    if (cn._source === "supplier_return") {
      return { id: "devoluciones", label: "Devolución Legacy", badgeClass: "bg-rose-100 text-rose-800 dark:bg-rose-950/70 dark:text-rose-300" }
    }
    const motivo = (cn.motivo || "").toUpperCase()
    const cat = (cn.motivo_categoria || "").toLowerCase()
    const impacto = (cn.impacto_contable || "").toLowerCase()

    if (motivo.includes("OTRA_CAUSA")) {
      return { id: "otros", label: "Otros", badgeClass: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300" }
    }
    if (
      motivo.includes("ACCIONES_PROMOCIONALES") ||
      motivo.includes("ACCIONES VARIAS") ||
      motivo.includes("ACCIONES 2X1") ||
      motivo.includes("PROMO ")
    ) {
      return { id: "promociones", label: "Acciones Promo", badgeClass: "bg-fuchsia-100 text-fuchsia-800 dark:bg-fuchsia-950/70 dark:text-fuchsia-300" }
    }
    if (
      cat === "descuento_acordado" ||
      cat === "bonificacion_volumen" ||
      motivo.includes("ACUERDO") ||
      motivo.includes("BONIFICACION") ||
      motivo.includes("DESCUENTO_GLOBAL") ||
      motivo.includes("DESCUENTO ") ||
      motivo.includes("CTO VTO")
    ) {
      return { id: "acuerdos", label: "Acuerdo / Desc.", badgeClass: "bg-indigo-100 text-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-300" }
    }
    if (cat === "faltante_recepcion" || motivo.includes("FALTANTE") || motivo.includes("DIFERENCIA_RECEPCION")) {
      return { id: "faltantes", label: "Faltante Rec.", badgeClass: "bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300" }
    }
    if (
      cat === "diferencia_precio" ||
      cat === "error_facturacion" ||
      cat === "flete_no_pactado" ||
      motivo.includes("DIFERENCIA_PRECIO") ||
      motivo.includes("DIFERENCIA EN PRECIO") ||
      motivo.includes("ERROR") ||
      motivo.includes("FLETE")
    ) {
      return { id: "diferencias", label: "Dif. Precio / Fact.", badgeClass: "bg-cyan-100 text-cyan-800 dark:bg-cyan-950/70 dark:text-cyan-300" }
    }
    if (
      cat === "devolucion" ||
      cat === "devolucion_rotura" ||
      cat === "devolucion_vencimiento" ||
      impacto === "devolucion_credito" ||
      impacto === "recuperacion_merma" ||
      motivo.includes("DEVOLUC") ||
      motivo.includes("SIFEN")
    ) {
      return { id: "devoluciones", label: "Devolución", badgeClass: "bg-rose-100 text-rose-800 dark:bg-rose-950/70 dark:text-rose-300" }
    }
    return { id: "otros", label: "Otros", badgeClass: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300" }
  }

  const ncKpiTypeSummary = useMemo(() => {
    const groups: Record<string, { count: number; total: number }> = {
      todos: { count: allCreditNotesWithReturns.length, total: 0 },
      devoluciones: { count: 0, total: 0 },
      acuerdos: { count: 0, total: 0 },
      promociones: { count: 0, total: 0 },
      faltantes: { count: 0, total: 0 },
      diferencias: { count: 0, total: 0 },
      otros: { count: 0, total: 0 },
    }
    allCreditNotesWithReturns.forEach(cn => {
      const monto = Number(cn.monto || 0)
      const tipo = classifyCreditNoteType(cn).id
      groups.todos.total += monto
      groups[tipo].count += 1
      groups[tipo].total += monto
    })
    return groups
  }, [allCreditNotesWithReturns])

  const ncKpiFilteredList = useMemo(() => {
    const q = ncKpiSearch.trim().toLowerCase()
    return allCreditNotesWithReturns.filter(cn => {
      const matchSearch =
        !q ||
        cn.numero?.toLowerCase().includes(q) ||
        cn.numero_factura_origen?.toLowerCase().includes(q) ||
        cn.supplier_nombre?.toLowerCase().includes(q) ||
        cn.timbrado?.toLowerCase().includes(q) ||
        cn.motivo?.toLowerCase().includes(q)
      const saldo = Number(cn.saldo_disponible !== undefined ? cn.saldo_disponible : cn.monto)
      const matchSaldo = ncKpiFilterSaldo === "todas"
        ? true
        : ncKpiFilterSaldo === "pendientes"
          ? (saldo > 0 && !(cn as any).cancelado)
          : (saldo <= 0 || Boolean((cn as any).cancelado))
      const tipo = classifyCreditNoteType(cn).id
      const matchTipo = ncKpiFilterTipo === "todos" || tipo === ncKpiFilterTipo
      const matchImpacto = ncKpiFilterImpacto === "todos" || (cn.impacto_contable || "otros_ingresos") === ncKpiFilterImpacto
      return matchSearch && matchSaldo && matchTipo && matchImpacto
    }).sort((a, b) => {
      const dateA = new Date(a.fecha || (a as any).created_at || 0).getTime()
      const dateB = new Date(b.fecha || (b as any).created_at || 0).getTime()
      return dateB - dateA
    })
  }, [allCreditNotesWithReturns, ncKpiSearch, ncKpiFilterSaldo, ncKpiFilterTipo, ncKpiFilterImpacto])

  const weeklyDueData = useMemo(() => {
    const weeks: Record<string, number> = { "Vencidas": 0, "Semana 1": 0, "Semana 2": 0, "Semana 3": 0, "Semana 4+": 0 }
    const todayStr = getTodayAsuncion()
    const nowTime = new Date(`${todayStr}T12:00:00`).getTime()

    invoices.filter(i => i.estado === "pendiente").forEach(i => {
      const saldo = Number(i.saldo_pendiente ?? i.total ?? 0)
      if (!i.fecha_vencimiento || i.fecha_vencimiento < todayStr) {
        weeks["Vencidas"] += saldo
      } else {
        const diffDays = Math.ceil((new Date(`${i.fecha_vencimiento}T12:00:00`).getTime() - nowTime) / (1000 * 3600 * 24))
        if (diffDays <= 7) weeks["Semana 1"] += saldo
        else if (diffDays <= 14) weeks["Semana 2"] += saldo
        else if (diffDays <= 21) weeks["Semana 3"] += saldo
        else weeks["Semana 4+"] += saldo
      }
    })

    return Object.entries(weeks).map(([name, monto]) => ({ name, monto }))
  }, [invoices])

  // Manejo de Pagos Directos
  const handleOpenPayModal = (inv: SupplierInvoice) => {
    setShowPayModal(inv)
    setPayForm({
      monto: String(inv.saldo_pendiente ?? inv.total ?? ""),
      payment_method: "transferencia",
      bank_account_id: banks[0]?.id || "",
      petty_cash_fund_id: funds[0]?.id || "",
      fecha_pago: getTodayAsuncion(),
      referencia: "",
      retencion_iva: "0",
      retencion_renta: "0",
    })
  }

  const handleConfirmDirectPayment = async () => {
    if (!showPayModal) return
    if (payForm.payment_method === "fondo_fijo" && !payForm.petty_cash_fund_id) {
      toast.warning("Fondo requerido", "Seleccione la caja chica / fondo fijo de donde se desembolsa el pago.")
      return
    }
    setSubmittingPayment(true)
    try {
      await api.financial.invoices.pay(showPayModal.id, {
        monto: Number(payForm.monto),
        payment_method: payForm.payment_method,
        fecha_pago: payForm.fecha_pago,
        referencia: payForm.referencia || undefined,
        petty_cash_fund_id: payForm.payment_method === "fondo_fijo" ? payForm.petty_cash_fund_id : undefined,
        bank_account_id: payForm.payment_method !== "fondo_fijo" && payForm.bank_account_id ? payForm.bank_account_id : undefined,
      })
      toast.success("Pago registrado", `Pago de ${formatPYG(Number(payForm.monto))} aplicado a factura ${showPayModal.numero_factura}`)
      setShowPayModal(null)
      fetchAll()
    } catch (e: any) {
      toast.error("Error al registrar pago", e.message)
    } finally {
      setSubmittingPayment(false)
    }
  }

  // Payment Run Wizard
  const handleToggleInvoiceSelection = (id: string) => {
    const next = new Set(selectedInvoiceIds)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setSelectedInvoiceIds(next)
  }

  const handleSelectAllInvoices = () => {
    if (selectedInvoiceIds.size === invoices.filter(i => i.estado === "pendiente").length) {
      setSelectedInvoiceIds(new Set())
    } else {
      setSelectedInvoiceIds(new Set(invoices.filter(i => i.estado === "pendiente").map(i => i.id)))
    }
  }

  const selectedInvoicesList = useMemo(() => {
    return invoices.filter(i => selectedInvoiceIds.has(i.id))
  }, [invoices, selectedInvoiceIds])

  const totalSelectedRun = useMemo(() => {
    return selectedInvoicesList.reduce((sum, i) => sum + Number(i.saldo_pendiente ?? i.total ?? 0), 0)
  }, [selectedInvoicesList])

  const handleCreatePaymentRun = async () => {
    if (selectedInvoiceIds.size === 0) {
      toast.error("Selección requerida", "Marcá al menos una factura para el lote de pago")
      return
    }
    setSubmittingRun(true)
    try {
      const res = await api.financial.paymentRuns.create({
        nombre: runForm.nombre,
        fecha_programada: runForm.fecha_programada,
        metodo_pago: runForm.metodo_pago,
        bank_account_id: runForm.bank_account_id || undefined,
        invoice_ids: Array.from(selectedInvoiceIds),
      })
      toast.success("Lote de pago creado", `Lote "${runForm.nombre}" generado con ${selectedInvoiceIds.size} facturas por ${formatPYG(totalSelectedRun)}`)
      setShowPaymentRunWizard(false)
      setSelectedInvoiceIds(new Set())
      setRunStep(1)
      fetchAll()
    } catch (e: any) {
      toast.error("Error al crear lote", e.message)
    } finally {
      setSubmittingRun(false)
    }
  }

  // ── Manejo de Acuerdos de Pago con Proveedores ──
  const handleOpenAgreementsModal = (sup: any, e?: React.MouseEvent) => {
    if (e) e.stopPropagation()
    setEditingAgreementsSupplier(sup)
    setAgreementsForm({
      plazo_credito_factura_dias: Number(sup.plazo_credito_factura_dias || 0),
      plazo_credito_cheque_dias: Number(sup.plazo_credito_cheque_dias || 0),
      formas_pago_acordadas: Array.isArray(sup.formas_pago_acordadas) ? [...sup.formas_pago_acordadas] : [],
      acuerdo_pago_tipo: sup.acuerdo_pago_tipo || (Number(sup.plazo_credito_factura_dias) > 0 ? "credito_factura" : "contado"),
      acuerdo_pago_notas: sup.acuerdo_pago_notas || "",
    })
  }

  const handleSaveAgreements = async () => {
    if (!editingAgreementsSupplier) return
    setSavingAgreements(true)
    try {
      const supId = editingAgreementsSupplier.supplier_id
      await api.financial.updateSupplierPaymentAgreement(supId, agreementsForm)
      setAllSuppliers(prev => prev.map(s => {
        if (String(s.id) === String(supId) || String(s.supplier_id) === String(supId)) {
          return {
            ...s,
            plazo_pago_dias: agreementsForm.plazo_credito_factura_dias,
            plazo_credito_factura_dias: agreementsForm.plazo_credito_factura_dias,
            plazo_credito_cheque_dias: agreementsForm.plazo_credito_cheque_dias,
            formas_pago_acordadas: agreementsForm.formas_pago_acordadas,
            acuerdo_pago_tipo: agreementsForm.acuerdo_pago_tipo,
            acuerdo_pago_notas: agreementsForm.acuerdo_pago_notas,
          }
        }
        return s
      }))
      // Sincronizar silenciosamente proveedores en segundo plano
      api.purchases.suppliers().then(sups => {
        if (Array.isArray(sups) && sups.length > 0) setAllSuppliers(sups)
      }).catch(() => {})
      toast.success("Acuerdos Guardados", `Se actualizaron los acuerdos de pago con ${editingAgreementsSupplier.supplier_nombre}.`)
      setEditingAgreementsSupplier(null)
    } catch (err: any) {
      toast.error("Error al guardar acuerdos", err.message || "No se pudo actualizar el acuerdo de pago")
    } finally {
      setSavingAgreements(false)
    }
  }

  // ── Agrupación de Proveedores para Cards de Cuentas por Pagar ──
  const suppliersCardList = useMemo(() => {
    const todayStr = getTodayAsuncion()
    const today = fechaHasta && fechaHasta < todayStr ? fechaHasta : todayStr

    // 0. Pre-indexar cheques diferidos comerciales en tránsito (respetando snapshot al corte) por supplier_id y por nombre beneficiario.
    // Los cheques clasificados como 'financiera'/'prestamo' (ej. descuento de cheques) NO se mezclan con deuda comercial de proveedores.
    const chequesBySupplierId = new Map<string, any[]>()
    const chequesByNormalizedName = new Map<string, any[]>()

    chequesDiferidosComerciales.forEach(c => {
      if (c.supplier_id) {
        const sid = String(c.supplier_id)
        if (!chequesBySupplierId.has(sid)) chequesBySupplierId.set(sid, [])
        chequesBySupplierId.get(sid)!.push(c)
      }
      if (c.beneficiario) {
        const norm = String(c.beneficiario).trim().toLowerCase()
        if (!chequesByNormalizedName.has(norm)) chequesByNormalizedName.set(norm, [])
        chequesByNormalizedName.get(norm)!.push(c)
      }
    })

    const map = new Map<string, {
      supplier_id: string
      supplier_nombre: string
      nombre_fantasia?: string
      ruc: string
      telefono?: string
      plazo_credito_factura_dias: number
      plazo_credito_cheque_dias: number
      formas_pago_acordadas: string[]
      acuerdo_pago_tipo: string
      acuerdo_pago_notas: string
      invoices: SupplierInvoice[]
      pendingInvoices: SupplierInvoice[]
      deudaConsolidada: number
      chequesDiferidos: any[]
      montoChequesDiferidos: number
      cantidadChequesDiferidos: number
      chequeDiferidoMasProximo: any | null
      deudaTotalCompuesta: number
      creditNotes: any[]
      ncConsolidada: number
      ncTotalRegistrado: number
      creditNotesConSaldo: number
      devolucionesPendientes: any[]
      ncNoRegistrada: number
      ncMuellePendiente: number
      ncLibrePendiente: number
      montoRetenidoFacturas: number
      vencimientoMasCercano: string | null
      vencimientoMasLejano: string | null
      tieneVencidas: boolean
      montoVencido: number
      cantidadFacturasPendientes: number
      cantidadFacturasTotal: number
      netoExigible: number
    }>()

    const createEmptySupplierItem = (sId: string, nombre: string, ruc: string = "") => {
      let supChqs: any[] = []
      if (sId && sId !== "sin_id" && chequesBySupplierId.has(sId)) {
        supChqs = chequesBySupplierId.get(sId)!
      } else if (nombre) {
        const norm = String(nombre).trim().toLowerCase()
        if (chequesByNormalizedName.has(norm)) {
          supChqs = chequesByNormalizedName.get(norm)!
        }
      }
      supChqs.sort((a, b) => {
        const da = a.fecha_pago || a.fecha_emision || ""
        const db = b.fecha_pago || b.fecha_emision || ""
        return String(da).localeCompare(String(db))
      })
      const montoChqs = supChqs.reduce((acc, ch) => acc + Number(ch.monto || 0), 0)

      return {
        supplier_id: sId,
        supplier_nombre: nombre,
        nombre_fantasia: "",
        ruc: ruc,
        telefono: "",
        plazo_credito_factura_dias: 0,
        plazo_credito_cheque_dias: 0,
        formas_pago_acordadas: [],
        acuerdo_pago_tipo: "contado",
        acuerdo_pago_notas: "",
        invoices: [] as SupplierInvoice[],
        pendingInvoices: [] as SupplierInvoice[],
        deudaConsolidada: 0,
        chequesDiferidos: supChqs,
        montoChequesDiferidos: montoChqs,
        cantidadChequesDiferidos: supChqs.length,
        chequeDiferidoMasProximo: supChqs[0] || null,
        deudaTotalCompuesta: montoChqs,
        creditNotes: [] as any[],
        ncConsolidada: 0,
        ncTotalRegistrado: 0,
        creditNotesConSaldo: 0,
        devolucionesPendientes: [] as any[],
        ncNoRegistrada: 0,
        ncMuellePendiente: 0,
        ncLibrePendiente: 0,
        montoRetenidoFacturas: 0,
        vencimientoMasCercano: null as string | null,
        vencimientoMasLejano: null as string | null,
        tieneVencidas: false,
        montoVencido: 0,
        cantidadFacturasPendientes: 0,
        cantidadFacturasTotal: 0,
        netoExigible: 0,
      }
    }

    // 1. Sembrar desde allSuppliers para datos limpios
    allSuppliers.forEach((s: any) => {
      if (s.id) {
        const sId = String(s.id)
        const item = createEmptySupplierItem(sId, s.razon_social || s.nombre || "Proveedor", s.ruc || "")
        item.nombre_fantasia = s.nombre_fantasia || ""
        item.telefono = s.telefono || ""
        item.plazo_credito_factura_dias = Number(s.plazo_credito_factura_dias ?? s.plazo_pago_dias ?? 0)
        item.plazo_credito_cheque_dias = Number(s.plazo_credito_cheque_dias ?? 0)
        item.formas_pago_acordadas = Array.isArray(s.formas_pago_acordadas) ? s.formas_pago_acordadas : []
        item.acuerdo_pago_tipo = s.acuerdo_pago_tipo || (item.plazo_credito_factura_dias > 0 ? "credito_factura" : "contado")
        item.acuerdo_pago_notas = s.acuerdo_pago_notas || ""
        map.set(sId, item)
      }
    })

    // 2. Acumular Facturas
    invoices.forEach(inv => {
      const supId = String(inv.supplier_id || "sin_id")
      let item = map.get(supId)
      if (!item) {
        item = createEmptySupplierItem(supId, inv.supplier_nombre || "Proveedor Desconocido", (inv as any).supplier_ruc || "")
        map.set(supId, item)
      }

      item.invoices.push(inv)
      item.cantidadFacturasTotal += 1

      const isPendiente = !!inv.estado && ["pendiente", "aprobada", "parcial", "retenida_discrepancia"].includes(inv.estado) && Number(inv.saldo_pendiente ?? inv.total ?? 0) > 0
      if (isPendiente) {
        item.pendingInvoices.push(inv)
        const saldo = Number(inv.saldo_pendiente ?? inv.total ?? 0)
        const retenido = Number(inv.monto_retenido_nc || 0)
        item.deudaConsolidada += saldo
        item.montoRetenidoFacturas += retenido
        item.cantidadFacturasPendientes += 1

        const vto = inv.fecha_vencimiento ? String(inv.fecha_vencimiento).slice(0, 10) : null
        if (vto) {
          if (!item.vencimientoMasCercano || vto < item.vencimientoMasCercano) {
            item.vencimientoMasCercano = vto
          }
          if (!item.vencimientoMasLejano || vto > item.vencimientoMasLejano) {
            item.vencimientoMasLejano = vto
          }
          if (vto < today) {
            item.tieneVencidas = true
            item.montoVencido += saldo
          }
        }
      }
    })

    // 3. Acumular NCs Fiscales (Total registrado y Saldo Disponible a favor)
    creditNotes.forEach(cn => {
      const supId = String(cn.supplier_id || "")
      if (!supId) return
      let item = map.get(supId)
      if (!item) {
        item = createEmptySupplierItem(supId, cn.supplier_nombre || "Proveedor", "")
        map.set(supId, item)
      }
      const montoTotalNC = Math.max(0, Number(cn.monto || 0))
      const saldoNC = Math.max(0, Number(cn.saldo_disponible || 0))
      item.creditNotes.push(cn)
      item.ncTotalRegistrado += montoTotalNC
      if (saldoNC > 0) {
        item.ncConsolidada += saldoNC
        item.creditNotesConSaldo += 1
      }
    })

    // 4. Reclamos y Solicitudes de NC (Muelle / Discrepancias)
    const seenSncIds = new Set<string>()
    supplierNcRequests.forEach((snc: any) => {
      const sncId = String(snc.id || "")
      if (sncId && seenSncIds.has(sncId)) return
      if (sncId) seenSncIds.add(sncId)

      const supId = String(snc.supplier_id || snc.proveedor_id || "")
      if (!supId) return

      const est = String(snc.estado || "").toLowerCase()
      if (est === "resuelta" || est === "rechazada" || est === "cancelada" || est === "anulada" || est === "archivada" || snc.nc_recibida_numero) return

      let item = map.get(supId)
      if (!item) {
        item = createEmptySupplierItem(supId, snc.supplier_nombre || snc.proveedor_nombre || "Proveedor", "")
        map.set(supId, item)
      }

      const montoReq = Number(snc.monto_reclamado || snc.monto || 0)
      if (montoReq > 0) {
        item.devolucionesPendientes.push({
          ...snc,
          tipo_origen: "solicitud_nc",
          codigo: snc.numero_solicitud || "SNC",
          monto: montoReq,
        })
        item.ncNoRegistrada += montoReq
        if (snc.invoice_id) {
          item.ncMuellePendiente += montoReq
        } else {
          item.ncLibrePendiente += montoReq
        }
      }
    })

    // 5. Devoluciones Físicas de Mercadería (Salón / Merma)
    const allReturns = [...supplierReturns, ...supermerReturns]
    const seenReturnIds = new Set<string>()

    allReturns.forEach(ret => {
      const retId = String(ret.id || "")
      if (retId && seenReturnIds.has(retId)) return
      if (retId) seenReturnIds.add(retId)

      const supId = String(ret.supplier_id || ret.proveedor_id || "")
      if (!supId) return

      // Si fue consolidado en otra devolución (ej. DEV-...) o anulado/archivado, no duplicar ni mostrar
      if (ret.observaciones && (ret.observaciones.includes("[CONSOLIDADO EN") || ret.observaciones.includes("[ANULADO]") || ret.observaciones.includes("[ARCHIVADO]"))) return

      const estadoLower = (ret.estado || "").toLowerCase()
      const isExcluded = ["completado", "anulado", "cancelado", "archivado", "rechazado"].includes(estadoLower)
      if (isExcluded) return

      // Calcular saldo real pendiente de devolución
      const totalVal = Number(ret.valor_total_estimado || ret.monto || ret.total || ret.total_costo || 0)
      const ncMonto = Number(ret.nota_credito_monto || 0)
      const perdMonto = Number(ret.monto_perdida || 0)
      const saldoDev = ret.saldo_pendiente !== undefined && ret.saldo_pendiente !== null
        ? Number(ret.saldo_pendiente)
        : Math.max(0, totalVal - ncMonto - perdMonto)

      // Si ya no tiene saldo pendiente, ignorar
      if (saldoDev <= 0) return

      // Para devoluciones legacy que ya tenían NC asignada y no tenían desglose de saldo parcial
      if ((ret.numero_nota_credito || ret.nota_credito_numero) && ncMonto === 0 && estadoLower !== "acreditado_parcial") {
        return
      }

      let item = map.get(supId)
      if (!item) {
        item = createEmptySupplierItem(supId, ret.supplier_nombre || ret.proveedor_nombre || "Proveedor", "")
        map.set(supId, item)
      }

      item.devolucionesPendientes.push({
        ...ret,
        tipo_origen: "devolucion_fisica",
        codigo: ret.codigo || ret.numero_devolucion || "DEV",
        monto: saldoDev,
        monto_original: totalVal,
        saldo_pendiente: saldoDev,
      })
      item.ncNoRegistrada += saldoDev
      item.ncLibrePendiente += saldoDev
    })

    // 6. Consolidar deuda compuesta y neto exigible
    const list = Array.from(map.values())
      .map(item => {
        const deudaCompuesta = item.deudaConsolidada + item.montoChequesDiferidos
        // Neto exigible: deuda facturas menos crédito a favor en monedero menos reclamos libres de salón
        const neto = Math.max(0, item.deudaConsolidada - item.ncConsolidada - item.ncLibrePendiente)
        return {
          ...item,
          deudaTotalCompuesta: deudaCompuesta,
          netoExigible: neto,
        }
      })
      .filter(item => 
        item.deudaConsolidada > 0 || 
        item.ncConsolidada > 0 || 
        item.ncNoRegistrada > 0 || 
        item.pendingInvoices.length > 0 || 
        item.montoChequesDiferidos > 0 || 
        item.cantidadChequesDiferidos > 0
      )

    // Filtros y Búsqueda en los Cards
    return list.filter(item => {
      const q = apSupplierSearch.trim().toLowerCase()
      const qClean = q.replace(/[^0-9kK]/g, "")
      const rucClean = item.ruc.replace(/[^0-9kK]/g, "")

      const matchSearch =
        !q ||
        item.supplier_nombre.toLowerCase().includes(q) ||
        (item.nombre_fantasia && item.nombre_fantasia.toLowerCase().includes(q)) ||
        item.ruc.toLowerCase().includes(q) ||
        (qClean.length >= 2 && rucClean.includes(qClean))

      let matchFilter = true
      if (apSupplierFilter === "con_vencidas") matchFilter = item.tieneVencidas
      if (apSupplierFilter === "con_cheques_diferidos") matchFilter = item.cantidadChequesDiferidos > 0
      if (apSupplierFilter === "con_nc") matchFilter = item.ncConsolidada > 0
      if (apSupplierFilter === "con_devoluciones") matchFilter = item.ncNoRegistrada > 0

      return matchSearch && matchFilter
    }).sort((a, b) => {
      if (apSupplierSort === "deuda_desc") return b.deudaTotalCompuesta - a.deudaTotalCompuesta
      if (apSupplierSort === "facturas_deuda_desc") return b.deudaConsolidada - a.deudaConsolidada
      if (apSupplierSort === "cheques_desc") return b.montoChequesDiferidos - a.montoChequesDiferidos
      if (apSupplierSort === "nombre_asc") return a.supplier_nombre.localeCompare(b.supplier_nombre)
      if (apSupplierSort === "facturas_desc") return b.cantidadFacturasPendientes - a.cantidadFacturasPendientes
      if (apSupplierSort === "vencimiento_asc") {
        if (!a.vencimientoMasCercano) return 1
        if (!b.vencimientoMasCercano) return -1
        return a.vencimientoMasCercano.localeCompare(b.vencimientoMasCercano)
      }
      return 0
    })
  }, [allSuppliers, invoices, creditNotes, supplierReturns, supermerReturns, supplierNcRequests, chequesDiferidosComerciales, fechaHasta, apSupplierSearch, apSupplierFilter, apSupplierSort])

  // Proveedor actualmente seleccionado para ver detalle y armar lote de pago / OP
  const currentSelectedSupplier = useMemo(() => {
    if (!selectedSupplierId) return null
    return suppliersCardList.find(s => s.supplier_id === selectedSupplierId) || null
  }, [selectedSupplierId, suppliersCardList])

  const handleSelectSupplierForDetail = (sup: any) => {
    setSelectedSupplierId(sup.supplier_id)
    // Marcar solo facturas pendientes que no estén bloqueadas para pago
    setSelectedOpInvoiceIds(new Set(
      sup.pendingInvoices
        .filter((i: any) => !i.bloqueada_para_pago && i.estado !== "retenida_discrepancia")
        .map((i: any) => i.id)
    ))

    // Marcar solo NCs libres (que no estén asignadas a una factura específica de este proveedor)
    const assignedNcIds = new Set<string>()
    const assignedNcNums = new Set<string>()
    sup.pendingInvoices.forEach((inv: any) => {
      if (inv.notas_credito && Array.isArray(inv.notas_credito)) {
        inv.notas_credito.forEach((nc: any) => {
          if (nc.id) assignedNcIds.add(String(nc.id))
          if (nc.numero) assignedNcNums.add(String(nc.numero).trim().toLowerCase())
        })
      }
    })
    const seenFreeNcKeys = new Set<string>()
    const freeNcs = sup.creditNotes.filter((n: any) => {
      const nId = String(n.id)
      const nNum = String(n.numero || "").trim().toLowerCase()
      const nTimb = String(n.timbrado || "").trim()
      const key = `${nNum}_${nTimb}`
      const saldoNC = Math.max(0, Number(n.saldo_disponible !== undefined && n.saldo_disponible !== null ? n.saldo_disponible : (n.numero_factura_origen ? 0 : n.monto || 0)))
      if (saldoNC <= 0) return false
      if (assignedNcIds.has(nId) || (nNum && assignedNcNums.has(nNum))) {
        return false
      }
      if (nNum && seenFreeNcKeys.has(key)) {
        return false
      }
      if (nNum) seenFreeNcKeys.add(key)
      return true
    })
    setSelectedOpCreditNoteIds(new Set(freeNcs.map((n: any) => n.id)))

    setSelectedOpReturnIds(new Set(sup.devolucionesPendientes.map((r: any) => r.id)))
    setDetailDocFilter("todos")
    setDetailDocSearch("")
    setOpObservaciones("")
  }

  // Lista unificada de todos los comprobantes del proveedor (Facturas + NCs + Devoluciones)
  const unifiedSupplierDocs = useMemo(() => {
    if (!currentSelectedSupplier) return []
    const docs: Array<{
      id: string
      docType: "factura" | "nota_credito" | "devolucion" | "cheque"
      numero: string
      timbrado: string | null
      fechaEmision: string | null
      fechaVencimiento: string | null
      montoOriginal: number
      saldoEfectivo: number
      estado: string
      isSelected: boolean
      raw: any
    }> = []

    // 1. Facturas Pendientes
    currentSelectedSupplier.pendingInvoices.forEach(inv => {
      const saldo = Number(inv.saldo_pendiente ?? inv.total ?? 0)
      const retenido = Number(inv.monto_retenido_nc || 0)
      const neto = Math.max(0, saldo - retenido)
      docs.push({
        id: inv.id,
        docType: "factura",
        numero: inv.numero_factura || "—",
        timbrado: inv.timbrado || "—",
        fechaEmision: inv.fecha_emision ? String(inv.fecha_emision) : null,
        fechaVencimiento: inv.fecha_vencimiento ? String(inv.fecha_vencimiento) : null,
        montoOriginal: Number(inv.total || 0),
        saldoEfectivo: neto > 0 && retenido > 0 ? neto : saldo,
        estado: inv.estado || "pendiente",
        isSelected: selectedOpInvoiceIds.has(inv.id),
        raw: inv,
      })
    })

    // Identificar IDs y números de NCs que ya están vinculadas/asignadas a facturas de este proveedor
    const assignedNcIds = new Set<string>()
    const assignedNcNumeros = new Set<string>()
    currentSelectedSupplier.pendingInvoices.forEach(inv => {
      if (inv.notas_credito && Array.isArray(inv.notas_credito)) {
        inv.notas_credito.forEach((nc: any) => {
          if (nc.id) assignedNcIds.add(String(nc.id))
          if (nc.numero) assignedNcNumeros.add(String(nc.numero).trim().toLowerCase())
        })
      }
    })

    // 2. Notas de Crédito Registradas LIBRES (Excluir las ya asignadas a una factura específica y deduplicar)
    const seenNcKeys = new Set<string>()
    currentSelectedSupplier.creditNotes.forEach(nc => {
      const ncIdStr = String(nc.id)
      const ncNumStr = String(nc.numero || "").trim().toLowerCase()
      const ncTimbStr = String(nc.timbrado || "").trim()
      const ncDedupKey = `${ncNumStr}_${ncTimbStr}`

      // Si la NC ya está deducida en una factura específica, no exponerla como comprobante suelto para evitar duplicación
      if (assignedNcIds.has(ncIdStr) || (ncNumStr && assignedNcNumeros.has(ncNumStr))) {
        return
      }

      // Deduplicar si vino dos veces con el mismo número y timbrado
      if (ncNumStr && seenNcKeys.has(ncDedupKey)) {
        return
      }
      if (ncNumStr) seenNcKeys.add(ncDedupKey)

      const saldoNC = Math.max(0, Number(nc.saldo_disponible !== undefined && nc.saldo_disponible !== null ? nc.saldo_disponible : (nc.numero_factura_origen ? 0 : nc.monto || 0)))
      if (saldoNC <= 0) {
        return
      }

      docs.push({
        id: nc.id,
        docType: "nota_credito",
        numero: nc.numero || "—",
        timbrado: nc.timbrado || "—",
        fechaEmision: nc.fecha ? String(nc.fecha) : null,
        fechaVencimiento: null,
        montoOriginal: -Number(nc.monto || saldoNC),
        saldoEfectivo: -saldoNC,
        estado: "Saldo Disponible (Libre)",
        isSelected: selectedOpCreditNoteIds.has(nc.id),
        raw: nc,
      })
    })

    // 3. Devoluciones de Mercadería (NC Pendiente de Proveedor)
    currentSelectedSupplier.devolucionesPendientes.forEach(ret => {
      const montoDev = Number(ret.saldo_pendiente || ret.monto || ret.total || ret.total_costo || ret.valor_total_estimado || 0)
      const montoOriginal = Number(ret.monto_original || ret.valor_total_estimado || ret.monto || ret.total || ret.total_costo || montoDev)
      const isParcial = ret.estado === "acreditado_parcial" || (Number(ret.nota_credito_monto || 0) > 0 && montoDev > 0)
      const estadoLabel = isParcial
        ? `Acreditada Parcial (Pendiente: Gs. ${formatPYG(montoDev)})`
        : "NC Pendiente (Reclamo Físico)"
      docs.push({
        id: ret.id,
        docType: "devolucion",
        numero: ret.codigo || ret.numero_devolucion || (ret.id ? `DEV-${String(ret.id).slice(0, 8)}` : "DEV-PEND"),
        timbrado: ret.nota_credito_numero ? `NC: ${ret.nota_credito_numero}` : null,
        fechaEmision: ret.fecha_creacion || ret.fecha || ret.created_at ? String(ret.fecha_creacion || ret.fecha || ret.created_at).slice(0, 10) : null,
        fechaVencimiento: null,
        montoOriginal: -montoOriginal,
        saldoEfectivo: -montoDev,
        estado: estadoLabel,
        isSelected: selectedOpReturnIds.has(ret.id),
        raw: ret,
      })
    })

    // 4. Cheques Diferidos en Tránsito (No Compensados)
    ;(currentSelectedSupplier.chequesDiferidos || []).forEach(ch => {
      const monto = Number(ch.monto || 0)
      docs.push({
        id: String(ch.id),
        docType: "cheque",
        numero: ch.numero ? `Cheque N° ${ch.numero}` : "Cheque S/N",
        timbrado: ch.banco_emisor || "Banco",
        fechaEmision: ch.fecha_emision ? String(ch.fecha_emision) : null,
        fechaVencimiento: ch.fecha_pago ? String(ch.fecha_pago) : null,
        montoOriginal: monto,
        saldoEfectivo: monto,
        estado: ch.estado === "entregado" ? "Entregado (En Tránsito)" : "Emitido (Pendiente Débito)",
        isSelected: false,
        raw: ch,
      })
    })

    // Filtrado por tab activo
    let filtered = docs
    if (detailDocFilter === "facturas") filtered = docs.filter(d => d.docType === "factura")
    else if (detailDocFilter === "notas_credito") filtered = docs.filter(d => d.docType === "nota_credito")
    else if (detailDocFilter === "devoluciones") filtered = docs.filter(d => d.docType === "devolucion")
    else if (detailDocFilter === "cheques") filtered = docs.filter(d => d.docType === "cheque")

    // Filtrado por búsqueda de texto (N° factura, N° NC, OC, timbrado, motivo, etc.)
    if (detailDocSearch.trim()) {
      const q = detailDocSearch.trim().toLowerCase()
      filtered = filtered.filter(d => {
        const numMatch = (d.numero || "").toLowerCase().includes(q)
        const timbMatch = (d.timbrado || "").toLowerCase().includes(q)
        const estMatch = (d.estado || "").toLowerCase().includes(q)
        const motivoMatch = d.raw?.motivo ? String(d.raw.motivo).toLowerCase().includes(q) : false
        const facOrigMatch = d.raw?.numero_factura_origen ? String(d.raw.numero_factura_origen).toLowerCase().includes(q) : false
        const ocMatch = (d.raw?.purchase_order_numero || d.raw?.oc_numero)
          ? String(d.raw?.purchase_order_numero || d.raw?.oc_numero).toLowerCase().includes(q)
          : false
        return numMatch || timbMatch || estMatch || motivoMatch || facOrigMatch || ocMatch
      })
    }

    return filtered
  }, [currentSelectedSupplier, selectedOpInvoiceIds, selectedOpCreditNoteIds, selectedOpReturnIds, detailDocFilter, detailDocSearch])

  // Comprobantes visibles elegibles para OP (excluye cheques diferidos)
  const visibleSelectableDocs = useMemo(() => {
    return unifiedSupplierDocs.filter(d => d.docType !== "cheque")
  }, [unifiedSupplierDocs])

  const visibleSelectedDocs = useMemo(() => {
    return visibleSelectableDocs.filter(d => d.isSelected)
  }, [visibleSelectableDocs])

  const allVisibleSelected = useMemo(() => {
    return visibleSelectableDocs.length > 0 && visibleSelectedDocs.length === visibleSelectableDocs.length
  }, [visibleSelectableDocs, visibleSelectedDocs])

  const totalSelectedCount = useMemo(() => {
    return selectedOpInvoiceIds.size + selectedOpCreditNoteIds.size + selectedOpReturnIds.size
  }, [selectedOpInvoiceIds, selectedOpCreditNoteIds, selectedOpReturnIds])

  // Manejo de selecciones en la vista detalle del proveedor
  const handleToggleOpInvoice = (id: string) => {
    const next = new Set(selectedOpInvoiceIds)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setSelectedOpInvoiceIds(next)
  }

  const handleSelectAllOpInvoices = () => {
    if (!currentSelectedSupplier) return
    const payableInvoices = currentSelectedSupplier.pendingInvoices.filter(i => {
      const saldo = Number(i.saldo_pendiente ?? i.total ?? 0)
      const ret = Number(i.monto_retenido_nc || 0)
      const neto = Math.max(0, saldo - ret)
      const isBloqTotal = (i.bloqueada_para_pago || i.estado === "retenida_discrepancia") && neto <= 0
      return !isBloqTotal && saldo > 0
    })
    if (selectedOpInvoiceIds.size === payableInvoices.length) {
      setSelectedOpInvoiceIds(new Set())
    } else {
      setSelectedOpInvoiceIds(new Set(payableInvoices.map(i => i.id)))
    }
  }

  const handleToggleOpCreditNote = (id: string) => {
    const next = new Set(selectedOpCreditNoteIds)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setSelectedOpCreditNoteIds(next)
  }

  const handleSelectAllOpCreditNotes = () => {
    if (!currentSelectedSupplier) return
    const freeNcDocs = unifiedSupplierDocs.filter(d => d.docType === "nota_credito")
    if (selectedOpCreditNoteIds.size === freeNcDocs.length) {
      setSelectedOpCreditNoteIds(new Set())
    } else {
      setSelectedOpCreditNoteIds(new Set(freeNcDocs.map(d => d.id)))
    }
  }

  const handleToggleOpReturn = (id: string) => {
    const next = new Set(selectedOpReturnIds)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setSelectedOpReturnIds(next)
  }

  const handleSelectAllOpReturns = () => {
    if (!currentSelectedSupplier) return
    if (selectedOpReturnIds.size === currentSelectedSupplier.devolucionesPendientes.length) {
      setSelectedOpReturnIds(new Set())
    } else {
      setSelectedOpReturnIds(new Set(currentSelectedSupplier.devolucionesPendientes.map(r => r.id)))
    }
  }

  // Marcar todos los comprobantes visibles elegibles
  const handleSelectAllVisibleDocs = () => {
    if (!currentSelectedSupplier || visibleSelectableDocs.length === 0) return
    const nextInv = new Set(selectedOpInvoiceIds)
    const nextNc = new Set(selectedOpCreditNoteIds)
    const nextRet = new Set(selectedOpReturnIds)

    visibleSelectableDocs.forEach(d => {
      if (d.docType === "factura") nextInv.add(d.id)
      if (d.docType === "nota_credito") nextNc.add(d.id)
      if (d.docType === "devolucion") nextRet.add(d.id)
    })

    setSelectedOpInvoiceIds(nextInv)
    setSelectedOpCreditNoteIds(nextNc)
    setSelectedOpReturnIds(nextRet)
  }

  // Desmarcar todos los comprobantes visibles elegibles
  const handleDeselectAllVisibleDocs = () => {
    if (!currentSelectedSupplier || visibleSelectableDocs.length === 0) return
    const nextInv = new Set(selectedOpInvoiceIds)
    const nextNc = new Set(selectedOpCreditNoteIds)
    const nextRet = new Set(selectedOpReturnIds)

    visibleSelectableDocs.forEach(d => {
      if (d.docType === "factura") nextInv.delete(d.id)
      if (d.docType === "nota_credito") nextNc.delete(d.id)
      if (d.docType === "devolucion") nextRet.delete(d.id)
    })

    setSelectedOpInvoiceIds(nextInv)
    setSelectedOpCreditNoteIds(nextNc)
    setSelectedOpReturnIds(nextRet)
  }

  // Desmarcar absolutamente todo el proveedor
  const handleDeselectAllDocs = () => {
    setSelectedOpInvoiceIds(new Set())
    setSelectedOpCreditNoteIds(new Set())
    setSelectedOpReturnIds(new Set())
  }

  // Toggle para botón o master checkbox
  const handleToggleAllVisibleDocs = () => {
    if (allVisibleSelected) {
      handleDeselectAllVisibleDocs()
    } else {
      handleSelectAllVisibleDocs()
    }
  }

  // Totales en vivo de la liquidación / armado de OP
  const selectedFacturasTotal = useMemo(() => {
    if (!currentSelectedSupplier) return 0
    return currentSelectedSupplier.pendingInvoices
      .filter(i => selectedOpInvoiceIds.has(i.id))
      .reduce((sum, i) => {
        const saldo = Number(i.saldo_pendiente ?? i.total ?? 0)
        const retenido = Number(i.monto_retenido_nc || 0)
        return sum + Math.max(0, saldo - retenido)
      }, 0)
  }, [currentSelectedSupplier, selectedOpInvoiceIds])

  const selectedNcTotal = useMemo(() => {
    if (!currentSelectedSupplier) return 0
    return currentSelectedSupplier.creditNotes
      .filter(n => selectedOpCreditNoteIds.has(n.id))
      .reduce((sum, n) => {
        const saldoNC = Math.max(0, Number(n.saldo_disponible !== undefined && n.saldo_disponible !== null ? n.saldo_disponible : (n.numero_factura_origen ? 0 : n.monto || 0)))
        return sum + saldoNC
      }, 0)
  }, [currentSelectedSupplier, selectedOpCreditNoteIds])

  const selectedReturnsTotal = useMemo(() => {
    if (!currentSelectedSupplier) return 0
    return currentSelectedSupplier.devolucionesPendientes
      .filter(r => selectedOpReturnIds.has(r.id))
      .reduce((sum, r) => sum + Number(r.monto || r.total || r.total_costo || 0), 0)
  }, [currentSelectedSupplier, selectedOpReturnIds])

  const totalNetoOP = useMemo(() => {
    return Math.max(0, selectedFacturasTotal - selectedNcTotal - selectedReturnsTotal)
  }, [selectedFacturasTotal, selectedNcTotal, selectedReturnsTotal])

  // Generar Reporte / Proforma PDF oficial con 3 firmas
  const handleGenerateProformaPdf = async () => {
    if (!currentSelectedSupplier) return
    if (selectedOpInvoiceIds.size === 0) {
      toast.error("Selección vacía", "Debe seleccionar al menos una factura para generar la proforma")
      return
    }

    setGeneratingProformaPdf(true)
    try {
      const facturasPayload = currentSelectedSupplier.pendingInvoices
        .filter(i => selectedOpInvoiceIds.has(i.id))
        .map(i => ({
          invoice_id: String(i.id),
          numero_factura: i.numero_factura || "—",
          timbrado: i.timbrado || null,
          fecha_emision: i.fecha_emision ? String(i.fecha_emision) : null,
          fecha_vencimiento: i.fecha_vencimiento ? String(i.fecha_vencimiento) : null,
          monto_total: Number(i.total || i.saldo_pendiente || 0),
          total: Number(i.total || i.saldo_pendiente || 0),
          saldo_pendiente: Number(i.saldo_pendiente ?? i.total ?? 0),
          monto_a_pagar: Number(i.saldo_pendiente ?? i.total ?? 0),
          notas_credito: (i as any).notas_credito || [],
        }))

      const ncPayload = [
        ...currentSelectedSupplier.creditNotes
          .filter(n => selectedOpCreditNoteIds.has(n.id))
          .map(n => {
            const montoVal = Number(n.saldo_disponible !== undefined ? n.saldo_disponible : n.monto || 0)
            return {
              id: String(n.id),
              credit_note_id: String(n.id),
              tipo: "nc_fiscal",
              numero: n.numero || "—",
              timbrado: n.timbrado || null,
              fecha: n.fecha ? String(n.fecha) : null,
              motivo: n.motivo || "Ajuste / Bonificación",
              monto: montoVal,
              saldo_aplicado: montoVal,
            }
          }),
        ...currentSelectedSupplier.devolucionesPendientes
          .filter(r => selectedOpReturnIds.has(r.id))
          .map(r => {
            const montoVal = Number(r.monto || r.total || r.total_costo || 0)
            return {
              id: String(r.id),
              credit_note_id: String(r.id),
              tipo: "devolucion",
              numero: r.codigo || r.numero_devolucion || (r.id ? String(r.id).slice(0, 8) : "DEV-PEND"),
              timbrado: null,
              fecha: r.fecha || r.created_at ? String(r.fecha || r.created_at) : null,
              motivo: r.motivo || "Devolución Física de Mercadería (NC Pendiente de Proveedor)",
              monto: montoVal,
              saldo_aplicado: montoVal,
            }
          }),
      ]

      await api.financial.paymentOrders.downloadProformaPdf({
        supplier_id: currentSelectedSupplier.supplier_id,
        supplier_nombre: currentSelectedSupplier.supplier_nombre,
        supplier_ruc: currentSelectedSupplier.ruc,
        observaciones: opObservaciones || undefined,
        invoices: facturasPayload,
        credit_notes: ncPayload,
        acuerdo_pago_tipo: currentSelectedSupplier.acuerdo_pago_tipo,
        acuerdo_pago_notas: currentSelectedSupplier.acuerdo_pago_notas,
        plazo_credito_factura_dias: currentSelectedSupplier.plazo_credito_factura_dias,
        plazo_credito_cheque_dias: currentSelectedSupplier.plazo_credito_cheque_dias,
        formas_pago_acordadas: currentSelectedSupplier.formas_pago_acordadas,
      }, `proforma_pago_${currentSelectedSupplier.supplier_nombre.replace(/\s+/g, "_")}_${getTodayAsuncion()}.pdf`)

      toast.success("Proforma Descargada", "Reporte PDF oficial generado con cuadro de firmas de autorización")
    } catch (err: any) {
      toast.error("Error al generar proforma", err.message || "No se pudo generar el reporte PDF")
    } finally {
      setGeneratingProformaPdf(false)
    }
  }

  // Crear Orden de Pago formal en estado "aguardando_pago"
  const handleCreateOpAguardandoPago = async () => {
    if (!currentSelectedSupplier) return
    if (selectedOpInvoiceIds.size === 0) {
      toast.error("Selección vacía", "Debe seleccionar al menos una factura para armar la Orden de Pago")
      return
    }

    setCreatingOp(true)
    try {
      const allocations = currentSelectedSupplier.pendingInvoices
        .filter(i => selectedOpInvoiceIds.has(i.id))
        .map(i => {
          const saldo = Number(i.saldo_pendiente ?? i.total ?? 0)
          const retenido = Number(i.monto_retenido_nc || 0)
          const payable = Math.max(0, saldo - retenido)
          return {
            invoice_id: i.id,
            monto_aplicado: payable > 0 ? payable : saldo,
            monto_retencion: 0,
          }
        })

      // Distribuir el saldo de las NCs seleccionadas hasta cubrir como máximo el total de las facturas
      let restanteACubrir = selectedFacturasTotal
      const ncDisbursements = []
      const seenAppliedNc = new Set<string>()
      for (const n of currentSelectedSupplier.creditNotes.filter(n => selectedOpCreditNoteIds.has(n.id))) {
        if (restanteACubrir <= 0) break
        const nKey = `${(n.numero || "").trim().toLowerCase()}_${(n.timbrado || "").trim()}`
        if (nKey && seenAppliedNc.has(nKey)) continue
        if (nKey) seenAppliedNc.add(nKey)

        const saldoNC = Math.max(0, Number(n.saldo_disponible !== undefined && n.saldo_disponible !== null ? n.saldo_disponible : (n.numero_factura_origen ? 0 : n.monto || 0)))
        if (saldoNC <= 0) continue
        const montoAplicar = Math.min(saldoNC, restanteACubrir)
        ncDisbursements.push({
          forma_pago: "nota_credito" as const,
          monto: montoAplicar,
          monto_pyg: montoAplicar,
          credit_note_id: n.id,
          observaciones: `Compensación NC N° ${n.numero || "S/N"} (Timbrado: ${n.timbrado || "-"})`,
        })
        restanteACubrir -= montoAplicar
      }

      let obsFinal = opObservaciones ? `[AGUARDANDO PAGO] ${opObservaciones}` : "[AGUARDANDO PAGO] Orden de pago generada desde preparación de liquidación AP"
      if (selectedOpReturnIds.size > 0) {
        const rets = currentSelectedSupplier.devolucionesPendientes.filter(r => selectedOpReturnIds.has(r.id))
        const retsText = rets.map(r => `Devolución N° ${r.codigo || r.numero_devolucion || String(r.id).slice(0, 8)} (₲ ${Number(r.saldo_pendiente || r.monto || r.total || 0).toLocaleString("es-PY")})`).join(", ")
        obsFinal += ` | Reclamos físicos vinculados: ${retsText}`
      }

      const res = await api.financial.paymentOrders.create({
        supplier_id: currentSelectedSupplier.supplier_id,
        fecha_emision: getTodayAsuncion(),
        estado: "aguardando_pago",
        observaciones: obsFinal,
        allocations,
        disbursements: ncDisbursements,
      })

      toast.success("Orden de Pago Creada", `Se generó la OP ${(res as any)?.numero_orden || ""} en estado AGUARDANDO PAGO`)
      setSelectedSupplierId(null)
      fetchAll()
    } catch (err: any) {
      toast.error("Error al crear OP", err.message || "No se pudo crear la Orden de Pago")
    } finally {
      setCreatingOp(false)
    }
  }

  const getDaysDiffText = (dateStr: string | null) => {
    if (!dateStr) return null
    const today = new Date(`${getTodayAsuncion()}T00:00:00`).getTime()
    const target = new Date(`${dateStr.slice(0, 10)}T00:00:00`).getTime()
    const diffDays = Math.round((target - today) / (1000 * 60 * 60 * 24))
    if (diffDays === 0) return "Vence hoy"
    if (diffDays < 0) return `Venció hace ${Math.abs(diffDays)}d`
    return `En ${diffDays}d`
  }

  return (
    <div className="space-y-6 min-w-0 animate-fade-in-up pb-16">
      {/* 🌟 LUXURY COMMAND DECK HEADER */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950/90 text-white p-7 border border-indigo-500/20 shadow-2xl shadow-indigo-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-indigo-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-1/3 -mb-20 w-60 h-60 bg-amber-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-indigo-600 to-blue-600 border border-indigo-400/30 text-white flex items-center justify-center shadow-lg shadow-indigo-500/25">
                  <Landmark className="w-7 h-7" />
                </div>
                <span className="absolute -bottom-1 -right-1 flex h-4 w-4">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-indigo-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-4 w-4 bg-indigo-500 border-2 border-slate-950"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="text-[10px] font-extrabold tracking-widest text-indigo-400 uppercase bg-indigo-500/10 px-2.5 py-0.5 rounded-md border border-indigo-500/20">
                    FINANZAS & TESORERÍA · GESTIÓN INTEGRAL & CASH FLOW
                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-blue-500/20 text-blue-300 border border-blue-500/30">
                    <span className="w-1.5 h-1.5 rounded-full bg-indigo-400 animate-pulse" />
                    {cantFacturasPendientes} Facturas en Cartera
                  </span>
                </div>
                <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                  Gestión Financiera & Tesorería
                </h1>
                <p className="text-xs text-slate-400 font-medium mt-0.5">
                  Pasivos comerciales, curvas de vencimiento, lotes de pago masivo SIPAP y proyección de flujo de caja a 90 días
                </p>
              </div>
            </div>

            {/* Micro pills de estado */}
            <div className="flex items-center gap-2.5 pt-1 text-[11px] text-slate-300 flex-wrap">
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono">
                🏢 Extra Supermercado (Central)
              </span>
              <button
                type="button"
                onClick={() => { setDeudaCompuestaSearch(""); setDeudaCompuestaTab("cheques"); setShowDeudaCompuestaModal(true) }}
                className="bg-slate-800/80 hover:bg-slate-800 px-2.5 py-1 rounded-lg border border-slate-700/60 hover:border-amber-500/60 font-mono text-amber-300 transition cursor-pointer"
                title="Ver composición de Deuda Total (Facturas + Cheques Diferidos en Tránsito)"
              >
                💰 {formatPYG(deudaTotalCompuesta)} deuda compuesta
              </button>
              <button
                type="button"
                onClick={handleOpenNcKpiModal}
                className="bg-slate-800/80 hover:bg-slate-800 px-2.5 py-1 rounded-lg border border-slate-700/60 hover:border-emerald-500/60 font-mono text-emerald-400 transition cursor-pointer"
                title="Ver listado y detalle de Notas de Crédito"
              >
                🛡️ {formatPYG(totalNotasCredito)} NC a favor
              </button>
            </div>
          </div>

          <div className="flex items-center gap-3 self-start lg:self-auto flex-wrap">
            <button
              onClick={() => { setRefreshing(true); fetchAll(); }}
              disabled={refreshing}
              className="p-2.5 rounded-xl bg-slate-800/80 hover:bg-slate-750 text-slate-300 hover:text-white border border-slate-700/80 backdrop-blur-md transition shadow-sm"
              title="Actualizar datos en vivo"
            >
              <RefreshCw className={`w-4 h-4 ${refreshing ? "animate-spin text-indigo-400" : ""}`} />
            </button>
            <button
              onClick={handleExportPnl}
              disabled={exportingPnl}
              className="px-4 py-2.5 rounded-xl bg-slate-800/80 hover:bg-slate-750 text-slate-300 hover:text-white border border-slate-700/80 text-xs font-bold transition flex items-center gap-2 shadow-sm"
            >
              {exportingPnl ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileDown className="w-4 h-4 text-rose-400" />}
              <span>PyG PDF</span>
            </button>
            <button
              onClick={() => { setShowPaymentRunWizard(true); setRunStep(1); }}
              className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-indigo-600 to-blue-600 hover:from-indigo-500 hover:to-blue-500 text-white text-xs font-extrabold transition flex items-center gap-2 shadow-lg shadow-indigo-500/25"
            >
              <Layers className="w-4 h-4" />
              <span>Nuevo Lote SIPAP</span>
            </button>
          </div>
        </div>

        {/* 📊 BARRA DE KPIS EJECUTIVOS */}
        <div className="grid grid-cols-2 sm:grid-cols-2 lg:grid-cols-4 gap-4 mt-6 pt-6 border-t border-slate-800/80">
          <button
            type="button"
            onClick={() => { setDeudaCompuestaSearch(""); setDeudaCompuestaTab("cheques"); setShowDeudaCompuestaModal(true) }}
            className="text-left w-full space-y-2 bg-slate-900/60 hover:bg-slate-900/95 p-3.5 rounded-2xl border border-slate-800/80 hover:border-amber-500/60 transition cursor-pointer group focus:outline-none focus:ring-2 focus:ring-amber-500/40"
            title="Haz clic para ver el desglose de Facturas Pendientes y Cheques Diferidos en Tránsito"
          >
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 group-hover:text-amber-300 uppercase tracking-wider transition">Deuda Total Compuesta</span>
              <DollarSign className="w-4 h-4 text-amber-400 group-hover:scale-110 transition" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-amber-400">
              {formatPYG(deudaTotalCompuesta)}
            </p>
            <div className="space-y-1 pt-1.5 border-t border-slate-800/90 text-[11px]">
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-400 truncate">Facturas Pendientes ({cantFacturasPendientes})</span>
                <span className="font-mono font-bold text-slate-200 whitespace-nowrap">{formatPYG(totalDeudaAP)}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-400 truncate">Cheques Dif. Proveedores ({chequesDiferidosComerciales.length})</span>
                <span className="font-mono font-bold text-violet-300 whitespace-nowrap">{formatPYG(totalChequesDiferidosComerciales)}</span>
              </div>
              {chequesDiferidosFinancieros.length > 0 && (
                <div className="flex items-center justify-between gap-2">
                  <span className="text-purple-300 truncate">Deuda Financiera / Desc. ({chequesDiferidosFinancieros.length})</span>
                  <span className="font-mono font-bold text-purple-300 whitespace-nowrap">{formatPYG(totalChequesDiferidosFinancieros)}</span>
                </div>
              )}
            </div>
          </button>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Deuda Vencida</span>
              <AlertTriangle className="w-4 h-4 text-rose-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-rose-400">
              {formatPYG(montoVencidoAP)}
            </p>
            <p className="text-[11px] text-rose-400 font-bold font-mono">{cantFacturasVencidas} facturas vencidas</p>
          </div>

          <button
            type="button"
            onClick={handleOpenNcKpiModal}
            className="text-left w-full space-y-1 bg-slate-900/60 hover:bg-slate-900/95 p-3.5 rounded-2xl border border-slate-800/80 hover:border-emerald-500/60 transition cursor-pointer group focus:outline-none focus:ring-2 focus:ring-emerald-500/40"
            title="Haz clic para ver el listado y detalle de Notas de Crédito"
          >
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 group-hover:text-emerald-300 uppercase tracking-wider transition">Notas de Crédito</span>
              <ShieldCheck className="w-4 h-4 text-emerald-400 group-hover:scale-110 transition" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-emerald-400">
              {formatPYG(totalNotasCredito)}
            </p>
            <div className="flex items-center justify-between text-[11px] text-slate-400">
              <span>{allCreditNotesWithReturns.length} comprobantes</span>
              <span className="text-emerald-400/80 group-hover:text-emerald-300 font-bold flex items-center gap-0.5 transition">
                Ver detalle <ArrowRight className="w-3 h-3" />
              </span>
            </div>
          </button>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Deuda Por Vencer</span>
              <Calendar className="w-4 h-4 text-blue-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-blue-300">
              {formatPYG(Math.max(0, totalDeudaAP - montoVencidoAP))}
            </p>
            <p className="text-[11px] text-slate-400">Compromisos al día</p>
          </div>
        </div>
      </div>

      {/* 📅 BARRA DE RANGO DE FECHAS Y SNAPSHOT */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 px-4 py-3 flex flex-wrap items-center justify-between gap-3 shadow-sm">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-1.5 text-xs font-bold text-slate-600 dark:text-slate-300">
            <Calendar className="w-4 h-4 text-indigo-500" />
            <span>Período & Snapshot:</span>
          </div>
          <div className="flex items-center gap-2 flex-1 sm:flex-initial">
            <label className="text-[11px] text-slate-500 font-semibold shrink-0">Desde</label>
            <input
              type="date"
              value={fechaDesde}
              onChange={e => setFechaDesde(e.target.value)}
              className="input-field py-1 px-2 text-xs w-full sm:w-36"
            />
          </div>
          <div className="flex items-center gap-2 flex-1 sm:flex-initial">
            <label className="text-[11px] text-slate-500 font-semibold shrink-0">Hasta (Corte)</label>
            <input
              type="date"
              value={fechaHasta}
              max={getTodayAsuncion()}
              onChange={e => setFechaHasta(e.target.value || getTodayAsuncion())}
              className="input-field py-1 px-2 text-xs w-full sm:w-36"
            />
          </div>
          <div className="flex items-center gap-1.5">
            <button
              onClick={() => {
                setFechaDesde("")
                setFechaHasta(getTodayAsuncion())
              }}
              className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 transition"
            >
              Actual (Hoy)
            </button>
            <button
              onClick={() => {
                const now = new Date()
                const lastDayPrevMonth = new Date(now.getFullYear(), now.getMonth(), 0)
                const firstDayPrevMonth = new Date(now.getFullYear(), now.getMonth() - 1, 1)
                setFechaDesde(getAsuncionDateStr(firstDayPrevMonth))
                setFechaHasta(getAsuncionDateStr(lastDayPrevMonth))
              }}
              className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 transition"
            >
              Cierre Mes Ant.
            </button>
          </div>
        </div>
        <div className="text-[11px] font-semibold">
          {fechaHasta && fechaHasta < getTodayAsuncion() ? (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-200 dark:border-amber-800">
              <Clock className="w-3.5 h-3.5" />
              Snapshot histórico al {formatDate(`${fechaHasta}T12:00:00`)}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
              <CheckCircle2 className="w-3.5 h-3.5" />
              En vivo (al día de hoy)
            </span>
          )}
        </div>
      </div>

      {/* 🧭 NAVEGACIÓN GLASSMORPHISM POR PESTAÑAS */}
      <div className="bg-slate-100 dark:bg-slate-800/80 backdrop-blur-md p-1.5 rounded-2xl border border-slate-200 dark:border-slate-700/80 flex flex-wrap gap-1.5 shadow-sm">
        {[
          { key: "dashboard", label: "Torre de Control AP", icon: BarChart3 },
          { key: "ap", label: "Cuentas por Pagar (Facturas)", icon: Receipt, count: cantFacturasPendientes },
          { key: "credit_notes", label: "Notas de Crédito Proveedores", icon: FileText, count: creditNotes.length },
          { key: "cashflow", label: "Flujo de Caja (Personalizado & 90D)", icon: TrendingUp },
          { key: "presupuestos", label: "Presupuestos por Sector", icon: PiggyBank, count: budgets.length },
        ].map((t) => {
          const Icon = t.icon
          const active = tab === t.key
          return (
            <button
              key={t.key}
              onClick={() => setTab(t.key as Tab)}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold whitespace-nowrap transition-all ${
                active
                  ? "bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 shadow-sm ring-1 ring-slate-200 dark:ring-slate-700 font-extrabold"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-white/50 dark:hover:bg-slate-800"
              }`}
            >
              <Icon className="w-4 h-4" />
              <span>{t.label}</span>
              {t.count !== undefined && t.count > 0 && (
                <span className={`px-1.5 py-0.5 rounded-full text-[10px] font-extrabold ${
                  active ? "bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300"
                }`}>
                  {t.count}
                </span>
              )}
            </button>
          )
        })}
        <a
          href="/cierre-mensual"
          className="ml-auto flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold whitespace-nowrap transition-all bg-emerald-600 hover:bg-emerald-500 text-white shadow-sm"
        >
          <FileSpreadsheet className="w-4 h-4" />
          <span>Cierre de Resultados Setiembre 2026</span>
        </a>
      </div>

      {loading ? (
        <div className="flex justify-center py-20"><Loader2 className="w-8 h-8 animate-spin text-primary" /></div>
      ) : (
        <>
          {/* TAB 1: TORRE DE CONTROL AP */}
          {tab === "dashboard" && (
            <div className="space-y-6">
              {/* Gráficos de Vencimientos y Rubros */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* Gráfico de Vencimientos Semanales */}
                <div className="card p-6 space-y-4">
                  <div className="flex items-center justify-between">
                    <div>
                      <h3 className="font-bold text-base text-gray-900 dark:text-white flex items-center gap-2">
                        <Clock className="w-5 h-5 text-amber-500" />
                        Curva de Vencimientos Semanales
                      </h3>
                      <p className="text-xs text-gray-500 mt-0.5">Distribución cronológica de compromisos de pago</p>
                    </div>
                  </div>

                  <div className="h-64">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={weeklyDueData}>
                        <CartesianGrid strokeDasharray="3 3" opacity={0.15} />
                        <XAxis dataKey="name" fontSize={11} />
                        <YAxis tickFormatter={v => `${(v / 1_000_000).toFixed(0)}M`} fontSize={11} />
                        <Tooltip formatter={(v: any) => [formatPYG(Number(v)), "Monto"]} />
                        <Bar dataKey="monto" radius={[6, 6, 0, 0]}>
                          {weeklyDueData.map((entry, index) => (
                            <Cell key={`cell-${index}`} fill={entry.name === "Vencidas" ? "#ef4444" : entry.name === "Semana 1" ? "#f59e0b" : "#3b82f6"} />
                          ))}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                {/* Top Proveedores Acreedores */}
                <div className="card p-6 space-y-4">
                  <div className="flex items-center justify-between">
                    <div>
                      <h3 className="font-bold text-base text-gray-900 dark:text-white flex items-center gap-2">
                        <Building2 className="w-5 h-5 text-primary" />
                        Top Proveedores con Mayor Saldo Pendiente
                      </h3>
                      <p className="text-xs text-gray-500 mt-0.5">Concentración de deuda comercial</p>
                    </div>
                  </div>

                  <div className="space-y-3 max-h-64 overflow-y-auto">
                    {aging.slice(0, 8).map((sup: any) => (
                      <div
                        key={sup.supplier_id}
                        onClick={() => {
                          if (sup.supplier_id) {
                            setSelected360SupplierId(sup.supplier_id)
                            setSelected360SupplierNombre(sup.razon_social || sup.supplier_name)
                          }
                        }}
                        className="p-3 rounded-xl border bg-gray-50/50 dark:bg-slate-800/40 hover:bg-rose-50/50 dark:hover:bg-rose-950/20 border-slate-200 dark:border-slate-800 hover:border-rose-300 transition cursor-pointer flex items-center justify-between text-xs group"
                        title="Ver Visión 360° del Proveedor"
                      >
                        <div>
                          <div className="font-bold text-gray-900 dark:text-white group-hover:text-rose-600 flex items-center gap-1.5 transition">
                            <span>{sup.razon_social || sup.supplier_name || "Proveedor"}</span>
                            <span className="text-[10px] px-1.5 py-0.2 rounded bg-rose-100 dark:bg-rose-950 text-rose-600 font-extrabold opacity-0 group-hover:opacity-100 transition">
                              360°
                            </span>
                          </div>
                          <div className="text-gray-400 text-[11px] mt-0.5">
                            {sup.vencido > 0 ? (
                              <span className="text-red-500 font-semibold">Vencido: {formatPYG(sup.vencido)}</span>
                            ) : (
                              <span className="text-emerald-500 font-semibold">Al día</span>
                            )}
                          </div>
                        </div>
                        <div className="text-right">
                          <span className="font-mono font-bold text-sm text-gray-900 dark:text-white group-hover:text-rose-600 transition">
                            {formatPYG(sup.total_pendiente || sup.saldo_total || sup.total || 0)}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              {/* Alertas Inteligentes del Finance Agent */}
              <div className="card p-6 bg-gradient-to-br from-indigo-50 to-blue-50/50 dark:from-slate-800/90 dark:to-slate-900 border border-indigo-100 dark:border-indigo-900/40 flex items-start gap-4">
                <Sparkles className="w-6 h-6 text-indigo-600 dark:text-amber-400 shrink-0 mt-1" />
                <div className="space-y-1">
                  <h4 className="font-bold text-sm text-gray-900 dark:text-white">Recomendación de Tesorería Supermercado</h4>
                  <p className="text-xs text-gray-500 dark:text-gray-400 leading-relaxed">
                    Existen <span className="font-bold text-emerald-600 dark:text-emerald-400">{formatPYG(totalSaldoDisponibleNC)}</span> en notas de crédito disponibles para compensar. Te sugerimos generar un <strong>Lote de Pago (Payment Run)</strong> para consolidar las facturas de la semana y aplicar las retenciones impositivas de IVA correspondientes.
                  </p>
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: CUENTAS POR PAGAR (AP) */}
          {tab === "ap" && (
            <div className="space-y-6">
              {/* ── DETALLE DEL PROVEEDOR SELECCIONADO (ARMADO DE OP / PREPARACIÓN DE PAGO) ── */}
              {selectedSupplierId && currentSelectedSupplier ? (
                <div className="space-y-6 animate-fade-in">
                  {/* Top Bar Navegación & Datos del Proveedor */}
                  <div className="card p-6 bg-gradient-to-br from-slate-900 via-slate-800 to-indigo-950/70 border border-indigo-500/30 text-white shadow-xl">
                    <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                      <div className="space-y-2">
                        <button
                          onClick={() => setSelectedSupplierId(null)}
                          className="inline-flex items-center gap-2 text-xs font-semibold text-indigo-300 hover:text-white transition py-1 px-2.5 rounded-lg bg-indigo-950/60 border border-indigo-500/30 hover:bg-indigo-900/60"
                        >
                          <ArrowLeft className="w-3.5 h-3.5" />
                          Volver a Todos los Proveedores
                        </button>
                        <div className="flex items-center gap-3 flex-wrap">
                          <div className="w-12 h-12 rounded-xl bg-indigo-600/30 border border-indigo-400/40 text-indigo-300 flex items-center justify-center font-bold text-lg">
                            <Building2 className="w-6 h-6" />
                          </div>
                          <div>
                            <div className="flex items-center gap-2 flex-wrap">
                              <h3 className="text-xl font-extrabold text-white">
                                {currentSelectedSupplier.supplier_nombre}
                              </h3>
                              {currentSelectedSupplier.ruc && (
                                <span className="text-xs font-mono px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-gray-300">
                                  RUC: {currentSelectedSupplier.ruc}
                                </span>
                              )}
                              <span className="text-xs px-2.5 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-500/30 font-semibold">
                                {currentSelectedSupplier.pendingInvoices.length} factura(s) pendiente(s)
                              </span>
                            </div>
                            <p className="text-xs text-gray-400 mt-0.5">
                              Seleccioná las facturas y compensaciones con Notas de Crédito para generar la Proforma o emitir la Orden de Pago (OP).
                            </p>
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 self-start md:self-center flex-wrap">
                        <button
                          type="button"
                          onClick={() => handleOpenAgreementsModal(currentSelectedSupplier)}
                          className="btn-ghost text-xs text-indigo-300 hover:text-white border border-indigo-500/40 py-2 px-3 flex items-center gap-1.5 bg-indigo-950/40 rounded-xl"
                          title="Definir o modificar acuerdos comerciales de pago"
                        >
                          <Handshake className="w-4 h-4 text-indigo-400" />
                          <span>Acuerdos Comerciales</span>
                        </button>

                        <button
                          type="button"
                          onClick={() => {
                            if (currentSelectedSupplier.supplier_id) {
                              setSelected360SupplierId(currentSelectedSupplier.supplier_id)
                              setSelected360SupplierNombre(currentSelectedSupplier.supplier_nombre)
                            }
                          }}
                          className="btn-ghost text-xs text-indigo-300 hover:text-white border border-indigo-500/30 py-2 px-3 flex items-center gap-1.5"
                          title="Abrir Historial y Visión 360°"
                        >
                          <Eye className="w-4 h-4" />
                          <span>Visión 360°</span>
                        </button>
                      </div>
                    </div>

                    {/* Barra Informativa de Acuerdos Comerciales Pactados */}
                    <div className="mt-4 pt-3 border-t border-slate-700/60 flex flex-wrap items-center justify-between gap-3 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-gray-400 font-semibold flex items-center gap-1">
                          <Handshake className="w-3.5 h-3.5 text-indigo-400" />
                          Acuerdos Pactados:
                        </span>
                        <span className="px-2 py-0.5 rounded-lg bg-slate-800 border border-slate-700 text-gray-200">
                          Plazo Factura: <strong className="text-white font-mono">{currentSelectedSupplier.plazo_credito_factura_dias > 0 ? `${currentSelectedSupplier.plazo_credito_factura_dias} días` : "Contado"}</strong>
                        </span>
                        <span className="px-2 py-0.5 rounded-lg bg-slate-800 border border-slate-700 text-gray-200">
                          Plazo Cheque: <strong className="text-white font-mono">{currentSelectedSupplier.plazo_credito_cheque_dias > 0 ? `${currentSelectedSupplier.plazo_credito_cheque_dias} días` : "Sin diferido"}</strong>
                        </span>
                        {currentSelectedSupplier.formas_pago_acordadas && currentSelectedSupplier.formas_pago_acordadas.length > 0 ? (
                          currentSelectedSupplier.formas_pago_acordadas.map((fId: string) => {
                            const opt = FORMAS_PAGO_ACORDADAS_OPCIONES.find(o => o.id === fId)
                            return (
                              <span key={fId} className="px-2 py-0.5 rounded-lg bg-indigo-950/60 border border-indigo-800/60 text-indigo-300 font-medium">
                                {opt?.icon || "•"} {opt?.label || fId}
                              </span>
                            )
                          })
                        ) : (
                          <span className="text-gray-400 italic text-[11px]">
                            Sin formas de pago especificadas
                          </span>
                        )}
                      </div>
                      {currentSelectedSupplier.acuerdo_pago_notas && (
                        <div className="text-gray-300 italic text-[11px] bg-slate-900/60 px-2.5 py-1 rounded-lg border border-slate-800">
                          Nota: “{currentSelectedSupplier.acuerdo_pago_notas}”
                        </div>
                      )}
                    </div>

                    {/* Banner Informativo de 3-Way Match y Solicitudes de NC (SNC) */}
                    {(() => {
                      const supId = currentSelectedSupplier.supplier_id
                      const pendingSncs = supplierNcRequests.filter((snc: any) =>
                        String(snc.supplier_id) === String(supId) &&
                        ["pendiente_entrega", "entregada_parcial", "pendiente"].includes(snc.estado)
                      )
                      const resolvedSncs = supplierNcRequests.filter((snc: any) =>
                        String(snc.supplier_id) === String(supId) &&
                        snc.estado === "resuelta"
                      )
                      const blockedInvoices = currentSelectedSupplier.pendingInvoices.filter((inv: any) =>
                        inv.bloqueada_para_pago || inv.estado === "retenida_discrepancia"
                      )

                      if (pendingSncs.length === 0 && resolvedSncs.length === 0 && blockedInvoices.length === 0) return null

                      const totalMontoReclamado = pendingSncs.reduce((acc: number, s: any) => acc + Number(s.monto_reclamado || 0), 0)
                      const totalMontoResuelto = resolvedSncs.reduce((acc: number, s: any) => acc + Number(s.nc_recibida_monto || s.monto_reclamado || 0), 0)

                      return (
                        <div className="mt-4 p-4 rounded-xl bg-amber-950/40 border border-amber-500/50 text-amber-200">
                          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
                            <div className="flex items-start gap-3">
                              <ShieldAlert className="w-5 h-5 text-amber-400 mt-0.5 shrink-0" />
                              <div className="space-y-1">
                                <h5 className="font-bold text-sm text-amber-300 flex items-center gap-2">
                                  <span>Control 3-Way Match: Solicitudes de NC & Discrepancias Físicas</span>
                                  <span className="text-[10px] font-extrabold uppercase px-2 py-0.5 rounded-full bg-amber-500/20 border border-amber-500/40 text-amber-300">
                                    {pendingSncs.length} Pendientes · {resolvedSncs.length} Resueltas
                                  </span>
                                </h5>
                                <p className="text-xs text-amber-200/80">
                                  {pendingSncs.length > 0 ? (
                                    <>Reclamos pendientes de compensación fiscal por <strong className="font-mono text-white underline">{formatPYG(totalMontoReclamado)}</strong> ({blockedInvoices.length} facturas retenidas).</>
                                  ) : (
                                    <>Todas las discrepancias registradas de este proveedor han sido <strong className="text-emerald-400">compensadas formalmente con Notas de Crédito</strong> ({formatPYG(totalMontoResuelto)}).</>
                                  )}
                                </p>
                              </div>
                            </div>

                            {/* Selector de Pestaña: Pendientes vs Resueltas */}
                            <div className="flex items-center gap-1.5 self-start md:self-auto bg-amber-950/80 p-1 rounded-lg border border-amber-600/30">
                              <button
                                type="button"
                                onClick={() => setSncBannerTab("pendientes")}
                                className={`px-2.5 py-1 rounded text-xs font-bold transition flex items-center gap-1 ${
                                  sncBannerTab === "pendientes"
                                    ? "bg-amber-500 text-slate-950 shadow"
                                    : "text-amber-300 hover:text-white"
                                }`}
                              >
                                <Clock className="w-3 h-3" />
                                <span>Pendientes ({pendingSncs.length})</span>
                              </button>
                              <button
                                type="button"
                                onClick={() => setSncBannerTab("resueltas")}
                                className={`px-2.5 py-1 rounded text-xs font-bold transition flex items-center gap-1 ${
                                  sncBannerTab === "resueltas"
                                    ? "bg-emerald-500 text-slate-950 shadow"
                                    : "text-emerald-300 hover:text-white"
                                }`}
                              >
                                <CheckCircle className="w-3 h-3" />
                                <span>Resueltas / Historial ({resolvedSncs.length})</span>
                              </button>
                            </div>
                          </div>

                          {/* LISTADO: SNCs PENDIENTES */}
                          {sncBannerTab === "pendientes" && (
                            pendingSncs.length === 0 ? (
                              <div className="mt-3 p-4 rounded-lg bg-emerald-950/40 border border-emerald-500/30 text-xs text-emerald-300 text-center flex items-center justify-center gap-2">
                                <CheckCircle className="w-4 h-4 text-emerald-400" />
                                <span>No hay Solicitudes de NC pendientes de entrega por parte de este proveedor.</span>
                              </div>
                            ) : (
                              <div className="mt-3 pt-3 border-t border-amber-500/20 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2">
                                {pendingSncs.map((snc: any) => {
                                  const linkedInv = invoices.find((i: any) => String(i.id) === String(snc.invoice_id))
                                  const sncFecha = snc.created_at ? formatDate(snc.created_at) : (snc.fecha ? formatDate(snc.fecha) : null)
                                  return (
                                    <div key={snc.id} className="bg-amber-900/30 border border-amber-600/30 rounded-lg p-3 text-xs space-y-2 flex flex-col justify-between">
                                      <div className="space-y-1.5">
                                        <div className="flex items-center justify-between">
                                          <div className="flex items-center gap-1.5">
                                            <span className="font-mono font-bold text-amber-300">{snc.numero_solicitud || "SNC"}</span>
                                            {sncFecha && (
                                              <span className="text-[10px] text-amber-300/70 font-mono">({sncFecha})</span>
                                            )}
                                          </div>
                                          <span className="font-mono font-bold text-rose-400">₲ {Number(snc.monto_reclamado || 0).toLocaleString("es-PY")}</span>
                                        </div>

                                        <div className="flex items-center gap-1.5 text-[11px] text-amber-200/90 font-mono bg-amber-950/50 px-2 py-1 rounded border border-amber-600/20">
                                          <Receipt className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                                          <span>Factura:</span>
                                          <strong className="text-white font-bold">
                                            {linkedInv?.numero_factura || (snc.invoice_id ? `ID #${String(snc.invoice_id).slice(0, 8)}` : "S/F vinculada")}
                                          </strong>
                                        </div>

                                        <p className="text-[11px] text-amber-200/70 truncate" title={snc.observaciones || snc.tipo_motivo}>
                                          {snc.observaciones || snc.tipo_motivo || "Diferencia de recepción en muelle"}
                                        </p>
                                        <div className="text-[10px] text-amber-400/80 font-mono">
                                          Estado: <span className="uppercase font-semibold">{snc.estado?.replace("_", " ")}</span>
                                        </div>
                                      </div>
                                      <div className="flex items-center gap-1.5 mt-1">
                                        <button
                                          type="button"
                                          onClick={() => handleOpenResolveNcModal(snc)}
                                          className="flex-1 py-1.5 px-2.5 rounded-lg bg-emerald-600/90 hover:bg-emerald-600 text-white font-bold text-[11px] flex items-center justify-center gap-1.5 shadow-sm transition active:scale-[0.98]"
                                        >
                                          <FileCheck className="w-3.5 h-3.5" />
                                          <span>Cargar NC</span>
                                        </button>
                                        <button
                                          type="button"
                                          onClick={() => handleDismissSnc(snc)}
                                          title="Archivar o desvincular del histórico (ej. si la factura ya fue pagada)"
                                          className="py-1.5 px-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-gray-300 hover:text-white font-medium text-[11px] flex items-center justify-center gap-1 border border-slate-700 transition"
                                        >
                                          <Archive className="w-3.5 h-3.5" />
                                          <span>Archivar</span>
                                        </button>
                                      </div>
                                    </div>
                                  )
                                })}
                              </div>
                            )
                          )}

                          {/* LISTADO: SNCs RESUELTAS / HISTÓRICO */}
                          {sncBannerTab === "resueltas" && (
                            resolvedSncs.length === 0 ? (
                              <div className="mt-3 p-4 rounded-lg bg-amber-950/40 border border-amber-600/30 text-xs text-amber-300 text-center">
                                No se registran Solicitudes de NC resueltas para este proveedor.
                              </div>
                            ) : (
                              <div className="mt-3 pt-3 border-t border-emerald-500/20 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2">
                                {resolvedSncs.map((snc: any) => {
                                  const linkedInv = invoices.find((i: any) => String(i.id) === String(snc.invoice_id))
                                  const resolvedFecha = snc.resolved_at ? formatDate(snc.resolved_at) : (snc.nc_recibida_fecha ? formatDate(snc.nc_recibida_fecha) : null)
                                  return (
                                    <div key={snc.id} className="bg-emerald-950/40 border border-emerald-600/40 rounded-lg p-3 text-xs space-y-2 flex flex-col justify-between">
                                      <div className="space-y-1.5">
                                        <div className="flex items-center justify-between">
                                          <div className="flex items-center gap-1.5">
                                            <span className="font-mono font-bold text-emerald-300">{snc.numero_solicitud || "SNC"}</span>
                                            <span className="inline-flex items-center gap-0.5 text-[9px] font-bold text-emerald-400 bg-emerald-900/60 px-1.5 py-0.5 rounded border border-emerald-600/40">
                                              <CheckCircle className="w-2.5 h-2.5" /> RESUELTA
                                            </span>
                                          </div>
                                          <span className="font-mono font-bold text-emerald-400">₲ {Number(snc.nc_recibida_monto || snc.monto_reclamado || 0).toLocaleString("es-PY")}</span>
                                        </div>

                                        <div className="flex items-center gap-1.5 text-[11px] text-gray-300 font-mono bg-slate-900/60 px-2 py-1 rounded border border-gray-700/60">
                                          <Receipt className="w-3.5 h-3.5 text-gray-400 shrink-0" />
                                          <span>Factura:</span>
                                          <strong className="text-white font-bold">
                                            {linkedInv?.numero_factura || (snc.invoice_id ? `ID #${String(snc.invoice_id).slice(0, 8)}` : "S/F vinculada")}
                                          </strong>
                                        </div>

                                        <div className="p-2 rounded bg-emerald-900/20 border border-emerald-600/30 text-[11px] text-emerald-200 space-y-0.5">
                                          <div className="font-bold text-white flex items-center justify-between">
                                            <span>NC Proveedor N° {snc.nc_recibida_numero || "—"}</span>
                                            {resolvedFecha && <span className="text-[10px] text-emerald-300/70 font-normal">{resolvedFecha}</span>}
                                          </div>
                                          {snc.nc_recibida_timbrado && (
                                            <div className="text-[10px] text-emerald-300/80 font-mono">
                                              Timbrado: {snc.nc_recibida_timbrado}
                                            </div>
                                          )}
                                        </div>

                                        {snc.observaciones && (
                                          <p className="text-[10px] text-gray-400 truncate" title={snc.observaciones}>
                                            {snc.observaciones}
                                          </p>
                                        )}
                                      </div>
                                    </div>
                                  )
                                })}
                              </div>
                            )
                          )}

                          {/* ── ASISTENTE DE CALCE INTELIGENTE DE NCs SUELTAS / E-MAIL ── */}
                          {(() => {
                            // Identificar NCs del proveedor que tienen saldo disponible y no están atadas
                            const availableNcs = (currentSelectedSupplier.creditNotes || []).filter((nc: any) => {
                              const s = Number(nc.saldo_disponible !== undefined ? nc.saldo_disponible : nc.monto || 0)
                              return s > 0 && !nc.cancelado
                            })

                            if (availableNcs.length === 0 || pendingSncs.length === 0) return null

                            // Buscar coincidencias entre NCs libres y SNCs pendientes
                            const suggestions: Array<{
                              nc: any
                              snc: any
                              saldoNc: number
                              montoSnc: number
                              matchType: "exacto" | "parcial" | "excedente"
                              diff: number
                            }> = []

                            availableNcs.forEach((nc: any) => {
                              const saldoNc = Number(nc.saldo_disponible !== undefined ? nc.saldo_disponible : nc.monto || 0)
                              pendingSncs.forEach((snc: any) => {
                                const montoSnc = Number(snc.monto_reclamado || 0)
                                const diff = Math.abs(saldoNc - montoSnc)
                                // Coincidencia exacta o parcial relevante
                                if (diff === 0) {
                                  suggestions.push({ nc, snc, saldoNc, montoSnc, matchType: "exacto", diff: 0 })
                                } else if (saldoNc < montoSnc) {
                                  suggestions.push({ nc, snc, saldoNc, montoSnc, matchType: "parcial", diff: montoSnc - saldoNc })
                                } else {
                                  suggestions.push({ nc, snc, saldoNc, montoSnc, matchType: "excedente", diff: saldoNc - montoSnc })
                                }
                              })
                            })

                            if (suggestions.length === 0) return null

                            // Tomar las mejores sugerencias (priorizando exacta)
                            const sortedSuggestions = suggestions.sort((a, b) => {
                              if (a.matchType === "exacto" && b.matchType !== "exacto") return -1
                              if (b.matchType === "exacto" && a.matchType !== "exacto") return 1
                              return a.diff - b.diff
                            }).slice(0, 3)

                            return (
                              <div className="mt-3 pt-3 border-t border-amber-500/30 space-y-2">
                                <div className="flex items-center gap-2">
                                  <span className="flex h-2 w-2 relative">
                                    <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                                    <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
                                  </span>
                                  <h6 className="text-xs font-bold text-amber-200 uppercase tracking-wider flex items-center gap-1.5">
                                    <span>Sugerencias de Calce Inteligente (NCs Recibidas por E-mail / Sueltas)</span>
                                  </h6>
                                </div>

                                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2">
                                  {sortedSuggestions.map((sug, idx) => {
                                    const linkedInv = invoices.find((i: any) => String(i.id) === String(sug.snc.invoice_id))
                                    return (
                                      <div
                                        key={idx}
                                        className="bg-emerald-950/40 border border-emerald-500/40 rounded-lg p-2.5 text-xs space-y-2 flex flex-col justify-between"
                                      >
                                        <div className="space-y-1">
                                          <div className="flex items-center justify-between">
                                            <span className="font-mono font-bold text-emerald-300">
                                              NC N° {sug.nc.numero || "S/N"}
                                            </span>
                                            <span className={`text-[10px] font-extrabold px-1.5 py-0.5 rounded uppercase ${
                                              sug.matchType === "exacto"
                                                ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                                                : "bg-amber-500/20 text-amber-300 border border-amber-500/40"
                                            }`}>
                                              {sug.matchType === "exacto" ? "Coincidencia Exacta" : sug.matchType === "parcial" ? "Cobertura Parcial" : "Excede SNC"}
                                            </span>
                                          </div>

                                          <div className="text-[11px] text-gray-300 font-mono">
                                            Saldo NC: <strong className="text-emerald-400">₲ {sug.saldoNc.toLocaleString("es-PY")}</strong>
                                            {" ➔ "} Reclamo {sug.snc.numero_solicitud}: <strong className="text-rose-400">₲ {sug.montoSnc.toLocaleString("es-PY")}</strong>
                                          </div>

                                          {linkedInv && (
                                            <div className="text-[10px] text-gray-400 truncate">
                                              Factura Atada: <strong className="text-white">{linkedInv.numero_factura}</strong>
                                            </div>
                                          )}

                                          {sug.diff > 0 && sug.matchType === "parcial" && (
                                            <div className="text-[10px] text-amber-300/90 italic">
                                              Diferencia restante que quedará pendiente: ₲ {sug.diff.toLocaleString("es-PY")}
                                            </div>
                                          )}
                                        </div>

                                        <button
                                          type="button"
                                          onClick={() => {
                                            setSelectedNcRequestForResolve(sug.snc)
                                            setResolveNcForm({
                                              nc_recibida_numero: sug.nc.numero || "",
                                              nc_recibida_timbrado: sug.nc.timbrado || "",
                                              nc_recibida_monto: Math.min(sug.saldoNc, sug.montoSnc),
                                              nc_recibida_fecha: sug.nc.fecha ? String(sug.nc.fecha).slice(0, 10) : getTodayAsuncion(),
                                              nc_recibida_cdc: "",
                                              observaciones: `Imputación de NC suelta ${sug.nc.numero} recibida por e-mail a la ${sug.snc.numero_solicitud}`,
                                            })
                                            setShowResolveNcModal(true)
                                          }}
                                          className="w-full mt-1 py-1.5 px-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-[11px] flex items-center justify-center gap-1.5 shadow-sm transition active:scale-[0.98]"
                                        >
                                          <Check className="w-3.5 h-3.5" />
                                          <span>Aplicar a {sug.snc.numero_solicitud}</span>
                                        </button>
                                      </div>
                                    )
                                  })}
                                </div>
                              </div>
                            )
                          })()}
                        </div>
                      )
                    })()}

                    {/* Resumen Financiero Consolidado del Proveedor (5 Métricas) */}
                    <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-5 gap-3 mt-4 pt-4 border-t border-slate-700/60">
                      {/* 1. Deuda Total Compuesta */}
                      <div className="bg-gradient-to-br from-indigo-950/40 to-slate-900/60 p-3.5 rounded-xl border border-indigo-500/30">
                        <span className="text-[10px] uppercase font-bold text-indigo-300 tracking-wider block">
                          Deuda Total Compuesta
                        </span>
                        <span className="text-lg font-bold font-mono text-white block mt-1">
                          {formatPYG(currentSelectedSupplier.deudaTotalCompuesta)}
                        </span>
                        <span className="text-[11px] text-indigo-300/80 block truncate">
                          Facturas + Cheques Diferidos
                        </span>
                      </div>

                      {/* 2. Facturas Pendientes Exigibles */}
                      <div className="bg-slate-950/50 p-3.5 rounded-xl border border-slate-800">
                        <span className="text-[10px] uppercase font-bold text-gray-400 tracking-wider block">
                          Facturas Exigibles
                        </span>
                        <span className="text-lg font-bold font-mono text-white block mt-1">
                          {formatPYG(currentSelectedSupplier.deudaConsolidada)}
                        </span>
                        <span className="text-[11px] text-gray-500">
                          {currentSelectedSupplier.pendingInvoices.length} facturas pendientes
                        </span>
                      </div>

                      {/* 3. Cheques Diferidos en Tránsito */}
                      <div className="bg-slate-950/50 p-3.5 rounded-xl border border-blue-900/40">
                        <div className="flex items-center justify-between">
                          <span className="text-[10px] uppercase font-bold text-blue-400 tracking-wider block">
                            Cheques Dif. Tránsito
                          </span>
                          {currentSelectedSupplier.cantidadChequesDiferidos > 0 && (
                            <button
                              type="button"
                              onClick={() => setViewingChequesSupplier(currentSelectedSupplier)}
                              className="text-[10px] text-blue-400 hover:underline font-bold"
                            >
                              Ver
                            </button>
                          )}
                        </div>
                        <span className="text-lg font-bold font-mono text-blue-300 block mt-1">
                          {formatPYG(currentSelectedSupplier.montoChequesDiferidos)}
                        </span>
                        <span className="text-[11px] text-blue-400/80">
                          {currentSelectedSupplier.cantidadChequesDiferidos} emitidos no compensados
                        </span>
                      </div>

                      {/* 4. NCs y Devoluciones a Favor */}
                      <div className="bg-slate-950/50 p-3.5 rounded-xl border border-purple-900/30">
                        <span className="text-[10px] uppercase font-bold text-purple-400 tracking-wider block">
                          NCs & Créditos a Favor
                        </span>
                        <span className="text-lg font-bold font-mono text-purple-300 block mt-1">
                          {formatPYG(currentSelectedSupplier.ncConsolidada + currentSelectedSupplier.ncNoRegistrada)}
                        </span>
                        <span className="text-[11px] text-purple-400/80 truncate block">
                          {currentSelectedSupplier.creditNotes.length} NCs ({formatPYG(currentSelectedSupplier.ncConsolidada)})
                        </span>
                      </div>

                      {/* 5. Neto Exigible Teórico */}
                      <div className="bg-emerald-950/30 p-3.5 rounded-xl border border-emerald-500/30">
                        <span className="text-[10px] uppercase font-bold text-emerald-400 tracking-wider block">
                          Neto Exigible Estimado
                        </span>
                        <span className="text-lg font-bold font-mono text-emerald-300 block mt-1">
                          {formatPYG(currentSelectedSupplier.netoExigible)}
                        </span>
                        <span className="text-[11px] text-emerald-400/80">
                          Facturas netas menos NCs
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* ── TABLA DE COMPROBANTES DEL PROVEEDOR (FACTURAS, NCs Y DEVOLUCIONES) ── */}
                  <div className="card p-0 overflow-hidden border border-gray-200 dark:border-gray-800 shadow-sm">
                    {/* Header con Tabs de Filtrado, Buscador y Botones de Selección */}
                    <div className="p-4 bg-gray-50 dark:bg-slate-800/80 border-b border-gray-200 dark:border-gray-700 flex flex-col gap-3">
                      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
                        <div className="space-y-1">
                          <div className="flex items-center gap-2">
                            <Receipt className="w-4 h-4 text-indigo-500" />
                            <h4 className="text-sm font-bold text-gray-900 dark:text-white uppercase tracking-wider">
                              Comprobantes & Deducciones del Proveedor
                            </h4>
                            <span className="text-xs px-2.5 py-0.5 rounded-full bg-indigo-100 text-indigo-800 dark:bg-indigo-900/40 dark:text-indigo-300 font-bold">
                              {selectedOpInvoiceIds.size} facturas + {selectedOpCreditNoteIds.size} NCs + {selectedOpReturnIds.size} devs. marcadas
                            </span>
                          </div>
                          <p className="text-xs text-gray-500">
                            Seleccioná las facturas a pagar y las Notas de Crédito / Devoluciones que compensarán la Orden de Pago.
                          </p>
                        </div>

                          {/* Selector de Tabs de Comprobantes */}
                          {(() => {
                            const freeNcCount = unifiedSupplierDocs.filter(d => d.docType === "nota_credito").length
                            const supId = currentSelectedSupplier.supplier_id
                            const pendingSncs = supplierNcRequests.filter((snc: any) =>
                              String(snc.supplier_id) === String(supId) &&
                              ["pendiente_entrega", "entregada_parcial", "pendiente"].includes(snc.estado)
                            )
                            return (
                              <div className="flex items-center gap-1 p-1 bg-gray-200/70 dark:bg-slate-900 rounded-lg text-xs font-semibold flex-wrap">
                                <button
                                  type="button"
                                  onClick={() => setDetailDocFilter("todos")}
                                  className={`px-2.5 py-1 rounded-md transition ${
                                    detailDocFilter === "todos"
                                      ? "bg-white dark:bg-indigo-600 text-gray-900 dark:text-white shadow-sm"
                                      : "text-gray-500 hover:text-gray-900 dark:hover:text-white"
                                  }`}
                                >
                                  Todos ({currentSelectedSupplier.pendingInvoices.length + freeNcCount + currentSelectedSupplier.devolucionesPendientes.length + (currentSelectedSupplier.chequesDiferidos?.length || 0)})
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDetailDocFilter("facturas")}
                                  className={`px-2.5 py-1 rounded-md transition ${
                                    detailDocFilter === "facturas"
                                      ? "bg-white dark:bg-indigo-600 text-gray-900 dark:text-white shadow-sm"
                                      : "text-gray-500 hover:text-gray-900 dark:hover:text-white"
                                  }`}
                                >
                                  Facturas ({currentSelectedSupplier.pendingInvoices.length})
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDetailDocFilter("cheques")}
                                  className={`px-2.5 py-1 rounded-md transition ${
                                    detailDocFilter === "cheques"
                                      ? "bg-blue-100 dark:bg-blue-600 text-blue-900 dark:text-white shadow-sm"
                                      : "text-gray-500 hover:text-blue-600 dark:hover:text-blue-300"
                                  }`}
                                >
                                  Cheques Dif. ({currentSelectedSupplier.chequesDiferidos?.length || 0})
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDetailDocFilter("notas_credito")}
                                  className={`px-2.5 py-1 rounded-md transition ${
                                    detailDocFilter === "notas_credito"
                                      ? "bg-purple-100 dark:bg-purple-600 text-purple-900 dark:text-white shadow-sm"
                                      : "text-gray-500 hover:text-purple-600 dark:hover:text-purple-300"
                                  }`}
                                  title="Notas de crédito libres / no imputadas a una factura específica"
                                >
                                  NCs Libres ({freeNcCount})
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDetailDocFilter("devoluciones")}
                                  className={`px-2.5 py-1 rounded-md transition ${
                                    detailDocFilter === "devoluciones"
                                      ? "bg-amber-100 dark:bg-amber-600 text-amber-900 dark:text-white shadow-sm"
                                      : "text-gray-500 hover:text-amber-600 dark:hover:text-amber-300"
                                  }`}
                                >
                                  Reclamos SNC / Devoluciones ({currentSelectedSupplier.devolucionesPendientes.length})
                                </button>
                                {pendingSncs.length > 0 && (
                                  <span className="px-2 py-1 rounded-md bg-amber-500/20 text-amber-400 font-bold border border-amber-500/40 text-[11px] flex items-center gap-1">
                                    <ShieldAlert className="w-3.5 h-3.5" /> {pendingSncs.length} SNCs Activas
                                  </span>
                                )}
                              </div>
                            )
                          })()}
                      </div>

                      {/* Fila 2: Buscador por N° Factura / NC y Botones Marcar / Desmarcar */}
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 pt-2 border-t border-gray-200 dark:border-gray-700/80">
                        {/* Input de Búsqueda rápida */}
                        <div className="relative flex-1 max-w-sm sm:max-w-md">
                          <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                          <input
                            type="text"
                            value={detailDocSearch}
                            onChange={(e) => setDetailDocSearch(e.target.value)}
                            placeholder="Buscar por N° factura (ej: 001-002-...), AUTO-REC, OC, NC o timbrado..."
                            className="w-full pl-9 pr-8 py-1.5 text-xs bg-white dark:bg-slate-900 border border-gray-300 dark:border-gray-700 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 transition text-gray-900 dark:text-gray-100 placeholder-gray-400"
                          />
                          {detailDocSearch && (
                            <button
                              type="button"
                              onClick={() => setDetailDocSearch("")}
                              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
                              title="Limpiar búsqueda"
                            >
                              <X className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>

                        {/* Botones de Acción de Selección */}
                        <div className="flex items-center gap-2 flex-wrap">
                          {/* Botón Marcar Visibles */}
                          <button
                            type="button"
                            onClick={handleSelectAllVisibleDocs}
                            disabled={visibleSelectableDocs.length === 0}
                            className="btn-ghost text-xs py-1.5 px-3 flex items-center gap-1.5 border border-indigo-200 dark:border-indigo-800 bg-indigo-50/60 dark:bg-indigo-950/40 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100 dark:hover:bg-indigo-900/60 rounded-lg transition disabled:opacity-40 font-medium cursor-pointer"
                            title="Marcar todas las facturas y NCs visibles bajo este filtro"
                          >
                            <CheckSquare className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
                            <span>Marcar Visibles ({visibleSelectableDocs.length})</span>
                          </button>

                          {/* Botón Desmarcar Visibles */}
                          <button
                            type="button"
                            onClick={handleDeselectAllVisibleDocs}
                            disabled={visibleSelectedDocs.length === 0}
                            className="btn-ghost text-xs py-1.5 px-3 flex items-center gap-1.5 border border-gray-300 dark:border-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-slate-700 rounded-lg transition disabled:opacity-40 font-medium cursor-pointer"
                            title="Desmarcar comprobantes visibles"
                          >
                            <Square className="w-3.5 h-3.5 text-gray-500" />
                            <span>Desmarcar Visibles ({visibleSelectedDocs.length})</span>
                          </button>

                          {/* Botón Desmarcar Todo (limpia toda la selección del proveedor) */}
                          {totalSelectedCount > 0 && (
                            <button
                              type="button"
                              onClick={handleDeselectAllDocs}
                              className="btn-ghost text-xs py-1.5 px-3 flex items-center gap-1.5 border border-rose-200 dark:border-rose-900/50 bg-rose-50/50 dark:bg-rose-950/30 text-rose-700 dark:text-rose-300 hover:bg-rose-100 dark:hover:bg-rose-900/50 rounded-lg transition font-medium cursor-pointer"
                              title="Limpiar todas las selecciones marcadas en este proveedor"
                            >
                              <RotateCcw className="w-3.5 h-3.5 text-rose-500" />
                              <span>Desmarcar Todo ({totalSelectedCount})</span>
                            </button>
                          )}

                          {/* Botón Desvincular / Archivar NCs Seleccionadas */}
                          {selectedOpCreditNoteIds.size > 0 && (
                            <button
                              type="button"
                              onClick={() => handleArchiveCreditNotes(Array.from(selectedOpCreditNoteIds))}
                              disabled={archivingNc}
                              className="btn-ghost text-xs py-1.5 px-3.5 flex items-center gap-1.5 border border-amber-300 dark:border-amber-700/60 bg-amber-500/15 text-amber-800 dark:text-amber-300 hover:bg-amber-500/25 rounded-lg transition font-bold cursor-pointer disabled:opacity-50 shadow-sm"
                              title="Desvincular las NCs seleccionadas para que queden como histórico y no resten del saldo ni aparezcan activas"
                            >
                              {archivingNc ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin text-amber-600" />
                              ) : (
                                <Ban className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
                              )}
                              <span>Desvincular / Archivar NCs ({selectedOpCreditNoteIds.size})</span>
                            </button>
                          )}

                          {/* Botón Anular / Archivar Devoluciones y Reclamos Seleccionados */}
                          {selectedOpReturnIds.size > 0 && (
                            <button
                              type="button"
                              onClick={() => handleArchiveReturnsBatch(Array.from(selectedOpReturnIds))}
                              disabled={archivingReturn}
                              className="btn-ghost text-xs py-1.5 px-3.5 flex items-center gap-1.5 border border-rose-300 dark:border-rose-700/60 bg-rose-500/15 text-rose-800 dark:text-rose-300 hover:bg-rose-500/25 rounded-lg transition font-bold cursor-pointer disabled:opacity-50 shadow-sm"
                              title="Anular o archivar las devoluciones / reclamos seleccionados para que dejen de afectar el saldo"
                            >
                              {archivingReturn ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin text-rose-600" />
                              ) : (
                                <Ban className="w-3.5 h-3.5 text-rose-600 dark:text-rose-400" />
                              )}
                              <span>
                                {(() => {
                                  const selectedReturns = currentSelectedSupplier.devolucionesPendientes.filter(r => selectedOpReturnIds.has(r.id))
                                  const hasSnc = selectedReturns.some(r => r.tipo_origen === "solicitud_nc" || (r.codigo || "").startsWith("SNC-"))
                                  const hasDev = selectedReturns.some(r => r.tipo_origen !== "solicitud_nc" && !(r.codigo || "").startsWith("SNC-"))
                                  if (hasSnc && !hasDev) return `Archivar Solicitud NC (${selectedOpReturnIds.size})`
                                  if (hasDev && !hasSnc) return `Anular Devolución Física (${selectedOpReturnIds.size})`
                                  return `Anular / Archivar Reclamos y Devoluciones (${selectedOpReturnIds.size})`
                                })()}
                              </span>
                            </button>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Tabla de Documentos con Columnas Separadas */}
                    <div className="overflow-x-auto">
                      <table className="w-full text-left">
                        <thead>
                          <tr className="bg-gray-100/70 dark:bg-slate-800/50 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-200 dark:border-gray-700">
                            <th className="p-3.5 w-12 text-center">
                              <button
                                type="button"
                                onClick={handleToggleAllVisibleDocs}
                                disabled={visibleSelectableDocs.length === 0}
                                className="hover:scale-110 transition inline-flex items-center justify-center p-0.5 rounded cursor-pointer disabled:opacity-40"
                                title={allVisibleSelected ? "Desmarcar todos los comprobantes visibles" : "Marcar todos los comprobantes visibles"}
                              >
                                {allVisibleSelected ? (
                                  <CheckSquare className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
                                ) : visibleSelectedDocs.length > 0 ? (
                                  <div className="w-4 h-4 rounded border-2 border-indigo-500 bg-indigo-500/20 flex items-center justify-center">
                                    <div className="w-2 h-0.5 bg-indigo-600 dark:bg-indigo-300 rounded" />
                                  </div>
                                ) : (
                                  <Square className="w-5 h-5 text-gray-400 hover:text-gray-600" />
                                )}
                              </button>
                            </th>
                            <th className="p-3.5 w-32">Tipo Documento</th>
                            <th className="p-3.5 w-28">Timbrado / Banco</th>
                            <th className="p-3.5 w-36">N° Documento</th>
                            <th className="p-3.5 w-28">Emisión</th>
                            <th className="p-3.5 w-32">Vencimiento</th>
                            <th className="p-3.5 text-right w-36">Monto Original</th>
                            <th className="p-3.5 text-right w-36">Saldo / Exigible</th>
                            <th className="p-3.5 text-center w-28">Estado</th>
                            <th className="p-3.5 text-right w-28">Acción</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-100 dark:divide-gray-800 text-sm">
                          {unifiedSupplierDocs.length === 0 ? (
                            <tr>
                              <td colSpan={10} className="p-8 text-center text-xs text-gray-400">
                                {detailDocSearch ? (
                                  <div className="space-y-2">
                                    <p>No se encontraron comprobantes que coincidan con &quot;<span className="font-semibold text-gray-300">{detailDocSearch}</span>&quot;.</p>
                                    <button
                                      type="button"
                                      onClick={() => setDetailDocSearch("")}
                                      className="text-xs text-indigo-500 hover:underline inline-flex items-center gap-1 cursor-pointer"
                                    >
                                      <RotateCcw className="w-3 h-3" /> Limpiar filtro de búsqueda
                                    </button>
                                  </div>
                                ) : (
                                  "No se encontraron comprobantes para el filtro seleccionado."
                                )}
                              </td>
                            </tr>
                          ) : (
                            unifiedSupplierDocs.map(doc => {
                              const isFactura = doc.docType === "factura"
                              const isNC = doc.docType === "nota_credito"
                              const isDev = doc.docType === "devolucion"
                              const isCheque = doc.docType === "cheque"

                              const today = getTodayAsuncion()
                              const isVencida = isFactura && doc.fechaVencimiento && doc.fechaVencimiento < today
                              const vtoText = (isFactura || isCheque) ? getDaysDiffText(doc.fechaVencimiento) : null

                              const saldo = Number(doc.raw?.saldo_pendiente ?? doc.raw?.total ?? 0)
                              const retenido = Number(doc.raw?.monto_retenido_nc || 0)
                              const netoPayable = Math.max(0, saldo - retenido)

                              const isBloqueadaTotal = isFactura && (
                                Boolean(doc.raw?.bloqueada_para_pago) ||
                                (doc.raw?.estado === "retenida_discrepancia" && netoPayable <= 0)
                              )
                              const isRetenidaParcial = isFactura && !isBloqueadaTotal && retenido > 0

                              const motivoBloqueo = doc.raw?.motivo_bloqueo || "Bloqueada por discrepancia física o precio (3-Way Match)"

                              const handleToggle = () => {
                                if (isFactura) {
                                  if (isBloqueadaTotal) {
                                    toast.error("Factura Bloqueada", motivoBloqueo)
                                    return
                                  }
                                  handleToggleOpInvoice(doc.id)
                                }
                                if (isNC) handleToggleOpCreditNote(doc.id)
                                if (isDev) handleToggleOpReturn(doc.id)
                              }

                              const isSnc = isDev && (doc.raw?.tipo_origen === "solicitud_nc" || doc.numero?.startsWith("SNC-"))

                              return (
                                <Fragment key={`${doc.docType}-${doc.id}`}>
                                  <tr
                                    className={`transition-colors ${isBloqueadaTotal ? "opacity-75 bg-amber-50/20 dark:bg-amber-950/10 cursor-not-allowed" : "cursor-pointer"} ${
                                    doc.isSelected
                                      ? isFactura
                                        ? "bg-indigo-50/60 dark:bg-indigo-950/30 hover:bg-indigo-50 dark:hover:bg-indigo-950/40"
                                        : isNC
                                        ? "bg-purple-50/60 dark:bg-purple-950/30 hover:bg-purple-50 dark:hover:bg-purple-950/40"
                                        : "bg-amber-50/60 dark:bg-amber-950/30 hover:bg-amber-50 dark:hover:bg-amber-950/40"
                                      : isCheque
                                      ? "bg-blue-50/30 dark:bg-blue-950/10 hover:bg-blue-50/60 dark:hover:bg-blue-950/30"
                                      : isBloqueadaTotal
                                      ? ""
                                      : isRetenidaParcial
                                      ? "bg-amber-50/15 dark:bg-amber-950/10 hover:bg-amber-50/40 dark:hover:bg-amber-950/30"
                                      : "hover:bg-gray-50 dark:hover:bg-slate-800/40"
                                  }`}
                                  onClick={isCheque ? () => setViewingChequesSupplier(currentSelectedSupplier) : handleToggle}
                                >
                                  {/* 1. Checkbox */}
                                  <td className="p-3.5 text-center" onClick={e => e.stopPropagation()}>
                                    {isCheque ? (
                                      <div className="flex items-center justify-center" title="Cheque diferido emitido en tránsito (no compensado)">
                                        <span className="p-1 rounded bg-blue-100 dark:bg-blue-950/70 text-blue-600 dark:text-blue-400">
                                          <Banknote className="w-4 h-4" />
                                        </span>
                                      </div>
                                    ) : isBloqueadaTotal ? (
                                      <div className="flex items-center justify-center" title={`BLOQUEADA PARA PAGO: ${motivoBloqueo}`}>
                                        <span className="p-1 rounded bg-amber-100 dark:bg-amber-950/80 text-amber-600 dark:text-amber-400">
                                          <Lock className="w-4 h-4" />
                                        </span>
                                      </div>
                                    ) : (
                                      <button
                                        type="button"
                                        onClick={handleToggle}
                                        className="hover:scale-110 transition"
                                        title={
                                          doc.isSelected
                                            ? "Deseleccionar de la OP"
                                            : isRetenidaParcial
                                            ? `Incluir en la OP (Neto a pagar: ₲ ${formatPYG(netoPayable)}, Retención NC: ₲ ${formatPYG(retenido)})`
                                            : "Incluir en la OP"
                                        }
                                      >
                                        {doc.isSelected ? (
                                          <CheckSquare className={`w-5 h-5 ${
                                            isFactura ? "text-indigo-600 dark:text-indigo-400" : isNC ? "text-purple-600 dark:text-purple-400" : "text-amber-600 dark:text-amber-400"
                                          }`} />
                                        ) : (
                                          <Square className="w-5 h-5 text-gray-400" />
                                        )}
                                      </button>
                                    )}
                                  </td>

                                  {/* 2. Tipo de Documento */}
                                  <td className="p-3.5 whitespace-nowrap">
                                    {isFactura && (
                                      <span className={`inline-flex items-center gap-1.5 text-[11px] font-extrabold px-2.5 py-1 rounded-md border ${
                                        doc.raw?.tipo_comprobante === "gasto" || doc.raw?.tipo_comprobante === "insumo_gasto"
                                          ? "bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300 border-amber-200 dark:border-amber-900/40"
                                          : "bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300 border border-blue-200 dark:border-blue-900/40"
                                      }`}>
                                        <Receipt className="w-3.5 h-3.5" />
                                        {doc.raw?.tipo_comprobante === "gasto" || doc.raw?.tipo_comprobante === "insumo_gasto" ? "INSUMO / GASTO" : "MERCADERÍA"}
                                      </span>
                                    )}
                                    {isCheque && (
                                      <span className="inline-flex items-center gap-1.5 text-[11px] font-extrabold px-2.5 py-1 rounded-md bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300 border border-blue-200 dark:border-blue-800/60">
                                        <Banknote className="w-3.5 h-3.5" />
                                        CHEQUE DIFERIDO
                                      </span>
                                    )}
                                    {isNC && (
                                      <span className="inline-flex items-center gap-1.5 text-[11px] font-extrabold px-2.5 py-1 rounded-md bg-purple-50 text-purple-700 dark:bg-purple-950/50 dark:text-purple-300 border border-purple-200 dark:border-purple-900/40">
                                        <FileText className="w-3.5 h-3.5" />
                                        NOTA DE CRÉDITO
                                      </span>
                                    )}
                                    {isDev && (
                                      isSnc ? (
                                        <span className="inline-flex items-center gap-1.5 text-[11px] font-extrabold px-2.5 py-1 rounded-md bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300 border border-amber-300 dark:border-amber-800/60">
                                          <FileText className="w-3.5 h-3.5 text-amber-600" />
                                          SOLICITUD NC (SNC)
                                        </span>
                                      ) : (
                                        <span className="inline-flex items-center gap-1.5 text-[11px] font-extrabold px-2.5 py-1 rounded-md bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300 border border-amber-200 dark:border-amber-900/40">
                                          <PackageMinus className="w-3.5 h-3.5" />
                                          DEVOLUCIÓN FÍSICA
                                        </span>
                                      )
                                    )}
                                  </td>

                                  {/* 3. Timbrado / Banco */}
                                  <td className="p-3.5 font-mono text-xs text-gray-600 dark:text-gray-400 whitespace-nowrap">
                                    {isCheque ? (
                                      <span className="px-2 py-0.5 rounded bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-900 font-sans font-medium text-[11px]">
                                        {doc.raw?.banco || "Cheque"}
                                      </span>
                                    ) : doc.timbrado && doc.timbrado !== "—" ? (
                                      <span className="px-2 py-0.5 rounded bg-gray-100 dark:bg-slate-800 border border-gray-200 dark:border-gray-700">
                                        {doc.timbrado}
                                      </span>
                                    ) : (
                                      <span className="text-gray-400">—</span>
                                    )}
                                  </td>

                                  {/* 4. N° Documento */}
                                  <td className="p-3.5 font-mono font-bold text-gray-900 dark:text-white whitespace-nowrap">
                                    {isCheque ? (
                                      `CHQ #${doc.numero}`
                                    ) : isFactura && (doc.numero.startsWith("AUTO-REC-") || doc.raw?.numero_factura?.startsWith("AUTO-REC-")) ? (
                                      <div className="flex flex-col gap-1 items-start">
                                        <span className="inline-flex items-center gap-1 text-xs text-amber-600 dark:text-amber-400 font-bold bg-amber-500/10 px-1.5 py-0.5 rounded border border-amber-500/30">
                                          📦 {doc.numero}
                                        </span>
                                        {(doc.raw?.purchase_order_numero || doc.raw?.oc_numero) ? (
                                          <span className="inline-flex items-center gap-1 text-[11px] font-bold text-indigo-700 dark:text-indigo-300 bg-indigo-50 dark:bg-indigo-950/60 px-1.5 py-0.5 rounded border border-indigo-200 dark:border-indigo-800/60 shadow-xs">
                                            📋 OC: {doc.raw?.purchase_order_numero || doc.raw?.oc_numero}
                                          </span>
                                        ) : (
                                          <span className="text-[10px] text-gray-400 italic font-sans font-normal">
                                            (Sin OC vinculada)
                                          </span>
                                        )}
                                      </div>
                                    ) : (
                                      <div className="flex flex-col gap-0.5 items-start">
                                        <span>{doc.numero}</span>
                                        {isFactura && (doc.raw?.purchase_order_numero || doc.raw?.oc_numero) && (
                                          <span className="inline-flex items-center gap-1 text-[10px] font-bold text-indigo-600 dark:text-indigo-400 bg-indigo-50/70 dark:bg-indigo-950/40 px-1.5 py-0.2 rounded border border-indigo-200/60 dark:border-indigo-800/40">
                                            OC: {doc.raw?.purchase_order_numero || doc.raw?.oc_numero}
                                          </span>
                                        )}
                                      </div>
                                    )}
                                  </td>

                                  {/* 5. Emisión */}
                                  <td className="p-3.5 text-xs text-gray-500 font-mono whitespace-nowrap">
                                    {doc.fechaEmision ? formatDate(doc.fechaEmision) : "—"}
                                  </td>

                                  {/* 6. Vencimiento */}
                                  <td className="p-3.5 text-xs font-mono whitespace-nowrap">
                                    {isFactura || isCheque ? (
                                      <div className="flex items-center gap-1.5">
                                        <span className={isVencida ? "text-red-600 dark:text-red-400 font-bold" : isCheque ? "text-blue-700 dark:text-blue-300 font-bold" : "text-gray-600 dark:text-gray-300"}>
                                          {doc.fechaVencimiento ? formatDate(doc.fechaVencimiento) : "—"}
                                        </span>
                                        {vtoText && (
                                          <span className={`text-[10px] px-1.5 py-0.5 rounded font-bold ${
                                            isVencida
                                              ? "bg-red-100 text-red-700 dark:bg-red-950/50 dark:text-red-400 border border-red-200 dark:border-red-900/40"
                                              : isCheque
                                              ? "bg-blue-100 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300 border border-blue-200 dark:border-blue-900/40"
                                              : "bg-gray-100 text-gray-600 dark:bg-slate-800 dark:text-gray-400"
                                          }`}>
                                            {vtoText}
                                          </span>
                                        )}
                                      </div>
                                    ) : (
                                      <span className="text-gray-400 text-[11px]">—</span>
                                    )}
                                  </td>

                                  {/* 7. Monto Original */}
                                  <td className={`p-3.5 font-mono text-right text-xs whitespace-nowrap ${
                                    isFactura ? "text-gray-600 dark:text-gray-400" : isCheque ? "text-blue-700 dark:text-blue-300 font-semibold" : isNC ? "text-purple-600 dark:text-purple-400 font-semibold" : "text-amber-600 dark:text-amber-400 font-semibold"
                                  }`}>
                                    {isFactura || isCheque ? formatPYG(doc.montoOriginal) : `-${formatPYG(Math.abs(doc.montoOriginal))}`}
                                  </td>

                                  {/* 8. Saldo / Aplicable */}
                                  <td className={`p-3.5 font-mono font-bold text-right whitespace-nowrap ${
                                    isFactura ? "text-gray-900 dark:text-white" : isCheque ? "text-blue-700 dark:text-blue-300" : isNC ? "text-purple-600 dark:text-purple-300" : "text-amber-600 dark:text-amber-300"
                                  }`}>
                                    {isFactura ? (
                                      <div>
                                        <span>{formatPYG(isRetenidaParcial ? netoPayable : saldo)}</span>
                                        {isRetenidaParcial && (
                                          <span className="block text-[10px] font-normal text-amber-600 dark:text-amber-400">
                                            (Retenido NC: ₲ {formatPYG(retenido)})
                                          </span>
                                        )}
                                      </div>
                                    ) : isCheque ? (
                                      formatPYG(doc.saldoEfectivo)
                                    ) : (
                                      `-${formatPYG(Math.abs(doc.saldoEfectivo))}`
                                    )}
                                  </td>

                                  {/* 9. Estado */}
                                  <td className="p-3.5 text-center whitespace-nowrap">
                                    {isCheque ? (
                                      <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300 border border-blue-200 dark:border-blue-800/50">
                                        En Tránsito
                                      </span>
                                    ) : isFactura ? (
                                      isBloqueadaTotal ? (
                                        <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 dark:bg-rose-950/70 dark:text-rose-300 border border-rose-300 dark:border-rose-800 inline-flex items-center gap-1" title={motivoBloqueo}>
                                          <Lock className="w-3 h-3" /> Bloqueada 3-Way
                                        </span>
                                      ) : isRetenidaParcial ? (
                                        <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300 border border-amber-300 dark:border-amber-800 inline-flex items-center gap-1" title={motivoBloqueo}>
                                          <AlertCircle className="w-3 h-3 text-amber-600" /> Retención NC: ₲ {formatPYG(retenido)}
                                        </span>
                                      ) : (
                                        <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                                          isVencida
                                            ? "bg-red-50 text-red-700 dark:bg-red-900/30 dark:text-red-300 border border-red-200"
                                            : "bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300 border border-amber-200"
                                        }`}>
                                          {isVencida ? "Vencida" : "Pendiente"}
                                        </span>
                                      )
                                    ) : isNC ? (
                                      <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-purple-50 text-purple-700 dark:bg-purple-900/30 dark:text-purple-300 border border-purple-200">
                                        Crédito a Favor
                                      </span>
                                    ) : (
                                      <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                                        doc.raw?.estado === "acreditado_parcial"
                                          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300 border border-emerald-200"
                                          : "bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300 border border-amber-200"
                                      }`}>
                                        {isSnc
                                          ? "SNC Pendiente Proveedor"
                                          : doc.raw?.estado === "acreditado_parcial" ? "Acreditado Parcial" : "Reclamo Físico"}
                                      </span>
                                    )}
                                  </td>

                                  {/* 10. Acción */}
                                  <td className="p-3.5 text-right whitespace-nowrap" onClick={e => e.stopPropagation()}>
                                    {isFactura && (
                                      isBloqueadaTotal ? (
                                        <button
                                          type="button"
                                          disabled
                                          className="text-xs py-1 px-2.5 text-gray-400 dark:text-gray-500 cursor-not-allowed opacity-60 inline-flex items-center gap-1"
                                          title={`No habilitada para pago: ${motivoBloqueo}`}
                                        >
                                          <Lock className="w-3 h-3" /> Bloqueada
                                        </button>
                                      ) : (
                                        <button
                                          type="button"
                                          onClick={() => handleOpenPayModal(doc.raw)}
                                          className="btn-ghost text-xs py-1 px-2.5 text-indigo-600 hover:text-indigo-800 dark:text-indigo-400"
                                          title="Pagar individualmente esta factura"
                                        >
                                          {isRetenidaParcial ? `Pagar Neto (₲ ${formatPYG(netoPayable)})` : "Pagar"}
                                        </button>
                                      )
                                    )}
                                    {isCheque && (
                                      <button
                                        type="button"
                                        onClick={() => setViewingChequesSupplier(currentSelectedSupplier)}
                                        className="btn-ghost text-xs py-1 px-2.5 text-blue-600 hover:text-blue-800 dark:text-blue-400 font-semibold"
                                        title="Ver detalles del cheque diferido"
                                      >
                                        Ver
                                      </button>
                                    )}
                                    {isNC && (
                                      <div className="flex items-center justify-end gap-1.5">
                                        <button
                                          type="button"
                                          onClick={() => handleOpenApplyModal(doc.raw)}
                                          className="btn-ghost text-xs py-1 px-2.5 text-purple-600 hover:text-purple-800 dark:text-purple-400 font-semibold inline-flex items-center gap-1 hover:bg-purple-50 dark:hover:bg-purple-950/40 rounded"
                                          title="Imputar o amortizar este saldo a una factura pendiente del proveedor"
                                        >
                                          <Wallet className="w-3.5 h-3.5" />
                                          <span>Amortizar Factura</span>
                                        </button>
                                        <button
                                          type="button"
                                          onClick={() => handleArchiveCreditNotes([doc.id])}
                                          disabled={archivingNc}
                                          className="btn-ghost text-xs py-1 px-2 text-amber-600 hover:text-amber-800 dark:text-amber-400 hover:bg-amber-50 dark:hover:bg-amber-950/40 rounded inline-flex items-center gap-1 font-semibold"
                                          title="Desvincular esta NC de la cartera activa (saldo disponible a 0, queda histórica)"
                                        >
                                          <Ban className="w-3.5 h-3.5 text-amber-600" />
                                          <span>Desvincular</span>
                                        </button>
                                      </div>
                                    )}
                                    {isDev && (
                                      <div className="flex items-center justify-end gap-1.5">
                                        <button
                                          type="button"
                                          onClick={() => handleOpenReturnNcModal(doc.raw)}
                                          className="py-1 px-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs flex items-center gap-1 shadow-sm transition active:scale-[0.98]"
                                          title="Registrar Nota de Crédito física o electrónica (total o parcial) emitida por el proveedor para esta devolución"
                                        >
                                          <FileCheck className="w-3.5 h-3.5" />
                                          <span>Cargar NC</span>
                                        </button>
                                        <button
                                          type="button"
                                          onClick={() => handleArchiveReturn(doc.raw)}
                                          disabled={archivingReturn}
                                          className="btn-ghost text-xs py-1 px-2.5 text-rose-600 hover:text-rose-800 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/40 rounded inline-flex items-center gap-1 font-semibold"
                                          title="Anular o archivar este reclamo / devolución física para que deje de afectar el saldo"
                                        >
                                          <Ban className="w-3.5 h-3.5 text-rose-600" />
                                          <span>Anular</span>
                                        </button>
                                      </div>
                                    )}
                                  </td>
                                </tr>
                                {isDev && doc.raw?.notas_credito && doc.raw.notas_credito.length > 0 && (
                                  <tr className="bg-emerald-50/40 dark:bg-emerald-950/20 border-b border-emerald-200/40">
                                    <td colSpan={10} className="py-2.5 px-6 pl-12">
                                      <div className="space-y-1">
                                        <div className="flex items-center gap-1.5 text-[11px] font-bold text-emerald-800 dark:text-emerald-300">
                                          <CornerDownRight className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                                          <span>Cuotas / Notas de Crédito Registradas sobre esta Devolución:</span>
                                        </div>
                                        <div className="space-y-1 pl-5">
                                          {doc.raw.notas_credito.map((nc: any, idx: number) => (
                                            <div key={nc.id || idx} className="flex items-center justify-between text-xs text-gray-700 dark:text-gray-300 bg-white/70 dark:bg-slate-900/60 p-2 rounded border border-emerald-100 dark:border-emerald-900/40">
                                              <span className="font-mono flex items-center gap-2">
                                                <span className="font-bold text-emerald-700 dark:text-emerald-400">NC {nc.numero || "S/N"}</span>
                                                {nc.timbrado && <span className="text-gray-400 text-[11px]">(Timb: {nc.timbrado})</span>}
                                                {nc.fecha && <span className="text-gray-500 text-[11px]">• {formatDate(nc.fecha)}</span>}
                                                {nc.motivo && <span className="text-gray-600 dark:text-gray-400 text-[11px] italic">— {nc.motivo}</span>}
                                              </span>
                                              <span className="font-mono font-bold text-emerald-700 dark:text-emerald-400">
                                                {formatPYG(nc.monto)}
                                              </span>
                                            </div>
                                          ))}
                                          <div className="flex items-center justify-between text-[11px] font-bold text-slate-600 dark:text-slate-400 border-t border-emerald-200/50 pt-1 mt-1">
                                            <span>Valor Total Devolución: {formatPYG(Math.abs(doc.montoOriginal))}</span>
                                            <span>Saldo Pendiente Restante: <strong className="text-amber-700 dark:text-amber-400 font-mono text-xs">{formatPYG(Math.abs(doc.saldoEfectivo))}</strong></span>
                                          </div>
                                        </div>
                                      </div>
                                    </td>
                                  </tr>
                                )}
                                {isFactura && doc.raw?.notas_credito && doc.raw.notas_credito.length > 0 && (
                                  <tr className="bg-amber-50/60 dark:bg-amber-950/20 border-b border-amber-200/50">
                                    <td colSpan={10} className="py-2.5 px-6 pl-12">
                                      <div className="space-y-1">
                                        <div className="flex items-center gap-1.5 text-[11px] font-bold text-amber-800 dark:text-amber-300">
                                          <CornerDownRight className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
                                          <span>Nota de Crédito Vinculada a esta Factura:</span>
                                        </div>
                                        <div className="space-y-1 pl-5">
                                          {doc.raw.notas_credito.map((nc: any, idx: number) => (
                                            <div key={idx} className="flex items-center justify-between text-xs py-0.5 text-slate-700 dark:text-slate-300">
                                              <span className="font-mono font-semibold">
                                                ↳ NC N° <strong className="text-amber-700 dark:text-amber-400">{nc.numero || "S/N"}</strong> {nc.motivo ? `(${nc.motivo})` : ""} {nc.fecha ? `· ${formatDate(nc.fecha)}` : ""}
                                              </span>
                                              <span className="font-mono font-bold text-rose-600 dark:text-rose-400">
                                                - {formatPYG(nc.monto_aplicado || nc.monto_total)}
                                              </span>
                                            </div>
                                          ))}
                                          <div className="flex items-center justify-between text-[11px] font-bold text-slate-600 dark:text-slate-400 border-t border-amber-200/60 pt-1 mt-1">
                                            <span>Monto Original Factura: {formatPYG(doc.montoOriginal)}</span>
                                            <span>Saldo Neto Exigible: <strong className="text-emerald-700 dark:text-emerald-400 font-mono text-xs">{formatPYG(doc.saldoEfectivo)}</strong></span>
                                          </div>
                                        </div>
                                      </div>
                                    </td>
                                  </tr>
                                )}

                                {isFactura && (() => {
                                  const invSncs = supplierNcRequests.filter((snc: any) =>
                                    String(snc.invoice_id) === String(doc.id) &&
                                    ["pendiente_entrega", "entregada_parcial", "pendiente"].includes(snc.estado)
                                  )
                                  if (invSncs.length === 0) return null

                                  return (
                                    <tr className="bg-rose-50/50 dark:bg-rose-950/20 border-b border-rose-200/50">
                                      <td colSpan={10} className="py-2.5 px-6 pl-12">
                                        <div className="space-y-1.5">
                                          <div className="flex items-center gap-1.5 text-[11px] font-bold text-rose-800 dark:text-rose-300">
                                            <ShieldAlert className="w-3.5 h-3.5 text-rose-600 dark:text-rose-400" />
                                            <span>SNC Pendiente de Resolver (Discrepancia Física / Muelle):</span>
                                          </div>
                                          <div className="space-y-1.5 pl-5">
                                            {invSncs.map((snc: any) => (
                                              <div key={snc.id} className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-2 rounded-lg bg-rose-100/60 dark:bg-rose-900/30 border border-rose-300/40 text-xs text-slate-800 dark:text-slate-200">
                                                <div className="space-y-0.5">
                                                  <div className="flex items-center gap-2">
                                                    <span className="font-mono font-bold text-rose-700 dark:text-rose-300">
                                                      {snc.numero_solicitud || "SNC"}
                                                    </span>
                                                    {snc.created_at && (
                                                      <span className="text-[10px] text-rose-600/80 dark:text-rose-400/80 font-mono">
                                                        ({formatDate(snc.created_at)})
                                                      </span>
                                                    )}
                                                    <span className="text-[10px] uppercase font-bold px-1.5 py-0.2 rounded bg-rose-200/80 dark:bg-rose-950 text-rose-800 dark:text-rose-300">
                                                      {snc.estado?.replace("_", " ")}
                                                    </span>
                                                  </div>
                                                  <div className="text-[11px] text-rose-900/80 dark:text-rose-200/80">
                                                    {snc.observaciones || snc.tipo_motivo || "Diferencia de recepción"}
                                                  </div>
                                                </div>
                                                <div className="flex items-center gap-3 self-end sm:self-auto">
                                                  <span className="font-mono font-black text-rose-700 dark:text-rose-400">
                                                    ₲ {Number(snc.monto_reclamado || 0).toLocaleString("es-PY")}
                                                  </span>
                                                  <button
                                                    type="button"
                                                    onClick={(e) => {
                                                      e.stopPropagation()
                                                      handleOpenResolveNcModal(snc)
                                                    }}
                                                    className="py-1 px-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-[11px] flex items-center gap-1 shadow-sm transition active:scale-[0.98]"
                                                    title="Registrar la Nota de Crédito física/electrónica recibida del proveedor para levantar la retención"
                                                  >
                                                    <FileCheck className="w-3.5 h-3.5" />
                                                    <span>Cargar NC</span>
                                                  </button>
                                                </div>
                                              </div>
                                            ))}
                                          </div>
                                        </div>
                                      </td>
                                    </tr>
                                  )
                                })()}
                              </Fragment>
                              )
                            })
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* ── BARRA FLOTANTE INFERIOR (STICKY SETTLEMENT DECK) ── */}
                  <div className="sticky bottom-4 z-30 bg-slate-950/95 dark:bg-slate-900/95 backdrop-blur-md border border-indigo-500/40 rounded-2xl p-4 shadow-2xl text-white">
                    <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                      {/* Desglose Matemático */}
                      <div className="flex items-center gap-5 flex-wrap">
                        <div>
                          <span className="text-[10px] font-bold uppercase tracking-wider text-gray-400 block">Facturas Marcadas</span>
                          <span className="font-mono font-bold text-sm text-indigo-300">
                            +{formatPYG(selectedFacturasTotal)}
                          </span>
                          <span className="text-[10px] text-gray-500 block">({selectedOpInvoiceIds.size} seleccionadas)</span>
                        </div>

                        <div className="text-gray-500 font-bold text-lg hidden sm:block">−</div>

                        <div>
                          <span className="text-[10px] font-bold uppercase tracking-wider text-gray-400 block">Deducciones (NCs + Devs)</span>
                          <span className="font-mono font-bold text-sm text-purple-300">
                            -{formatPYG(selectedNcTotal + selectedReturnsTotal)}
                          </span>
                          <span className="text-[10px] text-gray-500 block">({selectedOpCreditNoteIds.size + selectedOpReturnIds.size} compensaciones)</span>
                        </div>

                        <div className="text-gray-500 font-bold text-lg hidden sm:block">=</div>

                        <div className="bg-slate-900/80 px-4 py-2 rounded-xl border border-emerald-500/40">
                          <span className="text-[10px] font-extrabold uppercase tracking-wider text-emerald-400 block">Total Neto a Pagar</span>
                          <span className="font-mono font-extrabold text-xl text-emerald-300">
                            {formatPYG(totalNetoOP)}
                          </span>
                        </div>

                        {/* Input de Observaciones de la OP */}
                        <div className="flex-1 min-w-[200px]">
                          <input
                            type="text"
                            placeholder="Observaciones o notas para la OP / Proforma..."
                            className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-white placeholder-gray-500 w-full focus:outline-none focus:border-indigo-500"
                            value={opObservaciones}
                            onChange={e => setOpObservaciones(e.target.value)}
                          />
                        </div>
                      </div>

                      {/* Botones de Acción */}
                      <div className="flex items-center gap-2.5 shrink-0 flex-wrap">
                        {/* 1. Generar Proforma PDF */}
                        <button
                          type="button"
                          onClick={handleGenerateProformaPdf}
                          disabled={generatingProformaPdf || selectedOpInvoiceIds.size === 0}
                          className="btn-ghost bg-indigo-950/60 border border-indigo-400/40 hover:bg-indigo-900/60 text-white text-xs py-2 px-3.5 flex items-center gap-1.5 disabled:opacity-50"
                          title="Descargar proforma en PDF con cuadro de firmas de autorización"
                        >
                          {generatingProformaPdf ? (
                            <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
                          ) : (
                            <Printer className="w-4 h-4 text-indigo-400" />
                          )}
                          <span>Reporte Proforma PDF</span>
                        </button>

                        {/* 2. Crear OP formal en estado "Aguardando Pago" */}
                        <button
                          type="button"
                          onClick={handleCreateOpAguardandoPago}
                          disabled={creatingOp || selectedOpInvoiceIds.size === 0}
                          className="btn-primary text-xs py-2 px-4 flex items-center gap-2 bg-gradient-to-r from-amber-600 to-amber-500 hover:from-amber-500 hover:to-amber-400 text-slate-950 font-extrabold disabled:opacity-50 shadow-lg shadow-amber-950/40"
                          title="Generar la Orden de Pago (OP) en estado intermedio Aguardando Pago para que Tesorería la abone luego"
                        >
                          {creatingOp ? (
                            <Loader2 className="w-4 h-4 animate-spin text-slate-950" />
                          ) : (
                            <Clock className="w-4 h-4 text-slate-950" />
                          )}
                          <span>Crear OP · Aguardando Pago</span>
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              ) : (
                /* ── VISTA PRINCIPAL DE CUENTAS POR PAGAR (CARDS DE PROVEEDORES O TABLA) ── */
                <div className="space-y-6">
                  {/* Barra de Filtros, Modos de Vista y Búsqueda */}
                  <div className="card p-4 space-y-4">
                    <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                      {/* Switch de Modo de Vista */}
                      <div className="flex items-center gap-1 p-1 bg-gray-100 dark:bg-slate-800 rounded-xl border border-gray-200 dark:border-gray-700 self-start">
                        <button
                          type="button"
                          onClick={() => setApViewMode("cards")}
                          className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-bold rounded-lg transition ${
                            apViewMode === "cards"
                              ? "bg-white dark:bg-indigo-600 text-indigo-900 dark:text-white shadow-sm"
                              : "text-gray-500 hover:text-gray-900 dark:hover:text-white"
                          }`}
                        >
                          <LayoutGrid className="w-3.5 h-3.5" />
                          Cards por Proveedor ({suppliersCardList.length})
                        </button>

                        <button
                          type="button"
                          onClick={() => setApViewMode("table")}
                          className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-bold rounded-lg transition ${
                            apViewMode === "table"
                              ? "bg-white dark:bg-indigo-600 text-indigo-900 dark:text-white shadow-sm"
                              : "text-gray-500 hover:text-gray-900 dark:hover:text-white"
                          }`}
                        >
                          <ListFilter className="w-3.5 h-3.5" />
                          Lista Plana de Facturas ({invoices.length})
                        </button>
                      </div>

                      {/* Resumen Superior Rápido */}
                      <div className="flex items-center gap-4 text-xs font-mono text-gray-500 flex-wrap">
                        <span>Total Deuda AP: <b className="text-gray-900 dark:text-white">{formatPYG(totalDeudaAP)}</b></span>
                        <span className="hidden sm:inline">|</span>
                        <span>Total NCs Registradas: <b className="text-purple-600 dark:text-purple-400">{formatPYG(totalSaldoDisponibleNC)}</b></span>
                        <span className="hidden sm:inline">|</span>
                        <span>Total NCs Pendientes: <b className="text-amber-600 dark:text-amber-400">{formatPYG(suppliersCardList.reduce((acc, s) => acc + s.ncNoRegistrada, 0))}</b></span>
                      </div>
                    </div>

                    {/* Desglose de Pasivos Comerciales vs. Especiales (Préstamo / Inversión / Gastos) */}
                    <div className="grid grid-cols-2 lg:grid-cols-5 gap-2.5 pt-2 border-t border-gray-100 dark:border-gray-800 text-xs">
                      <div className="p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700/60">
                        <span className="text-[10px] font-bold uppercase text-slate-400 block">Proveedores Comerciales</span>
                        <span className="font-mono font-black text-slate-900 dark:text-white">{formatPYG(pasivosResumen.comercial)}</span>
                      </div>
                      <button
                        type="button"
                        onClick={() => { setDeudaCompuestaSearch(""); setDeudaCompuestaTab("financiera"); setShowDeudaCompuestaModal(true) }}
                        className="text-left p-2.5 rounded-xl bg-purple-50/70 hover:bg-purple-100/80 dark:bg-purple-950/30 dark:hover:bg-purple-950/50 border border-purple-200/70 dark:border-purple-800/50 transition cursor-pointer"
                        title="Haz clic para ver el cronograma de Deuda Financiera / Préstamo Gonzalito"
                      >
                        <span className="text-[10px] font-bold uppercase text-purple-600 dark:text-purple-400 block">Deuda Financiera / Gonzalito</span>
                        <span className="font-mono font-black text-purple-700 dark:text-purple-300">{formatPYG(pasivosResumen.prestamo + totalChequesDiferidosFinancieros)}</span>
                        {chequesDiferidosFinancieros.length > 0 && (
                          <span className="text-[10px] text-purple-500 dark:text-purple-400 block">{chequesDiferidosFinancieros.length} cheques desc. →</span>
                        )}
                      </button>
                      <div className="p-2.5 rounded-xl bg-indigo-50/70 dark:bg-indigo-950/30 border border-indigo-200/70 dark:border-indigo-800/50">
                        <span className="text-[10px] font-bold uppercase text-indigo-600 dark:text-indigo-400 block">Inversión (Chacomer)</span>
                        <span className="font-mono font-black text-indigo-700 dark:text-indigo-300">{formatPYG(pasivosResumen.inversion)}</span>
                      </div>
                      <div className="p-2.5 rounded-xl bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200/70 dark:border-amber-800/50">
                        <span className="text-[10px] font-bold uppercase text-amber-600 dark:text-amber-400 block">Gastos a Reclasificar</span>
                        <span className="font-mono font-black text-amber-700 dark:text-amber-300">{formatPYG(pasivosResumen.gasto_operativo)}</span>
                      </div>
                      <button
                        type="button"
                        onClick={() => setShowReclassifyModal(true)}
                        className="p-2.5 rounded-xl bg-slate-900 hover:bg-indigo-700 dark:bg-indigo-600 dark:hover:bg-indigo-500 text-white font-bold flex flex-col justify-center items-center gap-0.5 cursor-pointer transition"
                      >
                        <span className="text-[11px] font-extrabold">Ver y Redestinar</span>
                        <span className="text-[10px] text-slate-300">{pasivosResumen.especialesCount} pasivos especiales</span>
                      </button>
                    </div>

                    {/* Filtros específicos según el modo de vista */}
                    {apViewMode === "cards" ? (
                      <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-gray-100 dark:border-gray-800">
                        {/* Buscador de Proveedor */}
                        <div className="flex-1 min-w-[240px]">
                          <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Buscar Proveedor</label>
                          <div className="relative">
                            <Search className="w-4 h-4 text-gray-400 absolute left-3 top-2.5" />
                            <input
                              type="text"
                              placeholder="Nombre de proveedor, RUC..."
                              className="input-field pl-9 w-full text-xs"
                              value={apSupplierSearch}
                              onChange={e => setApSupplierSearch(e.target.value)}
                            />
                          </div>
                        </div>

                        {/* Filtro por Condición */}
                        <div className="w-48">
                          <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Filtro Rápido</label>
                          <select
                            className="input-field w-full text-xs"
                            value={apSupplierFilter}
                            onChange={e => setApSupplierFilter(e.target.value as any)}
                          >
                            <option value="todos">Todos los Proveedores</option>
                            <option value="con_vencidas">Con Facturas Vencidas</option>
                            <option value="con_cheques_diferidos">Con Cheques Diferidos en Tránsito</option>
                            <option value="con_nc">Con NC Fiscal Disponible</option>
                            <option value="con_devoluciones">Con NC Pendiente (Devolución)</option>
                          </select>
                        </div>

                        {/* Ordenar por */}
                        <div className="w-52">
                          <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Ordenar Por</label>
                          <select
                            className="input-field w-full text-xs"
                            value={apSupplierSort}
                            onChange={e => setApSupplierSort(e.target.value as any)}
                          >
                            <option value="deuda_desc">Mayor Deuda Total Compuesta</option>
                            <option value="facturas_deuda_desc">Mayor Deuda en Facturas</option>
                            <option value="cheques_desc">Mayor Monto en Cheques Diferidos</option>
                            <option value="vencimiento_asc">Vencimiento Más Próximo</option>
                            <option value="nombre_asc">Nombre Proveedor (A - Z)</option>
                            <option value="facturas_desc">Mayor Cantidad de Facturas</option>
                          </select>
                        </div>

                        {(apSupplierSearch || apSupplierFilter !== "todos") && (
                          <div className="self-end">
                            <button
                              type="button"
                              onClick={() => { setApSupplierSearch(""); setApSupplierFilter("todos"); }}
                              className="btn-ghost text-xs py-2 text-gray-400 hover:text-gray-200"
                            >
                              Limpiar
                            </button>
                          </div>
                        )}
                      </div>
                    ) : (
                      /* Filtros Modo Tabla Plana */
                      <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-gray-100 dark:border-gray-800">
                        <div className="w-44">
                          <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Estado</label>
                          <select className="input-field w-full text-xs" value={filterEstado} onChange={e => setFilterEstado(e.target.value)}>
                            <option value="todos">Todas las Facturas</option>
                            <option value="pendiente">Solo Pendientes</option>
                            <option value="vencida">Solo Vencidas</option>
                            <option value="pagada">Solo Pagadas</option>
                          </select>
                        </div>

                        <div className="w-72">
                          <SupplierSearchInput
                            value={filterSupplier === "todos" ? "" : (availableSuppliers.find(s => s.id === filterSupplier)?.nombre || allSuppliers.find(s => s.id === filterSupplier)?.razon_social || allSuppliers.find(s => s.id === filterSupplier)?.nombre_fantasia || "")}
                            supplierId={filterSupplier === "todos" ? undefined : filterSupplier}
                            suppliers={allSuppliers}
                            allowManual={false}
                            label="Proveedor"
                            placeholder="Buscar proveedor (nombre, fantasía, RUC)..."
                            onSelectSupplier={(s) => setFilterSupplier(s.id || "todos")}
                            onClear={() => setFilterSupplier("todos")}
                            className="text-xs"
                          />
                        </div>

                        <div className="w-40">
                          <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Fecha de Corte</label>
                          <input
                            type="date"
                            className="input-field w-full text-xs"
                            value={filterFechaCorte}
                            onChange={e => setFilterFechaCorte(e.target.value)}
                            title="Consultar saldos acumulados emitidos hasta esta fecha"
                          />
                        </div>

                        <div className="flex-1 min-w-[220px]">
                          <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Buscar</label>
                          <div className="relative">
                            <Search className="w-4 h-4 text-gray-400 absolute left-3 top-2.5" />
                            <input
                              type="text"
                              placeholder="Proveedor, RUC, N° factura, timbrado..."
                              className="input-field pl-9 w-full text-xs"
                              value={search}
                              onChange={e => setSearch(e.target.value)}
                            />
                          </div>
                        </div>

                        {(filterEstado !== "todos" || filterSupplier !== "todos" || filterFechaCorte || search) && (
                          <div className="self-end">
                            <button
                              onClick={() => { setFilterEstado("todos"); setFilterSupplier("todos"); setFilterFechaCorte(""); setSearch(""); }}
                              className="btn-ghost text-xs py-2 text-gray-400 hover:text-gray-200"
                            >
                              Limpiar filtros
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>

                  {/* ── MODO 1: CARDS DE PROVEEDORES (NUEVO) ── */}
                  {apViewMode === "cards" && (
                    <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
                      {suppliersCardList.length === 0 ? (
                        <div className="col-span-full card p-12 text-center text-gray-400 space-y-3">
                          <Building2 className="w-12 h-12 mx-auto text-gray-300 dark:text-gray-600" />
                          <h4 className="text-base font-bold text-gray-900 dark:text-white">No se encontraron proveedores con los filtros seleccionados</h4>
                          <p className="text-xs text-gray-500">Probá modificando los criterios de búsqueda o limpiando los filtros.</p>
                        </div>
                      ) : (
                        suppliersCardList.map(sup => {
                          const vtoCercanoText = getDaysDiffText(sup.vencimientoMasCercano)
                          return (
                            <div
                              key={sup.supplier_id}
                              className={`card p-5 flex flex-col justify-between transition-all duration-200 hover:shadow-xl hover:border-indigo-500/50 group relative overflow-hidden ${
                                sup.tieneVencidas ? "border-l-4 border-l-red-500" : "border-l-4 border-l-emerald-500"
                              }`}
                            >
                              {/* Top Header Card */}
                              <div className="space-y-3">
                                <div className="flex items-start justify-between gap-2">
                                  <div className="min-w-0 flex-1">
                                    <h4
                                      className="font-bold text-base text-gray-900 dark:text-white truncate group-hover:text-indigo-600 dark:group-hover:text-indigo-400 transition"
                                      title={sup.supplier_nombre}
                                    >
                                      {sup.supplier_nombre}
                                    </h4>
                                    <div className="flex items-center gap-2 mt-1 flex-wrap">
                                      {sup.ruc && (
                                        <span className="text-[11px] font-mono text-gray-500">
                                          RUC: {sup.ruc}
                                        </span>
                                      )}
                                      <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-gray-100 text-gray-700 dark:bg-slate-800 dark:text-gray-300">
                                        {sup.cantidadFacturasPendientes} facturas
                                      </span>
                                      {sup.cantidadChequesDiferidos > 0 && (
                                        <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-blue-100 text-blue-700 dark:bg-blue-950/70 dark:text-blue-300 border border-blue-200 dark:border-blue-800/60">
                                          {sup.cantidadChequesDiferidos} chq. diferidos
                                        </span>
                                      )}
                                    </div>
                                  </div>

                                  <div className="flex flex-col items-end gap-1.5 shrink-0">
                                    {/* Botón Editar Acuerdos */}
                                    <button
                                      type="button"
                                      onClick={(e) => handleOpenAgreementsModal(sup, e)}
                                      className="btn-ghost text-[11px] py-1 px-2 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-50 dark:hover:bg-indigo-950/50 border border-indigo-200 dark:border-indigo-800/60 rounded-lg flex items-center gap-1 font-semibold"
                                      title="Definir o modificar acuerdos comerciales de pago"
                                    >
                                      <Handshake className="w-3.5 h-3.5 text-indigo-500" />
                                      <span>Acuerdos</span>
                                    </button>

                                    {/* Badge de Alerta o Al Día */}
                                    {sup.tieneVencidas ? (
                                      <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-md bg-red-100 text-red-700 dark:bg-red-950/60 dark:text-red-400 border border-red-200 dark:border-red-900/40">
                                        <AlertTriangle className="w-3 h-3" />
                                        Vencido: {formatPYG(sup.montoVencido)}
                                      </span>
                                    ) : (
                                      <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-md bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-900/40">
                                        <CheckCircle2 className="w-3 h-3" />
                                        Al día
                                      </span>
                                    )}
                                  </div>
                                </div>

                                {/* Barra de Acuerdos de Pago Pactados */}
                                <div
                                  onClick={(e) => handleOpenAgreementsModal(sup, e)}
                                  className="p-2.5 rounded-xl bg-slate-50 dark:bg-slate-850/80 border border-slate-200/80 dark:border-slate-800 text-[11px] space-y-1.5 cursor-pointer hover:border-indigo-400/50 transition group/agreements"
                                  title="Hacé clic para editar los acuerdos de pago con este proveedor"
                                >
                                  <div className="flex items-center justify-between text-[10px] font-bold text-gray-500 dark:text-gray-400 uppercase tracking-wider">
                                    <span className="flex items-center gap-1 text-indigo-700 dark:text-indigo-400">
                                      <Handshake className="w-3.5 h-3.5" />
                                      Acuerdo de Pago:
                                    </span>
                                    <span className="text-indigo-600 dark:text-indigo-400 group-hover/agreements:underline lowercase font-normal">
                                      editar
                                    </span>
                                  </div>

                                  <div className="flex flex-wrap items-center gap-1.5">
                                    {/* Plazo Factura */}
                                    <span className="px-2 py-0.5 rounded-md bg-white dark:bg-slate-800 text-gray-700 dark:text-gray-300 border border-gray-200 dark:border-gray-700 font-medium">
                                      Factura: <strong className="text-gray-900 dark:text-white font-mono">{sup.plazo_credito_factura_dias > 0 ? `${sup.plazo_credito_factura_dias}d` : "Contado"}</strong>
                                    </span>

                                    {/* Plazo Cheque */}
                                    <span className="px-2 py-0.5 rounded-md bg-white dark:bg-slate-800 text-gray-700 dark:text-gray-300 border border-gray-200 dark:border-gray-700 font-medium">
                                      Cheque: <strong className="text-gray-900 dark:text-white font-mono">{sup.plazo_credito_cheque_dias > 0 ? `${sup.plazo_credito_cheque_dias}d` : "Sin chq"}</strong>
                                    </span>

                                    {/* Formas de Pago Acordadas */}
                                    {sup.formas_pago_acordadas && sup.formas_pago_acordadas.length > 0 ? (
                                      sup.formas_pago_acordadas.map((fId: string) => {
                                        const opt = FORMAS_PAGO_ACORDADAS_OPCIONES.find(o => o.id === fId)
                                        return (
                                          <span
                                            key={fId}
                                            className="px-1.5 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/50 text-indigo-700 dark:text-indigo-300 text-[10px] font-semibold border border-indigo-200/50 dark:border-indigo-800/40"
                                          >
                                            {opt?.icon || "•"} {opt?.label || fId}
                                          </span>
                                        )
                                      })
                                    ) : (
                                      <span className="text-[10px] text-gray-400 italic">
                                        + Cargar formas de pago acordadas
                                      </span>
                                    )}
                                  </div>

                                  {sup.acuerdo_pago_notas && (
                                    <p className="text-[10px] text-gray-500 italic truncate pt-0.5" title={sup.acuerdo_pago_notas}>
                                      “{sup.acuerdo_pago_notas}”
                                    </p>
                                  )}
                                </div>

                                {/* Métricas Financieras Principales del Card */}
                                <div className="space-y-2.5 pt-1">
                                  {/* Deuda Total Compuesta (Facturas + Cheques Diferidos en Tránsito) */}
                                  <div className="p-3 rounded-xl bg-gradient-to-br from-gray-50 to-indigo-50/40 dark:from-slate-850 dark:to-indigo-950/20 border border-indigo-100 dark:border-indigo-900/40">
                                    <div className="flex items-center justify-between">
                                      <span className="text-[10px] font-black uppercase tracking-wider text-indigo-700 dark:text-indigo-300">
                                        Deuda Total Compuesta
                                      </span>
                                      <span className="text-xs text-gray-400 font-mono">
                                        Facturas + Cheques Dif.
                                      </span>
                                    </div>
                                    <div className="flex items-baseline justify-between mt-1">
                                      <span className="text-xl font-black font-mono text-gray-900 dark:text-white">
                                        {formatPYG(sup.deudaTotalCompuesta)}
                                      </span>
                                      {sup.montoChequesDiferidos > 0 && (
                                        <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300 border border-blue-200 dark:border-blue-800">
                                          +{formatPYG(sup.montoChequesDiferidos)} en cheques
                                        </span>
                                      )}
                                    </div>

                                    {/* Desglose Facturas vs Cheques Diferidos en Tránsito */}
                                    <div className="grid grid-cols-2 gap-2 mt-2 pt-2 border-t border-indigo-100/70 dark:border-slate-800 text-[11px]">
                                      <div>
                                        <span className="text-gray-500 block text-[10px]">Facturas Pendientes:</span>
                                        <span className="font-bold font-mono text-gray-800 dark:text-gray-200">
                                          {formatPYG(sup.deudaConsolidada)}
                                        </span>
                                        <span className="text-[10px] text-gray-400 block">
                                          {sup.cantidadFacturasPendientes} facturas
                                        </span>
                                      </div>
                                      <div>
                                        <div className="flex items-center justify-between">
                                          <span className="text-blue-700 dark:text-blue-400 font-semibold block text-[10px]">Cheques Dif. Tránsito:</span>
                                          {sup.cantidadChequesDiferidos > 0 && (
                                            <button
                                              type="button"
                                              onClick={(e) => { e.stopPropagation(); setViewingChequesSupplier(sup); }}
                                              className="text-[10px] text-blue-600 dark:text-blue-400 font-bold hover:underline"
                                            >
                                              Ver ({sup.cantidadChequesDiferidos})
                                            </button>
                                          )}
                                        </div>
                                        <span className={`font-bold font-mono ${sup.montoChequesDiferidos > 0 ? "text-blue-700 dark:text-blue-300" : "text-gray-400"}`}>
                                          {formatPYG(sup.montoChequesDiferidos)}
                                        </span>
                                        <span className="text-[10px] text-gray-400 block">
                                          {sup.cantidadChequesDiferidos > 0 ? `${sup.cantidadChequesDiferidos} diferidos emitidos` : "Sin cheques en tránsito"}
                                        </span>
                                      </div>
                                    </div>
                                  </div>

                                  {/* 2 Columnas: Saldo a Favor (NCs Disponibles) vs NC Pendiente de Proveedor */}
                                  <div className="grid grid-cols-2 gap-2">
                                    {/* NC Fiscal Consolidada (Saldo Disponible) */}
                                    <div
                                      className="p-2.5 rounded-lg bg-purple-50/70 dark:bg-purple-950/30 border border-purple-100 dark:border-purple-900/40"
                                      title={sup.ncConsolidada > 0 ? `Saldo disponible en monedero para deducir (${sup.creditNotesConSaldo} NCs con saldo a favor)` : `${sup.creditNotes.length} NCs legales registradas (todas ya imputadas o aplicadas)`}
                                    >
                                      <span className="text-[9px] font-bold uppercase tracking-wider text-purple-700 dark:text-purple-300 block">
                                        Saldo a Favor (NCs)
                                      </span>
                                      <span className="text-xs font-bold font-mono text-purple-800 dark:text-purple-200 block mt-0.5">
                                        {formatPYG(sup.ncConsolidada)}
                                      </span>
                                      <span className="text-[10px] text-purple-600/80 dark:text-purple-400 block truncate">
                                        {sup.creditNotesConSaldo > 0
                                          ? `${sup.creditNotesConSaldo} con saldo activo`
                                          : sup.creditNotes.length > 0
                                          ? `${sup.creditNotes.length} NCs (ya aplicadas)`
                                          : "Sin NCs registradas"}
                                      </span>
                                    </div>

                                    {/* NC Pendiente de Proveedor (Devoluciones y Reclamos de Muelle) */}
                                    <div
                                      className="p-2.5 rounded-lg bg-amber-50/70 dark:bg-amber-950/30 border border-amber-100 dark:border-amber-900/40"
                                      title="Reclamos de muelle (SNC) y devoluciones físicas de mercadería pendientes de entrega de NC legal por el proveedor"
                                    >
                                      <span className="text-[9px] font-bold uppercase tracking-wider text-amber-700 dark:text-amber-300 block truncate">
                                        NC Pend. Proveedor
                                      </span>
                                      <span className="text-xs font-bold font-mono text-amber-800 dark:text-amber-200 block mt-0.5">
                                        {formatPYG(sup.ncNoRegistrada)}
                                      </span>
                                      <span className="text-[10px] text-amber-600/80 dark:text-amber-400 truncate block">
                                        {sup.devolucionesPendientes.length > 0
                                          ? `${sup.devolucionesPendientes.length} reclamos / faltantes`
                                          : "0 reclamos"}
                                      </span>
                                    </div>
                                  </div>

                                  {/* Detalle visual de Devoluciones Físicas / Reclamos Activos */}
                                  {sup.devolucionesPendientes.length > 0 && (
                                    <div className="p-2 rounded-lg bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200/60 dark:border-amber-800/40 text-[11px] space-y-1">
                                      <div className="flex items-center justify-between text-[10px] font-bold text-amber-800 dark:text-amber-300">
                                        <span className="flex items-center gap-1">
                                          <PackageMinus className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
                                          Devoluciones Activas ({sup.devolucionesPendientes.length}):
                                        </span>
                                        <span className="font-mono text-amber-900 dark:text-amber-200 font-bold">
                                          {formatPYG(sup.ncNoRegistrada)}
                                        </span>
                                      </div>
                                      <div className="space-y-1 pt-1 border-t border-amber-200/40 dark:border-amber-800/30">
                                        {sup.devolucionesPendientes.slice(0, 3).map((d: any, idx: number) => {
                                          const isParcial = d.estado === "acreditado_parcial" || (Number(d.nota_credito_monto || 0) > 0 && Number(d.saldo_pendiente || d.monto || 0) > 0)
                                          return (
                                            <div key={d.id || idx} className="flex items-center justify-between text-[10px] text-gray-700 dark:text-gray-300">
                                              <div className="flex items-center gap-1 font-mono truncate max-w-[65%]">
                                                <span className="font-bold text-gray-900 dark:text-gray-100">{d.codigo}</span>
                                                {isParcial && (
                                                  <span className="px-1.5 py-0.2 rounded text-[9px] font-extrabold bg-emerald-100 text-emerald-800 dark:bg-emerald-950/80 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-700 whitespace-nowrap">
                                                    Acreditado Parcial
                                                  </span>
                                                )}
                                              </div>
                                              <span className="font-mono font-bold text-amber-800 dark:text-amber-300 whitespace-nowrap">
                                                {formatPYG(d.saldo_pendiente ?? d.monto)}
                                              </span>
                                            </div>
                                          )
                                        })}
                                        {sup.devolucionesPendientes.length > 3 && (
                                          <span className="text-[9px] text-gray-400 italic block text-right">
                                            +{sup.devolucionesPendientes.length - 3} devoluciones más
                                          </span>
                                        )}
                                      </div>
                                    </div>
                                  )}

                                  {/* Neto Exigible Teórico */}
                                  <div className="flex items-center justify-between px-3 py-2 rounded-lg bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-200/50 dark:border-emerald-800/30">
                                    <span className="text-[11px] font-semibold text-emerald-800 dark:text-emerald-300">
                                      Neto Exigible Estimado:
                                    </span>
                                    <span className="font-mono font-bold text-xs text-emerald-700 dark:text-emerald-300">
                                      {formatPYG(sup.netoExigible)}
                                    </span>
                                  </div>

                                  {/* Fechas de Vencimiento: Facturas y Cheques */}
                                  <div className="pt-2 border-t border-gray-100 dark:border-gray-800 text-[11px] text-gray-500 space-y-1">
                                    <div className="flex items-center justify-between">
                                      <span className="flex items-center gap-1">
                                        <CalendarClock className="w-3.5 h-3.5 text-gray-400" />
                                        Vto. factura cercano:
                                      </span>
                                      <div className="flex items-center gap-1.5 font-mono">
                                        <span className={sup.tieneVencidas ? "text-red-600 dark:text-red-400 font-bold" : "text-gray-700 dark:text-gray-300"}>
                                          {sup.vencimientoMasCercano ? formatDate(sup.vencimientoMasCercano) : "Sin vencimiento"}
                                        </span>
                                        {vtoCercanoText && (
                                          <span className="text-[10px] font-bold text-gray-400">
                                            ({vtoCercanoText})
                                          </span>
                                        )}
                                      </div>
                                    </div>

                                    {sup.chequeDiferidoMasProximo && (
                                      <div className="flex items-center justify-between text-blue-700 dark:text-blue-400">
                                        <span className="flex items-center gap-1">
                                          <Clock className="w-3.5 h-3.5 text-blue-500" />
                                          Vto. cheque diferido:
                                        </span>
                                        <span className="font-mono font-semibold">
                                          {formatDate(sup.chequeDiferidoMasProximo.fecha_pago || sup.chequeDiferidoMasProximo.fecha_emision)}
                                        </span>
                                      </div>
                                    )}

                                    <div className="flex items-center justify-between">
                                      <span className="text-gray-400">Vto. factura lejano:</span>
                                      <span className="font-mono text-gray-600 dark:text-gray-300">
                                        {sup.vencimientoMasLejano ? formatDate(sup.vencimientoMasLejano) : "—"}
                                      </span>
                                    </div>
                                  </div>
                                </div>
                              </div>

                              {/* Footer Acciones Card */}
                              <div className="mt-4 pt-3 border-t border-gray-100 dark:border-gray-800 flex items-center justify-between gap-2">
                                <div className="flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    onClick={() => {
                                      if (sup.supplier_id) {
                                        setSelected360SupplierId(sup.supplier_id)
                                        setSelected360SupplierNombre(sup.supplier_nombre)
                                      }
                                    }}
                                    className="btn-ghost text-xs py-1.5 px-2.5 text-gray-500 hover:text-gray-900 dark:hover:text-white"
                                    title="Abrir Visión 360°"
                                  >
                                    360°
                                  </button>

                                  {sup.cantidadChequesDiferidos > 0 && (
                                    <button
                                      type="button"
                                      onClick={() => setViewingChequesSupplier(sup)}
                                      className="btn-ghost text-xs py-1.5 px-2.5 text-blue-600 hover:text-blue-800 dark:text-blue-400 flex items-center gap-1 border border-blue-200 dark:border-blue-800/50 rounded-lg"
                                      title="Ver cheques diferidos emitidos a este proveedor que aún no fueron compensados"
                                    >
                                      <Banknote className="w-3.5 h-3.5 text-blue-500" />
                                      <span>Cheques ({sup.cantidadChequesDiferidos})</span>
                                    </button>
                                  )}
                                </div>

                                <button
                                  type="button"
                                  onClick={() => handleSelectSupplierForDetail(sup)}
                                  className="btn-primary text-xs py-1.5 px-3 flex items-center gap-1.5 bg-indigo-600 hover:bg-indigo-700 text-white font-bold rounded-lg shadow-sm"
                                >
                                  <span>Ver Detalle & Armar Pago</span>
                                  <ArrowRight className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            </div>
                          )
                        })
                      )}
                    </div>
                  )}

                  {/* ── MODO 2: TABLA PLANA TRADICIONAL DE FACTURAS ── */}
                  {apViewMode === "table" && (
                    <div className="card p-0 overflow-hidden">
                      <div className="overflow-x-auto">
                        <table className="w-full text-left">
                          <thead>
                            <tr className="bg-gray-50 dark:bg-slate-800/80 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-100 dark:border-gray-700">
                              <th className="p-3.5 w-10"></th>
                              <th className="p-3.5">Proveedor</th>
                              <th className="p-3.5">N° Factura</th>
                              <th className="p-3.5">Timbrado</th>
                              <th className="p-3.5">Emisión</th>
                              <th className="p-3.5">Vencimiento</th>
                              <th className="p-3.5">Monto Total</th>
                              <th className="p-3.5">Saldo Pendiente</th>
                              <th className="p-3.5">Estado</th>
                              <th className="p-3.5 text-right">Acciones</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-gray-100 dark:divide-gray-700 text-sm">
                            {filteredInvoices.map(inv => {
                              const isVencida = inv.estado === "pendiente" && inv.fecha_vencimiento && new Date(inv.fecha_vencimiento) < new Date()
                              const isExpanded = expandedInvoiceId === inv.id

                              // 1. Unificar Notas de Crédito (backend aplicadas + cotejo de factura origen)
                              const backendNCs = (inv.notas_credito || []).map((nc: any) => ({
                                id: nc.id,
                                numero: nc.numero,
                                timbrado: nc.timbrado,
                                fecha: nc.fecha,
                                motivo: nc.motivo,
                                monto: nc.monto_aplicado || nc.monto_total || nc.monto,
                              }))
                              const stateNCs = creditNotes.filter(cn => 
                                (cn.numero_factura_origen && inv.numero_factura && cn.numero_factura_origen.trim() === inv.numero_factura.trim()) ||
                                (cn.supplier_id === inv.supplier_id && cn.numero_factura_origen === inv.numero_factura)
                              )
                              const seenNcKeys = new Set<string>()
                              const linkedNCs: any[] = []
                              for (const nc of [...backendNCs, ...stateNCs]) {
                                const k = nc.id || `${nc.numero}_${nc.timbrado}`
                                if (!seenNcKeys.has(k)) {
                                  seenNcKeys.add(k)
                                  linkedNCs.push(nc)
                                }
                              }

                              // 2. Unificar Solicitudes de NC (SNC) vinculadas a esta factura
                              const backendSNCs = (inv.solicitudes_nc || [])
                              const stateSNCs = supplierNcRequests.filter((s: any) => String(s.invoice_id) === String(inv.id))
                              const seenSncKeys = new Set<string>()
                              const linkedSNCs: any[] = []
                              for (const snc of [...backendSNCs, ...stateSNCs]) {
                                const k = snc.id || snc.numero_solicitud
                                if (!seenSncKeys.has(k)) {
                                  seenSncKeys.add(k)
                                  linkedSNCs.push(snc)
                                }
                              }

                              const totalNCAplicadas = linkedNCs.reduce((sum, n) => sum + Number(n.monto || 0), 0)
                              const saldoResultante = Math.max(0, Number(inv.total || 0) - totalNCAplicadas)
                              const hasPendingSnc = linkedSNCs.some(s => ["pendiente_entrega", "entregada_parcial", "pendiente"].includes(s.estado))
                              const hasResolvedSnc = linkedSNCs.some(s => s.estado === "resuelta")

                              return (
                                <Fragment key={inv.id}>
                                  <tr className={`hover:bg-gray-50 dark:hover:bg-slate-800/50 transition-colors ${isExpanded ? "bg-slate-800/40" : ""}`}>
                                    <td className="p-3.5 text-center">
                                      <button
                                        onClick={() => setExpandedInvoiceId(isExpanded ? null : inv.id)}
                                        className="p-1 text-gray-400 hover:text-white rounded hover:bg-slate-700/50 transition"
                                        title="Ver notas de crédito y solicitudes de NC vinculadas"
                                      >
                                        {isExpanded ? <ChevronDown className="w-4 h-4 text-primary" /> : <ChevronRight className="w-4 h-4" />}
                                      </button>
                                    </td>
                                    <td className="p-3.5 font-bold text-gray-900 dark:text-white max-w-xs truncate" title={inv.supplier_nombre}>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          if (inv.supplier_id) {
                                            setSelected360SupplierId(inv.supplier_id)
                                            setSelected360SupplierNombre(inv.supplier_nombre || null)
                                          }
                                        }}
                                        className="text-left group hover:text-rose-600 transition flex items-center gap-1.5"
                                        title="Abrir Visión 360° del Proveedor"
                                      >
                                        <span className="group-hover:underline">{inv.supplier_nombre || "Proveedor General"}</span>
                                        <span className="p-1 rounded-md bg-rose-50 dark:bg-rose-950/40 text-rose-600 dark:text-rose-400 group-hover:bg-rose-600 group-hover:text-white transition">
                                          <Eye className="w-3 h-3" />
                                        </span>
                                      </button>
                                      <div className="flex flex-wrap items-center gap-1 mt-0.5">
                                        {linkedNCs.length > 0 && (
                                          <span className="inline-flex items-center gap-1 text-[10px] font-bold text-purple-600 dark:text-purple-400 bg-purple-950/30 px-1.5 py-0.5 rounded border border-purple-500/30">
                                            <FileText className="w-3 h-3" /> {linkedNCs.length} NC aplicada(s)
                                          </span>
                                        )}
                                        {hasPendingSnc && (
                                          <span className="inline-flex items-center gap-1 text-[10px] font-bold text-amber-400 bg-amber-950/40 px-1.5 py-0.5 rounded border border-amber-500/40">
                                            <Clock className="w-3 h-3" /> SNC Pendiente
                                          </span>
                                        )}
                                        {hasResolvedSnc && (
                                          <span className="inline-flex items-center gap-1 text-[10px] font-bold text-emerald-400 bg-emerald-950/40 px-1.5 py-0.5 rounded border border-emerald-500/40">
                                            <CheckCircle className="w-3 h-3" /> SNC Cubierta
                                          </span>
                                        )}
                                      </div>
                                    </td>
                                    <td className="p-3.5 font-mono font-bold text-xs text-gray-900 dark:text-white">
                                      {inv.numero_factura?.startsWith("AUTO-REC-") ? (
                                        <div className="flex flex-col gap-1 items-start">
                                          <span className="inline-flex items-center gap-1 text-xs text-amber-600 dark:text-amber-400 font-bold bg-amber-500/10 px-1.5 py-0.5 rounded border border-amber-500/30">
                                            📦 {inv.numero_factura}
                                          </span>
                                          {(inv.purchase_order_numero || (inv as any).oc_numero) ? (
                                            <span className="inline-flex items-center gap-1 text-[11px] font-bold text-indigo-700 dark:text-indigo-300 bg-indigo-50 dark:bg-indigo-950/60 px-1.5 py-0.5 rounded border border-indigo-200 dark:border-indigo-800/60 shadow-xs">
                                              📋 OC: {inv.purchase_order_numero || (inv as any).oc_numero}
                                            </span>
                                          ) : (
                                            <span className="text-[10px] text-gray-400 italic font-sans font-normal">
                                              (Sin OC vinculada)
                                            </span>
                                          )}
                                        </div>
                                      ) : (
                                        <div className="flex flex-col gap-0.5 items-start">
                                          <span>{inv.numero_factura || "—"}</span>
                                          {(inv.purchase_order_numero || (inv as any).oc_numero) && (
                                            <span className="inline-flex items-center gap-1 text-[10px] font-bold text-indigo-600 dark:text-indigo-400 bg-indigo-50/70 dark:bg-indigo-950/40 px-1.5 py-0.2 rounded border border-indigo-200/60 dark:border-indigo-800/40">
                                              OC: {inv.purchase_order_numero || (inv as any).oc_numero}
                                            </span>
                                          )}
                                        </div>
                                      )}
                                    </td>
                                    <td className="p-3.5 font-mono text-xs text-gray-500">
                                      {inv.timbrado || "—"}
                                    </td>
                                    <td className="p-3.5 text-xs text-gray-500 font-mono">
                                      {inv.fecha_emision ? new Date(inv.fecha_emision).toLocaleDateString("es-PY") : "—"}
                                    </td>
                                    <td className="p-3.5 text-xs font-mono">
                                      <span className={isVencida ? "text-red-600 font-bold" : "text-gray-600 dark:text-gray-300"}>
                                        {inv.fecha_vencimiento ? new Date(inv.fecha_vencimiento).toLocaleDateString("es-PY") : "—"}
                                      </span>
                                    </td>
                                    <td className="p-3.5 font-mono text-gray-600 dark:text-gray-300">
                                      {formatPYG(inv.total)}
                                    </td>
                                    <td className="p-3.5 font-mono font-bold text-gray-900 dark:text-white">
                                      {formatPYG(inv.saldo_pendiente ?? inv.total)}
                                    </td>
                                    <td className="p-3.5">
                                      <span className={`text-xs font-semibold px-2.5 py-1 rounded-full ${
                                        inv.estado === "pagada"
                                          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300 border border-emerald-200"
                                          : isVencida
                                          ? "bg-red-50 text-red-700 dark:bg-red-900/30 dark:text-red-300 border border-red-200"
                                          : "bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300 border border-amber-200"
                                      }`}>
                                        {inv.estado === "pagada" ? "Pagada" : isVencida ? "Vencida" : "Pendiente"}
                                      </span>
                                    </td>
                                    <td className="p-3.5 text-right whitespace-nowrap">
                                      {inv.estado === "pendiente" && (
                                        <button
                                          onClick={() => handleOpenPayModal(inv)}
                                          className="btn-primary py-1 px-2.5 text-xs"
                                        >
                                          Pagar
                                        </button>
                                      )}
                                    </td>
                                  </tr>

                                  {/* FILA ACORDEÓN: Notas de Crédito y Solicitudes de NC (SNC) vinculadas */}
                                  {isExpanded && (
                                    <tr className="bg-slate-900/70 border-b border-gray-700/60">
                                      <td colSpan={10} className="p-4 pl-12">
                                        <div className="rounded-xl border border-indigo-500/20 bg-slate-950/80 p-4 space-y-4">
                                          {/* SECCIÓN 1: NOTAS DE CRÉDITO FISCALES IMPUTADAS */}
                                          <div className="space-y-2">
                                            <div className="flex items-center justify-between flex-wrap gap-2">
                                              <div className="flex items-center gap-2">
                                                <FileText className="w-4 h-4 text-purple-400" />
                                                <h5 className="text-xs font-bold uppercase tracking-wider text-white">
                                                  Notas de Crédito Fiscales Imputadas a la Factura N° {inv.numero_factura} ({linkedNCs.length})
                                                </h5>
                                              </div>
                                              <div className="text-xs font-mono text-gray-400">
                                                Saldo original: <b className="text-white">{formatPYG(inv.total)}</b> · Deducciones NC: <b className="text-purple-400">{formatPYG(totalNCAplicadas)}</b> · Saldo Resultante: <b className="text-emerald-400">{formatPYG(saldoResultante)}</b>
                                              </div>
                                            </div>

                                            {linkedNCs.length === 0 ? (
                                              <div className="p-3 rounded-lg bg-slate-900/60 border border-slate-800 text-xs text-gray-400 text-center">
                                                Sin Notas de Crédito fiscales imputadas a este comprobante.
                                              </div>
                                            ) : (
                                              <table className="w-full text-xs text-left">
                                                <thead>
                                                  <tr className="text-gray-400 border-b border-gray-800 font-semibold">
                                                    <th className="pb-2">N° Nota de Crédito</th>
                                                    <th className="pb-2">Timbrado</th>
                                                    <th className="pb-2">Fecha</th>
                                                    <th className="pb-2">Motivo</th>
                                                    <th className="pb-2 text-right">Importe NC</th>
                                                    <th className="pb-2 text-right">Saldo Resultante</th>
                                                  </tr>
                                                </thead>
                                                <tbody className="divide-y divide-gray-800/60 font-mono">
                                                  {linkedNCs.map((nc, idx) => (
                                                    <tr key={nc.id || idx} className="text-gray-300">
                                                      <td className="py-2 text-purple-300 font-bold">{nc.numero}</td>
                                                      <td className="py-2 text-gray-400">{nc.timbrado || "—"}</td>
                                                      <td className="py-2 text-gray-400">{nc.fecha ? formatDate(nc.fecha) : "—"}</td>
                                                      <td className="py-2 font-sans text-gray-300">{nc.motivo || "Ajuste / Bonificación"}</td>
                                                      <td className="py-2 text-right text-purple-400 font-bold">-{formatPYG(nc.monto)}</td>
                                                      <td className="py-2 text-right text-emerald-400 font-bold">{formatPYG(saldoResultante)}</td>
                                                    </tr>
                                                  ))}
                                                </tbody>
                                              </table>
                                            )}
                                          </div>

                                          {/* SECCIÓN 2: SOLICITUDES DE NOTA DE CRÉDITO (SNC) & DISCREPANCIAS */}
                                          <div className="space-y-2 pt-3 border-t border-gray-800">
                                            <div className="flex items-center justify-between flex-wrap gap-2">
                                              <div className="flex items-center gap-2">
                                                <ShieldAlert className="w-4 h-4 text-amber-400" />
                                                <h5 className="text-xs font-bold uppercase tracking-wider text-amber-300">
                                                  Solicitudes de Nota de Crédito (SNC) & Reclamos en Muelle ({linkedSNCs.length})
                                                </h5>
                                              </div>
                                            </div>

                                            {linkedSNCs.length === 0 ? (
                                              <div className="p-3 rounded-lg bg-slate-900/60 border border-slate-800 text-xs text-gray-400 text-center">
                                                No se generaron Solicitudes de NC (SNC) por diferencias de recepción para esta factura.
                                              </div>
                                            ) : (
                                              <table className="w-full text-xs text-left">
                                                <thead>
                                                  <tr className="text-gray-400 border-b border-gray-800 font-semibold">
                                                    <th className="pb-2">N° Solicitud</th>
                                                    <th className="pb-2">Fecha Reclamo</th>
                                                    <th className="pb-2">Motivo / Discrepancia</th>
                                                    <th className="pb-2 text-right">Monto Reclamado</th>
                                                    <th className="pb-2">Estado</th>
                                                    <th className="pb-2">NC Recibida / Contrapartida</th>
                                                  </tr>
                                                </thead>
                                                <tbody className="divide-y divide-gray-800/60 font-mono">
                                                  {linkedSNCs.map((snc, idx) => {
                                                    const isRes = snc.estado === "resuelta"
                                                    const sncDate = snc.created_at ? formatDate(snc.created_at) : (snc.fecha ? formatDate(snc.fecha) : "—")
                                                    return (
                                                      <tr key={snc.id || idx} className="text-gray-300">
                                                        <td className="py-2 text-amber-300 font-bold">{snc.numero_solicitud || "SNC"}</td>
                                                        <td className="py-2 text-gray-400">{sncDate}</td>
                                                        <td className="py-2 font-sans text-gray-300 max-w-xs truncate" title={snc.observaciones || snc.tipo_motivo}>
                                                          {snc.observaciones || snc.tipo_motivo || "Diferencia física en recepción"}
                                                        </td>
                                                        <td className="py-2 text-right text-rose-400 font-bold">
                                                          {formatPYG(snc.monto_reclamado || 0)}
                                                        </td>
                                                        <td className="py-2">
                                                          {isRes ? (
                                                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-950/60 text-emerald-400 border border-emerald-600/40">
                                                              <CheckCircle className="w-3 h-3 text-emerald-400" /> Resuelta y Compensada
                                                            </span>
                                                          ) : (
                                                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-950/60 text-amber-300 border border-amber-600/40">
                                                              <Clock className="w-3 h-3 text-amber-400" /> Pendiente NC Proveedor
                                                            </span>
                                                          )}
                                                        </td>
                                                        <td className="py-2">
                                                          {isRes ? (
                                                            <div className="space-y-0.5">
                                                              <span className="font-mono text-emerald-300 font-bold">
                                                                NC N° {snc.nc_recibida_numero || "—"}
                                                              </span>
                                                              {snc.nc_recibida_timbrado && (
                                                                <span className="text-[10px] text-gray-400 block font-mono">
                                                                  Timb: {snc.nc_recibida_timbrado}
                                                                </span>
                                                              )}
                                                              {snc.nc_recibida_monto && (
                                                                <span className="text-[10px] text-emerald-400 block font-mono font-bold">
                                                                  Importe: {formatPYG(snc.nc_recibida_monto)}
                                                                </span>
                                                              )}
                                                            </div>
                                                          ) : (
                                                            <button
                                                              type="button"
                                                              onClick={() => handleOpenResolveNcModal(snc)}
                                                              className="px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-[10px] flex items-center gap-1 shadow-sm transition"
                                                            >
                                                              <FileCheck className="w-3 h-3" /> Cargar NC Recibida
                                                            </button>
                                                          )}
                                                        </td>
                                                      </tr>
                                                    )
                                                  })}
                                                </tbody>
                                              </table>
                                            )}
                                          </div>
                                        </div>
                                      </td>
                                    </tr>
                                  )}
                                </Fragment>
                              )
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* TAB 3: LOTES DE PAGO (PAYMENT RUNS) */}
          {tab === "pagos" && (
            <div className="space-y-6">
              <div className="card p-6 bg-gradient-to-br from-blue-50 to-indigo-50/50 dark:from-slate-800/90 dark:to-slate-900 border border-blue-100 dark:border-blue-900/40 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div>
                  <span className="text-[10px] text-blue-600 dark:text-blue-400 font-black uppercase tracking-wider block">Emisión Masiva de Pagos Bancarios</span>
                  <h3 className="text-xl font-bold text-gray-900 dark:text-white mt-1">Lotes de Pago a Proveedores (SIPAP)</h3>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-1 max-w-xl">
                    Agrupá múltiples facturas para transferencias masivas vía SIPAP o cheques, con cálculo automático de retenciones y doble firma de seguridad.
                  </p>
                </div>
                <button
                  onClick={() => { setShowPaymentRunWizard(true); setRunStep(1); }}
                  className="btn-primary text-xs flex items-center gap-2 shrink-0"
                >
                  <Plus className="w-4 h-4" /> Crear Nuevo Lote
                </button>
              </div>

              {/* Lista de Lotes Ejecutados */}
              <div className="card p-0 overflow-hidden">
                <div className="p-4 border-b border-gray-100 dark:border-gray-700 font-bold text-sm text-gray-900 dark:text-white">
                  Historial de Lotes de Pago ({paymentRuns.length})
                </div>

                {paymentRuns.length === 0 ? (
                  <div className="text-center py-12 text-gray-400 text-sm">
                    No hay lotes de pago registrados. Hacé clic en "Crear Nuevo Lote" para comenzar.
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left">
                      <thead>
                        <tr className="bg-gray-50 dark:bg-slate-800/80 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-100 dark:border-gray-700">
                          <th className="p-3.5">Nombre del Lote</th>
                          <th className="p-3.5">Fecha Programada</th>
                          <th className="p-3.5">Método de Pago</th>
                          <th className="p-3.5">Monto Total</th>
                          <th className="p-3.5">Estado</th>
                          <th className="p-3.5 text-right">Acción</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100 dark:divide-gray-700 text-sm">
                        {paymentRuns.map(run => (
                          <tr key={run.id} className="hover:bg-gray-50 dark:hover:bg-slate-800/50">
                            <td className="p-3.5 font-bold text-gray-900 dark:text-white">{run.nombre}</td>
                            <td className="p-3.5 text-xs font-mono">{run.fecha_programada}</td>
                            <td className="p-3.5 text-xs capitalize">{run.metodo_pago}</td>
                            <td className="p-3.5 font-mono font-bold text-gray-900 dark:text-white">{formatPYG(run.total_monto)}</td>
                            <td className="p-3.5">
                              <span className={`text-xs font-semibold px-2.5 py-1 rounded-full ${
                                run.estado === "ejecutado" ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"
                              }`}>
                                {run.estado}
                              </span>
                            </td>
                            <td className="p-3.5 text-right">
                              <button onClick={() => setActiveRunDetail(run)} className="btn-outline py-1 px-2.5 text-xs">
                                Ver Detalle
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* TAB 4: FLUJO DE CAJA Y CAPACIDAD DE OBLIGACIÓN (SUPERMERCADO) */}
          {tab === "cashflow" && (
            <div className="space-y-6">
              {/* SUB-PESTAÑAS DE FLUJO DE CAJA */}
              <div className="flex items-center gap-2 border-b border-gray-200 dark:border-slate-800 pb-3">
                <button
                  type="button"
                  onClick={() => setCashflowSubTab("personalizado")}
                  className={`px-4 py-2.5 rounded-xl text-xs font-black transition-all flex items-center gap-2 ${
                    cashflowSubTab === "personalizado"
                      ? "bg-indigo-600 text-white shadow-md shadow-indigo-500/20"
                      : "bg-white dark:bg-slate-800 text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-slate-700 border border-gray-200 dark:border-slate-700"
                  }`}
                >
                  <Sparkles className="w-3.5 h-3.5 text-amber-300" />
                  <span>Flujo Personalizado (Diario Operativo)</span>
                  <span className="px-1.5 py-0.5 rounded text-[9px] font-black uppercase tracking-wider bg-amber-400 text-slate-950">
                    Recomendado
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => setCashflowSubTab("estandar")}
                  className={`px-4 py-2.5 rounded-xl text-xs font-bold transition-all flex items-center gap-2 ${
                    cashflowSubTab === "estandar"
                      ? "bg-blue-600 text-white shadow-md shadow-blue-500/20"
                      : "bg-white dark:bg-slate-800 text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-slate-700 border border-gray-200 dark:border-slate-700"
                  }`}
                >
                  <TrendingUp className="w-3.5 h-3.5 text-blue-500" />
                  <span>Flujo Estándar (90 Días)</span>
                </button>
              </div>

              {cashflowSubTab === "personalizado" ? (
                <CustomCashFlowView
                  data={customCashFlow}
                  loading={customCashFlowLoading}
                  dias={customDias}
                  colchon={customColchon}
                  onRefresh={() => fetchCustomCashFlow(customDias, customColchon)}
                  onChangeDias={(d) => {
                    setCustomDias(d)
                    fetchCustomCashFlow(d, customColchon)
                  }}
                  onChangeColchon={(c) => {
                    setCustomColchon(c)
                    fetchCustomCashFlow(customDias, c)
                  }}
                />
              ) : (
                <div className="space-y-6">
                  {/* Header de Control Ejecutivo */}
                  <div className="card p-6 bg-gradient-to-br from-blue-50/70 via-slate-50 to-indigo-50/50 dark:from-slate-900 dark:via-slate-800 dark:to-indigo-950/30 border border-blue-100 dark:border-blue-900/30 shadow-sm flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase tracking-wider bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300">
                          Pronóstico Financiero Real
                        </span>
                    <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                      Retail & Supermercado
                    </span>
                  </div>
                  <h3 className="text-xl font-black text-gray-900 dark:text-white flex items-center gap-2 mt-1">
                    <TrendingUp className="w-5 h-5 text-blue-600 dark:text-blue-400" />
                    Pronóstico de Flujo de Fondos y Capacidad de Obligación
                  </h3>
                  <p className="text-xs text-gray-500 dark:text-gray-400 max-w-2xl">
                    Herramienta de decisión día a día: integra disponibilidades bimonetarias reales (Bancos y Bóveda), recaudación de salón por día de semana, pasivos en mora exigibles y margen libre seguro para nuevas compras o pagos.
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-3">
                  {/* Selector de Horizonte */}
                  <div className="inline-flex rounded-xl bg-white dark:bg-slate-800 p-1 border border-gray-200 dark:border-slate-700 shadow-sm">
                    {([14, 30, 60, 90] as const).map(d => (
                      <button
                        key={d}
                        onClick={() => setCashFlowHorizonte(d)}
                        className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all ${
                          cashFlowHorizonte === d
                            ? "bg-blue-600 text-white shadow-sm"
                            : "text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white"
                        }`}
                      >
                        {d} Días
                      </button>
                    ))}
                  </div>

                  {/* Botón Refrescar en Vivo */}
                  <button
                    onClick={refreshCashFlow}
                    disabled={cashFlowLoading}
                    className="px-4 py-2 rounded-xl text-xs font-bold bg-white dark:bg-slate-800 text-gray-800 dark:text-gray-200 border border-gray-200 dark:border-slate-700 hover:bg-gray-50 dark:hover:bg-slate-700 flex items-center gap-2 shadow-sm transition-all disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 text-blue-600 ${cashFlowLoading ? "animate-spin" : ""}`} />
                    {cashFlowLoading ? "Sincronizando..." : "Actualizar en Vivo"}
                  </button>
                </div>
              </div>

              {/* 5 KPIs de Alta Dirección */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
                {/* 1. Disponibilidad Total */}
                <div className="card p-5 bg-white dark:bg-slate-800/80 border border-gray-200 dark:border-slate-700/80 shadow-sm space-y-2">
                  <div className="flex items-center justify-between text-gray-500 dark:text-gray-400">
                    <span className="text-xs font-bold uppercase tracking-wider">Disponibilidad Inmediata</span>
                    <div className="p-2 rounded-xl bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400">
                      <Landmark className="w-4 h-4" />
                    </div>
                  </div>
                  <div className="text-2xl font-black text-gray-900 dark:text-white">
                    {formatPYG(cashFlowDashboard?.disponibilidad_total ?? (cashFlow[0]?.saldo_inicial || 0))}
                  </div>
                  <div className="text-[11px] text-gray-500 dark:text-gray-400 flex flex-wrap gap-x-2">
                    <span>Bancos: <b className="text-gray-700 dark:text-gray-300">{formatPYG(cashFlowDashboard?.saldo_bancario ?? 0)}</b></span>
                    <span>•</span>
                    <span>Bóveda: <b className="text-gray-700 dark:text-gray-300">{formatPYG(cashFlowDashboard?.disponibilidad_boveda ?? 0)}</b></span>
                  </div>
                </div>

                {/* 2. Compromisos en Mora */}
                <div className="card p-5 bg-white dark:bg-slate-800/80 border border-gray-200 dark:border-slate-700/80 shadow-sm space-y-2">
                  <div className="flex items-center justify-between text-gray-500 dark:text-gray-400">
                    <span className="text-xs font-bold uppercase tracking-wider">Compromisos Vencidos (Mora)</span>
                    <div className="p-2 rounded-xl bg-amber-50 text-amber-600 dark:bg-amber-950/60 dark:text-amber-400">
                      <AlertTriangle className="w-4 h-4" />
                    </div>
                  </div>
                  <div className="text-2xl font-black text-amber-600 dark:text-amber-400">
                    {formatPYG(cashFlowDashboard?.compromisos_vencidos_mora ?? 0)}
                  </div>
                  <div className="text-[11px] text-gray-500 dark:text-gray-400">
                    {(cashFlowDashboard?.compromisos_vencidos_mora ?? 0) > 0 ? (
                      <span className="text-amber-600 dark:text-amber-400 font-bold flex items-center gap-1">
                        <AlertCircle className="w-3 h-3 inline" /> Pasivo vencido acumulado hoy
                      </span>
                    ) : (
                      <span className="text-emerald-600 font-bold flex items-center gap-1">
                        <CheckCircle2 className="w-3 h-3 inline" /> Sin pasivos vencidos en mora
                      </span>
                    )}
                  </div>
                </div>

                {/* 3. Cartera Cheques Diferidos (30d) */}
                <div className="card p-5 bg-white dark:bg-slate-800/80 border border-gray-200 dark:border-slate-700/80 shadow-sm space-y-2">
                  <div className="flex items-center justify-between text-gray-500 dark:text-gray-400">
                    <span className="text-xs font-bold uppercase tracking-wider">Cartera Cheques (30d)</span>
                    <div className="p-2 rounded-xl bg-indigo-50 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-400">
                      <Receipt className="w-4 h-4" />
                    </div>
                  </div>
                  <div className="text-2xl font-black text-indigo-600 dark:text-indigo-400">
                    {formatPYG(cashFlowDashboard?.total_cheques_cartera_30d ?? 0)}
                  </div>
                  <div className="text-[11px] text-gray-500 dark:text-gray-400">
                    Cheques diferidos por debitar en horizonte
                  </div>
                </div>

                {/* 4. Recaudación Diaria Retail */}
                <div className="card p-5 bg-white dark:bg-slate-800/80 border border-gray-200 dark:border-slate-700/80 shadow-sm space-y-2">
                  <div className="flex items-center justify-between text-gray-500 dark:text-gray-400">
                    <span className="text-xs font-bold uppercase tracking-wider">Ventas Promedio Diario</span>
                    <div className="p-2 rounded-xl bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-400">
                      <TrendingUp className="w-4 h-4" />
                    </div>
                  </div>
                  <div className="text-2xl font-black text-emerald-600 dark:text-emerald-400">
                    {formatPYG(cashFlowDashboard?.promedio_diario_ventas ?? 0)}
                  </div>
                  <div className="text-[11px] text-gray-500 dark:text-gray-400">
                    Últimos 30 días (Sábados pico ~72M)
                  </div>
                </div>

                {/* 5. Capacidad de Gasto Hoy */}
                <div className="card p-5 bg-white dark:bg-slate-800/80 border border-gray-200 dark:border-slate-700/80 shadow-sm space-y-2">
                  <div className="flex items-center justify-between text-gray-500 dark:text-gray-400">
                    <span className="text-xs font-bold uppercase tracking-wider">Capacidad Gasto Hoy</span>
                    <div className={`p-2 rounded-xl ${
                      (cashFlowDashboard?.capacidad_gasto_inmediato_hoy ?? 0) > 0
                        ? "bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-400"
                        : "bg-rose-50 text-rose-600 dark:bg-rose-950/60 dark:text-rose-400"
                    }`}>
                      <PiggyBank className="w-4 h-4" />
                    </div>
                  </div>
                  <div className={`text-2xl font-black ${
                    (cashFlowDashboard?.capacidad_gasto_inmediato_hoy ?? 0) > 0
                      ? "text-emerald-600 dark:text-emerald-400"
                      : "text-rose-600 dark:text-rose-400"
                  }`}>
                    {formatPYG(cashFlowDashboard?.capacidad_gasto_inmediato_hoy ?? 0)}
                  </div>
                  <div className="text-[11px]">
                    {(cashFlowDashboard?.capacidad_gasto_inmediato_hoy ?? 0) > 0 ? (
                      <span className="text-emerald-600 font-bold">
                        Margen compras contado
                      </span>
                    ) : (
                      <span className="text-rose-600 font-bold">
                        Restringido por pasivo vencido
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* Gráfico de Proyección de Saldo */}
              <div className="card p-6 space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h4 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                      <BarChart3 className="w-4 h-4 text-blue-600" />
                      Curva de Saldo y Umbral de Seguridad de Caja (Próximos {cashFlowHorizonte} Días)
                    </h4>
                    <p className="text-xs text-gray-500 mt-0.5">
                      Evolución diaria neta considerando la recaudación estacional de fin de semana y el flujo de pagos
                    </p>
                  </div>
                </div>

                <div className="h-72">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={cashFlow.slice(0, cashFlowHorizonte).map((cf: any) => ({
                      ...cf,
                      saldo_proyectado: Number(cf.saldo_final_proyectado ?? cf.saldo_proyectado ?? 0),
                    }))}>
                      <defs>
                        <linearGradient id="colorSaldo" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.35} />
                          <stop offset="95%" stopColor="#3b82f6" stopOpacity={0.02} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" opacity={0.12} />
                      <XAxis dataKey="fecha" fontSize={10} tickFormatter={f => f?.slice ? f.slice(5) : f} />
                      <YAxis tickFormatter={v => `${(v / 1_000_000).toFixed(0)}M`} fontSize={10} />
                      <Tooltip formatter={(v: any) => [formatPYG(Number(v)), "Saldo Proyectado"]} />
                      <ReferenceLine y={30_000_000} stroke="#ef4444" strokeDasharray="3 3" label="Colchón Mínimo (30M)" />
                      <Area type="monotone" dataKey="saldo_proyectado" stroke="#2563eb" strokeWidth={2.5} fillOpacity={1} fill="url(#colorSaldo)" />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </div>

              {/* TABLA DETALLADA DÍA A DÍA: HERRAMIENTA DE DECISIÓN OPERATIVA */}
              <div className="card overflow-hidden border border-gray-200 dark:border-slate-700 shadow-sm">
                <div className="p-4 bg-gray-50/80 dark:bg-slate-800/80 border-b border-gray-200 dark:border-slate-700 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div>
                    <h4 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                      <Calendar className="w-4 h-4 text-blue-600" />
                      Planilla Diaria de Pronóstico y Capacidad de Obligación
                    </h4>
                    <p className="text-xs text-gray-500">
                      Evaluación día por día: Disponibilidad inicial, ingresos previstos, facturas y cartera de cheques por separado, saldo al cierre y capacidad libre.
                    </p>
                  </div>
                  <span className="text-xs font-bold text-gray-500 dark:text-gray-400">
                    Mostrando {Math.min(cashFlowHorizonte, cashFlow.length)} de {cashFlow.length} días proyectados
                  </span>
                </div>

                <div className="overflow-x-auto max-h-[600px] overflow-y-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-gray-100 dark:bg-slate-800 text-gray-600 dark:text-gray-300 font-bold uppercase tracking-wider sticky top-0 z-10 border-b border-gray-200 dark:border-slate-700">
                      <tr>
                        <th className="px-3 py-3">Fecha / Día</th>
                        <th className="px-3 py-3 text-right">Disponibilidad Inicio</th>
                        <th className="px-3 py-3 text-right">(+) Ingresos Est.</th>
                        <th className="px-3 py-3 text-right text-rose-700 dark:text-rose-300">(-) Facturas Proveedores</th>
                        <th className="px-3 py-3 text-right bg-indigo-50/60 dark:bg-indigo-950/40 text-indigo-800 dark:text-indigo-300 border-x border-indigo-100 dark:border-indigo-900/40">
                          (-) Cartera Cheques
                        </th>
                        <th className="px-3 py-3 text-right">(-) Total Egresos</th>
                        <th className="px-3 py-3 text-right">(=) Saldo al Cierre</th>
                        <th className="px-3 py-3 text-center">Capacidad de Obligación</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100 dark:divide-slate-800">
                      {cashFlow.slice(0, cashFlowHorizonte).map((cf: any, idx: number) => {
                        const isToday = cf.es_hoy || idx === 0
                        const isWeekend = cf.dia_semana === "Sábado" || cf.dia_semana === "Domingo"
                        const capacidad = Number(cf.capacidad_obligarse ?? 0)
                        const saldoFinal = Number(cf.saldo_final_proyectado ?? 0)
                        const ingresos = Number(cf.ingresos_estimados ?? 0)
                        const egresos = Number(cf.egresos_estimados ?? 0)

                        const facDia = Number(cf.compromiso_facturas_dia ?? 0)
                        const facMora = Number(cf.compromiso_facturas_mora ?? 0)
                        const facTotal = Number(cf.compromiso_facturas_total ?? (facDia + facMora))
                        const facCnt = Number(cf.compromiso_facturas_cantidad ?? 0)

                        const chqDia = Number(cf.compromiso_cheques_dia ?? 0)
                        const chqMora = Number(cf.compromiso_cheques_mora ?? 0)
                        const chqTotal = Number(cf.compromiso_cheques_total ?? (chqDia + chqMora))
                        const chqCnt = Number(cf.compromiso_cheques_cantidad ?? 0)

                        return (
                          <tr
                            key={cf.fecha || idx}
                            className={`transition-colors ${
                              isToday
                                ? "bg-blue-50/60 dark:bg-blue-950/30 font-semibold"
                                : idx % 2 === 0
                                ? "bg-white dark:bg-slate-900/40"
                                : "bg-gray-50/40 dark:bg-slate-900/80"
                            } hover:bg-blue-50/40 dark:hover:bg-slate-800/60`}
                          >
                            {/* Fecha y Día */}
                            <td className="px-3 py-3 whitespace-nowrap">
                              <div className="flex items-center gap-2">
                                <span className="font-bold text-gray-900 dark:text-white">
                                  {cf.dia_nombre || cf.fecha}
                                </span>
                                {isToday && (
                                  <span className="px-2 py-0.5 rounded text-[10px] font-black bg-blue-600 text-white uppercase tracking-wider">
                                    Hoy
                                  </span>
                                )}
                                {isWeekend && !isToday && (
                                  <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300">
                                    Fin de Semana
                                  </span>
                                )}
                              </div>
                            </td>

                            {/* Disponibilidad Inicio */}
                            <td className="px-3 py-3 text-right font-medium text-gray-700 dark:text-gray-300 whitespace-nowrap">
                              {formatPYG(Number(cf.saldo_inicial ?? 0))}
                            </td>

                            {/* (+) Ingresos Proyectados */}
                            <td className="px-3 py-3 text-right whitespace-nowrap">
                              <div className="text-emerald-600 dark:text-emerald-400 font-bold">
                                + {formatPYG(ingresos)}
                              </div>
                              <div className="text-[10px] text-gray-400">
                                Vta: {formatPYG(Number(cf.ingreso_ventas_retail ?? ingresos))}
                                {Number(cf.ingreso_cobranzas_ar ?? 0) > 0 && ` | Cob: ${formatPYG(Number(cf.ingreso_cobranzas_ar))}`}
                              </div>
                            </td>

                            {/* (-) Facturas Proveedores */}
                            <td className="px-3 py-3 text-right whitespace-nowrap">
                              {facTotal > 0 ? (
                                <div>
                                  <div className="text-rose-600 dark:text-rose-400 font-bold">
                                    - {formatPYG(facTotal)}
                                  </div>
                                  <div className="text-[10px] text-gray-400">
                                    {facCnt > 0 ? `${facCnt} fac${facCnt > 1 ? "s" : ""}` : "Vencimiento"}
                                    {isToday && facMora > 0 && (
                                      <span className="text-amber-600 font-semibold ml-1">(Mora: {formatPYG(facMora)})</span>
                                    )}
                                  </div>
                                </div>
                              ) : (
                                <span className="text-gray-300 dark:text-slate-600 font-medium">-</span>
                              )}
                            </td>

                            {/* (-) Cartera Cheques Diferidos */}
                            <td className="px-3 py-3 text-right whitespace-nowrap bg-indigo-50/30 dark:bg-indigo-950/20 border-x border-indigo-100/60 dark:border-indigo-900/30">
                              {chqTotal > 0 ? (
                                <button
                                  type="button"
                                  onClick={() => setSelectedDayCheques({
                                    fecha: cf.fecha,
                                    dia_nombre: cf.dia_nombre || cf.fecha,
                                    isToday,
                                    total: chqTotal,
                                  })}
                                  className="group inline-flex flex-col items-end text-right hover:opacity-80 transition-opacity cursor-pointer"
                                  title="Clic para ver detalle de cheques de este día"
                                >
                                  <div className="text-indigo-600 dark:text-indigo-400 font-bold flex items-center gap-1 group-hover:underline">
                                    <Receipt className="w-3 h-3 text-indigo-500" />
                                    - {formatPYG(chqTotal)}
                                  </div>
                                  <div className="text-[10px] text-indigo-600/80 dark:text-indigo-300/80 font-medium flex items-center gap-1">
                                    <span>{chqCnt > 0 ? `${chqCnt} chq${chqCnt > 1 ? "s" : ""}` : "Cheque"}</span>
                                    {isToday && chqMora > 0 && (
                                      <span className="text-amber-600 font-semibold">(Mora: {formatPYG(chqMora)})</span>
                                    )}
                                    <Eye className="w-2.5 h-2.5 opacity-60 group-hover:opacity-100" />
                                  </div>
                                </button>
                              ) : (
                                <span className="text-gray-300 dark:text-slate-600 font-medium">-</span>
                              )}
                            </td>

                            {/* (-) Total Egresos */}
                            <td className="px-3 py-3 text-right whitespace-nowrap font-bold text-rose-600 dark:text-rose-400">
                              - {formatPYG(egresos)}
                            </td>

                            {/* (=) Saldo al Cierre */}
                            <td className="px-3 py-3 text-right whitespace-nowrap">
                              <span className={`font-black text-sm ${
                                saldoFinal >= 30_000_000
                                  ? "text-gray-900 dark:text-white"
                                  : saldoFinal > 0
                                  ? "text-amber-600 dark:text-amber-400"
                                  : "text-rose-600 dark:text-rose-400"
                              }`}>
                                {formatPYG(saldoFinal)}
                              </span>
                            </td>

                            {/* Capacidad de Obligación / Gasto */}
                            <td className="px-3 py-3 text-center whitespace-nowrap">
                              {capacidad >= 0 ? (
                                <div className="inline-flex flex-col items-center">
                                  <span className="px-2.5 py-0.5 rounded-full text-xs font-black bg-emerald-100 text-emerald-800 dark:bg-emerald-950/80 dark:text-emerald-300 flex items-center gap-1 shadow-sm">
                                    <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                                    + {formatPYG(capacidad)}
                                  </span>
                                  <span className="text-[9px] text-emerald-700 dark:text-emerald-400 font-medium mt-0.5">
                                    Margen libre compras
                                  </span>
                                </div>
                              ) : (
                                <div className="inline-flex flex-col items-center">
                                  <span className="px-2.5 py-0.5 rounded-full text-xs font-black bg-rose-100 text-rose-800 dark:bg-rose-950/80 dark:text-rose-300 flex items-center gap-1 shadow-sm">
                                    <AlertTriangle className="w-3 h-3 text-rose-600" />
                                    Déficit: {formatPYG(capacidad)}
                                  </span>
                                  <span className="text-[9px] text-rose-600 dark:text-rose-400 font-medium mt-0.5">
                                    Sin margen para nuevos compromisos
                                  </span>
                                </div>
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

              {/* Modal Detalle de Cartera de Cheques por Día */}
              {selectedDayCheques && (
                <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm animate-in fade-in duration-200">
                  <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl border border-gray-200 dark:border-slate-800 w-full max-w-4xl max-h-[90vh] flex flex-col overflow-hidden">
                    {/* Cabecera */}
                    <div className="p-4 border-b border-gray-200 dark:border-slate-800 flex items-center justify-between shrink-0 bg-gray-50/50 dark:bg-slate-800/50">
                      <div className="flex items-center gap-3">
                        <div className="p-2.5 rounded-xl bg-indigo-100 dark:bg-indigo-950 text-indigo-600 dark:text-indigo-400">
                          <Receipt className="w-5 h-5" />
                        </div>
                        <div>
                          <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                            Cartera de Cheques del Día — {selectedDayCheques.dia_nombre}
                          </h3>
                          <p className="text-xs text-gray-500 dark:text-gray-400">
                            {selectedDayCheques.isToday
                              ? "Incluye cheques diferidos con vencimiento hoy y cheques en cartera vencidos pendientes de cobro."
                              : "Cheques diferidos emitidos programados para débito/cobro en esta fecha."}
                          </p>
                        </div>
                      </div>
                      <button
                        onClick={() => setSelectedDayCheques(null)}
                        className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 rounded-lg hover:bg-gray-100 dark:hover:bg-slate-800 transition-colors"
                      >
                        <X className="w-5 h-5" />
                      </button>
                    </div>

                    {/* Resumen */}
                    <div className="px-6 py-3 bg-indigo-50/60 dark:bg-indigo-950/30 border-b border-indigo-100 dark:border-indigo-900/50 flex items-center justify-between shrink-0">
                      <div className="text-xs font-semibold text-indigo-900 dark:text-indigo-200">
                        Cheques en Cartera: <span className="font-black text-sm">{dayChequesList.length}</span>
                      </div>
                      <div className="text-xs font-semibold text-indigo-900 dark:text-indigo-200">
                        Total Comprometido: <span className="font-black text-sm text-indigo-700 dark:text-indigo-300">{formatPYG(selectedDayCheques.total)}</span>
                      </div>
                    </div>

                    {/* Cuerpo con tabla scrolleable */}
                    <div className="flex-1 overflow-y-auto p-4">
                      {dayChequesList.length === 0 ? (
                        <div className="py-12 text-center text-gray-400 space-y-2">
                          <Receipt className="w-10 h-10 mx-auto opacity-30" />
                          <p className="text-sm">No se encontraron cheques individuales asociados a este día en memoria.</p>
                        </div>
                      ) : (
                        <table className="w-full text-xs text-left">
                          <thead className="bg-gray-100 dark:bg-slate-800 text-gray-600 dark:text-gray-300 font-bold uppercase sticky top-0 z-10 border-b border-gray-200 dark:border-slate-700">
                            <tr>
                              <th className="px-3 py-2.5">N° Cheque</th>
                              <th className="px-3 py-2.5">Banco</th>
                              <th className="px-3 py-2.5">Beneficiario / Proveedor</th>
                              <th className="px-3 py-2.5">Fecha Emisión</th>
                              <th className="px-3 py-2.5">Fecha Pago</th>
                              <th className="px-3 py-2.5 text-center">Estado</th>
                              <th className="px-3 py-2.5 text-right">Monto</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-gray-100 dark:divide-slate-800">
                            {dayChequesList.map((chq: any, i: number) => {
                              const isVencido = (chq.fecha_pago || "") < selectedDayCheques.fecha
                              return (
                                <tr key={chq.id || i} className="hover:bg-gray-50/60 dark:hover:bg-slate-800/40">
                                  <td className="px-3 py-2 font-mono font-bold text-gray-900 dark:text-white">
                                    {chq.numero_cheque || "S/N"}
                                  </td>
                                  <td className="px-3 py-2 font-medium text-gray-700 dark:text-gray-300">
                                    {chq.banco || "-"}
                                  </td>
                                  <td className="px-3 py-2 text-gray-800 dark:text-gray-200">
                                    {chq.beneficiario || chq.supplier_nombre || "A la orden"}
                                  </td>
                                  <td className="px-3 py-2 text-gray-500 whitespace-nowrap">
                                    {chq.fecha_emision ? formatDate(chq.fecha_emision) : "-"}
                                  </td>
                                  <td className="px-3 py-2 whitespace-nowrap">
                                    <span className={isVencido ? "text-amber-600 font-bold" : "text-gray-700 dark:text-gray-300 font-medium"}>
                                      {chq.fecha_pago ? formatDate(chq.fecha_pago) : "-"}
                                    </span>
                                    {isVencido && (
                                      <span className="ml-1 text-[9px] px-1 py-0.2 bg-amber-100 text-amber-800 rounded font-bold">
                                        Vencido
                                      </span>
                                    )}
                                  </td>
                                  <td className="px-3 py-2 text-center">
                                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300">
                                      {chq.estado || "pendiente"}
                                    </span>
                                  </td>
                                  <td className="px-3 py-2 text-right font-black text-sm text-gray-900 dark:text-white whitespace-nowrap">
                                    {formatPYG(Number(chq.monto || 0))}
                                  </td>
                                </tr>
                              )
                            })}
                          </tbody>
                        </table>
                      )}
                    </div>

                    {/* Pie de acciones fijo */}
                    <div className="p-3 border-t border-gray-200 dark:border-slate-800 flex items-center justify-between shrink-0 bg-slate-50 dark:bg-slate-900">
                      <span className="text-[11px] text-gray-500">
                        Total cheques listados: {dayChequesList.length}
                      </span>
                      <button
                        type="button"
                        onClick={() => setSelectedDayCheques(null)}
                        className="px-4 py-1.5 rounded-xl text-xs font-bold bg-gray-200 dark:bg-slate-800 text-gray-800 dark:text-gray-200 hover:bg-gray-300 dark:hover:bg-slate-700 transition-colors"
                      >
                        Cerrar
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB 5: PRESUPUESTOS POR SECTOR */}
          {tab === "presupuestos" && (
            <div className="space-y-6">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="font-bold text-base text-gray-900 dark:text-white">Presupuestos Operativos de Supermercado</h3>
                  <p className="text-xs text-gray-500 mt-0.5">Control de gastos por sector y rubro de mercaderías</p>
                </div>
                <button onClick={() => setShowBudgetForm(true)} className="btn-primary text-xs flex items-center gap-1.5">
                  <Plus className="w-3.5 h-3.5" /> Asignar Presupuesto
                </button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {RUBROS_SUPERMERCADO.map(rubro => (
                  <div key={rubro.id} className="card p-5 space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-sm text-gray-900 dark:text-white">{rubro.label}</span>
                      <span className="w-3 h-3 rounded-full" style={{ backgroundColor: rubro.color }} />
                    </div>
                    <div className="space-y-1">
                      <div className="flex justify-between text-xs text-gray-500">
                        <span>Ejecutado vs Límite</span>
                        <span className="font-bold text-gray-900 dark:text-white">65%</span>
                      </div>
                      <div className="w-full bg-gray-100 dark:bg-gray-700 rounded-full h-2 overflow-hidden">
                        <div className="h-full rounded-full bg-emerald-500" style={{ width: "65%" }} />
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* TAB 6: NOTAS DE CRÉDITO Y BILLETERA A FAVOR DE PROVEEDORES (FASE 4) */}
          {tab === "credit_notes" && (
            <div className="space-y-6">
              {/* Luxury Control Deck */}
              <div className="card p-6 bg-gradient-to-br from-indigo-50/80 via-purple-50/50 to-slate-50 dark:from-slate-800/90 dark:via-indigo-950/40 dark:to-slate-900 border border-indigo-100 dark:border-indigo-900/40 flex flex-col lg:flex-row lg:items-center justify-between gap-6 shadow-sm">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase tracking-wider bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                      Billetera a Favor de la Empresa
                    </span>
                    <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                      Amortización AP
                    </span>
                  </div>
                  <h3 className="text-xl font-black text-gray-900 dark:text-white flex items-center gap-2 mt-1">
                    <Wallet className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
                    Notas de Crédito Recibidas de Proveedores
                  </h3>
                  <p className="text-xs text-gray-500 dark:text-gray-400 max-w-2xl">
                    Control exhaustivo de compensaciones comerciales, devoluciones físicas por rotura/vencimiento, y diferencias de precio con imputación contable diferenciada y billetera acumulativa de saldos aplicables a facturas.
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-4 shrink-0">
                  <div className="bg-white dark:bg-slate-900 p-3 rounded-2xl border border-indigo-100 dark:border-indigo-900/50 shadow-sm text-right">
                    <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wider block">Billetera Disponible</span>
                    <span className="text-lg font-black font-mono text-emerald-600 dark:text-emerald-400">
                      {formatPYG(totalSaldoDisponibleNC)}
                    </span>
                  </div>
                  <button
                    onClick={() => setShowNCModal(true)}
                    className="px-5 py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 text-white text-xs font-extrabold transition flex items-center gap-2 shadow-lg shadow-indigo-500/25"
                  >
                    <Plus className="w-4 h-4" /> Registrar Nota de Crédito
                  </button>
                </div>
              </div>

              {/* Barra de Filtros */}
              <div className="card p-4 flex flex-col md:flex-row gap-3">
                <div className="relative flex-1">
                  <Search className="w-4 h-4 absolute left-3 top-3 text-gray-400" />
                  <input
                    type="text"
                    placeholder="Buscar por N° NC, N° Factura, proveedor o motivo..."
                    value={ncSearch}
                    onChange={e => setNcSearch(e.target.value)}
                    className="input-field pl-9 text-xs"
                  />
                </div>

                {/* Buscador de Proveedor sin Dropdown plano */}
                <div className="w-full md:w-72">
                  <SupplierSearchInput
                    value={ncFilterSupplier === "todos" ? "" : (allSuppliers.find(s => s.id === ncFilterSupplier)?.razon_social || allSuppliers.find(s => s.id === ncFilterSupplier)?.nombre_fantasia || "")}
                    supplierId={ncFilterSupplier === "todos" ? undefined : ncFilterSupplier}
                    suppliers={allSuppliers}
                    allowManual={false}
                    placeholder="Filtrar proveedor (nombre, fantasía, RUC)..."
                    onSelectSupplier={(s) => setNcFilterSupplier(s.id || "todos")}
                    onClear={() => setNcFilterSupplier("todos")}
                    className="text-xs"
                  />
                </div>

                <select
                  value={ncFilterSaldo}
                  onChange={e => setNcFilterSaldo(e.target.value as any)}
                  className="input-field md:w-56 text-xs font-bold"
                >
                  <option value="pendientes">Solo con Saldo Pendiente</option>
                  <option value="todas">Todas las Notas de Crédito ({creditNotes.length})</option>
                  <option value="agotadas">Aplicadas / Sin Saldo</option>
                </select>

                <select
                  value={ncFilterMotivo}
                  onChange={e => setNcFilterMotivo(e.target.value)}
                  className="input-field md:w-56 text-xs"
                >
                  <option value="todos">Todos los Motivos</option>
                  {MOTIVOS_NC.map(m => (
                    <option key={m.id} value={m.id}>{m.label}</option>
                  ))}
                </select>

                <select
                  value={ncFilterImpacto}
                  onChange={e => setNcFilterImpacto(e.target.value)}
                  className="input-field md:w-52 text-xs"
                >
                  <option value="todos">Todo Impacto Contable</option>
                  <option value="otros_ingresos">Otros Ingresos (Comercial)</option>
                  <option value="recuperacion_merma">Recup. Merma (Devolución)</option>
                </select>
              </div>

              {/* Tabla de Notas de Crédito */}
              <div className="card p-0 overflow-hidden">
                <div className="p-4 border-b border-gray-100 dark:border-gray-700 flex items-center justify-between">
                  <span className="font-bold text-sm text-gray-900 dark:text-white">
                    Historial de Notas de Crédito ({filteredCreditNotes.length})
                  </span>
                  <div className="text-xs text-gray-500">
                    Total Emitido: <span className="font-mono font-bold text-gray-900 dark:text-white">{formatPYG(totalNotasCredito)}</span>
                  </div>
                </div>

                {filteredCreditNotes.length === 0 ? (
                  <div className="text-center py-16 text-gray-400 text-sm space-y-2">
                    <FileText className="w-10 h-10 mx-auto text-gray-300 dark:text-gray-600" />
                    <p className="font-medium">No se encontraron Notas de Crédito con los filtros seleccionados.</p>
                    <p className="text-xs text-gray-400">Podés registrar una nueva haciendo clic en "Registrar Nota de Crédito".</p>
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left">
                      <thead>
                        <tr className="bg-gray-50 dark:bg-slate-800/80 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-100 dark:border-gray-700">
                          <th className="p-3.5">Proveedor</th>
                          <th className="p-3.5">Timbrado</th>
                          <th className="p-3.5">N° NC</th>
                          <th className="p-3.5">Factura Origen</th>
                          <th className="p-3.5">Emisión</th>
                          <th className="p-3.5">Recepción</th>
                          <th className="p-3.5">Motivo & Imputación</th>
                          <th className="p-3.5 text-right">Monto Original</th>
                          <th className="p-3.5 text-right">Saldo Disponible</th>
                          <th className="p-3.5 text-center">Adjunto</th>
                          <th className="p-3.5 text-right">Acciones</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100 dark:divide-gray-700 text-sm">
                        {filteredCreditNotes.map(cn => {
                          const saldo = Number(cn.saldo_disponible !== undefined ? cn.saldo_disponible : cn.monto)
                          const tieneSaldo = saldo > 0
                          const esMerma = cn.impacto_contable === "recuperacion_merma"

                          return (
                            <tr key={cn.id} className="hover:bg-gray-50 dark:hover:bg-slate-800/50 transition-colors">
                              <td className="p-3.5 font-bold text-gray-900 dark:text-white">
                                <div>{cn.supplier_nombre || "Proveedor Desconocido"}</div>
                              </td>
                              <td className="p-3.5 font-mono text-xs text-gray-500">
                                {cn.timbrado || "—"}
                              </td>
                              <td className="p-3.5 font-mono font-bold text-xs text-purple-700 dark:text-purple-300">
                                {cn.numero}
                              </td>
                              <td className="p-3.5 font-mono text-xs text-gray-500">
                                {cn.numero_factura_origen || "—"}
                              </td>
                              <td className="p-3.5 font-mono text-xs text-gray-500">
                                {cn.fecha ? formatDate(cn.fecha) : "—"}
                              </td>
                              <td className="p-3.5 font-mono text-xs text-indigo-600 dark:text-indigo-400 font-semibold">
                                {cn.fecha_recepcion ? formatDate(cn.fecha_recepcion) : (cn.fecha ? formatDate(cn.fecha) : "—")}
                              </td>
                              <td className="p-3.5 text-xs">
                                <div className="font-medium text-gray-800 dark:text-gray-200">{cn.motivo}</div>
                                <div className="flex items-center gap-1.5 mt-1">
                                  <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                                    esMerma
                                      ? "bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300"
                                      : "bg-blue-100 text-blue-800 dark:bg-blue-950/70 dark:text-blue-300"
                                  }`}>
                                    {esMerma ? "Recuperación de Merma" : "Otros Ingresos"}
                                  </span>
                                  {cn.motivo_categoria && (
                                    <span className="text-[10px] text-gray-400 border border-gray-200 dark:border-gray-700 px-1.5 py-0.5 rounded">
                                      {MOTIVOS_NC.find(m => m.id === cn.motivo_categoria)?.label || cn.motivo_categoria}
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td className="p-3.5 font-mono font-bold text-right text-gray-700 dark:text-gray-300">
                                {formatPYG(cn.monto)}
                              </td>
                              <td className="p-3.5 text-right">
                                <span className={`inline-block font-mono font-black text-xs px-2.5 py-1 rounded-full ${
                                  tieneSaldo
                                    ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-800"
                                    : "bg-gray-100 text-gray-500 dark:bg-slate-800 dark:text-gray-400"
                                }`}>
                                  {formatPYG(saldo)}
                                </span>
                              </td>
                              <td className="p-3.5 text-center">
                                {cn.archivo_adjunto_path ? (
                                  <a
                                    href={cn.archivo_adjunto_path}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="inline-flex items-center gap-1 text-indigo-600 dark:text-indigo-400 hover:underline text-xs font-bold p-1 rounded hover:bg-indigo-50 dark:hover:bg-indigo-950/50"
                                    title="Ver comprobante escaneado"
                                  >
                                    <Paperclip className="w-4 h-4" />
                                    <span className="text-[10px]">Ver</span>
                                  </a>
                                ) : (
                                  <span className="text-[10px] text-gray-400">Sin adjunto</span>
                                )}
                              </td>
                              <td className="p-3.5 text-right space-x-1.5">
                                {tieneSaldo && (
                                  <button
                                    onClick={() => handleOpenApplyModal(cn)}
                                    className="px-2.5 py-1 text-xs font-bold rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white transition shadow-sm"
                                    title="Aplicar saldo de esta NC a una factura pendiente"
                                  >
                                    Aplicar
                                  </button>
                                )}
                                <button
                                  onClick={() => handleViewApplications(cn)}
                                  className="px-2.5 py-1 text-xs font-medium rounded-lg border border-gray-200 dark:border-gray-700 hover:bg-gray-100 dark:hover:bg-slate-800 text-gray-700 dark:text-gray-300 transition"
                                  title="Ver historial de aplicaciones a facturas"
                                >
                                  Historial
                                </button>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          )}
        </>
      )}

      {/* MODAL: Pago Directo de Factura / Cuota Parcial */}
      {showPayModal && (
        <div className="modal-overlay" onClick={() => setShowPayModal(null)}>
          <div className="modal-content max-w-md" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b">
              <h3 className="text-lg font-bold text-gray-900 dark:text-white">Registrar Pago a Proveedor</h3>
              <p className="text-xs text-gray-500 mt-0.5 flex items-center gap-1.5 flex-wrap">
                <span>{showPayModal.supplier_nombre} — Factura N° {showPayModal.numero_factura}</span>
                {(showPayModal.purchase_order_numero || (showPayModal as any).oc_numero) && (
                  <span className="font-bold text-indigo-700 dark:text-indigo-300 bg-indigo-50 dark:bg-indigo-950/60 px-1.5 py-0.5 rounded border border-indigo-200 dark:border-indigo-800/60 text-[11px]">
                    📋 OC: {showPayModal.purchase_order_numero || (showPayModal as any).oc_numero}
                  </span>
                )}
              </p>
              <div className="mt-3 p-3 bg-slate-50 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700 flex items-center justify-between text-xs">
                <div>
                  <span className="text-gray-400 block text-[10px] uppercase font-bold">Total Factura</span>
                  <span className="font-bold font-mono text-slate-800 dark:text-slate-200">{formatPYG(showPayModal.total)}</span>
                </div>
                <div className="text-right">
                  <span className="text-gray-400 block text-[10px] uppercase font-bold">Saldo Pendiente</span>
                  <span className="font-bold font-mono text-amber-600 dark:text-amber-400">{formatPYG(showPayModal.saldo_pendiente)}</span>
                </div>
              </div>
            </div>
            <div className="p-6 space-y-3 text-xs">
              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="label-field font-bold text-gray-700 dark:text-gray-300">Monto a Abonar (₲) *</label>
                  {Number(payForm.monto) < (showPayModal.saldo_pendiente ?? showPayModal.total ?? 0) && Number(payForm.monto) > 0 && (
                    <span className="text-[10px] text-amber-600 font-bold">Pago parcial / cuota</span>
                  )}
                </div>
                <CurrencyInput
                  className="input-field font-mono text-sm font-bold text-right"
                  value={payForm.monto}
                  onChangeValue={(num, formatted) => setPayForm({ ...payForm, monto: String(num) })}
                  max={showPayModal.saldo_pendiente ?? showPayModal.total}
                />
                {Number(payForm.monto) < (showPayModal.saldo_pendiente ?? showPayModal.total ?? 0) && Number(payForm.monto) > 0 && (
                  <p className="text-[10px] text-amber-600 dark:text-amber-400 mt-1 font-medium">
                    ℹ️ Quedará un saldo pendiente de {formatPYG((showPayModal.saldo_pendiente ?? showPayModal.total ?? 0) - Number(payForm.monto))} para futuras cuotas.
                  </p>
                )}
              </div>
              <div>
                <label className="label-field font-bold text-gray-700 dark:text-gray-300">Medio de Pago</label>
                <select
                  className="input-field"
                  value={payForm.payment_method}
                  onChange={e => setPayForm({ ...payForm, payment_method: e.target.value })}
                >
                  <option value="transferencia">Transferencia Bancaria (SIPAP)</option>
                  <option value="cheque">Cheque Propio</option>
                  <option value="efectivo">Efectivo de Caja Central</option>
                  <option value="fondo_fijo">Fondo Fijo / Caja Chica</option>
                </select>
              </div>

              {payForm.payment_method === "fondo_fijo" && (
                <div className="p-3 bg-indigo-50 dark:bg-indigo-950/40 rounded-xl border border-indigo-200 dark:border-indigo-800 space-y-2">
                  <label className="label-field text-indigo-900 dark:text-indigo-200 font-bold">
                    Caja Chica / Fondo Fijo de Origen *
                  </label>
                  <select
                    className="input-field bg-white dark:bg-slate-800"
                    value={payForm.petty_cash_fund_id}
                    onChange={e => setPayForm({ ...payForm, petty_cash_fund_id: e.target.value })}
                  >
                    <option value="">-- Seleccionar fondo fijo --</option>
                    {funds.map((f: any) => (
                      <option key={f.id} value={f.id}>
                        {f.nombre} — Saldo: {formatPYG(f.saldo_actual)}
                      </option>
                    ))}
                  </select>
                  <p className="text-[10px] text-indigo-600 dark:text-indigo-400">
                    ℹ️ El pago se descontará de la caja chica seleccionada y se generará el comprobante de rendición correspondiente.
                  </p>
                </div>
              )}
              <div>
                <label className="label-field font-bold text-gray-700 dark:text-gray-300">N° Recibo Oficial del Proveedor / Referencia</label>
                <input
                  className="input-field"
                  placeholder="Ej: Recibo N° 001-001-004523 (Cuota 1 de 12)"
                  value={payForm.referencia}
                  onChange={e => setPayForm({ ...payForm, referencia: e.target.value })}
                />
                <span className="text-[10px] text-gray-400 mt-0.5 block">
                  Para seguros u obligaciones a cuotas, ingrese aquí el número de recibo de dinero recibido de la aseguradora.
                </span>
              </div>
            </div>
            <div className="p-6 border-t flex justify-end gap-3">
              <button onClick={() => setShowPayModal(null)} className="btn-ghost text-xs">Cancelar</button>
              <button
                onClick={handleConfirmDirectPayment}
                disabled={submittingPayment || !payForm.monto}
                className="btn-primary text-xs disabled:opacity-50"
              >
                {submittingPayment ? <Loader2 className="w-4 h-4 animate-spin" /> : "Confirmar Pago"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Wizard Payment Run Builder */}
      {showPaymentRunWizard && (
        <div className="modal-overlay" onClick={() => setShowPaymentRunWizard(false)}>
          <div className="modal-content max-w-4xl" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b flex items-center justify-between">
              <div>
                <h3 className="text-lg font-bold text-gray-900 dark:text-white flex items-center gap-2">
                  <Layers className="w-5 h-5 text-primary" />
                  Asistente de Lotes de Pago Bancario (SIPAP)
                </h3>
                <p className="text-xs text-gray-500 mt-0.5">Paso {runStep} de 2 — Selección y confirmación de órdenes de pago</p>
              </div>
              <button onClick={() => setShowPaymentRunWizard(false)} className="text-gray-400 hover:text-gray-600">
                <XCircle className="w-5 h-5" />
              </button>
            </div>

            <div className="p-6 space-y-4 max-h-[65vh] overflow-y-auto">
              {runStep === 1 ? (
                <div className="space-y-4 text-xs">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div>
                      <label className="label-field">Nombre del Lote *</label>
                      <input
                        className="input-field"
                        value={runForm.nombre}
                        onChange={e => setRunForm({ ...runForm, nombre: e.target.value })}
                      />
                    </div>
                    <div>
                      <label className="label-field">Fecha de Ejecución *</label>
                      <input
                        className="input-field"
                        type="date"
                        value={runForm.fecha_programada}
                        onChange={e => setRunForm({ ...runForm, fecha_programada: e.target.value })}
                      />
                    </div>
                  </div>

                  <div className="pt-2">
                    <div className="flex items-center justify-between mb-2">
                      <span className="font-bold text-gray-700 dark:text-gray-300">
                        Seleccionar Facturas de Proveedores ({selectedInvoiceIds.size} seleccionadas)
                      </span>
                      <button onClick={handleSelectAllInvoices} className="btn-ghost text-xs text-primary">
                        {selectedInvoiceIds.size === invoices.filter(i => i.estado === "pendiente").length ? "Deseleccionar Todas" : "Seleccionar Todas"}
                      </button>
                    </div>

                    <div className="border rounded-xl overflow-hidden max-h-72 overflow-y-auto">
                      <table className="w-full text-left">
                        <thead>
                          <tr className="bg-gray-50 dark:bg-slate-800 text-[11px] font-bold text-gray-500 uppercase">
                            <th className="p-3 w-10"></th>
                            <th className="p-3">Proveedor</th>
                            <th className="p-3">Factura</th>
                            <th className="p-3">Vencimiento</th>
                            <th className="p-3 text-right">Saldo Pendiente</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y text-xs">
                          {invoices.filter(i => i.estado === "pendiente").map(inv => {
                            const isSelected = selectedInvoiceIds.has(inv.id)
                            return (
                              <tr
                                key={inv.id}
                                onClick={() => handleToggleInvoiceSelection(inv.id)}
                                className={`cursor-pointer ${isSelected ? "bg-primary/5 dark:bg-primary/10" : "hover:bg-gray-50"}`}
                              >
                                <td className="p-3">
                                  <input type="checkbox" checked={isSelected} readOnly className="rounded text-primary" />
                                </td>
                                <td className="p-3 font-bold">{inv.supplier_nombre}</td>
                                <td className="p-3 font-mono">
                                  <div>{inv.numero_factura}</div>
                                  {(inv.purchase_order_numero || (inv as any).oc_numero) && (
                                    <span className="inline-flex items-center gap-1 text-[10px] font-bold text-indigo-600 dark:text-indigo-400">
                                      📋 OC: {inv.purchase_order_numero || (inv as any).oc_numero}
                                    </span>
                                  )}
                                </td>
                                <td className="p-3 font-mono">{inv.fecha_vencimiento || "—"}</td>
                                <td className="p-3 font-mono font-bold text-right">{formatPYG(inv.saldo_pendiente ?? inv.total)}</td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  <div className="p-4 rounded-xl bg-primary/5 border border-primary/20 flex items-center justify-between">
                    <span className="font-bold text-gray-700 dark:text-gray-300">Total del Lote</span>
                    <span className="text-xl font-extrabold text-primary font-mono">{formatPYG(totalSelectedRun)}</span>
                  </div>
                </div>
              ) : null}
            </div>

            <div className="p-6 border-t flex justify-end gap-3">
              <button onClick={() => setShowPaymentRunWizard(false)} className="btn-ghost text-xs">Cancelar</button>
              <button
                onClick={handleCreatePaymentRun}
                disabled={submittingRun || selectedInvoiceIds.size === 0}
                className="btn-primary text-xs disabled:opacity-50 flex items-center gap-2"
              >
                {submittingRun ? <Loader2 className="w-4 h-4 animate-spin" /> : "Generar Lote de Pago"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 🧾 MODAL: REGISTRAR NOTA DE CRÉDITO DE PROVEEDOR (FASE 4) */}
      {showNCModal && (
        <div className="modal-overlay" onClick={() => setShowNCModal(false)}>
          <div className="modal-content max-w-2xl max-h-[90vh] flex flex-col overflow-hidden p-0 shadow-2xl rounded-2xl" onClick={e => e.stopPropagation()}>
            {/* Header Fijo */}
            <div className="p-5 sm:p-6 border-b border-gray-100 dark:border-gray-700 bg-gradient-to-r from-indigo-50/50 to-purple-50/50 dark:from-slate-800 dark:to-slate-800/80 shrink-0">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="p-2 rounded-xl bg-indigo-600 text-white shadow-md">
                    <FileText className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-lg font-black text-gray-900 dark:text-white">Registrar Nota de Crédito de Proveedor</h3>
                    <p className="text-xs text-gray-500 dark:text-gray-400">
                      Incorporación de saldo a favor de la empresa para amortización de cuentas por pagar.
                    </p>
                  </div>
                </div>
                <button onClick={() => setShowNCModal(false)} className="p-1 rounded-lg hover:bg-gray-100 dark:hover:bg-slate-700 text-gray-400 hover:text-gray-600">
                  <XCircle className="w-5 h-5" />
                </button>
              </div>
            </div>

            {/* Formulario con cuerpo scrolleable y footer fijo */}
            <form onSubmit={handleCreateNC} className="flex flex-col flex-1 overflow-hidden">
              <div className="p-5 sm:p-6 space-y-4 text-xs flex-1 overflow-y-auto">
                {/* Proveedor con Buscador Inteligente por Nombre, Fantasía y RUC */}
                <div>
                  <SupplierSearchInput
                    value={allSuppliers.find(s => s.id === ncForm.supplier_id)?.razon_social || allSuppliers.find(s => s.id === ncForm.supplier_id)?.nombre_fantasia || ""}
                    supplierId={ncForm.supplier_id}
                    suppliers={allSuppliers}
                    allowManual={false}
                    label="Proveedor Emisor *"
                    placeholder="Buscar por Razón Social, Nombre Fantasía o RUC..."
                    onSelectSupplier={(s) => setNcForm(prev => ({ ...prev, supplier_id: s.id || "" }))}
                    onClear={() => setNcForm(prev => ({ ...prev, supplier_id: "" }))}
                    required
                  />
                </div>

                {/* N° NC y Timbrado */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div>
                    <label className="label-field font-bold">N° Nota de Crédito *</label>
                    <input
                      className="input-field font-mono font-bold"
                      placeholder="001-001-0001234"
                      value={ncForm.numero}
                      onChange={e => setNcForm({ ...ncForm, numero: e.target.value })}
                      required
                    />
                  </div>
                  <div>
                    <label className="label-field font-bold">Timbrado Fiscal</label>
                    <input
                      className="input-field font-mono"
                      placeholder="18545636"
                      value={ncForm.timbrado}
                      onChange={e => setNcForm({ ...ncForm, timbrado: e.target.value })}
                    />
                  </div>
                </div>

                {/* Factura Origen, Fecha de Emisión y Fecha de Recepción */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label className="label-field">Factura Origen (Ref.)</label>
                    <input
                      className="input-field font-mono"
                      placeholder="001-001-0009876"
                      value={ncForm.numero_factura_origen}
                      onChange={e => setNcForm({ ...ncForm, numero_factura_origen: e.target.value })}
                    />
                  </div>
                  <div>
                    <label className="label-field font-bold">Fecha de Emisión *</label>
                    <input
                      type="date"
                      className="input-field font-mono"
                      value={ncForm.fecha}
                      onChange={e => setNcForm({ ...ncForm, fecha: e.target.value })}
                      required
                    />
                  </div>
                  <div>
                    <label className="label-field font-bold text-indigo-600 dark:text-indigo-400">Fecha de Recepción *</label>
                    <input
                      type="date"
                      className="input-field font-mono border-indigo-300 dark:border-indigo-700 bg-indigo-50/20 dark:bg-indigo-950/20"
                      value={ncForm.fecha_recepcion}
                      onChange={e => setNcForm({ ...ncForm, fecha_recepcion: e.target.value })}
                      required
                    />
                  </div>
                </div>

                {/* Monto con separador de miles y Categoría de Motivo */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div>
                    <label className="label-field font-bold">Monto Total (₲) *</label>
                    <CurrencyInput
                      value={ncForm.monto}
                      onChangeValue={(numVal) => setNcForm(prev => ({ ...prev, monto: numVal > 0 ? String(numVal) : "" }))}
                      placeholder="0"
                      className="input-field font-mono text-sm font-black text-indigo-600 dark:text-indigo-400"
                      required
                    />
                  </div>
                  <div>
                    <label className="label-field font-bold">Categoría del Motivo *</label>
                    <select
                      className="input-field"
                      value={ncForm.motivo_categoria}
                      onChange={e => {
                        const m = MOTIVOS_NC.find(x => x.id === e.target.value)
                        setNcForm(prev => ({
                          ...prev,
                          motivo_categoria: e.target.value,
                          impacto_contable: m ? m.defaultImpact : prev.impacto_contable
                        }))
                      }}
                    >
                      {MOTIVOS_NC.map(m => (
                        <option key={m.id} value={m.id}>{m.label}</option>
                      ))}
                    </select>
                  </div>
                </div>

                {/* Impacto Contable */}
                <div className="p-3.5 rounded-2xl bg-gray-50 dark:bg-slate-800/80 border border-gray-200 dark:border-gray-700/80 space-y-2">
                  <label className="text-[11px] font-bold text-gray-700 dark:text-gray-300 block">
                    Impacto Contable & Operativo
                  </label>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <label className={`p-3 rounded-xl border cursor-pointer transition flex items-start gap-2.5 ${
                      ncForm.impacto_contable === "otros_ingresos"
                        ? "bg-blue-50/80 dark:bg-blue-950/40 border-blue-300 dark:border-blue-700 shadow-sm"
                        : "bg-white dark:bg-slate-900 border-gray-200 dark:border-gray-700 opacity-70"
                    }`}>
                      <input
                        type="radio"
                        name="impacto_contable"
                        value="otros_ingresos"
                        checked={ncForm.impacto_contable === "otros_ingresos"}
                        onChange={() => setNcForm({ ...ncForm, impacto_contable: "otros_ingresos" })}
                        className="mt-0.5 text-blue-600"
                      />
                      <div>
                        <div className="font-bold text-gray-900 dark:text-white">Otros Ingresos (Comercial)</div>
                        <div className="text-[10px] text-gray-500 mt-0.5">
                          Descuento acordado a posteriori o bonificación. No altera el costo de stock ni afecta mermas físicas.
                        </div>
                      </div>
                    </label>

                    <label className={`p-3 rounded-xl border cursor-pointer transition flex items-start gap-2.5 ${
                      ncForm.impacto_contable === "recuperacion_merma"
                        ? "bg-amber-50/80 dark:bg-amber-950/40 border-amber-300 dark:border-amber-700 shadow-sm"
                        : "bg-white dark:bg-slate-900 border-gray-200 dark:border-gray-700 opacity-70"
                    }`}>
                      <input
                        type="radio"
                        name="impacto_contable"
                        value="recuperacion_merma"
                        checked={ncForm.impacto_contable === "recuperacion_merma"}
                        onChange={() => setNcForm({ ...ncForm, impacto_contable: "recuperacion_merma" })}
                        className="mt-0.5 text-amber-600"
                      />
                      <div>
                        <div className="font-bold text-gray-900 dark:text-white">Recuperación de Merma</div>
                        <div className="text-[10px] text-gray-500 mt-0.5">
                          Devolución física por vencimiento o rotura. Reversa la pérdida de merma o faltante de mercadería.
                        </div>
                      </div>
                    </label>
                  </div>
                </div>

                {/* Motivo Detallado */}
                <div>
                  <label className="label-field font-bold">Descripción del Motivo *</label>
                  <input
                    className="input-field"
                    placeholder="Ej: Lote de 12 unidades vencidas retiradas por preventista según acta N° 45"
                    value={ncForm.motivo}
                    onChange={e => setNcForm({ ...ncForm, motivo: e.target.value })}
                    required
                  />
                </div>

                {/* Carga de Comprobante Escaneado Directo */}
                <div className="p-3.5 rounded-2xl bg-indigo-50/50 dark:bg-indigo-950/20 border border-indigo-100 dark:border-indigo-900/40 space-y-2">
                  <label className="text-[11px] font-bold text-gray-700 dark:text-gray-300 flex items-center gap-1.5">
                    <Upload className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
                    Adjuntar Comprobante Escaneado (PDF o Imagen)
                  </label>
                  
                  {ncForm.archivo_adjunto_path ? (
                    <div className="flex items-center justify-between p-2.5 bg-white dark:bg-slate-900 rounded-xl border border-emerald-300 dark:border-emerald-700 text-xs">
                      <div className="flex items-center gap-2 text-emerald-700 dark:text-emerald-400 font-bold truncate">
                        <CheckCircle2 className="w-4 h-4 shrink-0" />
                        <span className="truncate">{uploadedFileName || "Comprobante cargado correctamente"}</span>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <a
                          href={ncForm.archivo_adjunto_path}
                          target="_blank"
                          rel="noreferrer"
                          className="text-indigo-600 hover:underline font-bold text-[11px]"
                        >
                          Ver
                        </a>
                        <button
                          type="button"
                          onClick={() => { setNcForm(prev => ({ ...prev, archivo_adjunto_path: "" })); setUploadedFileName("") }}
                          className="text-gray-400 hover:text-rose-500 text-[11px]"
                        >
                          Quitar
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="flex items-center gap-3">
                      <input
                        type="file"
                        accept=".pdf,image/png,image/jpeg,image/webp"
                        onChange={handleUploadNCFile}
                        disabled={uploadingNCFile}
                        className="text-xs file:mr-3 file:py-2 file:px-3.5 file:rounded-xl file:border-0 file:text-xs file:font-bold file:bg-indigo-600 file:text-white hover:file:bg-indigo-500 cursor-pointer text-gray-500"
                      />
                      {uploadingNCFile && (
                        <div className="flex items-center gap-1.5 text-indigo-600 text-xs font-bold">
                          <Loader2 className="w-3.5 h-3.5 animate-spin" /> Subiendo...
                        </div>
                      )}
                    </div>
                  )}
                  <p className="text-[10px] text-gray-400">
                    Carga directa desde tu computadora (PDF o fotos del comprobante firmado por el proveedor).
                  </p>
                </div>

                {/* Observaciones */}
                <div>
                  <label className="label-field">Observaciones Internas</label>
                  <textarea
                    rows={2}
                    className="input-field"
                    placeholder="Detalles adicionales, número de acta o referencia interna..."
                    value={ncForm.observaciones}
                    onChange={e => setNcForm({ ...ncForm, observaciones: e.target.value })}
                  />
                </div>
              </div>

              {/* Footer Fijo Siempre Visible (Sin Desbordarse) */}
              <div className="p-4 sm:p-5 border-t border-gray-100 dark:border-gray-700 flex justify-end items-center gap-3 bg-gray-50 dark:bg-slate-850 shrink-0">
                <button
                  type="button"
                  onClick={() => setShowNCModal(false)}
                  className="btn-ghost text-xs"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={submittingNC || uploadingNCFile}
                  className="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-extrabold transition flex items-center gap-2 shadow-md shadow-indigo-600/30 disabled:opacity-50"
                >
                  {submittingNC ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
                  Guardar Nota de Crédito
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* 💳 MODAL: APLICAR SALDO DE NC A FACTURA PENDIENTE (FASE 4) */}
      {showApplyModal && (
        <div className="modal-overlay" onClick={() => setShowApplyModal(null)}>
          <div className="modal-content max-w-lg" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b border-gray-100 dark:border-gray-700 bg-gradient-to-r from-emerald-50/50 to-teal-50/50 dark:from-slate-800 dark:to-slate-800/80">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="p-2 rounded-xl bg-emerald-600 text-white shadow-md">
                    <Wallet className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-lg font-black text-gray-900 dark:text-white">Amortizar Factura con Nota de Crédito</h3>
                    <p className="text-xs text-gray-500 dark:text-gray-400">
                      Aplica el crédito disponible a una factura por pagar del mismo proveedor.
                    </p>
                  </div>
                </div>
                <button onClick={() => setShowApplyModal(null)} className="p-1 rounded-lg hover:bg-gray-100 dark:hover:bg-slate-700 text-gray-400 hover:text-gray-600">
                  <XCircle className="w-5 h-5" />
                </button>
              </div>
            </div>

            <form onSubmit={handleApplyNC}>
              <div className="p-6 space-y-4 text-xs">
                {/* Resumen NC */}
                <div className="p-3.5 rounded-2xl bg-emerald-50/60 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-800/40 flex items-center justify-between">
                  <div>
                    <span className="text-[10px] font-bold text-emerald-800 dark:text-emerald-400 uppercase tracking-wider block">
                      Nota de Crédito N° {showApplyModal.numero}
                    </span>
                    <span className="font-bold text-gray-900 dark:text-white text-xs">
                      {showApplyModal.supplier_nombre}
                    </span>
                  </div>
                  <div className="text-right">
                    <span className="text-[10px] text-gray-500 block">Saldo Disponible</span>
                    <span className="text-base font-black font-mono text-emerald-600 dark:text-emerald-400">
                      {formatPYG(showApplyModal.saldo_disponible !== undefined ? showApplyModal.saldo_disponible : showApplyModal.monto)}
                    </span>
                  </div>
                </div>

                {/* Selector de Factura */}
                <div>
                  <label className="label-field font-bold">Seleccionar Factura a Amortizar *</label>
                  {(() => {
                    const supInvoices = invoices.filter(i => i.supplier_id === showApplyModal.supplier_id && Number(i.saldo_pendiente || 0) > 0)
                    if (supInvoices.length === 0) {
                      return (
                        <div className="p-4 rounded-xl bg-amber-50 dark:bg-amber-950/30 text-amber-800 dark:text-amber-300 border border-amber-200 text-xs">
                          Este proveedor no tiene facturas pendientes de pago en el sistema actualmente.
                        </div>
                      )
                    }
                    return (
                      <select
                        className="input-field"
                        value={applyForm.invoice_id}
                        onChange={e => {
                          const selectedInv = supInvoices.find(i => i.id === e.target.value)
                          const saldoNC = Number(showApplyModal.saldo_disponible !== undefined ? showApplyModal.saldo_disponible : showApplyModal.monto)
                          const initM = selectedInv ? Math.min(saldoNC, Number(selectedInv.saldo_pendiente || 0)) : saldoNC
                          setApplyForm({
                            ...applyForm,
                            invoice_id: e.target.value,
                            monto: String(initM),
                          })
                        }}
                        required
                      >
                        <option value="">Seleccione una factura...</option>
                        {supInvoices.map(i => (
                          <option key={i.id} value={i.id}>
                            Factura {i.numero_factura} (Vence: {i.fecha_vencimiento || "—"}) — Saldo: {formatPYG(i.saldo_pendiente || 0)}
                          </option>
                        ))}
                      </select>
                    )
                  })()}
                </div>

                {/* Monto a Aplicar */}
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="label-field font-bold">Monto a Aplicar (₲) *</label>
                    {applyForm.invoice_id && (() => {
                      const selectedInv = invoices.find(i => i.id === applyForm.invoice_id)
                      const saldoNC = Number(showApplyModal.saldo_disponible !== undefined ? showApplyModal.saldo_disponible : showApplyModal.monto)
                      const saldoInv = Number(selectedInv?.saldo_pendiente || 0)
                      const maxAplicable = Math.min(saldoNC, saldoInv)
                      return (
                        <button
                          type="button"
                          onClick={() => setApplyForm({ ...applyForm, monto: String(maxAplicable) })}
                          className="text-[10px] font-bold text-emerald-600 hover:underline"
                        >
                          Aplicar Máximo ({formatPYG(maxAplicable)})
                        </button>
                      )
                    })()}
                  </div>
                  <CurrencyInput
                    value={Number(applyForm.monto || 0)}
                    onChangeValue={num => setApplyForm({ ...applyForm, monto: String(num) })}
                    currency="PYG"
                    className="input-field font-mono text-sm font-bold text-emerald-600 dark:text-emerald-400"
                    placeholder="0"
                    required
                  />
                </div>

                {/* Observaciones */}
                <div>
                  <label className="label-field">Observaciones</label>
                  <input
                    className="input-field"
                    value={applyForm.observaciones}
                    onChange={e => setApplyForm({ ...applyForm, observaciones: e.target.value })}
                  />
                </div>
              </div>

              <div className="p-6 border-t border-gray-100 dark:border-gray-700 flex justify-end gap-3 bg-gray-50 dark:bg-slate-850">
                <button
                  type="button"
                  onClick={() => setShowApplyModal(null)}
                  className="btn-ghost text-xs"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={submittingApply || !applyForm.invoice_id || Number(applyForm.monto) <= 0}
                  className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-extrabold transition flex items-center gap-2 shadow-md shadow-emerald-600/30 disabled:opacity-50"
                >
                  {submittingApply ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
                  Confirmar Amortización
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* 📜 MODAL: HISTORIAL DE APLICACIONES DE LA NOTA DE CRÉDITO */}
      {showApplicationsModal && (
        <div className="modal-overlay" onClick={() => setShowApplicationsModal(null)}>
          <div className="modal-content max-w-lg" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b border-gray-100 dark:border-gray-700">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-lg font-black text-gray-900 dark:text-white">
                    Historial de Aplicaciones
                  </h3>
                  <p className="text-xs text-gray-500 mt-0.5">
                    NC N° {showApplicationsModal.numero} — {showApplicationsModal.supplier_nombre}
                  </p>
                </div>
                <button onClick={() => setShowApplicationsModal(null)} className="p-1 rounded-lg hover:bg-gray-100 text-gray-400">
                  <XCircle className="w-5 h-5" />
                </button>
              </div>
            </div>

            <div className="p-6 space-y-3 text-xs">
              {loadingApplications ? (
                <div className="flex justify-center py-8"><Loader2 className="w-6 h-6 animate-spin text-primary" /></div>
              ) : applicationsList.length === 0 ? (
                <div className="text-center py-8 text-gray-400">
                  Esta Nota de Crédito aún no ha sido aplicada a ninguna factura.
                </div>
              ) : (
                <div className="border rounded-xl overflow-hidden divide-y divide-gray-100 dark:divide-gray-700">
                  {applicationsList.map(app => (
                    <div key={app.id} className="p-3.5 flex items-center justify-between hover:bg-gray-50 dark:hover:bg-slate-800/50">
                      <div>
                        <div className="font-bold text-gray-900 dark:text-white">
                          Factura N° {app.numero_factura}
                        </div>
                        <div className="text-[10px] text-gray-400 mt-0.5">
                          {app.fecha ? new Date(app.fecha).toLocaleString("es-PY") : "—"}
                          {app.observaciones && ` · ${app.observaciones}`}
                        </div>
                      </div>
                      <div className="font-mono font-black text-emerald-600 dark:text-emerald-400 text-sm">
                        {formatPYG(app.monto_aplicado)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="p-4 border-t flex justify-end">
              <button onClick={() => setShowApplicationsModal(null)} className="btn-primary text-xs">
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 📋 MODAL KPI: LISTADO Y DETALLE DE NOTAS DE CRÉDITO */}
      {showNcKpiModal && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setShowNcKpiModal(false)}
        >
          <div
            className="bg-white dark:bg-slate-900 w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl border border-slate-200 dark:border-slate-700"
            onClick={e => e.stopPropagation()}
          >
            {/* Cabecera fija */}
            <div className="shrink-0 px-6 py-4 border-b border-slate-200 dark:border-slate-700/80 bg-gradient-to-r from-emerald-50/70 via-slate-50 to-white dark:from-slate-900 dark:via-slate-900 dark:to-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                {selectedNcDetail && (
                  <button
                    type="button"
                    onClick={() => setSelectedNcDetail(null)}
                    className="p-2 rounded-xl bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 transition"
                    title="Volver al listado"
                  >
                    <ArrowLeft className="w-4 h-4" />
                  </button>
                )}
                <div className="p-2.5 rounded-xl bg-emerald-600 text-white shadow-sm">
                  <ShieldCheck className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base sm:text-lg font-black text-slate-900 dark:text-white">
                    {selectedNcDetail
                      ? `Detalle NC N° ${selectedNcDetail.numero}`
                      : "Notas de Crédito de Proveedores"}
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    {selectedNcDetail
                      ? `${selectedNcDetail.supplier_nombre || "Proveedor Desconocido"}${selectedNcDetail.timbrado ? ` · Timbrado ${selectedNcDetail.timbrado}` : ""}`
                      : `${allCreditNotesWithReturns.length} comprobantes (NC + Devoluciones Legacy) · Total ${formatPYG(totalNotasCredito)} · Disponible ${formatPYG(totalSaldoDisponibleNC)}`}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 self-end sm:self-auto">
                <span className="px-2.5 py-1 rounded-lg bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300 text-xs font-mono font-bold whitespace-nowrap">
                  Disp: {formatPYG(totalSaldoDisponibleNC)}
                </span>
                <button
                  type="button"
                  onClick={() => setShowNcKpiModal(false)}
                  className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition"
                  aria-label="Cerrar modal"
                >
                  <XCircle className="w-5 h-5" />
                </button>
              </div>
            </div>

            {/* Cuerpo scrolleable */}
            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              {!selectedNcDetail ? (
                <>
                  {/* Chips rápidos por Tipo de NC */}
                  <div className="flex flex-wrap gap-2">
                    {[
                      { id: "todos", label: "Todas" },
                      { id: "devoluciones", label: "Devoluciones" },
                      { id: "acuerdos", label: "Acuerdos y Descuentos" },
                      { id: "promociones", label: "Acciones Promo" },
                      { id: "faltantes", label: "Faltantes Recepción" },
                      { id: "diferencias", label: "Dif. Precio / Fact." },
                      { id: "otros", label: "Otros" },
                    ]
                      .filter(t => t.id === "todos" || (ncKpiTypeSummary[t.id]?.count ?? 0) > 0)
                      .map(t => {
                        const info = ncKpiTypeSummary[t.id] || { count: 0, total: 0 }
                        const active = ncKpiFilterTipo === t.id
                        return (
                          <button
                            key={t.id}
                            type="button"
                            onClick={() => setNcKpiFilterTipo(t.id as any)}
                            className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition flex items-center gap-1.5 ${
                              active
                                ? "bg-emerald-600 text-white border-emerald-600 shadow-sm"
                                : "bg-slate-50 dark:bg-slate-800/70 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-emerald-400"
                            }`}
                          >
                            <span>{t.label}</span>
                            <span className={`px-1.5 py-0.5 rounded-md text-[10px] font-mono font-extrabold ${
                              active ? "bg-white/20 text-white" : "bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300"
                            }`}>
                              {info.count}
                            </span>
                            <span className={`text-[10px] font-mono ${active ? "text-emerald-100" : "text-slate-400"}`}>
                              · {formatPYG(info.total)}
                            </span>
                          </button>
                        )
                      })}
                  </div>

                  {/* Filtros rápidos */}
                  <div className="flex flex-col md:flex-row gap-3">
                    <div className="relative flex-1">
                      <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-400" />
                      <input
                        type="text"
                        placeholder="Buscar por N° NC, proveedor, factura origen, timbrado o motivo..."
                        value={ncKpiSearch}
                        onChange={e => setNcKpiSearch(e.target.value)}
                        className="input-field pl-9 text-xs"
                      />
                    </div>
                    <select
                      value={ncKpiFilterImpacto}
                      onChange={e => setNcKpiFilterImpacto(e.target.value)}
                      className="input-field md:w-52 text-xs font-semibold"
                    >
                      <option value="todos">Todo Impacto Contable</option>
                      <option value="otros_ingresos">Otros Ingresos</option>
                      <option value="recuperacion_merma">Recuperación de Merma</option>
                      <option value="devolucion_credito">Devolución / Crédito</option>
                    </select>
                    <select
                      value={ncKpiFilterSaldo}
                      onChange={e => setNcKpiFilterSaldo(e.target.value as any)}
                      className="input-field md:w-52 text-xs font-semibold"
                    >
                      <option value="todas">Todos los estados ({allCreditNotesWithReturns.length})</option>
                      <option value="pendientes">Con Saldo Disponible</option>
                      <option value="agotadas">Aplicadas / Sin Saldo</option>
                    </select>
                  </div>

                  {/* Listado */}
                  {ncKpiFilteredList.length === 0 ? (
                    <div className="text-center py-14 text-slate-400 text-sm space-y-2">
                      <FileText className="w-10 h-10 mx-auto text-slate-300 dark:text-slate-600" />
                      <p className="font-medium">No se encontraron Notas de Crédito con ese criterio.</p>
                    </div>
                  ) : (
                    <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
                      <div className="overflow-x-auto">
                        <table className="w-full text-left">
                          <thead>
                            <tr className="bg-slate-50 dark:bg-slate-800/80 text-[11px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider border-b border-slate-200 dark:border-slate-700">
                              <th className="p-3">Proveedor</th>
                              <th className="p-3">N° NC / Timbrado</th>
                              <th className="p-3">Factura Origen</th>
                              <th className="p-3">Emisión</th>
                              <th className="p-3">Tipo</th>
                              <th className="p-3">Motivo</th>
                              <th className="p-3 text-right">Monto</th>
                              <th className="p-3 text-right">Disponible</th>
                              <th className="p-3 text-right">Detalle</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-xs">
                            {ncKpiFilteredList.map(cn => {
                              const saldo = Number(cn.saldo_disponible !== undefined ? cn.saldo_disponible : cn.monto)
                              const tieneSaldo = saldo > 0
                              return (
                                <tr
                                  key={cn.id}
                                  onClick={() => handleSelectNcDetail(cn)}
                                  className="hover:bg-emerald-50/50 dark:hover:bg-slate-800/70 transition-colors cursor-pointer"
                                >
                                  <td className="p-3 font-bold text-slate-900 dark:text-white">
                                    {cn.supplier_nombre || "Proveedor Desconocido"}
                                  </td>
                                  <td className="p-3 font-mono">
                                    <div className="font-bold text-purple-700 dark:text-purple-300">{cn.numero}</div>
                                    {cn.timbrado && (
                                      <div className="text-[10px] text-slate-400">Timb: {cn.timbrado}</div>
                                    )}
                                  </td>
                                  <td className="p-3 font-mono text-slate-600 dark:text-slate-300">
                                    {cn.numero_factura_origen || "—"}
                                  </td>
                                  <td className="p-3 font-mono text-slate-500 whitespace-nowrap">
                                    {cn.fecha ? formatDate(cn.fecha) : "—"}
                                  </td>
                                  <td className="p-3 whitespace-nowrap">
                                    {(() => {
                                      const tipo = classifyCreditNoteType(cn)
                                      return (
                                        <span className={`inline-block text-[10px] font-bold px-2 py-0.5 rounded-full ${tipo.badgeClass}`}>
                                          {tipo.label}
                                        </span>
                                      )
                                    })()}
                                  </td>
                                  <td className="p-3 text-slate-700 dark:text-slate-300 max-w-[200px] truncate" title={cn.motivo || ""}>
                                    {cn.motivo || MOTIVOS_NC.find(m => m.id === cn.motivo_categoria)?.label || "—"}
                                  </td>
                                  <td className="p-3 text-right font-mono font-bold text-slate-800 dark:text-slate-200 whitespace-nowrap">
                                    {formatPYG(cn.monto)}
                                  </td>
                                  <td className="p-3 text-right whitespace-nowrap">
                                    <span className={`inline-block font-mono font-black px-2 py-0.5 rounded-full ${
                                      tieneSaldo
                                        ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                                        : "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400"
                                    }`}>
                                      {formatPYG(saldo)}
                                    </span>
                                  </td>
                                  <td className="p-3 text-right whitespace-nowrap">
                                    <button
                                      type="button"
                                      onClick={e => { e.stopPropagation(); handleSelectNcDetail(cn) }}
                                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-emerald-600 text-slate-700 hover:text-white dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-emerald-600 font-bold transition"
                                    >
                                      <Eye className="w-3.5 h-3.5" /> Ver
                                    </button>
                                  </td>
                                </tr>
                              )
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </>
              ) : (
                (() => {
                  const nc = selectedNcDetail
                  const montoOrig = Number(nc.monto || 0)
                  const saldoDisp = Number(nc.saldo_disponible !== undefined ? nc.saldo_disponible : nc.monto || 0)
                  const montoAplicado = Math.max(0, montoOrig - saldoDisp)
                  const esMerma = nc.impacto_contable === "recuperacion_merma"
                  const categoriaLabel = MOTIVOS_NC.find(m => m.id === nc.motivo_categoria)?.label || nc.motivo_categoria || "—"

                  return (
                    <div className="space-y-4">
                      {/* Tarjetas resumen del comprobante */}
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                        <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 block">Monto Original NC</span>
                          <span className="text-lg font-black font-mono text-slate-900 dark:text-white whitespace-nowrap">
                            {formatPYG(montoOrig)}
                          </span>
                        </div>
                        <div className="p-3.5 rounded-xl bg-indigo-50/60 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-900/60">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-indigo-500 block">Monto Aplicado</span>
                          <span className="text-lg font-black font-mono text-indigo-700 dark:text-indigo-300 whitespace-nowrap">
                            {formatPYG(montoAplicado)}
                          </span>
                        </div>
                        <div className="p-3.5 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900/60">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-600 dark:text-emerald-400 block">Saldo Disponible</span>
                          <span className="text-lg font-black font-mono text-emerald-700 dark:text-emerald-300 whitespace-nowrap">
                            {formatPYG(saldoDisp)}
                          </span>
                        </div>
                      </div>

                      {/* Ficha técnica de la NC */}
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 p-4 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900/60 text-xs">
                        <div>
                          <span className="text-slate-400 block text-[10px] uppercase font-bold">Proveedor</span>
                          <span className="font-bold text-slate-900 dark:text-white">{nc.supplier_nombre || "—"}</span>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[10px] uppercase font-bold">N° Nota de Crédito / Timbrado</span>
                          <span className="font-mono font-bold text-purple-700 dark:text-purple-300">
                            {nc.numero} {nc.timbrado ? `· Timb. ${nc.timbrado}` : ""}
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[10px] uppercase font-bold">Factura Origen Vinculada</span>
                          <span className="font-mono font-semibold text-slate-800 dark:text-slate-200">{nc.numero_factura_origen || "Sin factura origen especificada"}</span>
                        </div>
                        <div className="flex gap-6">
                          <div>
                            <span className="text-slate-400 block text-[10px] uppercase font-bold">Fecha Emisión</span>
                            <span className="font-mono text-slate-800 dark:text-slate-200">{nc.fecha ? formatDate(nc.fecha) : "—"}</span>
                          </div>
                          <div>
                            <span className="text-slate-400 block text-[10px] uppercase font-bold">Fecha Recepción</span>
                            <span className="font-mono text-indigo-600 dark:text-indigo-400 font-semibold">
                              {nc.fecha_recepcion ? formatDate(nc.fecha_recepcion) : (nc.fecha ? formatDate(nc.fecha) : "—")}
                            </span>
                          </div>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[10px] uppercase font-bold">Categoría & Impacto Contable</span>
                          <div className="flex items-center gap-2 mt-1 flex-wrap">
                            <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                              esMerma
                                ? "bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300"
                                : "bg-blue-100 text-blue-800 dark:bg-blue-950/70 dark:text-blue-300"
                            }`}>
                              {esMerma ? "Recuperación de Merma" : "Otros Ingresos"}
                            </span>
                            <span className="text-slate-600 dark:text-slate-300">{categoriaLabel}</span>
                          </div>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[10px] uppercase font-bold">Comprobante Adjunto</span>
                          {nc.archivo_adjunto_path ? (
                            <a
                              href={nc.archivo_adjunto_path}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1.5 text-indigo-600 dark:text-indigo-400 hover:underline font-bold mt-1"
                            >
                              <Paperclip className="w-3.5 h-3.5" /> Ver comprobante adjunto <ExternalLink className="w-3 h-3" />
                            </a>
                          ) : (
                            <span className="text-slate-400 mt-1 inline-block">Sin archivo adjunto</span>
                          )}
                        </div>
                        <div className="md:col-span-2">
                          <span className="text-slate-400 block text-[10px] uppercase font-bold">Motivo / Descripción</span>
                          <p className="text-slate-800 dark:text-slate-200 mt-0.5">{nc.motivo || "—"}</p>
                          {nc.observaciones && (
                            <p className="text-slate-500 dark:text-slate-400 mt-1 italic">Obs: {nc.observaciones}</p>
                          )}
                        </div>
                      </div>

                      {/* Historial de aplicaciones de esta NC */}
                      <div className="space-y-2">
                        <div className="flex items-center justify-between">
                          <h4 className="text-xs font-extrabold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                            Imputaciones / Aplicaciones a Facturas
                          </h4>
                          {saldoDisp > 0 && (
                            <button
                              type="button"
                              onClick={() => {
                                setShowNcKpiModal(false)
                                handleOpenApplyModal(nc)
                              }}
                              className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold transition shadow-sm"
                            >
                              Aplicar saldo a factura
                            </button>
                          )}
                        </div>

                        {nc._source === "supplier_return" ? (
                          <div className="p-4 rounded-xl border border-rose-200 dark:border-rose-900/50 bg-rose-50/50 dark:bg-rose-950/20 text-xs text-rose-800 dark:text-rose-200">
                            Registro proveniente de <strong>Devoluciones a Proveedor (Sistema Legacy Nemuha)</strong>. Fue acreditado en la cuenta corriente del proveedor en el sistema anterior (sin saldo pendiente en la billetera actual).
                          </div>
                        ) : loadingNcDetailApps ? (
                          <div className="flex justify-center py-6">
                            <Loader2 className="w-5 h-5 animate-spin text-emerald-500" />
                          </div>
                        ) : ncDetailApplications.length === 0 ? (
                          <div className="p-4 rounded-xl border border-dashed border-slate-200 dark:border-slate-700 text-center text-xs text-slate-400">
                            Esta Nota de Crédito aún no tiene aplicaciones registradas a facturas.
                          </div>
                        ) : (
                          <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden divide-y divide-slate-100 dark:divide-slate-800">
                            {ncDetailApplications.map(app => (
                              <div key={app.id} className="p-3 flex items-center justify-between text-xs hover:bg-slate-50 dark:hover:bg-slate-800/50">
                                <div>
                                  <div className="font-bold text-slate-900 dark:text-white">
                                    Factura N° {app.numero_factura}
                                  </div>
                                  <div className="text-[11px] text-slate-400 mt-0.5">
                                    {app.fecha ? formatDate(app.fecha) : "—"}
                                    {app.observaciones ? ` · ${app.observaciones}` : ""}
                                  </div>
                                </div>
                                <div className="font-mono font-black text-emerald-600 dark:text-emerald-400 whitespace-nowrap">
                                  {formatPYG(app.monto_aplicado)}
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  )
                })()
              )}
            </div>

            {/* Pie fijo */}
            <div className="shrink-0 px-6 py-3.5 border-t border-slate-200 dark:border-slate-700/80 bg-slate-50 dark:bg-slate-900 flex flex-wrap items-center justify-between gap-3">
              <div className="text-xs text-slate-500 dark:text-slate-400">
                {selectedNcDetail ? (
                  <button
                    type="button"
                    onClick={() => setSelectedNcDetail(null)}
                    className="inline-flex items-center gap-1.5 font-bold text-slate-700 dark:text-slate-200 hover:text-emerald-600 dark:hover:text-emerald-400 transition"
                  >
                    <ArrowLeft className="w-3.5 h-3.5" /> Volver al listado ({ncKpiFilteredList.length})
                  </button>
                ) : (
                  <span>
                    Mostrando <strong className="text-slate-800 dark:text-slate-200">{ncKpiFilteredList.length}</strong> de {allCreditNotesWithReturns.length} comprobantes · Subtotal:{" "}
                    <strong className="font-mono text-slate-800 dark:text-slate-200">
                      {formatPYG(ncKpiFilteredList.reduce((s, c) => s + Number(c.monto || 0), 0))}
                    </strong>
                  </span>
                )}
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setShowNcKpiModal(false)
                    setNcFilterSaldo("todas")
                    setTab("credit_notes")
                  }}
                  className="px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200 transition"
                >
                  Ir a pestaña Notas de Crédito
                </button>
                <button
                  type="button"
                  onClick={() => setShowNcKpiModal(false)}
                  className="btn-primary text-xs"
                >
                  Cerrar
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 💰 MODAL KPI: DEUDA TOTAL COMPUESTA (FACTURAS PENDIENTES + CHEQUES DIFERIDOS EN TRÁNSITO) */}
      {showDeudaCompuestaModal && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setShowDeudaCompuestaModal(false)}
        >
          <div
            className="bg-white dark:bg-slate-900 w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl border border-slate-200 dark:border-slate-700"
            onClick={e => e.stopPropagation()}
          >
            {/* Cabecera fija */}
            <div className="shrink-0 px-6 py-4 border-b border-slate-200 dark:border-slate-700/80 bg-gradient-to-r from-amber-50/70 via-slate-50 to-white dark:from-slate-900 dark:via-slate-900 dark:to-slate-800 flex items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="p-2.5 rounded-xl bg-amber-500 text-white shadow-sm">
                  <DollarSign className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base sm:text-lg font-black text-slate-900 dark:text-white">
                    Composición de Deuda Total
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Consolidado de Facturas Pendientes + Cheques Diferidos en Tránsito (no compensados)
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowDeudaCompuestaModal(false)}
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition"
                aria-label="Cerrar modal"
              >
                <XCircle className="w-5 h-5" />
              </button>
            </div>

            {/* Cuerpo scrolleable */}
            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              {/* Tarjetas de desglose */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                <div className="p-3.5 rounded-xl bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900/60">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-amber-600 dark:text-amber-400 block">
                    Deuda Total Compuesta
                  </span>
                  <span className="text-xl font-black font-mono text-amber-700 dark:text-amber-300 whitespace-nowrap">
                    {formatPYG(deudaTotalCompuesta)}
                  </span>
                  <span className="text-[11px] text-slate-500 dark:text-slate-400 block mt-0.5">
                    {cantFacturasPendientes} fact. + {chequesDiferidosTransito.length} cheques
                  </span>
                </div>

                <button
                  type="button"
                  onClick={() => setDeudaCompuestaTab("facturas")}
                  className={`text-left p-3.5 rounded-xl border transition cursor-pointer ${
                    deudaCompuestaTab === "facturas"
                      ? "bg-indigo-50 dark:bg-indigo-950/40 border-indigo-400 dark:border-indigo-600 ring-1 ring-indigo-400/40"
                      : "bg-slate-50 dark:bg-slate-800/70 border-slate-200 dark:border-slate-700 hover:border-indigo-300"
                  }`}
                >
                  <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 block">
                    Facturas Pendientes (AP)
                  </span>
                  <span className="text-xl font-black font-mono text-slate-900 dark:text-white whitespace-nowrap">
                    {formatPYG(totalDeudaAP)}
                  </span>
                  <span className="text-[11px] text-indigo-600 dark:text-indigo-400 font-bold block mt-0.5">
                    {cantFacturasPendientes} facturas por pagar →
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => setDeudaCompuestaTab("cheques")}
                  className={`text-left p-3.5 rounded-xl border transition cursor-pointer ${
                    deudaCompuestaTab === "cheques"
                      ? "bg-violet-50 dark:bg-violet-950/40 border-violet-400 dark:border-violet-600 ring-1 ring-violet-400/40"
                      : "bg-slate-50 dark:bg-slate-800/70 border-slate-200 dark:border-slate-700 hover:border-violet-300"
                  }`}
                >
                  <span className="text-[10px] font-bold uppercase tracking-wider text-violet-600 dark:text-violet-400 block">
                    Cheques Dif. Proveedores
                  </span>
                  <span className="text-xl font-black font-mono text-violet-700 dark:text-violet-300 whitespace-nowrap">
                    {formatPYG(totalChequesDiferidosComerciales)}
                  </span>
                  <span className="text-[11px] text-violet-600 dark:text-violet-400 font-bold block mt-0.5">
                    {chequesDiferidosComerciales.length} cheques comerciales →
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => setDeudaCompuestaTab("financiera")}
                  className={`text-left p-3.5 rounded-xl border transition cursor-pointer ${
                    deudaCompuestaTab === "financiera"
                      ? "bg-purple-50 dark:bg-purple-950/40 border-purple-400 dark:border-purple-600 ring-1 ring-purple-400/40"
                      : "bg-slate-50 dark:bg-slate-800/70 border-slate-200 dark:border-slate-700 hover:border-purple-300"
                  }`}
                >
                  <span className="text-[10px] font-bold uppercase tracking-wider text-purple-600 dark:text-purple-400 block">
                    Deuda Financiera (Desc.)
                  </span>
                  <span className="text-xl font-black font-mono text-purple-700 dark:text-purple-300 whitespace-nowrap">
                    {formatPYG(totalChequesDiferidosFinancieros)}
                  </span>
                  <span className="text-[11px] text-purple-600 dark:text-purple-400 font-bold block mt-0.5">
                    {chequesDiferidosFinancieros.length} cheques financieros →
                  </span>
                </button>
              </div>

              {/* Buscador */}
              <div className="relative">
                <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-400" />
                <input
                  type="text"
                  placeholder={
                    deudaCompuestaTab === "facturas"
                      ? "Buscar por proveedor o N° de factura..."
                      : "Buscar por beneficiario, N° cheque, banco o estado..."
                  }
                  value={deudaCompuestaSearch}
                  onChange={e => setDeudaCompuestaSearch(e.target.value)}
                  className="input-field pl-9 text-xs"
                />
              </div>

              {/* Tabla según tab */}
              {deudaCompuestaTab === "cheques" || deudaCompuestaTab === "financiera" ? (
                (() => {
                  const q = deudaCompuestaSearch.trim().toLowerCase()
                  const sourceList = deudaCompuestaTab === "financiera" ? chequesDiferidosFinancieros : chequesDiferidosComerciales
                  const list = sourceList.filter(c =>
                    !q ||
                    c.beneficiario?.toLowerCase().includes(q) ||
                    c.numero_cheque?.toLowerCase().includes(q) ||
                    c.numero?.toLowerCase().includes(q) ||
                    c.banco_emisor?.toLowerCase().includes(q) ||
                    c.banco?.toLowerCase().includes(q) ||
                    c.estado?.toLowerCase().includes(q)
                  )
                  return list.length === 0 ? (
                    <div className="text-center py-12 text-slate-400 text-xs">
                      No hay cheques diferidos en tránsito con ese criterio.
                    </div>
                  ) : (
                    <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
                      <div className="overflow-x-auto">
                        <table className="w-full text-left">
                          <thead>
                            <tr className="bg-slate-50 dark:bg-slate-800/80 text-[11px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider border-b border-slate-200 dark:border-slate-700">
                              <th className="p-3">Beneficiario / Proveedor</th>
                              <th className="p-3">N° Cheque</th>
                              <th className="p-3">Banco</th>
                              <th className="p-3">Emisión</th>
                              <th className="p-3">Fecha Pago</th>
                              <th className="p-3">Estado</th>
                              <th className="p-3 text-right">Monto</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-xs">
                            {list.map(ch => (
                              <tr key={ch.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/60">
                                <td className="p-3 font-bold text-slate-900 dark:text-white">{ch.beneficiario || "—"}</td>
                                <td className="p-3 font-mono font-bold text-violet-700 dark:text-violet-300">{ch.numero_cheque || "—"}</td>
                                <td className="p-3 text-slate-600 dark:text-slate-300">{ch.banco || "—"}</td>
                                <td className="p-3 font-mono text-slate-500 whitespace-nowrap">{ch.fecha_emision ? formatDate(ch.fecha_emision) : "—"}</td>
                                <td className="p-3 font-mono font-semibold text-amber-600 dark:text-amber-400 whitespace-nowrap">{ch.fecha_pago ? formatDate(ch.fecha_pago) : "—"}</td>
                                <td className="p-3 whitespace-nowrap">
                                  <span className="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-300">
                                    {ch.estado || "pendiente"}
                                  </span>
                                </td>
                                <td className="p-3 text-right font-mono font-black text-slate-900 dark:text-white whitespace-nowrap">{formatPYG(ch.monto)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )
                })()
              ) : (
                (() => {
                  const q = deudaCompuestaSearch.trim().toLowerCase()
                  const list = facturasPendientesLista.filter(inv =>
                    !q ||
                    inv.supplier_nombre?.toLowerCase().includes(q) ||
                    inv.numero_factura?.toLowerCase().includes(q)
                  )
                  return list.length === 0 ? (
                    <div className="text-center py-12 text-slate-400 text-xs">
                      No hay facturas pendientes con ese criterio.
                    </div>
                  ) : (
                    <div className="border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
                      <div className="overflow-x-auto">
                        <table className="w-full text-left">
                          <thead>
                            <tr className="bg-slate-50 dark:bg-slate-800/80 text-[11px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider border-b border-slate-200 dark:border-slate-700">
                              <th className="p-3">Proveedor</th>
                              <th className="p-3">N° Factura</th>
                              <th className="p-3">Emisión</th>
                              <th className="p-3">Vencimiento</th>
                              <th className="p-3 text-right">Total</th>
                              <th className="p-3 text-right">Saldo Pendiente</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-xs">
                            {list.map(inv => (
                              <tr key={inv.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/60">
                                <td className="p-3 font-bold text-slate-900 dark:text-white">{inv.supplier_nombre || "—"}</td>
                                <td className="p-3 font-mono font-bold text-indigo-700 dark:text-indigo-300">{inv.numero_factura || "—"}</td>
                                <td className="p-3 font-mono text-slate-500 whitespace-nowrap">{inv.fecha_emision ? formatDate(inv.fecha_emision) : "—"}</td>
                                <td className="p-3 font-mono text-amber-600 dark:text-amber-400 whitespace-nowrap">{inv.fecha_vencimiento ? formatDate(inv.fecha_vencimiento) : "—"}</td>
                                <td className="p-3 text-right font-mono text-slate-500 whitespace-nowrap">{formatPYG(inv.total)}</td>
                                <td className="p-3 text-right font-mono font-black text-slate-900 dark:text-white whitespace-nowrap">{formatPYG(inv.saldo_pendiente ?? inv.total)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )
                })()
              )}
            </div>

            {/* Pie fijo */}
            <div className="shrink-0 px-6 py-3.5 border-t border-slate-200 dark:border-slate-700/80 bg-slate-50 dark:bg-slate-900 flex flex-wrap items-center justify-between gap-3">
              <div className="text-xs text-slate-500 dark:text-slate-400">
                Facturas: <strong className="font-mono text-slate-800 dark:text-slate-200">{formatPYG(totalDeudaAP)}</strong> · Cheques Dif.:{" "}
                <strong className="font-mono text-violet-700 dark:text-violet-300">{formatPYG(totalChequesDiferidosTransito)}</strong>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setShowDeudaCompuestaModal(false)
                    setTab("ap")
                  }}
                  className="px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200 transition"
                >
                  Ir a Cuentas por Pagar
                </button>
                <button
                  type="button"
                  onClick={() => setShowDeudaCompuestaModal(false)}
                  className="btn-primary text-xs"
                >
                  Cerrar
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 🤝 MODAL: ACUERDOS DE PAGO CON EL PROVEEDOR */}
      {editingAgreementsSupplier && (
        <div className="modal-overlay" onClick={() => setEditingAgreementsSupplier(null)}>
          <div className="modal-content max-w-xl" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b border-gray-100 dark:border-gray-700 bg-gradient-to-r from-indigo-50/50 to-slate-50/50 dark:from-slate-800 dark:to-slate-800/80">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="p-2.5 rounded-xl bg-indigo-600 text-white shadow-md">
                    <Handshake className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-lg font-black text-gray-900 dark:text-white">
                      Acuerdos Comerciales de Pago
                    </h3>
                    <p className="text-xs text-gray-500 dark:text-gray-400">
                      {editingAgreementsSupplier.supplier_nombre} {editingAgreementsSupplier.ruc ? `· RUC: ${editingAgreementsSupplier.ruc}` : ""}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setEditingAgreementsSupplier(null)}
                  className="p-1 rounded-lg hover:bg-gray-100 dark:hover:bg-slate-700 text-gray-400 hover:text-gray-600"
                >
                  <XCircle className="w-5 h-5" />
                </button>
              </div>
            </div>

            <div className="p-6 space-y-4 text-xs">
              {/* Tipo de Acuerdo Base */}
              <div>
                <label className="label-field font-bold">Tipo de Acuerdo Comercial *</label>
                <select
                  className="input-field text-xs font-semibold"
                  value={agreementsForm.acuerdo_pago_tipo}
                  onChange={e => setAgreementsForm({ ...agreementsForm, acuerdo_pago_tipo: e.target.value })}
                >
                  {TIPOS_ACUERDO_PAGO.map(t => (
                    <option key={t.id} value={t.id}>{t.label}</option>
                  ))}
                </select>
              </div>

              {/* Plazos de Crédito: Factura y Cheque */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {/* Plazo Crédito contra Factura */}
                <div className="p-3.5 rounded-xl bg-gray-50 dark:bg-slate-800/70 border border-gray-200 dark:border-gray-700 space-y-2">
                  <div className="flex items-center justify-between">
                    <label className="text-[11px] font-bold text-gray-700 dark:text-gray-200 uppercase tracking-wider block">
                      Crédito contra Factura (Días)
                    </label>
                  </div>
                  <input
                    type="number"
                    min="0"
                    step="1"
                    className="input-field text-sm font-bold font-mono"
                    value={agreementsForm.plazo_credito_factura_dias}
                    onChange={e => setAgreementsForm({ ...agreementsForm, plazo_credito_factura_dias: Math.max(0, parseInt(e.target.value) || 0) })}
                  />
                  <div className="flex flex-wrap gap-1 pt-1">
                    {[0, 15, 30, 45, 60, 90].map(d => (
                      <button
                        key={d}
                        type="button"
                        onClick={() => setAgreementsForm({ ...agreementsForm, plazo_credito_factura_dias: d })}
                        className={`px-2 py-0.5 rounded text-[10px] font-semibold transition ${
                          agreementsForm.plazo_credito_factura_dias === d
                            ? "bg-indigo-600 text-white"
                            : "bg-white dark:bg-slate-700 text-gray-700 dark:text-gray-300 border border-gray-200 dark:border-gray-600 hover:bg-gray-100"
                        }`}
                      >
                        {d === 0 ? "Contado" : `${d}d`}
                      </button>
                    ))}
                  </div>
                  <span className="text-[10px] text-gray-400 block">
                    Días pactados desde la emisión o recepción de la factura fiscal.
                  </span>
                </div>

                {/* Plazo Crédito contra Cheque Diferido */}
                <div className="p-3.5 rounded-xl bg-gray-50 dark:bg-slate-800/70 border border-gray-200 dark:border-gray-700 space-y-2">
                  <div className="flex items-center justify-between">
                    <label className="text-[11px] font-bold text-gray-700 dark:text-gray-200 uppercase tracking-wider block">
                      Crédito contra Cheque (Días)
                    </label>
                  </div>
                  <input
                    type="number"
                    min="0"
                    step="1"
                    className="input-field text-sm font-bold font-mono text-blue-600 dark:text-blue-400"
                    value={agreementsForm.plazo_credito_cheque_dias}
                    onChange={e => setAgreementsForm({ ...agreementsForm, plazo_credito_cheque_dias: Math.max(0, parseInt(e.target.value) || 0) })}
                  />
                  <div className="flex flex-wrap gap-1 pt-1">
                    {[0, 15, 30, 45, 60, 90, 120].map(d => (
                      <button
                        key={d}
                        type="button"
                        onClick={() => setAgreementsForm({ ...agreementsForm, plazo_credito_cheque_dias: d })}
                        className={`px-2 py-0.5 rounded text-[10px] font-semibold transition ${
                          agreementsForm.plazo_credito_cheque_dias === d
                            ? "bg-blue-600 text-white"
                            : "bg-white dark:bg-slate-700 text-gray-700 dark:text-gray-300 border border-gray-200 dark:border-gray-600 hover:bg-gray-100"
                        }`}
                      >
                        {d === 0 ? "Sin chq" : `${d}d`}
                      </button>
                    ))}
                  </div>
                  <span className="text-[10px] text-gray-400 block">
                    Diferimiento pactado de la fecha de cobro de cheques emitidos.
                  </span>
                </div>
              </div>

              {/* Formas de Pago Acordadas */}
              <div>
                <label className="label-field font-bold block mb-1.5">
                  Formas de Pago Acordadas
                </label>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                  {FORMAS_PAGO_ACORDADAS_OPCIONES.map(opt => {
                    const isSelected = agreementsForm.formas_pago_acordadas.includes(opt.id)
                    const toggle = () => {
                      const current = new Set(agreementsForm.formas_pago_acordadas)
                      if (current.has(opt.id)) current.delete(opt.id)
                      else current.add(opt.id)
                      setAgreementsForm({ ...agreementsForm, formas_pago_acordadas: Array.from(current) })
                    }
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={toggle}
                        className={`p-2.5 rounded-xl border text-left flex items-center gap-2 transition ${
                          isSelected
                            ? "bg-indigo-50/80 dark:bg-indigo-950/50 border-indigo-500 text-indigo-900 dark:text-indigo-200 shadow-sm"
                            : "bg-white dark:bg-slate-800/80 border-gray-200 dark:border-gray-700 text-gray-600 dark:text-gray-300 hover:border-gray-300"
                        }`}
                      >
                        <span className="text-base">{opt.icon}</span>
                        <div className="min-w-0 flex-1">
                          <span className="font-bold text-[11px] block truncate">{opt.label}</span>
                          <span className="text-[10px] text-gray-400 block">
                            {isSelected ? "Acordado" : "No pactado"}
                          </span>
                        </div>
                        {isSelected && <Check className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400 shrink-0" />}
                      </button>
                    )
                  })}
                </div>
              </div>

              {/* Notas y Observaciones */}
              <div>
                <label className="label-field font-bold">Observaciones o Reglas Particulares</label>
                <textarea
                  rows={2}
                  className="input-field text-xs"
                  placeholder="Ej: Entrega los martes, pago solo los jueves; cheques diferidos a 30 y 60 días..."
                  value={agreementsForm.acuerdo_pago_notas}
                  onChange={e => setAgreementsForm({ ...agreementsForm, acuerdo_pago_notas: e.target.value })}
                />
              </div>
            </div>

            <div className="p-4 border-t border-gray-100 dark:border-gray-700 flex justify-end gap-3 bg-gray-50 dark:bg-slate-850">
              <button
                type="button"
                onClick={() => setEditingAgreementsSupplier(null)}
                className="btn-ghost text-xs"
                disabled={savingAgreements}
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleSaveAgreements}
                disabled={savingAgreements}
                className="btn-primary text-xs py-2 px-4 flex items-center gap-1.5 bg-indigo-600 hover:bg-indigo-500 text-white font-extrabold shadow-md disabled:opacity-50"
              >
                {savingAgreements ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
                <span>Guardar Acuerdos</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 🧾 MODAL: CHEQUES DIFERIDOS EMITIDOS EN TRÁNSITO */}
      {viewingChequesSupplier && (
        <div className="modal-overlay" onClick={() => setViewingChequesSupplier(null)}>
          <div className="modal-content max-w-2xl" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b border-gray-100 dark:border-gray-700 bg-gradient-to-r from-blue-50/50 to-indigo-50/50 dark:from-slate-800 dark:to-slate-800/80">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="p-2.5 rounded-xl bg-blue-600 text-white shadow-md">
                    <Banknote className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-lg font-black text-gray-900 dark:text-white">
                      Cheques Diferidos en Tránsito
                    </h3>
                    <p className="text-xs text-gray-500 dark:text-gray-400">
                      Proveedor: <strong className="text-gray-900 dark:text-white">{viewingChequesSupplier.supplier_nombre}</strong> {viewingChequesSupplier.ruc ? `(RUC: ${viewingChequesSupplier.ruc})` : ""}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setViewingChequesSupplier(null)}
                  className="p-1 rounded-lg hover:bg-gray-100 dark:hover:bg-slate-700 text-gray-400 hover:text-gray-600"
                >
                  <XCircle className="w-5 h-5" />
                </button>
              </div>
            </div>

            <div className="p-6 space-y-4 text-xs">
              {/* Banner informativo de composición de deuda */}
              <div className="p-3.5 rounded-xl bg-blue-50/80 dark:bg-blue-950/30 border border-blue-200 dark:border-blue-900/50 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="space-y-0.5">
                  <span className="text-[10px] font-bold text-blue-800 dark:text-blue-300 uppercase tracking-wider block">
                    Impacto en Deuda Total Compuesta
                  </span>
                  <p className="text-gray-600 dark:text-gray-300 text-[11px]">
                    Estos cheques diferidos ya fueron entregados/emitidos para cancelar facturas, pero aún están en tránsito bancario pendiente de cobro.
                  </p>
                </div>
                <div className="sm:text-right shrink-0">
                  <span className="text-[10px] text-gray-500 block">Total en Tránsito</span>
                  <span className="text-base font-black font-mono text-blue-700 dark:text-blue-300">
                    {formatPYG(viewingChequesSupplier.montoChequesDiferidos)}
                  </span>
                </div>
              </div>

              {/* Listado de Cheques */}
              {(!viewingChequesSupplier.chequesDiferidos || viewingChequesSupplier.chequesDiferidos.length === 0) ? (
                <div className="p-8 text-center text-gray-400">
                  No hay cheques diferidos pendientes de compensación para este proveedor.
                </div>
              ) : (
                <div className="border border-gray-200 dark:border-gray-700 rounded-xl overflow-hidden">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="bg-gray-50 dark:bg-slate-800 text-[10px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-200 dark:border-gray-700">
                        <th className="p-3">N° Cheque</th>
                        <th className="p-3">Banco / Cuenta</th>
                        <th className="p-3">Emisión</th>
                        <th className="p-3">Fecha Cobro (Vto)</th>
                        <th className="p-3 text-center">Estado</th>
                        <th className="p-3 text-right">Monto (₲)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100 dark:divide-gray-800">
                      {viewingChequesSupplier.chequesDiferidos.map((ch: any) => {
                        const vtoDate = ch.fecha_pago || ch.fecha_emision
                        const diffText = getDaysDiffText(vtoDate)
                        const today = getTodayAsuncion()
                        const isVencido = vtoDate && String(vtoDate).slice(0, 10) < today

                        return (
                          <tr key={ch.id} className="hover:bg-gray-50 dark:hover:bg-slate-800/40">
                            <td className="p-3 font-mono font-bold text-gray-900 dark:text-white whitespace-nowrap">
                              CHQ #{ch.numero}
                            </td>
                            <td className="p-3 whitespace-nowrap text-gray-700 dark:text-gray-300">
                              <span className="font-semibold">{ch.banco || "Cheque Banco"}</span>
                              {ch.cuenta_bancaria && (
                                <span className="block text-[10px] text-gray-400 font-mono">
                                  Cta: {ch.cuenta_bancaria}
                                </span>
                              )}
                            </td>
                            <td className="p-3 font-mono text-gray-500 whitespace-nowrap">
                              {ch.fecha_emision ? formatDate(ch.fecha_emision) : "—"}
                            </td>
                            <td className="p-3 whitespace-nowrap">
                              <div className="flex items-center gap-1.5 font-mono">
                                <span className={isVencido ? "text-red-600 dark:text-red-400 font-bold" : "text-blue-700 dark:text-blue-300 font-bold"}>
                                  {vtoDate ? formatDate(vtoDate) : "—"}
                                </span>
                                {diffText && (
                                  <span className={`text-[10px] px-1.5 py-0.5 rounded font-bold ${
                                    isVencido
                                      ? "bg-red-100 text-red-700 dark:bg-red-950/60 dark:text-red-400"
                                      : "bg-blue-100 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300"
                                  }`}>
                                    {diffText}
                                  </span>
                                )}
                              </div>
                            </td>
                            <td className="p-3 text-center whitespace-nowrap">
                              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300 border border-blue-200">
                                {ch.estado === "entregado" ? "Entregado" : "En Tránsito"}
                              </span>
                            </td>
                            <td className="p-3 text-right font-mono font-bold text-sm text-gray-900 dark:text-white whitespace-nowrap">
                              {formatPYG(ch.monto)}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="p-4 border-t border-gray-100 dark:border-gray-700 flex items-center justify-between bg-gray-50 dark:bg-slate-850">
              <span className="text-xs text-gray-500 font-mono">
                {viewingChequesSupplier.chequesDiferidos?.length || 0} cheque(s) en curso
              </span>
              <button
                type="button"
                onClick={() => setViewingChequesSupplier(null)}
                className="btn-primary text-xs py-2 px-4"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}

      {selected360SupplierId && (
        <Supplier360Modal
          supplierId={selected360SupplierId}
          supplierNombre={selected360SupplierNombre || undefined}
          onClose={() => {
            setSelected360SupplierId(null)
            setSelected360SupplierNombre(null)
          }}
        />
      )}

      {/* ── MODAL: CARGAR NOTA DE CRÉDITO RECIBIDA DEL PROVEEDOR (RESOLVER SNC) ── */}
      {showResolveNcModal && selectedNcRequestForResolve && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/70 backdrop-blur-sm animate-fade-in" onClick={() => !resolvingNc && setShowResolveNcModal(false)}>
          <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl max-w-lg w-full max-h-[90vh] flex flex-col border border-gray-200 dark:border-slate-800 overflow-hidden" onClick={e => e.stopPropagation()}>
            <div className="p-5 border-b border-gray-100 dark:border-slate-800 flex items-center justify-between bg-gray-50/70 dark:bg-slate-850 shrink-0">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-emerald-100 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400">
                  <FileCheck className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-bold text-base text-gray-900 dark:text-white">
                    Registrar Nota de Crédito Recibida
                  </h3>
                  <p className="text-xs text-gray-500 font-mono">
                    {selectedNcRequestForResolve.numero_solicitud} · {currentSelectedSupplier?.supplier_nombre}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => !resolvingNc && setShowResolveNcModal(false)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-slate-800 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleSaveResolveNc} className="flex flex-col flex-1 overflow-hidden">
              <div className="p-5 space-y-4 overflow-y-auto flex-1">
              {(() => {
                const linkedInv = invoices.find((i: any) => String(i.id) === String(selectedNcRequestForResolve.invoice_id))
                const sncFecha = selectedNcRequestForResolve.created_at ? formatDate(selectedNcRequestForResolve.created_at) : (selectedNcRequestForResolve.fecha ? formatDate(selectedNcRequestForResolve.fecha) : "—")
                return (
                  <div className="p-4 bg-amber-50/80 dark:bg-amber-950/40 border border-amber-300 dark:border-amber-800/60 rounded-xl space-y-2 text-xs">
                    <div className="flex items-center justify-between pb-2 border-b border-amber-200/60 dark:border-amber-900/50">
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-bold text-amber-900 dark:text-amber-200 text-sm">
                          {selectedNcRequestForResolve.numero_solicitud || "SNC"}
                        </span>
                        <span className="text-[10px] uppercase font-bold px-2 py-0.5 rounded-full bg-amber-200/70 dark:bg-amber-900/60 text-amber-800 dark:text-amber-300">
                          {selectedNcRequestForResolve.estado?.replace("_", " ") || "PENDIENTE"}
                        </span>
                      </div>
                      <span className="text-[11px] font-mono text-gray-500 dark:text-gray-400">
                        Fecha: <strong>{sncFecha}</strong>
                      </span>
                    </div>

                    {/* Factura Atada */}
                    <div className="bg-white/80 dark:bg-slate-900/80 p-2.5 rounded-lg border border-amber-200/60 dark:border-amber-900/40 space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="text-gray-500 font-medium flex items-center gap-1.5">
                          <Receipt className="w-3.5 h-3.5 text-indigo-500" /> Factura Atada:
                        </span>
                        <span className="font-mono font-bold text-gray-900 dark:text-white">
                          {linkedInv?.numero_factura || (selectedNcRequestForResolve.invoice_id ? `ID #${String(selectedNcRequestForResolve.invoice_id).slice(0, 8)}` : "S/F vinculada")}
                        </span>
                      </div>
                      {linkedInv && (
                        <div className="flex items-center justify-between text-[11px] text-gray-500 font-mono pt-1 border-t border-gray-100 dark:border-slate-800">
                          <span>Emisión: {linkedInv.fecha_emision ? formatDate(linkedInv.fecha_emision) : "—"} · Timbrado: {linkedInv.timbrado || "—"}</span>
                          <span>Total: <strong>{formatPYG(Number(linkedInv.total || 0))}</strong></span>
                        </div>
                      )}
                    </div>

                    {/* Motivo y Observaciones */}
                    <div className="space-y-1 pt-1">
                      <div className="flex items-center justify-between">
                        <span className="text-gray-600 dark:text-gray-400">Motivo de la Discrepancia:</span>
                        <span className="font-semibold text-amber-800 dark:text-amber-300">{selectedNcRequestForResolve.tipo_motivo || "Rechazo en muelle"}</span>
                      </div>
                      {selectedNcRequestForResolve.observaciones && (
                        <p className="text-[11px] text-gray-600 dark:text-gray-300 italic bg-amber-100/50 dark:bg-amber-900/20 p-2 rounded border border-amber-200/40 dark:border-amber-900/30">
                          "{selectedNcRequestForResolve.observaciones}"
                        </p>
                      )}
                    </div>

                    <div className="flex items-center justify-between pt-2 border-t border-amber-200/60 dark:border-amber-900/50 font-mono">
                      <span className="text-gray-700 dark:text-gray-300 font-bold">Monto Reclamado por Descontar:</span>
                      <span className="text-rose-600 dark:text-rose-400 font-black text-sm">
                        ₲ {Number(selectedNcRequestForResolve.monto_reclamado || 0).toLocaleString("es-PY")}
                      </span>
                    </div>
                  </div>
                )
              })()}

              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-gray-700 dark:text-gray-300 uppercase tracking-wider">
                    Notas de Crédito a Aplicar ({resolveNcItems.length})
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      const totalCargado = resolveNcItems.reduce((acc, it) => acc + Number(it.monto || 0), 0)
                      const remSnc = Math.max(0, Number(selectedNcRequestForResolve?.monto_reclamado || 0) - (selectedNcRequestForResolve?.estado === "entregada_parcial" ? Number(selectedNcRequestForResolve?.nc_recibida_monto || 0) : 0) - totalCargado)
                      setResolveNcItems(prev => [
                        ...prev,
                        {
                          id: Math.random().toString(36).substring(2, 9),
                          numero: "",
                          timbrado: prev[0]?.timbrado || "",
                          monto: remSnc > 0 ? remSnc : 0,
                          fecha: getTodayAsuncion(),
                          cdc: "",
                        }
                      ])
                    }}
                    className="text-xs font-bold text-emerald-600 hover:text-emerald-700 dark:text-emerald-400 flex items-center gap-1 cursor-pointer"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    <span>Agregar otra NC</span>
                  </button>
                </div>

                {resolveNcItems.map((item, idx) => (
                  <div key={item.id} className="p-3 bg-slate-50 dark:bg-slate-900/60 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-bold text-slate-600 dark:text-slate-400 uppercase font-mono">
                        Nota de Crédito #{idx + 1}
                      </span>
                      {resolveNcItems.length > 1 && (
                        <button
                          type="button"
                          onClick={() => setResolveNcItems(prev => prev.filter(it => it.id !== item.id))}
                          className="text-rose-500 hover:text-rose-700 p-1 rounded cursor-pointer"
                          title="Eliminar esta Nota de Crédito"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>

                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">
                          N° Nota de Crédito *
                        </label>
                        <input
                          type="text"
                          required
                          value={item.numero}
                          onChange={e => {
                            const val = e.target.value
                            setResolveNcItems(prev => prev.map(it => it.id === item.id ? { ...it, numero: val } : it))
                          }}
                          placeholder="001-001-0004512"
                          className="input-field w-full text-xs font-mono font-semibold"
                        />
                      </div>
                      <div>
                        <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">
                          Timbrado NC *
                        </label>
                        <input
                          type="text"
                          required
                          value={item.timbrado}
                          onChange={e => {
                            const val = e.target.value
                            setResolveNcItems(prev => prev.map(it => it.id === item.id ? { ...it, timbrado: val } : it))
                          }}
                          placeholder="18545636"
                          className="input-field w-full text-xs font-mono"
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">
                          Monto Real Recibido (₲) *
                        </label>
                        <CurrencyInput
                          value={item.monto}
                          onChangeValue={num => {
                            setResolveNcItems(prev => prev.map(it => it.id === item.id ? { ...it, monto: num } : it))
                          }}
                          currency="PYG"
                          className="input-field w-full text-xs font-mono font-bold text-emerald-600 dark:text-emerald-400"
                          placeholder="0"
                          required
                        />
                      </div>
                      <div>
                        <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">
                          Fecha Emisión NC *
                        </label>
                        <input
                          type="date"
                          required
                          value={item.fecha}
                          onChange={e => {
                            const val = e.target.value
                            setResolveNcItems(prev => prev.map(it => it.id === item.id ? { ...it, fecha: val } : it))
                          }}
                          className="input-field w-full text-xs"
                        />
                      </div>
                    </div>

                    <div>
                      <label className="text-[10px] font-bold text-gray-500 block mb-0.5">
                        CDC Electrónico SIFEN (opcional)
                      </label>
                      <input
                        type="text"
                        maxLength={44}
                        value={item.cdc}
                        onChange={e => {
                          const val = e.target.value
                          setResolveNcItems(prev => prev.map(it => it.id === item.id ? { ...it, cdc: val } : it))
                        }}
                        placeholder="01801503779001001000451212026090412345678901"
                        className="input-field w-full text-xs font-mono text-[11px]"
                      />
                    </div>
                  </div>
                ))}

                {/* Resumen de cobertura */}
                {(() => {
                  const montoTotalSnc = Number(selectedNcRequestForResolve?.monto_reclamado || 0)
                  const yaRecibido = selectedNcRequestForResolve?.estado === "entregada_parcial" ? Number(selectedNcRequestForResolve?.nc_recibida_monto || 0) : 0
                  const sumaCargando = resolveNcItems.reduce((acc, it) => acc + Number(it.monto || 0), 0)
                  const acumuladoFinal = yaRecibido + sumaCargando
                  const restante = Math.max(0, montoTotalSnc - acumuladoFinal)
                  const isFullyCovered = acumuladoFinal >= montoTotalSnc

                  return (
                    <div className="p-2.5 rounded-xl bg-slate-100 dark:bg-slate-900 border border-slate-200 dark:border-slate-850 space-y-1 text-xs font-mono">
                      <div className="flex items-center justify-between text-slate-600 dark:text-slate-400">
                        <span>Total reclamado:</span>
                        <span className="font-bold">{formatPYG(montoTotalSnc)}</span>
                      </div>
                      {yaRecibido > 0 && (
                        <div className="flex items-center justify-between text-amber-600 dark:text-amber-400">
                          <span>Ya recibido previamente:</span>
                          <span className="font-bold">{formatPYG(yaRecibido)}</span>
                        </div>
                      )}
                      <div className="flex items-center justify-between text-emerald-600 dark:text-emerald-400">
                        <span>Total en esta carga ({resolveNcItems.length} NCs):</span>
                        <span className="font-bold">{formatPYG(sumaCargando)}</span>
                      </div>
                      <div className="flex items-center justify-between pt-1 border-t border-slate-200 dark:border-slate-800 font-bold">
                        <span>Saldo pendiente tras aplicación:</span>
                        <span className={isFullyCovered ? "text-emerald-600 dark:text-emerald-400 flex items-center gap-1" : "text-rose-600"}>
                          {isFullyCovered ? "₲ 0 (100% Cubierto)" : formatPYG(restante)}
                        </span>
                      </div>
                    </div>
                  )
                })()}
              </div>

              <div>
                <label className="text-xs font-bold text-gray-600 dark:text-gray-400 block mb-1">
                  Observaciones
                </label>
                <input
                  type="text"
                  value={resolveNcForm.observaciones}
                  onChange={e => setResolveNcForm(prev => ({ ...prev, observaciones: e.target.value }))}
                  placeholder="Ej. NC entregada por chofer en caja central"
                  className="input-field w-full text-xs"
                />
              </div>
            </div>

              <div className="p-4 bg-gray-50 dark:bg-slate-850 border-t border-gray-100 dark:border-slate-800 flex items-center justify-between shrink-0">
                <span className="text-[11px] text-gray-400">
                  Aplica la deducción y libera la factura.
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={resolvingNc}
                    onClick={() => setShowResolveNcModal(false)}
                    className="btn-ghost text-xs py-2 px-3 text-gray-600 dark:text-gray-300"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={resolvingNc}
                    className="btn-primary text-xs py-2 px-4 bg-emerald-600 hover:bg-emerald-700 text-white font-bold flex items-center gap-1.5 shadow-sm"
                  >
                    {resolvingNc ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle className="w-4 h-4" />}
                    <span>{resolvingNc ? "Aplicando..." : "Aplicar NC y Habilitar"}</span>
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ── MODAL: CARGAR NOTA DE CRÉDITO DE DEVOLUCIÓN (TOTAL O PARCIAL) ── */}
      {showReturnNcModal && selectedReturnForNc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/70 backdrop-blur-sm animate-fade-in" onClick={() => !savingReturnNc && setShowReturnNcModal(false)}>
          <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl max-w-lg w-full max-h-[90vh] flex flex-col border border-gray-200 dark:border-slate-800 overflow-hidden" onClick={e => e.stopPropagation()}>
            {/* Cabecera */}
            <div className="p-5 border-b border-gray-100 dark:border-slate-800 flex items-center justify-between bg-gray-50/70 dark:bg-slate-850 shrink-0">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-emerald-100 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400">
                  <FileCheck className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-bold text-base text-gray-900 dark:text-white">
                    Cargar Nota de Crédito
                  </h3>
                  <p className="text-xs text-gray-500 font-mono">
                    Devolución {selectedReturnForNc.codigo || "DEV"} · {currentSelectedSupplier?.supplier_nombre}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => !savingReturnNc && setShowReturnNcModal(false)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-slate-800 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleSaveReturnNc} className="flex flex-col flex-1 overflow-hidden">
              <div className="p-5 space-y-4 overflow-y-auto flex-1">
                {/* Resumen de la Devolución */}
                {(() => {
                  const totalOriginal = Number(selectedReturnForNc.valor_total_estimado || selectedReturnForNc.monto_original || selectedReturnForNc.monto || 0)
                  const yaReconocido = Number(selectedReturnForNc.nota_credito_monto || 0)
                  const perdida = Number(selectedReturnForNc.monto_perdida || 0)
                  const saldoRestante = Number(selectedReturnForNc.saldo_pendiente ?? Math.max(0, totalOriginal - yaReconocido - perdida))
                  const nuevoMonto = Number(returnNcForm.monto || 0)
                  const remDespues = Math.max(0, saldoRestante - nuevoMonto)

                  return (
                    <div className="p-3.5 bg-amber-50/70 dark:bg-amber-950/40 border border-amber-300 dark:border-amber-800/60 rounded-xl space-y-2 text-xs">
                      <div className="flex items-center justify-between pb-1.5 border-b border-amber-200/60 dark:border-amber-900/40">
                        <span className="font-mono font-bold text-amber-900 dark:text-amber-200 text-sm">
                          {selectedReturnForNc.codigo || "DEV"}
                        </span>
                        <span className="text-[10px] uppercase font-bold px-2 py-0.5 rounded-full bg-amber-200/70 dark:bg-amber-900/60 text-amber-800 dark:text-amber-300">
                          {selectedReturnForNc.estado?.replace("_", " ") || "PENDIENTE"}
                        </span>
                      </div>

                      <div className="grid grid-cols-2 gap-2 text-[11px] font-mono">
                        <div>
                          <span className="text-gray-500 block">Total Estimado Devolución:</span>
                          <strong className="text-gray-900 dark:text-white">{formatPYG(totalOriginal)}</strong>
                        </div>
                        <div>
                          <span className="text-gray-500 block">Acreditado Previamente:</span>
                          <strong className="text-emerald-700 dark:text-emerald-400">{formatPYG(yaReconocido)}</strong>
                        </div>
                      </div>

                      {perdida > 0 && (
                        <div className="text-[11px] font-mono text-gray-500">
                          Merma/Ajuste no reclamable: <strong className="text-gray-700 dark:text-gray-300">{formatPYG(perdida)}</strong>
                        </div>
                      )}

                      <div className="flex items-center justify-between pt-1.5 border-t border-amber-200/60 dark:border-amber-900/40 font-mono">
                        <span className="text-gray-700 dark:text-gray-300 font-bold">Saldo Pendiente a Cobrar:</span>
                        <span className="text-amber-700 dark:text-amber-300 font-black text-sm">
                          {formatPYG(saldoRestante)}
                        </span>
                      </div>

                      {/* Historial de cuotas previas */}
                      {selectedReturnForNc.notas_credito && selectedReturnForNc.notas_credito.length > 0 && (
                        <div className="pt-2 border-t border-amber-200/60 dark:border-amber-900/40 space-y-1">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-amber-800 dark:text-amber-300 block">
                            Cuotas ya registradas ({selectedReturnForNc.notas_credito.length}):
                          </span>
                          {selectedReturnForNc.notas_credito.map((nc: any, idx: number) => (
                            <div key={nc.id || idx} className="flex items-center justify-between text-[11px] font-mono bg-white/60 dark:bg-slate-900/50 px-2 py-1 rounded">
                              <span>NC {nc.numero} ({nc.fecha ? formatDate(nc.fecha) : "—"})</span>
                              <strong className="text-emerald-600 dark:text-emerald-400">{formatPYG(nc.monto)}</strong>
                            </div>
                          ))}
                        </div>
                      )}

                      {nuevoMonto > 0 && (
                        <div className="p-2 rounded-lg bg-emerald-100/60 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800/40 text-[11px] font-mono space-y-0.5">
                          <div className="flex items-center justify-between">
                            <span className="text-emerald-800 dark:text-emerald-300">Cargando ahora (esta cuota):</span>
                            <strong className="text-emerald-700 dark:text-emerald-300">{formatPYG(nuevoMonto)}</strong>
                          </div>
                          <div className="flex items-center justify-between text-[10px] text-gray-600 dark:text-gray-400">
                            <span>Saldo pendiente posterior:</span>
                            <span className={remDespues === 0 ? "text-emerald-600 font-bold" : "text-amber-600 font-bold"}>
                              {remDespues === 0 ? "0 (Devolución Saldada 100%)" : formatPYG(remDespues)}
                            </span>
                          </div>
                        </div>
                      )}
                    </div>
                  )
                })()}

                {/* Formulario de Carga */}
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="text-[11px] font-bold text-gray-700 dark:text-gray-300 block mb-1">
                      N° Nota de Crédito *
                    </label>
                    <input
                      type="text"
                      required
                      value={returnNcForm.numero}
                      onChange={e => setReturnNcForm(prev => ({ ...prev, numero: e.target.value }))}
                      placeholder="001-003-0008380"
                      className="input-field w-full text-xs font-mono font-bold"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-700 dark:text-gray-300 block mb-1">
                      Timbrado *
                    </label>
                    <input
                      type="text"
                      required
                      value={returnNcForm.timbrado}
                      onChange={e => setReturnNcForm(prev => ({ ...prev, timbrado: e.target.value }))}
                      placeholder="18412288"
                      className="input-field w-full text-xs font-mono"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="text-[11px] font-bold text-gray-700 dark:text-gray-300 block mb-1">
                      Monto de la NC (₲) * <span className="font-normal text-gray-400">(Acepta parciales)</span>
                    </label>
                    <CurrencyInput
                      value={returnNcForm.monto}
                      onChangeValue={val => setReturnNcForm(prev => ({ ...prev, monto: val }))}
                      currency="PYG"
                      className="input-field w-full text-xs font-mono font-bold text-emerald-600 dark:text-emerald-400"
                      placeholder="0"
                      required
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-700 dark:text-gray-300 block mb-1">
                      Fecha de Emisión *
                    </label>
                    <input
                      type="date"
                      required
                      value={returnNcForm.fecha}
                      onChange={e => setReturnNcForm(prev => ({ ...prev, fecha: e.target.value }))}
                      className="input-field w-full text-xs"
                    />
                  </div>
                </div>

                <div>
                  <label className="text-[10px] font-bold text-gray-500 block mb-0.5">
                    CDC Electrónico SIFEN (opcional)
                  </label>
                  <input
                    type="text"
                    maxLength={44}
                    value={returnNcForm.cdc}
                    onChange={e => setReturnNcForm(prev => ({ ...prev, cdc: e.target.value }))}
                    placeholder="01801503779001001000451212026090412345678901"
                    className="input-field w-full text-xs font-mono text-[11px]"
                  />
                </div>

                <div>
                  <label className="text-[10px] font-bold text-gray-500 block mb-0.5">
                    Motivo / Observaciones (opcional)
                  </label>
                  <input
                    type="text"
                    value={returnNcForm.observaciones}
                    onChange={e => setReturnNcForm(prev => ({ ...prev, observaciones: e.target.value }))}
                    placeholder="Ej. Cuota 2/3 acordada de devolución de vencidos"
                    className="input-field w-full text-xs"
                  />
                </div>
              </div>

              {/* Pie de Acciones */}
              <div className="p-4 bg-gray-50 dark:bg-slate-850 border-t border-gray-100 dark:border-slate-800 flex items-center justify-between shrink-0">
                <span className="text-[11px] text-gray-400">
                  Registra la NC en la cartera con saldo disponible.
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={savingReturnNc}
                    onClick={() => setShowReturnNcModal(false)}
                    className="btn-ghost text-xs py-2 px-3 text-gray-600 dark:text-gray-300"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={savingReturnNc}
                    className="btn-primary text-xs py-2 px-4 bg-emerald-600 hover:bg-emerald-700 text-white font-bold flex items-center gap-1.5 shadow-sm"
                  >
                    {savingReturnNc ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle className="w-4 h-4" />}
                    <span>{savingReturnNc ? "Guardando..." : "Registrar Nota de Crédito"}</span>
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL CANÓNICO: VER Y REDESTINAR PASIVOS ESPECIALES */}
      {showReclassifyModal && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setShowReclassifyModal(false)}
        >
          <div
            className="w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="shrink-0 px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-4">
              <div>
                <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
                  Ver y Redestinar Pasivos Especiales (Sin borrar comprobantes)
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                  Separá Préstamos, Inversiones o Gastos Operativos de la cartera de Proveedores Comerciales manteniendo su historial intacto.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <select
                  value={reclassifyFilter}
                  onChange={(e) => setReclassifyFilter(e.target.value as any)}
                  className="text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-1.5 font-semibold"
                >
                  <option value="especiales">Solo Pasivos Especiales ({pasivosResumen.especialesCount})</option>
                  <option value="todos">Todas las Facturas Pendientes</option>
                </select>
                <button
                  type="button"
                  onClick={() => setShowReclassifyModal(false)}
                  className="p-2 rounded-xl text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-6">
              <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-800 text-slate-500 font-bold">
                    <tr>
                      <th className="px-3 py-2.5">Proveedor</th>
                      <th className="px-3 py-2.5">Factura</th>
                      <th className="px-3 py-2.5">Emisión</th>
                      <th className="px-3 py-2.5 text-right whitespace-nowrap">Saldo</th>
                      <th className="px-3 py-2.5">Destino / Clasificación</th>
                      <th className="px-3 py-2.5">Nota (opcional)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                    {invoices
                      .filter((inv) => {
                        const isPend = !!inv.estado && ["pendiente", "aprobada", "parcial", "retenida_discrepancia"].includes(inv.estado) && Number(inv.saldo_pendiente ?? inv.total ?? 0) > 0
                        if (!isPend) return false
                        if (reclassifyFilter === "especiales") return (inv.clasificacion_pasivo || "comercial") !== "comercial"
                        return true
                      })
                      .slice(0, 100)
                      .map((inv) => (
                        <tr key={inv.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                          <td className="px-3 py-2.5 font-bold text-slate-900 dark:text-white">{inv.supplier_nombre || "—"}</td>
                          <td className="px-3 py-2.5 font-mono text-slate-700 dark:text-slate-300 whitespace-nowrap">{inv.numero_factura}</td>
                          <td className="px-3 py-2.5 font-mono text-slate-500 whitespace-nowrap">{inv.fecha_emision || "—"}</td>
                          <td className="px-3 py-2.5 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">
                            {formatPYG(inv.saldo_pendiente ?? inv.total ?? 0)}
                          </td>
                          <td className="px-3 py-2.5">
                            <select
                              disabled={reclassifyingId === inv.id}
                              value={inv.clasificacion_pasivo || "comercial"}
                              onChange={async (e) => {
                                const nextVal = e.target.value
                                setReclassifyingId(inv.id)
                                try {
                                  await api.financial.invoices.reclassifyPasivo(inv.id, {
                                    clasificacion_pasivo: nextVal,
                                    notas: reclassifyNotes[inv.id] || undefined,
                                  })
                                  toast.success(`Factura ${inv.numero_factura} redestinada a ${nextVal}`)
                                  await fetchAll()
                                } catch (err: any) {
                                  toast.error(err?.message || "Error al redestinar factura")
                                } finally {
                                  setReclassifyingId(null)
                                }
                              }}
                              className="text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1.5 font-semibold cursor-pointer"
                            >
                              <option value="comercial">Proveedor Comercial (Mercadería)</option>
                              <option value="prestamo">Préstamo / Parte Relacionada</option>
                              <option value="inversion">Inversión / Activo Fijo</option>
                              <option value="gasto_operativo">Gasto Operativo / CxP Varias</option>
                            </select>
                          </td>
                          <td className="px-3 py-2.5">
                            <input
                              type="text"
                              placeholder="Motivo de redestinación..."
                              value={reclassifyNotes[inv.id] || ""}
                              onChange={(e) => setReclassifyNotes((prev) => ({ ...prev, [inv.id]: e.target.value }))}
                              className="text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1 w-full min-w-[160px]"
                            />
                          </td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="shrink-0 px-6 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex items-center justify-between">
              <span className="text-[11px] text-slate-500">
                Los cambios reclasifican la deuda sin eliminar ni modificar importes originales.
              </span>
              <button
                type="button"
                onClick={() => setShowReclassifyModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold bg-slate-900 dark:bg-slate-800 text-white hover:bg-slate-800 cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
