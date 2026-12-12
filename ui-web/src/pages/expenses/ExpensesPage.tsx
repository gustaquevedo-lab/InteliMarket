import React, { useState, useEffect, useRef, useMemo, useCallback } from "react"
import { useSearchParams } from "react-router-dom"
import {
  Search, Plus, Loader2, DollarSign, CheckCircle2, XCircle, Wallet, TrendingUp,
  TrendingDown, BarChart3, Ban, Receipt as ReceiptIcon, Building2, Sparkles,
  AlertTriangle, ThumbsUp, ThumbsDown, Layers, PiggyBank, UserCircle2, Landmark,
  Paperclip, ClipboardCheck, Scale, Filter, Eye, RefreshCw, ShieldAlert, ArrowRight,
  SlidersHorizontal, Check, AlertCircle, FileText, Download, Calendar, Tag,
  FileSpreadsheet, Printer, PieChart, BookOpen, FileCheck, ScrollText, CheckCheck,
  Pencil, Package, RotateCcw, X, ChevronDown, UserCheck, Trash2, Settings, Edit3,
  ChefHat, History, ArrowRightLeft
} from "lucide-react"
import {
  api, API_ORIGIN, type Expense, type ExpenseCategory, type CostCenter,
  type ExpenseDashboard, type FinanceRecommendation, type PettyCashFund,
  type BankAccount, type PettyCashFundCount, type PettyCashRendicion
} from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG, formatBRL, getTodayAsuncion } from "../../utils/format"
import CurrencyInput from "../../components/CurrencyInput"
import { useAuth } from "../../context/AuthContext"

import { RendicionCreateModal } from "./RendicionCreateModal"
import { RendicionAuditModal } from "./RendicionAuditModal"
import { ExpensePaymentModal } from "./ExpensePaymentModal"
import { FundDetailModal } from "./FundDetailModal"

type Tab = "dashboard" | "fondos" | "rendiciones" | "list" | "arqueos" | "sectores" | "categories" | "reportes"
type ReportSubTab = "sector" | "fondos" | "fiscal" | "rendicion"

export default function ExpensesPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const initialAction = searchParams.get("action")
  const [tab, setTab] = useState<Tab>(initialAction === "desembolsar_sueldok" ? "list" : "dashboard")
  const [loading, setLoading] = useState(true)
  const [expenses, setExpenses] = useState<Expense[]>([])
  const [categories, setCategories] = useState<ExpenseCategory[]>([])
  const [costCenters, setCostCenters] = useState<CostCenter[]>([])
  const [dashboard, setDashboard] = useState<ExpenseDashboard | null>(null)
  const [recommendations, setRecommendations] = useState<FinanceRecommendation[]>([])
  const [analyzing, setAnalyzing] = useState(false)
  
  // Filtros
  const [search, setSearch] = useState("")
  const [filterMonto, setFilterMonto] = useState("")
  const [filterRendicion, setFilterRendicion] = useState("")
  const [filterEstado, setFilterEstado] = useState("")
  const [filterNaturaleza, setFilterNaturaleza] = useState("")
  const [naturalezaTab, setNaturalezaTab] = useState<"todos" | "gastos" | "proveedores" | "anticipos">("todos")
  const [reportNaturalezaTab, setReportNaturalezaTab] = useState<"todos" | "gastos" | "proveedores" | "anticipos">("todos")
  const [reportSectorKpiFilter, setReportSectorKpiFilter] = useState<"all" | "directo" | "prorrateo" | "sin_asignar">("all")
  const [expandedSectorIds, setExpandedSectorIds] = useState<Set<string>>(new Set())
  const [filterFund, setFilterFund] = useState("")
  const [userFundInitialized, setUserFundInitialized] = useState(false)
  const [filterCategory, setFilterCategory] = useState("")
  const [filterSector, setFilterSector] = useState("")

  const PAGE_SIZE = 50
  const [page, setPage] = useState(0)
  const catalogsLoadedRef = useRef(false)

  // Modales
  const [showForm, setShowForm] = useState(false)
  const [editingExpenseId, setEditingExpenseId] = useState<string | null>(null)
  const [showCategoryForm, setShowCategoryForm] = useState(false)
  const [showSectorForm, setShowSectorForm] = useState(false)
  const [showFundForm, setShowFundForm] = useState(false)
  const [funds, setFunds] = useState<PettyCashFund[]>([])
  const [pendingInvoices, setPendingInvoices] = useState<any[]>([])
  
  // Formularios
  const [form, setForm] = useState<any>({
    monto: "",
    descripcion: "",
    fund_id: "",
    category_id: "",
    cost_center_id: "",
    proveedor: "",
    ruc: "",
    timbrado: "",
    numero_factura: "",
    tipo_comprobante: "factura_contado",
    iva_10: "",
    iva_5: "",
    exentas: "",
    tipo_pago: "efectivo",
    fecha_gasto: getTodayAsuncion(),
    es_inversion: false,
    asset_nombre: "",
    asset_codigo_interno: "",
    asset_categoria: "muebles_equipos",
    asset_vida_util_meses: 60,
    es_pago_proveedor: false,
    supplier_id: "",
    supplier_invoice_id: "",
    linked_invoice_ids: [] as string[],
    linked_invoice_montos: {} as Record<string, number>,
    moneda: "PYG",
    monto_brl: "",
    tipo_cambio: "1350",
    es_anticipo_sueldo: false,
    employee_id: "",
    employee_nombre: "",
    periodo_nomina: getTodayAsuncion().slice(0, 7),
    cuotas_anticipo: "1",
    sueldok_sync_id: "",
    // Clasificación Multinaturaleza
    naturaleza_economica: "OPEX_GASTO_OPERATIVO",
    production_area: "panaderia",
    periodo_devengado: "",
    cuota_actual: 1,
    total_cuotas: 10,
    requisicion_id: "",
  })
  const [catForm, setCatForm] = useState({ nombre: "", descripcion: "", presupuesto_mensual: "" })
  const [sectorForm, setSectorForm] = useState({ nombre: "", tipo: "sector", peso_prorateo: "1" })
  const [fundForm, setFundForm] = useState({
    nombre: "",
    monto_autorizado: "",
    custodio_id: "",
    cost_center_id: "",
    monto_maximo_por_gasto: "",
    dotacion_inicial: false,
    medio_dotacion: "EFECTIVO_BOVEDA",
    caja_boveda_id: "",
    bank_account_id: "",
  })

  // Edición y Eliminación de Fondos Fijos
  const [systemUsers, setSystemUsers] = useState<any[]>([])
  const [editingFund, setEditingFund] = useState<PettyCashFund | null>(null)
  const [editFundForm, setEditFundForm] = useState({
    nombre: "",
    monto_autorizado: "",
    custodio_id: "",
    cost_center_id: "",
    monto_maximo_por_gasto: "",
    activo: true,
  })
  const [savingEditFund, setSavingEditFund] = useState(false)
  const [fundToDelete, setFundToDelete] = useState<PettyCashFund | null>(null)
  const [deletingFund, setDeletingFund] = useState(false)

  // Rendiciones de Cuentas & Reposición
  const [rendiciones, setRendiciones] = useState<PettyCashRendicion[]>([])
  const [loadingRendiciones, setLoadingRendiciones] = useState(false)
  const [showCreateRendicionModal, setShowCreateRendicionModal] = useState(false)
  const [rendicionCreateInitialFundId, setRendicionCreateInitialFundId] = useState("")
  const [rendicionCreateInitialExpenseIds, setRendicionCreateInitialExpenseIds] = useState<string[]>([])
  const [selectedFundForDetail, setSelectedFundForDetail] = useState<PettyCashFund | null>(null)
  const [selectedRendicionForAuditId, setSelectedRendicionForAuditId] = useState<string | null>(null)
  const [filterRendicionFund, setFilterRendicionFund] = useState("")
  const [filterRendicionEstado, setFilterRendicionEstado] = useState("")
  const [cashRegisters, setCashRegisters] = useState<any[]>([])

  // Umbral de aprobación
  const [showThresholdForm, setShowThresholdForm] = useState(false)
  const [approvalThreshold, setApprovalThreshold] = useState<number | null>(null)
  const [approvalThresholdForm, setApprovalThresholdForm] = useState("")
  const [toleranciaArqueoForm, setToleranciaArqueoForm] = useState("")

  // Reposición de fondos
  const [showReplenishForm, setShowReplenishForm] = useState(false)
  const [replenishFund, setReplenishFund] = useState<PettyCashFund | null>(null)
  const [bankAccounts, setBankAccounts] = useState<BankAccount[]>([])
  const [replenishForm, setReplenishForm] = useState({ monto: "", bank_account_id: "", referencia: "", observaciones: "" })
  const [submittingReplenish, setSubmittingReplenish] = useState(false)

  // Comprobante
  const [comprobanteFile, setComprobanteFile] = useState<File | null>(null)
  const [uploadingComprobante, setUploadingComprobante] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)

  // Arqueos
  const [pendingCounts, setPendingCounts] = useState<PettyCashFundCount[]>([])
  const [showCountForm, setShowCountForm] = useState(false)
  const [countingFund, setCountingFund] = useState<PettyCashFund | null>(null)
  const [countForm, setCountForm] = useState({ monto_contado: "", observaciones: "" })
  const [submittingCount, setSubmittingCount] = useState(false)
  const [countResult, setCountResult] = useState<PettyCashFundCount | null>(null)

  // Detalle de movimientos de fondo
  const [selectedFundMovements, setSelectedFundMovements] = useState<{ fund: PettyCashFund; movements: any[] } | null>(null)
  const [loadingMovements, setLoadingMovements] = useState(false)

  // 📊 Centro de Reportes
  const [reportSubTab, setReportSubTab] = useState<ReportSubTab>("sector")
  const getStartOfMonthAsuncion = () => {
    const today = getTodayAsuncion()
    return `${today.slice(0, 7)}-01`
  }
  const [repFechaDesde, setRepFechaDesde] = useState(getStartOfMonthAsuncion())
  const [repFechaHasta, setRepFechaHasta] = useState(getTodayAsuncion())
  const [repFundId, setRepFundId] = useState("")
  const [reportSectorData, setReportSectorData] = useState<any>(null)
  const [reportFundsData, setReportFundsData] = useState<any[] | null>(null)
  const [reportFiscalData, setReportFiscalData] = useState<any>(null)
  const [loadingReport, setLoadingReport] = useState(false)
  const [downloadingPdf, setDownloadingPdf] = useState(false)
  const [rendicionFundId, setRendicionFundId] = useState("")
  const [paymentModalExpense, setPaymentModalExpense] = useState<Expense | null>(null)
  const [downloadingReceiptId, setDownloadingReceiptId] = useState<string | null>(null)
  const [downloadingConsolidatedPdf, setDownloadingConsolidatedPdf] = useState(false)

  // Reversión de condición de pagado (Gastos Legacy / Comprobantes)
  const [revertModalExpense, setRevertModalExpense] = useState<Expense | null>(null)
  const [revertFundId, setRevertFundId] = useState<string>("")
  const [revertNuevoEstado, setRevertNuevoEstado] = useState<string>("aprobado")
  const [revertMotivo, setRevertMotivo] = useState<string>("")
  const [revertingPayment, setRevertingPayment] = useState<boolean>(false)
  const [selectedPaidExpenseIds, setSelectedPaidExpenseIds] = useState<string[]>([])
  const [showBatchRevertModal, setShowBatchRevertModal] = useState<boolean>(false)
  const [batchRevertFundId, setBatchRevertFundId] = useState<string>("")
  const [batchRevertMotivo, setBatchRevertMotivo] = useState<string>("")
  const [batchReverting, setBatchReverting] = useState<boolean>(false)

  // Agrupación de comprobantes / notas de control interno en modal de gasto
  const [groupedExpenseIds, setGroupedExpenseIds] = useState<string[]>([])
  const [groupedExpenseSearch, setGroupedExpenseSearch] = useState<string>("")
  const [showGroupedExpensesSelector, setShowGroupedExpensesSelector] = useState<boolean>(false)

  // Asignación de lote a factura de proveedor desde la tabla
  const [selectedTableExpenseIds, setSelectedTableExpenseIds] = useState<string[]>([])
  const [showBatchAssignInvoiceModal, setShowBatchAssignInvoiceModal] = useState<boolean>(false)
  const [batchAssignSearchQuery, setBatchAssignSearchQuery] = useState<string>("")
  const [batchAssignSelectedInvoice, setBatchAssignSelectedInvoice] = useState<any | null>(null)
  const [batchAssigning, setBatchAssigning] = useState<boolean>(false)

  // Pago unificado en lote con transferencia / banco
  const [showBatchDisburseModal, setShowBatchDisburseModal] = useState<boolean>(false)
  const [batchDisburseMedio, setBatchDisburseMedio] = useState<string>("transferencia")
  const [batchDisburseBankId, setBatchDisburseBankId] = useState<string>("")
  const [batchDisburseFundId, setBatchDisburseFundId] = useState<string>("")
  const [batchDisburseRef, setBatchDisburseRef] = useState<string>("")
  const [batchDisburseFecha, setBatchDisburseFecha] = useState<string>(getTodayAsuncion())
  const [batchDisburseNotas, setBatchDisburseNotas] = useState<string>("")
  const [batchDisbursing, setBatchDisbursing] = useState<boolean>(false)

  // Autocomplete proveedores en modal de gasto
  const [suppliersList, setSuppliersList] = useState<any[]>([])
  const [supplierSearch, setSupplierSearch] = useState("")
  const [supplierDropdownOpen, setSupplierDropdownOpen] = useState(false)
  const [loadingSuppliers, setLoadingSuppliers] = useState(false)

  // Buscador ágil de facturas de compra y proveedores para Pago a Proveedor
  const [invoiceSearchQuery, setInvoiceSearchQuery] = useState("")
  const [invoiceDropdownOpen, setInvoiceDropdownOpen] = useState(false)
  const invoiceSearchRef = useRef<HTMLDivElement>(null)
  const [filterBySelectedSupplier, setFilterBySelectedSupplier] = useState<boolean>(true)
  const [isAdvanceWithoutInvoice, setIsAdvanceWithoutInvoice] = useState<boolean>(false)
  const [batchAssignFilterSupplier, setBatchAssignFilterSupplier] = useState<boolean>(true)

  // Estado multi-factura para Pago a Proveedor
  const [linkedInvoicesDetails, setLinkedInvoicesDetails] = useState<any[]>([])
  const [pagoSupplierSearch, setPagoSupplierSearch] = useState("")
  const [pagoSupplierDropdownOpen, setPagoSupplierDropdownOpen] = useState(false)
  const pagoSupplierRef = useRef<HTMLDivElement>(null)

  // Facturas específicas del proveedor seleccionado
  const [supplierInvoices, setSupplierInvoices] = useState<any[]>([])
  const [loadingSupplierInvoices, setLoadingSupplierInvoices] = useState<boolean>(false)
  const [supplierInvoiceFilterMode, setSupplierInvoiceFilterMode] = useState<"pendientes" | "todas">("pendientes")

  const loadInvoicesForSupplier = useCallback(async (supId: string) => {
    if (!supId) {
      setSupplierInvoices([])
      return
    }
    setLoadingSupplierInvoices(true)
    try {
      const res = await api.financial.invoices.list({
        supplier_id: supId,
        limit: 200,
      })
      const items = Array.isArray(res) ? res : []
      setSupplierInvoices(items)
      setPendingInvoices(prev => {
        const existingIds = new Set(prev.map(i => i.id))
        const toAdd = items.filter(i => !existingIds.has(i.id))
        return toAdd.length > 0 ? [...toAdd, ...prev] : prev
      })
    } catch (err) {
      console.error("Error loading supplier invoices:", err)
    } finally {
      setLoadingSupplierInvoices(false)
    }
  }, [])

  // Buscador ágil de personal para Anticipo de Sueldo (SueldOK)
  const [staffList, setStaffList] = useState<any[]>([])
  const [staffSearchQuery, setStaffSearchQuery] = useState("")
  const [staffDropdownOpen, setStaffDropdownOpen] = useState(false)
  const [loadingStaff, setLoadingStaff] = useState(false)
  const staffSearchRef = useRef<HTMLDivElement>(null)

  const [showSueldokModal, setShowSueldokModal] = useState(false)

  // Anticipos formalmente cargados y aprobados en SueldOK
  const [sueldokAdvances, setSueldokAdvances] = useState<any[]>([])
  const [sueldokFilterMode, setSueldokFilterMode] = useState<"pendientes" | "todos">("pendientes")
  const [advanceSearchQuery, setAdvanceSearchQuery] = useState("")
  const [advanceDropdownOpen, setAdvanceDropdownOpen] = useState(false)
  const [loadingAdvances, setLoadingAdvances] = useState(false)
  const advanceSearchRef = useRef<HTMLDivElement>(null)

  const handleSelectSueldokAdvance = useCallback((adv: any) => {
    const isLoan = adv.entityType === "loan" || (adv.tipo_label || "").toLowerCase().includes("préstamo") || (adv.tipo_label || "").toLowerCase().includes("prestamo")
    const descPrefix = isLoan ? "Desembolso de Préstamo al Personal" : "Anticipo de sueldo"
    setForm((prev: any) => ({
      ...prev,
      es_anticipo_sueldo: true,
      naturaleza_economica: "ANTICIPO_PERSONAL",
      sueldok_sync_id: adv.id,
      employee_id: adv.employeeId,
      employee_nombre: adv.nombre,
      employee_ci: adv.ci,
      proveedor: adv.nombre,
      ruc: adv.ci,
      monto: String(adv.monto),
      descripcion: `${descPrefix} - ${adv.nombre}${adv.motivo ? ` (${adv.motivo})` : ''}`,
      fecha_gasto: adv.fecha || getTodayAsuncion(),
      tipo_comprobante: "recibo_dinero",
      iva_10: "",
      iva_5: "",
      exentas: String(adv.monto),
    }))
    setAdvanceDropdownOpen(false)
    setAdvanceSearchQuery("")
    setShowSueldokModal(false)
    setShowForm(true)
  }, [])

  // Buscador ágil de Categorías de Gasto en el modal de registro
  const [categorySearchQuery, setCategorySearchQuery] = useState("")
  const [categoryDropdownOpen, setCategoryDropdownOpen] = useState(false)
  const categoryDropdownRef = useRef<HTMLDivElement>(null)
  const categorySearchInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (invoiceSearchRef.current && !invoiceSearchRef.current.contains(e.target as Node)) {
        setInvoiceDropdownOpen(false)
      }
      if (staffSearchRef.current && !staffSearchRef.current.contains(e.target as Node)) {
        setStaffDropdownOpen(false)
      }
      if (advanceSearchRef.current && !advanceSearchRef.current.contains(e.target as Node)) {
        setAdvanceDropdownOpen(false)
      }
      if (pagoSupplierRef.current && !pagoSupplierRef.current.contains(e.target as Node)) {
        setPagoSupplierDropdownOpen(false)
      }
      if (categoryDropdownRef.current && !categoryDropdownRef.current.contains(e.target as Node)) {
        setCategoryDropdownOpen(false)
      }
    }
    document.addEventListener("mousedown", handleClickOutside)
    return () => document.removeEventListener("mousedown", handleClickOutside)
  }, [])

  // Filtrado de categorías de gasto por texto de búsqueda en modal
  const filteredCategories = useMemo(() => {
    const q = categorySearchQuery.trim().toLowerCase()
    if (!q) return categories
    return categories.filter(c => (c.nombre || "").toLowerCase().includes(q))
  }, [categories, categorySearchQuery])

  // Anticipo de SueldOK actualmente vinculado en el formulario
  const selectedSueldokAdvance = useMemo(() => {
    if (!form.sueldok_sync_id) return null
    return sueldokAdvances.find((a: any) => a.id === form.sueldok_sync_id) || null
  }, [form.sueldok_sync_id, sueldokAdvances])

  // Filtrado ágil de anticipos aprobados en SueldOK
  const filteredSueldokAdvances = useMemo(() => {
    let list = sueldokAdvances
    if (sueldokFilterMode === "pendientes") {
      list = list.filter((a: any) => !a.ya_desembolsado)
    }
    const q = (advanceSearchQuery || "").trim().toLowerCase()
    if (!q) return list
    const qClean = q.replace(/[^a-z0-9]/g, "")
    return list.filter((a: any) => {
      const nombre = (a.nombre || "").toLowerCase()
      const ci = (a.ci || "").toLowerCase()
      const ciClean = ci.replace(/[^0-9]/g, "")
      const motivo = (a.motivo || "").toLowerCase()
      const cargo = (a.cargo || "").toLowerCase()
      if (nombre.includes(q)) return true
      if (ci.includes(q) || (qClean && ciClean.includes(qClean))) return true
      if (motivo.includes(q) || cargo.includes(q)) return true
      return false
    })
  }, [sueldokAdvances, advanceSearchQuery, sueldokFilterMode])

  // Filtrado ágil de colaboradores para anticipo de sueldo
  const filteredStaffCandidates = useMemo(() => {
    const q = (staffSearchQuery || "").trim().toLowerCase()
    if (!q) return staffList.slice(0, 30)
    const qClean = q.replace(/[^a-z0-9]/g, "")
    return staffList.filter((s: any) => {
      const nombre = (s.nombre || "").toLowerCase()
      const ci = (s.ci || "").toLowerCase()
      const ciClean = ci.replace(/[^0-9]/g, "")
      const cargo = (s.cargo || "").toLowerCase()
      if (nombre.includes(q)) return true
      if (ci.includes(q) || (qClean && ciClean.includes(qClean))) return true
      if (cargo.includes(q)) return true
      return false
    })
  }, [staffList, staffSearchQuery])

  // Combina pendingInvoices globales con supplierInvoices específicas
  const combinedPendingInvoices = useMemo(() => {
    const list = [...supplierInvoices]
    const seen = new Set(list.map(i => i.id))
    for (const inv of pendingInvoices) {
      if (!seen.has(inv.id)) {
        list.push(inv)
      }
    }
    return list
  }, [supplierInvoices, pendingInvoices])

  // Factura vinculada actualmente en el formulario
  const selectedPendingInvoice = useMemo(() => {
    if (!form.supplier_invoice_id) return null
    return combinedPendingInvoices.find((i: any) => i.id === form.supplier_invoice_id) || null
  }, [form.supplier_invoice_id, combinedPendingInvoices])

  // Total de saldos de las facturas comerciales vinculadas a este comprobante
  const totalSaldosVinculados = useMemo(() => {
    const ids: string[] = form.linked_invoice_ids || []
    if (ids.length === 0) return 0
    return ids.reduce((acc: number, invId: string) => {
      const inv = linkedInvoicesDetails.find(d => String(d.id || d.supplier_invoice_id) === invId) ||
                  combinedPendingInvoices.find(d => String(d.id) === invId)
      const s = Number(inv?.saldo_pendiente || 0) > 0 ? Number(inv?.saldo_pendiente) : Number(inv?.total || 0)
      return acc + s
    }, 0)
  }, [form.linked_invoice_ids, linkedInvoicesDetails, combinedPendingInvoices])

  // Coincidencia inteligente y estricta de factura comercial contra proveedor seleccionado
  const invoiceMatchesSupplier = (inv: any, supplierId?: string, supplierName?: string, supplierRuc?: string) => {
    if (!inv) return false

    // 1. Si ambos tienen supplier_id: coincidencia EXACTA de ID
    if (supplierId && inv.supplier_id) {
      return String(inv.supplier_id) === String(supplierId)
    }

    // Si la factura tiene un supplier_id explícito distinto al proveedor seleccionado, descartar
    if (supplierId && inv.supplier_id && String(inv.supplier_id) !== String(supplierId)) {
      return false
    }

    // 2. Coincidencia por RUC exacto (mínimo 4 caracteres alfanuméricos)
    const cleanFormRuc = (supplierRuc || "").toLowerCase().replace(/[^a-z0-9]/g, "")
    const cleanInvRuc = (inv.supplier_ruc || inv.ruc || "").toLowerCase().replace(/[^a-z0-9]/g, "")
    if (cleanFormRuc && cleanInvRuc && cleanFormRuc.length >= 4 && cleanFormRuc === cleanInvRuc) {
      return true
    }

    // 3. Nombres válidos del proveedor seleccionado (mínimo 3 caracteres, nunca vacíos)
    const validTargetNames: string[] = []
    if (supplierName && supplierName.trim().length >= 3) {
      validTargetNames.push(supplierName.trim().toLowerCase())
    }
    if (supplierId && suppliersList.length > 0) {
      const s = suppliersList.find((sup: any) => String(sup.id) === String(supplierId))
      if (s) {
        if (s.razon_social && s.razon_social.trim().length >= 3) {
          validTargetNames.push(s.razon_social.trim().toLowerCase())
        }
        if (s.nombre_fantasia && s.nombre_fantasia.trim().length >= 3) {
          validTargetNames.push(s.nombre_fantasia.trim().toLowerCase())
        }
        if (s.ruc) {
          const sRuc = s.ruc.toLowerCase().replace(/[^a-z0-9]/g, "")
          if (sRuc && cleanInvRuc && sRuc.length >= 4 && sRuc === cleanInvRuc) return true
        }
      }
    }

    // 4. Comparación de nombres contra inv.supplier_nombre
    const invName = (inv.supplier_nombre || "").trim().toLowerCase()
    if (invName && invName.length >= 3) {
      for (const tName of validTargetNames) {
        if (tName === invName) return true
        if (tName.length >= 5 && invName.length >= 5) {
          if (tName.includes(invName) || invName.includes(tName)) return true
        }
      }
    }
    return false
  }

  // Facturas exclusivas del proveedor seleccionado
  const displaySupplierInvoices = useMemo(() => {
    if (!form.supplier_id && !form.proveedor?.trim()) return []

    // Si tenemos supplier_id y se cargaron facturas específicas por API:
    const fromSupplierApi = form.supplier_id ? supplierInvoices : []

    // Combinar con facturas coincidentes de combinedPendingInvoices (respetando filtros estrictos)
    const matched = combinedPendingInvoices.filter(inv =>
      invoiceMatchesSupplier(inv, form.supplier_id, form.proveedor, form.ruc)
    )

    const map = new Map<string, any>()
    for (const inv of fromSupplierApi) {
      map.set(String(inv.id), inv)
    }
    for (const inv of matched) {
      map.set(String(inv.id), inv)
    }
    return Array.from(map.values())
  }, [supplierInvoices, combinedPendingInvoices, form.supplier_id, form.proveedor, form.ruc, suppliersList])

  // Conteo de facturas pendientes con saldo vs total del proveedor seleccionado
  const supplierPendingInvoicesCount = useMemo(() => {
    return displaySupplierInvoices.filter((i: any) => Number(i.saldo_pendiente || 0) > 0).length
  }, [displaySupplierInvoices])

  const supplierTotalInvoicesCount = useMemo(() => {
    return displaySupplierInvoices.length
  }, [displaySupplierInvoices])

  const selectedSupplierPendingInvoicesCount = supplierTotalInvoicesCount

  // Filtrado ágil de facturas pendientes con filtro de proveedor seleccionado y fallback a N° Factura o RUC
  const filteredPendingInvoices = useMemo(() => {
    const hasSupplier = Boolean(form.supplier_id || form.proveedor?.trim())
    const applySupplierFilter = hasSupplier && filterBySelectedSupplier

    let baseList = combinedPendingInvoices
    if (applySupplierFilter) {
      baseList = displaySupplierInvoices
      // Si el filtro está en "pendientes" y el usuario no está buscando un texto específico:
      if (supplierInvoiceFilterMode === "pendientes" && !invoiceSearchQuery.trim()) {
        const linkedSet = new Set((form.linked_invoice_ids || []).map(String))
        baseList = baseList.filter((i: any) => Number(i.saldo_pendiente || 0) > 0 || linkedSet.has(String(i.id)))
      }
    }

    const q = (invoiceSearchQuery || "").trim().toLowerCase()
    if (!q) {
      return baseList.slice(0, 100)
    }
    const qClean = q.replace(/[^a-z0-9]/g, "")
    return baseList.filter((inv: any) => {
      const supName = (inv.supplier_nombre || "").toLowerCase()
      const numFactura = (inv.numero_factura || "").toLowerCase()
      const numFacturaClean = numFactura.replace(/[^0-9]/g, "")
      const ruc = (inv.supplier_ruc || inv.ruc || "").toLowerCase()
      const rucClean = ruc.replace(/[^a-z0-9]/g, "")
      const timbrado = (inv.timbrado || "").toLowerCase()
      const concepto = (inv.concepto || "").toLowerCase()

      // Coincidencia por Número de Factura (exacto, parcial o sólo números ej: "1234")
      if (numFactura.includes(q)) return true
      if (qClean && numFacturaClean.includes(qClean)) return true

      // Coincidencia por Timbrado
      if (timbrado.includes(q)) return true

      // Coincidencia por Concepto o Emisión
      if (concepto.includes(q)) return true
      if (inv.fecha_emision && inv.fecha_emision.includes(q)) return true

      // Coincidencia por Proveedor o RUC (siempre disponible para hallar facturas)
      if (supName.includes(q)) return true
      if (ruc.includes(q) || (qClean && rucClean.includes(qClean))) return true

      // Coincidencia contra el maestro de proveedores si está disponible
      if (inv.supplier_id && suppliersList.length > 0) {
        const s = suppliersList.find((sup: any) => sup.id === inv.supplier_id)
        if (s) {
          if ((s.razon_social || "").toLowerCase().includes(q)) return true
          if ((s.nombre_fantasia || "").toLowerCase().includes(q)) return true
          if ((s.ruc || "").toLowerCase().includes(q)) return true
        }
      }

      return false
    }).slice(0, 40)
  }, [combinedPendingInvoices, displaySupplierInvoices, invoiceSearchQuery, suppliersList, form.supplier_id, form.proveedor, filterBySelectedSupplier])

  // Proveedores coincidentes del maestro para registrar anticipo/pago a cuenta (sin factura específica)
  const matchingSuppliersWithoutInvoice = useMemo(() => {
    const q = (invoiceSearchQuery || "").trim().toLowerCase()
    if (!q || q.length < 2) return []
    const qClean = q.replace(/[^a-z0-9]/g, "")
    return suppliersList.filter((s: any) => {
      const rs = (s.razon_social || "").toLowerCase()
      const nf = (s.nombre_fantasia || "").toLowerCase()
      const ruc = (s.ruc || "").toLowerCase()
      const rucClean = ruc.replace(/[^a-z0-9]/g, "")
      return rs.includes(q) || nf.includes(q) || ruc.includes(q) || (qClean && rucClean.includes(qClean))
    }).slice(0, 5)
  }, [suppliersList, invoiceSearchQuery])

  // Comprobantes candidatos a agrupar en el modal de gasto
  const candidateGroupedExpenses = useMemo(() => {
    if (!form.supplier_invoice_id) return []
    const q = groupedExpenseSearch.trim().toLowerCase()

    // Proveedor de referencia para agrupar comprobantes afines
    const refSupplierId = selectedPendingInvoice?.supplier_id || form.supplier_id
    const refSupplierName = (selectedPendingInvoice?.supplier_nombre || form.proveedor || "").trim().toLowerCase()

    return expenses.filter(e => {
      if (editingExpenseId && e.id === editingExpenseId) return false
      if (e.anulado || e.estado === "anulado") return false

      // Si el comprobante ya está asignado a otra factura comercial distinta, no permitir agruparlo
      if ((e as any).supplier_invoice_id && (e as any).supplier_invoice_id !== form.supplier_invoice_id) {
        return false
      }

      if (!q) {
        // Sin búsqueda de texto: priorizar y mostrar comprobantes del mismo proveedor si existe
        if (refSupplierId && (e as any).supplier_id) {
          return String((e as any).supplier_id) === String(refSupplierId)
        }
        if (refSupplierName && e.proveedor) {
          const eProv = e.proveedor.trim().toLowerCase()
          return eProv.includes(refSupplierName) || refSupplierName.includes(eProv)
        }
        return true
      }

      const desc = (e.descripcion || "").toLowerCase()
      const prov = (e.proveedor || "").toLowerCase()
      const fac = (e.numero_factura || "").toLowerCase()
      const montoStr = String(e.monto || "")
      return desc.includes(q) || prov.includes(q) || fac.includes(q) || montoStr.includes(q)
    })
  }, [expenses, editingExpenseId, form.supplier_invoice_id, form.supplier_id, form.proveedor, selectedPendingInvoice, groupedExpenseSearch])

  // Total acumulado de comprobantes adicionales agrupados en el modal
  const additionalGroupedTotal = useMemo(() => {
    return groupedExpenseIds.reduce((acc, id) => {
      const exp = expenses.find(e => e.id === id)
      return acc + (exp ? Number(exp.monto || 0) : 0)
    }, 0)
  }, [groupedExpenseIds, expenses])

  // Total a imputar combinando el comprobante actual + los agrupados
  const totalComprobantesImputar = useMemo(() => {
    const mainMonto = Number(form.monto || 0)
    return mainMonto + additionalGroupedTotal
  }, [form.monto, additionalGroupedTotal])

  // Total acumulado de comprobantes seleccionados en la tabla
  const selectedTableExpensesTotal = useMemo(() => {
    return selectedTableExpenseIds.reduce((acc, id) => {
      const e = expenses.find(x => x.id === id)
      return acc + (e ? Number(e.monto || 0) : 0)
    }, 0)
  }, [selectedTableExpenseIds, expenses])

  // Proveedor inferido de los comprobantes seleccionados para asignación agrupada desde la tabla
  const batchAssignInferredSupplier = useMemo(() => {
    const selectedExps = expenses.filter(e => selectedTableExpenseIds.includes(e.id))
    const sIds = Array.from(new Set(selectedExps.map(e => (e as any).supplier_id).filter(Boolean)))
    const sNames = Array.from(new Set(selectedExps.map(e => e.proveedor?.trim()).filter(Boolean)))
    const sRucs = Array.from(new Set(selectedExps.map(e => (e as any).ruc?.trim()).filter(Boolean)))
    return {
      supplier_id: sIds.length === 1 ? sIds[0] : "",
      proveedor: sNames.length === 1 ? sNames[0] : (sNames.length > 0 ? sNames[0] : ""),
      ruc: sRucs.length === 1 ? sRucs[0] : "",
      hasSupplier: sIds.length > 0 || sNames.length > 0,
    }
  }, [expenses, selectedTableExpenseIds])

  // Conteo de seleccionados elegibles para reversión de pago
  const eligiblePaidCount = useMemo(() => {
    return selectedTableExpenseIds.filter(id => {
      const e = expenses.find(x => x.id === id)
      return e?.estado === "pagado" && !e?.rendicion_id
    }).length
  }, [selectedTableExpenseIds, expenses])

  // Comprobantes seleccionados pendientes o aprobados elegibles para pago en lote
  const eligibleUnpaidExpenses = useMemo(() => {
    return expenses.filter(e => selectedTableExpenseIds.includes(e.id) && e.estado !== "pagado" && !e.anulado)
  }, [selectedTableExpenseIds, expenses])

  const eligibleUnpaidTotal = useMemo(() => {
    return eligibleUnpaidExpenses.reduce((acc, e) => acc + Number(e.monto || 0), 0)
  }, [eligibleUnpaidExpenses])

  const toast = useToast()
  const { user } = useAuth()

  const catName = (id?: string) => categories.find(c => c.id === id)?.nombre || "Sin categoría"
  const sectorName = (id?: string) => costCenters.find(c => c.id === id)?.nombre || "Sin sector"
  const fundName = (id?: string) => funds.find(f => f.id === id)?.nombre || "General"

  const rendicionMap = useMemo(() => {
    const map = new Map<string, PettyCashRendicion>()
    rendiciones.forEach(r => map.set(r.id, r))
    return map
  }, [rendiciones])

  const getExpenseRendicion = (e: Expense): PettyCashRendicion | null => {
    if (e.rendicion_id && rendicionMap.has(e.rendicion_id)) {
      return rendicionMap.get(e.rendicion_id)!
    }
    return null
  }

  const fetchRendiciones = async () => {
    setLoadingRendiciones(true)
    try {
      const data = await api.expenses.rendiciones.list({
        fund_id: filterRendicionFund || undefined,
        estado: filterRendicionEstado || undefined,
      })
      const sortedRends = Array.isArray(data) ? [...data].sort((a: any, b: any) => new Date(b.fecha_presentacion || b.created_at || 0).getTime() - new Date(a.fecha_presentacion || a.created_at || 0).getTime()) : []
      setRendiciones(sortedRends)
    } catch (err: any) {
      toast.error("Error al cargar rendiciones", err.message)
    } finally {
      setLoadingRendiciones(false)
    }
  }

  const fetchAll = async (forceCatalogs = false) => {
    setLoading(true)
    try {
      if (!catalogsLoadedRef.current || forceCatalogs) {
        const [c, cc, f, ac, pc, bAccs, cRegs, rends, invs, sups, staff, sAdv, uList] = await Promise.all([
          api.expenses.categories.list().catch(() => []),
          api.expenses.costCenters.list().catch(() => []),
          api.expenses.funds.list().catch(() => []),
          api.expenses.approvalConfig.get().catch(() => null),
          api.expenses.funds.counts.pendingAll().catch(() => []),
          api.financial.banks.list().catch(() => []),
          api.caja.registers.list().catch(() => []),
          api.expenses.rendiciones.list().catch(() => []),
          api.financial.invoices.list({ estado: "pendiente,parcial,aprobada" }).catch(() => []),
          api.purchases.listSuppliers().catch(() => []),
          api.expenses.staffCandidates().catch(() => []),
          api.expenses.sueldokAdvances().catch(() => []),
          api.auth.users.list().catch(() => []),
        ])
        catalogsLoadedRef.current = true
        setCategories(c)
        setCostCenters(cc)
        setFunds(f)
        if (Array.isArray(f) && f.length > 0 && !userFundInitialized && user?.id) {
          const myCustodyFund = f.find((fund: any) => fund.custodio_id === user.id && fund.activo)
          if (myCustodyFund) {
            setFilterFund(myCustodyFund.id)
            setFilterRendicionFund(myCustodyFund.id)
          }
          setUserFundInitialized(true)
        }
        if (Array.isArray(uList)) {
          setSystemUsers(uList.filter((u: any) => u.activo !== false))
        }
        setPendingCounts(Array.isArray(pc) ? [...pc].sort((a, b) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime()) : [])
        setBankAccounts(bAccs.filter((b: any) => b.activo))
        setCashRegisters(cRegs)
        setRendiciones(Array.isArray(rends) ? [...rends].sort((a: any, b: any) => new Date(b.fecha_presentacion || b.created_at || 0).getTime() - new Date(a.fecha_presentacion || a.created_at || 0).getTime()) : [])
        setPendingInvoices(Array.isArray(invs) ? invs.filter((i: any) => i.estado === "pendiente" || i.estado === "parcial" || i.estado === "aprobada") : [])
        if (Array.isArray(sups)) {
          setSuppliersList(sups)
        }
        if (Array.isArray(staff)) {
          setStaffList(staff)
        }
        if (Array.isArray(sAdv)) {
          setSueldokAdvances(sAdv)
        }
        if (ac) {
          setApprovalThreshold(ac.umbral_aprobacion)
          setApprovalThresholdForm(String(ac.umbral_aprobacion))
          setToleranciaArqueoForm(String(ac.tolerancia_arqueo))
        }
      }

      if (tab === "dashboard") {
        const [d, recs] = await Promise.all([
          api.expenses.dashboard().catch(() => null),
          api.financeAgent.recommendations().catch(() => []),
        ])
        setDashboard(d)
        setRecommendations(recs.filter(r => r.tipo === "reduccion_gasto"))
      }

      if (tab === "list" || tab === "dashboard") {
        const [e, r] = await Promise.all([
          api.expenses.list({
            estado: filterEstado || undefined,
            category_id: filterCategory || undefined,
          }).catch((err) => {
            console.error("Error al cargar lista de comprobantes de gastos:", err)
            toast.error("Error al cargar comprobantes de gastos", err?.message || String(err))
            return []
          }),
          api.expenses.rendiciones.list().catch((err) => {
            console.error("Error al cargar rendiciones de fondos:", err)
            return []
          }),
        ])
        setExpenses(e)
        if (Array.isArray(r) && r.length > 0) {
          setRendiciones(r)
        }
      }

      if (tab === "rendiciones") {
        const r = await api.expenses.rendiciones.list({
          fund_id: filterRendicionFund || undefined,
          estado: filterRendicionEstado || undefined,
        }).catch(() => [])
        setRendiciones(r)
      }
    } catch (e: any) {
      toast.error("Error al cargar datos de gastos", e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchAll()
  }, [tab, filterEstado, filterCategory, filterRendicionFund, filterRendicionEstado])

  // Listener de URL searchParams para integraciones cruzadas (ej: desde SueldOK)
  useEffect(() => {
    const action = searchParams.get("action")
    const sueldokId = searchParams.get("sueldok_id")
    if (action === "desembolsar_sueldok") {
      setTab("list")
      if (sueldokId) {
        // Cargar y seleccionar de inmediato el anticipo / préstamo
        api.expenses.sueldokAdvances().then(list => {
          setSueldokAdvances(list)
          const found = list.find((a: any) => a.id === sueldokId)
          if (found) {
            handleSelectSueldokAdvance(found)
          } else {
            setShowSueldokModal(true)
          }
        }).catch(() => {
          setShowSueldokModal(true)
        })
      } else {
        setShowSueldokModal(true)
      }
      // Limpiar URL params para evitar re-aperturas al navegar
      const newSp = new URLSearchParams(searchParams)
      newSp.delete("action")
      newSp.delete("sueldok_id")
      setSearchParams(newSp, { replace: true })
    }
  }, [searchParams, setSearchParams, handleSelectSueldokAdvance])

  const fetchReportData = async () => {
    setLoadingReport(true)
    try {
      if (reportSubTab === "sector") {
        const data = await api.expenses.reports.bySector({ fecha_desde: repFechaDesde, fecha_hasta: repFechaHasta })
        setReportSectorData(data)
      } else if (reportSubTab === "fondos") {
        const data = await api.expenses.reports.fundsStatus()
        setReportFundsData(data)
      } else if (reportSubTab === "fiscal") {
        const data = await api.expenses.reports.fiscalPurchases({
          fecha_desde: repFechaDesde,
          fecha_hasta: repFechaHasta,
          fund_id: repFundId || undefined
        })
        setReportFiscalData(data)
      }
    } catch (e: any) {
      toast.error("Error al cargar reporte", e.message)
    } finally {
      setLoadingReport(false)
    }
  }

  useEffect(() => {
    if (tab === "reportes") {
      fetchReportData()
    }
  }, [tab, reportSubTab, repFechaDesde, repFechaHasta, repFundId])

  const handleDownloadSectorPdf = async () => {
    setDownloadingPdf(true)
    try {
      await api.expenses.reports.downloadBySectorPdf({ fecha_desde: repFechaDesde, fecha_hasta: repFechaHasta })
      toast.success("PDF Generado", "El reporte de gastos por sector se descargó correctamente.")
    } catch (e: any) {
      toast.error("Error al descargar PDF", e.message)
    } finally {
      setDownloadingPdf(false)
    }
  }

  const handleDownloadFundsPdf = async () => {
    setDownloadingPdf(true)
    try {
      await api.expenses.reports.downloadFundsStatusPdf()
      toast.success("PDF Generado", "El estado consolidado de fondos fijos se descargó correctamente.")
    } catch (e: any) {
      toast.error("Error al descargar PDF", e.message)
    } finally {
      setDownloadingPdf(false)
    }
  }

  const handleDownloadFiscalPdf = async () => {
    setDownloadingPdf(true)
    try {
      await api.expenses.reports.downloadFiscalPurchasesPdf({
        fecha_desde: repFechaDesde,
        fecha_hasta: repFechaHasta,
        fund_id: repFundId || undefined
      })
      toast.success("PDF Generado", "El libro fiscal de compras menores se descargó correctamente.")
    } catch (e: any) {
      toast.error("Error al descargar PDF", e.message)
    } finally {
      setDownloadingPdf(false)
    }
  }

  const handleDownloadPhysicalAuditPdf = async () => {
    setDownloadingPdf(true)
    try {
      await api.expenses.reports.downloadPhysicalAuditSheetPdf({ fecha_desde: repFechaDesde, fecha_hasta: repFechaHasta })
      toast.success("PDF Generado", "La hoja de punteo físico se descargó correctamente.")
    } catch (e: any) {
      toast.error("Error al descargar PDF", e.message)
    } finally {
      setDownloadingPdf(false)
    }
  }

  const handleDownloadPhysicalAuditXlsx = async () => {
    setDownloadingPdf(true)
    try {
      await api.expenses.reports.downloadPhysicalAuditSheetXlsx({ fecha_desde: repFechaDesde, fecha_hasta: repFechaHasta })
      toast.success("Excel Generado", "La hoja de punteo físico en Excel se descargó correctamente.")
    } catch (e: any) {
      toast.error("Error al descargar Excel", e.message)
    } finally {
      setDownloadingPdf(false)
    }
  }

  const handleDownloadRendicionPdf = async (targetFundId?: string) => {
    const fid = targetFundId || rendicionFundId || funds[0]?.id
    if (!fid) {
      toast.warning("Seleccioná un fondo", "Indicá de qué fondo fijo querés generar el acta de rendición.")
      return
    }
    setDownloadingPdf(true)
    try {
      await api.expenses.reports.downloadRendicionPdf(fid)
      toast.success("Acta Generada", "El acta de rendición con firmas institucionales se descargó correctamente.")
    } catch (e: any) {
      toast.error("Error al generar acta de rendición", e.message)
    } finally {
      setDownloadingPdf(false)
    }
  }

  const handleOpenCreate = () => {
    setEditingExpenseId(null)
    const activeFundDefault = (filterFund && filterFund !== "sin_fondo")
      ? filterFund
      : (funds.find(f => f.custodio_id === user?.id && f.activo)?.id || "")
    setForm({
      monto: "",
      descripcion: "",
      fund_id: activeFundDefault,
      category_id: "",
      cost_center_id: "",
      proveedor: "",
      ruc: "",
      timbrado: "",
      numero_factura: "",
      tipo_comprobante: "factura_contado",
      iva_10: "",
      iva_5: "",
      exentas: "",
      tipo_pago: "efectivo",
      fecha_gasto: getTodayAsuncion(),
      es_inversion: false,
      asset_nombre: "",
      asset_codigo_interno: "",
      asset_categoria: "muebles_equipos",
      asset_vida_util_meses: 60,
      es_pago_proveedor: false,
      supplier_id: "",
      supplier_invoice_id: "",
      linked_invoice_ids: [] as string[],
      linked_invoice_montos: {} as Record<string, number>,
      moneda: "PYG",
      monto_brl: "",
      tipo_cambio: "1350",
      es_anticipo_sueldo: false,
      employee_id: "",
      employee_nombre: "",
      employee_ci: "",
      periodo_nomina: getTodayAsuncion().slice(0, 7),
      cuotas_anticipo: "1",
      sueldok_sync_id: "",
      naturaleza_economica: "OPEX_GASTO_OPERATIVO",
      production_area: "panaderia",
      periodo_devengado: "",
      cuota_actual: 1,
      total_cuotas: 10,
      requisicion_id: "",
    })
    setComprobanteFile(null)
    setLinkedInvoicesDetails([])
    setPagoSupplierSearch("")
    setPagoSupplierDropdownOpen(false)
    setInvoiceSearchQuery("")
    setInvoiceDropdownOpen(false)
    setFilterBySelectedSupplier(true)
    setIsAdvanceWithoutInvoice(false)
    setStaffSearchQuery("")
    setStaffDropdownOpen(false)
    setAdvanceSearchQuery("")
    setAdvanceDropdownOpen(false)
    setCategorySearchQuery("")
    setCategoryDropdownOpen(false)
    setShowForm(true)
  }

  const handleOpenEdit = (e: Expense) => {
    setEditingExpenseId(e.id)
    const currentInvId = (e as any).supplier_invoice_id
    if (currentInvId) {
      const alreadyGrouped = expenses
        .filter(other => other.id !== e.id && (other as any).supplier_invoice_id === currentInvId)
        .map(o => o.id)
      setGroupedExpenseIds(alreadyGrouped)
    } else {
      setGroupedExpenseIds([])
    }
    setGroupedExpenseSearch("")
    setShowGroupedExpensesSelector(false)

    // Deduce supplier_id from suppliersList or pendingInvoices if missing
    let resolvedSupplierId = (e as any).supplier_id || ""
    const cleanRuc = (e.ruc || "").toLowerCase().replace(/[^a-z0-9]/g, "")
    const name = (e.proveedor || "").trim().toLowerCase()

    if (!resolvedSupplierId && e.proveedor && suppliersList.length > 0) {
      const match = suppliersList.find(s => {
        if (cleanRuc && s.ruc && s.ruc.toLowerCase().replace(/[^a-z0-9]/g, "") === cleanRuc) return true
        const sName = (s.razon_social || s.nombre_fantasia || "").trim().toLowerCase()
        return sName === name || (name.length > 3 && (sName.includes(name) || name.includes(sName)))
      })
      if (match) {
        resolvedSupplierId = match.id
      }
    }

    if (!resolvedSupplierId && e.proveedor && pendingInvoices.length > 0) {
      const matchInv = pendingInvoices.find((i: any) => {
        if (cleanRuc && (i.supplier_ruc || i.ruc) && (i.supplier_ruc || i.ruc).toLowerCase().replace(/[^a-z0-9]/g, "") === cleanRuc) return true
        const iName = (i.supplier_nombre || "").trim().toLowerCase()
        return iName === name || (name.length > 3 && (iName.includes(name) || name.includes(iName)))
      })
      if (matchInv && matchInv.supplier_id) {
        resolvedSupplierId = matchInv.supplier_id
      }
    }

    const initialLinkedIds: string[] = (e as any).linked_invoice_ids && (e as any).linked_invoice_ids.length > 0
      ? (e as any).linked_invoice_ids.map(String)
      : (currentInvId ? [String(currentInvId)] : [])

    const resolvedNaturaleza = (e as any).naturaleza_economica || (
      (e as any).es_anticipo_sueldo ? "ANTICIPO_PERSONAL" :
      ((e as any).es_pago_proveedor || currentInvId || initialLinkedIds.length > 0) ? "CMV_REVENTA" :
      "OPEX_GASTO_OPERATIVO"
    )

    const isPagoProv = resolvedNaturaleza === "CMV_REVENTA"

    setForm({
      monto: String(e.monto || ""),
      descripcion: e.descripcion || "",
      fund_id: (e.fund_id as string) || "",
      category_id: (e.category_id as string) || "",
      cost_center_id: (e.cost_center_id as string) || "",
      proveedor: e.proveedor || "",
      ruc: e.ruc || "",
      timbrado: e.timbrado || "",
      numero_factura: e.numero_factura || "",
      tipo_comprobante: (e.tipo_comprobante as string) || "factura_contado",
      iva_10: e.iva_10 ? String(e.iva_10) : "",
      iva_5: e.iva_5 ? String(e.iva_5) : "",
      exentas: e.exentas ? String(e.exentas) : "",
      tipo_pago: (e.tipo_pago as string) || "efectivo",
      fecha_gasto: e.fecha_gasto ? String(e.fecha_gasto).slice(0, 10) : getTodayAsuncion(),
      es_inversion: e.es_inversion || false,
      asset_nombre: "",
      asset_codigo_interno: "",
      asset_categoria: e.categoria_activo || "muebles_equipos",
      asset_vida_util_meses: e.vida_util_meses || 60,
      es_pago_proveedor: isPagoProv,
      supplier_id: resolvedSupplierId,
      supplier_invoice_id: initialLinkedIds[0] || currentInvId || "",
      linked_invoice_ids: initialLinkedIds,
      linked_invoice_montos: {} as Record<string, number>,
      moneda: (e as any).moneda || "PYG",
      monto_brl: (e as any).monto_brl ? String((e as any).monto_brl) : "",
      tipo_cambio: (e as any).tipo_cambio ? String((e as any).tipo_cambio) : "1350",
      es_anticipo_sueldo: Boolean((e as any).es_anticipo_sueldo),
      employee_id: (e as any).employee_id || "",
      employee_nombre: (e as any).employee_nombre || "",
      employee_ci: (e as any).employee_ci || "",
      periodo_nomina: (e as any).periodo_nomina || getTodayAsuncion().slice(0, 7),
      cuotas_anticipo: (e as any).cuotas_anticipo ? String((e as any).cuotas_anticipo) : "1",
      sueldok_sync_id: (e as any).sueldok_sync_id || "",
      naturaleza_economica: resolvedNaturaleza,
      production_area: (e as any).production_area || "panaderia",
      periodo_devengado: (e as any).periodo_devengado || "",
      cuota_actual: (e as any).cuota_actual || 1,
      total_cuotas: (e as any).total_cuotas || 10,
      requisicion_id: (e as any).requisicion_id || "",
    })
    setComprobanteFile(null)
    setLinkedInvoicesDetails((e as any).linked_invoices || [])
    setPagoSupplierSearch("")
    setPagoSupplierDropdownOpen(false)
    setInvoiceSearchQuery("")
    setInvoiceDropdownOpen(false)
    setFilterBySelectedSupplier(true)
    setIsAdvanceWithoutInvoice(false)
    setStaffSearchQuery("")
    setStaffDropdownOpen(false)
    setAdvanceSearchQuery("")
    setAdvanceDropdownOpen(false)
    setCategorySearchQuery("")
    setCategoryDropdownOpen(false)
    setShowForm(true)

    // Cargar detalle completo del comprobante desde la API para asegurar linked_invoices
    api.expenses.get(e.id).then((fullExp: any) => {
      if (fullExp) {
        if (fullExp.linked_invoices && fullExp.linked_invoices.length > 0) {
          setLinkedInvoicesDetails(fullExp.linked_invoices)
          const ids = fullExp.linked_invoices.map((li: any) => String(li.supplier_invoice_id))
          const montosMap: Record<string, number> = {}
          fullExp.linked_invoices.forEach((li: any) => {
            montosMap[String(li.supplier_invoice_id)] = Number(li.monto_aplicado || 0)
          })
          setForm((prev: any) => ({
            ...prev,
            linked_invoice_ids: ids,
            linked_invoice_montos: montosMap,
            supplier_invoice_id: ids[0] || prev.supplier_invoice_id,
          }))
          // Incorporar a pendingInvoices si faltan
          setPendingInvoices(prev => {
            const map = new Map(prev.map(p => [p.id, p]))
            fullExp.linked_invoices.forEach((li: any) => {
              if (!map.has(li.supplier_invoice_id)) {
                map.set(li.supplier_invoice_id, {
                  id: li.supplier_invoice_id,
                  numero_factura: li.numero_factura,
                  timbrado: li.timbrado,
                  total: li.total,
                  saldo_pendiente: li.saldo_pendiente,
                  moneda: li.moneda,
                  supplier_nombre: fullExp.proveedor,
                  supplier_ruc: fullExp.ruc,
                })
              }
            })
            return Array.from(map.values())
          })
        }
      }
    }).catch(() => {})

    // Load supplier's pending invoices directly
    if (resolvedSupplierId) {
      loadInvoicesForSupplier(resolvedSupplierId)
    } else if (e.proveedor && e.proveedor.trim().length > 1) {
      api.purchases.listSuppliers({ search: e.proveedor.trim() }).then(list => {
        if (Array.isArray(list) && list.length > 0) {
          const s = list[0]
          setForm((prev: any) => ({
            ...prev,
            supplier_id: prev.supplier_id || s.id,
            ruc: prev.ruc || s.ruc || "",
          }))
          loadInvoicesForSupplier(s.id)
        }
      }).catch(() => {})
    } else {
      setSupplierInvoices([])
    }

    if (currentInvId) {
      api.financial.invoices.get(currentInvId).then(inv => {
        if (inv) {
          setPendingInvoices(prev => {
            if (prev.some(p => p.id === inv.id)) return prev
            return [inv, ...prev]
          })
          setSupplierInvoices(prev => {
            if (prev.some(p => p.id === inv.id)) return prev
            return [inv, ...prev]
          })
          setLinkedInvoicesDetails(prev => {
            if (prev.some(d => String(d.id || d.supplier_invoice_id) === String(inv.id))) return prev
            return [...prev, inv]
          })
          if (inv.supplier_id && !resolvedSupplierId) {
            setForm((prev: any) => ({
              ...prev,
              supplier_id: prev.supplier_id || inv.supplier_id,
              proveedor: prev.proveedor || inv.supplier_nombre,
              ruc: prev.ruc || inv.supplier_ruc,
            }))
            loadInvoicesForSupplier(inv.supplier_id)
          }
        }
      }).catch(() => {})
    }
  }

  // Multi-Factura: Alternar selección de una factura comercial
  const handleToggleInvoice = (inv: any) => {
    const invId = String(inv.id || inv.supplier_invoice_id)
    const currentIds: string[] = form.linked_invoice_ids || []
    const isAlreadyLinked = currentIds.includes(invId)

    if (isAlreadyLinked) {
      const newIds = currentIds.filter(id => id !== invId)
      const newDetails = linkedInvoicesDetails.filter(d => String(d.id || d.supplier_invoice_id) !== invId)
      const newMontos = { ...(form.linked_invoice_montos || {}) }
      delete newMontos[invId]

      setForm((prev: any) => ({
        ...prev,
        linked_invoice_ids: newIds,
        linked_invoice_montos: newMontos,
        supplier_invoice_id: newIds.length > 0 ? newIds[0] : "",
      }))
      setLinkedInvoicesDetails(newDetails)
      toast.info("Factura Desvinculada", `Factura N° ${inv.numero_factura} retirada del comprobante.`)
    } else {
      const saldo = Number(inv.saldo_pendiente || 0) > 0 ? Number(inv.saldo_pendiente) : Number(inv.total || 0)
      const newIds = [...currentIds, invId]
      const newDetails = [...linkedInvoicesDetails, inv]
      const newMontos = {
        ...(form.linked_invoice_montos || {}),
        [invId]: Number(saldo)
      }

      setForm((prev: any) => {
        const updates: any = {
          ...prev,
          linked_invoice_ids: newIds,
          linked_invoice_montos: newMontos,
          supplier_invoice_id: newIds[0],
          es_pago_proveedor: true,
        }
        if (newIds.length === 1) {
          updates.supplier_id = inv.supplier_id || prev.supplier_id || ""
          updates.proveedor = inv.supplier_nombre || prev.proveedor
          updates.numero_factura = inv.numero_factura || prev.numero_factura
          updates.ruc = inv.supplier_ruc || inv.ruc || prev.ruc
          updates.timbrado = inv.timbrado || prev.timbrado
          updates.moneda = inv.moneda || prev.moneda || "PYG"
          if (!prev.monto || Number(prev.monto) <= 0) {
            updates.monto = String(saldo)
          }
          updates.descripcion = prev.descripcion || `Pago proveedor ${inv.supplier_nombre || ''} - Factura ${inv.numero_factura}`
        }
        return updates
      })
      setLinkedInvoicesDetails(newDetails)
      toast.success("Factura Vinculada", `Factura N° ${inv.numero_factura} vinculada a este comprobante.`)
    }
  }

  // Actualizar monto imputado a una factura específica
  const handleUpdateInvoiceMonto = (invId: string, val: number) => {
    setForm((prev: any) => ({
      ...prev,
      linked_invoice_montos: {
        ...(prev.linked_invoice_montos || {}),
        [invId]: val
      }
    }))
  }

  // Ajustar monto del gasto a la suma total de saldos de las facturas vinculadas
  const handleAjustarMontoATotalFacturas = () => {
    const total = linkedInvoicesDetails.reduce((acc, inv) => {
      const invId = String(inv.id || inv.supplier_invoice_id)
      const esp = form.linked_invoice_montos?.[invId]
      if (esp !== undefined && esp > 0) return acc + Number(esp)
      const s = inv.saldo_pendiente ?? inv.total ?? 0
      return acc + Number(s)
    }, 0)
    if (total > 0) {
      setForm((prev: any) => ({
        ...prev,
        monto: String(Math.round(total))
      }))
      toast.success("Monto Actualizado", `Monto del comprobante fijado en ${formatPYG(total)}.`)
    }
  }

  // Distribuir el monto del comprobante en cascada entre las facturas vinculadas
  const handleDistribuirMontoEnFacturas = () => {
    const montoTotal = Number(form.monto || 0)
    const currentIds: string[] = form.linked_invoice_ids || []
    if (montoTotal <= 0 || currentIds.length === 0) return

    let remanente = montoTotal
    const newMontos: Record<string, number> = {}

    for (const id of currentIds) {
      const inv = linkedInvoicesDetails.find(d => String(d.id || d.supplier_invoice_id) === id) ||
                  combinedPendingInvoices.find(d => String(d.id) === id)
      const saldo = Number(inv?.saldo_pendiente ?? inv?.total ?? 0)
      const aAplicar = Math.min(remanente, saldo)
      newMontos[id] = aAplicar
      remanente = Math.max(0, remanente - aAplicar)
    }

    setForm((prev: any) => ({
      ...prev,
      linked_invoice_montos: newMontos
    }))
    toast.success("Montos Distribuidos", "El monto del comprobante fue asignado a las facturas vinculadas.")
  }

  const handleAssignInvoice = (inv: any) => {
    handleToggleInvoice(inv)
    setFilterBySelectedSupplier(true)
    setIsAdvanceWithoutInvoice(false)
    setInvoiceDropdownOpen(false)
    setInvoiceSearchQuery("")
    toast.success("Factura Asignada", `Factura N° ${inv.numero_factura} vinculada a este comprobante.`)
  }

  const handleCreateExpense = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!form.monto || Number(form.monto) <= 0) {
      toast.warning("Monto requerido", "Ingresá un monto válido para el gasto.")
      return
    }
    if (!form.descripcion) {
      toast.warning("Descripción requerida", "Ingresá el concepto del gasto.")
      return
    }
    if (form.es_anticipo_sueldo && !form.employee_nombre?.trim()) {
      toast.warning("Colaborador requerido", "Debes indicar el colaborador beneficiario del anticipo de sueldo.")
      return
    }
    if (form.naturaleza_economica === "CMV_MATERIA_PRIMA" && !form.production_area) {
      toast.warning("Área de producción requerida", "Seleccioná el sector de destino (Panadería, Rotisería, Carnicería, Verdulería).")
      return
    }
    if (form.naturaleza_economica === "PASIVO_PERIODO_ANTERIOR" && !form.periodo_devengado) {
      toast.warning("Período devengado requerido", "Ingresá el mes devengado (ej. 2026-08) para cancelar pasivo previo sin afectar el P&L actual.")
      return
    }
    if (form.naturaleza_economica === "GASTO_DIFERIDO_CUOTAS" && (!form.cuota_actual || !form.total_cuotas)) {
      toast.warning("Cuotas requeridas", "Ingresá la cuota actual y el total de cuotas para el gasto plurimensual.")
      return
    }

    try {
      let comprobante_url: string | undefined
      if (comprobanteFile) {
        setUploadingComprobante(true)
        try {
          const res = await api.expenses.uploadComprobante(comprobanteFile)
          comprobante_url = res.url
        } catch (err: any) {
          toast.error("Error al subir comprobante", err.message)
          setUploadingComprobante(false)
          return
        }
        setUploadingComprobante(false)
      }

      if (editingExpenseId) {
        await api.expenses.update(editingExpenseId, {
          fund_id: form.fund_id || undefined,
          category_id: form.category_id || undefined,
          cost_center_id: form.cost_center_id || undefined,
          monto: Number(form.monto),
          descripcion: form.descripcion,
          proveedor: form.proveedor || undefined,
          ruc: form.ruc || undefined,
          timbrado: form.timbrado || undefined,
          numero_factura: form.numero_factura || undefined,
          tipo_comprobante: form.es_anticipo_sueldo ? "recibo_dinero" : form.tipo_comprobante,
          iva_10: form.es_anticipo_sueldo ? 0 : (form.iva_10 ? Number(form.iva_10) : 0),
          iva_5: form.es_anticipo_sueldo ? 0 : (form.iva_5 ? Number(form.iva_5) : 0),
          exentas: form.es_anticipo_sueldo ? Number(form.monto) : (form.exentas ? Number(form.exentas) : 0),
          tipo_pago: form.tipo_pago,
          fecha_gasto: form.fecha_gasto || undefined,
          es_inversion: form.es_inversion || false,
          categoria_activo: form.es_inversion ? form.asset_categoria : undefined,
          vida_util_meses: form.es_inversion && form.asset_vida_util_meses ? Number(form.asset_vida_util_meses) : undefined,
          es_pago_proveedor: form.naturaleza_economica === "CMV_REVENTA",
          supplier_id: form.naturaleza_economica === "CMV_REVENTA" ? (form.supplier_id || undefined) : undefined,
          supplier_invoice_id: form.naturaleza_economica === "CMV_REVENTA" ? (form.linked_invoice_ids?.length > 0 ? form.linked_invoice_ids[0] : (form.supplier_invoice_id ? form.supplier_invoice_id : null)) : undefined,
          linked_invoice_ids: form.naturaleza_economica === "CMV_REVENTA" ? (form.linked_invoice_ids?.length > 0 ? form.linked_invoice_ids : (form.supplier_invoice_id ? [form.supplier_invoice_id] : undefined)) : undefined,
          linked_invoice_montos: form.naturaleza_economica === "CMV_REVENTA" ? (form.linked_invoice_ids?.length > 0 ? form.linked_invoice_ids.map((id: string) => Number(form.linked_invoice_montos?.[id] ?? 0)) : undefined) : undefined,
          grouped_expense_ids: form.naturaleza_economica === "CMV_REVENTA" && form.supplier_invoice_id && groupedExpenseIds.length > 0 ? groupedExpenseIds : undefined,
          monto_brl: form.moneda === "BRL" && form.monto_brl ? Number(form.monto_brl) : undefined,
          es_anticipo_sueldo: form.es_anticipo_sueldo || false,
          employee_id: form.es_anticipo_sueldo ? (form.employee_id || undefined) : undefined,
          employee_nombre: form.es_anticipo_sueldo ? (form.employee_nombre || undefined) : undefined,
          employee_ci: form.es_anticipo_sueldo ? (form.employee_ci || undefined) : undefined,
          periodo_nomina: form.es_anticipo_sueldo ? (form.periodo_nomina || undefined) : undefined,
          cuotas_anticipo: form.es_anticipo_sueldo && form.cuotas_anticipo ? Number(form.cuotas_anticipo) : undefined,
          sueldok_sync_id: form.es_anticipo_sueldo ? (form.sueldok_sync_id || undefined) : undefined,
          naturaleza_economica: form.naturaleza_economica || "OPEX_GASTO_OPERATIVO",
          production_area: form.naturaleza_economica === "CMV_MATERIA_PRIMA" ? form.production_area : undefined,
          periodo_devengado: form.naturaleza_economica === "PASIVO_PERIODO_ANTERIOR" ? form.periodo_devengado : undefined,
          cuota_actual: form.naturaleza_economica === "GASTO_DIFERIDO_CUOTAS" && form.cuota_actual ? Number(form.cuota_actual) : undefined,
          total_cuotas: form.naturaleza_economica === "GASTO_DIFERIDO_CUOTAS" && form.total_cuotas ? Number(form.total_cuotas) : undefined,
          requisicion_id: form.requisicion_id || undefined,
          ...(comprobante_url ? { comprobante_url } : {})
        })
        toast.success("Comprobante Actualizado", "Los cambios en el gasto fueron guardados exitosamente.")
      } else {
        await api.expenses.create({
          ...form,
          fund_id: form.fund_id || undefined,
          category_id: form.category_id || undefined,
          cost_center_id: form.cost_center_id || undefined,
          monto: Number(form.monto),
          monto_brl: form.moneda === "BRL" && form.monto_brl ? Number(form.monto_brl) : undefined,
          tipo_comprobante: form.es_anticipo_sueldo ? "recibo_dinero" : form.tipo_comprobante,
          iva_10: form.es_anticipo_sueldo ? 0 : (form.iva_10 ? Number(form.iva_10) : undefined),
          iva_5: form.es_anticipo_sueldo ? 0 : (form.iva_5 ? Number(form.iva_5) : undefined),
          exentas: form.es_anticipo_sueldo ? Number(form.monto) : (form.exentas ? Number(form.exentas) : undefined),
          es_inversion: form.es_inversion || false,
          asset_nombre: form.es_inversion ? form.asset_nombre : undefined,
          asset_codigo_interno: form.es_inversion ? form.asset_codigo_interno : undefined,
          asset_categoria: form.es_inversion ? form.asset_categoria : undefined,
          asset_vida_util_meses: form.es_inversion && form.asset_vida_util_meses ? Number(form.asset_vida_util_meses) : undefined,
          es_pago_proveedor: form.naturaleza_economica === "CMV_REVENTA",
          supplier_id: form.naturaleza_economica === "CMV_REVENTA" ? (form.supplier_id || undefined) : undefined,
          supplier_invoice_id: form.naturaleza_economica === "CMV_REVENTA" ? (form.linked_invoice_ids?.length > 0 ? form.linked_invoice_ids[0] : (form.supplier_invoice_id || undefined)) : undefined,
          linked_invoice_ids: form.naturaleza_economica === "CMV_REVENTA" ? (form.linked_invoice_ids?.length > 0 ? form.linked_invoice_ids : (form.supplier_invoice_id ? [form.supplier_invoice_id] : undefined)) : undefined,
          linked_invoice_montos: form.naturaleza_economica === "CMV_REVENTA" ? (form.linked_invoice_ids?.length > 0 ? form.linked_invoice_ids.map((id: string) => Number(form.linked_invoice_montos?.[id] ?? 0)) : undefined) : undefined,
          es_anticipo_sueldo: form.es_anticipo_sueldo || false,
          employee_id: form.es_anticipo_sueldo ? (form.employee_id || undefined) : undefined,
          employee_nombre: form.es_anticipo_sueldo ? (form.employee_nombre || undefined) : undefined,
          employee_ci: form.es_anticipo_sueldo ? (form.employee_ci || undefined) : undefined,
          periodo_nomina: form.es_anticipo_sueldo ? (form.periodo_nomina || undefined) : undefined,
          cuotas_anticipo: form.es_anticipo_sueldo && form.cuotas_anticipo ? Number(form.cuotas_anticipo) : undefined,
          sueldok_sync_id: form.es_anticipo_sueldo ? (form.sueldok_sync_id || undefined) : undefined,
          naturaleza_economica: form.naturaleza_economica || "OPEX_GASTO_OPERATIVO",
          production_area: form.naturaleza_economica === "CMV_MATERIA_PRIMA" ? form.production_area : undefined,
          periodo_devengado: form.naturaleza_economica === "PASIVO_PERIODO_ANTERIOR" ? form.periodo_devengado : undefined,
          cuota_actual: form.naturaleza_economica === "GASTO_DIFERIDO_CUOTAS" && form.cuota_actual ? Number(form.cuota_actual) : undefined,
          total_cuotas: form.naturaleza_economica === "GASTO_DIFERIDO_CUOTAS" && form.total_cuotas ? Number(form.total_cuotas) : undefined,
          requisicion_id: form.requisicion_id || undefined,
          comprobante_url
        })
        if (form.es_pago_proveedor && form.supplier_invoice_id && groupedExpenseIds.length > 0) {
          await api.expenses.batchAssignInvoice({
            expense_ids: groupedExpenseIds,
            supplier_invoice_id: form.supplier_invoice_id,
            notas: "Imputación agrupada con nuevo comprobante",
          })
        }
        toast.success("Comprobante Registrado", "El gasto quedó en estado Pendiente de Aprobación. Aprobalo para luego asignar la forma de pago.")
      }

      setShowForm(false)
      setEditingExpenseId(null)
      setGroupedExpenseIds([])
      setShowGroupedExpensesSelector(false)
      fetchAll()
      setForm({
        monto: "",
        descripcion: "",
        fund_id: "",
        category_id: "",
        cost_center_id: "",
        proveedor: "",
        ruc: "",
        timbrado: "",
        numero_factura: "",
        tipo_comprobante: "factura_contado",
        iva_10: "",
        iva_5: "",
        exentas: "",
        tipo_pago: "efectivo",
        fecha_gasto: getTodayAsuncion(),
        es_inversion: false,
        asset_nombre: "",
        asset_codigo_interno: "",
        asset_categoria: "muebles_equipos",
        asset_vida_util_meses: 60,
        es_pago_proveedor: false,
        supplier_id: "",
        supplier_invoice_id: "",
        moneda: "PYG",
        monto_brl: "",
        tipo_cambio: "1350",
        es_anticipo_sueldo: false,
        employee_id: "",
        employee_nombre: "",
        employee_ci: "",
        periodo_nomina: getTodayAsuncion().slice(0, 7),
        cuotas_anticipo: "1",
        sueldok_sync_id: "",
      })
      setComprobanteFile(null)
      setInvoiceSearchQuery("")
      setInvoiceDropdownOpen(false)
      setStaffSearchQuery("")
      setStaffDropdownOpen(false)
      setAdvanceSearchQuery("")
      setAdvanceDropdownOpen(false)
      fetchAll()
    } catch (e: any) {
      toast.error(editingExpenseId ? "Error al actualizar gasto" : "Error al registrar gasto", e.message)
    }
  }

  const handleCreateFund = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!fundForm.nombre || !fundForm.monto_autorizado) {
      toast.warning("Datos incompletos", "Completá nombre y monto autorizado del fondo.")
      return
    }
    try {
      await api.expenses.funds.create({
        nombre: fundForm.nombre,
        monto_autorizado: Number(fundForm.monto_autorizado),
        custodio_id: fundForm.custodio_id || undefined,
        cost_center_id: fundForm.cost_center_id || undefined,
        monto_maximo_por_gasto: fundForm.monto_maximo_por_gasto ? Number(fundForm.monto_maximo_por_gasto) : undefined,
        dotacion_inicial: fundForm.dotacion_inicial,
        medio_dotacion: fundForm.dotacion_inicial ? fundForm.medio_dotacion : undefined,
        caja_boveda_id: fundForm.dotacion_inicial && fundForm.medio_dotacion === "EFECTIVO_BOVEDA" ? fundForm.caja_boveda_id : undefined,
        bank_account_id: fundForm.dotacion_inicial && fundForm.medio_dotacion === "DEBITO_BANCARIO" ? fundForm.bank_account_id : undefined,
      })
      toast.success("Fondo Fijo Creado", "Ya podés registrar gastos y rendiciones contra este fondo.")
      setShowFundForm(false)
      setFundForm({
        nombre: "",
        monto_autorizado: "",
        custodio_id: "",
        cost_center_id: "",
        monto_maximo_por_gasto: "",
        dotacion_inicial: false,
        medio_dotacion: "EFECTIVO_BOVEDA",
        caja_boveda_id: "",
        bank_account_id: "",
      })
      fetchAll()
    } catch (e: any) {
      toast.error("Error al crear fondo", e.message)
    }
  }

  const handleOpenEditFund = (f: PettyCashFund) => {
    setEditingFund(f)
    setEditFundForm({
      nombre: f.nombre || "",
      monto_autorizado: String(f.monto_autorizado || 0),
      custodio_id: f.custodio_id || "",
      cost_center_id: f.cost_center_id || "",
      monto_maximo_por_gasto: f.monto_maximo_por_gasto ? String(f.monto_maximo_por_gasto) : "",
      activo: f.activo !== false,
    })
  }

  const handleSaveEditFund = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!editingFund) return
    if (!editFundForm.nombre.trim()) {
      toast.warning("Validación", "El nombre del fondo es obligatorio")
      return
    }
    const aut = Number(editFundForm.monto_autorizado)
    if (isNaN(aut) || aut <= 0) {
      toast.warning("Validación", "El monto autorizado debe ser mayor a 0")
      return
    }
    setSavingEditFund(true)
    try {
      await api.expenses.funds.update(editingFund.id, {
        nombre: editFundForm.nombre.trim(),
        monto_autorizado: aut,
        custodio_id: editFundForm.custodio_id || undefined,
        cost_center_id: editFundForm.cost_center_id || undefined,
        monto_maximo_por_gasto: editFundForm.monto_maximo_por_gasto ? Number(editFundForm.monto_maximo_por_gasto) : undefined,
        activo: editFundForm.activo,
      })
      toast.success("Fondo actualizado", "Los parámetros del fondo fijo fueron guardados correctamente.")
      setEditingFund(null)
      const updatedFunds = await api.expenses.funds.list().catch(() => [])
      setFunds(updatedFunds)
    } catch (err: any) {
      toast.error("Error al actualizar fondo", err.message || "No se pudo actualizar el fondo")
    } finally {
      setSavingEditFund(false)
    }
  }

  const handleDeleteFund = async () => {
    if (!fundToDelete) return
    setDeletingFund(true)
    try {
      await api.expenses.funds.delete(fundToDelete.id)
      toast.success("Fondo eliminado", `El fondo '${fundToDelete.nombre}' ha sido eliminado exitosamente.`)
      setFundToDelete(null)
      setEditingFund(null)
      const updatedFunds = await api.expenses.funds.list().catch(() => [])
      setFunds(updatedFunds)
    } catch (err: any) {
      toast.error("No se pudo eliminar el fondo", err.message || "Si el fondo tiene comprobantes o rendiciones históricas, desactívelo en lugar de eliminarlo.")
    } finally {
      setDeletingFund(false)
    }
  }

  const handleCreateCategory = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!catForm.nombre) return
    try {
      await api.expenses.categories.create({
        ...catForm,
        presupuesto_mensual: catForm.presupuesto_mensual ? Number(catForm.presupuesto_mensual) : undefined
      })
      toast.success("Categoría Creada")
      setShowCategoryForm(false)
      setCatForm({ nombre: "", descripcion: "", presupuesto_mensual: "" })
      fetchAll()
    } catch (e: any) {
      toast.error("Error", e.message)
    }
  }

  const handleCreateSector = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!sectorForm.nombre) return
    try {
      await api.expenses.costCenters.create({
        ...sectorForm,
        peso_prorateo: Number(sectorForm.peso_prorateo)
      })
      toast.success("Centro de Costo Creado")
      setShowSectorForm(false)
      setSectorForm({ nombre: "", tipo: "sector", peso_prorateo: "1" })
      fetchAll()
    } catch (e: any) {
      toast.error("Error", e.message)
    }
  }

  const handleApprove = async (id: string) => {
    try {
      await api.expenses.approve(id)
      toast.success("Gasto Aprobado", "Se autorizó formalmente el comprobante.")
      fetchAll()
    } catch (e: any) {
      toast.error("Error al aprobar", e.message)
    }
  }

  const handleReject = async (id: string) => {
    const motivo = window.prompt("Motivo del rechazo de gasto:")
    if (!motivo) return
    try {
      await api.expenses.reject(id, motivo)
      toast.success("Gasto Rechazado", "El comprobante fue devuelto al solicitante.")
      fetchAll()
    } catch (e: any) {
      toast.error("Error al rechazar", e.message)
    }
  }

  const handleVoid = async (id: string) => {
    const motivo = window.prompt("Motivo de anulación del gasto:")
    if (!motivo) return
    try {
      await api.expenses.void(id, motivo)
      toast.success("Gasto Anulado", "Se revirtió el impacto en saldo y presupuesto.")
      fetchAll()
    } catch (e: any) {
      toast.error("Error al anular", e.message)
    }
  }

  const handleConfirmRevertExpense = async () => {
    if (!revertModalExpense) return
    setRevertingPayment(true)
    try {
      await api.expenses.revertPayment(revertModalExpense.id, {
        fund_id: revertFundId || undefined,
        nuevo_estado: revertNuevoEstado,
        motivo: revertMotivo,
      })
      toast.success(
        "Condición de Pago Revertida",
        `El comprobante quedó en estado '${revertNuevoEstado}' y disponible para rendir o pagar.`
      )
      setRevertModalExpense(null)
      fetchAll()
    } catch (err: any) {
      toast.error("Error al revertir pago", err.message || String(err))
    } finally {
      setRevertingPayment(false)
    }
  }

  const handleConfirmBatchRevert = async () => {
    if (selectedPaidExpenseIds.length === 0) return
    setBatchReverting(true)
    try {
      const res = await api.expenses.batchRevertPayments({
        expense_ids: selectedPaidExpenseIds,
        fund_id: batchRevertFundId || undefined,
        nuevo_estado: "aprobado",
        motivo: batchRevertMotivo || "Reversión masiva para rendición",
      })
      toast.success(
        "Lote de Gastos Revertido",
        `Se revirtieron exitosamente ${res.reverted_count} gastos a estado 'aprobado'.`
      )
      setShowBatchRevertModal(false)
      setSelectedPaidExpenseIds([])
      fetchAll()
    } catch (err: any) {
      toast.error("Error al procesar lote", err.message || String(err))
    } finally {
      setBatchReverting(false)
    }
  }

  const handleConfirmBatchDisburse = async () => {
    if (eligibleUnpaidExpenses.length === 0) {
      toast.error("Validación", "No hay comprobantes pendientes seleccionados para liquidar.")
      return
    }
    if (batchDisburseMedio === "transferencia") {
      if (!batchDisburseBankId) {
        toast.error("Validación", "Debe seleccionar la cuenta bancaria de salida.")
        return
      }
      if (!batchDisburseRef.trim()) {
        toast.error("Validación", "Debe ingresar el número de comprobante o referencia de la transferencia.")
        return
      }
    } else if (batchDisburseMedio === "fondo_fijo") {
      if (!batchDisburseFundId && funds.length === 0) {
        toast.error("Validación", "No se encontró ningún fondo fijo activo.")
        return
      }
    }

    setBatchDisbursing(true)
    try {
      const res = await api.expenses.batchDisburse({
        expense_ids: eligibleUnpaidExpenses.map(e => e.id),
        medio_pago: batchDisburseMedio,
        bank_account_id: batchDisburseMedio === "transferencia" ? batchDisburseBankId : undefined,
        petty_cash_fund_id: batchDisburseMedio === "fondo_fijo" ? (batchDisburseFundId || funds[0]?.id) : undefined,
        numero_comprobante: batchDisburseRef.trim() || undefined,
        fecha_pago: batchDisburseFecha,
        notas: batchDisburseNotas.trim() || undefined,
      })
      toast.success(
        "Pago Masivo Registrado",
        `Se liquidaron exitosamente ${res.paid_count} comprobantes por ${formatPYG(res.total_disbursed)}.`
      )
      setShowBatchDisburseModal(false)
      setSelectedTableExpenseIds([])
      fetchAll()
    } catch (err: any) {
      toast.error("Error al procesar pago en lote", err?.message || String(err))
    } finally {
      setBatchDisbursing(false)
    }
  }


  const handleDownloadReceiptPdf = async (expenseId: string) => {
    setDownloadingReceiptId(expenseId)
    try {
      await api.expenses.downloadPdf(expenseId)
      toast.success("Recibo Descargado", "Se generó el comprobante oficial en PDF.")
    } catch (e: any) {
      toast.error("Error al descargar recibo", e.message)
    } finally {
      setDownloadingReceiptId(null)
    }
  }

  const handleDownloadConsolidatedPdf = async () => {
    setDownloadingConsolidatedPdf(true)
    try {
      await api.expenses.downloadReportPdf({
        desde: repFechaDesde || undefined,
        hasta: repFechaHasta || undefined,
        estado: filterEstado || undefined,
        fund_id: filterFund || undefined,
        category_id: filterCategory || undefined,
      })
      toast.success("Reporte Descargado", "Se descargó el consolidado analítico de gastos en PDF.")
    } catch (e: any) {
      toast.error("Error al exportar reporte", e.message)
    } finally {
      setDownloadingConsolidatedPdf(false)
    }
  }

  const handleOpenReplenish = async (fund: PettyCashFund) => {
    setReplenishFund(fund)
    const sugerido = Math.max(0, fund.monto_autorizado - fund.saldo_actual)
    setReplenishForm({
      monto: sugerido > 0 ? String(sugerido) : "",
      bank_account_id: "",
      referencia: `REP-${fund.nombre.slice(0, 4).toUpperCase()}-${new Date().getMonth() + 1}`,
      observaciones: ""
    })
    setShowReplenishForm(true)
    try {
      const banks = await api.financial.banks.list()
      setBankAccounts(banks.filter(b => b.activo))
    } catch {
      setBankAccounts([])
    }
  }

  const handleReplenish = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!replenishFund || !replenishForm.monto || Number(replenishForm.monto) <= 0) return
    const montoNum = Number(replenishForm.monto)
    const saldoActual = Number(replenishFund.saldo_actual || 0)
    const limiteAutorizado = Number(replenishFund.monto_autorizado || 0)
    if (limiteAutorizado > 0 && saldoActual + montoNum > limiteAutorizado) {
      const maxReponer = Math.max(0, limiteAutorizado - saldoActual)
      toast.error(
        "Límite de Fondo Excedido",
        `La reposición de ${formatPYG(montoNum)} superaría el límite autorizado (${formatPYG(limiteAutorizado)}). Máximo permitido: ${formatPYG(maxReponer)}.`
      )
      return
    }
    setSubmittingReplenish(true)
    try {
      await api.expenses.funds.replenish(replenishFund.id, {
        monto: Number(replenishForm.monto),
        bank_account_id: replenishForm.bank_account_id || undefined,
        referencia: replenishForm.referencia || undefined,
        observaciones: replenishForm.observaciones || undefined
      })
      toast.success("Fondo Repuesto", `Se inyectaron ${formatPYG(Number(replenishForm.monto))} al fondo ${replenishFund.nombre}.`)
      setShowReplenishForm(false)
      fetchAll()
    } catch (e: any) {
      toast.error("Error al reponer fondo", e.message)
    } finally {
      setSubmittingReplenish(false)
    }
  }

  const handleOpenCount = (fund: PettyCashFund) => {
    setCountingFund(fund)
    setCountForm({ monto_contado: "", observaciones: "" })
    setCountResult(null)
    setShowCountForm(true)
  }

  const handleSubmitCount = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!countingFund || !countForm.monto_contado) return
    setSubmittingCount(true)
    try {
      const result = await api.expenses.funds.counts.create(countingFund.id, {
        monto_contado: Number(countForm.monto_contado),
        observaciones: countForm.observaciones || undefined,
      })
      setCountResult(result)
      fetchAll()
    } catch (e: any) {
      toast.error("Error al registrar arqueo", e.message)
    } finally {
      setSubmittingCount(false)
    }
  }

  const handleConfirmCount = async (count: PettyCashFundCount, ajustar: boolean) => {
    const label = ajustar ? "ajustar el saldo del fondo al monto contado" : "confirmar sin modificar el saldo en sistema"
    if (!confirm(`¿Deseas ${label}?`)) return
    try {
      await api.expenses.funds.counts.confirm(count.id, { ajustar })
      toast.success("Arqueo Confirmado", ajustar ? "Saldo del fondo ajustado con éxito." : "Arqueo archivado sin modificación de saldo.")
      fetchAll()
    } catch (e: any) {
      toast.error("Error al confirmar arqueo", e.message)
    }
  }

  const handleRendirFromDetail = (fundId: string, selectedExpenseIds: string[]) => {
    setSelectedFundForDetail(null)
    setRendicionCreateInitialFundId(fundId)
    setRendicionCreateInitialExpenseIds(selectedExpenseIds)
    setShowCreateRendicionModal(true)
  }

  const handleViewFundMovements = async (fund: PettyCashFund) => {
    setSelectedFundForDetail(fund)
  }

  const handleSaveApprovalThreshold = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      await api.expenses.approvalConfig.update({
        umbral_aprobacion: Number(approvalThresholdForm),
        tolerancia_arqueo: Number(toleranciaArqueoForm)
      })
      toast.success("Parámetros Guardados", "Se actualizaron las políticas de aprobación y auditoría.")
      setShowThresholdForm(false)
      fetchAll()
    } catch (e: any) {
      toast.error("Error", e.message)
    }
  }

  const handleAnalyze = async () => {
    setAnalyzing(true)
    try {
      await api.financeAgent.run()
      toast.success("Diagnóstico IA Completado", "El Gerente Financiero analizó las desviaciones y patrones de gasto.")
      fetchAll()
    } catch (e: any) {
      toast.error("Error", e.message)
    } finally {
      setAnalyzing(false)
    }
  }

  const handleDecideRecommendation = async (id: string, approve: boolean) => {
    try {
      const fn = approve ? api.financeAgent.approve : api.financeAgent.reject
      await fn(id, user?.id || "", undefined)
      toast.success(approve ? "Recomendación Aprobada" : "Recomendación Descartada")
      fetchAll()
    } catch (e: any) {
      toast.error("Error", e.message)
    }
  }

  // Cálculos KPIs Cockpit
  const totalFondosAutorizado = funds.reduce((acc, f) => acc + (f.monto_autorizado || 0), 0)
  const totalFondosSaldoActual = funds.reduce((acc, f) => acc + (f.saldo_actual || 0), 0)
  const currentMonthPrefix = getTodayAsuncion().slice(0, 7)
  const gastosPendientes = expenses.filter(
    e => e.estado === "pendiente" && (e.fecha_gasto || "").slice(0, 7) === currentMonthPrefix
  )
  const totalPendienteMonto = gastosPendientes.reduce((acc, e) => acc + (e.monto || 0), 0)

  const classifyExpenseTab = (e: any): "gastos" | "proveedores" | "anticipos" => {
    const nat = e.naturaleza_economica
    if (nat === "ANTICIPO_PERSONAL" || (!nat && e.es_anticipo_sueldo) || e.es_anticipo_sueldo) return "anticipos"
    if (nat === "CMV_REVENTA" || (!nat && e.es_pago_proveedor) || e.es_pago_proveedor) return "proveedores"
    return "gastos"
  }

  // Modal Rápido de Reasignación (Sector, Categoría, Fondo Fijo, Naturaleza)
  const [showReassignModal, setShowReassignModal] = useState(false)
  const [reassignTargets, setReassignTargets] = useState<any[]>([])
  const [reassignSaving, setReassignSaving] = useState(false)
  const [reassignForm, setReassignForm] = useState({
    apply_cost_center: true,
    cost_center_id: "",
    apply_category: false,
    category_id: "",
    apply_fund: false,
    fund_id: "",
    apply_naturaleza: false,
    naturaleza_economica: "OPEX_GASTO_OPERATIVO",
  })

  const openReassignModal = (targets: any[]) => {
    if (!targets.length) return
    const first = targets[0]
    setReassignTargets(targets)
    const firstNat = first.naturaleza_economica || (first.es_pago_proveedor ? "CMV_REVENTA" : first.es_anticipo_sueldo ? "ANTICIPO_PERSONAL" : "OPEX_GASTO_OPERATIVO")
    setReassignForm({
      apply_cost_center: true,
      cost_center_id: first.cost_center_id || "",
      apply_category: targets.length === 1,
      category_id: first.category_id || "",
      apply_fund: false,
      fund_id: first.fund_id || "",
      apply_naturaleza: false,
      naturaleza_economica: firstNat,
    })
    setShowReassignModal(true)
  }

  const hasPaidRendicionTarget = useMemo(() => {
    return reassignTargets.some(t => {
      if (!t.rendicion_id) return false
      const r = rendiciones.find(x => x.id === t.rendicion_id)
      return r?.estado === "pagada"
    })
  }, [reassignTargets, rendiciones])

  const handleSaveReassign = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!reassignTargets.length) return
    const payload = {
      expense_ids: reassignTargets.map(t => t.id),
      apply_cost_center: reassignForm.apply_cost_center,
      cost_center_id: reassignForm.cost_center_id || null,
      apply_category: reassignForm.apply_category,
      category_id: reassignForm.category_id || null,
      apply_fund: reassignForm.apply_fund && !hasPaidRendicionTarget,
      fund_id: reassignForm.fund_id || null,
      apply_naturaleza: reassignForm.apply_naturaleza,
      naturaleza_economica: reassignForm.naturaleza_economica,
    }
    if (!payload.apply_cost_center && !payload.apply_category && !payload.apply_fund && !payload.apply_naturaleza) {
      toast.warning("Sin cambios", "Marcá al menos un campo para reasignar")
      return
    }
    setReassignSaving(true)
    try {
      const res = await api.expenses.batchReassign(payload)
      toast.success(
        "Reasignación aplicada",
        `${res.updated_count} comprobante${res.updated_count === 1 ? "" : "s"} actualizado${res.updated_count === 1 ? "" : "s"}`
      )
      setShowReassignModal(false)
      setSelectedTableExpenseIds([])
      await fetchAll()
      if (tab === "reportes" && reportSubTab === "sector") {
        fetchReportData()
      }
    } catch (err: any) {
      toast.error("Error al reasignar", err?.message || "No se pudo reasignar")
    } finally {
      setReassignSaving(false)
    }
  }

  // Filtrado de gastos en tabla
  const filteredExpenses = expenses.filter(e => {
    // 0. Pestaña de Naturaleza (Todos | Gastos Operativos | Pagos a Proveedores | Anticipos de Sueldo)
    if (naturalezaTab !== "todos" && classifyExpenseTab(e) !== naturalezaTab) return false

    // 1. Filtro por Rendición
    if (filterRendicion === "sin_rendicion" && e.rendicion_id) return false
    if (filterRendicion === "con_rendicion" && !e.rendicion_id) return false
    if (filterRendicion && filterRendicion !== "sin_rendicion" && filterRendicion !== "con_rendicion") {
      if (e.rendicion_id !== filterRendicion) return false
    }

    // 2. Filtro por Naturaleza Económica
    if (filterNaturaleza) {
      const eNat = e.naturaleza_economica || (e.es_pago_proveedor ? "CMV_REVENTA" : e.es_anticipo_sueldo ? "ANTICIPO_PERSONAL" : "OPEX_GASTO_OPERATIVO")
      if (eNat !== filterNaturaleza) return false
    }

    // 2b. Filtro por Fondo y Sector
    let matchFund = true
    if (filterFund === "sin_fondo") {
      matchFund = !e.fund_id
    } else if (filterFund) {
      matchFund = e.fund_id === filterFund
    }
    const matchSector = !filterSector || e.cost_center_id === filterSector
    if (!matchFund || !matchSector) return false

    // 3. Filtro específico por Monto (input dedicado)
    if (filterMonto && filterMonto.trim()) {
      const cleanMontoInput = filterMonto.replace(/[^\d]/g, "")
      const montoDigits = String(Math.round(e.monto || 0))
      if (cleanMontoInput && !montoDigits.includes(cleanMontoInput)) {
        return false
      }
    }

    // 4. Búsqueda general (concepto, proveedor, factura, timbrado, RUC, rendición, monto)
    if (search && search.trim()) {
      const sRaw = search.trim().toLowerCase()
      const sDigits = search.replace(/[^\d]/g, "")

      const rend = getExpenseRendicion(e)
      const rendNum = (e.rendicion_numero || rend?.numero_rendicion || "").toLowerCase()
      const rendCustodio = (rend?.custodio_nombre || "").toLowerCase()
      const desc = (e.descripcion || "").toLowerCase()
      const prov = (e.proveedor || "").toLowerCase()
      const numFact = (e.numero_factura || "").toLowerCase()
      const timb = (e.timbrado || "").toLowerCase()
      const ruc = (e.ruc || "").toLowerCase()
      const fName = (e.fund_nombre || fundName(e.fund_id) || "").toLowerCase()
      const secName = (e.cost_center_nombre || sectorName(e.cost_center_id) || "").toLowerCase()

      const textMatch =
        desc.includes(sRaw) ||
        prov.includes(sRaw) ||
        numFact.includes(sRaw) ||
        timb.includes(sRaw) ||
        ruc.includes(sRaw) ||
        rendNum.includes(sRaw) ||
        rendCustodio.includes(sRaw) ||
        fName.includes(sRaw) ||
        secName.includes(sRaw)

      const montoVal = Math.round(Number(e.monto || 0))
      const montoDigits = String(montoVal)
      const montoFormatted = formatPYG(e.monto || 0).toLowerCase()

      const montoMatch =
        (sDigits.length >= 2 && montoDigits.includes(sDigits)) ||
        montoDigits === sDigits ||
        montoFormatted.includes(sRaw)

      if (!textMatch && !montoMatch) return false
    }

    return true
  }).sort((a, b) => new Date(b.fecha_gasto || b.created_at || 0).getTime() - new Date(a.fecha_gasto || a.created_at || 0).getTime())

  // Reset de página al cambiar filtros
  useEffect(() => {
    setPage(0)
  }, [search, filterMonto, filterRendicion, filterEstado, filterNaturaleza, naturalezaTab, filterFund, filterSector, filterCategory])

  const paginatedExpenses = useMemo(() => {
    const start = page * PAGE_SIZE
    return filteredExpenses.slice(start, start + PAGE_SIZE)
  }, [filteredExpenses, page, PAGE_SIZE])

  const totalPages = Math.ceil(filteredExpenses.length / PAGE_SIZE) || 1

  const maxTendencia = dashboard ? Math.max(...dashboard.tendencia_mensual.map(t => t.total), 1) : 1
  const maxSector = dashboard ? Math.max(...dashboard.por_sector.map(s => s.total), 1) : 1

  return (
    <div className="space-y-6 min-w-0 animate-fade-in-up pb-16">
      {/* 🌟 LUXURY COMMAND DECK HEADER */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-rose-950/90 text-white p-7 border border-rose-500/20 shadow-2xl shadow-rose-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-rose-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-1/3 -mb-20 w-60 h-60 bg-purple-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-rose-600 to-pink-600 border border-rose-400/30 text-white flex items-center justify-center shadow-lg shadow-rose-500/25">
                  <ReceiptIcon className="w-7 h-7" />
                </div>
                <span className="absolute -bottom-1 -right-1 flex h-4 w-4">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-rose-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-4 w-4 bg-rose-500 border-2 border-slate-950"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="text-[10px] font-extrabold tracking-widest text-rose-400 uppercase bg-rose-500/10 px-2.5 py-0.5 rounded-md border border-rose-500/20">
                    FINANZAS & TESORERÍA · GASTOS OPERATIVOS (OPEX) & FONDOS FIJOS
                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-pink-500/20 text-pink-300 border border-pink-500/30">
                    <span className="w-1.5 h-1.5 rounded-full bg-rose-400 animate-pulse" />
                    {expenses.length} Comprobantes Registrados
                  </span>
                </div>
                <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                  Gastos Operativos & Fondos Fijos
                </h1>
                <p className="text-xs text-slate-400 font-medium mt-0.5">
                  Rendición de comprobantes por departamento (Carnicería, Panadería, Limpieza), autorización de desembolsos y arqueos de caja chica
                </p>
              </div>
            </div>

            {/* Micro pills de estado */}
            <div className="flex items-center gap-2.5 pt-1 text-[11px] text-slate-300 flex-wrap">
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono">
                🏢 Extra Supermercado (Central)
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-rose-300">
                💸 {dashboard ? formatPYG(dashboard.total_periodo) : "—"} ejecutado
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-emerald-400">
                🐷 {formatPYG(totalFondosSaldoActual)} disponible en cajas chicas
              </span>
            </div>
          </div>

          <div className="flex items-center gap-3 self-start lg:self-auto flex-wrap">
            <button
              onClick={() => fetchAll(true)}
              disabled={loading}
              title="Refrescar catálogo y comprobantes"
              className="px-3.5 py-2.5 rounded-xl bg-slate-800/80 hover:bg-slate-700/80 border border-slate-700/60 text-slate-300 text-xs font-bold transition flex items-center gap-2"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin text-rose-400" : ""}`} />
              <span className="hidden sm:inline">Refrescar</span>
            </button>
            <button
              onClick={handleOpenCreate}
              className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-rose-600 to-pink-600 hover:from-rose-500 hover:to-pink-500 text-white text-xs font-extrabold transition flex items-center gap-2 shadow-lg shadow-rose-500/25"
            >
              <Plus className="w-4 h-4" />
              <span>Registrar Gasto</span>
            </button>
          </div>
        </div>

        {/* 📊 BARRA DE KPIS EJECUTIVOS */}
        <div className="grid grid-cols-2 sm:grid-cols-2 lg:grid-cols-4 gap-4 mt-6 pt-6 border-t border-slate-800/80">
          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Gasto Total (30d)</span>
              <DollarSign className="w-4 h-4 text-rose-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-rose-400">
              {dashboard ? formatPYG(dashboard.total_periodo) : "—"}
            </p>
            <div className="flex items-center gap-2 text-xs">
              {dashboard?.variacion_pct !== null && dashboard?.variacion_pct !== undefined ? (
                <span className={`flex items-center font-bold font-mono ${dashboard.variacion_pct > 0 ? "text-rose-400" : "text-emerald-400"}`}>
                  {dashboard.variacion_pct > 0 ? <TrendingUp className="w-3.5 h-3.5 mr-1" /> : <TrendingDown className="w-3.5 h-3.5 mr-1" />}
                  {Math.abs(dashboard.variacion_pct).toFixed(1)}%
                </span>
              ) : null}
              <span className="text-slate-400 text-[11px]">vs período anterior</span>
            </div>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Cajas Chicas (Saldo)</span>
              <PiggyBank className="w-4 h-4 text-emerald-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-emerald-400">
              {formatPYG(totalFondosSaldoActual)}
            </p>
            <p className="text-[11px] text-slate-400 font-mono">
              de {formatPYG(totalFondosAutorizado)} autorizados ({totalFondosAutorizado > 0 ? ((totalFondosSaldoActual / totalFondosAutorizado) * 100).toFixed(0) : 0}% disp.)
            </p>
          </div>

          <button
            onClick={() => { setTab("list"); setFilterEstado("pendiente") }}
            className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-amber-500/40 hover:border-amber-400 hover:bg-amber-950/20 transition-all text-left w-full cursor-pointer"
          >
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Por Autorizar (Mes)</span>
              <AlertTriangle className="w-4 h-4 text-amber-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-amber-400">
              {formatPYG(totalPendienteMonto)}
            </p>
            <p className="text-[11px] text-amber-400 font-bold font-mono">
              {gastosPendientes.length} comprobante(s) en espera
            </p>
            <p className="text-[10px] text-amber-500/70 mt-1">▶ Click para ver y aprobar</p>
          </button>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Arqueos Pendientes</span>
              <Scale className="w-4 h-4 text-indigo-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-indigo-300">
              {pendingCounts.length}
            </p>
            <p className="text-[11px] text-slate-400">
              {pendingCounts.some(c => c.requiere_revision) ? (
                <span className="text-rose-400 font-bold flex items-center gap-1">
                  <AlertCircle className="w-3.5 h-3.5" /> Hay arqueos con desvío
                </span>
              ) : (
                <span className="text-emerald-400 font-semibold flex items-center gap-1">
                  <CheckCircle2 className="w-3.5 h-3.5" /> Fondos balanceados
                </span>
              )}
            </p>
          </div>
        </div>
      </div>

      {/* 🧭 NAVEGACIÓN GLASSMORPHISM POR PESTAÑAS */}
      <div className="bg-slate-100 dark:bg-slate-800/80 backdrop-blur-md p-1.5 rounded-2xl border border-slate-200 dark:border-slate-700/80 flex flex-wrap gap-1.5 shadow-sm">
        {[
          { k: "dashboard" as Tab, l: "Torre de Control", i: BarChart3 },
          { k: "fondos" as Tab, l: "Fondos Fijos (Caja Chica)", i: PiggyBank, count: funds.length },
          { k: "rendiciones" as Tab, l: "Rendiciones & Reposición", i: FileCheck, count: rendiciones.filter(r => r.estado === "presentada").length },
          { k: "list" as Tab, l: "Comprobantes de Gasto", i: ReceiptIcon, count: expenses.length },
          { k: "arqueos" as Tab, l: "Auditoría de Arqueos", i: Scale, count: pendingCounts.length },
          { k: "sectores" as Tab, l: "Centros de Costo", i: Layers, count: costCenters.length },
          { k: "categories" as Tab, l: "Categorías", i: Wallet, count: categories.length },
          { k: "reportes" as Tab, l: "Centro de Reportes", i: FileSpreadsheet },
        ].map((t) => {
          const Icon = t.i
          const active = tab === t.k
          return (
            <button
              key={t.k}
              onClick={() => setTab(t.k)}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold whitespace-nowrap transition-all ${
                active
                  ? "bg-white dark:bg-slate-900 text-rose-600 dark:text-rose-400 shadow-sm ring-1 ring-slate-200 dark:ring-slate-700 font-extrabold"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-white/50 dark:hover:bg-slate-800"
              }`}
            >
              <Icon className="w-4 h-4" />
              <span>{t.l}</span>
              {t.count !== undefined && t.count > 0 && (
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

      {/* CONTENIDO DE TABS */}
      {loading && !dashboard ? (
        <div className="flex justify-center py-16">
          <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
        </div>
      ) : (
        <>
          {/* TAB 1: DASHBOARD & PRESUPUESTOS */}
          {tab === "dashboard" && dashboard && (
            <div className="space-y-6">
              {/* Alertas Inteligentes & Sugerencias */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* Reglas automáticas */}
                <div className="card p-5 bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60 space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                      <ShieldAlert className="w-4 h-4 text-amber-500" /> Alertas Automáticas de Gasto
                    </h3>
                    <span className="text-[10px] text-gray-400 font-medium">Reglas de Control Interno</span>
                  </div>
                  <div className="space-y-2.5">
                    {dashboard.sugerencias.map((s, i) => (
                      <div key={i} className="flex gap-3 p-3 rounded-xl bg-amber-50/70 dark:bg-amber-900/10 border border-amber-200 dark:border-amber-900/30">
                        <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                        <div>
                          <p className="text-xs font-bold text-gray-900 dark:text-white">{s.titulo}</p>
                          <p className="text-[11px] text-gray-600 dark:text-gray-300 mt-0.5">{s.detalle}</p>
                        </div>
                      </div>
                    ))}
                    {dashboard.sugerencias.length === 0 && (
                      <div className="p-6 text-center text-xs text-gray-400">
                        <CheckCircle2 className="w-6 h-6 text-emerald-500 mx-auto mb-1 opacity-70" />
                        Sin desvíos detectados. Los gastos se encuentran dentro de las tolerancias.
                      </div>
                    )}
                  </div>
                </div>

                {/* Recomendaciones Gerente Financiero IA */}
                <div className="card p-5 bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60 space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                      <Sparkles className="w-4 h-4 text-indigo-500" /> Diagnóstico del Finance Agent IA
                    </h3>
                    <button
                      onClick={handleAnalyze}
                      disabled={analyzing}
                      className="px-3 py-1 text-xs font-semibold rounded-lg bg-indigo-50 text-indigo-600 dark:bg-indigo-900/30 dark:text-indigo-300 hover:bg-indigo-100 flex items-center gap-1.5 transition-colors"
                    >
                      {analyzing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
                      {analyzing ? "Analizando..." : "Ejecutar Diagnóstico"}
                    </button>
                  </div>
                  <div className="space-y-2.5 max-h-72 overflow-y-auto pr-1">
                    {recommendations.map(r => (
                      <div key={r.id} className="p-3 rounded-xl bg-indigo-50/50 dark:bg-indigo-950/20 border border-indigo-100 dark:border-indigo-900/30 space-y-2">
                        <div className="flex items-start justify-between gap-2">
                          <p className="text-xs font-bold text-gray-900 dark:text-white">{r.titulo}</p>
                          {r.monto_relacionado && (
                            <span className="text-[11px] font-bold text-indigo-600 dark:text-indigo-400 shrink-0">
                              {r.monto_relacionado}
                            </span>
                          )}
                        </div>
                        <p className="text-[11px] text-gray-600 dark:text-gray-300">{r.descripcion}</p>
                        {r.status === "pending" ? (
                          <div className="flex gap-2 pt-1">
                            <button
                              onClick={() => handleDecideRecommendation(r.id, true)}
                              className="px-2.5 py-1 rounded text-[11px] font-bold bg-emerald-600 text-white hover:bg-emerald-700 flex items-center gap-1"
                            >
                              <ThumbsUp className="w-3 h-3" /> Aplicar
                            </button>
                            <button
                              onClick={() => handleDecideRecommendation(r.id, false)}
                              className="px-2.5 py-1 rounded text-[11px] font-semibold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-700"
                            >
                              Descartar
                            </button>
                          </div>
                        ) : (
                          <span className={`inline-block text-[10px] font-bold px-2 py-0.5 rounded-full ${
                            r.status === "approved" ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-500"
                          }`}>
                            {r.status === "approved" ? "Aprobada por Gerencia" : "Descartada"}
                          </span>
                        )}
                      </div>
                    ))}
                    {recommendations.length === 0 && (
                      <div className="p-6 text-center text-xs text-gray-400">
                        Presioná "Ejecutar Diagnóstico" para que la IA evalúe oportunidades de reducción de costos y desvíos de caja chica.
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Consumo Presupuestario por Sector y Categoría */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* Por Sector / Centro de Costo */}
                <div className="card p-5 bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60">
                  <div className="flex items-center justify-between mb-4">
                    <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                      <Layers className="w-4 h-4 text-indigo-600" /> Distribución por Sector Operativo
                    </h3>
                    <span className="text-[10px] text-gray-400 font-medium">Directo + Prorrateo Global</span>
                  </div>
                  <div className="space-y-3.5 max-h-80 overflow-y-auto pr-1">
                    {dashboard.por_sector.map((s, i) => (
                      <div key={i} className="space-y-1">
                        <div className="flex justify-between text-xs font-semibold">
                          <span className="text-gray-800 dark:text-gray-200">{s.nombre}</span>
                          <span className="text-gray-900 dark:text-white font-mono">{formatPYG(s.total)}</span>
                        </div>
                        <div className="h-2 bg-slate-100 dark:bg-slate-700 rounded-full overflow-hidden flex">
                          <div
                            className="h-full bg-indigo-600 rounded-l-full"
                            style={{ width: `${(s.directo / maxSector) * 100}%` }}
                            title={`Directo: ${formatPYG(s.directo)}`}
                          />
                          <div
                            className="h-full bg-indigo-300 dark:bg-indigo-400/50 rounded-r-full"
                            style={{ width: `${(s.prorrateado / maxSector) * 100}%` }}
                            title={`Prorrateado: ${formatPYG(s.prorrateado)}`}
                          />
                        </div>
                        <div className="flex justify-between text-[10px] text-gray-400">
                          <span>Directo: {formatPYG(s.directo)}</span>
                          <span>Prorrateado: {formatPYG(s.prorrateado)}</span>
                        </div>
                      </div>
                    ))}
                    {dashboard.por_sector.length === 0 && (
                      <p className="text-center py-6 text-xs text-gray-400">Sin centros de costo asignados</p>
                    )}
                  </div>
                </div>

                {/* Por Categoría vs Presupuesto */}
                <div className="card p-5 bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60">
                  <div className="flex items-center justify-between mb-4">
                    <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                      <Wallet className="w-4 h-4 text-emerald-600" /> Control Presupuestario por Categoría
                    </h3>
                    <span className="text-[10px] text-gray-400 font-medium">Límite Mensual</span>
                  </div>
                  <div className="space-y-3.5 max-h-80 overflow-y-auto pr-1">
                    {dashboard.por_categoria.map((c, i) => {
                      const pct = c.pct_usado || 0
                      const isOver = c.sobre_presupuesto || pct > 100
                      return (
                        <div key={i} className="space-y-1">
                          <div className="flex justify-between text-xs font-semibold">
                            <span className={isOver ? "text-red-600 font-bold" : "text-gray-800 dark:text-gray-200"}>
                              {c.nombre}
                            </span>
                            <span className="text-gray-900 dark:text-white font-mono">{formatPYG(c.total)}</span>
                          </div>
                          {c.presupuesto_prorateado !== null && (
                            <>
                              <div className="h-2 bg-slate-100 dark:bg-slate-700 rounded-full overflow-hidden">
                                <div
                                  className={`h-full rounded-full transition-all ${
                                    isOver ? "bg-red-500" : pct > 80 ? "bg-amber-500" : "bg-emerald-500"
                                  }`}
                                  style={{ width: `${Math.min(pct, 100)}%` }}
                                />
                              </div>
                              <div className="flex justify-between text-[10px]">
                                <span className={isOver ? "text-red-500 font-bold" : "text-gray-400"}>
                                  {pct.toFixed(0)}% ejecutado
                                </span>
                                <span className="text-gray-400">
                                  Límite: {formatPYG(c.presupuesto_prorateado)}
                                </span>
                              </div>
                            </>
                          )}
                        </div>
                      )
                    })}
                    {dashboard.por_categoria.length === 0 && (
                      <p className="text-center py-6 text-xs text-gray-400">Sin gastos categorizados en el período</p>
                    )}
                  </div>
                </div>
              </div>

              {/* Tendencia Mensual */}
              <div className="card p-5 bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60">
                <div className="flex items-center justify-between mb-4">
                  <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                    <BarChart3 className="w-4 h-4 text-indigo-600" /> Evolución Mensual de Egresos Operativos
                  </h3>
                  <span className="text-[10px] text-gray-400 font-medium">Histórico últimos 6 meses</span>
                </div>
                <div className="flex items-end gap-4 h-36 pt-4">
                  {dashboard.tendencia_mensual.map((t, i) => (
                    <div key={i} className="flex-1 flex flex-col items-center gap-2 h-full justify-end group">
                      <div className="text-[10px] font-mono font-bold text-gray-600 dark:text-gray-300 opacity-0 group-hover:opacity-100 transition-opacity">
                        {formatPYG(t.total)}
                      </div>
                      <div
                        className="w-full bg-indigo-500/20 group-hover:bg-indigo-600 rounded-t-lg transition-all duration-300 relative"
                        style={{ height: `${(t.total / maxTendencia) * 85}%`, minHeight: "6px" }}
                      />
                      <span className="text-[11px] font-bold text-gray-500 uppercase">{t.mes.slice(5)}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: FONDOS FIJOS (CAJAS CHICAS) */}
          {tab === "fondos" && (
            <div className="space-y-6">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-white dark:bg-slate-800/80 p-5 rounded-2xl border border-slate-200 dark:border-slate-700/60">
                <div>
                  <h3 className="text-base font-bold text-gray-900 dark:text-white">Cajas Chicas y Fondos Fijos Descentralizados</h3>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
                    Cada fondo opera como una caja autónoma con custodio responsable, límite autorizado y reposición respaldada por comprobantes.
                  </p>
                </div>
                <button
                  onClick={() => {
                    setFundForm({
                      nombre: "",
                      monto_autorizado: "",
                      custodio_id: user?.id || "",
                      cost_center_id: "",
                      monto_maximo_por_gasto: "",
                      dotacion_inicial: false,
                      medio_dotacion: "EFECTIVO_BOVEDA",
                      caja_boveda_id: "",
                      bank_account_id: "",
                    })
                    setShowFundForm(true)
                  }}
                  className="btn-primary text-xs flex items-center gap-2 shrink-0"
                >
                  <Plus className="w-4 h-4" /> Crear Nuevo Fondo
                </button>
              </div>

              {/* Grid de Fondos */}
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
                {funds.map(f => {
                  const pctUsado = f.monto_autorizado > 0 ? ((f.monto_autorizado - f.saldo_actual) / f.monto_autorizado) * 100 : 0
                  const isCritico = f.monto_autorizado > 0 && f.saldo_actual / f.monto_autorizado < 0.2
                  return (
                    <div
                      key={f.id}
                      className="card p-5 bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60 flex flex-col justify-between hover:shadow-md transition-shadow"
                    >
                      <div>
                        <div className="flex items-start justify-between gap-2 mb-2">
                          <div className="flex items-center gap-2">
                            <div className="p-2 rounded-xl bg-indigo-50 dark:bg-indigo-900/30 text-indigo-600 dark:text-indigo-300">
                              <PiggyBank className="w-5 h-5" />
                            </div>
                            <div>
                              <h4 className="font-bold text-sm text-gray-900 dark:text-white">{f.nombre}</h4>
                              <p className="text-[11px] text-gray-400 flex items-center gap-1 mt-0.5">
                                <UserCircle2 className="w-3.5 h-3.5" />
                                {f.custodio_nombre || "Custodio no asignado"}
                              </p>
                            </div>
                          </div>
                          <div className="flex items-center gap-1">
                            {!f.activo && (
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-slate-100 text-slate-500">
                                Inactivo
                              </span>
                            )}
                            <button
                              type="button"
                              onClick={() => handleOpenEditFund(f)}
                              className="p-1.5 rounded-lg text-slate-400 hover:text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-950/40 dark:hover:text-indigo-300 transition"
                              title="Editar parámetros del fondo (monto autorizado, custodio, etc.)"
                            >
                              <Pencil className="w-4 h-4" />
                            </button>
                          </div>
                        </div>

                        {/* Etiquetas de Sector y Límite */}
                        <div className="flex flex-wrap gap-1.5 mt-2">
                          {f.cost_center_nombre && (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-semibold bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">
                              <Layers className="w-3 h-3" /> {f.cost_center_nombre}
                            </span>
                          )}
                          {f.monto_maximo_por_gasto && (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-semibold bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300">
                              Máx/gasto: {formatPYG(f.monto_maximo_por_gasto)}
                            </span>
                          )}
                        </div>

                        {/* Saldos */}
                        <div className="mt-4 p-3.5 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-100 dark:border-slate-800 space-y-2">
                          <div className="flex justify-between items-baseline">
                            <span className="text-[11px] font-semibold text-gray-500">Saldo Disponible:</span>
                            <span className={`text-lg font-black font-mono ${isCritico ? "text-red-600" : "text-emerald-600 dark:text-emerald-400"}`}>
                              {formatPYG(f.saldo_actual)}
                            </span>
                          </div>
                          <div className="flex justify-between text-[11px] text-gray-400">
                            <span>Límite Autorizado:</span>
                            <span className="font-mono font-semibold">{formatPYG(f.monto_autorizado)}</span>
                          </div>
                          <div className="h-2 bg-slate-200 dark:bg-slate-700 rounded-full overflow-hidden">
                            <div
                              className={`h-full rounded-full transition-all ${isCritico ? "bg-red-500" : "bg-indigo-600"}`}
                              style={{ width: `${Math.min(100 - pctUsado, 100)}%` }}
                            />
                          </div>
                          {isCritico && (
                            <p className="text-[10px] text-red-500 font-bold flex items-center gap-1 pt-0.5">
                              <AlertTriangle className="w-3 h-3" /> Saldo crítico ({((f.saldo_actual / f.monto_autorizado) * 100).toFixed(0)}% restante)
                            </p>
                          )}
                        </div>
                      </div>

                      {/* Botones de Acción */}
                      <div className="mt-4 pt-3 border-t border-slate-100 dark:border-slate-700/60 grid grid-cols-2 sm:grid-cols-4 gap-1.5">
                        <button
                          onClick={() => {
                            setRendicionCreateInitialFundId(f.id)
                            setRendicionCreateInitialExpenseIds([])
                            setShowCreateRendicionModal(true)
                          }}
                          className="btn-primary py-1.5 px-2 text-xs flex items-center justify-center gap-1 col-span-2 sm:col-span-1"
                          title="Rendir comprobantes y solicitar reposición"
                        >
                          <FileCheck className="w-3.5 h-3.5" /> Rendir
                        </button>
                        <button
                          onClick={() => handleOpenReplenish(f)}
                          className="px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-100 dark:hover:bg-emerald-900/40 flex items-center justify-center gap-1 transition-colors"
                          title="Reponer fondos desde banco o tesorería"
                        >
                          <Landmark className="w-3.5 h-3.5" /> Reponer
                        </button>
                        <button
                          onClick={() => handleOpenCount(f)}
                          className="px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 dark:bg-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-200 dark:hover:bg-slate-600 flex items-center justify-center gap-1 transition-colors"
                          title="Registrar arqueo de caja"
                        >
                          <ClipboardCheck className="w-3.5 h-3.5" /> Arqueo
                        </button>
                        <button
                          onClick={() => setSelectedFundForDetail(f)}
                          className="px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-slate-100 dark:bg-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-200 dark:hover:bg-slate-600 flex items-center justify-center gap-1 transition-colors"
                          title="Ver comprobantes y movimientos del fondo"
                        >
                          <FileText className="w-3.5 h-3.5" /> Detalle
                        </button>
                      </div>
                    </div>
                  )
                })}
                {funds.length === 0 && (
                  <div className="col-span-full card p-12 text-center text-gray-400 bg-white dark:bg-slate-800/80">
                    <PiggyBank className="w-10 h-10 mx-auto mb-2 opacity-50 text-indigo-500" />
                    <p className="font-bold text-sm text-gray-700 dark:text-gray-200">No hay fondos fijos configurados</p>
                    <p className="text-xs mt-1">Creá una caja chica para comenzar a registrar comprobantes y rendiciones por sector.</p>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* TAB 3: RENDICIONES DE CUENTAS & REPOSICIÓN */}
          {tab === "rendiciones" && (
            <div className="space-y-6">
              {/* Encabezado y Acción */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-white dark:bg-slate-800/80 p-5 rounded-2xl border border-slate-200 dark:border-slate-700/60 shadow-sm">
                <div>
                  <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                    <FileCheck className="w-5 h-5 text-indigo-600" />
                    Rendiciones de Cuentas & Reposición de Fondos Fijos
                  </h3>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
                    Proceso formal: El custodio agrupa comprobantes y declara efectivo remanente. Tesorería audita ítem por ítem con validación antifraude y repone desde Bóveda o Banco.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => {
                      setRendicionCreateInitialFundId(funds[0]?.id || "")
                      setShowCreateRendicionModal(true)
                    }}
                    className="btn-primary text-xs flex items-center gap-2 shrink-0 px-4 py-2.5 shadow-sm"
                  >
                    <Plus className="w-4 h-4" /> Nueva Rendición
                  </button>
                </div>
              </div>

              {/* Filtros de Rendiciones */}
              <div className="card p-4 bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60 shadow-sm">
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label className="text-[11px] font-bold text-slate-500 block mb-1">Filtrar por Fondo Fijo</label>
                    <select
                      className="input-field w-full text-xs"
                      value={filterRendicionFund}
                      onChange={e => setFilterRendicionFund(e.target.value)}
                    >
                      <option value="">Todos los Fondos Fijos ({funds.length})</option>
                      {funds.map(f => (
                        <option key={f.id} value={f.id}>{f.nombre}</option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="text-[11px] font-bold text-slate-500 block mb-1">Estado de Auditoría</label>
                    <select
                      className="input-field w-full text-xs"
                      value={filterRendicionEstado}
                      onChange={e => setFilterRendicionEstado(e.target.value)}
                    >
                      <option value="">Todos los Estados</option>
                      <option value="presentada">⏳ Presentadas (Pendientes de Auditoría)</option>
                      <option value="en_auditoria">🔍 En Auditoría</option>
                      <option value="aprobada">✓ Aprobadas (Listas p/ Reponer)</option>
                      <option value="repuesta">💎 Repuestas / Cerradas</option>
                      <option value="rechazada">✕ Rechazadas</option>
                    </select>
                  </div>

                  <div className="flex items-end">
                    <button
                      onClick={fetchRendiciones}
                      disabled={loadingRendiciones}
                      className="px-4 py-2 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-200 dark:hover:bg-slate-600 flex items-center justify-center gap-1.5 transition-colors w-full h-[38px]"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${loadingRendiciones ? "animate-spin" : ""}`} />
                      Actualizar Listado
                    </button>
                  </div>
                </div>
              </div>

              {/* Tabla de Rendiciones */}
              {loadingRendiciones ? (
                <div className="flex justify-center py-16">
                  <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
                </div>
              ) : rendiciones.length === 0 ? (
                <div className="card p-12 text-center text-gray-400 bg-white dark:bg-slate-800/80">
                  <FileCheck className="w-12 h-12 mx-auto mb-3 opacity-40 text-indigo-500" />
                  <p className="font-bold text-sm text-gray-700 dark:text-gray-200">No hay rendiciones de cuentas registradas</p>
                  <p className="text-xs mt-1 text-gray-500">
                    Los encargados de fondos fijos pueden generar una rendición agrupando los comprobantes cargados en el sistema.
                  </p>
                </div>
              ) : (
                <div className="card overflow-hidden bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60 shadow-sm">
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 dark:bg-slate-900/60 text-slate-500 border-b border-slate-200 dark:border-slate-700/60 uppercase tracking-wider text-[10px] font-bold">
                        <tr>
                          <th className="py-3 px-4">N° Expediente</th>
                          <th className="py-3 px-4">Fondo / Custodio</th>
                          <th className="py-3 px-4">Fecha Presentación</th>
                          <th className="py-3 px-4 text-center">Comprobantes</th>
                          <th className="py-3 px-4 text-right">Monto Rendido</th>
                          <th className="py-3 px-4 text-right">Arqueo Remanente</th>
                          <th className="py-3 px-4 text-center">Estado</th>
                          <th className="py-3 px-4 text-right">Acciones</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-medium">
                        {rendiciones.map(r => {
                          const f = funds.find(x => x.id === r.fund_id)
                          const dif = r.diferencia_arqueo || 0
                          return (
                            <tr key={r.id} className="hover:bg-slate-50/60 dark:hover:bg-slate-800/40 transition-colors">
                              <td className="py-3 px-4">
                                <div className="flex items-center gap-2">
                                  <span className="font-mono font-bold text-indigo-600 dark:text-indigo-400 bg-indigo-50 dark:bg-indigo-950/50 px-2 py-0.5 rounded">
                                    {r.numero_rendicion}
                                  </span>
                                </div>
                              </td>
                              <td className="py-3 px-4">
                                <div className="font-bold text-gray-900 dark:text-white">{r.fund_nombre || f?.nombre || "Fondo Fijo"}</div>
                                <div className="text-[11px] text-gray-400 flex items-center gap-1">
                                  <UserCircle2 className="w-3 h-3" />
                                  {r.presentado_por_nombre || f?.custodio_nombre || "Custodio"}
                                </div>
                              </td>
                              <td className="py-3 px-4 font-mono text-gray-600 dark:text-gray-300">
                                {r.created_at ? new Date(r.created_at).toLocaleDateString("es-PY") : "—"}
                              </td>
                              <td className="py-3 px-4 text-center">
                                <span className="px-2 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 dark:bg-slate-700 text-slate-700 dark:text-slate-300">
                                  {r.cantidad_comprobantes ?? r.total_comprobantes_presentados ?? 0} comp.
                                </span>
                              </td>
                              <td className="py-3 px-4 text-right font-mono font-bold text-gray-900 dark:text-white">
                                {formatPYG(r.total_presentado ?? r.total_comprobantes_presentados ?? 0)}
                              </td>
                              <td className="py-3 px-4 text-right">
                                <div className="font-mono font-semibold text-slate-700 dark:text-slate-300">
                                  {formatPYG(r.efectivo_remanente_contado)}
                                </div>
                                <div className="text-[10px] mt-0.5">
                                  {dif === 0 ? (
                                    <span className="text-emerald-600 dark:text-emerald-400 font-bold">Cuadrado (0 Gs)</span>
                                  ) : dif < 0 ? (
                                    <span className="text-red-500 font-bold">Faltante {formatPYG(dif)}</span>
                                  ) : (
                                    <span className="text-amber-500 font-bold">Sobrante +{formatPYG(dif)}</span>
                                  )}
                                </div>
                              </td>
                              <td className="py-3 px-4 text-center">
                                {r.estado === "presentada" && (
                                  <span className="px-2.5 py-1 rounded-full text-[10px] font-bold bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-200 dark:border-amber-800 inline-flex items-center gap-1">
                                    <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse"></span>
                                    Pendiente Auditoría
                                  </span>
                                )}
                                {(r.estado === "en_auditoria" || r.estado === "en_revision") && (
                                  <span className="px-2.5 py-1 rounded-full text-[10px] font-bold bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300 border border-blue-200 dark:border-blue-800">
                                    En Auditoría
                                  </span>
                                )}
                                {r.estado === "aprobada" && (
                                  <span className="px-2.5 py-1 rounded-full text-[10px] font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800">
                                    Aprobada p/ Reponer
                                  </span>
                                )}
                                {(r.estado === "repuesta" || r.estado === "pagada") && (
                                  <span className="px-2.5 py-1 rounded-full text-[10px] font-bold bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 inline-flex items-center gap-1">
                                    <Check className="w-3 h-3" /> Repuesta / Cerrada
                                  </span>
                                )}
                                {r.estado === "rechazada" && (
                                  <span className="px-2.5 py-1 rounded-full text-[10px] font-bold bg-rose-50 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300 border border-rose-200 dark:border-rose-800">
                                    Rechazada
                                  </span>
                                )}
                              </td>
                              <td className="py-3 px-4 text-right">
                                <div className="flex items-center justify-end gap-1.5">
                                  <button
                                    onClick={() => setSelectedRendicionForAuditId(r.id)}
                                    className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-indigo-600 hover:bg-indigo-700 text-white flex items-center gap-1 transition-colors shadow-sm"
                                    title="Auditar ítem por ítem o reponer fondos"
                                  >
                                    <FileCheck className="w-3.5 h-3.5" />
                                    {r.estado === "repuesta" || r.estado === "pagada" ? "Ver Expediente" : "Auditar"}
                                  </button>
                                  <button
                                    onClick={() => api.expenses.rendiciones.downloadPdf(r.id, r.numero_rendicion)}
                                    className="p-1.5 rounded-lg text-slate-500 hover:text-slate-900 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-700 transition-colors"
                                    title="Descargar Acta Oficial en PDF con firmas institucionales"
                                  >
                                    <Download className="w-4 h-4" />
                                  </button>
                                </div>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB 3: PLANILLA DE COMPROBANTES DE GASTO */}
          {tab === "list" && (
            <div className="space-y-4">
              {/* Chips de Segmentación por Fondo Fijo / Custodio */}
              <div className="flex items-center gap-2 overflow-x-auto pb-1 text-xs">
                <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider shrink-0 flex items-center gap-1">
                  <PiggyBank className="w-3.5 h-3.5 text-indigo-500" /> Segmento:
                </span>
                <button
                  type="button"
                  onClick={() => setFilterFund("")}
                  className={`px-3 py-1.5 rounded-xl font-bold transition flex items-center gap-1.5 shrink-0 ${
                    filterFund === ""
                      ? "bg-slate-900 text-white dark:bg-white dark:text-slate-900 shadow-sm"
                      : "bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 border border-slate-200 dark:border-slate-700"
                  }`}
                >
                  Todos los Comprobantes
                  <span className="text-[10px] opacity-70">({expenses.length})</span>
                </button>

                {funds.map(f => {
                  const count = expenses.filter(e => e.fund_id === f.id).length
                  const isMine = f.custodio_id === user?.id
                  return (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => setFilterFund(f.id)}
                      className={`px-3 py-1.5 rounded-xl font-bold transition flex items-center gap-1.5 shrink-0 ${
                        filterFund === f.id
                          ? "bg-indigo-600 text-white shadow-sm ring-2 ring-indigo-400/50"
                          : "bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 border border-slate-200 dark:border-slate-700"
                      }`}
                    >
                      <UserCircle2 className="w-3.5 h-3.5 text-indigo-400" />
                      {f.nombre}
                      {isMine && (
                        <span className="text-[9px] px-1.5 py-0.2 rounded-full bg-emerald-500/20 text-emerald-300 border border-emerald-400/40 font-extrabold uppercase">
                          Tu Fondo
                        </span>
                      )}
                      <span className="text-[10px] opacity-70">({count})</span>
                    </button>
                  )
                })}

                <button
                  type="button"
                  onClick={() => setFilterFund("sin_fondo")}
                  className={`px-3 py-1.5 rounded-xl font-bold transition flex items-center gap-1.5 shrink-0 ${
                    filterFund === "sin_fondo"
                      ? "bg-amber-600 text-white shadow-sm ring-2 ring-amber-400/50"
                      : "bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 border border-slate-200 dark:border-slate-700"
                  }`}
                >
                  <Building2 className="w-3.5 h-3.5 text-amber-500" />
                  Gastos Generales / Banco (Sin Fondo Fijo)
                  <span className="text-[10px] opacity-70">
                    ({expenses.filter(e => !e.fund_id).length})
                  </span>
                </button>

                {/* 🌟 ACCESO RÁPIDO: ANTICIPOS Y PRÉSTAMOS SUELDOK PENDIENTES */}
                <button
                  type="button"
                  onClick={() => setShowSueldokModal(true)}
                  className="px-3 py-1.5 rounded-xl font-extrabold transition flex items-center gap-2 shrink-0 bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-500 hover:to-indigo-500 text-white shadow-sm ring-2 ring-blue-400/40 animate-pulse"
                >
                  <UserCheck className="w-3.5 h-3.5" />
                  <span>SueldOK: Anticipos & Préstamos</span>
                  <span className="px-1.5 py-0.2 rounded-full text-[10px] bg-white text-blue-700 font-black">
                    {sueldokAdvances.filter((a: any) => !a.ya_desembolsado).length} ptes
                  </span>
                </button>
              </div>

              {/* Pestañas de Clasificación Contable */}
              <div className="flex items-center gap-1.5 flex-wrap bg-slate-100/80 dark:bg-slate-900/60 p-1.5 rounded-2xl border border-slate-200 dark:border-slate-800 w-fit">
                {([
                  { id: "todos", label: "Todos", count: expenses.length },
                  { id: "gastos", label: "Gastos Operativos", count: expenses.filter(e => classifyExpenseTab(e) === "gastos").length },
                  { id: "proveedores", label: "Pagos a Proveedores", count: expenses.filter(e => classifyExpenseTab(e) === "proveedores").length },
                  { id: "anticipos", label: "Anticipos de Sueldo", count: expenses.filter(e => classifyExpenseTab(e) === "anticipos").length },
                ] as const).map(t => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setNaturalezaTab(t.id)}
                    className={`px-3 py-1.5 rounded-xl text-xs font-bold transition flex items-center gap-1.5 ${
                      naturalezaTab === t.id
                        ? "bg-white dark:bg-slate-800 text-indigo-700 dark:text-indigo-300 shadow-sm border border-slate-200 dark:border-slate-700"
                        : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
                    }`}
                  >
                    <span>{t.label}</span>
                    <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-slate-200/70 dark:bg-slate-700/70 font-mono">
                      {t.count}
                    </span>
                  </button>
                ))}
              </div>

              {/* Barra de Filtros */}
              <div className="card p-4 bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60 space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-7 gap-3 items-center">
                  {/* Buscador General */}
                  <div className="relative sm:col-span-2">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                    <input
                      className="input-field pl-9 pr-7 text-xs w-full"
                      placeholder="Buscar por concepto, proveedor, factura o monto..."
                      value={search}
                      onChange={e => setSearch(e.target.value)}
                    />
                    {search && (
                      <button
                        type="button"
                        onClick={() => setSearch("")}
                        className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                        title="Limpiar búsqueda"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>

                  {/* Búsqueda Directa por Monto */}
                  <div className="relative">
                    <DollarSign className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-emerald-500" />
                    <input
                      type="text"
                      className="input-field pl-9 pr-7 text-xs w-full font-mono font-medium"
                      placeholder="Monto Gs. (ej: 50.000)"
                      value={filterMonto}
                      onChange={e => setFilterMonto(e.target.value)}
                    />
                    {filterMonto && (
                      <button
                        type="button"
                        onClick={() => setFilterMonto("")}
                        className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                        title="Limpiar filtro de monto"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>

                  {/* Filtro por Naturaleza Económica */}
                  <div>
                    <select
                      className="input-field text-xs w-full font-medium"
                      value={filterNaturaleza}
                      onChange={e => setFilterNaturaleza(e.target.value)}
                    >
                      <option value="">Toda Naturaleza</option>
                      <option value="OPEX_GASTO_OPERATIVO">🏢 Gasto Operativo (OPEX)</option>
                      <option value="CMV_MATERIA_PRIMA">🥖 Materia Prima (Producción)</option>
                      <option value="CMV_REVENTA">📦 Mercadería Reventa (Salón)</option>
                      <option value="CAPEX_ACTIVO_FIJO">🏗️ Activo Fijo / Inversión (CAPEX)</option>
                      <option value="ANTICIPO_PERSONAL">👤 Anticipo al Personal</option>
                      <option value="PASIVO_PERIODO_ANTERIOR">⏳ Pasivo Anterior</option>
                      <option value="GASTO_DIFERIDO_CUOTAS">📅 Póliza / En Cuotas</option>
                    </select>
                  </div>

                  {/* Filtro por Rendición */}
                  <div>
                    <select
                      className="input-field text-xs w-full"
                      value={filterRendicion}
                      onChange={e => setFilterRendicion(e.target.value)}
                    >
                      <option value="">Todas las Rendiciones</option>
                      <option value="sin_rendicion">⚠️ Sin Rendición (Pendientes)</option>
                      <option value="con_rendicion">📄 Asignados a una Rendición</option>
                      {rendiciones.length > 0 && (
                        <optgroup label="Rendiciones Específicas">
                          {rendiciones.map(r => (
                            <option key={r.id} value={r.id}>
                              {r.numero_rendicion} ({r.estado})
                            </option>
                          ))}
                        </optgroup>
                      )}
                    </select>
                  </div>

                  {/* Filtro por Estado */}
                  <div>
                    <select
                      className="input-field text-xs w-full"
                      value={filterEstado}
                      onChange={e => setFilterEstado(e.target.value)}
                    >
                      <option value="">Todos los Estados</option>
                      <option value="pendiente">Pendientes de Aprobación</option>
                      <option value="aprobado">Aprobados (Listos para Pagar)</option>
                      <option value="pagado">Pagados / Liquidados</option>
                      <option value="rechazado">Rechazados</option>
                    </select>
                  </div>

                  {/* Filtro Caja Chica */}
                  <div>
                    <select
                      className="input-field text-xs w-full"
                      value={filterFund}
                      onChange={e => setFilterFund(e.target.value)}
                    >
                      <option value="">Todas las Cajas Chicas</option>
                      {funds.map(f => (
                        <option key={f.id} value={f.id}>
                          {f.nombre} {f.custodio_nombre ? `(${f.custodio_nombre})` : ""}
                        </option>
                      ))}
                      <option value="sin_fondo">🏛️ Gastos Generales / Banco (Sin Caja Chica)</option>
                    </select>
                  </div>
                </div>

                {/* Sub-barra de acciones y filtros activos */}
                <div className="flex flex-col sm:flex-row items-center justify-between gap-2 pt-2 border-t border-slate-100 dark:border-slate-700/60 text-xs">
                  <div className="flex items-center gap-2 text-slate-500 text-[11px] flex-wrap">
                    <span className="font-semibold text-slate-700 dark:text-slate-300">
                      Mostrando {filteredExpenses.length} de {expenses.length} comprobante(s)
                    </span>
                    {(search || filterMonto || filterRendicion || filterEstado || filterFund || filterSector || filterNaturaleza) && (
                      <button
                        type="button"
                        onClick={() => {
                          setSearch("")
                          setFilterMonto("")
                          setFilterRendicion("")
                          setFilterEstado("")
                          setFilterNaturaleza("")
                          setFilterFund("")
                          setFilterSector("")
                        }}
                        className="inline-flex items-center gap-1 text-rose-600 dark:text-rose-400 hover:underline font-bold"
                      >
                        <XCircle className="w-3 h-3" /> Limpiar filtros
                      </button>
                    )}
                  </div>

                  <div className="flex items-center gap-2">
                    <select
                      className="input-field text-xs py-1"
                      value={filterSector}
                      onChange={e => setFilterSector(e.target.value)}
                    >
                      <option value="">Todos los Sectores</option>
                      {costCenters.map(cc => (
                        <option key={cc.id} value={cc.id}>{cc.nombre}</option>
                      ))}
                    </select>

                    {selectedPaidExpenseIds.length > 0 && (
                      <button
                        type="button"
                        onClick={() => {
                          setBatchRevertFundId(funds[0]?.id || "")
                          setBatchRevertMotivo("Reversión masiva para rendición de cuentas")
                          setShowBatchRevertModal(true)
                        }}
                        className="inline-flex items-center justify-center gap-1.5 px-3 py-1.5 bg-amber-600 hover:bg-amber-700 text-white rounded-xl text-xs font-bold transition shadow-sm whitespace-nowrap"
                        title="Revertir gastos seleccionados para habilitarlos en rendición"
                      >
                        <RotateCcw className="w-3.5 h-3.5" />
                        <span>Revertir Lote ({selectedPaidExpenseIds.length})</span>
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={handleDownloadConsolidatedPdf}
                      disabled={downloadingConsolidatedPdf}
                      className="inline-flex items-center justify-center gap-1.5 px-3 py-1.5 bg-slate-900 dark:bg-slate-700 hover:bg-slate-800 text-white rounded-xl text-xs font-bold transition shadow-sm whitespace-nowrap"
                      title="Descargar Reporte Consolidado Analítico de Gastos en PDF"
                    >
                      {downloadingConsolidatedPdf ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin text-white" />
                      ) : (
                        <Download className="w-3.5 h-3.5 text-emerald-400" />
                      )}
                      <span>Reporte PDF</span>
                    </button>
                  </div>
                </div>
              </div>

              {/* Barra de Acciones Masivas para Comprobantes Seleccionados */}
              {selectedTableExpenseIds.length > 0 && (
                <div className="p-3 bg-gradient-to-r from-purple-900 via-indigo-950 to-slate-900 text-white rounded-2xl shadow-xl flex flex-wrap items-center justify-between gap-3 animate-in fade-in slide-in-from-top-2 border border-purple-700/50">
                  <div className="flex items-center gap-3">
                    <span className="px-2.5 py-1 rounded-lg bg-white/10 font-mono font-bold text-xs">
                      {selectedTableExpenseIds.length} comprobante{selectedTableExpenseIds.length > 1 ? "s" : ""} seleccionado{selectedTableExpenseIds.length > 1 ? "s" : ""}
                    </span>
                    <span className="text-xs text-purple-200">
                      Total: <strong className="text-white font-mono text-sm">{formatPYG(selectedTableExpensesTotal)}</strong>
                    </span>
                  </div>

                  <div className="flex items-center gap-2 flex-wrap">
                    {eligibleUnpaidExpenses.length > 0 && (
                      <button
                        type="button"
                        onClick={() => {
                          setBatchDisburseMedio("transferencia")
                          setBatchDisburseBankId(bankAccounts[0]?.id || "")
                          setBatchDisburseFundId(funds[0]?.id || "")
                          setBatchDisburseRef("")
                          setBatchDisburseFecha(getTodayAsuncion())
                          setBatchDisburseNotas("")
                          setShowBatchDisburseModal(true)
                        }}
                        className="inline-flex items-center gap-1.5 px-3.5 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-white rounded-xl text-xs font-bold transition shadow-md"
                      >
                        <Landmark className="w-4 h-4" />
                        <span>Pagar con Transferencia / Banco ({eligibleUnpaidExpenses.length})</span>
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => openReassignModal(expenses.filter(e => selectedTableExpenseIds.includes(e.id)))}
                      className="inline-flex items-center gap-1.5 px-3.5 py-1.5 bg-indigo-500 hover:bg-indigo-400 text-white rounded-xl text-xs font-bold transition shadow-md"
                    >
                      <ArrowRightLeft className="w-4 h-4" />
                      <span>Reasignar Sector / Categoría / Fondo</span>
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        setBatchAssignSearchQuery("")
                        setBatchAssignSelectedInvoice(null)
                        setShowBatchAssignInvoiceModal(true)
                      }}
                      className="inline-flex items-center gap-1.5 px-3.5 py-1.5 bg-purple-500 hover:bg-purple-400 text-white rounded-xl text-xs font-bold transition shadow-md"
                    >
                      <Package className="w-4 h-4" />
                      <span>Asignar Pago a Proveedor (Agrupar en Factura)</span>
                    </button>

                    {eligiblePaidCount > 0 && (
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedPaidExpenseIds(selectedTableExpenseIds.filter(id => {
                            const e = expenses.find(x => x.id === id)
                            return e?.estado === "pagado" && !e?.rendicion_id
                          }))
                          setBatchRevertFundId(funds[0]?.id || "")
                          setBatchRevertMotivo("Reversión masiva para rendición de cuentas")
                          setShowBatchRevertModal(true)
                        }}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-amber-500 hover:bg-amber-400 text-white rounded-xl text-xs font-bold transition shadow-md"
                      >
                        <RotateCcw className="w-4 h-4" />
                        <span>Revertir Pagos ({eligiblePaidCount})</span>
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => setSelectedTableExpenseIds([])}
                      className="px-3 py-1.5 bg-white/10 hover:bg-white/20 text-white rounded-xl text-xs font-semibold transition"
                    >
                      Deseleccionar
                    </button>
                  </div>
                </div>
              )}

              {/* Tabla Enterprise de Gastos */}
              <div className="card p-0 overflow-hidden bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60">
                <div className="overflow-x-auto">
                  <table className="w-full text-left">
                    <thead>
                      <tr className="bg-slate-50 dark:bg-slate-800/90 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-slate-100 dark:border-slate-700">
                        <th className="p-3.5 w-8 text-center">
                          <input
                            type="checkbox"
                            className="rounded border-slate-300 text-purple-600 focus:ring-purple-500 cursor-pointer"
                            checked={
                              filteredExpenses.length > 0 &&
                              filteredExpenses.every(e => selectedTableExpenseIds.includes(e.id))
                            }
                            onChange={(ev) => {
                              const allIds = filteredExpenses.map(e => e.id)
                              if (ev.target.checked) {
                                setSelectedTableExpenseIds(Array.from(new Set([...selectedTableExpenseIds, ...allIds])))
                              } else {
                                setSelectedTableExpenseIds(selectedTableExpenseIds.filter(id => !allIds.includes(id)))
                              }
                            }}
                            title="Seleccionar todos los comprobantes filtrados"
                          />
                        </th>
                        <th className="p-3.5">Fecha</th>
                        <th className="p-3.5">Descripción & Comprobante</th>
                        <th className="p-3.5">Proveedor</th>
                        <th className="p-3.5">Caja Chica</th>
                        <th className="p-3.5">Rendición / Ubicación</th>
                        <th className="p-3.5">Sector</th>
                        <th className="p-3.5">Categoría</th>
                        <th className="p-3.5">Monto Total</th>
                        <th className="p-3.5">Estado</th>
                        <th className="p-3.5 text-right">Acciones</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60 text-xs">
                      {paginatedExpenses.map(e => {
                        const rend = getExpenseRendicion(e)
                        const rendNumero = e.rendicion_numero || rend?.numero_rendicion
                        const rendEstado = e.rendicion_estado || rend?.estado
                        const rendId = e.rendicion_id || rend?.id
                        const rendFecha = e.rendicion_fecha || rend?.fecha_presentacion || rend?.created_at
                        const rendCustodio = rend?.custodio_nombre

                        return (
                          <tr key={e.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
                            <td className="p-3.5 text-center">
                              <input
                                type="checkbox"
                                className="rounded border-slate-300 text-purple-600 focus:ring-purple-500 cursor-pointer"
                                checked={selectedTableExpenseIds.includes(e.id)}
                                onChange={(ev) => {
                                  if (ev.target.checked) {
                                    setSelectedTableExpenseIds(prev => [...prev, e.id])
                                  } else {
                                    setSelectedTableExpenseIds(prev => prev.filter(id => id !== e.id))
                                  }
                                }}
                                title="Seleccionar comprobante para agrupar o gestionar"
                              />
                            </td>
                            <td className="p-3.5 font-mono text-gray-500 whitespace-nowrap">
                              {e.fecha_gasto ? new Date(e.fecha_gasto).toLocaleDateString("es-PY") : "—"}
                            </td>
                            <td className="p-3.5 font-bold text-gray-900 dark:text-white max-w-xs">
                              <div className="flex items-center gap-1.5 flex-wrap">
                                <span>{e.descripcion}</span>
                                {e.naturaleza_economica === "CMV_MATERIA_PRIMA" ? (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[9px] font-extrabold bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-200 border border-amber-300 dark:border-amber-700/60">
                                    <ChefHat className="w-2.5 h-2.5 text-amber-600" /> Materia Prima ({e.production_area || "Panadería"})
                                  </span>
                                ) : e.naturaleza_economica === "CAPEX_ACTIVO_FIJO" || e.es_inversion ? (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[9px] font-extrabold bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200 border border-emerald-300 dark:border-emerald-700/60">
                                    <Sparkles className="w-2.5 h-2.5 text-emerald-600" /> Activo Fijo / CAPEX
                                  </span>
                                ) : e.naturaleza_economica === "CMV_REVENTA" || (!e.naturaleza_economica && e.es_pago_proveedor) ? (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[9px] font-extrabold bg-purple-100 text-purple-700 dark:bg-purple-900/40 dark:text-purple-300 border border-purple-200 dark:border-purple-800">
                                    <Package className="w-2.5 h-2.5" /> Mercaderías Reventa
                                  </span>
                                ) : e.naturaleza_economica === "ANTICIPO_PERSONAL" || e.es_anticipo_sueldo ? (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[9px] font-extrabold bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300 border border-blue-200 dark:border-blue-800">
                                    <UserCheck className="w-2.5 h-2.5" /> Anticipo: {e.employee_nombre || e.proveedor}
                                  </span>
                                ) : e.naturaleza_economica === "PASIVO_PERIODO_ANTERIOR" ? (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[9px] font-extrabold bg-slate-200 text-slate-800 dark:bg-slate-700 dark:text-slate-200 border border-slate-300 dark:border-slate-600">
                                    <History className="w-2.5 h-2.5" /> Pasivo Devengado {e.periodo_devengado || "Ant."}
                                  </span>
                                ) : e.naturaleza_economica === "GASTO_DIFERIDO_CUOTAS" ? (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[9px] font-extrabold bg-indigo-100 text-indigo-800 dark:bg-indigo-900/40 dark:text-indigo-200 border border-indigo-200 dark:border-indigo-800">
                                    <Calendar className="w-2.5 h-2.5" /> Cuota {e.cuota_actual || 1}/{e.total_cuotas || 1}
                                  </span>
                                ) : null}
                              </div>

                              {/* Datos fiscales para ubicar el comprobante físico */}
                              {(e.numero_factura || e.timbrado || e.ruc) && (
                                <div className="flex items-center gap-1.5 text-[10px] text-slate-500 font-mono mt-1 flex-wrap">
                                  {e.tipo_comprobante && (
                                    <span className="uppercase text-[9px] font-bold text-slate-500 bg-slate-100 dark:bg-slate-800 px-1 py-0.5 rounded">
                                      {e.tipo_comprobante.replace("_", " ")}
                                    </span>
                                  )}
                                  {e.numero_factura && (
                                    <span className="text-gray-800 dark:text-gray-200 font-semibold bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 rounded border border-slate-200 dark:border-slate-700">
                                      N° {e.numero_factura}
                                    </span>
                                  )}
                                  {e.timbrado && (
                                    <span className="text-gray-500" title={`Timbrado oficial: ${e.timbrado}`}>
                                      Timb: {e.timbrado}
                                    </span>
                                  )}
                                  {e.ruc && (
                                    <span className="text-gray-500">
                                      RUC: {e.ruc}
                                    </span>
                                  )}
                                </div>
                              )}

                              {e.comprobante_url && (
                                <a
                                  href={e.comprobante_url.startsWith("http") ? e.comprobante_url : `${API_ORIGIN}${e.comprobante_url}`}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="inline-flex items-center gap-1 text-[10px] text-indigo-600 dark:text-indigo-400 hover:underline mt-1 font-semibold"
                                >
                                  <Paperclip className="w-3 h-3" /> Ver Comprobante Adjunto
                                </a>
                              )}
                            </td>
                            <td className="p-3.5 text-gray-600 dark:text-gray-300">
                              {e.proveedor || "—"}
                            </td>
                            <td className="p-3.5">
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-indigo-50 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300">
                                {fundName(e.fund_id)}
                              </span>
                            </td>

                            {/* COLUMNA: Rendición / Ubicación */}
                            <td className="p-3.5">
                              {rendNumero && rendId ? (
                                <div className="space-y-1">
                                  <button
                                    type="button"
                                    onClick={() => setSelectedRendicionForAuditId(rendId)}
                                    className="inline-flex items-center gap-1.5 px-2 py-1 rounded-lg text-[11px] font-mono font-bold bg-indigo-50 hover:bg-indigo-100 dark:bg-indigo-950/60 dark:hover:bg-indigo-900/60 text-indigo-700 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 transition shadow-sm group"
                                    title="Ver expediente y auditoría de esta rendición"
                                  >
                                    <FileText className="w-3.5 h-3.5 text-indigo-500 group-hover:scale-110 transition-transform" />
                                    <span>{rendNumero}</span>
                                  </button>
                                  <div className="flex items-center gap-1.5 flex-wrap">
                                    <span className={`text-[9px] font-extrabold uppercase px-1.5 py-0.5 rounded ${
                                      rendEstado === "aprobada" || rendEstado === "pagada"
                                        ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300"
                                        : rendEstado === "presentada" || rendEstado === "en_revision"
                                        ? "bg-blue-100 text-blue-800 dark:bg-blue-950/50 dark:text-blue-300"
                                        : rendEstado === "rechazada"
                                        ? "bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-300"
                                        : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                                    }`}>
                                      {rendEstado === "pagada" ? "Pagada / Repuesta" : rendEstado || "En Rendición"}
                                    </span>
                                    {rendCustodio && (
                                      <span className="text-[10px] text-gray-500 truncate max-w-[110px]" title={`Custodio: ${rendCustodio}`}>
                                        👤 {rendCustodio}
                                      </span>
                                    )}
                                  </div>
                                  {rendFecha && (
                                    <p className="text-[9px] text-gray-400 font-mono">
                                      {new Date(rendFecha).toLocaleDateString("es-PY")}
                                    </p>
                                  )}
                                </div>
                              ) : (
                                <div className="space-y-0.5">
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-bold bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-800/60">
                                    <AlertCircle className="w-3 h-3 text-amber-500" />
                                    Sin Rendición
                                  </span>
                                  <p className="text-[10px] text-gray-400">
                                    En custodia ({fundName(e.fund_id)})
                                  </p>
                                </div>
                              )}
                            </td>

                            <td className="p-3.5 text-gray-500">
                              {sectorName(e.cost_center_id)}
                            </td>
                            <td className="p-3.5 text-gray-500">
                              {catName(e.category_id)}
                            </td>
                            <td className="p-3.5 font-mono font-bold text-gray-900 dark:text-white whitespace-nowrap">
                              {formatPYG(e.monto)}
                            </td>
                            <td className="p-3.5">
                              <span className={`text-[11px] font-bold px-2.5 py-1 rounded-full ${
                                e.estado === "pagado"
                                  ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300 border border-emerald-200"
                                  : e.estado === "parcial"
                                  ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300 border border-indigo-200"
                                  : e.estado === "aprobado"
                                  ? "bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300 border border-blue-200"
                                  : e.estado === "rechazado"
                                  ? "bg-red-50 text-red-700 dark:bg-red-900/30 dark:text-red-300 border border-red-200"
                                  : "bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300 border border-amber-200"
                              }`}>
                                {e.estado === "pagado"
                                  ? "Pagado"
                                  : e.estado === "parcial"
                                  ? "Pago Parcial"
                                  : e.estado === "aprobado"
                                  ? "Aprobado"
                                  : e.estado === "rechazado"
                                  ? "Rechazado"
                                  : "Pendiente"}
                              </span>
                              {e.forma_pago_resumen && (
                                <p className="text-[10px] text-emerald-600 dark:text-emerald-400 font-medium mt-0.5 truncate max-w-[130px]" title={e.forma_pago_resumen}>
                                  {e.forma_pago_resumen}
                                </p>
                              )}
                              {e.estado === "rechazado" && e.rechazado_motivo && (
                                <p className="text-[10px] text-red-500 mt-1 max-w-[140px] italic">
                                  {e.rechazado_motivo}
                                </p>
                              )}
                            </td>
                            <td className="p-3.5 text-right whitespace-nowrap">
                              <div className="flex items-center justify-end gap-1.5">
                                {/* 0. Botón Editar Comprobante y Reasignar */}
                                {!e.anulado && e.estado !== "anulado" && (
                                  <>
                                    <button
                                      onClick={() => openReassignModal([e])}
                                      title="Reasignar Sector, Categoría, Fondo Fijo o Naturaleza"
                                      className="p-1.5 text-amber-600 hover:bg-amber-50 dark:hover:bg-amber-900/20 rounded-lg transition-colors"
                                    >
                                      <ArrowRightLeft className="w-4 h-4" />
                                    </button>
                                    <button
                                      onClick={() => handleOpenEdit(e)}
                                      title="Editar comprobante de gasto"
                                      className="p-1.5 text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-900/20 rounded-lg transition-colors"
                                    >
                                      <Pencil className="w-4 h-4" />
                                    </button>
                                  </>
                                )}

                                {/* 1. Si está pendiente: Botones de Aprobar y Rechazar */}
                                {e.estado === "pendiente" && (
                                  <>
                                    <button
                                      onClick={() => handleApprove(e.id)}
                                      title="Aprobar comprobante de gasto"
                                      className="p-1.5 text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-900/20 rounded-lg transition-colors"
                                    >
                                      <CheckCircle2 className="w-4 h-4" />
                                    </button>
                                    <button
                                      onClick={() => handleReject(e.id)}
                                      title="Rechazar gasto"
                                      className="p-1.5 text-amber-600 hover:bg-amber-50 dark:hover:bg-amber-900/20 rounded-lg transition-colors"
                                    >
                                      <XCircle className="w-4 h-4" />
                                    </button>
                                  </>
                                )}

                                {/* 2. Si está aprobado o con pago parcial: Botón destacado Pagar / Abonar Cuota */}
                                {(e.estado === "aprobado" || e.estado === "parcial") && (
                                  <button
                                    onClick={() => setPaymentModalExpense(e)}
                                    title={e.estado === "parcial" ? "Abonar cuota / saldo restante del gasto" : "Liquidar gasto y asignar medios de pago"}
                                    className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-bold text-white bg-emerald-600 hover:bg-emerald-700 rounded-lg shadow-sm transition-all"
                                  >
                                    <Wallet className="w-3.5 h-3.5" />
                                    {e.estado === "parcial" ? "Abonar Cuota" : "Pagar"}
                                  </button>
                                )}

                                {/* 2.b Si está pagado: Botón Revertir Pago (para meterlo a Rendición o pagar por InteliMarket) */}
                                {e.estado === "pagado" && !e.rendicion_id && (
                                  <button
                                    onClick={() => {
                                      setRevertModalExpense(e)
                                      setRevertFundId(e.fund_id || "")
                                      setRevertNuevoEstado("aprobado")
                                      setRevertMotivo(e.fund_id ? "Revertir para incluir en Rendición de Cuentas" : "Reversión de desembolso por error de carga")
                                    }}
                                    title="Revertir condición de pagado para habilitar en rendición o pago formal"
                                    className="inline-flex items-center gap-1 px-2 py-1 text-xs font-bold text-amber-700 bg-amber-50 hover:bg-amber-100 border border-amber-300 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-700/60 rounded-lg transition-all"
                                  >
                                    <RotateCcw className="w-3.5 h-3.5 text-amber-600" />
                                    Revertir
                                  </button>
                                )}

                                {/* 3. Si está pagado o aprobado: Botón de Recibo PDF */}
                                {(e.estado === "pagado" || e.estado === "aprobado") && (
                                  <button
                                    onClick={() => handleDownloadReceiptPdf(e.id)}
                                    disabled={downloadingReceiptId === e.id}
                                    title="Descargar Recibo Oficial / Orden de Pago PDF"
                                    className="p-1.5 text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-900/20 rounded-lg transition-colors"
                                  >
                                    {downloadingReceiptId === e.id ? (
                                      <Loader2 className="w-4 h-4 animate-spin text-blue-600" />
                                    ) : (
                                      <Printer className="w-4 h-4" />
                                    )}
                                  </button>
                                )}

                                {/* 4. Anular gasto */}
                                <button
                                  onClick={() => handleVoid(e.id)}
                                  title="Anular gasto"
                                  className="p-1.5 text-red-500 hover:bg-red-50 dark:hover:bg-red-900/20 rounded-lg transition-colors"
                                >
                                  <Ban className="w-4 h-4" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        )
                      })}
                      {filteredExpenses.length === 0 && (
                        <tr>
                          <td colSpan={10} className="text-center py-12 text-gray-400">
                            No se encontraron comprobantes registrados con los filtros aplicados.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>

                {/* Paginación */}
                {filteredExpenses.length > PAGE_SIZE && (
                  <div className="p-4 border-t border-slate-100 dark:border-slate-700/60 flex flex-col sm:flex-row items-center justify-between gap-3 text-xs text-slate-500">
                    <span>
                      Mostrando página <strong className="text-slate-800 dark:text-slate-200">{page + 1}</strong> de <strong className="text-slate-800 dark:text-slate-200">{totalPages}</strong> ({filteredExpenses.length} comprobantes filtrados de {expenses.length} totales)
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setPage(p => Math.max(0, p - 1))}
                        disabled={page === 0}
                        className="btn-outline py-1 px-3 disabled:opacity-40 text-xs font-semibold"
                      >
                        Anterior
                      </button>
                      <span className="font-mono font-bold text-slate-700 dark:text-slate-300 px-1">
                        {page + 1} / {totalPages}
                      </span>
                      <button
                        type="button"
                        onClick={() => setPage(p => Math.min(totalPages - 1, p + 1))}
                        disabled={page + 1 >= totalPages}
                        className="btn-outline py-1 px-3 disabled:opacity-40 text-xs font-semibold"
                      >
                        Siguiente
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* TAB 4: AUDITORÍA DE ARQUEOS */}
          {tab === "arqueos" && (
            <div className="space-y-6">
              <div className="card p-5 bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                      <Scale className="w-5 h-5 text-indigo-600" /> Arqueos de Caja Chica Pendientes de Confirmación
                    </h3>
                    <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
                      Comparativa entre el saldo teórico del sistema y el conteo físico de billetes y monedas.
                    </p>
                  </div>
                </div>

                <div className="space-y-3">
                  {pendingCounts.map(c => {
                    const hasDiff = c.diferencia !== 0
                    return (
                      <div
                        key={c.id}
                        className={`p-4 rounded-xl border flex flex-col md:flex-row md:items-center justify-between gap-4 ${
                          hasDiff
                            ? "bg-amber-50/60 dark:bg-amber-900/10 border-amber-200 dark:border-amber-900/30"
                            : "bg-slate-50 dark:bg-slate-900/40 border-slate-200 dark:border-slate-700"
                        }`}
                      >
                        <div className="space-y-1">
                          <div className="flex items-center gap-2">
                            <span className="font-bold text-sm text-gray-900 dark:text-white">
                              {fundName(c.fund_id)}
                            </span>
                            <span className="text-xs text-gray-400">· Contado por {c.contado_por_nombre || "Auditor"}</span>
                            {c.requiere_revision && (
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-red-100 text-red-700 border border-red-200">
                                Desvío Mayor a Tolerancia
                              </span>
                            )}
                          </div>
                          <div className="flex flex-wrap gap-4 text-xs text-gray-600 dark:text-gray-300 pt-1">
                            <span>Saldo en Sistema: <strong className="font-mono">{formatPYG(c.saldo_esperado)}</strong></span>
                            <span>Monto Contado: <strong className="font-mono">{formatPYG(c.monto_contado)}</strong></span>
                            <span>
                              Diferencia:{" "}
                              <strong className={`font-mono ${c.diferencia === 0 ? "text-emerald-600" : c.diferencia > 0 ? "text-emerald-600" : "text-red-600"}`}>
                                {c.diferencia > 0 ? "+" : ""}{formatPYG(c.diferencia)}
                              </strong>
                            </span>
                          </div>
                          {c.observaciones && (
                            <p className="text-[11px] text-gray-500 italic mt-1">"{c.observaciones}"</p>
                          )}
                        </div>

                        <div className="flex gap-2 shrink-0">
                          <button
                            onClick={() => handleConfirmCount(c, true)}
                            className="btn-primary text-xs px-3 py-1.5"
                          >
                            Confirmar y Ajustar Saldo
                          </button>
                          <button
                            onClick={() => handleConfirmCount(c, false)}
                            className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-300 dark:hover:bg-slate-600 transition-colors"
                          >
                            Confirmar sin Ajustar
                          </button>
                        </div>
                      </div>
                    )
                  })}
                  {pendingCounts.length === 0 && (
                    <div className="p-12 text-center text-gray-400">
                      <CheckCircle2 className="w-8 h-8 text-emerald-500 mx-auto mb-2 opacity-60" />
                      <p className="font-bold text-sm text-gray-700 dark:text-gray-300">Todos los arqueos están al día</p>
                      <p className="text-xs mt-1">No hay diferencias de caja pendientes de revisión por gerencia.</p>
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* TAB 5: CENTROS DE COSTOS & SECTORES */}
          {tab === "sectores" && (
            <div className="space-y-6">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-white dark:bg-slate-800/80 p-5 rounded-2xl border border-slate-200 dark:border-slate-700/60">
                <div>
                  <h3 className="text-base font-bold text-gray-900 dark:text-white">Centros de Costo & Prorrateo de Supermercado</h3>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
                    Definí sectores operativos (Carnicería, Panadería, Frutería) y centros de gasto global que se prorratean automáticamente según su peso.
                  </p>
                </div>
                <button
                  onClick={() => setShowSectorForm(true)}
                  className="btn-primary text-xs flex items-center gap-2 shrink-0"
                >
                  <Plus className="w-4 h-4" /> Nuevo Centro de Costo
                </button>
              </div>

              <div className="card p-0 overflow-hidden bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="bg-slate-50 dark:bg-slate-800/90 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-slate-100 dark:border-slate-700">
                      <th className="p-3.5">Nombre del Centro</th>
                      <th className="p-3.5">Tipo de Imputación</th>
                      <th className="p-3.5">Peso de Prorrateo</th>
                      <th className="p-3.5">Estado</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
                    {costCenters.map(c => (
                      <tr key={c.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/50">
                        <td className="p-3.5 font-bold text-gray-900 dark:text-white">{c.nombre}</td>
                        <td className="p-3.5">
                          <span className={`px-2.5 py-1 rounded-full text-[10px] font-bold ${
                            c.tipo === "global"
                              ? "bg-purple-50 text-purple-700 dark:bg-purple-900/30 dark:text-purple-300"
                              : "bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300"
                          }`}>
                            {c.tipo === "global" ? "Global (Prorratea)" : "Sector Directo"}
                          </span>
                        </td>
                        <td className="p-3.5 font-mono text-gray-500">
                          {c.tipo === "sector" ? `${c.peso_prorateo}x` : "—"}
                        </td>
                        <td className="p-3.5">
                          {c.activo ? (
                            <span className="text-emerald-600 font-bold flex items-center gap-1">
                              <Check className="w-4 h-4" /> Activo
                            </span>
                          ) : (
                            <span className="text-gray-400">Inactivo</span>
                          )}
                        </td>
                      </tr>
                    ))}
                    {costCenters.length === 0 && (
                      <tr>
                        <td colSpan={4} className="text-center py-8 text-gray-400">
                          Sin centros de costo configurados
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* TAB 6: CATEGORÍAS & LÍMITES PRESUPUESTARIOS */}
          {tab === "categories" && (
            <div className="space-y-6">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-white dark:bg-slate-800/80 p-5 rounded-2xl border border-slate-200 dark:border-slate-700/60">
                <div>
                  <h3 className="text-base font-bold text-gray-900 dark:text-white">Categorías de Gasto & Presupuesto Máximo</h3>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
                    Establecé topes de gasto mensual para insumos, mantenimiento, logística, limpieza y servicios.
                  </p>
                </div>
                <button
                  onClick={() => setShowCategoryForm(true)}
                  className="btn-primary text-xs flex items-center gap-2 shrink-0"
                >
                  <Plus className="w-4 h-4" /> Nueva Categoría
                </button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {categories.map(c => (
                  <div key={c.id} className="card p-5 bg-white dark:bg-slate-800/80 border-slate-200 dark:border-slate-700/60 space-y-3">
                    <div className="flex items-center justify-between">
                      <h4 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                        <Tag className="w-4 h-4 text-indigo-600" /> {c.nombre}
                      </h4>
                      {c.presupuesto_mensual && (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">
                          Presupuestada
                        </span>
                      )}
                    </div>
                    {c.descripcion && (
                      <p className="text-xs text-gray-500">{c.descripcion}</p>
                    )}
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-100 dark:border-slate-800 flex justify-between items-baseline">
                      <span className="text-xs text-gray-500 font-medium">Tope Mensual:</span>
                      <span className="text-sm font-bold font-mono text-gray-900 dark:text-white">
                        {c.presupuesto_mensual ? formatPYG(c.presupuesto_mensual) : "Sin Límite"}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* 📊 CENTRO DE REPORTES Y LIQUIDACIÓN DE FONDOS FIJOS */}
          {tab === "reportes" && (
            <div className="space-y-6 animate-in fade-in duration-200">
              {/* Header & Subtítulo Institucional */}
              <div className="bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 p-6 rounded-3xl text-white shadow-xl border border-indigo-500/20 relative overflow-hidden">
                <div className="relative z-10 flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div>
                    <span className="px-3 py-1 rounded-full text-[10px] font-black uppercase tracking-wider bg-indigo-500/20 text-indigo-300 border border-indigo-500/30">
                      Régimen de Fondos Fijos & Contabilidad
                    </span>
                    <h2 className="text-2xl font-black tracking-tight mt-2 flex items-center gap-2.5 text-white">
                      <FileSpreadsheet className="w-7 h-7 text-indigo-400" /> Centro de Reportes y Liquidación de Fondos
                    </h2>
                    <p className="text-xs text-slate-300 mt-1">
                      Auditoría por sector, libro de compras fiscales (DNIT/SET), control de custodias y actas oficiales de rendición.
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <button
                      onClick={() => fetchReportData()}
                      disabled={loadingReport}
                      className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/20 text-white text-xs font-bold transition-all flex items-center gap-1.5 border border-white/10"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${loadingReport ? "animate-spin" : ""}`} /> Actualizar Datos
                    </button>
                  </div>
                </div>
              </div>

              {/* Barra de Filtros y Subpestañas */}
              <div className="bg-white dark:bg-slate-900 p-4 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 dark:border-slate-800 pb-3">
                  {/* Selector de Subreporte */}
                  <div className="flex flex-wrap gap-1.5 p-1 bg-slate-100 dark:bg-slate-800 rounded-xl">
                    {[
                      { id: "sector" as ReportSubTab, label: "Gastos por Sector", icon: Layers },
                      { id: "fondos" as ReportSubTab, label: "Libro de Fondos Fijos", icon: PiggyBank },
                      { id: "fiscal" as ReportSubTab, label: "Libro Fiscal IVA", icon: BookOpen },
                      { id: "rendicion" as ReportSubTab, label: "Rendición y Reposición", icon: FileCheck },
                    ].map(st => {
                      const Icon = st.icon
                      const active = reportSubTab === st.id
                      return (
                        <button
                          key={st.id}
                          onClick={() => setReportSubTab(st.id)}
                          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold transition-all ${
                            active
                              ? "bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 shadow-sm font-extrabold"
                              : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
                          }`}
                        >
                          <Icon className="w-3.5 h-3.5" />
                          <span>{st.label}</span>
                        </button>
                      )
                    })}
                  </div>

                  {/* Selector de Rango de Fechas (Horario Asunción) */}
                  {reportSubTab !== "fondos" && (
                    <div className="flex flex-wrap items-center gap-2">
                      <div className="flex items-center gap-1.5 bg-slate-50 dark:bg-slate-800/80 px-2.5 py-1 rounded-xl border border-slate-200 dark:border-slate-700 text-xs">
                        <Calendar className="w-3.5 h-3.5 text-indigo-600" />
                        <span className="text-[11px] font-bold text-slate-500">Desde:</span>
                        <input
                          type="date"
                          value={repFechaDesde}
                          onChange={e => setRepFechaDesde(e.target.value)}
                          className="bg-transparent text-xs font-mono font-bold text-slate-900 dark:text-white outline-none"
                        />
                        <span className="text-[11px] font-bold text-slate-500 ml-1">Hasta:</span>
                        <input
                          type="date"
                          value={repFechaHasta}
                          onChange={e => setRepFechaHasta(e.target.value)}
                          className="bg-transparent text-xs font-mono font-bold text-slate-900 dark:text-white outline-none"
                        />
                      </div>

                      {/* Botones rápidos de período */}
                      <div className="flex items-center gap-1">
                        <button
                          onClick={() => {
                            const hoy = getTodayAsuncion()
                            setRepFechaDesde(hoy)
                            setRepFechaHasta(hoy)
                          }}
                          className="px-2 py-1 rounded-lg text-[11px] font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                        >
                          Hoy
                        </button>
                        <button
                          onClick={() => {
                            setRepFechaDesde(getStartOfMonthAsuncion())
                            setRepFechaHasta(getTodayAsuncion())
                          }}
                          className="px-2 py-1 rounded-lg text-[11px] font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                        >
                          Este Mes
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                {/* SUBTAB 1: GASTOS POR SECTOR Y CENTRO DE COSTO */}
                {reportSubTab === "sector" && (
                  <div className="space-y-5">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-indigo-50/60 dark:bg-indigo-950/30 p-3.5 rounded-2xl border border-indigo-100 dark:border-indigo-900/50">
                      <div>
                        <h4 className="text-sm font-bold text-indigo-950 dark:text-indigo-200">
                          Informe Consolidado de Gastos por Sector
                        </h4>
                        <p className="text-xs text-indigo-700/80 dark:text-indigo-400">
                          Imputación directa a sectores operativos con prorrateo de gastos globales según peso configurado.
                        </p>
                      </div>
                      <div className="flex items-center gap-2 flex-wrap shrink-0">
                        <button
                          onClick={handleDownloadSectorPdf}
                          disabled={downloadingPdf}
                          className="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold transition-all shadow-md hover:shadow-indigo-500/20 flex items-center justify-center gap-1.5 shrink-0 disabled:opacity-50 cursor-pointer"
                        >
                          {downloadingPdf ? <Loader2 className="w-4 h-4 animate-spin" /> : <Printer className="w-4 h-4" />}
                          Acta PDF Firmada
                        </button>
                        <button
                          onClick={handleDownloadPhysicalAuditPdf}
                          disabled={downloadingPdf}
                          className="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-white text-xs font-bold transition-all border border-slate-700 flex items-center justify-center gap-1.5 shrink-0 disabled:opacity-50 cursor-pointer shadow-xs"
                          title="Descargar Hoja de Punteo y Verificación Física en PDF (Landscape) para cotejo manual con bolígrafo"
                        >
                          <FileText className="w-4 h-4 text-indigo-400" />
                          Hoja Punteo Físico (PDF)
                        </button>
                        <button
                          onClick={handleDownloadPhysicalAuditXlsx}
                          disabled={downloadingPdf}
                          className="px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold transition-all flex items-center justify-center gap-1.5 shrink-0 disabled:opacity-50 cursor-pointer shadow-xs"
                          title="Descargar Hoja de Punteo en Excel con fórmulas y casillas de cotejo"
                        >
                          <FileSpreadsheet className="w-4 h-4 text-white" />
                          Punteo Excel (.xlsx)
                        </button>
                      </div>
                    </div>

                    {loadingReport ? (
                      <div className="flex justify-center py-12">
                        <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
                      </div>
                    ) : reportSectorData ? (
                      <div className="space-y-5">
                        {/* KPI Cards (Clickeables para filtrar comprobantes abajo) */}
                        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                          <button
                            type="button"
                            onClick={() => setReportSectorKpiFilter("all")}
                            className={`p-3.5 rounded-2xl text-left transition-all cursor-pointer border ${
                              reportSectorKpiFilter === "all"
                                ? "bg-slate-100 dark:bg-slate-800 border-slate-400 dark:border-slate-500 ring-2 ring-slate-400/40"
                                : "bg-slate-50 dark:bg-slate-800/60 border-slate-200 dark:border-slate-700 hover:border-slate-300"
                            }`}
                          >
                            <span className="text-[11px] font-bold text-slate-500 uppercase">Total Período</span>
                            <p className="text-lg font-black font-mono text-slate-900 dark:text-white mt-1">
                              {formatPYG(reportSectorData.total_periodo)}
                            </p>
                            <span className="text-[10px] text-slate-400 font-medium">
                              {reportSectorData.total_gastos_count} comprobantes · Click: ver todos
                            </span>
                          </button>

                          <button
                            type="button"
                            onClick={() => setReportSectorKpiFilter(prev => prev === "directo" ? "all" : "directo")}
                            className={`p-3.5 rounded-2xl text-left transition-all cursor-pointer border ${
                              reportSectorKpiFilter === "directo"
                                ? "bg-blue-100/80 dark:bg-blue-950/60 border-blue-500 ring-2 ring-blue-500/40"
                                : "bg-blue-50/50 dark:bg-blue-950/20 border-blue-200 dark:border-blue-800 hover:border-blue-400"
                            }`}
                          >
                            <span className="text-[11px] font-bold text-blue-700 dark:text-blue-300 uppercase">Gasto Directo</span>
                            <p className="text-lg font-black font-mono text-blue-900 dark:text-blue-100 mt-1">
                              {formatPYG(reportSectorData.por_sector?.reduce((acc: number, s: any) => acc + (s.directo || 0), 0) || 0)}
                            </p>
                            <span className="text-[10px] text-blue-600 dark:text-blue-400 font-medium">
                              {reportSectorKpiFilter === "directo" ? "✓ Filtrando directos" : "Click para filtrar directos"}
                            </span>
                          </button>

                          <button
                            type="button"
                            onClick={() => setReportSectorKpiFilter(prev => prev === "prorrateo" ? "all" : "prorrateo")}
                            className={`p-3.5 rounded-2xl text-left transition-all cursor-pointer border ${
                              reportSectorKpiFilter === "prorrateo"
                                ? "bg-emerald-100/80 dark:bg-emerald-950/60 border-emerald-500 ring-2 ring-emerald-500/40"
                                : "bg-emerald-50/50 dark:bg-emerald-950/20 border-emerald-200 dark:border-emerald-800 hover:border-emerald-400"
                            }`}
                          >
                            <span className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300 uppercase">Prorrateo Global</span>
                            <p className="text-lg font-black font-mono text-emerald-900 dark:text-emerald-100 mt-1">
                              {formatPYG(reportSectorData.por_sector?.reduce((acc: number, s: any) => acc + (s.prorrateado || 0), 0) || 0)}
                            </p>
                            <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-medium">
                              {reportSectorKpiFilter === "prorrateo" ? "✓ Filtrando globales" : "Click para filtrar globales"}
                            </span>
                          </button>

                          <button
                            type="button"
                            onClick={() => setReportSectorKpiFilter(prev => prev === "sin_asignar" ? "all" : "sin_asignar")}
                            className={`p-3.5 rounded-2xl text-left transition-all cursor-pointer border ${
                              reportSectorKpiFilter === "sin_asignar"
                                ? "bg-rose-100/80 dark:bg-rose-950/50 border-rose-500 ring-2 ring-rose-500/40"
                                : "bg-slate-50 dark:bg-slate-800/60 border-slate-200 dark:border-slate-700 hover:border-rose-400"
                            }`}
                          >
                            <span className="text-[11px] font-bold text-slate-500 uppercase">Sin Asignar</span>
                            <p className={`text-lg font-black font-mono mt-1 ${reportSectorData.sin_asignar > 0 ? "text-rose-600" : "text-slate-600"}`}>
                              {formatPYG(reportSectorData.sin_asignar)}
                            </p>
                            <span className="text-[10px] text-slate-400 font-medium">
                              {reportSectorKpiFilter === "sin_asignar"
                                ? "✓ Filtrando sin asignar"
                                : reportSectorData.sin_asignar > 0
                                ? "Click para ver y reasignar"
                                : "100% asignado"}
                            </span>
                          </button>
                        </div>

                        {/* Tabla Resumen por Sector */}
                        <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800">
                          <table className="w-full text-left text-xs border-collapse">
                            <thead>
                              <tr className="bg-slate-100/80 dark:bg-slate-800/80 text-slate-600 dark:text-slate-300 font-bold border-b border-slate-200 dark:border-slate-700">
                                <th className="p-3">Sector / Centro de Costo</th>
                                <th className="p-3 text-right">Gasto Directo</th>
                                <th className="p-3 text-right">Prorrateo Global</th>
                                <th className="p-3 text-right">Total Consolidado</th>
                                <th className="p-3 text-center">Participación %</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                              {reportSectorData.por_sector?.map((s: any) => {
                                const pct = reportSectorData.total_periodo > 0 ? (s.total / reportSectorData.total_periodo * 100) : 0
                                const isExpanded = expandedSectorIds.has(s.cost_center_id)
                                const sectorItems = (reportSectorData.detalle_gastos || []).filter((g: any) => g.cost_center_id === s.cost_center_id)
                                return (
                                  <React.Fragment key={s.cost_center_id}>
                                    <tr
                                      onClick={() => {
                                        setExpandedSectorIds(prev => {
                                          const next = new Set(prev)
                                          if (next.has(s.cost_center_id)) next.delete(s.cost_center_id)
                                          else next.add(s.cost_center_id)
                                          return next
                                        })
                                      }}
                                      className={`cursor-pointer transition-colors ${isExpanded ? "bg-indigo-50/60 dark:bg-indigo-950/30" : "hover:bg-slate-50/80 dark:hover:bg-slate-800/40"}`}
                                      title="Click para ver los comprobantes de este sector"
                                    >
                                      <td className="p-3 font-bold text-slate-900 dark:text-white flex items-center gap-2">
                                        <ChevronDown className={`w-3.5 h-3.5 text-slate-400 transition-transform ${isExpanded ? "rotate-0 text-indigo-600" : "-rotate-90"}`} />
                                        <Building2 className="w-3.5 h-3.5 text-indigo-500" />
                                        <span>{s.nombre}</span>
                                        <span className="text-[10px] font-mono font-normal px-1.5 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-500">
                                          {sectorItems.length}
                                        </span>
                                      </td>
                                      <td className="p-3 text-right font-mono text-slate-700 dark:text-slate-300">
                                        {formatPYG(s.directo)}
                                      </td>
                                      <td className="p-3 text-right font-mono text-slate-500">
                                        {formatPYG(s.prorrateado)}
                                      </td>
                                      <td className="p-3 text-right font-mono font-bold text-indigo-600 dark:text-indigo-400">
                                        {formatPYG(s.total)}
                                      </td>
                                      <td className="p-3 text-center">
                                        <div className="flex items-center justify-center gap-2">
                                          <div className="w-16 bg-slate-200 dark:bg-slate-700 rounded-full h-1.5 overflow-hidden">
                                            <div
                                              className="bg-indigo-600 h-1.5 rounded-full"
                                              style={{ width: `${Math.min(pct, 100)}%` }}
                                            />
                                          </div>
                                          <span className="font-mono text-[11px] font-bold text-slate-600 dark:text-slate-300">
                                            {pct.toFixed(1)}%
                                          </span>
                                        </div>
                                      </td>
                                    </tr>

                                    {isExpanded && (
                                      <tr className="bg-slate-50/90 dark:bg-slate-900/70">
                                        <td colSpan={5} className="p-3 pl-8 border-l-4 border-indigo-500">
                                          {sectorItems.length === 0 ? (
                                            <p className="text-[11px] text-slate-500 italic py-1">
                                              Sin comprobantes directos en este sector (su total proviene del prorrateo global de {formatPYG(s.prorrateado)}).
                                            </p>
                                          ) : (
                                            <div className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden bg-white dark:bg-slate-900">
                                              <table className="w-full text-left text-[11px] border-collapse">
                                                <thead className="bg-slate-100/80 dark:bg-slate-800/80 text-slate-500 font-bold">
                                                  <tr>
                                                    <th className="p-2">Fecha</th>
                                                    <th className="p-2">Concepto</th>
                                                    <th className="p-2">Proveedor</th>
                                                    <th className="p-2">Fondo Fijo</th>
                                                    <th className="p-2 text-right">Monto</th>
                                                    <th className="p-2 text-right">Acciones</th>
                                                  </tr>
                                                </thead>
                                                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                                  {sectorItems.map((g: any) => (
                                                    <tr key={g.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                                                      <td className="p-2 font-mono text-slate-500 whitespace-nowrap">{g.fecha_gasto}</td>
                                                      <td className="p-2 text-slate-800 dark:text-slate-200 max-w-xs truncate">{g.descripcion}</td>
                                                      <td className="p-2 text-slate-500">{g.proveedor || "—"}</td>
                                                      <td className="p-2 text-slate-500">{g.fund_nombre || "Caja Chica"}</td>
                                                      <td className="p-2 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">{formatPYG(g.monto)}</td>
                                                      <td className="p-2 text-right whitespace-nowrap">
                                                        <div className="inline-flex items-center gap-1">
                                                          <button
                                                            type="button"
                                                            onClick={ev => { ev.stopPropagation(); openReassignModal([expenses.find(x => x.id === g.id) || g]) }}
                                                            title="Reasignar Sector, Categoría, Fondo o Naturaleza"
                                                            className="p-1 text-amber-600 hover:bg-amber-50 dark:hover:bg-amber-900/20 rounded"
                                                          >
                                                            <ArrowRightLeft className="w-3.5 h-3.5" />
                                                          </button>
                                                          <button
                                                            type="button"
                                                            onClick={ev => {
                                                              ev.stopPropagation()
                                                              const full = expenses.find(x => x.id === g.id)
                                                              if (full) handleOpenEdit(full)
                                                            }}
                                                            title="Editar comprobante completo"
                                                            className="p-1 text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-900/20 rounded"
                                                          >
                                                            <Pencil className="w-3.5 h-3.5" />
                                                          </button>
                                                        </div>
                                                      </td>
                                                    </tr>
                                                  ))}
                                                </tbody>
                                              </table>
                                              {s.prorrateado > 0 && (
                                                <div className="px-3 py-1.5 bg-emerald-50/60 dark:bg-emerald-950/30 border-t border-slate-100 dark:border-slate-800 text-[11px] text-emerald-700 dark:text-emerald-300 font-mono flex justify-between">
                                                  <span>+ Prorrateo de Gastos Globales / RRHH</span>
                                                  <strong>{formatPYG(s.prorrateado)}</strong>
                                                </div>
                                              )}
                                            </div>
                                          )}
                                        </td>
                                      </tr>
                                    )}
                                  </React.Fragment>
                                )
                              })}
                            </tbody>
                          </table>
                        </div>

                        {/* Detalle de Comprobantes Recientes */}
                        {reportSectorData.detalle_gastos?.length > 0 && (() => {
                          const detAll = (reportSectorData.detalle_gastos as any[]).filter(g => {
                            if (reportSectorKpiFilter === "directo") return g.sector_tipo === "sector"
                            if (reportSectorKpiFilter === "prorrateo") return g.sector_tipo === "global"
                            if (reportSectorKpiFilter === "sin_asignar") return !g.cost_center_id
                            return true
                          })
                          const detFiltered = reportNaturalezaTab === "todos"
                            ? detAll
                            : detAll.filter(g => classifyExpenseTab(g) === reportNaturalezaTab)
                          return (
                          <div className="space-y-3">
                            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                              <div className="flex items-center gap-2 flex-wrap">
                                <h5 className="text-xs font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider">
                                  Comprobantes Registrados ({detFiltered.length})
                                </h5>
                                {reportSectorKpiFilter !== "all" && (
                                  <button
                                    type="button"
                                    onClick={() => setReportSectorKpiFilter("all")}
                                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-100 text-indigo-800 dark:bg-indigo-900/50 dark:text-indigo-200 hover:bg-indigo-200"
                                  >
                                    <span>
                                      {reportSectorKpiFilter === "directo" ? "Filtro: Gasto Directo" : reportSectorKpiFilter === "prorrateo" ? "Filtro: Prorrateo Global" : "Filtro: Sin Asignar"}
                                    </span>
                                    <X className="w-3 h-3" />
                                  </button>
                                )}
                              </div>
                              <div className="flex items-center gap-1 flex-wrap bg-slate-100 dark:bg-slate-900/60 p-1 rounded-xl border border-slate-200 dark:border-slate-800">
                                {([
                                  { id: "todos", label: "Todos", count: detAll.length },
                                  { id: "gastos", label: "Gastos Operativos", count: detAll.filter(g => classifyExpenseTab(g) === "gastos").length },
                                  { id: "proveedores", label: "Pagos a Proveedores", count: detAll.filter(g => classifyExpenseTab(g) === "proveedores").length },
                                  { id: "anticipos", label: "Anticipos de Sueldo", count: detAll.filter(g => classifyExpenseTab(g) === "anticipos").length },
                                ] as const).map(t => (
                                  <button
                                    key={t.id}
                                    type="button"
                                    onClick={() => setReportNaturalezaTab(t.id)}
                                    className={`px-2.5 py-1 rounded-lg text-[11px] font-bold transition flex items-center gap-1.5 ${
                                      reportNaturalezaTab === t.id
                                        ? "bg-white dark:bg-slate-800 text-indigo-700 dark:text-indigo-300 shadow-sm border border-slate-200 dark:border-slate-700"
                                        : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
                                    }`}
                                  >
                                    <span>{t.label}</span>
                                    <span className="px-1.5 py-0.2 rounded-full text-[10px] bg-slate-200/70 dark:bg-slate-700/70 font-mono">
                                      {t.count}
                                    </span>
                                  </button>
                                ))}
                              </div>
                            </div>
                            <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800 max-h-96">
                              <table className="w-full text-left text-xs border-collapse">
                                <thead className="sticky top-0 bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-bold">
                                  <tr>
                                    <th className="p-2.5">Fecha</th>
                                    <th className="p-2.5">Sector</th>
                                    <th className="p-2.5">Concepto</th>
                                    <th className="p-2.5">Proveedor</th>
                                    <th className="p-2.5">Fondo Fijo</th>
                                    <th className="p-2.5 text-right">Monto</th>
                                    <th className="p-2.5 text-center">Comprobante</th>
                                    <th className="p-2.5 text-right">Acciones</th>
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                                  {detFiltered.map((g: any) => (
                                    <tr key={g.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                                      <td className="p-2.5 font-mono text-[11px] text-slate-500">{g.fecha_gasto}</td>
                                      <td className="p-2.5 font-semibold text-slate-800 dark:text-slate-200">{g.sector_nombre || "—"}</td>
                                      <td className="p-2.5 text-slate-600 dark:text-slate-300 max-w-xs truncate">{g.descripcion}</td>
                                      <td className="p-2.5 text-slate-600 dark:text-slate-400">{g.proveedor || "—"}</td>
                                      <td className="p-2.5 text-slate-500">{g.fund_nombre || "Caja Chica"}</td>
                                      <td className="p-2.5 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">{formatPYG(g.monto)}</td>
                                      <td className="p-2.5 text-center">
                                        {g.comprobante_url ? (
                                          <a
                                            href={`${API_ORIGIN}${g.comprobante_url}`}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="inline-flex items-center gap-1 text-[11px] font-bold text-indigo-600 hover:underline"
                                          >
                                            <Paperclip className="w-3 h-3" /> Ver
                                          </a>
                                        ) : (
                                          <span className="text-[10px] text-slate-400">Sin archivo</span>
                                        )}
                                      </td>
                                      <td className="p-2.5 text-right whitespace-nowrap">
                                        <div className="inline-flex items-center gap-1">
                                          <button
                                            type="button"
                                            onClick={() => openReassignModal([expenses.find(x => x.id === g.id) || g])}
                                            title="Reasignar Sector, Categoría, Fondo Fijo o Naturaleza"
                                            className="p-1 text-amber-600 hover:bg-amber-50 dark:hover:bg-amber-900/20 rounded-lg transition-colors"
                                          >
                                            <ArrowRightLeft className="w-3.5 h-3.5" />
                                          </button>
                                          <button
                                            type="button"
                                            onClick={() => {
                                              const full = expenses.find(x => x.id === g.id)
                                              if (full) handleOpenEdit(full)
                                            }}
                                            title="Editar comprobante completo"
                                            className="p-1 text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-900/20 rounded-lg transition-colors"
                                          >
                                            <Pencil className="w-3.5 h-3.5" />
                                          </button>
                                        </div>
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          </div>
                          )
                        })()}
                      </div>
                    ) : null}
                  </div>
                )}

                {/* SUBTAB 2: LIBRO DE FONDOS FIJOS (CAJAS CHICAS) */}
                {reportSubTab === "fondos" && (
                  <div className="space-y-5">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-emerald-50/60 dark:bg-emerald-950/30 p-3.5 rounded-2xl border border-emerald-100 dark:border-emerald-900/50">
                      <div>
                        <h4 className="text-sm font-bold text-emerald-950 dark:text-emerald-200">
                          Libro Consolidado y Monitoreo de Fondos Fijos
                        </h4>
                        <p className="text-xs text-emerald-700/80 dark:text-emerald-400">
                          Control de saldos en gaveta, nivel de liquidez por sector, alertas de reposición y custodios.
                        </p>
                      </div>
                      <button
                        onClick={handleDownloadFundsPdf}
                        disabled={downloadingPdf}
                        className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold transition-all shadow-md hover:shadow-emerald-500/20 flex items-center justify-center gap-2 shrink-0 disabled:opacity-50"
                      >
                        {downloadingPdf ? <Loader2 className="w-4 h-4 animate-spin" /> : <Printer className="w-4 h-4" />}
                        Descargar Libro de Fondos PDF (A4 Landscape)
                      </button>
                    </div>

                    {loadingReport ? (
                      <div className="flex justify-center py-12">
                        <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
                      </div>
                    ) : reportFundsData ? (
                      <div className="space-y-5">
                        {/* KPI Cards Fondos */}
                        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                          <div className="p-3.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700">
                            <span className="text-[11px] font-bold text-slate-500 uppercase">Monto Total Autorizado</span>
                            <p className="text-lg font-black font-mono text-slate-900 dark:text-white mt-1">
                              {formatPYG(reportFundsData.reduce((acc, f) => acc + (f.monto_autorizado || 0), 0))}
                            </p>
                            <span className="text-[10px] text-slate-400 font-medium">{reportFundsData.length} fondos registrados</span>
                          </div>

                          <div className="p-3.5 rounded-2xl bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-800">
                            <span className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300 uppercase">Disponible en Gavetas</span>
                            <p className="text-lg font-black font-mono text-emerald-900 dark:text-emerald-100 mt-1">
                              {formatPYG(reportFundsData.reduce((acc, f) => acc + (f.saldo_actual || 0), 0))}
                            </p>
                            <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-medium">Efectivo para cambio/gastos</span>
                          </div>

                          <div className="p-3.5 rounded-2xl bg-blue-50/50 dark:bg-blue-950/20 border border-blue-200 dark:border-blue-800">
                            <span className="text-[11px] font-bold text-blue-700 dark:text-blue-300 uppercase">Gastado / A Reponer</span>
                            <p className="text-lg font-black font-mono text-blue-900 dark:text-blue-100 mt-1">
                              {formatPYG(reportFundsData.reduce((acc, f) => acc + (f.gastado || 0), 0))}
                            </p>
                            <span className="text-[10px] text-blue-600 dark:text-blue-400 font-medium">Comprobantes acumulados</span>
                          </div>

                          <div className="p-3.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700">
                            <span className="text-[11px] font-bold text-slate-500 uppercase">Alertas Reposición</span>
                            <p className="text-lg font-black font-mono mt-1 text-rose-600">
                              {reportFundsData.filter(f => f.alerta_reposicion).length} Fondos
                            </p>
                            <span className="text-[10px] text-slate-400 font-medium">Saldo menor al 20%</span>
                          </div>
                        </div>

                        {/* Tabla de Fondos */}
                        <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800">
                          <table className="w-full text-left text-xs border-collapse">
                            <thead>
                              <tr className="bg-slate-100/80 dark:bg-slate-800/80 text-slate-600 dark:text-slate-300 font-bold border-b border-slate-200 dark:border-slate-700">
                                <th className="p-3">Fondo / Sector</th>
                                <th className="p-3">Custodio Responsable</th>
                                <th className="p-3 text-right">Monto Autorizado</th>
                                <th className="p-3 text-right">Saldo en Gaveta</th>
                                <th className="p-3 text-right">Gastado / Por Rendir</th>
                                <th className="p-3 text-center">Nivel de Liquidez</th>
                                <th className="p-3 text-center">Estado</th>
                                <th className="p-3 text-right">Acción</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                              {reportFundsData.map((f: any) => (
                                <tr key={f.id} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors">
                                  <td className="p-3 font-bold text-slate-900 dark:text-white flex items-center gap-2">
                                    <PiggyBank className="w-4 h-4 text-emerald-500" />
                                    {f.nombre}
                                  </td>
                                  <td className="p-3 text-slate-600 dark:text-slate-300 font-medium">
                                    {f.custodio_nombre || "Sin custodio asignado"}
                                  </td>
                                  <td className="p-3 text-right font-mono font-semibold text-slate-700 dark:text-slate-300">
                                    {formatPYG(f.monto_autorizado)}
                                  </td>
                                  <td className="p-3 text-right font-mono font-bold text-emerald-600 dark:text-emerald-400">
                                    {formatPYG(f.saldo_actual)}
                                  </td>
                                  <td className="p-3 text-right font-mono text-slate-500">
                                    {formatPYG(f.gastado)}
                                  </td>
                                  <td className="p-3 text-center">
                                    <div className="flex items-center justify-center gap-2">
                                      <div className="w-16 bg-slate-200 dark:bg-slate-700 rounded-full h-1.5 overflow-hidden">
                                        <div
                                          className={`h-1.5 rounded-full ${
                                            f.liquidez_pct < 20 ? "bg-rose-500" : f.liquidez_pct < 40 ? "bg-amber-500" : "bg-emerald-500"
                                          }`}
                                          style={{ width: `${Math.min(f.liquidez_pct, 100)}%` }}
                                        />
                                      </div>
                                      <span className="font-mono text-[11px] font-bold">
                                        {f.liquidez_pct}%
                                      </span>
                                    </div>
                                  </td>
                                  <td className="p-3 text-center">
                                    <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                      f.alerta_reposicion
                                        ? "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300 border border-rose-200"
                                        : f.liquidez_pct < 40
                                        ? "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300"
                                        : "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                                    }`}>
                                      {f.estado_desc}
                                    </span>
                                  </td>
                                  <td className="p-3 text-right">
                                    <button
                                      onClick={() => handleDownloadRendicionPdf(f.id)}
                                      disabled={downloadingPdf}
                                      className="px-2.5 py-1 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300 text-[11px] font-bold transition-all inline-flex items-center gap-1"
                                      title="Descargar Acta de Rendición"
                                    >
                                      <Printer className="w-3 h-3" /> Rendición
                                    </button>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    ) : null}
                  </div>
                )}

                {/* SUBTAB 3: LIBRO FISCAL DE COMPRAS MENORES (IVA DNIT) */}
                {reportSubTab === "fiscal" && (
                  <div className="space-y-5">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-amber-50/60 dark:bg-amber-950/30 p-3.5 rounded-2xl border border-amber-100 dark:border-amber-900/50">
                      <div>
                        <h4 className="text-sm font-bold text-amber-950 dark:text-amber-200">
                          Libro Fiscal de Compras Menores y Crédito Fiscal IVA
                        </h4>
                        <p className="text-xs text-amber-700/80 dark:text-amber-400">
                          Discriminación de Facturas por Caja Chica: Bases 10%, 5%, Exentas y Liquidación de Impuesto DNIT / SET.
                        </p>
                      </div>
                      <button
                        onClick={handleDownloadFiscalPdf}
                        disabled={downloadingPdf}
                        className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold transition-all shadow-md hover:shadow-amber-500/20 flex items-center justify-center gap-2 shrink-0 disabled:opacity-50"
                      >
                        {downloadingPdf ? <Loader2 className="w-4 h-4 animate-spin" /> : <Printer className="w-4 h-4" />}
                        Descargar Libro Compras Fiscal PDF (A4 Landscape)
                      </button>
                    </div>

                    {loadingReport ? (
                      <div className="flex justify-center py-12">
                        <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
                      </div>
                    ) : reportFiscalData ? (
                      <div className="space-y-5">
                        {/* KPI Cards Fiscales */}
                        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                          <div className="p-3.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700">
                            <span className="text-[11px] font-bold text-slate-500 uppercase">Total Compras</span>
                            <p className="text-lg font-black font-mono text-slate-900 dark:text-white mt-1">
                              {formatPYG(reportFiscalData.total_general)}
                            </p>
                            <span className="text-[10px] text-slate-400 font-medium">
                              {reportFiscalData.items?.length || 0} comprobantes
                            </span>
                          </div>

                          <div className="p-3.5 rounded-2xl bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-800">
                            <span className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300 uppercase">Crédito IVA 10%</span>
                            <p className="text-lg font-black font-mono text-emerald-900 dark:text-emerald-100 mt-1">
                              {formatPYG(reportFiscalData.total_iva_10)}
                            </p>
                            <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-medium">
                              Gravada: {formatPYG(reportFiscalData.total_gravada_10)}
                            </span>
                          </div>

                          <div className="p-3.5 rounded-2xl bg-blue-50/50 dark:bg-blue-950/20 border border-blue-200 dark:border-blue-800">
                            <span className="text-[11px] font-bold text-blue-700 dark:text-blue-300 uppercase">Crédito IVA 5%</span>
                            <p className="text-lg font-black font-mono text-blue-900 dark:text-blue-100 mt-1">
                              {formatPYG(reportFiscalData.total_iva_5)}
                            </p>
                            <span className="text-[10px] text-blue-600 dark:text-blue-400 font-medium">Canasta básica</span>
                          </div>

                          <div className="p-3.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700">
                            <span className="text-[11px] font-bold text-slate-500 uppercase">Exentas / No Gravadas</span>
                            <p className="text-lg font-black font-mono text-slate-700 dark:text-slate-300 mt-1">
                              {formatPYG(reportFiscalData.total_exentas)}
                            </p>
                            <span className="text-[10px] text-slate-400 font-medium">Combustibles / tasas</span>
                          </div>
                        </div>

                        {/* Tabla Fiscal */}
                        <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800">
                          <table className="w-full text-left text-xs border-collapse">
                            <thead>
                              <tr className="bg-slate-100/80 dark:bg-slate-800/80 text-slate-600 dark:text-slate-300 font-bold border-b border-slate-200 dark:border-slate-700">
                                <th className="p-2.5">Fecha</th>
                                <th className="p-2.5">RUC</th>
                                <th className="p-2.5">Proveedor</th>
                                <th className="p-2.5">N° Factura</th>
                                <th className="p-2.5">Timbrado</th>
                                <th className="p-2.5">Sector</th>
                                <th className="p-2.5 text-right">Gravada 10%</th>
                                <th className="p-2.5 text-right">IVA 10%</th>
                                <th className="p-2.5 text-right">Exentas</th>
                                <th className="p-2.5 text-right">Total (Gs.)</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                              {reportFiscalData.items?.map((it: any) => (
                                <tr key={it.id} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors">
                                  <td className="p-2.5 font-mono text-[11px] text-slate-500">{it.fecha}</td>
                                  <td className="p-2.5 font-mono text-[11px] text-slate-700 dark:text-slate-300">{it.ruc}</td>
                                  <td className="p-2.5 font-semibold text-slate-900 dark:text-white max-w-[150px] truncate">{it.proveedor}</td>
                                  <td className="p-2.5 font-mono text-[11px] text-slate-700 dark:text-slate-300">{it.numero_factura}</td>
                                  <td className="p-2.5 font-mono text-[11px] text-slate-500">{it.timbrado}</td>
                                  <td className="p-2.5 text-slate-600 dark:text-slate-300">{it.sector}</td>
                                  <td className="p-2.5 text-right font-mono text-slate-600 dark:text-slate-400">{formatPYG(it.gravada_10)}</td>
                                  <td className="p-2.5 text-right font-mono font-bold text-emerald-600 dark:text-emerald-400">{formatPYG(it.iva_10)}</td>
                                  <td className="p-2.5 text-right font-mono text-slate-500">{formatPYG(it.exentas)}</td>
                                  <td className="p-2.5 text-right font-mono font-black text-slate-900 dark:text-white">{formatPYG(it.total)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    ) : null}
                  </div>
                )}

                {/* SUBTAB 4: GENERADOR DE RENDICIÓN Y REPOSICIÓN OFICIAL */}
                {reportSubTab === "rendicion" && (
                  <div className="space-y-6">
                    <div className="bg-slate-50 dark:bg-slate-800/50 p-5 rounded-2xl border border-slate-200 dark:border-slate-700 space-y-4">
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                        <div>
                          <h4 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                            <FileCheck className="w-5 h-5 text-indigo-600" /> Solicitud de Reposición y Rendición de Fondo Fijo
                          </h4>
                          <p className="text-xs text-slate-500 mt-0.5">
                            Generá el acta impresa con la relación de comprobantes para que el custodio entregue a Tesorería y se libre el cheque o desembolso.
                          </p>
                        </div>
                        <button
                          onClick={() => handleDownloadRendicionPdf()}
                          disabled={downloadingPdf || funds.length === 0}
                          className="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold transition-all shadow-md hover:shadow-indigo-500/20 flex items-center justify-center gap-2 shrink-0 disabled:opacity-50"
                        >
                          {downloadingPdf ? <Loader2 className="w-4 h-4 animate-spin" /> : <Printer className="w-4 h-4" />}
                          Descargar Acta de Rendición PDF
                        </button>
                      </div>

                      {/* Selector de Fondo Fijo */}
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
                        <div className="sm:col-span-2">
                          <label className="text-xs font-bold text-slate-700 dark:text-slate-300 block mb-1">
                            Seleccionar Caja Chica / Fondo Fijo del Sector:
                          </label>
                          <select
                            value={rendicionFundId || (funds[0]?.id || "")}
                            onChange={e => setRendicionFundId(e.target.value)}
                            className="input-field w-full text-xs font-semibold"
                          >
                            {funds.map(f => (
                              <option key={f.id} value={f.id}>
                                {f.nombre} — Saldo Disp: {formatPYG(f.saldo_actual)} / Aut: {formatPYG(f.monto_autorizado)}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>
                    </div>

                    {/* Resumen del Fondo Seleccionado */}
                    {(() => {
                      const curFund = funds.find(f => f.id === (rendicionFundId || funds[0]?.id))
                      if (!curFund) return null
                      const aut = curFund.monto_autorizado || 0
                      const sal = curFund.saldo_actual || 0
                      const gast = aut - sal
                      return (
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                          <div className="p-4 rounded-2xl bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700">
                            <span className="text-xs font-bold text-slate-500 uppercase">Fondo Autorizado</span>
                            <p className="text-xl font-black font-mono text-slate-900 dark:text-white mt-1">
                              {formatPYG(aut)}
                            </p>
                            <span className="text-[11px] text-slate-400">Límite asignado a {curFund.nombre}</span>
                          </div>

                          <div className="p-4 rounded-2xl bg-emerald-50 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800">
                            <span className="text-xs font-bold text-emerald-700 dark:text-emerald-300 uppercase">Saldo Actual en Gaveta</span>
                            <p className="text-xl font-black font-mono text-emerald-900 dark:text-emerald-100 mt-1">
                              {formatPYG(sal)}
                            </p>
                            <span className="text-[11px] text-emerald-600 dark:text-emerald-400">Disponible para gastos</span>
                          </div>

                          <div className="p-4 rounded-2xl bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-800">
                            <span className="text-xs font-bold text-rose-700 dark:text-rose-300 uppercase">Total a Reponer por Tesorería</span>
                            <p className="text-xl font-black font-mono text-rose-900 dark:text-rose-100 mt-1">
                              {formatPYG(gast)}
                            </p>
                            <span className="text-[11px] text-rose-600 dark:text-rose-400">Monto total de los comprobantes</span>
                          </div>
                        </div>
                      )
                    })()}
                  </div>
                )}
              </div>
            </div>
          )}
        </>
      )}

      {/* MODAL: REGISTRAR GASTO */}
      {showForm && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-start justify-center p-4 overflow-y-auto">
          <div className="bg-white dark:bg-slate-800 rounded-2xl max-w-2xl w-full p-6 shadow-2xl border border-slate-200 dark:border-slate-700 space-y-5 animate-in fade-in zoom-in-95 my-8 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
              <div>
                <h3 className="text-lg font-bold text-gray-900 dark:text-white flex items-center gap-2">
                  <ReceiptIcon className="w-5 h-5 text-indigo-600" /> {editingExpenseId ? "Editar Comprobante de Gasto" : "Registrar Comprobante de Gasto / Inversión"}
                </h3>
                <span className="inline-flex items-center gap-1 mt-1 px-2 py-0.5 rounded-full bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-400 text-[10px] font-bold">
                  {editingExpenseId ? "✏️ Modificación de Comprobante Existente" : "📋 Paso 1 de 3 — Carga de Comprobante (quedará en estado Pendiente)"}
                </span>
              </div>
              <button onClick={() => setShowForm(false)} className="text-gray-400 hover:text-gray-600">
                <XCircle className="w-5 h-5" />
              </button>
            </div>

            {/* Banner flujo 3 pasos */}
            <div className="flex items-center gap-1.5 p-3 rounded-xl bg-indigo-50 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800 text-[10px] font-semibold text-indigo-700 dark:text-indigo-300">
              <span className="px-2 py-0.5 rounded-full bg-indigo-600 text-white font-bold">1</span>
              <span>Registrar comprobante</span>
              <span className="text-indigo-400 mx-1">→</span>
              <span className="px-2 py-0.5 rounded-full bg-slate-200 dark:bg-slate-700 text-slate-500 font-bold">2</span>
              <span className="text-slate-400">Aprobar</span>
              <span className="text-indigo-400 mx-1">→</span>
              <span className="px-2 py-0.5 rounded-full bg-slate-200 dark:bg-slate-700 text-slate-500 font-bold">3</span>
              <span className="text-slate-400">Liquidar y asignar forma de pago</span>
            </div>

            <form onSubmit={handleCreateExpense} className="space-y-4 text-xs">
              {/* Selector de Naturaleza / Destino */}
              <div className="p-3.5 bg-slate-50 dark:bg-slate-900/60 rounded-xl border border-slate-200 dark:border-slate-700 space-y-2">
                <span className="font-bold text-gray-700 dark:text-gray-300 block text-[11px] uppercase tracking-wider">
                  Naturaleza Económica & Destino Contable:
                </span>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                  {/* 1. GASTO OPERATIVO (OPEX) */}
                  <button
                    type="button"
                    onClick={() => setForm((prev: any) => ({
                      ...prev,
                      naturaleza_economica: "OPEX_GASTO_OPERATIVO",
                      es_pago_proveedor: false,
                      es_anticipo_sueldo: false,
                      supplier_invoice_id: ""
                    }))}
                    className={`p-2.5 rounded-lg border text-left flex items-center gap-2 transition ${
                      form.naturaleza_economica === "OPEX_GASTO_OPERATIVO"
                        ? "bg-rose-50 border-rose-400 text-rose-800 dark:bg-rose-950/40 dark:border-rose-700 dark:text-rose-200 font-bold shadow-sm"
                        : "bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-gray-600 dark:text-gray-400 hover:bg-slate-50"
                    }`}
                  >
                    <ReceiptIcon className="w-4 h-4 text-rose-500 shrink-0" />
                    <div>
                      <div className="text-xs">Gasto Operativo (OPEX)</div>
                      <div className="text-[10px] text-gray-500 font-normal">Luz, reparaciones, útiles</div>
                    </div>
                  </button>

                  {/* 2. MATERIA PRIMA PRODUCCIÓN */}
                  <button
                    type="button"
                    onClick={() => setForm((prev: any) => ({
                      ...prev,
                      naturaleza_economica: "CMV_MATERIA_PRIMA",
                      production_area: prev.production_area || "panaderia",
                      es_pago_proveedor: false,
                      es_anticipo_sueldo: false,
                      supplier_invoice_id: ""
                    }))}
                    className={`p-2.5 rounded-lg border text-left flex items-center gap-2 transition ${
                      form.naturaleza_economica === "CMV_MATERIA_PRIMA"
                        ? "bg-amber-50 border-amber-400 text-amber-800 dark:bg-amber-950/40 dark:border-amber-700 dark:text-amber-200 font-bold shadow-sm"
                        : "bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-gray-600 dark:text-gray-400 hover:bg-slate-50"
                    }`}
                  >
                    <ChefHat className="w-4 h-4 text-amber-500 shrink-0" />
                    <div>
                      <div className="text-xs">Materia Prima Producción</div>
                      <div className="text-[10px] text-gray-500 font-normal">Harinas, carne, levaduras</div>
                    </div>
                  </button>

                  {/* 3. MERCADERÍAS REVENTA (PAGO PROVEEDOR) */}
                  <button
                    type="button"
                    onClick={() => setForm((prev: any) => ({
                      ...prev,
                      naturaleza_economica: "CMV_REVENTA",
                      es_pago_proveedor: true,
                      es_anticipo_sueldo: false
                    }))}
                    className={`p-2.5 rounded-lg border text-left flex items-center gap-2 transition ${
                      form.naturaleza_economica === "CMV_REVENTA"
                        ? "bg-purple-50 border-purple-400 text-purple-800 dark:bg-purple-950/40 dark:border-purple-700 dark:text-purple-200 font-bold shadow-sm"
                        : "bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-gray-600 dark:text-gray-400 hover:bg-slate-50"
                    }`}
                  >
                    <Package className="w-4 h-4 text-purple-500 shrink-0" />
                    <div>
                      <div className="text-xs">Mercaderías Reventa Salón</div>
                      <div className="text-[10px] text-gray-500 font-normal">Cuentas por pagar proveedores</div>
                    </div>
                  </button>

                  {/* 4. ANTICIPO AL PERSONAL */}
                  <button
                    type="button"
                    onClick={() => {
                      const today = getTodayAsuncion()
                      const currentPeriod = today.slice(0, 7)
                      setForm((prev: any) => ({
                        ...prev,
                        naturaleza_economica: "ANTICIPO_PERSONAL",
                        es_pago_proveedor: false,
                        es_anticipo_sueldo: true,
                        supplier_invoice_id: "",
                        tipo_comprobante: "recibo_dinero",
                        iva_10: "",
                        iva_5: "",
                        exentas: prev.monto || "",
                        periodo_nomina: prev.periodo_nomina || currentPeriod,
                        cuotas_anticipo: prev.cuotas_anticipo || "1",
                      }))
                      if (sueldokAdvances.length === 0) {
                        setLoadingAdvances(true)
                        api.expenses.sueldokAdvances()
                          .then(list => setSueldokAdvances(list))
                          .catch(() => {})
                          .finally(() => setLoadingAdvances(false))
                      }
                      if (!form.sueldok_sync_id && !form.employee_nombre) {
                        setAdvanceDropdownOpen(true)
                      }
                    }}
                    className={`p-2.5 rounded-lg border text-left flex items-center gap-2 transition ${
                      form.naturaleza_economica === "ANTICIPO_PERSONAL" || form.es_anticipo_sueldo
                        ? "bg-blue-50 border-blue-400 text-blue-800 dark:bg-blue-950/40 dark:border-blue-700 dark:text-blue-200 font-bold shadow-sm"
                        : "bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-gray-600 dark:text-gray-400 hover:bg-slate-50"
                    }`}
                  >
                    <UserCheck className="w-4 h-4 text-blue-500 shrink-0" />
                    <div>
                      <div className="text-xs">Anticipo al Personal</div>
                      <div className="text-[10px] text-gray-500 font-normal">Cta Cte Empleado SueldOK</div>
                    </div>
                  </button>

                  {/* 5. PASIVO PERÍODO ANTERIOR */}
                  <button
                    type="button"
                    onClick={() => setForm((prev: any) => ({
                      ...prev,
                      naturaleza_economica: "PASIVO_PERIODO_ANTERIOR",
                      periodo_devengado: prev.periodo_devengado || "2026-08",
                      es_pago_proveedor: false,
                      es_anticipo_sueldo: false,
                      supplier_invoice_id: ""
                    }))}
                    className={`p-2.5 rounded-lg border text-left flex items-center gap-2 transition ${
                      form.naturaleza_economica === "PASIVO_PERIODO_ANTERIOR"
                        ? "bg-slate-100 border-slate-400 text-slate-800 dark:bg-slate-800 dark:border-slate-600 dark:text-slate-200 font-bold shadow-sm"
                        : "bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-gray-600 dark:text-gray-400 hover:bg-slate-50"
                    }`}
                  >
                    <History className="w-4 h-4 text-slate-500 shrink-0" />
                    <div>
                      <div className="text-xs">Pasivo Período Anterior</div>
                      <div className="text-[10px] text-gray-500 font-normal">Sueldos/IPS mes previo (0% P&L)</div>
                    </div>
                  </button>

                  {/* 6. GASTO DIFERIDO EN CUOTAS */}
                  <button
                    type="button"
                    onClick={() => setForm((prev: any) => ({
                      ...prev,
                      naturaleza_economica: "GASTO_DIFERIDO_CUOTAS",
                      cuota_actual: prev.cuota_actual || 1,
                      total_cuotas: prev.total_cuotas || 10,
                      es_pago_proveedor: false,
                      es_anticipo_sueldo: false,
                      supplier_invoice_id: ""
                    }))}
                    className={`p-2.5 rounded-lg border text-left flex items-center gap-2 transition ${
                      form.naturaleza_economica === "GASTO_DIFERIDO_CUOTAS"
                        ? "bg-indigo-50 border-indigo-400 text-indigo-800 dark:bg-indigo-950/40 dark:border-indigo-700 dark:text-indigo-200 font-bold shadow-sm"
                        : "bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-gray-600 dark:text-gray-400 hover:bg-slate-50"
                    }`}
                  >
                    <Calendar className="w-4 h-4 text-indigo-500 shrink-0" />
                    <div>
                      <div className="text-xs">Póliza / Diferido en Cuotas</div>
                      <div className="text-[10px] text-gray-500 font-normal">Río Seguros, devenga 1/N</div>
                    </div>
                  </button>
                </div>

                {/* Subpanel Materia Prima Producción */}
                {form.naturaleza_economica === "CMV_MATERIA_PRIMA" && (
                  <div className="mt-2.5 p-3 bg-amber-50/80 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/60 rounded-xl space-y-2 animate-in fade-in">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-amber-900 dark:text-amber-200 text-[11px] flex items-center gap-1.5">
                        <ChefHat className="w-4 h-4 text-amber-600" /> Sector de Producción / Transformación:
                      </span>
                      <span className="text-[10px] text-amber-700 dark:text-amber-300 font-medium">
                        Se imputará al Costo de Ventas (CMV Producción)
                      </span>
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                      {[
                        { id: "panaderia", label: "🥖 Panadería", desc: "Harinas, levaduras" },
                        { id: "rotiseria", label: "🍗 Rotisería", desc: "Cocina, salsas, carnes" },
                        { id: "carniceria", label: "🥩 Carnicería", desc: "Desposte, embutidos" },
                        { id: "verduleria", label: "🥬 Verdulería", desc: "Fraccionamiento" },
                      ].map(sec => (
                        <button
                          key={sec.id}
                          type="button"
                          onClick={() => setForm((p: any) => ({ ...p, production_area: sec.id }))}
                          className={`p-2 rounded-lg border text-left text-xs transition ${
                            form.production_area === sec.id
                              ? "bg-amber-100 border-amber-400 text-amber-900 dark:bg-amber-900/60 dark:border-amber-600 dark:text-amber-100 font-bold"
                              : "bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-gray-600 dark:text-gray-300 hover:bg-amber-50/50"
                          }`}
                        >
                          <div>{sec.label}</div>
                          <div className="text-[9px] text-gray-500 font-normal">{sec.desc}</div>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {/* Subpanel Pasivo Período Anterior */}
                {form.naturaleza_economica === "PASIVO_PERIODO_ANTERIOR" && (
                  <div className="mt-2.5 p-3 bg-slate-100 dark:bg-slate-800/80 border border-slate-300 dark:border-slate-700 rounded-xl space-y-2 animate-in fade-in">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-slate-900 dark:text-slate-100 text-[11px] flex items-center gap-1.5">
                        <History className="w-4 h-4 text-slate-600 dark:text-slate-400" /> Cancelación de Pasivo Previo:
                      </span>
                      <span className="text-[10px] text-slate-500 font-semibold">
                        Afecta Tesorería / 0 impacto en el P&L corriente
                      </span>
                    </div>
                    <div className="flex items-center gap-3">
                      <div className="w-48">
                        <label className="text-[10px] font-bold text-gray-600 dark:text-gray-400 block mb-1">Período Devengado (YYYY-MM):</label>
                        <input
                          type="month"
                          value={form.periodo_devengado || "2026-08"}
                          onChange={e => setForm((p: any) => ({ ...p, periodo_devengado: e.target.value }))}
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold"
                        />
                      </div>
                      <div className="text-[11px] text-gray-500 italic mt-3">
                        Ejemplo: Pago en septiembre de salarios o IPS devengados en agosto.
                      </div>
                    </div>
                  </div>
                )}

                {/* Subpanel Gasto Diferido en Cuotas */}
                {form.naturaleza_economica === "GASTO_DIFERIDO_CUOTAS" && (
                  <div className="mt-2.5 p-3 bg-indigo-50/80 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800/60 rounded-xl space-y-2 animate-in fade-in">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-indigo-900 dark:text-indigo-200 text-[11px] flex items-center gap-1.5">
                        <Calendar className="w-4 h-4 text-indigo-600" /> Devengamiento Mensual en Cuotas:
                      </span>
                      <span className="text-[10px] text-indigo-700 dark:text-indigo-300 font-medium">
                        Devenga solo 1 cuota en el P&L mensual
                      </span>
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                      <div>
                        <label className="text-[10px] font-bold text-gray-600 dark:text-gray-400 block mb-1">Cuota Actual:</label>
                        <input
                          type="number"
                          min={1}
                          max={form.total_cuotas || 60}
                          value={form.cuota_actual || 1}
                          onChange={e => setForm((p: any) => ({ ...p, cuota_actual: Number(e.target.value) }))}
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold"
                        />
                      </div>
                      <div>
                        <label className="text-[10px] font-bold text-gray-600 dark:text-gray-400 block mb-1">Total de Cuotas del Contrato:</label>
                        <input
                          type="number"
                          min={1}
                          max={120}
                          value={form.total_cuotas || 10}
                          onChange={e => setForm((p: any) => ({ ...p, total_cuotas: Number(e.target.value) }))}
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold"
                        />
                      </div>
                      <div className="flex items-center text-[10px] text-indigo-600 dark:text-indigo-400 font-semibold mt-4">
                        Cuota {form.cuota_actual || 1} de {form.total_cuotas || 10}
                      </div>
                    </div>
                  </div>
                )}

                {(form.naturaleza_economica === "CMV_REVENTA" || (form.es_pago_proveedor && form.naturaleza_economica !== "OPEX_GASTO_OPERATIVO" && !form.es_anticipo_sueldo)) && (
                  <div className="mt-2 pt-2 border-t border-slate-200 dark:border-slate-700 space-y-3 animate-in fade-in">
                    <div className="flex items-center justify-between">
                      <label className="font-bold text-purple-900 dark:text-purple-200 block text-[11px] flex items-center gap-1.5">
                        <Package className="w-4 h-4 text-purple-600 dark:text-purple-400" />
                        Imputación a Cuentas por Pagar (Pago a Proveedores) *
                      </label>
                      <span className="text-[10px] text-purple-600 dark:text-purple-400 font-medium">
                        {pendingInvoices.length} facturas pendientes en total
                      </span>
                    </div>

                    {/* ── 1. BUSCADOR Y SELECTOR DE PROVEEDOR ── */}
                    <div className="space-y-1.5" ref={pagoSupplierRef}>
                      <label className="text-[10px] font-bold text-gray-600 dark:text-gray-400 uppercase tracking-wider block">
                        Proveedor Comercial:
                      </label>
                      {form.supplier_id || form.proveedor?.trim() ? (
                        <div className="p-2.5 bg-purple-50/80 dark:bg-purple-950/40 border border-purple-200 dark:border-purple-800 rounded-xl flex items-center justify-between gap-3 shadow-xs">
                          <div className="flex items-center gap-2.5 min-w-0">
                            <div className="w-7 h-7 rounded-lg bg-purple-200 dark:bg-purple-900/60 flex items-center justify-center shrink-0">
                              <Building2 className="w-4 h-4 text-purple-700 dark:text-purple-300" />
                            </div>
                            <div className="min-w-0">
                              <div className="text-xs font-bold text-gray-900 dark:text-gray-100 truncate">
                                {form.proveedor || "Proveedor Seleccionado"}
                              </div>
                              <div className="text-[10px] text-gray-500 flex items-center gap-2 flex-wrap">
                                {form.ruc && <span className="font-mono font-semibold">RUC: {form.ruc}</span>}
                                <span className="text-purple-600 dark:text-purple-300 font-medium">
                                  {displaySupplierInvoices.length} factura{displaySupplierInvoices.length !== 1 ? "s" : ""} pendiente{displaySupplierInvoices.length !== 1 ? "s" : ""}
                                </span>
                              </div>
                            </div>
                          </div>
                          <button
                            type="button"
                            onClick={() => {
                              setForm((prev: any) => ({
                                ...prev,
                                supplier_id: "",
                                proveedor: "",
                                ruc: "",
                              }))
                              setPagoSupplierSearch("")
                              setPagoSupplierDropdownOpen(true)
                            }}
                            className="px-2 py-1 rounded-lg text-xs font-semibold text-purple-700 hover:text-purple-900 hover:bg-purple-100 dark:text-purple-300 dark:hover:bg-purple-900/50 transition flex items-center gap-1 shrink-0"
                          >
                            <X className="w-3.5 h-3.5" /> Cambiar Proveedor
                          </button>
                        </div>
                      ) : (
                        <div className="relative">
                          <Search className="w-4 h-4 text-purple-500 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                          <input
                            type="text"
                            className="input-field w-full pl-9 pr-8 text-xs font-medium bg-white dark:bg-slate-800 border-purple-300 dark:border-purple-700 focus:ring-2 focus:ring-purple-500"
                            placeholder="Buscar proveedor por Nombre o RUC (ej: Frigorífico, 800123...)..."
                            value={pagoSupplierSearch}
                            onFocus={async () => {
                              if (suppliersList.length === 0) {
                                setLoadingSuppliers(true)
                                try {
                                  const list = await api.purchases.listSuppliers()
                                  setSuppliersList(list)
                                } catch {}
                                setLoadingSuppliers(false)
                              }
                              setPagoSupplierDropdownOpen(true)
                            }}
                            onChange={async (e) => {
                              const q = e.target.value
                              setPagoSupplierSearch(q)
                              setPagoSupplierDropdownOpen(true)
                              if (q.length >= 2) {
                                setLoadingSuppliers(true)
                                try {
                                  const list = await api.purchases.listSuppliers({ search: q })
                                  setSuppliersList(list)
                                } catch {}
                                setLoadingSuppliers(false)
                              }
                            }}
                          />
                          {pagoSupplierSearch && (
                            <button
                              type="button"
                              onClick={() => setPagoSupplierSearch("")}
                              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                            >
                              <X className="w-3.5 h-3.5" />
                            </button>
                          )}

                          {pagoSupplierDropdownOpen && (
                            <div className="absolute left-0 right-0 top-full mt-1 z-50 bg-white dark:bg-slate-900 border border-purple-200 dark:border-purple-800 rounded-xl shadow-xl max-h-56 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
                              {loadingSuppliers && (
                                <div className="p-3 text-xs text-purple-600 flex items-center gap-2">
                                  <Loader2 className="w-3.5 h-3.5 animate-spin" /> Buscando proveedores...
                                </div>
                              )}
                              {!loadingSuppliers && suppliersList.length === 0 && (
                                <div className="p-3 text-xs text-gray-400">Sin resultados</div>
                              )}
                              {suppliersList
                                .filter((s: any) => {
                                  const q = (pagoSupplierSearch || "").toLowerCase()
                                  if (!q) return true
                                  return (
                                    (s.razon_social || "").toLowerCase().includes(q) ||
                                    (s.nombre_fantasia || "").toLowerCase().includes(q) ||
                                    (s.ruc || "").includes(q)
                                  )
                                })
                                .slice(0, 25)
                                .map((s: any) => {
                                  const nombre = s.razon_social || s.nombre_fantasia || ""
                                  return (
                                    <button
                                      key={s.id}
                                      type="button"
                                      className="w-full text-left px-3 py-2 hover:bg-purple-50 dark:hover:bg-purple-950/40 text-xs flex items-center justify-between gap-2"
                                      onClick={() => {
                                        setForm((prev: any) => ({
                                          ...prev,
                                          supplier_id: s.id,
                                          proveedor: nombre,
                                          ruc: s.ruc || "",
                                          es_pago_proveedor: true,
                                        }))
                                        setPagoSupplierSearch("")
                                        setPagoSupplierDropdownOpen(false)
                                        setFilterBySelectedSupplier(true)
                                        loadInvoicesForSupplier(s.id)
                                      }}
                                    >
                                      <div className="min-w-0">
                                        <div className="font-semibold text-gray-900 dark:text-gray-100 truncate">{nombre}</div>
                                        {s.nombre_fantasia && s.razon_social && (
                                          <div className="text-[10px] text-gray-400 truncate">{s.nombre_fantasia}</div>
                                        )}
                                      </div>
                                      {s.ruc && (
                                        <span className="font-mono text-purple-600 dark:text-purple-400 text-[10px] shrink-0">
                                          RUC: {s.ruc}
                                        </span>
                                      )}
                                    </button>
                                  )
                                })}
                            </div>
                          )}
                        </div>
                      )}
                    </div>

                    {/* ── 2. PANEL DE FACTURAS VINCULADAS (MULTI-FACTURA) ── */}
                    {(form.linked_invoice_ids || []).length > 0 && (
                      <div className="p-3 bg-purple-50/90 dark:bg-purple-950/50 border-2 border-purple-300 dark:border-purple-700 rounded-xl space-y-2.5 shadow-sm">
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            <span className="inline-flex items-center gap-1.5 text-xs font-black uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-purple-600 text-white shadow-xs">
                              <Check className="w-3.5 h-3.5" /> Facturas Vinculadas ({(form.linked_invoice_ids || []).length})
                            </span>
                            <span className="text-[11px] text-purple-700 dark:text-purple-300 font-medium">
                              Total Saldos: <strong className="font-mono">{formatPYG(totalSaldosVinculados)}</strong>
                            </span>
                          </div>
                          <button
                            type="button"
                            onClick={() => {
                              setForm((prev: any) => ({
                                ...prev,
                                linked_invoice_ids: [],
                                linked_invoice_montos: {},
                                supplier_invoice_id: "",
                              }))
                              setLinkedInvoicesDetails([])
                              toast.info("Facturas Desvinculadas", "Se retiraron todas las facturas del comprobante.")
                            }}
                            className="text-[11px] font-semibold text-rose-600 hover:text-rose-800 dark:text-rose-400 hover:underline flex items-center gap-1"
                          >
                            <X className="w-3.5 h-3.5" /> Desvincular todas
                          </button>
                        </div>

                        {/* Listado de facturas vinculadas con monto a imputar por cada una */}
                        <div className="space-y-1.5 max-h-56 overflow-y-auto pr-1">
                          {(form.linked_invoice_ids || []).map((invId: string) => {
                            const inv = linkedInvoicesDetails.find(d => String(d.id || d.supplier_invoice_id) === invId) ||
                                        combinedPendingInvoices.find(d => String(d.id) === invId) || {}
                            const hasSaldo = Number(inv.saldo_pendiente || 0) > 0
                            const saldo = hasSaldo ? Number(inv.saldo_pendiente) : Number(inv.total || 0)
                            const montoImputado = form.linked_invoice_montos?.[invId] !== undefined
                              ? form.linked_invoice_montos[invId]
                              : Number(saldo)

                            return (
                              <div
                                key={invId}
                                className="p-2 rounded-lg bg-white dark:bg-slate-800 border border-purple-200 dark:border-purple-800 flex items-center justify-between gap-3 text-xs shadow-xs"
                              >
                                <div className="min-w-0 space-y-0.5">
                                  <div className="flex items-center gap-2 flex-wrap">
                                    <span className="font-mono font-bold text-purple-800 dark:text-purple-200">
                                      N° {inv.numero_factura || invId.slice(0, 8)}
                                    </span>
                                    {inv.timbrado && (
                                      <span className="text-[10px] text-gray-500 font-mono">
                                        Timb: {inv.timbrado}
                                      </span>
                                    )}
                                    {inv.moneda && (
                                      <span className={`text-[9px] font-bold px-1.5 py-0.2 rounded ${
                                        inv.moneda === "BRL" 
                                          ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-300" 
                                          : "bg-blue-100 text-blue-800 dark:bg-blue-900/60 dark:text-blue-300"
                                      }`}>
                                        {inv.moneda}
                                      </span>
                                    )}
                                    {!hasSaldo && (
                                      <span className="text-[9px] px-1 py-0.2 rounded bg-slate-100 dark:bg-slate-800 text-slate-500 font-semibold border border-slate-200 dark:border-slate-700">
                                        {inv.estado === "pagada" ? "Registrada" : "Saldo 0"}
                                      </span>
                                    )}
                                  </div>
                                  <div className="text-[10px] text-gray-500 flex items-center gap-2 flex-wrap">
                                    <span>{hasSaldo ? "Saldo pendiente: " : "Importe factura: "}<strong className="font-mono text-gray-700 dark:text-gray-300">{formatPYG(saldo)}</strong></span>
                                    {inv.supplier_nombre && <span>• {inv.supplier_nombre}</span>}
                                  </div>
                                </div>

                                <div className="flex items-center gap-2 shrink-0">
                                  <div className="text-right">
                                    <label className="text-[9px] text-gray-500 block font-medium">Monto a Imputar</label>
                                    <div className="w-28">
                                      <CurrencyInput
                                        value={montoImputado}
                                        onChangeValue={(val: number) => handleUpdateInvoiceMonto(invId, val)}
                                        className="input-field py-1 px-2 text-right font-mono font-bold text-xs border-purple-300 dark:border-purple-700"
                                      />
                                    </div>
                                  </div>
                                  <button
                                    type="button"
                                    onClick={() => handleToggleInvoice(inv.id ? inv : { id: invId, ...inv })}
                                    className="p-1 rounded-md text-gray-400 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/40 transition"
                                    title="Quitar esta factura"
                                  >
                                    <X className="w-4 h-4" />
                                  </button>
                                </div>
                              </div>
                            )
                          })}
                        </div>

                        {/* Botones de acción rápida de saldos */}
                        <div className="pt-2 border-t border-purple-200 dark:border-purple-800 flex items-center justify-between gap-2 flex-wrap text-xs">
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={handleAjustarMontoATotalFacturas}
                              className="px-2.5 py-1 rounded-lg text-xs font-bold bg-purple-600 hover:bg-purple-700 text-white transition shadow-xs flex items-center gap-1"
                              title="Copiar la suma de facturas al monto de este comprobante"
                            >
                              ⚡ Ajustar Monto del Comprobante ({formatPYG(totalSaldosVinculados)})
                            </button>
                            {Number(form.monto || 0) > 0 && (
                              <button
                                type="button"
                                onClick={handleDistribuirMontoEnFacturas}
                                className="px-2 py-1 rounded-lg text-xs font-semibold bg-white dark:bg-slate-800 border border-purple-300 dark:border-purple-700 text-purple-700 dark:text-purple-300 hover:bg-purple-50 transition"
                              >
                                ⚖️ Distribuir Monto
                              </button>
                            )}
                          </div>
                          <div className="text-right text-[11px] font-mono">
                            <span className="text-gray-500">Monto Comprobante: </span>
                            <strong className="text-purple-800 dark:text-purple-200">{formatPYG(Number(form.monto || 0))}</strong>
                          </div>
                        </div>
                      </div>
                    )}

                    {/* ── 3. LISTADO Y BUSCADOR DE FACTURAS PENDIENTES (CHECKBOXES) ── */}
                    <div className="space-y-2">
                      <div className="flex items-center justify-between gap-2 flex-wrap">
                        <label className="text-[10px] font-bold text-gray-600 dark:text-gray-400 uppercase tracking-wider block">
                          {(form.supplier_id || form.proveedor?.trim())
                            ? `Facturas de «${form.proveedor}»`
                            : "Facturas Comerciales Pendientes en Cuentas por Pagar:"}
                        </label>
                        {(form.supplier_id || form.proveedor?.trim()) && (
                          <div className="flex items-center gap-1.5 text-[10px] flex-wrap">
                            <button
                              type="button"
                              onClick={() => setSupplierInvoiceFilterMode("pendientes")}
                              className={`px-2.5 py-0.5 rounded-full font-bold transition flex items-center gap-1 ${
                                supplierInvoiceFilterMode === "pendientes"
                                  ? "bg-purple-600 text-white shadow-xs"
                                  : "bg-purple-100 text-purple-800 dark:bg-purple-950 dark:text-purple-300 hover:bg-purple-200"
                              }`}
                            >
                              Con Saldo ({supplierPendingInvoicesCount})
                            </button>
                            <button
                              type="button"
                              onClick={() => setSupplierInvoiceFilterMode("todas")}
                              className={`px-2.5 py-0.5 rounded-full font-bold transition flex items-center gap-1 ${
                                supplierInvoiceFilterMode === "todas"
                                  ? "bg-purple-600 text-white shadow-xs"
                                  : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300 hover:bg-slate-200"
                              }`}
                            >
                              Todas ({supplierTotalInvoicesCount})
                            </button>
                            <button
                              type="button"
                              onClick={() => setFilterBySelectedSupplier(!filterBySelectedSupplier)}
                              className={`px-2 py-0.5 rounded-full font-medium transition border ${
                                !filterBySelectedSupplier
                                  ? "bg-amber-100 border-amber-300 text-amber-900 dark:bg-amber-950 dark:text-amber-200"
                                  : "bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-slate-500"
                              }`}
                            >
                              {!filterBySelectedSupplier ? "Ver todas las empresas" : "Solo este proveedor"}
                            </button>
                          </div>
                        )}
                      </div>

                      {/* Buscador de Facturas por N° Factura, Timbrado o Fecha */}
                      <div className="relative">
                        <Search className="w-4 h-4 text-purple-500 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                        <input
                          type="text"
                          className="input-field w-full pl-9 pr-8 text-xs font-medium bg-white dark:bg-slate-800 border-purple-200 dark:border-purple-700 focus:ring-2 focus:ring-purple-500"
                          placeholder="Buscar por N° de Factura (ej: CP-6450, 001-001-...), Timbrado, RUC o Proveedor..."
                          value={invoiceSearchQuery}
                          onChange={e => setInvoiceSearchQuery(e.target.value)}
                        />
                        {invoiceSearchQuery && (
                          <button
                            type="button"
                            onClick={() => setInvoiceSearchQuery("")}
                            className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>

                      {/* Lista scrolleable con Checkboxes */}
                      {loadingSupplierInvoices ? (
                        <div className="py-4 text-center text-xs text-purple-600 dark:text-purple-400 flex items-center justify-center gap-2">
                          <Loader2 className="w-4 h-4 animate-spin" /> Buscando facturas del proveedor...
                        </div>
                      ) : filteredPendingInvoices.length > 0 ? (
                        <div className="max-h-60 overflow-y-auto space-y-1.5 p-1 bg-white/70 dark:bg-slate-900/60 border border-purple-200/70 dark:border-purple-800/50 rounded-xl">
                          {filteredPendingInvoices.map((inv: any) => {
                            const invId = String(inv.id)
                            const isChecked = (form.linked_invoice_ids || []).includes(invId)
                            const hasSaldo = Number(inv.saldo_pendiente || 0) > 0
                            const saldo = hasSaldo ? Number(inv.saldo_pendiente) : Number(inv.total || 0)

                            return (
                              <div
                                key={inv.id}
                                onClick={() => handleToggleInvoice(inv)}
                                className={`p-2.5 rounded-lg border transition flex items-center justify-between gap-3 text-xs cursor-pointer ${
                                  isChecked
                                    ? "bg-purple-100/80 dark:bg-purple-900/40 border-purple-400 dark:border-purple-600 shadow-xs"
                                    : "bg-white dark:bg-slate-800 border-purple-100 dark:border-purple-900/40 hover:border-purple-300 dark:hover:border-purple-700"
                                }`}
                              >
                                <div className="flex items-center gap-2.5 min-w-0">
                                  <input
                                    type="checkbox"
                                    checked={isChecked}
                                    onChange={() => {}} // Manejado por onClick del contenedor div
                                    className="w-4 h-4 rounded text-purple-600 focus:ring-purple-500 border-slate-300 cursor-pointer shrink-0"
                                  />
                                  <div className="min-w-0 space-y-0.5">
                                    <div className="flex items-center gap-2 flex-wrap">
                                      <span className="font-mono font-black text-purple-800 dark:text-purple-200">
                                        N° {inv.numero_factura}
                                      </span>
                                      {inv.supplier_nombre && !form.supplier_id && (
                                        <span className="font-semibold text-gray-700 dark:text-gray-300 truncate max-w-[150px]">
                                          {inv.supplier_nombre}
                                        </span>
                                      )}
                                      {inv.moneda && (
                                        <span className={`text-[9px] font-bold px-1.5 py-0.2 rounded ${
                                          inv.moneda === "BRL" 
                                            ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-300" 
                                            : "bg-blue-100 text-blue-800 dark:bg-blue-900/60 dark:text-blue-300"
                                        }`}>
                                          {inv.moneda}
                                        </span>
                                      )}
                                      {inv.condicion && (
                                        <span className="text-[9px] uppercase px-1 py-0.2 rounded bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-300">
                                          {inv.condicion}
                                        </span>
                                      )}
                                      {!hasSaldo && (
                                        <span className="text-[9px] px-1.5 py-0.2 rounded bg-slate-100 dark:bg-slate-800 text-slate-500 font-semibold border border-slate-200 dark:border-slate-700">
                                          {inv.estado === "pagada" ? "Registrada / Pagada" : "Saldo 0"}
                                        </span>
                                      )}
                                    </div>
                                    <div className="text-[10px] text-gray-500 dark:text-gray-400 flex items-center gap-2 flex-wrap">
                                      {inv.fecha_emision && <span>Emisión: {inv.fecha_emision}</span>}
                                      {inv.fecha_vencimiento && <span>• Venc: {inv.fecha_vencimiento}</span>}
                                      {inv.timbrado && <span>• Timb: {inv.timbrado}</span>}
                                    </div>
                                  </div>
                                </div>

                                <div className="text-right shrink-0">
                                  <div className="text-[9px] text-gray-400 font-medium">
                                    {hasSaldo ? "Saldo Pendiente" : "Total Factura"}
                                  </div>
                                  <div className="font-mono font-black text-purple-700 dark:text-purple-300 text-xs">
                                    {inv.moneda === "BRL"
                                      ? formatBRL(inv.saldo_pendiente_brl ?? saldo)
                                      : formatPYG(saldo)}
                                  </div>
                                  <span className={`text-[10px] font-bold ${isChecked ? "text-purple-700 dark:text-purple-300" : "text-gray-400"}`}>
                                    {isChecked ? "✓ Vinculada" : "+ Vincular"}
                                  </span>
                                </div>
                              </div>
                            )
                          })}
                        </div>
                      ) : (
                        <div className="p-3 bg-white/80 dark:bg-slate-900/60 rounded-xl border border-amber-200/80 dark:border-amber-800/50 space-y-1 text-xs">
                          <p className="text-amber-800 dark:text-amber-300 font-medium">
                            {form.proveedor
                              ? `No hay facturas pendientes para «${form.proveedor}» con ese criterio.`
                              : "No se encontraron facturas comerciales pendientes en Cuentas por Pagar."}
                          </p>
                          <p className="text-[11px] text-gray-500">
                            Podés desmarcar el filtro de proveedor para buscar en toda la empresa o registrar el gasto como anticipo/pago directo.
                          </p>
                        </div>
                      )}
                    </div>

                    <p className="text-[10px] text-purple-600 dark:text-purple-400">
                      ℹ️ Al guardar, se amortizará la deuda comercial en Cuentas por Pagar para cada factura seleccionada y no afectará el total de Gasto Operativo (OPEX).
                    </p>
                  </div>
                )}

                {form.es_anticipo_sueldo && (
                  <div className="mt-2 pt-2 border-t border-slate-200 dark:border-slate-700 space-y-3 animate-in fade-in">
                    {/* Encabezado con estado de SueldOK */}
                    <div className="flex items-center justify-between">
                      <label className="font-bold text-blue-900 dark:text-blue-200 block text-[11px] flex items-center gap-1.5">
                        <UserCheck className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                        Anticipo de Sueldo Aprobado en SueldOK *
                      </label>
                      <span className="text-[10px] text-blue-600 dark:text-blue-400 font-medium">
                        {sueldokAdvances.filter((a: any) => !a.ya_desembolsado).length} anticipos aprobados listos para desembolso
                      </span>
                    </div>

                    {/* Caso 1: Anticipo ya seleccionado de SueldOK */}
                    {(form.sueldok_sync_id || form.employee_nombre) && !advanceDropdownOpen ? (
                      <div className="p-3 bg-blue-50/90 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800 rounded-xl space-y-2 shadow-sm">
                        <div className="flex items-start justify-between gap-3">
                          <div className="space-y-1 min-w-0">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full bg-blue-200 dark:bg-blue-900/60 text-blue-800 dark:text-blue-200">
                                <Check className="w-3 h-3 text-blue-700 dark:text-blue-300" /> Anticipo Aprobado en SueldOK
                              </span>
                              {selectedSueldokAdvance?.fecha && (
                                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-200 dark:bg-slate-700 text-slate-700 dark:text-slate-300">
                                  Fecha: {selectedSueldokAdvance.fecha}
                                </span>
                              )}
                            </div>

                            <div className="text-sm font-bold text-gray-900 dark:text-gray-100 truncate flex items-center gap-1.5 mt-0.5">
                              <UserCircle2 className="w-4 h-4 text-blue-600 dark:text-blue-400 shrink-0" />
                              <span className="truncate">{selectedSueldokAdvance?.nombre || form.employee_nombre || "Colaborador"}</span>
                              {(selectedSueldokAdvance?.cargo || form.employee_ci) && (
                                <span className="text-[10px] px-1.5 py-0.5 rounded bg-blue-100 dark:bg-blue-900 text-blue-700 dark:text-blue-300 font-normal">
                                  {selectedSueldokAdvance?.cargo || "Colaborador"}
                                </span>
                              )}
                            </div>

                            <div className="text-xs text-gray-600 dark:text-gray-300 flex flex-wrap items-center gap-x-3 gap-y-1">
                              {(selectedSueldokAdvance?.ci || form.employee_ci) && (
                                <span>
                                  C.I.: <strong className="font-mono text-blue-700 dark:text-blue-300">{selectedSueldokAdvance?.ci || form.employee_ci}</strong>
                                </span>
                              )}
                              {(selectedSueldokAdvance?.motivo || form.descripcion) && (
                                <span className="text-[11px] text-gray-500 italic">
                                  Motivo: "{selectedSueldokAdvance?.motivo || form.descripcion}"
                                </span>
                              )}
                            </div>
                          </div>

                          <div className="text-right shrink-0">
                            <div className="text-[10px] uppercase font-bold text-gray-400">Monto Aprobado</div>
                            <div className="text-base font-black font-mono text-blue-700 dark:text-blue-300">
                              ₲ {formatPYG(selectedSueldokAdvance?.monto || form.monto)}
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center justify-between pt-2 border-t border-blue-200/80 dark:border-blue-800/60 text-xs">
                          <button
                            type="button"
                            onClick={() => {
                              setAdvanceSearchQuery("")
                              setAdvanceDropdownOpen(true)
                            }}
                            className="text-blue-700 dark:text-blue-300 hover:text-blue-900 dark:hover:text-blue-100 font-semibold flex items-center gap-1 hover:underline"
                          >
                            <Search className="w-3.5 h-3.5" /> Cambiar Anticipo / Buscar otro
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setForm((prev: any) => ({
                                ...prev,
                                sueldok_sync_id: "",
                                employee_id: "",
                                employee_nombre: "",
                                employee_ci: "",
                                proveedor: "",
                                ruc: "",
                                monto: "",
                                exentas: "",
                              }))
                              setAdvanceSearchQuery("")
                              setAdvanceDropdownOpen(true)
                            }}
                            className="text-rose-500 hover:text-rose-700 font-semibold flex items-center gap-1 hover:underline"
                          >
                            <X className="w-3.5 h-3.5" /> Quitar selección
                          </button>
                        </div>
                      </div>
                    ) : (
                      /* Caso 2: Buscador ágil de Anticipos Aprobados en SueldOK */
                      <div className="relative" ref={advanceSearchRef}>
                        <div className="relative">
                          <input
                            type="text"
                            placeholder="Buscar anticipo aprobado en SueldOK por nombre, C.I., motivo..."
                            className="input-field w-full text-xs pl-8 pr-8 border-blue-300 dark:border-blue-700 focus:ring-blue-500 font-semibold"
                            value={advanceSearchQuery}
                            onFocus={() => {
                              if (sueldokAdvances.length === 0) {
                                setLoadingAdvances(true)
                                api.expenses.sueldokAdvances()
                                  .then(list => setSueldokAdvances(list))
                                  .catch(() => {})
                                  .finally(() => setLoadingAdvances(false))
                              }
                              setAdvanceDropdownOpen(true)
                            }}
                            onChange={e => {
                              setAdvanceSearchQuery(e.target.value)
                              setAdvanceDropdownOpen(true)
                            }}
                          />
                          <Search className="w-4 h-4 text-blue-500 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                          {advanceSearchQuery ? (
                            <button
                              type="button"
                              onClick={() => setAdvanceSearchQuery("")}
                              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                            >
                              <X className="w-3.5 h-3.5" />
                            </button>
                          ) : (
                            <ChevronDown className="w-4 h-4 text-blue-400 absolute right-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                          )}
                        </div>

                        {advanceDropdownOpen && (
                          <div className="absolute left-0 right-0 top-full mt-1 z-50 bg-white dark:bg-slate-900 border border-blue-200 dark:border-blue-800 rounded-xl shadow-2xl max-h-64 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 animate-in fade-in-50 zoom-in-95">
                            <div className="px-3 py-1.5 bg-blue-50/80 dark:bg-blue-950/50 text-[10px] font-bold text-blue-900 dark:text-blue-300 uppercase tracking-wider flex justify-between items-center sticky top-0 z-10 backdrop-blur-sm border-b border-blue-100 dark:border-blue-900/50">
                              <span>Anticipos Aprobados en SueldOK ({filteredSueldokAdvances.length})</span>
                              {loadingAdvances && <Loader2 className="w-3 h-3 animate-spin text-blue-500" />}
                            </div>

                            {filteredSueldokAdvances.length === 0 && !loadingAdvances && (
                              <div className="p-4 text-center text-xs text-gray-500 dark:text-gray-400">
                                {advanceSearchQuery ? (
                                  <>No se encontraron anticipos aprobados con "<strong>{advanceSearchQuery}</strong>"</>
                                ) : (
                                  <>No hay anticipos pendientes con estado Aprobado en SueldOK.</>
                                )}
                              </div>
                            )}

                            {filteredSueldokAdvances.map((adv: any) => {
                              const isSelected = form.sueldok_sync_id === adv.id
                              return (
                                <div
                                  key={adv.id}
                                  className={`p-2.5 text-xs hover:bg-blue-50 dark:hover:bg-blue-950/50 cursor-pointer transition flex items-center justify-between gap-3 ${
                                    isSelected ? "bg-blue-100/60 dark:bg-blue-900/40" : ""
                                  }`}
                                  onMouseDown={() => {
                                    handleSelectSueldokAdvance(adv)
                                  }}
                                >
                                  <div className="space-y-0.5 min-w-0">
                                    <div className="font-bold text-gray-900 dark:text-gray-100 flex items-center gap-1.5 truncate">
                                      <UserCircle2 className="w-4 h-4 text-blue-600 dark:text-blue-400 shrink-0" />
                                      <span className="truncate">{adv.nombre}</span>
                                      {adv.cargo && (
                                        <span className="text-[10px] px-1.5 py-0.2 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-normal">
                                          {adv.cargo}
                                        </span>
                                      )}
                                      <span className="text-[9px] font-extrabold px-1.5 py-0.2 rounded bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                                        Aprobado SueldOK
                                      </span>
                                    </div>
                                    <div className="text-[11px] text-gray-500 dark:text-gray-400 flex flex-wrap items-center gap-x-2">
                                      <span>C.I.: <strong className="font-mono text-blue-700 dark:text-blue-300">{adv.ci || "S/D"}</strong></span>
                                      {adv.motivo && <span className="italic">Motivo: "{adv.motivo}"</span>}
                                      {adv.fecha && <span className="text-[10px]">Fecha: {adv.fecha}</span>}
                                      {adv.ya_desembolsado && (
                                        <span className="text-[9px] font-bold text-amber-600 bg-amber-50 dark:bg-amber-950 px-1 rounded border border-amber-200 dark:border-amber-800">
                                          ⚠️ Ya desembolsado en caja chica
                                        </span>
                                      )}
                                    </div>
                                  </div>

                                  <div className="text-right shrink-0">
                                    <div className="text-[10px] text-gray-400 font-medium">Monto Aprobado</div>
                                    <div className="font-black font-mono text-blue-700 dark:text-blue-300 text-sm">
                                      ₲ {formatPYG(adv.monto)}
                                    </div>
                                  </div>
                                </div>
                              )
                            })}
                          </div>
                        )}
                      </div>
                    )}

                    {/* Fila con Periodo de Nómina y Cantidad de Cuotas */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 border-t border-blue-100 dark:border-blue-900/40">
                      <div>
                        <label className="text-[11px] font-bold text-blue-900 dark:text-blue-200 block mb-1">
                          Periodo de Nómina para Descuento (Mes) *
                        </label>
                        <input
                          type="month"
                          required
                          className="input-field w-full text-xs font-mono"
                          value={form.periodo_nomina || ""}
                          onChange={e => setForm((prev: any) => ({ ...prev, periodo_nomina: e.target.value }))}
                        />
                        <p className="text-[10px] text-gray-500 mt-0.5">Mes en el que SueldOK deducirá el anticipo del salario neto.</p>
                      </div>

                      <div>
                        <label className="text-[11px] font-bold text-blue-900 dark:text-blue-200 block mb-1">
                          Cantidad de Cuotas de Descuento
                        </label>
                        <select
                          className="input-field w-full text-xs"
                          value={form.cuotas_anticipo || "1"}
                          onChange={e => setForm((prev: any) => ({ ...prev, cuotas_anticipo: e.target.value }))}
                        >
                          <option value="1">1 cuota (descuento íntegro fin de mes)</option>
                          <option value="2">2 cuotas mensuales consecutivas</option>
                          <option value="3">3 cuotas mensuales consecutivas</option>
                          <option value="4">4 cuotas mensuales consecutivas</option>
                        </select>
                        <p className="text-[10px] text-gray-500 mt-0.5">Si se divide, se amortizará en partes iguales.</p>
                      </div>
                    </div>

                    {/* Alerta de encuadre contable y fiscal */}
                    <div className="p-2.5 rounded-lg bg-blue-50/70 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800 text-[11px] text-blue-800 dark:text-blue-300 flex items-start gap-2">
                      <AlertCircle className="w-4 h-4 shrink-0 text-blue-600 mt-0.5" />
                      <div>
                        <strong>Tratamiento Contable y Fiscal:</strong> Los anticipos de sueldo son un activo exigible (cuenta a cobrar al personal), no un gasto operativo ni compra gravada. El sistema registrará el comprobante como <strong>Recibo de Dinero / Vale de Anticipo</strong> exento de IVA y lo vinculará automáticamente al módulo de nóminas de SueldOK.
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {/* Moneda y Montos */}
              <div className="space-y-2 p-3 bg-slate-50 dark:bg-slate-900/60 rounded-xl border border-slate-200 dark:border-slate-700">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-bold text-gray-700 dark:text-gray-300 uppercase">
                    Moneda de Facturación / Compra
                  </label>
                  <div className="flex items-center bg-slate-200 dark:bg-slate-800 p-0.5 rounded-lg text-[11px] font-bold">
                    <button
                      type="button"
                      onClick={() => setForm((prev: any) => ({ ...prev, moneda: "PYG", monto_brl: "" }))}
                      className={`px-3 py-1 rounded transition ${
                        form.moneda === "PYG" ? "bg-white dark:bg-slate-900 shadow-xs text-slate-900 dark:text-white" : "text-slate-500"
                      }`}
                    >
                      🇵🇾 En Guaraníes (₲)
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        const tc = Number(form.tipo_cambio) || 1350
                        const brlVal = form.monto ? (Number(form.monto) / tc).toFixed(2) : ""
                        setForm((prev: any) => ({ ...prev, moneda: "BRL", monto_brl: brlVal, tipo_cambio: String(tc) }))
                      }}
                      className={`px-3 py-1 rounded transition ${
                        form.moneda === "BRL" ? "bg-emerald-600 text-white shadow-xs" : "text-slate-500"
                      }`}
                    >
                      🇧🇷 En Reales (R$)
                    </button>
                  </div>
                </div>

                {form.moneda === "BRL" ? (
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 border-t border-slate-200 dark:border-slate-800">
                    <div>
                      <label className="font-bold text-emerald-800 dark:text-emerald-300 block mb-1">
                        Monto Final Reales (R$) *
                      </label>
                      <input
                        type="number"
                        step="0.01"
                        required
                        placeholder="Ej: 250.00"
                        className="input-field w-full text-xs font-mono font-bold text-right border-emerald-400 dark:border-emerald-600 text-emerald-600"
                        value={form.monto_brl || ""}
                        onChange={(e) => {
                          const brl = e.target.value
                          const tc = Number(form.tipo_cambio) || 1350
                          const pyg = Math.round(Number(brl) * tc)
                          setForm((prev: any) => ({ ...prev, monto_brl: brl, monto: String(pyg) }))
                        }}
                      />
                    </div>

                    <div>
                      <label className="font-bold text-slate-600 dark:text-slate-400 block mb-1">
                        Cotización R$ (₲ / R$) *
                      </label>
                      <CurrencyInput
                        currency="PYG"
                        required
                        value={form.tipo_cambio || "1350"}
                        onChangeValue={(tc) => {
                          const validTc = tc || 1
                          const pyg = Math.round(Number(form.monto_brl || 0) * validTc)
                          setForm((prev: any) => ({ ...prev, tipo_cambio: String(validTc), monto: String(pyg) }))
                        }}
                        className="input-field w-full text-xs font-mono font-bold text-right"
                      />
                    </div>

                    <div>
                      <label className="font-bold text-slate-600 dark:text-slate-400 block mb-1">
                        Eq. Fiscal Guaraníes (₲)
                      </label>
                      <div className="input-field w-full text-xs font-mono font-black text-right bg-slate-100 dark:bg-slate-800 flex items-center justify-end px-3">
                        {formatPYG(Number(form.monto) || 0)}
                      </div>
                    </div>
                  </div>
                ) : (
                  <div>
                    <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Monto Total (PYG) *</label>
                    <CurrencyInput
                      required
                      currency="PYG"
                      placeholder="ej: 150.000"
                      className="input-field w-full text-xs font-mono font-bold text-right"
                      value={form.monto}
                      onChangeValue={(num) => setForm({ ...form, monto: String(num) })}
                    />
                  </div>
                )}
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Fecha de Emisión</label>
                <input
                  type="date"
                  className="input-field w-full text-xs font-mono"
                  value={form.fecha_gasto}
                  onChange={e => setForm({ ...form, fecha_gasto: e.target.value })}
                />
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Descripción / Justificación del Gasto *</label>
                <input
                  type="text"
                  required
                  placeholder="ej: Compra de bolsas biodegradables para panadería"
                  className="input-field w-full text-xs"
                  value={form.descripcion}
                  onChange={e => setForm({ ...form, descripcion: e.target.value })}
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div ref={categoryDropdownRef} className="relative">
                  <div className="flex items-center justify-between mb-1">
                    <label className="font-bold text-gray-700 dark:text-gray-300 block text-xs">
                      Categoría de Gasto / Tipo
                    </label>
                    {form.category_id && (
                      <button
                        type="button"
                        onClick={() => {
                          setForm({ ...form, category_id: "" })
                          setCategorySearchQuery("")
                        }}
                        className="text-[10px] text-gray-400 hover:text-rose-500 font-semibold cursor-pointer"
                      >
                        Limpiar
                      </button>
                    )}
                  </div>

                  {/* Trigger Button */}
                  <div
                    onClick={() => {
                      const next = !categoryDropdownOpen
                      setCategoryDropdownOpen(next)
                      if (next) {
                        setTimeout(() => categorySearchInputRef.current?.focus(), 50)
                      }
                    }}
                    className={`input-field w-full text-xs flex items-center justify-between gap-2 cursor-pointer transition select-none bg-white dark:bg-slate-900 border ${
                      categoryDropdownOpen
                        ? "border-indigo-500 ring-2 ring-indigo-500/20 shadow-sm"
                        : form.category_id
                        ? "border-indigo-300 dark:border-indigo-700 font-semibold text-slate-800 dark:text-slate-100"
                        : "border-slate-300 dark:border-slate-700 text-gray-400"
                    }`}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <Tag className={`w-3.5 h-3.5 shrink-0 ${form.category_id ? "text-indigo-600 dark:text-indigo-400" : "text-gray-400"}`} />
                      <span className="truncate">
                        {form.category_id ? catName(form.category_id) : "Buscar o seleccionar tipo de gasto..."}
                      </span>
                    </div>
                    <ChevronDown className={`w-4 h-4 text-gray-400 shrink-0 transition-transform ${categoryDropdownOpen ? "rotate-180" : ""}`} />
                  </div>

                  {/* Dropdown flotante con buscador */}
                  {categoryDropdownOpen && (
                    <div className="absolute left-0 right-0 top-full mt-1 z-50 bg-white dark:bg-slate-800 rounded-xl shadow-2xl border border-slate-200 dark:border-slate-700 p-2 space-y-2 animate-in fade-in zoom-in-95 duration-100">
                      {/* Campo de búsqueda */}
                      <div className="relative">
                        <Search className="w-3.5 h-3.5 text-gray-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                        <input
                          ref={categorySearchInputRef}
                          type="text"
                          value={categorySearchQuery}
                          onChange={e => setCategorySearchQuery(e.target.value)}
                          placeholder="Buscar tipo de gasto (ej: flete, climatización, honorarios)..."
                          className="w-full pl-8 pr-7 py-1.5 text-xs bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg focus:outline-none focus:ring-1 focus:ring-indigo-500 font-medium"
                          onClick={e => e.stopPropagation()}
                        />
                        {categorySearchQuery && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              setCategorySearchQuery("")
                              categorySearchInputRef.current?.focus()
                            }}
                            className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 p-0.5 rounded-full cursor-pointer"
                          >
                            <X className="w-3 h-3" />
                          </button>
                        )}
                      </div>

                      {/* Lista de categorías filtradas */}
                      <div className="max-h-56 overflow-y-auto space-y-0.5 divide-y divide-slate-50 dark:divide-slate-750">
                        <button
                          type="button"
                          onClick={() => {
                            setForm({ ...form, category_id: "" })
                            setCategoryDropdownOpen(false)
                            setCategorySearchQuery("")
                          }}
                          className={`w-full text-left px-2.5 py-1.5 rounded-lg text-xs transition flex items-center justify-between text-gray-500 hover:bg-slate-100 dark:hover:bg-slate-700 cursor-pointer ${
                            !form.category_id ? "bg-slate-100 dark:bg-slate-700/50 font-bold text-indigo-600 dark:text-indigo-300" : ""
                          }`}
                        >
                          <span>(Sin Categoría específica)</span>
                          {!form.category_id && <Check className="w-3.5 h-3.5 text-indigo-600" />}
                        </button>

                        {filteredCategories.map(c => {
                          const isSelected = form.category_id === c.id
                          return (
                            <button
                              key={c.id}
                              type="button"
                              onClick={() => {
                                setForm({ ...form, category_id: c.id })
                                setCategoryDropdownOpen(false)
                                setCategorySearchQuery("")
                              }}
                              className={`w-full text-left px-2.5 py-2 rounded-lg text-xs transition flex items-center justify-between cursor-pointer ${
                                isSelected
                                  ? "bg-indigo-50 dark:bg-indigo-950/50 text-indigo-900 dark:text-indigo-200 font-bold border border-indigo-200 dark:border-indigo-800"
                                  : "text-gray-700 dark:text-gray-300 hover:bg-slate-100 dark:hover:bg-slate-700"
                              }`}
                            >
                              <span className="truncate">{c.nombre}</span>
                              {isSelected && <Check className="w-3.5 h-3.5 text-indigo-600 shrink-0 ml-1.5" />}
                            </button>
                          )
                        })}

                        {filteredCategories.length === 0 && (
                          <div className="py-4 text-center text-gray-400 text-xs italic">
                            No se encontraron categorías para "{categorySearchQuery}".
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>

                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Centro de Costo / Sector Imputado</label>
                  <select
                    className="input-field w-full text-xs"
                    value={form.cost_center_id}
                    onChange={e => setForm({ ...form, cost_center_id: e.target.value })}
                  >
                    <option value="">Seleccionar Sector...</option>
                    {costCenters.map(cc => (
                      <option key={cc.id} value={cc.id}>{cc.nombre}</option>
                    ))}
                  </select>
                </div>
              </div>

              {/* Asignación de Fondo Fijo / Caja Chica */}
              <div className="p-3 bg-slate-50 dark:bg-slate-900/60 rounded-xl border border-slate-200 dark:border-slate-700 space-y-1">
                <label className="font-bold text-gray-700 dark:text-gray-300 block text-xs flex items-center gap-1.5">
                  <PiggyBank className="w-4 h-4 text-indigo-600" />
                  Asignación a Caja Chica / Fondo Fijo (Opcional)
                </label>
                <select
                  className="input-field w-full text-xs"
                  value={form.fund_id || ""}
                  onChange={e => setForm({ ...form, fund_id: e.target.value })}
                >
                  <option value="">Ninguno — Gasto Corporativo / Institucional (Banco, Cheque o Bóveda)</option>
                  {funds.filter(f => f.activo).map(f => (
                    <option key={f.id} value={f.id}>
                      {f.nombre} — Custodio: {f.custodio_nombre || "Sin custodio"} (Saldo: {formatPYG(f.saldo_actual)})
                    </option>
                  ))}
                </select>
                <p className="text-[10px] text-gray-500">
                  Seleccione únicamente si este comprobante fue pagado en efectivo de la gaveta del custodio para solicitar su reposición en rendición de cuentas.
                </p>
              </div>

              {/* DATOS FISCALES DEL COMPROBANTE */}
              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-700 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-slate-800 dark:text-slate-200 text-xs flex items-center gap-1.5">
                    <FileText className="w-4 h-4 text-indigo-600" />
                    Datos Fiscales del Comprobante (SET / DNIT)
                  </span>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => {
                        const m = Number(form.monto) || 0
                        setForm({ ...form, iva_10: m > 0 ? String(Math.round(m / 11)) : "", iva_5: "", exentas: "" })
                      }}
                      className="px-2 py-0.5 rounded bg-indigo-100 hover:bg-indigo-200 text-indigo-700 text-[10px] font-bold"
                    >
                      Calcular IVA 10%
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        const m = Number(form.monto) || 0
                        setForm({ ...form, iva_5: m > 0 ? String(Math.round(m / 21)) : "", iva_10: "", exentas: "" })
                      }}
                      className="px-2 py-0.5 rounded bg-indigo-100 hover:bg-indigo-200 text-indigo-700 text-[10px] font-bold"
                    >
                      Calcular IVA 5%
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        const m = Number(form.monto) || 0
                        setForm({ ...form, exentas: m > 0 ? String(m) : "", iva_10: "", iva_5: "" })
                      }}
                      className="px-2 py-0.5 rounded bg-slate-200 hover:bg-slate-300 text-slate-700 text-[10px] font-bold"
                    >
                      Exenta
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                  <div>
                    <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">Tipo de Comprobante</label>
                    <select
                      className="input-field w-full text-xs"
                      value={form.tipo_comprobante}
                      onChange={e => setForm({ ...form, tipo_comprobante: e.target.value })}
                    >
                      <option value="factura_contado">Factura Contado</option>
                      <option value="factura_credito">Factura Crédito</option>
                      <option value="autofactura">Autofactura</option>
                      <option value="boleta_resguardo">Boleta de Resguardo</option>
                      <option value="recibo_dinero">Recibo de Dinero</option>
                    </select>
                  </div>
                  <div className="col-span-2">
                    <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">Proveedor / Beneficiario</label>
                    <div className="relative">
                      <input
                        type="text"
                        placeholder="Buscar proveedor por nombre o RUC..."
                        className="input-field w-full text-xs"
                        value={supplierSearch || form.proveedor}
                        onFocus={async () => {
                          if (suppliersList.length === 0) {
                            setLoadingSuppliers(true)
                            try {
                              const list = await api.purchases.listSuppliers()
                              setSuppliersList(list)
                            } catch {}
                            setLoadingSuppliers(false)
                          }
                          setSupplierDropdownOpen(true)
                        }}
                        onChange={async e => {
                          const q = e.target.value
                          setSupplierSearch(q)
                          setForm({ ...form, proveedor: q, ruc: "" })
                          setSupplierDropdownOpen(true)
                          if (q.length >= 2) {
                            setLoadingSuppliers(true)
                            try {
                              const list = await api.purchases.listSuppliers({ search: q })
                              setSuppliersList(list)
                            } catch {}
                            setLoadingSuppliers(false)
                          }
                        }}
                        onBlur={() => setTimeout(() => setSupplierDropdownOpen(false), 200)}
                      />
                      {supplierDropdownOpen && (
                        <div className="absolute left-0 right-0 top-full mt-1 z-50 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl shadow-xl max-h-52 overflow-y-auto">
                          {loadingSuppliers && (
                            <div className="p-3 text-xs text-slate-400 flex items-center gap-2">
                              <Loader2 className="w-3 h-3 animate-spin" /> Buscando...
                            </div>
                          )}
                          {!loadingSuppliers && suppliersList.length === 0 && (
                            <div className="p-3 text-xs text-slate-400">Sin resultados</div>
                          )}
                          {suppliersList
                            .filter(s => {
                              const q = (supplierSearch || "").toLowerCase()
                              if (!q) return true
                              return (
                                (s.razon_social || "").toLowerCase().includes(q) ||
                                (s.nombre_fantasia || "").toLowerCase().includes(q) ||
                                (s.ruc || "").includes(q)
                              )
                            })
                            .slice(0, 20)
                            .map(s => (
                              <button
                                key={s.id}
                                type="button"
                                className="w-full text-left px-3 py-2 hover:bg-indigo-50 dark:hover:bg-indigo-900/30 text-xs border-b border-slate-100 dark:border-slate-800 last:border-0"
                                onMouseDown={() => {
                                  const nombre = s.razon_social || s.nombre_fantasia || ""
                                  setForm((prev: any) => ({
                                    ...prev,
                                    supplier_id: s.id,
                                    proveedor: nombre,
                                    ruc: s.ruc || "",
                                    es_pago_proveedor: true,
                                  }))
                                  setFilterBySelectedSupplier(true)
                                  setIsAdvanceWithoutInvoice(false)
                                  setSupplierSearch("")
                                  setSupplierDropdownOpen(false)
                                  loadInvoicesForSupplier(s.id)
                                }}
                              >
                                <span className="font-semibold text-gray-800 dark:text-gray-200">{s.razon_social || s.nombre_fantasia}</span>
                                {s.nombre_fantasia && s.razon_social && (
                                  <span className="ml-1 text-slate-400">({s.nombre_fantasia})</span>
                                )}
                                {s.ruc && <span className="ml-2 font-mono text-indigo-500 text-[10px]">RUC: {s.ruc}</span>}
                              </button>
                            ))}
                        </div>
                      )}
                    </div>
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">RUC (se completa al seleccionar)</label>
                    <input
                      type="text"
                      placeholder="ej: 80012345-6"
                      className="input-field w-full text-xs font-mono"
                      value={form.ruc}
                      onChange={e => setForm({ ...form, ruc: e.target.value })}
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                  <div>
                    <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">Timbrado Fiscal</label>
                    <input
                      type="text"
                      maxLength={8}
                      placeholder="ej: 12345678"
                      className="input-field w-full text-xs font-mono"
                      value={form.timbrado}
                      onChange={e => setForm({ ...form, timbrado: e.target.value })}
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">N° Factura / Comprobante</label>
                    <input
                      type="text"
                      placeholder="ej: 001-001-0012345"
                      className="input-field w-full text-xs font-mono"
                      value={form.numero_factura}
                      onChange={e => setForm({ ...form, numero_factura: e.target.value })}
                    />
                  </div>

                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-1">
                  <div>
                    <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">IVA 10% (PYG)</label>
                    <CurrencyInput
                      currency="PYG"
                      placeholder="ej: 13.636"
                      className="input-field w-full text-xs font-mono text-emerald-600 font-bold text-right"
                      value={form.iva_10}
                      onChangeValue={(num, formatted) => setForm({ ...form, iva_10: String(num) })}
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">IVA 5% (PYG)</label>
                    <CurrencyInput
                      currency="PYG"
                      placeholder="ej: 0"
                      className="input-field w-full text-xs font-mono text-teal-600 font-bold text-right"
                      value={form.iva_5}
                      onChangeValue={(num, formatted) => setForm({ ...form, iva_5: String(num) })}
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-gray-600 dark:text-gray-400 block mb-1">Exentas (PYG)</label>
                    <CurrencyInput
                      currency="PYG"
                      placeholder="ej: 0"
                      className="input-field w-full text-xs font-mono text-right"
                      value={form.exentas}
                      onChangeValue={(num, formatted) => setForm({ ...form, exentas: String(num) })}
                    />
                  </div>
                </div>
              </div>

              {/* CLASIFICACIÓN CONTABLE: GASTO VS INVERSIÓN (ACTIVO FIJO) */}
              <div className="p-3.5 rounded-xl bg-purple-50/50 dark:bg-purple-950/20 border border-purple-200 dark:border-purple-800 space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Sparkles className="w-4 h-4 text-purple-600 dark:text-purple-400" />
                    <div>
                      <span className="font-bold text-purple-900 dark:text-purple-300 text-xs block">
                        Clasificación Contable: ¿Es Inversión / Activo Fijo?
                      </span>
                      <span className="text-[10px] text-purple-700 dark:text-purple-400">
                        Marcar si se adquiere un bien de uso que se amortizará en varios meses (ej: maquinarias, computadoras, estanterías).
                      </span>
                    </div>
                  </div>
                  <input
                    type="checkbox"
                    id="es_inversion_chk"
                    className="w-4 h-4 rounded text-purple-600 focus:ring-purple-500 cursor-pointer"
                    checked={form.es_inversion}
                    onChange={e => setForm({ ...form, es_inversion: e.target.checked })}
                  />
                </div>

                {form.es_inversion && (
                  <div className="space-y-2.5 pt-2 border-t border-purple-200/60 dark:border-purple-800/60 animate-in fade-in">
                    <p className="text-[10px] text-purple-800 dark:text-purple-300 bg-purple-100/60 dark:bg-purple-900/40 p-2 rounded-lg font-medium">
                      ✓ Al aprobarse y reponerse esta rendición, el sistema dará de alta automáticamente este ítem en el módulo contable de <strong>Activos Fijos (Cta 1.2.01 Bienes de Uso)</strong> para su amortización acumulada.
                    </p>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                      <div>
                        <label className="text-[11px] font-bold text-purple-900 dark:text-purple-300 block mb-1">Nombre del Activo Fijo *</label>
                        <input
                          type="text"
                          required={form.es_inversion}
                          placeholder="ej: Cortadora de Fiambre Marani 300mm"
                          className="input-field w-full text-xs"
                          value={form.asset_nombre}
                          onChange={e => setForm({ ...form, asset_nombre: e.target.value })}
                        />
                      </div>
                      <div>
                        <label className="text-[11px] font-bold text-purple-900 dark:text-purple-300 block mb-1">Código Interno / Placa (Opcional)</label>
                        <input
                          type="text"
                          placeholder="ej: AF-PAN-004"
                          className="input-field w-full text-xs font-mono"
                          value={form.asset_codigo_interno}
                          onChange={e => setForm({ ...form, asset_codigo_interno: e.target.value })}
                        />
                      </div>
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                      <div>
                        <label className="text-[11px] font-bold text-purple-900 dark:text-purple-300 block mb-1">Categoría del Bien</label>
                        <select
                          className="input-field w-full text-xs"
                          value={form.asset_categoria}
                          onChange={e => {
                            const cat = e.target.value
                            let vida = 60
                            if (cat === "maquinarias_equipos" || cat === "muebles_equipos" || cat === "instalaciones") vida = 120
                            if (cat === "equipos_informatica") vida = 48
                            if (cat === "vehiculos") vida = 60
                            setForm({ ...form, asset_categoria: cat, asset_vida_util_meses: vida })
                          }}
                        >
                          <option value="maquinarias_equipos">Maquinarias y Equipos (10 años / 120m)</option>
                          <option value="muebles_equipos">Muebles y Útiles (10 años / 120m)</option>
                          <option value="equipos_informatica">Equipos de Informática (4 años / 48m)</option>
                          <option value="vehiculos">Vehículos y Rodados (5 años / 60m)</option>
                          <option value="instalaciones">Instalaciones y Mejoras (10 años / 120m)</option>
                        </select>
                      </div>
                      <div>
                        <label className="text-[11px] font-bold text-purple-900 dark:text-purple-300 block mb-1">Vida Útil Estimada (Meses)</label>
                        <input
                          type="number"
                          placeholder="ej: 60"
                          className="input-field w-full text-xs font-mono font-bold"
                          value={form.asset_vida_util_meses}
                          onChange={e => setForm({ ...form, asset_vida_util_meses: e.target.value })}
                        />
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {/* Adjuntar Comprobante Físico */}
              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-700 space-y-2">
                <label className="font-bold text-gray-700 dark:text-gray-300 block">
                  Comprobante Físico / Factura Digital (Foto o PDF)
                </label>
                <input
                  type="file"
                  ref={fileInputRef}
                  accept="image/*,application/pdf"
                  className="text-xs text-gray-500 file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100"
                  onChange={e => setComprobanteFile(e.target.files?.[0] || null)}
                />
              </div>

              <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-700">
                <button
                  type="button"
                  onClick={() => setShowForm(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={uploadingComprobante}
                  className="btn-primary text-xs px-5 py-2 flex items-center gap-2"
                >
                  {uploadingComprobante ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                  {uploadingComprobante ? "Subiendo Comprobante..." : editingExpenseId ? "Guardar Cambios" : "Guardar Comprobante"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: NUEVO FONDO FIJO */}
      {showFundForm && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 overflow-y-auto">
          <div className="bg-white dark:bg-slate-800 rounded-2xl max-w-lg w-full p-6 shadow-2xl border border-slate-200 dark:border-slate-700 space-y-4 my-8">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
              <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                <PiggyBank className="w-5 h-5 text-indigo-600" /> Crear Fondo Fijo / Caja Chica Descentralizada
              </h3>
              <button onClick={() => setShowFundForm(false)} className="text-gray-400 hover:text-gray-600">
                <XCircle className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleCreateFund} className="space-y-4 text-xs">
              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Nombre de la Caja / Fondo *</label>
                <input
                  type="text"
                  required
                  placeholder="ej: Caja Chica Panadería / Salón Central"
                  className="input-field w-full text-xs"
                  value={fundForm.nombre}
                  onChange={e => setFundForm({ ...fundForm, nombre: e.target.value })}
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Monto Autorizado (PYG) *</label>
                  <CurrencyInput
                    required
                    currency="PYG"
                    placeholder="ej: 1.000.000"
                    className="input-field w-full text-xs font-mono font-bold text-right"
                    value={fundForm.monto_autorizado}
                    onChangeValue={(num, formatted) => setFundForm({ ...fundForm, monto_autorizado: String(num) })}
                  />
                </div>

                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Límite Máximo por Gasto (PYG)</label>
                  <CurrencyInput
                    currency="PYG"
                    placeholder="ej: 200.000"
                    className="input-field w-full text-xs font-mono text-right"
                    value={fundForm.monto_maximo_por_gasto}
                    onChangeValue={(num, formatted) => setFundForm({ ...fundForm, monto_maximo_por_gasto: String(num) })}
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Centro de Costo / Sector Asignado</label>
                  <select
                    className="input-field w-full text-xs"
                    value={fundForm.cost_center_id}
                    onChange={e => setFundForm({ ...fundForm, cost_center_id: e.target.value })}
                  >
                    <option value="">Sin sector específico (Global)</option>
                    {costCenters.map(cc => (
                      <option key={cc.id} value={cc.id}>{cc.nombre}</option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Custodio Responsable (Encargado)</label>
                  <select
                    className="input-field w-full text-xs"
                    value={fundForm.custodio_id}
                    onChange={e => setFundForm({ ...fundForm, custodio_id: e.target.value })}
                  >
                    <option value="">Seleccionar custodio responsable...</option>
                    {systemUsers.map((u: any) => (
                      <option key={u.id} value={u.id}>
                        {u.nombre} ({u.email || u.rol})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {/* OPCIÓN: DOTACIÓN INICIAL DESDE TESORERÍA */}
              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-700 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <span className="font-bold text-slate-800 dark:text-slate-200 text-xs block">
                      Dotación Inicial de Efectivo
                    </span>
                    <span className="text-[10px] text-slate-500">
                      Desembolsar de inmediato el efectivo a la apertura desde Bóveda Central o Banco.
                    </span>
                  </div>
                  <input
                    type="checkbox"
                    id="dotacion_chk"
                    className="w-4 h-4 rounded text-indigo-600 focus:ring-indigo-500 cursor-pointer"
                    checked={fundForm.dotacion_inicial}
                    onChange={e => setFundForm({ ...fundForm, dotacion_inicial: e.target.checked })}
                  />
                </div>

                {fundForm.dotacion_inicial && (
                  <div className="space-y-3 pt-2 border-t border-slate-200 dark:border-slate-700 animate-in fade-in">
                    <div>
                      <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">Medio de Desembolso</label>
                      <select
                        className="input-field w-full text-xs font-semibold"
                        value={fundForm.medio_dotacion}
                        onChange={e => setFundForm({ ...fundForm, medio_dotacion: e.target.value })}
                      >
                        <option value="EFECTIVO_BOVEDA">Efectivo Físico desde Bóveda Central (Gaveta)</option>
                        <option value="DEBITO_BANCARIO">Transferencia / Débito Bancario</option>
                      </select>
                    </div>

                    {fundForm.medio_dotacion === "EFECTIVO_BOVEDA" ? (
                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">Caja Bóveda de Origen</label>
                        <select
                          className="input-field w-full text-xs"
                          value={fundForm.caja_boveda_id}
                          onChange={e => setFundForm({ ...fundForm, caja_boveda_id: e.target.value })}
                        >
                          <option value="">Bóveda Central por defecto</option>
                          {cashRegisters.map(cr => (
                            <option key={cr.id} value={cr.id}>
                              {cr.nombre || `Caja ${cr.numero_caja}`}
                            </option>
                          ))}
                        </select>
                      </div>
                    ) : (
                      <div>
                        <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 block mb-1">Cuenta Bancaria de Origen</label>
                        <select
                          className="input-field w-full text-xs"
                          value={fundForm.bank_account_id}
                          onChange={e => setFundForm({ ...fundForm, bank_account_id: e.target.value })}
                        >
                          <option value="">Seleccionar cuenta bancaria...</option>
                          {bankAccounts.map(b => (
                            <option key={b.id} value={b.id}>
                              {b.alias ? `[${b.alias}] ` : ""}{b.banco || "Banco"} — {b.numero_cuenta} ({formatPYG(b.saldo_actual || 0)})
                            </option>
                          ))}
                        </select>
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-700">
                <button
                  type="button"
                  onClick={() => setShowFundForm(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700"
                >
                  Cancelar
                </button>
                <button type="submit" className="btn-primary text-xs px-4 py-2">
                  Crear Fondo Fijo
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: EDITAR FONDO FIJO */}
      {editingFund && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 overflow-y-auto">
          <div className="bg-white dark:bg-slate-800 rounded-2xl max-w-lg w-full p-6 shadow-2xl border border-slate-200 dark:border-slate-700 space-y-4 my-8">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
              <div>
                <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                  <PiggyBank className="w-5 h-5 text-indigo-600" /> Editar Fondo Fijo
                </h3>
                <p className="text-xs text-gray-400 mt-0.5">
                  Modificar límite autorizado, custodio responsable o estado del fondo
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEditingFund(null)}
                className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleSaveEditFund} className="space-y-4 text-xs">
              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Nombre de la Caja / Fondo *</label>
                <input
                  type="text"
                  required
                  placeholder="ej: Fondo Fijo - Administración"
                  className="input-field w-full text-xs"
                  value={editFundForm.nombre}
                  onChange={e => setEditFundForm({ ...editFundForm, nombre: e.target.value })}
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Monto Autorizado / Límite (PYG) *</label>
                  <CurrencyInput
                    required
                    currency="PYG"
                    placeholder="ej: 5.000.000"
                    className="input-field w-full text-xs font-mono font-bold text-right"
                    value={editFundForm.monto_autorizado}
                    onChangeValue={(num, formatted) => setEditFundForm({ ...editFundForm, monto_autorizado: String(num) })}
                  />
                  <span className="text-[10px] text-gray-400 mt-0.5 block">
                    Saldo real en gaveta: {formatPYG(editingFund.saldo_actual)}
                  </span>
                </div>

                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Límite Máximo por Gasto (PYG)</label>
                  <CurrencyInput
                    currency="PYG"
                    placeholder="ej: 500.000"
                    className="input-field w-full text-xs font-mono text-right"
                    value={editFundForm.monto_maximo_por_gasto}
                    onChangeValue={(num, formatted) => setEditFundForm({ ...editFundForm, monto_maximo_por_gasto: String(num) })}
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Centro de Costo / Sector Asignado</label>
                  <select
                    className="input-field w-full text-xs"
                    value={editFundForm.cost_center_id}
                    onChange={e => setEditFundForm({ ...editFundForm, cost_center_id: e.target.value })}
                  >
                    <option value="">Sin sector específico (Global)</option>
                    {costCenters.map(cc => (
                      <option key={cc.id} value={cc.id}>{cc.nombre}</option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Custodio Responsable (Encargado)</label>
                  <select
                    className="input-field w-full text-xs"
                    value={editFundForm.custodio_id}
                    onChange={e => setEditFundForm({ ...editFundForm, custodio_id: e.target.value })}
                  >
                    <option value="">Sin custodio asignado</option>
                    {systemUsers.map((u: any) => (
                      <option key={u.id} value={u.id}>
                        {u.nombre} ({u.email || u.rol})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-700 flex items-center justify-between">
                <div>
                  <span className="font-bold text-slate-800 dark:text-slate-200 text-xs block">
                    Estado del Fondo
                  </span>
                  <span className="text-[10px] text-slate-500">
                    Los fondos inactivos no aparecen en los selectores de pagos ni nuevas rendiciones.
                  </span>
                </div>
                <label className="relative inline-flex items-center cursor-pointer">
                  <input
                    type="checkbox"
                    className="sr-only peer"
                    checked={editFundForm.activo}
                    onChange={e => setEditFundForm({ ...editFundForm, activo: e.target.checked })}
                  />
                  <div className="w-9 h-5 bg-slate-300 peer-focus:outline-hidden rounded-full peer dark:bg-slate-700 peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-slate-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-indigo-600"></div>
                </label>
              </div>

              <div className="flex items-center justify-between pt-3 border-t border-slate-100 dark:border-slate-700">
                <button
                  type="button"
                  onClick={() => {
                    setFundToDelete(editingFund)
                  }}
                  className="px-3 py-2 rounded-xl text-xs font-semibold text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/40 flex items-center gap-1.5 transition"
                  title="Eliminar este fondo si no tiene historial activo"
                >
                  <Trash2 className="w-3.5 h-3.5" /> Eliminar Fondo
                </button>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setEditingFund(null)}
                    className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700 transition"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={savingEditFund}
                    className="btn-primary text-xs px-4 py-2 flex items-center gap-1.5 shadow-sm disabled:opacity-50"
                  >
                    {savingEditFund ? (
                      <>
                        <Loader2 className="w-3.5 h-3.5 animate-spin" /> Guardando...
                      </>
                    ) : (
                      <>
                        <Check className="w-3.5 h-3.5" /> Guardar Cambios
                      </>
                    )}
                  </button>
                </div>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: CONFIRMAR ELIMINAR FONDO */}
      {fundToDelete && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-800 rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 dark:border-slate-700 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
              <h3 className="text-base font-bold text-rose-600 flex items-center gap-2">
                <AlertTriangle className="w-5 h-5" /> Eliminar Fondo Fijo
              </h3>
              <button
                type="button"
                onClick={() => setFundToDelete(null)}
                className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="p-3.5 rounded-xl bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900/50 text-xs text-rose-800 dark:text-rose-200 space-y-2">
              <p className="font-bold">¿Seguro que deseás eliminar este fondo?</p>
              <p>Fondo: <span className="font-extrabold">{fundToDelete.nombre}</span></p>
              <p>Límite Autorizado: <span className="font-mono font-bold">{formatPYG(fundToDelete.monto_autorizado)}</span></p>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 pt-1">
                ⚠️ Si el fondo posee rendiciones o gastos históricos, el sistema impedirá el borrado para preservar la trazabilidad fiscal y sugerirá desactivarlo.
              </p>
            </div>
            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100 dark:border-slate-700">
              <button
                type="button"
                onClick={() => setFundToDelete(null)}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={deletingFund}
                onClick={handleDeleteFund}
                className="px-4 py-2 rounded-xl text-xs font-bold text-white bg-rose-600 hover:bg-rose-700 flex items-center gap-1.5 shadow-sm disabled:opacity-50"
              >
                {deletingFund ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" /> Eliminando...
                  </>
                ) : (
                  <>
                    <Trash2 className="w-3.5 h-3.5" /> Confirmar Eliminación
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: REPOSICIÓN DE FONDO */}
      {showReplenishForm && replenishFund && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-800 rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 dark:border-slate-700 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
              <div>
                <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                  <Landmark className="w-5 h-5 text-indigo-600" /> Reponer Fondo: {replenishFund.nombre}
                </h3>
                <p className="text-[11px] text-gray-400 mt-0.5">
                  Saldo actual: {formatPYG(replenishFund.saldo_actual)} de {formatPYG(replenishFund.monto_autorizado)}
                </p>
              </div>
              <button onClick={() => setShowReplenishForm(false)} className="text-gray-400 hover:text-gray-600">
                <XCircle className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleReplenish} className="space-y-4 text-xs">
              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Monto de Reposición (PYG) *</label>
                <CurrencyInput
                  required
                  currency="PYG"
                  placeholder="ej: 1.000.000"
                  className="input-field w-full text-xs font-mono font-bold text-right"
                  value={replenishForm.monto}
                  onChangeValue={(num, formatted) => setReplenishForm({ ...replenishForm, monto: String(num) })}
                />
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Cuenta Bancaria de Origen (Débito)</label>
                <select
                  className="input-field w-full text-xs"
                  value={replenishForm.bank_account_id}
                  onChange={e => setReplenishForm({ ...replenishForm, bank_account_id: e.target.value })}
                >
                  <option value="">Sin Débito Bancario Automático (Efectivo)</option>
                  {bankAccounts.map(b => (
                    <option key={b.id} value={b.id}>
                      {b.alias ? `[${b.alias}] ` : ""}{b.banco || "Banco"} — {b.numero_cuenta} ({formatPYG(b.saldo_actual || 0)})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">N° de Referencia / SIPAP</label>
                <input
                  type="text"
                  placeholder="ej: SIPAP-948293"
                  className="input-field w-full text-xs font-mono"
                  value={replenishForm.referencia}
                  onChange={e => setReplenishForm({ ...replenishForm, referencia: e.target.value })}
                />
              </div>

              <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-700">
                <button
                  type="button"
                  onClick={() => setShowReplenishForm(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={submittingReplenish}
                  className="btn-primary text-xs px-4 py-2 flex items-center gap-2"
                >
                  {submittingReplenish && <Loader2 className="w-4 h-4 animate-spin" />}
                  Confirmar Reposición
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: ARQUEO DE CAJA */}
      {showCountForm && countingFund && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-800 rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 dark:border-slate-700 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
              <div>
                <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                  <ClipboardCheck className="w-5 h-5 text-indigo-600" /> Arqueo Físico: {countingFund.nombre}
                </h3>
                <p className="text-[11px] text-gray-400 mt-0.5">
                  Saldo en sistema: {formatPYG(countingFund.saldo_actual)}
                </p>
              </div>
              <button onClick={() => setShowCountForm(false)} className="text-gray-400 hover:text-gray-600">
                <XCircle className="w-5 h-5" />
              </button>
            </div>

            {countResult ? (
              <div className="space-y-4 text-xs">
                <div className={`p-4 rounded-xl border ${
                  countResult.diferencia === 0
                    ? "bg-emerald-50 dark:bg-emerald-900/20 border-emerald-200"
                    : "bg-amber-50 dark:bg-amber-900/20 border-amber-200"
                }`}>
                  <h4 className="font-bold text-sm mb-2">Resultado del Arqueo</h4>
                  <div className="space-y-1">
                    <p>Saldo Esperado: <strong className="font-mono">{formatPYG(countResult.saldo_esperado)}</strong></p>
                    <p>Monto Contado: <strong className="font-mono">{formatPYG(countResult.monto_contado)}</strong></p>
                    <p className={`font-bold ${countResult.diferencia === 0 ? "text-emerald-600" : "text-red-600"}`}>
                      Diferencia: {countResult.diferencia > 0 ? "+" : ""}{formatPYG(countResult.diferencia)}
                    </p>
                  </div>
                </div>

                <div className="flex justify-end gap-2">
                  <button
                    onClick={() => setShowCountForm(false)}
                    className="btn-primary text-xs px-4 py-2"
                  >
                    Entendido
                  </button>
                </div>
              </div>
            ) : (
              <form onSubmit={handleSubmitCount} className="space-y-4 text-xs">
                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">
                    Monto Real Contado en Billetes/Monedas (PYG) *
                  </label>
                  <CurrencyInput
                    required
                    currency="PYG"
                    placeholder="ej: 850.000"
                    className="input-field w-full text-xs font-mono font-bold text-right"
                    value={countForm.monto_contado}
                    onChangeValue={(num, formatted) => setCountForm({ ...countForm, monto_contado: String(num) })}
                  />
                </div>

                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Observaciones de Auditoría</label>
                  <textarea
                    rows={2}
                    placeholder="ej: Faltante de 10.000 por comprobante pendiente de rendición"
                    className="input-field w-full text-xs"
                    value={countForm.observaciones}
                    onChange={e => setCountForm({ ...countForm, observaciones: e.target.value })}
                  />
                </div>

                <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-700">
                  <button
                    type="button"
                    onClick={() => setShowCountForm(false)}
                    className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={submittingCount}
                    className="btn-primary text-xs px-4 py-2 flex items-center gap-2"
                  >
                    {submittingCount && <Loader2 className="w-4 h-4 animate-spin" />}
                    Registrar Arqueo
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}

      {/* MODAL: DETALLE COMPLETO DEL FONDO FIJO (COMPROBANTES Y MOVIMIENTOS) */}
      <FundDetailModal
        fund={selectedFundForDetail}
        isOpen={!!selectedFundForDetail}
        onClose={() => setSelectedFundForDetail(null)}
        onRendir={handleRendirFromDetail}
      />

      {/* MODAL: POLÍTICAS DE APROBACIÓN */}
      {showThresholdForm && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-800 rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 dark:border-slate-700 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
              <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                <SlidersHorizontal className="w-5 h-5 text-indigo-600" /> Políticas de Aprobación & Auditoría
              </h3>
              <button onClick={() => setShowThresholdForm(false)} className="text-gray-400 hover:text-gray-600">
                <XCircle className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleSaveApprovalThreshold} className="space-y-4 text-xs">
              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">
                  Umbral de Aprobación Automática (PYG)
                </label>
                <p className="text-[11px] text-gray-400 mb-2">
                  Gastos con monto menor o igual se aprueban automáticamente sin requerir intervención de supervisión.
                </p>
                <CurrencyInput
                  required
                  currency="PYG"
                  placeholder="ej: 100.000"
                  className="input-field w-full text-xs font-mono font-bold text-right"
                  value={approvalThresholdForm}
                  onChangeValue={(num, formatted) => setApprovalThresholdForm(String(num))}
                />
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">
                  Tolerancia de Arqueo (PYG)
                </label>
                <p className="text-[11px] text-gray-400 mb-2">
                  Diferencias menores a este valor no disparan alerta roja de desvío en los arqueos.
                </p>
                <CurrencyInput
                  required
                  currency="PYG"
                  placeholder="ej: 5.000"
                  className="input-field w-full text-xs font-mono font-bold text-right"
                  value={toleranciaArqueoForm}
                  onChangeValue={(num, formatted) => setToleranciaArqueoForm(String(num))}
                />
              </div>

              <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-700">
                <button
                  type="button"
                  onClick={() => setShowThresholdForm(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700"
                >
                  Cancelar
                </button>
                <button type="submit" className="btn-primary text-xs px-4 py-2">
                  Guardar Políticas
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: NUEVA CATEGORÍA */}
      {showCategoryForm && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-800 rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 dark:border-slate-700 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
              <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                <Tag className="w-5 h-5 text-indigo-600" /> Nueva Categoría de Gasto
              </h3>
              <button onClick={() => setShowCategoryForm(false)} className="text-gray-400 hover:text-gray-600">
                <XCircle className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleCreateCategory} className="space-y-4 text-xs">
              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Nombre *</label>
                <input
                  type="text"
                  required
                  placeholder="ej: Mantenimiento de Heladeras"
                  className="input-field w-full text-xs"
                  value={catForm.nombre}
                  onChange={e => setCatForm({ ...catForm, nombre: e.target.value })}
                />
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Descripción</label>
                <input
                  type="text"
                  placeholder="ej: Servicios técnicos y repuestos de frío"
                  className="input-field w-full text-xs"
                  value={catForm.descripcion}
                  onChange={e => setCatForm({ ...catForm, descripcion: e.target.value })}
                />
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Presupuesto Mensual Máximo (PYG)</label>
                <CurrencyInput
                  currency="PYG"
                  placeholder="ej: 3.000.000"
                  className="input-field w-full text-xs font-mono font-bold text-right"
                  value={catForm.presupuesto_mensual}
                  onChangeValue={(num, formatted) => setCatForm({ ...catForm, presupuesto_mensual: String(num) })}
                />
              </div>

              <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-700">
                <button
                  type="button"
                  onClick={() => setShowCategoryForm(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700"
                >
                  Cancelar
                </button>
                <button type="submit" className="btn-primary text-xs px-4 py-2">
                  Guardar Categoría
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: NUEVO CENTRO DE COSTO */}
      {showSectorForm && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-800 rounded-2xl max-w-md w-full p-6 shadow-2xl border border-slate-200 dark:border-slate-700 space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 pb-3">
              <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                <Layers className="w-5 h-5 text-indigo-600" /> Nuevo Centro de Costo
              </h3>
              <button onClick={() => setShowSectorForm(false)} className="text-gray-400 hover:text-gray-600">
                <XCircle className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleCreateSector} className="space-y-4 text-xs">
              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Nombre del Sector *</label>
                <input
                  type="text"
                  required
                  placeholder="ej: Carnicería / Fiambrería"
                  className="input-field w-full text-xs"
                  value={sectorForm.nombre}
                  onChange={e => setSectorForm({ ...sectorForm, nombre: e.target.value })}
                />
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Tipo de Imputación</label>
                <select
                  className="input-field w-full text-xs"
                  value={sectorForm.tipo}
                  onChange={e => setSectorForm({ ...sectorForm, tipo: e.target.value })}
                >
                  <option value="sector">Sector Operativo (Gasto Directo)</option>
                  <option value="global">Gasto Global (Se prorratea entre todos los sectores)</option>
                </select>
              </div>

              {sectorForm.tipo === "sector" && (
                <div>
                  <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">Peso de Prorrateo</label>
                  <input
                    type="number"
                    step="0.1"
                    placeholder="1"
                    className="input-field w-full text-xs font-mono font-bold"
                    value={sectorForm.peso_prorateo}
                    onChange={e => setSectorForm({ ...sectorForm, peso_prorateo: e.target.value })}
                  />
                </div>
              )}

              <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-700">
                <button
                  type="button"
                  onClick={() => setShowSectorForm(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700"
                >
                  Cancelar
                </button>
                <button type="submit" className="btn-primary text-xs px-4 py-2">
                  Guardar Centro
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: PRESENTACIÓN DE RENDICIÓN DE CUENTAS (CUSTODIO) */}
      <RendicionCreateModal
        isOpen={showCreateRendicionModal}
        onClose={() => {
          setShowCreateRendicionModal(false)
          setRendicionCreateInitialExpenseIds([])
        }}
        onSuccess={() => {
          setShowCreateRendicionModal(false)
          setRendicionCreateInitialExpenseIds([])
          fetchRendiciones()
          fetchAll()
        }}
        funds={funds}
        initialFundId={rendicionCreateInitialFundId}
        initialSelectedExpenseIds={rendicionCreateInitialExpenseIds}
      />

      {/* MODAL: AUDITORÍA ITEM POR ITEM Y REPOSICIÓN (TESORERÍA) */}
      <RendicionAuditModal
        rendicionId={selectedRendicionForAuditId}
        isOpen={!!selectedRendicionForAuditId}
        onClose={() => setSelectedRendicionForAuditId(null)}
        onSuccess={() => {
          setSelectedRendicionForAuditId(null)
          fetchRendiciones()
          fetchAll()
        }}
        bankAccounts={bankAccounts}
        cashRegisters={cashRegisters}
      />

      {/* MODAL: LIQUIDACIÓN Y PAGO MULTIMEDIO DE GASTO OPERATIVO */}
      {paymentModalExpense && (
        <ExpensePaymentModal
          isOpen={!!paymentModalExpense}
          expense={paymentModalExpense}
          onClose={() => setPaymentModalExpense(null)}
          onSuccess={() => {
            setPaymentModalExpense(null)
            fetchAll()
          }}
        />
      )}

      {/* MODAL: REVERSIÓN DE PAGO DE GASTO / COMPROBANTE */}
      {revertModalExpense && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-in fade-in duration-200">
          <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl max-w-lg w-full p-6 border border-slate-200 dark:border-slate-700 space-y-5">
            <div className="flex items-start justify-between pb-3 border-b border-slate-100 dark:border-slate-700">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-amber-100 dark:bg-amber-950/60 text-amber-600 dark:text-amber-400 flex items-center justify-center">
                  <RotateCcw className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-gray-900 dark:text-white">
                    Revertir Condición de Pagado
                  </h3>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
                    Habilitar gasto para rendición de cuentas o liquidación en InteliMarket
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setRevertModalExpense(null)}
                disabled={revertingPayment}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 hover:bg-slate-100 dark:hover:bg-slate-700"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Resumen del gasto */}
            <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200/80 dark:border-slate-700/60 space-y-2 text-xs">
              <div className="flex justify-between items-start">
                <span className="text-gray-500">Descripción:</span>
                <span className="font-bold text-gray-900 dark:text-white text-right max-w-xs">{revertModalExpense.descripcion}</span>
              </div>
              {revertModalExpense.proveedor && (
                <div className="flex justify-between">
                  <span className="text-gray-500">Proveedor:</span>
                  <span className="font-medium text-gray-800 dark:text-gray-200">{revertModalExpense.proveedor}</span>
                </div>
              )}
              {revertModalExpense.numero_factura && (
                <div className="flex justify-between">
                  <span className="text-gray-500">Factura / Comprobante:</span>
                  <span className="font-mono font-semibold text-gray-800 dark:text-gray-200">N° {revertModalExpense.numero_factura}</span>
                </div>
              )}
              <div className="flex justify-between items-center pt-1 border-t border-slate-200/60 dark:border-slate-700/60">
                <span className="text-gray-500 font-semibold">Monto Total:</span>
                <span className="font-mono font-extrabold text-base text-gray-900 dark:text-white">
                  {formatPYG(revertModalExpense.monto)}
                </span>
              </div>
            </div>

            {/* Configuración de la Reversión */}
            <div className="space-y-3.5 text-xs">
              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">
                  Asignar a Caja Chica / Fondo Fijo <span className="text-indigo-600 font-normal">(Requerido para Rendición)</span>
                </label>
                <select
                  className="input-field w-full text-xs"
                  value={revertFundId}
                  onChange={e => setRevertFundId(e.target.value)}
                >
                  <option value="">-- Sin Fondo Fijo Asignado --</option>
                  {funds.map(f => (
                    <option key={f.id} value={f.id}>
                      {f.nombre} ({f.custodio_nombre || "Custodio"} - Saldo: {formatPYG(f.saldo_actual || 0)})
                    </option>
                  ))}
                </select>
                <p className="text-[11px] text-gray-500 mt-1">
                  Los pagos desde Bóveda, Banco o Cheque se devuelven automáticamente a su canal de origen. Solo seleccioná un Fondo Fijo si vas a incluir este gasto en una rendición de Caja Chica.
                </p>
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">
                  Nuevo Estado
                </label>
                <select
                  className="input-field w-full text-xs"
                  value={revertNuevoEstado}
                  onChange={e => setRevertNuevoEstado(e.target.value)}
                >
                  <option value="aprobado">Aprobado (Listo para rendir o pagar)</option>
                  <option value="pendiente">Pendiente (Requiere aprobación previa)</option>
                </select>
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">
                  Motivo / Observación
                </label>
                <input
                  type="text"
                  placeholder="Ej: Revertido para incluir en rendición de caja chica..."
                  className="input-field w-full text-xs"
                  value={revertMotivo}
                  onChange={e => setRevertMotivo(e.target.value)}
                />
              </div>
            </div>

            <div className="p-3 bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60 rounded-xl text-[11px] text-amber-800 dark:text-amber-300">
              ⚠️ Esta acción eliminará los desembolsos de pago previos y dejará el comprobante habilitado para ser incluido en la rendición o liquidación correspondiente.
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100 dark:border-slate-700">
              <button
                type="button"
                onClick={() => setRevertModalExpense(null)}
                disabled={revertingPayment}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-50"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleConfirmRevertExpense}
                disabled={revertingPayment}
                className="px-4 py-2 bg-amber-600 hover:bg-amber-700 text-white rounded-xl text-xs font-bold transition flex items-center gap-1.5 shadow-md shadow-amber-600/20 disabled:opacity-50"
              >
                {revertingPayment ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5" />}
                <span>{revertingPayment ? "Revirtiendo..." : "Confirmar Reversión"}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: REVERSIÓN EN LOTE DE GASTOS */}
      {showBatchRevertModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-in fade-in duration-200">
          <div className="bg-white dark:bg-slate-800 rounded-2xl shadow-2xl max-w-lg w-full p-6 border border-slate-200 dark:border-slate-700 space-y-5">
            <div className="flex items-start justify-between pb-3 border-b border-slate-100 dark:border-slate-700">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-amber-100 dark:bg-amber-950/60 text-amber-600 dark:text-amber-400 flex items-center justify-center">
                  <RotateCcw className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-gray-900 dark:text-white">
                    Revertir Lote de Gastos ({selectedPaidExpenseIds.length})
                  </h3>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
                    Habilitar selección masiva para inclusión en Rendición de Cuentas
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowBatchRevertModal(false)}
                disabled={batchReverting}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 hover:bg-slate-100 dark:hover:bg-slate-700"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="space-y-3.5 text-xs">
              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">
                  Asignar todos a Fondo / Caja Chica <span className="text-indigo-600 font-normal">(Requerido para Rendición)</span>
                </label>
                <select
                  className="input-field w-full text-xs"
                  value={batchRevertFundId}
                  onChange={e => setBatchRevertFundId(e.target.value)}
                >
                  <option value="">-- Mantener Fondo Actual / Sin Asignar --</option>
                  {funds.map(f => (
                    <option key={f.id} value={f.id}>
                      {f.nombre} ({f.custodio_nombre || "Custodio"})
                    </option>
                  ))}
                </select>
                <p className="text-[11px] text-gray-500 mt-1">
                  Al seleccionar un fondo, todos los comprobantes del lote se asignarán a esa caja chica para poder ser presentados juntos en su rendición.
                </p>
              </div>

              <div>
                <label className="font-bold text-gray-700 dark:text-gray-300 block mb-1">
                  Motivo de Reversión
                </label>
                <input
                  type="text"
                  placeholder="Ej: Inclusión masiva de gastos legacy en rendición de cuentas..."
                  className="input-field w-full text-xs"
                  value={batchRevertMotivo}
                  onChange={e => setBatchRevertMotivo(e.target.value)}
                />
              </div>
            </div>

            <div className="p-3 bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60 rounded-xl text-[11px] text-amber-800 dark:text-amber-300">
              ⚠️ Se cambiará el estado de los {selectedPaidExpenseIds.length} comprobantes a <strong>'aprobado'</strong> y quedarán disponibles para ser incorporados a una nueva rendición.
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100 dark:border-slate-700">
              <button
                type="button"
                onClick={() => setShowBatchRevertModal(false)}
                disabled={batchReverting}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-700 disabled:opacity-50"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleConfirmBatchRevert}
                disabled={batchReverting}
                className="px-4 py-2 bg-amber-600 hover:bg-amber-700 text-white rounded-xl text-xs font-bold transition flex items-center gap-1.5 shadow-md shadow-amber-600/20 disabled:opacity-50"
              >
                {batchReverting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5" />}
                <span>{batchReverting ? "Procesando Lote..." : `Revertir ${selectedPaidExpenseIds.length} Gastos`}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: PAGO MASIVO / DESEMBOLSO EN LOTE CON TRANSFERENCIA O FONDO FIJO */}
      {showBatchDisburseModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-in fade-in duration-200">
          <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl max-w-2xl w-full border border-slate-200 dark:border-slate-800 flex flex-col max-h-[90vh] overflow-hidden">
            {/* Cabecera shrink-0 */}
            <div className="p-4 bg-gradient-to-r from-emerald-700 via-teal-800 to-slate-900 text-white flex items-center justify-between shrink-0 border-b border-emerald-600/30">
              <div className="flex items-center gap-2.5">
                <div className="w-10 h-10 rounded-xl bg-white/10 flex items-center justify-center">
                  <Landmark className="w-5 h-5 text-emerald-200" />
                </div>
                <div>
                  <h3 className="text-sm font-black text-white">
                    Pagar Comprobantes Seleccionados en Lote
                  </h3>
                  <p className="text-[11px] text-emerald-200">
                    Liquida {eligibleUnpaidExpenses.length} comprobante{eligibleUnpaidExpenses.length > 1 ? "s" : ""} con una única transferencia bancaria o fondo fijo
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowBatchDisburseModal(false)}
                disabled={batchDisbursing}
                className="p-1 rounded-lg text-white/80 hover:text-white hover:bg-white/10 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Cuerpo scrollable flex-1 */}
            <div className="p-5 space-y-4 flex-1 overflow-y-auto text-xs">
              {/* 1. Lista de comprobantes */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-gray-700 dark:text-gray-300 uppercase tracking-wider text-[10px]">
                    Comprobantes a Liquidar ({eligibleUnpaidExpenses.length})
                  </span>
                  <span className="font-mono font-bold text-xs text-emerald-600 dark:text-emerald-400">
                    Total: {formatPYG(eligibleUnpaidTotal)}
                  </span>
                </div>
                <div className="max-h-36 overflow-y-auto space-y-1.5 border border-slate-200 dark:border-slate-700 rounded-xl p-2 bg-slate-50 dark:bg-slate-800/50">
                  {eligibleUnpaidExpenses.map(e => (
                    <div
                      key={e.id}
                      className="p-2 bg-white dark:bg-slate-800 rounded-lg border border-slate-200 dark:border-slate-700 flex items-center justify-between gap-3 shadow-xs"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="font-mono font-bold text-slate-800 dark:text-slate-200 text-xs">
                            {e.numero_factura || "S/F"}
                          </span>
                          <span className="text-[10px] text-slate-400">•</span>
                          <span className="text-[11px] text-slate-600 dark:text-slate-300 truncate">
                            {e.proveedor || "Sin Proveedor"}
                          </span>
                        </div>
                        <p className="text-[10px] text-slate-500 truncate mt-0.5">{e.descripcion}</p>
                      </div>
                      <span className="font-mono font-bold text-xs text-slate-900 dark:text-white shrink-0">
                        {formatPYG(e.monto)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {/* 2. Selector de Medio de Pago */}
              <div className="space-y-1.5">
                <label className="block text-[11px] font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider">
                  Medio de Pago / Desembolso *
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setBatchDisburseMedio("transferencia")}
                    className={`p-2.5 rounded-xl border flex items-center gap-2 text-xs font-bold transition text-left ${
                      batchDisburseMedio === "transferencia"
                        ? "bg-emerald-50 dark:bg-emerald-950/40 border-emerald-500 text-emerald-700 dark:text-emerald-300 shadow-xs"
                        : "bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 hover:border-slate-300"
                    }`}
                  >
                    <Landmark className="w-4 h-4 text-emerald-600 shrink-0" />
                    <div>
                      <div>Transferencia Bancaria</div>
                      <div className="text-[10px] font-normal text-slate-500">SIPAP / Cta. Corriente</div>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => setBatchDisburseMedio("fondo_fijo")}
                    className={`p-2.5 rounded-xl border flex items-center gap-2 text-xs font-bold transition text-left ${
                      batchDisburseMedio === "fondo_fijo"
                        ? "bg-emerald-50 dark:bg-emerald-950/40 border-emerald-500 text-emerald-700 dark:text-emerald-300 shadow-xs"
                        : "bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 hover:border-slate-300"
                    }`}
                  >
                    <Wallet className="w-4 h-4 text-emerald-600 shrink-0" />
                    <div>
                      <div>Fondo Fijo</div>
                      <div className="text-[10px] font-normal text-slate-500">Caja Chica Efectivo</div>
                    </div>
                  </button>
                </div>
              </div>

              {/* 3. Campos según el medio */}
              {batchDisburseMedio === "transferencia" && (
                <div className="space-y-3 p-3 bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-800/40 rounded-xl">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300 mb-1">
                      Cuenta Bancaria de Salida *
                    </label>
                    <select
                      value={batchDisburseBankId}
                      onChange={e => setBatchDisburseBankId(e.target.value)}
                      className="w-full px-3 py-2 text-xs border border-slate-300 dark:border-slate-600 rounded-xl bg-white dark:bg-slate-800 focus:ring-2 focus:ring-emerald-500"
                    >
                      <option value="">-- Seleccionar Cuenta Bancaria --</option>
                      {bankAccounts.map(b => (
                        <option key={b.id} value={b.id}>
                          {b.banco} ({b.tipo || "Cta"} {b.numero_cuenta}) - Saldo: {formatPYG(b.saldo_actual || 0)}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300 mb-1">
                        Nº de Comprobante / SIPAP *
                      </label>
                      <input
                        type="text"
                        value={batchDisburseRef}
                        onChange={e => setBatchDisburseRef(e.target.value)}
                        placeholder="Ej. SIPAP 458921"
                        className="w-full px-3 py-2 text-xs border border-slate-300 dark:border-slate-600 rounded-xl bg-white dark:bg-slate-800 focus:ring-2 focus:ring-emerald-500 font-mono"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300 mb-1">
                        Fecha Efectiva
                      </label>
                      <input
                        type="date"
                        value={batchDisburseFecha}
                        onChange={e => setBatchDisburseFecha(e.target.value)}
                        className="w-full px-3 py-2 text-xs border border-slate-300 dark:border-slate-600 rounded-xl bg-white dark:bg-slate-800 focus:ring-2 focus:ring-emerald-500"
                      />
                    </div>
                  </div>
                </div>
              )}

              {batchDisburseMedio === "fondo_fijo" && (
                <div className="space-y-3 p-3 bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-800/40 rounded-xl">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300 mb-1">
                      Fondo Fijo Custodio *
                    </label>
                    <select
                      value={batchDisburseFundId}
                      onChange={e => setBatchDisburseFundId(e.target.value)}
                      className="w-full px-3 py-2 text-xs border border-slate-300 dark:border-slate-600 rounded-xl bg-white dark:bg-slate-800 focus:ring-2 focus:ring-emerald-500"
                    >
                      {funds.map(f => (
                        <option key={f.id} value={f.id}>
                          {f.nombre} - Saldo: {formatPYG(f.saldo_actual || 0)}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300 mb-1">
                        Nº de Recibo / Vale (Opcional)
                      </label>
                      <input
                        type="text"
                        value={batchDisburseRef}
                        onChange={e => setBatchDisburseRef(e.target.value)}
                        placeholder="Ej. Vale 012"
                        className="w-full px-3 py-2 text-xs border border-slate-300 dark:border-slate-600 rounded-xl bg-white dark:bg-slate-800 focus:ring-2 focus:ring-emerald-500"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300 mb-1">
                        Fecha Efectiva
                      </label>
                      <input
                        type="date"
                        value={batchDisburseFecha}
                        onChange={e => setBatchDisburseFecha(e.target.value)}
                        className="w-full px-3 py-2 text-xs border border-slate-300 dark:border-slate-600 rounded-xl bg-white dark:bg-slate-800 focus:ring-2 focus:ring-emerald-500"
                      />
                    </div>
                  </div>
                </div>
              )}

              {/* 4. Notas */}
              <div>
                <label className="block text-[11px] font-semibold text-slate-700 dark:text-slate-300 mb-1">
                  Notas / Observaciones del Pago en Lote
                </label>
                <textarea
                  rows={2}
                  value={batchDisburseNotas}
                  onChange={e => setBatchDisburseNotas(e.target.value)}
                  placeholder="Observaciones adicionales sobre la transferencia..."
                  className="w-full px-3 py-2 text-xs border border-slate-300 dark:border-slate-600 rounded-xl bg-white dark:bg-slate-800 focus:ring-2 focus:ring-emerald-500"
                />
              </div>

              {/* Resumen Final */}
              <div className="p-3 bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800/60 rounded-xl flex items-center justify-between">
                <div>
                  <span className="text-[11px] text-emerald-800 dark:text-emerald-300 font-medium">
                    Total a debitar de la cuenta:
                  </span>
                  <p className="text-[10px] text-emerald-600 dark:text-emerald-400">
                    Se generará 1 único movimiento de débito bancario por el total
                  </p>
                </div>
                <span className="font-mono font-extrabold text-sm text-emerald-700 dark:text-emerald-300">
                  {formatPYG(eligibleUnpaidTotal)}
                </span>
              </div>
            </div>

            {/* Pie de acciones anclado shrink-0 */}
            <div className="p-4 bg-slate-50 dark:bg-slate-900 border-t border-slate-100 dark:border-slate-800 flex justify-end gap-2 shrink-0">
              <button
                type="button"
                onClick={() => setShowBatchDisburseModal(false)}
                disabled={batchDisbursing}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-50"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleConfirmBatchDisburse}
                disabled={batchDisbursing || eligibleUnpaidExpenses.length === 0}
                className="px-5 py-2 bg-emerald-600 hover:bg-emerald-700 text-white rounded-xl text-xs font-bold transition flex items-center gap-1.5 shadow-md shadow-emerald-600/20 disabled:opacity-50"
              >
                {batchDisbursing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                <span>
                  {batchDisbursing
                    ? "Procesando Transferencia..."
                    : `Confirmar Pago (${formatPYG(eligibleUnpaidTotal)})`}
                </span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: ASIGNACIÓN Y AGRUPACIÓN EN LOTE A FACTURA DE PROVEEDOR */}
      {showBatchAssignInvoiceModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-in fade-in duration-200">
          <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl max-w-2xl w-full border border-slate-200 dark:border-slate-800 overflow-hidden space-y-0">
            <div className="p-4 bg-gradient-to-r from-purple-700 to-indigo-800 text-white flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="w-10 h-10 rounded-xl bg-white/10 flex items-center justify-center">
                  <Package className="w-5 h-5 text-purple-200" />
                </div>
                <div>
                  <h3 className="text-sm font-black text-white">
                    Asignar Pago a Proveedor y Agrupar Comprobantes
                  </h3>
                  <p className="text-[11px] text-purple-200">
                    Imputa {selectedTableExpenseIds.length} comprobantes / notas de control interno contra una factura comercial
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowBatchAssignInvoiceModal(false)}
                disabled={batchAssigning}
                className="p-1 rounded-lg text-white/80 hover:text-white hover:bg-white/10 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-5 space-y-4 max-h-[75vh] overflow-y-auto text-xs">
              {/* 1. Comprobantes seleccionados a agrupar */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-gray-700 dark:text-gray-300 uppercase tracking-wider text-[10px]">
                    Comprobantes / Notas de Control Interno Seleccionados ({selectedTableExpenseIds.length})
                  </span>
                  <span className="font-mono font-bold text-xs text-purple-700 dark:text-purple-300">
                    Total: {formatPYG(selectedTableExpensesTotal)}
                  </span>
                </div>
                <div className="max-h-36 overflow-y-auto border border-slate-200 dark:border-slate-800 rounded-xl divide-y divide-slate-100 dark:divide-slate-800 bg-slate-50 dark:bg-slate-950/40">
                  {selectedTableExpenseIds.map(id => {
                    const exp = expenses.find(e => e.id === id)
                    if (!exp) return null
                    return (
                      <div key={id} className="p-2.5 flex items-center justify-between gap-3 text-xs">
                        <div className="min-w-0">
                          <div className="font-semibold text-gray-900 dark:text-gray-100 truncate">
                            {exp.descripcion}
                          </div>
                          <div className="text-[10px] text-gray-500 font-mono flex items-center gap-1.5 flex-wrap">
                            <span>{exp.fecha_gasto ? new Date(exp.fecha_gasto).toLocaleDateString("es-PY") : ""}</span>
                            {exp.tipo_comprobante && (
                              <span className="uppercase text-[9px] px-1 py-0.2 bg-slate-200 dark:bg-slate-700 rounded font-bold">
                                {exp.tipo_comprobante.replace("_", " ")}
                              </span>
                            )}
                            {exp.proveedor && <span>• {exp.proveedor}</span>}
                            {exp.numero_factura && <span>• N° {exp.numero_factura}</span>}
                          </div>
                        </div>
                        <div className="font-mono font-bold text-gray-800 dark:text-gray-200 shrink-0">
                          {formatPYG(exp.monto)}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>

              {/* 2. Factura Comercial de Compra */}
              <div className="space-y-2">
                <label className="font-bold text-purple-900 dark:text-purple-200 block text-[11px]">
                  Factura Comercial de Compra en Cuentas por Pagar *
                </label>

                {batchAssignSelectedInvoice ? (
                  <div className="p-3 bg-purple-50 dark:bg-purple-950/50 border border-purple-200 dark:border-purple-800 rounded-xl flex items-center justify-between gap-3">
                    <div className="space-y-1 min-w-0">
                      <div className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-1.5 truncate">
                        <Building2 className="w-4 h-4 text-purple-600 dark:text-purple-400 shrink-0" />
                        <span>{batchAssignSelectedInvoice.supplier_nombre || "Proveedor"}</span>
                      </div>
                      <div className="text-xs text-gray-600 dark:text-gray-300 font-mono">
                        Factura: <strong>{batchAssignSelectedInvoice.numero_factura}</strong>
                        {batchAssignSelectedInvoice.timbrado && ` • Timb: ${batchAssignSelectedInvoice.timbrado}`}
                        {batchAssignSelectedInvoice.supplier_ruc && ` • RUC: ${batchAssignSelectedInvoice.supplier_ruc}`}
                      </div>
                    </div>
                    <div className="text-right shrink-0 flex items-center gap-3">
                      <div>
                        <div className="text-[10px] text-gray-400 font-bold uppercase">Saldo Pendiente</div>
                        <div className="text-sm font-black font-mono text-purple-700 dark:text-purple-300">
                          {formatPYG(batchAssignSelectedInvoice.saldo_pendiente ?? batchAssignSelectedInvoice.total ?? 0)}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => setBatchAssignSelectedInvoice(null)}
                        className="p-1 rounded-lg text-rose-500 hover:bg-rose-50 dark:hover:bg-rose-950/50"
                      >
                        <X className="w-4 h-4" />
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-2">
                    {/* Filtro contextual por proveedor de los comprobantes seleccionados */}
                    {batchAssignInferredSupplier.hasSupplier && (
                      <div className="flex items-center justify-between p-2 rounded-xl bg-purple-50 dark:bg-purple-950/40 border border-purple-200 dark:border-purple-800/80 text-xs">
                        <div className="flex items-center gap-2 min-w-0">
                          <Building2 className="w-4 h-4 text-purple-600 dark:text-purple-400 shrink-0" />
                          <span className="font-bold text-purple-900 dark:text-purple-200 truncate">
                            Proveedor: {batchAssignInferredSupplier.proveedor || "Detectado"}
                          </span>
                          {batchAssignInferredSupplier.ruc && (
                            <span className="text-[10px] text-gray-500 font-mono">({batchAssignInferredSupplier.ruc})</span>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={() => setBatchAssignFilterSupplier(!batchAssignFilterSupplier)}
                          className={`text-[10px] px-2 py-0.5 rounded-lg font-bold transition shrink-0 ${
                            batchAssignFilterSupplier
                              ? "bg-purple-600 text-white"
                              : "bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-300"
                          }`}
                        >
                          {batchAssignFilterSupplier ? "Solo este Proveedor ✓" : "Ver Todas las Facturas"}
                        </button>
                      </div>
                    )}

                    <div className="relative">
                      <Search className="w-4 h-4 text-purple-500 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                      <input
                        type="text"
                        placeholder={
                          batchAssignFilterSupplier && batchAssignInferredSupplier.hasSupplier
                            ? `Buscar factura de ${batchAssignInferredSupplier.proveedor || "este proveedor"} por N° o saldo...`
                            : "Buscar por Proveedor, N° de Factura (ej: 001-001-...) o RUC..."
                        }
                        value={batchAssignSearchQuery}
                        onChange={e => setBatchAssignSearchQuery(e.target.value)}
                        className="input-field w-full pl-9 text-xs"
                        autoFocus
                      />
                    </div>
                    <div className="max-h-48 overflow-y-auto border border-purple-200 dark:border-purple-800 rounded-xl divide-y divide-slate-100 dark:divide-slate-800 bg-white dark:bg-slate-900">
                      {pendingInvoices.filter((inv: any) => {
                        if (batchAssignFilterSupplier && batchAssignInferredSupplier.hasSupplier) {
                          if (!invoiceMatchesSupplier(inv, batchAssignInferredSupplier.supplier_id, batchAssignInferredSupplier.proveedor, batchAssignInferredSupplier.ruc)) {
                            return false
                          }
                        }
                        if (!batchAssignSearchQuery.trim()) return true
                        const q = batchAssignSearchQuery.toLowerCase()
                        const num = (inv.numero_factura || "").toLowerCase()
                        const sup = (inv.supplier_nombre || "").toLowerCase()
                        const ruc = (inv.supplier_ruc || "").toLowerCase()
                        return num.includes(q) || sup.includes(q) || ruc.includes(q)
                      }).length === 0 ? (
                        <div className="p-3 text-center text-xs text-gray-400">
                          {batchAssignFilterSupplier && batchAssignInferredSupplier.hasSupplier ? (
                            <>
                              No hay facturas comerciales pendientes para «{batchAssignInferredSupplier.proveedor}».{" "}
                              <button
                                type="button"
                                onClick={() => setBatchAssignFilterSupplier(false)}
                                className="text-purple-600 dark:text-purple-400 font-bold underline ml-1"
                              >
                                Ver facturas de todos los proveedores
                              </button>
                            </>
                          ) : (
                            "No se encontraron facturas comerciales pendientes con ese criterio."
                          )}
                        </div>
                      ) : (
                        pendingInvoices
                          .filter((inv: any) => {
                            if (batchAssignFilterSupplier && batchAssignInferredSupplier.hasSupplier) {
                              if (!invoiceMatchesSupplier(inv, batchAssignInferredSupplier.supplier_id, batchAssignInferredSupplier.proveedor, batchAssignInferredSupplier.ruc)) {
                                return false
                              }
                            }
                            if (!batchAssignSearchQuery.trim()) return true
                            const q = batchAssignSearchQuery.toLowerCase()
                            const num = (inv.numero_factura || "").toLowerCase()
                            const sup = (inv.supplier_nombre || "").toLowerCase()
                            const ruc = (inv.supplier_ruc || "").toLowerCase()
                            return num.includes(q) || sup.includes(q) || ruc.includes(q)
                          })
                          .slice(0, 30)
                          .map((inv: any) => (
                            <div
                              key={inv.id}
                              onClick={() => setBatchAssignSelectedInvoice(inv)}
                              className="p-2.5 hover:bg-purple-50 dark:hover:bg-purple-950/40 cursor-pointer flex items-center justify-between gap-3 transition"
                            >
                              <div className="min-w-0">
                                <div className="font-bold text-gray-900 dark:text-white truncate flex items-center gap-1.5">
                                  <Building2 className="w-3.5 h-3.5 text-purple-600 dark:text-purple-400 shrink-0" />
                                  <span>{inv.supplier_nombre || "Proveedor"}</span>
                                  {inv.moneda && (
                                    <span className={`text-[9px] font-bold px-1 py-0.2 rounded shrink-0 ${
                                      inv.moneda === "BRL" ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-300" : "bg-blue-100 text-blue-800 dark:bg-blue-900/60 dark:text-blue-300"
                                    }`}>
                                      {inv.moneda}
                                    </span>
                                  )}
                                </div>
                                <div className="text-[11px] text-gray-500 font-mono">
                                  Fac: <strong>{inv.numero_factura}</strong> • Timb: {inv.timbrado || "—"}
                                </div>
                              </div>
                              <div className="text-right shrink-0">
                                <div className="text-[10px] text-gray-400 font-bold">Saldo</div>
                                <div className="font-mono font-bold text-purple-700 dark:text-purple-300">
                                  {inv.moneda === "BRL"
                                    ? formatBRL(inv.saldo_pendiente_brl ?? inv.saldo_pendiente ?? 0)
                                    : formatPYG(inv.saldo_pendiente ?? inv.total ?? 0)}
                                </div>
                              </div>
                            </div>
                          ))
                      )}
                    </div>
                  </div>
                )}
              </div>

              {/* 3. Comparación y Resumen de Amortización */}
              {batchAssignSelectedInvoice && (
                <div className="p-3 bg-slate-50 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700 space-y-1 text-xs">
                  <div className="flex justify-between items-center">
                    <span className="text-gray-500">Monto total comprobantes a imputar:</span>
                    <span className="font-mono font-bold text-gray-900 dark:text-white">{formatPYG(selectedTableExpensesTotal)}</span>
                  </div>
                  <div className="flex justify-between items-center">
                    <span className="text-gray-500">Saldo pendiente de la factura:</span>
                    <span className="font-mono font-bold text-purple-700 dark:text-purple-300">
                      {formatPYG(batchAssignSelectedInvoice.saldo_pendiente ?? batchAssignSelectedInvoice.total ?? 0)}
                    </span>
                  </div>
                  <div className="pt-1.5 border-t border-slate-200 dark:border-slate-700 flex justify-between items-center font-bold">
                    <span>Resultado previsto:</span>
                    {selectedTableExpensesTotal >= Number(batchAssignSelectedInvoice.saldo_pendiente ?? batchAssignSelectedInvoice.total ?? 0) ? (
                      <span className="text-emerald-600 dark:text-emerald-400">
                        Factura quedará 100% CANCELADA / PAGADA
                      </span>
                    ) : (
                      <span className="text-blue-600 dark:text-blue-400">
                        Factura quedará con saldo de {formatPYG(Number(batchAssignSelectedInvoice.saldo_pendiente ?? batchAssignSelectedInvoice.total ?? 0) - selectedTableExpensesTotal)}
                      </span>
                    )}
                  </div>
                </div>
              )}
            </div>

            <div className="p-4 bg-slate-50 dark:bg-slate-900 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between">
              <button
                type="button"
                onClick={() => setShowBatchAssignInvoiceModal(false)}
                disabled={batchAssigning}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-gray-600 hover:bg-slate-200 dark:text-gray-300 dark:hover:bg-slate-800 transition"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={!batchAssignSelectedInvoice || batchAssigning}
                onClick={async () => {
                  if (!batchAssignSelectedInvoice) return
                  setBatchAssigning(true)
                  try {
                    const res = await api.expenses.batchAssignInvoice({
                      expense_ids: selectedTableExpenseIds,
                      supplier_invoice_id: batchAssignSelectedInvoice.id,
                      notas: "Imputación agrupada de notas de control interno",
                    })
                    toast.success(
                      "Comprobantes Agrupados Exitosamente",
                      `Se asignaron ${res.assigned_count} comprobantes a la factura ${batchAssignSelectedInvoice.numero_factura} como Pago a Proveedor.`
                    )
                    setShowBatchAssignInvoiceModal(false)
                    setSelectedTableExpenseIds([])
                    setBatchAssignSelectedInvoice(null)
                    fetchAll()
                  } catch (err: any) {
                    toast.error("Error al asignar comprobantes", err.message)
                  } finally {
                    setBatchAssigning(false)
                  }
                }}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-xs font-bold text-white bg-purple-600 hover:bg-purple-700 disabled:opacity-50 transition shadow-md"
              >
                {batchAssigning ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                <span>Confirmar Asignación Agrupada</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 🌟 MODAL / BANDEJA DE DESEMBOLSO: ANTICIPOS Y PRÉSTAMOS DE SUELDOK */}
      {showSueldokModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4 animate-in fade-in duration-200">
          <div className="bg-white dark:bg-slate-900 rounded-3xl shadow-2xl max-w-4xl w-full border border-blue-200 dark:border-blue-900/60 overflow-hidden flex flex-col max-h-[90vh]">
            {/* Header del Modal */}
            <div className="p-6 bg-gradient-to-r from-blue-900 via-indigo-950 to-slate-900 text-white flex items-center justify-between border-b border-blue-800/40">
              <div className="flex items-center gap-3">
                <div className="w-12 h-12 rounded-2xl bg-blue-500/20 border border-blue-400/30 flex items-center justify-center text-blue-300">
                  <UserCheck className="w-6 h-6" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] font-black uppercase tracking-wider px-2 py-0.5 rounded-full bg-blue-500/20 text-blue-300 border border-blue-400/30">
                      Sincronización SueldOK ⇄ Intelimarket
                    </span>
                    <span className="text-xs text-blue-200 font-mono">
                      {sueldokAdvances.filter((a: any) => !a.ya_desembolsado).length} pendientes
                    </span>
                  </div>
                  <h3 className="text-lg font-black text-white mt-0.5">
                    Anticipos & Préstamos de Personal Aprobados en SueldOK
                  </h3>
                  <p className="text-xs text-blue-200/80">
                    Seleccione un registro para imputar su medio de pago (Fondo Fijo, Bóveda o Banco) y reflejar el egreso contable en Gastos Operativos.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowSueldokModal(false)}
                className="p-2 rounded-xl text-blue-200 hover:text-white hover:bg-white/10 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Buscador interno y selector de filtro */}
            <div className="p-4 bg-slate-50 dark:bg-slate-800/50 border-b border-slate-200 dark:border-slate-800 space-y-3">
              <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
                <div className="inline-flex items-center p-1 bg-slate-200/80 dark:bg-slate-900 rounded-xl">
                  <button
                    type="button"
                    onClick={() => setSueldokFilterMode("pendientes")}
                    className={`px-3 py-1.5 text-xs font-bold rounded-lg transition cursor-pointer ${
                      sueldokFilterMode === "pendientes"
                        ? "bg-white dark:bg-slate-800 text-blue-600 dark:text-blue-400 shadow-xs"
                        : "text-slate-600 dark:text-slate-400 hover:text-slate-900"
                    }`}
                  >
                    Solo Pendientes ({sueldokAdvances.filter((a: any) => !a.ya_desembolsado).length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setSueldokFilterMode("todos")}
                    className={`px-3 py-1.5 text-xs font-bold rounded-lg transition cursor-pointer ${
                      sueldokFilterMode === "todos"
                        ? "bg-white dark:bg-slate-800 text-blue-600 dark:text-blue-400 shadow-xs"
                        : "text-slate-600 dark:text-slate-400 hover:text-slate-900"
                    }`}
                  >
                    Todos ({sueldokAdvances.length})
                  </button>
                </div>

                <div className="flex items-center gap-2">
                  <div className="relative flex-1 sm:w-72">
                    <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                    <input
                      type="text"
                      placeholder="Buscar por colaborador, cédula o motivo..."
                      value={advanceSearchQuery}
                      onChange={(e) => setAdvanceSearchQuery(e.target.value)}
                      className="input-field pl-9 text-xs w-full"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setLoadingAdvances(true)
                      api.expenses.sueldokAdvances()
                        .then(list => setSueldokAdvances(list))
                        .finally(() => setLoadingAdvances(false))
                    }}
                    disabled={loadingAdvances}
                    className="px-3 py-2 rounded-xl bg-slate-200 dark:bg-slate-700 hover:bg-slate-300 dark:hover:bg-slate-600 text-xs font-bold transition flex items-center gap-1.5 cursor-pointer shrink-0"
                    title="Refrescar lista desde SueldOK"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${loadingAdvances ? "animate-spin text-blue-500" : ""}`} />
                    <span>Actualizar</span>
                  </button>
                </div>
              </div>
            </div>

            {/* Lista de Registros */}
            <div className="p-4 overflow-y-auto space-y-2 flex-1">
              {filteredSueldokAdvances.length === 0 ? (
                <div className="py-16 text-center text-slate-400 space-y-2">
                  <CheckCircle2 className="w-10 h-10 mx-auto text-emerald-500/60" />
                  <p className="text-sm font-bold text-slate-700 dark:text-slate-300">
                    {sueldokFilterMode === "pendientes"
                      ? "No hay anticipos ni préstamos pendientes de desembolso"
                      : "No se encontraron registros que coincidan con la búsqueda"}
                  </p>
                  <p className="text-xs text-slate-400">
                    {sueldokFilterMode === "pendientes"
                      ? "Todos los anticipos aprobados ya fueron desembolsados o descontados en nómina."
                      : "Podés cambiar los filtros o actualizar la lista desde SueldOK."}
                  </p>
                </div>
              ) : (
                filteredSueldokAdvances.map((adv: any) => {
                  const isLoan = adv.entityType === "loan" || (adv.tipo_label || "").toLowerCase().includes("préstamo") || (adv.tipo_label || "").toLowerCase().includes("prestamo")
                  return (
                    <div
                      key={adv.id}
                      className={`p-3.5 rounded-2xl border transition flex flex-col sm:flex-row sm:items-center justify-between gap-3 ${
                        adv.ya_desembolsado
                          ? "bg-slate-50/60 dark:bg-slate-800/40 border-slate-200 dark:border-slate-800 opacity-70"
                          : "bg-white dark:bg-slate-800 border-blue-200 dark:border-blue-900/60 shadow-sm hover:border-blue-400 dark:hover:border-blue-700"
                      }`}
                    >
                      <div className="space-y-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className={`text-[10px] font-black uppercase tracking-wider px-2 py-0.5 rounded-full ${
                            isLoan
                              ? "bg-purple-100 dark:bg-purple-950/60 text-purple-700 dark:text-purple-300 border border-purple-300 dark:border-purple-800"
                              : "bg-blue-100 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border border-blue-300 dark:border-blue-800"
                          }`}>
                            {isLoan ? "Préstamo Personal" : "Anticipo de Sueldo"}
                          </span>
                          <span className="font-extrabold text-sm text-slate-900 dark:text-white">
                            {adv.nombre}
                          </span>
                          {adv.cargo && (
                            <span className="text-[10px] text-slate-400 font-medium">
                              · {adv.cargo}
                            </span>
                          )}
                        </div>

                        <div className="flex items-center gap-3 text-xs text-slate-500 dark:text-slate-400 flex-wrap">
                          <span>C.I.: <strong className="font-mono text-slate-700 dark:text-slate-200">{adv.ci || "S/D"}</strong></span>
                          {adv.fecha && <span>Fecha: <strong className="font-mono">{adv.fecha}</strong></span>}
                          {adv.motivo && <span className="italic">"{adv.motivo}"</span>}
                        </div>

                        {adv.descontado_en_nomina ? (
                          <div className="inline-flex items-center gap-1 text-[11px] font-bold text-emerald-700 dark:text-emerald-300 bg-emerald-50 dark:bg-emerald-950/40 px-2 py-0.5 rounded-md border border-emerald-300/40">
                            <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                            Descontado en Nómina Aprobada (SueldOK)
                          </div>
                        ) : adv.ya_desembolsado ? (
                          <div className="inline-flex items-center gap-1 text-[11px] font-bold text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/40 px-2 py-0.5 rounded-md border border-amber-300/40">
                            <CheckCircle2 className="w-3 h-3 text-amber-600" />
                            Ya desembolsado en comprobante de gasto
                          </div>
                        ) : null}
                      </div>

                      <div className="flex items-center gap-4 self-end sm:self-center shrink-0">
                        <div className="text-right">
                          <div className="text-[10px] uppercase font-bold text-slate-400">Importe</div>
                          <div className="text-base font-black font-mono text-slate-900 dark:text-white">
                            ₲ {formatPYG(adv.monto)}
                          </div>
                        </div>

                        {!adv.ya_desembolsado ? (
                          <button
                            type="button"
                            onClick={() => handleSelectSueldokAdvance(adv)}
                            className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-xs font-bold transition flex items-center gap-1.5 shadow-md shadow-blue-600/20 cursor-pointer"
                          >
                            <Plus className="w-3.5 h-3.5" />
                            <span>Desembolsar en Gastos</span>
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled
                            className="px-3 py-1.5 rounded-xl bg-slate-100 dark:bg-slate-800 text-slate-400 text-xs font-medium cursor-not-allowed border border-slate-200 dark:border-slate-700"
                          >
                            {adv.descontado_en_nomina ? "Liquidado en Nómina" : "Desembolsado"}
                          </button>
                        )}
                      </div>
                    </div>
                  )
                })
              )}
            </div>

            {/* Footer Modal */}
            <div className="p-4 bg-slate-50 dark:bg-slate-800/80 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs text-slate-500">
              <span>
                💡 Al registrar el desembolso y liquidarlo por Fondo Fijo o Banco, SueldOK actualiza automáticamente su estado.
              </span>
              <button
                type="button"
                onClick={() => setShowSueldokModal(false)}
                className="px-4 py-2 rounded-xl bg-white dark:bg-slate-700 hover:bg-slate-100 dark:hover:bg-slate-600 text-slate-700 dark:text-slate-200 font-bold border border-slate-200 dark:border-slate-600 transition"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 🔄 MODAL RÁPIDO: REASIGNAR SECTOR, CATEGORÍA, FONDO FIJO O NATURALEZA */}
      {showReassignModal && reassignTargets.length > 0 && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/70 backdrop-blur-sm" onClick={() => !reassignSaving && setShowReassignModal(false)}>
          <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-xl max-w-lg w-full max-h-[90vh] flex flex-col overflow-hidden border border-slate-200 dark:border-slate-800" onClick={e => e.stopPropagation()}>
            {/* Header Fijo */}
            <div className="p-5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between shrink-0 bg-slate-50 dark:bg-slate-900">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-amber-100 dark:bg-amber-900/40 text-amber-600 dark:text-amber-400">
                  <ArrowRightLeft className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900 dark:text-white">
                    Reasignar {reassignTargets.length === 1 ? "Comprobante" : `${reassignTargets.length} Comprobantes`}
                  </h3>
                  <p className="text-xs text-slate-500 truncate max-w-xs">
                    {reassignTargets.length === 1
                      ? `${reassignTargets[0].descripcion} · ${formatPYG(reassignTargets[0].monto || 0)}`
                      : `Total seleccionado: ${formatPYG(reassignTargets.reduce((s, x) => s + Number(x.monto || 0), 0))}`}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => !reassignSaving && setShowReassignModal(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Cuerpo Central Scrolleable */}
            <form onSubmit={handleSaveReassign} className="flex flex-col flex-1 overflow-hidden">
              <div className="p-5 space-y-4 overflow-y-auto flex-1 text-xs">
                {hasPaidRendicionTarget && (
                  <div className="p-3 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60 text-amber-800 dark:text-amber-200 flex items-start gap-2">
                    <AlertTriangle className="w-4 h-4 text-amber-500 shrink-0 mt-0.5" />
                    <span>
                      Uno o más comprobantes pertenecen a una <strong>rendición ya pagada</strong>. Podés reclasificar Sector, Categoría y Naturaleza, pero el Fondo Fijo queda bloqueado.
                    </span>
                  </div>
                )}

                {/* 1. Sector / Centro de Costo */}
                <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2">
                  <label className="flex items-center gap-2 font-bold text-slate-800 dark:text-slate-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={reassignForm.apply_cost_center}
                      onChange={e => setReassignForm(prev => ({ ...prev, apply_cost_center: e.target.checked }))}
                      className="rounded border-slate-300 text-indigo-600"
                    />
                    <span>Sector / Centro de Costo</span>
                  </label>
                  <select
                    disabled={!reassignForm.apply_cost_center}
                    className="input-field text-xs w-full disabled:opacity-50"
                    value={reassignForm.cost_center_id}
                    onChange={e => setReassignForm(prev => ({ ...prev, cost_center_id: e.target.value }))}
                  >
                    <option value="">— Sin sector asignado —</option>
                    {costCenters.map(cc => (
                      <option key={cc.id} value={cc.id}>{cc.nombre}</option>
                    ))}
                  </select>
                </div>

                {/* 2. Categoría */}
                <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2">
                  <label className="flex items-center gap-2 font-bold text-slate-800 dark:text-slate-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={reassignForm.apply_category}
                      onChange={e => setReassignForm(prev => ({ ...prev, apply_category: e.target.checked }))}
                      className="rounded border-slate-300 text-indigo-600"
                    />
                    <span>Categoría de Gasto</span>
                  </label>
                  <select
                    disabled={!reassignForm.apply_category}
                    className="input-field text-xs w-full disabled:opacity-50"
                    value={reassignForm.category_id}
                    onChange={e => setReassignForm(prev => ({ ...prev, category_id: e.target.value }))}
                  >
                    <option value="">— Sin categoría —</option>
                    {categories.map(c => (
                      <option key={c.id} value={c.id}>{c.nombre}</option>
                    ))}
                  </select>
                </div>

                {/* 3. Fondo Fijo */}
                <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2">
                  <label className={`flex items-center gap-2 font-bold ${hasPaidRendicionTarget ? "text-slate-400 cursor-not-allowed" : "text-slate-800 dark:text-slate-200 cursor-pointer"}`}>
                    <input
                      type="checkbox"
                      disabled={hasPaidRendicionTarget}
                      checked={reassignForm.apply_fund && !hasPaidRendicionTarget}
                      onChange={e => setReassignForm(prev => ({ ...prev, apply_fund: e.target.checked }))}
                      className="rounded border-slate-300 text-indigo-600"
                    />
                    <span>Fondo Fijo / Caja Chica</span>
                  </label>
                  <select
                    disabled={!reassignForm.apply_fund || hasPaidRendicionTarget}
                    className="input-field text-xs w-full disabled:opacity-50"
                    value={reassignForm.fund_id}
                    onChange={e => setReassignForm(prev => ({ ...prev, fund_id: e.target.value }))}
                  >
                    <option value="">— Sin fondo fijo (Banco / General) —</option>
                    {funds.map(f => (
                      <option key={f.id} value={f.id}>{f.nombre}</option>
                    ))}
                  </select>
                </div>

                {/* 4. Naturaleza Económica */}
                <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 space-y-2">
                  <label className="flex items-center gap-2 font-bold text-slate-800 dark:text-slate-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={reassignForm.apply_naturaleza}
                      onChange={e => setReassignForm(prev => ({ ...prev, apply_naturaleza: e.target.checked }))}
                      className="rounded border-slate-300 text-indigo-600"
                    />
                    <span>Naturaleza Económica (Pestaña)</span>
                  </label>
                  <select
                    disabled={!reassignForm.apply_naturaleza}
                    className="input-field text-xs w-full disabled:opacity-50"
                    value={reassignForm.naturaleza_economica}
                    onChange={e => setReassignForm(prev => ({ ...prev, naturaleza_economica: e.target.value }))}
                  >
                    <option value="OPEX_GASTO_OPERATIVO">🏢 Gasto Operativo (OPEX)</option>
                    <option value="CMV_MATERIA_PRIMA">🥖 Materia Prima (Producción)</option>
                    <option value="CAPEX_ACTIVO_FIJO">🏗️ Activo Fijo / Inversión (CAPEX)</option>
                    <option value="CMV_REVENTA">📦 Pago a Proveedor / Mercadería Reventa</option>
                    <option value="ANTICIPO_PERSONAL">👤 Anticipo al Personal</option>
                    <option value="PASIVO_PERIODO_ANTERIOR">⏳ Pasivo Período Anterior</option>
                    <option value="GASTO_DIFERIDO_CUOTAS">📅 Gasto Diferido / En Cuotas</option>
                  </select>
                </div>
              </div>

              {/* Pie Fijo */}
              <div className="p-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex items-center justify-end gap-2 shrink-0">
                <button
                  type="button"
                  disabled={reassignSaving}
                  onClick={() => setShowReassignModal(false)}
                  className="px-4 py-2 rounded-xl bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 text-xs font-bold hover:bg-slate-100"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={reassignSaving}
                  className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold flex items-center gap-1.5 shadow-sm disabled:opacity-50"
                >
                  {reassignSaving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                  <span>Aplicar Reasignación</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}


