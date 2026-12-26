import { useState, useEffect, useMemo } from "react"
import {
  Search, ReceiptText, Clock, AlertTriangle, DollarSign, FileText, Loader2,
  Calendar, Eye, X, Package, Wallet, Sparkles, PhoneCall, CreditCard, Plus,
  TrendingUp, FileSpreadsheet, FileDown, CheckCircle2, ChevronDown, ChevronRight,
  User, Check, Phone, ArrowUpRight, ShieldCheck, ShieldAlert, RefreshCw, BarChart2,
  Printer, QrCode, ExternalLink, CheckSquare, Square, Building2, Building,
  Users, Send, Landmark, ArrowRight, DownloadCloud, FileCheck, Layers, Filter,
  Banknote, RotateCcw, Ban, Trash2, Warehouse, Pencil, ArrowUpDown
} from "lucide-react"
import { api, type AccountsReceivable, type Sale, type SaleItem, type CreditAccount } from "../../api"
import { useToast } from "../../context/ToastContext"
import { useCotizaciones } from "../../hooks/useCotizaciones"
import { formatPYG, formatDate, formatPercentage, getTodayAsuncion, getAsuncionDateStr } from "../../utils/format"
import CurrencyInput from "../../components/CurrencyInput"

const COMPANY_ID = "00000000-0000-0000-0000-000000000010"

type TabType = "documentos" | "aging" | "scoring" | "recibos" | "saldos_favor" | "empresas_vinculadas" | "consumo_interno" | "reportes"

const SANTA_TERESA_CUSTOMER_ID = "8349e0d7-d3fc-4d90-92fe-541d93e81c11"

const isSantaTeresa = (c?: { customer_id?: string; customer_ruc?: string; customer_name?: string; ruc?: string; razon_social?: string } | null) => {
  if (!c) return false
  const ruc = c.customer_ruc || c.ruc || ""
  const name = (c.customer_name || c.razon_social || "").toUpperCase()
  const cid = c.customer_id || (c as any).id || ""
  return cid === SANTA_TERESA_CUSTOMER_ID || ruc.includes("80150377") || name.includes("SANTA TERESA")
}

const BANCOS_PARAGUAY = [
  "BANCO CONTINENTAL", "BANCO ITAÚ PARAGUAY", "BANCO GNB PARAGUAY",
  "BANCO ATLAS", "BANCOP", "BANCO SUDAMERIS", "BANCO BASA",
  "BANCO FAMILIAR", "BANCO INTERFISA", "BANCO NACIONAL DE FOMENTO (BNF)",
  "SOLAR BANCO", "UENO BANK", "ZETA BANCO"
]


interface CustomerScore {
  id: string
  customer_id: string
  customer_nombre: string | null
  customer_ruc?: string
  empresa_vinculada_nombre?: string
  score: number
  pago_puntual: number
  dias_mora_promedio: number
  antiguedad_dias: number
  total_compras: number
  total_pagos: number
  veces_mora: number
  ultima_actualizacion: string | null
}

interface AgingData {
  total_pendiente: number
  cantidad_documentos: number
  buckets: { rango: string; monto: number; cantidad: number; porcentaje: number }[]
  por_clientes: {
    customer_id: string
    customer_name: string
    customer_ruc?: string
    customer_telefono?: string
    empresa_vinculada_nombre?: string
    saldo_total: number
    current: number
    days_1_30: number
    days_31_60: number
    days_61_90: number
    days_91_plus: number
    total_documentos: number
  }[]
}

interface SummaryData {
  total: number
  total_pendiente: number
  pagados: number
  pendientes: number
  pendientes_directos?: number
  monto_pendiente_directo?: number
  remitidos_empresa?: number
  monto_remitido_empresa?: number
  vencidos: number
  monto_vencido: number
  dso?: number | null
}

interface PendingDoc {
  id: string
  numero_documento: string
  fecha_emision: string
  fecha_vencimiento: string | null
  moneda: string
  monto_original: number
  saldo_pendiente: number
  dias_mora: number
  iva_10?: number
  iva_5?: number
  base_gravada_10?: number
  base_gravada_5?: number
  base_exenta?: number
  total_factura?: number
}

interface CollectionAction {
  id: string
  tipo: string
  resultado?: string | null
  notas?: string | null
  fecha: string
  contacto?: string | null
  proximo_contacto?: string | null
  compromiso_pago?: string | null
  monto_comprometido?: number | null
}

export interface ChequeItem {
  id: string
  numero: string
  banco: string
  librador: string
  ruc: string
  monto: number
  fecha_emision: string
  fecha_cobro: string
  es_diferido: boolean
}

export default function AccountsReceivablePage() {
  const cotizacion = useCotizaciones()
  const [tab, setTab] = useState<TabType>("documentos")
  const [docs, setDocs] = useState<AccountsReceivable[]>([])
  const [aging, setAging] = useState<AgingData | null>(null)
  const [summary, setSummary] = useState<SummaryData | null>(null)
  const [scores, setScores] = useState<CustomerScore[]>([])
  const [scoresLoading, setScoresLoading] = useState(false)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [search, setSearch] = useState("")
  const [filterStatus, setFilterStatus] = useState<string>("todos")
  const [filterTipoCliente, setFilterTipoCliente] = useState<"todos" | "individual" | "convenio">("todos")
  const [agingSearch, setAgingSearch] = useState("")
  const [agingTipoCliente, setAgingTipoCliente] = useState<"todos" | "individual" | "convenio">("todos")
  const [receiptsList, setReceiptsList] = useState<any[]>([])
  const [receiptsLoading, setReceiptsLoading] = useState(false)
  const [receiptsSearch, setReceiptsSearch] = useState("")
  const [receiptsTipoCliente, setReceiptsTipoCliente] = useState<"todos" | "individual" | "convenio">("todos")
  const [creditBalancesData, setCreditBalancesData] = useState<{ total_disponible: number; total_retenido: number; clientes_con_saldo: number; items: any[] }>({
    total_disponible: 0,
    total_retenido: 0,
    clientes_con_saldo: 0,
    items: [],
  })
  const [creditBalancesLoading, setCreditBalancesLoading] = useState(false)
  const [creditBalancesEstado, setCreditBalancesEstado] = useState<"todos" | "disponible" | "retenido_por_cheque" | "aplicado">("todos")
  const [creditBalancesSearch, setCreditBalancesSearch] = useState("")
  const [fechaDesde, setFechaDesde] = useState<string>("")
  const [fechaHasta, setFechaHasta] = useState<string>(() => getTodayAsuncion())
  const [expandedCustomer, setExpandedCustomer] = useState<string | null>(null)
  const [selectedDoc, setSelectedDoc] = useState<AccountsReceivable | null>(null)
  const [invoiceSale, setInvoiceSale] = useState<Sale | null>(null)
  const [invoiceItems, setInvoiceItems] = useState<SaleItem[]>([])
  const [invoiceLoading, setInvoiceLoading] = useState(false)
  const [docPayments, setDocPayments] = useState<{ id: string; fecha: string; forma_pago: string | null; referencia: string | null; monto: number }[]>([])
  const [customerDocs, setCustomerDocs] = useState<AccountsReceivable[]>([])

  // Recibos e Historial de Cobros
  const [recentPayments, setRecentPayments] = useState<any[]>([])
  const [paymentsLoading, setPaymentsLoading] = useState(false)

  // Modal de Rectificación de Imputación / Medio de Pago
  const [showRectifyModal, setShowRectifyModal] = useState(false)
  const [rectifyPaymentTarget, setRectifyPaymentTarget] = useState<any>(null)
  const [rectifyLoading, setRectifyLoading] = useState(false)
  const [rectifyBanks, setRectifyBanks] = useState<any[]>([])
  const [rectifyForm, setRectifyForm] = useState({
    forma_pago: "transferencia",
    bank_account_id: "",
    referencia: "",
    fecha_transferencia: "",
    motivo: "",
  })

  const handleOpenRectify = async (payment: any) => {
    setRectifyPaymentTarget(payment)
    setRectifyForm({
      forma_pago: (payment.forma_pago || "transferencia").toLowerCase(),
      bank_account_id: payment.bank_account_id || "",
      referencia: payment.referencia || payment.referencia_transferencia || "",
      fecha_transferencia: payment.fecha_transferencia || payment.fecha || "",
      motivo: "",
    })
    setShowRectifyModal(true)
    if (rectifyBanks.length === 0) {
      try {
        const banks = await api.financial.banks.list()
        setRectifyBanks(banks || [])
      } catch (err) {
        console.error("Error cargando bancos para rectificación", err)
      }
    }
  }

  const handleSaveRectify = async () => {
    if (!rectifyPaymentTarget) return
    if (!rectifyForm.motivo || rectifyForm.motivo.trim().length < 3) {
      toast.error("Motivo obligatorio", "Debe ingresar el motivo de la rectificación para la bitácora de auditoría.")
      return
    }
    const esBancario = ["transferencia", "deposito", "deposito_bancario"].includes(rectifyForm.forma_pago)
    if (esBancario && !rectifyForm.bank_account_id) {
      toast.error("Banco obligatorio", "Debe seleccionar la cuenta bancaria de destino.")
      return
    }
    setRectifyLoading(true)
    try {
      await api.accountsReceivable.rectifyPayment(rectifyPaymentTarget.id, {
        forma_pago: rectifyForm.forma_pago,
        bank_account_id: rectifyForm.bank_account_id || undefined,
        referencia: rectifyForm.referencia || undefined,
        fecha_transferencia: rectifyForm.fecha_transferencia || undefined,
        motivo: rectifyForm.motivo,
      })
      toast.success("Recibo Rectificado", "La imputación del cobro y los saldos se actualizaron correctamente.")
      setShowRectifyModal(false)
      if (selectedDoc) {
        api.accountsReceivable.documentPayments(selectedDoc.id).then(setDocPayments).catch(() => {})
      }
      fetchData()
      if (tab === "recibos" || receiptsList.length > 0) {
        fetchReceipts()
      }
    } catch (err: any) {
      toast.error("Error al rectificar", err?.message || "No se pudo rectificar el pago")
    } finally {
      setRectifyLoading(false)
    }
  }

  // Reportes exportables (Aging / Cobranzas / Deuda Detallada)
  const [reportFechaDesde, setReportFechaDesde] = useState(() => getAsuncionDateStr(new Date(Date.now() - 30 * 24 * 60 * 60 * 1000)))
  const [reportFechaHasta, setReportFechaHasta] = useState(() => getTodayAsuncion())
  const [reportCustomerId, setReportCustomerId] = useState<string>("")
  const [reportCustomerName, setReportCustomerName] = useState<string>("")
  const [reportEmpresaVinculada, setReportEmpresaVinculada] = useState<string>("")
  const [showReportModal, setShowReportModal] = useState(false)

  // Typeahead del modal de reporte
  const [customerSearchInput, setCustomerSearchInput] = useState("")
  const [customerSearchResults, setCustomerSearchResults] = useState<{ id: string; razon_social: string; ruc?: string; empresa_vinculada_nombre?: string }[]>([])
  const [customerSearchOpen, setCustomerSearchOpen] = useState(false)
  const [customerSearchLoading, setCustomerSearchLoading] = useState(false)
  const [empresaSearchInput, setEmpresaSearchInput] = useState("")
  const [empresaSearchResults, setEmpresaSearchResults] = useState<string[]>([])
  const [empresaSearchOpen, setEmpresaSearchOpen] = useState(false)
  const [empresaSearchLoading, setEmpresaSearchLoading] = useState(false)

  // 🛡️ Política de Bloqueo por Mora en Crédito / Extra Club
  const [creditPolicy, setCreditPolicy] = useState<{ bloqueo_mora_activo: boolean; dias_mora_limite: number }>({
    bloqueo_mora_activo: false,
    dias_mora_limite: 60,
  })
  const [showPolicyModal, setShowPolicyModal] = useState(false)
  const [savingPolicy, setSavingPolicy] = useState(false)
  const [formPolicyActivo, setFormPolicyActivo] = useState(false)
  const [formPolicyDias, setFormPolicyDias] = useState<number>(60)

  // Registrar pago & Cobro Global FIFO
  const [showPaymentModal, setShowPaymentModal] = useState<string | null>(null)
  const [pendingDocs, setPendingDocs] = useState<PendingDoc[]>([])
  const [pendingLoading, setPendingLoading] = useState(false)
  const [allocations, setAllocations] = useState<Record<string, string>>({})
  const [payMontoGlobal, setPayMontoGlobal] = useState<string>("")
  const [payMontoGlobalError, setPayMontoGlobalError] = useState<string | null>(null)
  const [selectedBatchDocs, setSelectedBatchDocs] = useState<Record<string, boolean>>({})
  const [completedReceipt, setCompletedReceipt] = useState<{ id: string; numero_recibo: string; monto_total: number; documentos_afectados: number } | null>(null)
  const [payFormaPago, setPayFormaPago] = useState("efectivo")
  const [payReferencia, setPayReferencia] = useState("")
  const [payFecha, setPayFecha] = useState(() => getTodayAsuncion())
  const [payObservaciones, setPayObservaciones] = useState("")
  const [submittingPayment, setSubmittingPayment] = useState(false)

  // Anulación de recibo de cobro (sin eliminar el registro)
  const [voidPaymentTarget, setVoidPaymentTarget] = useState<any | null>(null)
  const [voidPaymentMotivo, setVoidPaymentMotivo] = useState("")
  const [voidingPayment, setVoidingPayment] = useState(false)

  // 💵 Desglose Multimoneda & Bóveda Físico
  const [payMontoPYG, setPayMontoPYG] = useState<number>(0)
  const [payMontoBRL, setPayMontoBRL] = useState<number>(0)
  const [payMontoUSD, setPayMontoUSD] = useState<number>(0)
  const [payMontoTransferencia, setPayMontoTransferencia] = useState<number>(0)
  const [payMontoCheque, setPayMontoCheque] = useState<number>(0)
  const [payTasaBRL, setPayTasaBRL] = useState<number>(0)
  const [payTasaUSD, setPayTasaUSD] = useState<number>(0)

  // 🏦 Medios Digitales y Bancarios Adicionales
  const [payMontoDeposito, setPayMontoDeposito] = useState<number>(0)
  const [payReferenciaDeposito, setPayReferenciaDeposito] = useState("")
  const [payMontoTarjetaDebito, setPayMontoTarjetaDebito] = useState<number>(0)
  const [payVoucherTarjetaDebito, setPayVoucherTarjetaDebito] = useState("")
  const [payMontoTarjetaCredito, setPayMontoTarjetaCredito] = useState<number>(0)
  const [payVoucherTarjetaCredito, setPayVoucherTarjetaCredito] = useState("")
  const [payMontoQR, setPayMontoQR] = useState<number>(0)
  const [payReferenciaQR, setPayReferenciaQR] = useState("")
  const [payMontoPIX, setPayMontoPIX] = useState<number>(0)
  const [payReferenciaPIX, setPayReferenciaPIX] = useState("")
  const [payChequesList, setPayChequesList] = useState<ChequeItem[]>([])

  // 🏛️ Tesorería, Bóveda y Bancos
  const [bankAccounts, setBankAccounts] = useState<any[]>([])
  const [payDestinoFondos, setPayDestinoFondos] = useState<"boveda" | "caja">("boveda")
  const [payBankAccountId, setPayBankAccountId] = useState("")
  const [payFechaTransferencia, setPayFechaTransferencia] = useState(() => getTodayAsuncion())
  const [payReferenciaTransferencia, setPayReferenciaTransferencia] = useState("")
  const [payChequeNumero, setPayChequeNumero] = useState("")
  const [payChequeBanco, setPayChequeBanco] = useState("")
  const [payChequeLibrador, setPayChequeLibrador] = useState("")
  const [payChequeRuc, setPayChequeRuc] = useState("")
  const [payChequeFechaEmision, setPayChequeFechaEmision] = useState(() => getTodayAsuncion())
  const [payChequeFechaCobro, setPayChequeFechaCobro] = useState(() => getTodayAsuncion())
  const [customerCreditBalance, setCustomerCreditBalance] = useState<{ disponible: number; retenido_por_cheque: number; items: any[] }>({
    disponible: 0,
    retenido_por_cheque: 0,
    items: [],
  })
  const [usarSaldoFavor, setUsarSaldoFavor] = useState(false)
  const [usarSaldoFavorMonto, setUsarSaldoFavorMonto] = useState<number>(0)

  // ⚖️ Retenciones DNIT / SET (Ley 6380/19)
  const [aplicaRetencion, setAplicaRetencion] = useState(false)
  const [montoRetencionManual, setMontoRetencionManual] = useState<string>("")
  const [retencionNumeroComprobante, setRetencionNumeroComprobante] = useState("")
  const [retencionFecha, setRetencionFecha] = useState(() => getTodayAsuncion())
  const [retencionPorcentaje, setRetencionPorcentaje] = useState(30)
  const [retencionRegimen, setRetencionRegimen] = useState<string>("general")
  const [paymentCustomerInfo, setPaymentCustomerInfo] = useState<{
    razon_social: string
    ruc?: string
    empresa_vinculada?: string
    es_agente_retencion?: boolean
    regimen_retencion?: string
    porcentaje_retencion_iva?: number
  } | null>(null)

  // 🔄 Compensación de Consumo Interno (Gastos Operativos)
  const [expenseCategories, setExpenseCategories] = useState<{ id: string; nombre: string }[]>([])
  const [costCenters, setCostCenters] = useState<{ id: string; nombre: string }[]>([])
  const [payCategoryId, setPayCategoryId] = useState("")
  const [payCostCenterId, setPayCostCenterId] = useState("")
  const [availableRequisitions, setAvailableRequisitions] = useState<any[]>([])
  const [payRequisicionId, setPayRequisicionId] = useState("")
  const [payProductionArea, setPayProductionArea] = useState("")

  // 🏢 Consumo Interno (Grupo Santa Teresa E.A.S.)
  const [internalDocs, setInternalDocs] = useState<AccountsReceivable[]>([])
  const [internalLoading, setInternalLoading] = useState(false)
  const [internalFilterStatus, setInternalFilterStatus] = useState<"pendiente" | "pagado" | "todos">("pendiente")
  const [internalSearch, setInternalSearch] = useState("")
  const [selectedInternalDocIds, setSelectedInternalDocIds] = useState<Record<string, boolean>>({})

  // Modal Dedicado de Compensación
  const [showCompensarModal, setShowCompensarModal] = useState(false)
  const [compensateTargetDocs, setCompensateTargetDocs] = useState<AccountsReceivable[]>([])
  const [compCategoryId, setCompCategoryId] = useState("")
  const [compCostCenterId, setCompCostCenterId] = useState("")
  const [compProductionArea, setCompProductionArea] = useState("")
  const [compNaturaleza, setCompNaturaleza] = useState<"CMV_MATERIA_PRIMA" | "OPEX_GASTO_OPERATIVO">("CMV_MATERIA_PRIMA")
  const [compRequisicionId, setCompRequisicionId] = useState("")
  const [compObservaciones, setCompObservaciones] = useState("")
  const [compFecha, setCompFecha] = useState(() => getTodayAsuncion())
  const [submittingCompensacion, setSubmittingCompensacion] = useState(false)

  // ⚡ Modal de Inicio Rápido de Cobro (Cabecera)
  const [showQuickCobroModal, setShowQuickCobroModal] = useState(false)
  const [quickCustomerSearch, setQuickCustomerSearch] = useState("")
  const [quickCustomerApiResults, setQuickCustomerApiResults] = useState<any[]>([])
  const [quickCustomerLoading, setQuickCustomerLoading] = useState(false)

  // Clientes con saldo pendiente provenientes del aging (ordenados alfabéticamente)
  const debtorCustomers = useMemo(() => {
    if (!aging?.por_clientes) return []
    return aging.por_clientes
      .slice()
      .sort((a, b) => (a.customer_name || "").localeCompare(b.customer_name || ""))
      .map(c => ({
        id: c.customer_id,
        razon_social: c.customer_name || "Cliente sin nombre",
        ruc: c.customer_ruc,
        empresa_vinculada_nombre: c.empresa_vinculada_nombre,
        saldo_total: Number(c.saldo_total || 0),
        total_documentos: c.total_documentos || 0,
        has_debt: true,
      }))
  }, [aging?.por_clientes])

  // Mapa de deudas para lookup rápido
  const customerDebtMap = useMemo(() => {
    const map = new Map<string, { saldo_total: number; total_documentos: number }>()
    debtorCustomers.forEach(c => {
      map.set(c.id, { saldo_total: c.saldo_total, total_documentos: c.total_documentos })
    })
    return map
  }, [debtorCustomers])

  // Clientes a mostrar en el modal de cobro rápido
  const displayedQuickCustomers = useMemo(() => {
    const term = quickCustomerSearch.trim().toLowerCase()
    if (!term) {
      if (debtorCustomers.length > 0) return debtorCustomers
      return quickCustomerApiResults.map(r => ({
        id: r.id,
        razon_social: r.razon_social || "Cliente sin nombre",
        ruc: r.ruc,
        empresa_vinculada_nombre: r.empresa_vinculada_nombre,
        saldo_total: 0,
        total_documentos: 0,
        has_debt: false,
      }))
    }

    // Filtrar deudores locales en tiempo real
    const localMatches = debtorCustomers.filter(c =>
      (c.razon_social && c.razon_social.toLowerCase().includes(term)) ||
      (c.ruc && c.ruc.toLowerCase().includes(term)) ||
      (c.empresa_vinculada_nombre && c.empresa_vinculada_nombre.toLowerCase().includes(term))
    )

    // Fusionar con resultados de API
    const seenIds = new Set(localMatches.map(c => c.id))
    const apiMatches: typeof debtorCustomers = []

    for (const r of quickCustomerApiResults) {
      if (!seenIds.has(r.id)) {
        seenIds.add(r.id)
        const debtInfo = customerDebtMap.get(r.id)
        apiMatches.push({
          id: r.id,
          razon_social: r.razon_social || "Cliente sin nombre",
          ruc: r.ruc,
          empresa_vinculada_nombre: r.empresa_vinculada_nombre,
          saldo_total: debtInfo ? debtInfo.saldo_total : 0,
          total_documentos: debtInfo ? debtInfo.total_documentos : 0,
          has_debt: !!debtInfo && debtInfo.saldo_total > 0,
        })
      }
    }

    return [...localMatches, ...apiMatches]
  }, [quickCustomerSearch, debtorCustomers, quickCustomerApiResults, customerDebtMap])

  // 🏢 Convenios Corporativos y Nóminas (Empresas Vinculadas)
  const [agreements, setAgreements] = useState<any[]>([])
  const [agreementsLoading, setAgreementsLoading] = useState(false)
  const [selectedEmpresa, setSelectedEmpresa] = useState<string | null>(null)
  const [empresaPending, setEmpresaPending] = useState<any | null>(null)
  const [empresaPendingLoading, setEmpresaPendingLoading] = useState(false)
  const [remissions, setRemissions] = useState<any[]>([])
  const [remissionsLoading, setRemissionsLoading] = useState(false)
  const [remissionsSortOrder, setRemissionsSortOrder] = useState<"pendientes_primero" | "recientes" | "antiguos" | "mayor_monto">("pendientes_primero")
  const [remissionsFilter, setRemissionsFilter] = useState<"todos" | "pendientes" | "pagados">("todos")
  const [showRemitModal, setShowRemitModal] = useState(false)
  const [remitPeriodo, setRemitPeriodo] = useState(() => {
    const now = new Date()
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
  })
  const [remitFechaCorte, setRemitFechaCorte] = useState(() => getTodayAsuncion())
  const [remitTipoDestino, setRemitTipoDestino] = useState<"personal" | "empresa" | "todos">("personal")
  const [remitModo, setRemitModo] = useState<"completo" | "selectivo">("completo")
  const [selectedRemitDocIds, setSelectedRemitDocIds] = useState<Set<string>>(new Set())
  const [remitSearchFilter, setRemitSearchFilter] = useState("")
  const [expandedFuncionarioId, setExpandedFuncionarioId] = useState<string | null>(null)
  const [remitNotas, setRemitNotas] = useState("")
  const [remitting, setRemitting] = useState(false)
  const [showPayRemissionModal, setShowPayRemissionModal] = useState<any | null>(null)
  const [revertRemissionModal, setRevertRemissionModal] = useState<any | null>(null)
  const [revertMotivo, setRevertMotivo] = useState("")
  const [revertingRemission, setRevertingRemission] = useState(false)
  const [cancelRemissionModal, setCancelRemissionModal] = useState<any | null>(null)
  const [cancelMotivo, setCancelMotivo] = useState("")
  const [cancelingRemission, setCancelingRemission] = useState(false)
  const [payRemForm, setPayRemForm] = useState({
    monto: "" as string | number,
    forma_pago: "transferencia",
    bank_account_id: "",
    referencia: "",
    fecha_pago: getTodayAsuncion(),
    notas: "",
    // Cheques al día / diferidos
    numero_cheque: "",
    banco_cheque: "BANCO CONTINENTAL",
    es_cheque_diferido: false,
    fecha_cheque_emision: getTodayAsuncion(),
    fecha_cheque_cobro: getTodayAsuncion(),
    titular_cheque: "",
    // Medios combinados / multimedio
    monto_pyg: 0,
    monto_brl: 0,
    monto_usd: 0,
    tasa_brl: 0,
    tasa_usd: 0,
    monto_transferencia: 0,
    fecha_transferencia: getTodayAsuncion(),
    referencia_transferencia: "",
    monto_deposito: 0,
    referencia_deposito: "",
    monto_cheque: 0,
    monto_tarjeta_debito: 0,
    voucher_tarjeta_debito: "",
    monto_tarjeta_credito: 0,
    voucher_tarjeta_credito: "",
    monto_qr: 0,
    referencia_qr: "",
    monto_pix: 0,
    referencia_pix: "",
    aplica_retencion: false,
    monto_retencion: 0,
    retencion_numero_comprobante: "",
    retencion_fecha: getTodayAsuncion(),
    retencion_porcentaje: 30,
  })
  const [payRemChequesList, setPayRemChequesList] = useState<ChequeItem[]>([])
  const [payingRemission, setPayingRemission] = useState(false)

  // 📝 Estados para Edición de Remisión Corporativa
  const [showEditRemissionModal, setShowEditRemissionModal] = useState<any | null>(null)
  const [editRemDetail, setEditRemDetail] = useState<any | null>(null)
  const [editRemLoading, setEditRemLoading] = useState(false)
  const [editRemSaving, setEditRemSaving] = useState(false)
  const [editPeriodo, setEditPeriodo] = useState("")
  const [editFechaCorte, setEditFechaCorte] = useState("")
  const [editNotas, setEditNotas] = useState("")
  const [editSelectedDocIds, setEditSelectedDocIds] = useState<Set<string>>(new Set())
  const [editAvailablePendingDocs, setEditAvailablePendingDocs] = useState<any[]>([])
  const [editShowAddPending, setEditShowAddPending] = useState(false)
  const [editSearchQuery, setEditSearchQuery] = useState("")
  const [expandedEditFuncIds, setExpandedEditFuncIds] = useState<Set<string>>(new Set())

  const toggleExpandEditFunc = (funcId: string) => {
    setExpandedEditFuncIds(prev => {
      const next = new Set(prev)
      if (next.has(funcId)) next.delete(funcId)
      else next.add(funcId)
      return next
    })
  }

  const expandAllEditFuncs = () => {
    if (!editRemDetail?.funcionarios) return
    setExpandedEditFuncIds(new Set(editRemDetail.funcionarios.map((f: any) => f.customer_id)))
  }

  const collapseAllEditFuncs = () => {
    setExpandedEditFuncIds(new Set())
  }

  const filteredEditFuncionarios = useMemo(() => {
    if (!editRemDetail?.funcionarios) return []
    const q = editSearchQuery.toLowerCase().trim()
    if (!q) return editRemDetail.funcionarios

    return editRemDetail.funcionarios.filter((f: any) => {
      const matchName = (f.customer_name || "").toLowerCase().includes(q)
      const matchCi = (f.ci_numero || f.customer_ruc || "").toLowerCase().includes(q)
      const matchDoc = f.documentos?.some((d: any) => (d.numero_documento || "").toLowerCase().includes(q))
      return matchName || matchCi || matchDoc
    })
  }, [editRemDetail, editSearchQuery])

  const filteredAvailablePendingDocs = useMemo(() => {
    if (!editAvailablePendingDocs.length) return []
    const q = editSearchQuery.toLowerCase().trim()
    if (!q) return editAvailablePendingDocs

    return editAvailablePendingDocs.filter((d: any) => {
      const matchName = (d.funcionario_nombre || "").toLowerCase().includes(q)
      const matchCi = (d.funcionario_ci || "").toLowerCase().includes(q)
      const matchDoc = (d.numero_documento || "").toLowerCase().includes(q)
      return matchName || matchCi || matchDoc
    })
  }, [editAvailablePendingDocs, editSearchQuery])

  const editComputedTotals = useMemo(() => {
    if (!showEditRemissionModal) return { total: 0, cantDocs: 0, cantFuncs: 0 }
    let total = 0
    const funcIds = new Set<string>()

    // Comprobantes del detalle original de la remisión
    editRemDetail?.funcionarios?.forEach((f: any) => {
      f.documentos?.forEach((d: any) => {
        if (editSelectedDocIds.has(d.id)) {
          total += Number(d.saldo_pendiente || d.monto_original || 0)
          funcIds.add(f.customer_id)
        }
      })
    })

    // Comprobantes adicionales agregados de pendientes
    editAvailablePendingDocs.forEach((d: any) => {
      if (editSelectedDocIds.has(d.id)) {
        total += Number(d.saldo_pendiente || d.monto_original || 0)
        funcIds.add(d.customer_id)
      }
    })

    return {
      total,
      cantDocs: editSelectedDocIds.size,
      cantFuncs: funcIds.size,
    }
  }, [showEditRemissionModal, editRemDetail, editSelectedDocIds, editAvailablePendingDocs])

  const remissionsCounts = useMemo(() => {
    let pendientes = 0
    let pagados = 0
    remissions.forEach((r) => {
      const isPend = (r.estado !== "PAGADO" && r.estado !== "ANULADO") || Number(r.saldo_pendiente) > 0
      if (isPend) pendientes++
      else if (r.estado === "PAGADO") pagados++
    })
    return { total: remissions.length, pendientes, pagados }
  }, [remissions])

  const filteredAndSortedRemissions = useMemo(() => {
    let list = [...remissions]
    if (remissionsFilter === "pendientes") {
      list = list.filter((r) => (r.estado !== "PAGADO" && r.estado !== "ANULADO") || Number(r.saldo_pendiente) > 0)
    } else if (remissionsFilter === "pagados") {
      list = list.filter((r) => r.estado === "PAGADO" && Number(r.saldo_pendiente) <= 0)
    }

    list.sort((a, b) => {
      if (remissionsSortOrder === "pendientes_primero") {
        const aPendiente = (a.estado !== "PAGADO" && a.estado !== "ANULADO") || Number(a.saldo_pendiente) > 0 ? 1 : 0
        const bPendiente = (b.estado !== "PAGADO" && b.estado !== "ANULADO") || Number(b.saldo_pendiente) > 0 ? 1 : 0
        if (aPendiente !== bPendiente) {
          return bPendiente - aPendiente // pendientes primero
        }
        return new Date(b.created_at || b.fecha || 0).getTime() - new Date(a.created_at || a.fecha || 0).getTime()
      } else if (remissionsSortOrder === "recientes") {
        return new Date(b.created_at || b.fecha || 0).getTime() - new Date(a.created_at || a.fecha || 0).getTime()
      } else if (remissionsSortOrder === "antiguos") {
        return new Date(a.created_at || a.fecha || 0).getTime() - new Date(b.created_at || b.fecha || 0).getTime()
      } else if (remissionsSortOrder === "mayor_monto") {
        return Number(b.monto_total || 0) - Number(a.monto_total || 0)
      }
      return 0
    })

    return list
  }, [remissions, remissionsSortOrder, remissionsFilter])


  // 📊 Filtros en línea del Centro de Reportes
  const [repAgingDesde, setRepAgingDesde] = useState(() => getAsuncionDateStr(new Date(Date.now() - 30 * 24 * 60 * 60 * 1000)))
  const [repAgingHasta, setRepAgingHasta] = useState(() => getTodayAsuncion())
  const [repCobranzasDesde, setRepCobranzasDesde] = useState(() => getAsuncionDateStr(new Date(Date.now() - 30 * 24 * 60 * 60 * 1000)))
  const [repCobranzasHasta, setRepCobranzasHasta] = useState(() => getTodayAsuncion())
  const [repEmpresaExtracto, setRepEmpresaExtracto] = useState("")
  const [repPeriodoExtracto, setRepPeriodoExtracto] = useState(() => {
    const now = new Date()
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
  })
  const [repSelectedRemissionId, setRepSelectedRemissionId] = useState("")
  const [repCustomerEstadoCuenta, setRepCustomerEstadoCuenta] = useState<{ id: string; razon_social: string; ruc?: string } | null>(null)
  const [repCustSearchInput, setRepCustSearchInput] = useState("")
  const [repCustSearchResults, setRepCustSearchResults] = useState<any[]>([])
  const [repCustSearchOpen, setRepCustSearchOpen] = useState(false)
  const [repCustSearchLoading, setRepCustSearchLoading] = useState(false)
  const [repLoadingCard, setRepLoadingCard] = useState<string | null>(null)

  // Cobranzas + linea de credito
  const [collectionActions, setCollectionActions] = useState<CollectionAction[]>([])
  const [creditAccount, setCreditAccount] = useState<CreditAccount | null>(null)
  const [showCollectionForm, setShowCollectionForm] = useState(false)
  const [collectionForm, setCollectionForm] = useState({ tipo: "llamada", resultado: "", notas: "", contacto: "", proximo_contacto: "", compromiso_pago: "", monto_comprometido: "" })


  const toast = useToast()

  const PAGE_SIZE = 50
  const [page, setPage] = useState(0)
  const [docsTotal, setDocsTotal] = useState(0)

  const [debouncedSearch, setDebouncedSearch] = useState(search)
  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(search), 300)
    return () => clearTimeout(t)
  }, [search])

  // Buscador de cliente (typeahead) del modal de reporte
  useEffect(() => {
    if (!customerSearchInput.trim()) { setCustomerSearchResults([]); return }
    setCustomerSearchLoading(true)
    const t = setTimeout(() => {
      api.customers.list({ search: customerSearchInput.trim(), limit: 20 })
        .then(rows => setCustomerSearchResults(rows.map(r => ({ id: r.id, razon_social: r.razon_social || "Cliente sin nombre", ruc: r.ruc, empresa_vinculada_nombre: r.empresa_vinculada_nombre || undefined }))))
        .catch(() => setCustomerSearchResults([]))
        .finally(() => setCustomerSearchLoading(false))
    }, 300)
    return () => clearTimeout(t)
  }, [customerSearchInput])

  // Buscador de empresa vinculada (typeahead) del modal de reporte
  useEffect(() => {
    if (!empresaSearchInput.trim()) { setEmpresaSearchResults([]); return }
    setEmpresaSearchLoading(true)
    const t = setTimeout(() => {
      api.accountsReceivable.searchEmpresasVinculadas(empresaSearchInput.trim())
        .then(rows => setEmpresaSearchResults(rows))
        .catch(() => setEmpresaSearchResults([]))
        .finally(() => setEmpresaSearchLoading(false))
    }, 300)
    return () => clearTimeout(t)
  }, [empresaSearchInput])

  // Cargar cuentas bancarias activas para cobro en tesorería y convenios
  useEffect(() => {
    api.accountsReceivable.listBanks()
      .then(rows => {
        setBankAccounts(rows || [])
        if (rows && rows.length > 0) setPayBankAccountId(rows[0].id)
      })
      .catch(() => setBankAccounts([]))
    fetchAgreements()
    fetchRemissions()
  }, [])

  // Buscador rápido de clientes para el modal de cabecera "Registrar Cobro"
  useEffect(() => {
    const term = quickCustomerSearch.trim()
    if (!term) {
      setQuickCustomerApiResults([])
      setQuickCustomerLoading(false)
      // Si el aging no tiene clientes deudores y el modal se abre, precargar clientes generales
      if (showQuickCobroModal && debtorCustomers.length === 0) {
        setQuickCustomerLoading(true)
        api.customers.list({ limit: 30 })
          .then(rows => setQuickCustomerApiResults(rows || []))
          .catch(() => setQuickCustomerApiResults([]))
          .finally(() => setQuickCustomerLoading(false))
      }
      return
    }

    setQuickCustomerLoading(true)
    const t = setTimeout(() => {
      api.customers.list({ search: term, limit: 30 })
        .then(rows => setQuickCustomerApiResults(rows || []))
        .catch(() => setQuickCustomerApiResults([]))
        .finally(() => setQuickCustomerLoading(false))
    }, 250)
    return () => clearTimeout(t)
  }, [quickCustomerSearch, showQuickCobroModal, debtorCustomers.length])

  // Buscador de cliente para Reporte "Estado de Cuenta"
  useEffect(() => {
    if (!repCustSearchInput.trim()) { setRepCustSearchResults([]); return }
    setRepCustSearchLoading(true)
    const t = setTimeout(() => {
      api.customers.list({ search: repCustSearchInput.trim(), limit: 15 })
        .then(rows => setRepCustSearchResults(rows))
        .catch(() => setRepCustSearchResults([]))
        .finally(() => setRepCustSearchLoading(false))
    }, 300)
    return () => clearTimeout(t)
  }, [repCustSearchInput])

  // Carga de Convenios y Remisiones al entrar a la pestaña
  const fetchAgreements = async () => {
    setAgreementsLoading(true)
    try {
      const data = await api.accountsReceivable.corporateAgreementsSummary()
      setAgreements(data || [])
    } catch {
      toast.error("Error", "No se pudieron cargar los convenios de empresas vinculadas")
    } finally {
      setAgreementsLoading(false)
    }
  }

  const fetchRemissions = async () => {
    setRemissionsLoading(true)
    try {
      const data = await api.accountsReceivable.listCorporateRemissions()
      setRemissions(Array.isArray(data) ? data : [])
    } catch {
      toast.error("Error", "No se pudieron cargar las remisiones corporativas")
    } finally {
      setRemissionsLoading(false)
    }
  }

  const handleSelectEmpresa = async (empresaNombre: string, fechaCorteOverride?: string, tipoDestinoOverride?: string) => {
    if (selectedEmpresa === empresaNombre && !fechaCorteOverride && !tipoDestinoOverride) {
      setSelectedEmpresa("")
      setEmpresaPending(null)
      return
    }
    setSelectedEmpresa(empresaNombre)
    setEmpresaPendingLoading(true)
    const fecha = fechaCorteOverride !== undefined ? fechaCorteOverride : remitFechaCorte
    const tipo = tipoDestinoOverride !== undefined ? tipoDestinoOverride : remitTipoDestino
    try {
      const data = await api.accountsReceivable.corporateAgreementPendingDocs(empresaNombre, fecha || undefined, tipo || undefined)
      if (data && Array.isArray(data.documentos)) {
        data.documentos.sort((a: any, b: any) => new Date(b.fecha_emision || b.created_at || 0).getTime() - new Date(a.fecha_emision || a.created_at || 0).getTime())
      }
      setEmpresaPending(data)
      setTimeout(() => {
        const el = document.getElementById("nomina-drilldown-panel")
        if (el) el.scrollIntoView({ behavior: "smooth", block: "start" })
      }, 150)
    } catch (e: any) {
      toast.error("Error", e.message || "No se pudieron cargar los documentos pendientes de la empresa")
    } finally {
      setEmpresaPendingLoading(false)
    }
  }

  const handleOpenRemitModalForEmpresa = async (empresaNombre: string) => {
    setSelectedEmpresa(empresaNombre)
    setEmpresaPendingLoading(true)
    try {
      const data = await api.accountsReceivable.corporateAgreementPendingDocs(empresaNombre, remitFechaCorte || undefined, remitTipoDestino)
      setEmpresaPending(data)
      const allDocIds = new Set<string>()
      data?.funcionarios?.forEach((f: any) => {
        f.documentos?.forEach((d: any) => {
          allDocIds.add(d.id)
        })
      })
      setSelectedRemitDocIds(allDocIds)
      setRemitModo("completo")
      setShowRemitModal(true)
    } catch (e: any) {
      toast.error("Error", e.message || "No se pudieron cargar los comprobantes de la empresa")
    } finally {
      setEmpresaPendingLoading(false)
    }
  }

  const handleRemitFechaCorteChange = async (newFecha: string) => {
    setRemitFechaCorte(newFecha)
    if (!selectedEmpresa) return
    setEmpresaPendingLoading(true)
    try {
      const data = await api.accountsReceivable.corporateAgreementPendingDocs(selectedEmpresa, newFecha || undefined, remitTipoDestino)
      setEmpresaPending(data)
      const allDocIds = new Set<string>()
      data?.funcionarios?.forEach((f: any) => {
        f.documentos?.forEach((d: any) => {
          allDocIds.add(d.id)
        })
      })
      setSelectedRemitDocIds(allDocIds)
    } catch (e: any) {
      toast.error("Error al actualizar fecha de corte", e.message)
    } finally {
      setEmpresaPendingLoading(false)
    }
  }

  const handleRemitTipoDestinoChange = async (newTipo: "personal" | "empresa" | "todos") => {
    setRemitTipoDestino(newTipo)
    if (!selectedEmpresa) return
    setEmpresaPendingLoading(true)
    try {
      const data = await api.accountsReceivable.corporateAgreementPendingDocs(selectedEmpresa, remitFechaCorte || undefined, newTipo)
      setEmpresaPending(data)
      const allDocIds = new Set<string>()
      data?.funcionarios?.forEach((f: any) => {
        f.documentos?.forEach((d: any) => {
          allDocIds.add(d.id)
        })
      })
      setSelectedRemitDocIds(allDocIds)
    } catch (e: any) {
      toast.error("Error al actualizar alcance del lote", e.message)
    } finally {
      setEmpresaPendingLoading(false)
    }
  }

  const toggleSelectAllDocs = (select: boolean) => {
    if (!empresaPending?.funcionarios) return
    if (!select) {
      setSelectedRemitDocIds(new Set())
      return
    }
    const all = new Set<string>()
    empresaPending.funcionarios.forEach((f: any) => {
      f.documentos?.forEach((d: any) => {
        all.add(d.id)
      })
    })
    setSelectedRemitDocIds(all)
  }

  const toggleFuncionarioDocs = (funcionario: any) => {
    const docs = funcionario.documentos || []
    if (docs.length === 0) return
    const allSelected = docs.every((d: any) => selectedRemitDocIds.has(d.id))
    const next = new Set(selectedRemitDocIds)
    if (allSelected) {
      docs.forEach((d: any) => next.delete(d.id))
    } else {
      docs.forEach((d: any) => next.add(d.id))
    }
    setSelectedRemitDocIds(next)
  }

  const toggleSingleDoc = (docId: string) => {
    const next = new Set(selectedRemitDocIds)
    if (next.has(docId)) {
      next.delete(docId)
    } else {
      next.add(docId)
    }
    setSelectedRemitDocIds(next)
  }

  const { selectedTotalMonto, selectedFuncsCount, totalDocsInCutoff, totalFuncsInCutoff } = useMemo(() => {
    if (!empresaPending?.funcionarios) {
      return { selectedTotalMonto: 0, selectedFuncsCount: 0, totalDocsInCutoff: 0, totalFuncsInCutoff: 0 }
    }
    let totalMonto = 0
    let funcsCount = 0
    let allDocsCount = 0
    empresaPending.funcionarios.forEach((f: any) => {
      const docs = f.documentos || []
      allDocsCount += docs.length
      let hasSelected = false
      docs.forEach((d: any) => {
        if (selectedRemitDocIds.has(d.id)) {
          totalMonto += Number(d.saldo_pendiente || 0)
          hasSelected = true
        }
      })
      if (hasSelected) funcsCount++
    })
    return {
      selectedTotalMonto: totalMonto,
      selectedFuncsCount: funcsCount,
      totalDocsInCutoff: allDocsCount,
      totalFuncsInCutoff: empresaPending.funcionarios.length,
    }
  }, [empresaPending, selectedRemitDocIds])

  const filteredFuncionarios = useMemo(() => {
    if (!empresaPending?.funcionarios) return []
    const list = [...empresaPending.funcionarios].sort((a: any, b: any) => {
      const nameA = (a.customer_name || a.customer_nombre || "").toLowerCase()
      const nameB = (b.customer_name || b.customer_nombre || "").toLowerCase()
      return nameA.localeCompare(nameB)
    })
    if (!remitSearchFilter.trim()) return list
    const q = remitSearchFilter.toLowerCase().trim()
    return list.filter((f: any) => {
      const name = (f.customer_name || f.customer_nombre || "").toLowerCase()
      const ci = (f.ci_numero || f.customer_ruc || "").toLowerCase()
      return name.includes(q) || ci.includes(q)
    })
  }, [empresaPending, remitSearchFilter])

  useEffect(() => {
    if (tab === "empresas_vinculadas" || tab === "reportes") {
      fetchAgreements()
      fetchRemissions()
    }
  }, [tab])

  const handleExecuteRemit = async () => {
    if (!selectedEmpresa) return
    if (remitModo === "selectivo" && selectedRemitDocIds.size === 0) {
      toast.warning("Selección requerida", "Debes seleccionar al menos un comprobante para el corte selectivo")
      return
    }
    setRemitting(true)
    try {
      const res = await api.accountsReceivable.createCorporateRemission({
        empresa_vinculada_nombre: selectedEmpresa,
        periodo_mes: remitPeriodo,
        fecha_corte: remitFechaCorte || undefined,
        tipo_destino: remitTipoDestino,
        accounts_receivable_ids: remitModo === "selectivo" ? Array.from(selectedRemitDocIds) : undefined,
        notas: remitNotas || undefined,
      })
      toast.success(
        "Corte y Remisión ejecutada con éxito",
        `Lote ${res.numero_remision} emitido. Se procesaron ${res.cantidad_documentos} comprobantes de ${res.cantidad_funcionarios} funcionarios. Descargando Resumen Consolidado A4...`
      )
      if (res.id) {
        api.accountsReceivable.downloadRemisionPdf(res.id, res.numero_remision)
      }
      setShowRemitModal(false)
      setRemitNotas("")
      setSelectedRemitDocIds(new Set())
      fetchAgreements()
      fetchRemissions()
      handleSelectEmpresa(selectedEmpresa, remitFechaCorte, remitTipoDestino)
      fetchData()
    } catch (e: any) {
      toast.error("Error al ejecutar corte", e.message || "Ocurrió un error al procesar la remisión")
    } finally {
      setRemitting(false)
    }
  }

  const handlePayRemission = async () => {
    if (!showPayRemissionModal) return
    const isMixto = payRemForm.forma_pago === "mixto"
    if (isMixto && ((payRemForm.monto_brl > 0 && !(payRemForm.tasa_brl > 1 || cotizacion.BRL > 0)) || (payRemForm.monto_usd > 0 && !(payRemForm.tasa_usd > 1 || cotizacion.USD > 0)))) {
      toast.error("Falta la cotización", "Cargala en Configuración o escribila en la casilla antes de continuar.")
      return
    }
    let monto = 0

    if (isMixto) {
      monto = totalMixtoRemisionCargado
      if (monto <= 0) {
        toast.warning("Monto requerido", "Cargá al menos un medio de cobro en el desglose combinado")
        return
      }
    } else {
      const rawMonto = payRemForm.monto
      monto = typeof rawMonto === 'number' ? rawMonto : parseFloat(String(rawMonto).replace(/\./g, '').replace(',', '.'))
      if (!monto || monto <= 0) {
        toast.warning("Monto requerido", "Ingresá un monto válido pagado por la empresa")
        return
      }

      if (payRemForm.forma_pago === "cheque") {
        if (!payRemForm.numero_cheque.trim()) {
          toast.warning("N° de Cheque requerido", "Por favor ingresá el número del cheque recibido")
          return
        }
        if (payRemForm.es_cheque_diferido && !payRemForm.fecha_cheque_cobro) {
          toast.warning("Fecha de Cobro requerida", "Ingresá la fecha de cobro para el cheque diferido")
          return
        }
      }
    }

    setPayingRemission(true)
    try {
      const netoRem = payRemForm.aplica_retencion ? Math.max(0, monto - (payRemForm.monto_retencion || 0)) : monto
      const res = await api.accountsReceivable.payCorporateRemission(showPayRemissionModal.id, {
        monto,
        forma_pago: payRemForm.forma_pago,
        bank_account_id: (payRemForm.forma_pago === "transferencia" || payRemForm.forma_pago === "deposito_bancario" || payRemForm.forma_pago === "mixto") ? (payRemForm.bank_account_id || undefined) : undefined,
        referencia: payRemForm.referencia || undefined,
        fecha_pago: payRemForm.fecha_pago || undefined,
        notas: payRemForm.notas || undefined,
        // Cheques al día / diferidos simples
        numero_cheque: payRemForm.numero_cheque.trim() || undefined,
        banco_cheque: payRemForm.banco_cheque || undefined,
        es_cheque_diferido: payRemForm.es_cheque_diferido,
        fecha_cheque_emision: payRemForm.fecha_cheque_emision || undefined,
        fecha_cheque_cobro: payRemForm.es_cheque_diferido ? payRemForm.fecha_cheque_cobro : (payRemForm.fecha_cheque_emision || undefined),
        titular_cheque: payRemForm.titular_cheque.trim() || undefined,
        // Medios combinados / multimedio
        monto_pyg: isMixto ? payRemForm.monto_pyg : (payRemForm.forma_pago === "efectivo" ? netoRem : 0),
        monto_brl: isMixto ? payRemForm.monto_brl : 0,
        monto_usd: isMixto ? payRemForm.monto_usd : 0,
        tasa_brl: payRemForm.tasa_brl || cotizacion.BRL,
        tasa_usd: payRemForm.tasa_usd || cotizacion.USD,
        monto_transferencia: isMixto ? payRemForm.monto_transferencia : (payRemForm.forma_pago === "transferencia" ? netoRem : 0),
        fecha_transferencia: payRemForm.fecha_transferencia || payRemForm.fecha_pago,
        referencia_transferencia: payRemForm.referencia_transferencia || payRemForm.referencia,
        monto_deposito: isMixto ? payRemForm.monto_deposito : (payRemForm.forma_pago === "deposito_bancario" ? netoRem : 0),
        referencia_deposito: payRemForm.referencia_deposito || payRemForm.referencia,
        monto_cheque: isMixto ? (payRemChequesList.length > 0 ? payRemChequesList.reduce((acc, c) => acc + (c.monto || 0), 0) : payRemForm.monto_cheque) : (payRemForm.forma_pago === "cheque" ? netoRem : 0),
        cheques: isMixto && payRemChequesList.length > 0 ? payRemChequesList.map(c => ({
          numero: c.numero,
          banco: c.banco,
          librador: c.librador,
          ruc: c.ruc,
          monto: c.monto,
          fecha_emision: c.fecha_emision,
          fecha_cobro: c.fecha_cobro,
          diferido: c.es_diferido,
        })) : undefined,
        monto_tarjeta_debito: isMixto ? payRemForm.monto_tarjeta_debito : 0,
        voucher_tarjeta_debito: payRemForm.voucher_tarjeta_debito || undefined,
        monto_tarjeta_credito: isMixto ? payRemForm.monto_tarjeta_credito : 0,
        voucher_tarjeta_credito: payRemForm.voucher_tarjeta_credito || undefined,
        monto_qr: isMixto ? payRemForm.monto_qr : 0,
        referencia_qr: payRemForm.referencia_qr || undefined,
        monto_pix: isMixto ? payRemForm.monto_pix : 0,
        referencia_pix: payRemForm.referencia_pix || undefined,
        aplica_retencion: payRemForm.aplica_retencion,
        monto_retencion: payRemForm.aplica_retencion ? payRemForm.monto_retencion : 0,
        retencion_numero_comprobante: payRemForm.aplica_retencion ? payRemForm.retencion_numero_comprobante : undefined,
        retencion_fecha: payRemForm.aplica_retencion ? payRemForm.retencion_fecha : undefined,
        retencion_porcentaje: payRemForm.aplica_retencion ? payRemForm.retencion_porcentaje : undefined,
      })

      if (payRemForm.forma_pago === "cheque") {
        toast.success(
          "Pago con Cheque Registrado",
          `Se guardó el cheque ${payRemForm.es_cheque_diferido ? 'diferido' : 'al día'} N° ${payRemForm.numero_cheque} en cartera por ${formatPYG(monto)} (${res.estado}).`
        )
      } else {
        toast.success("Pago de empresa registrado", `Se canceló ${formatPYG(monto)} del saldo adeudado por la empresa (${res.estado})`)
      }

      const remId = showPayRemissionModal.id
      const remNum = res.numero_recibo || res.numero_remision || showPayRemissionModal.numero_remision
      const docsCount = showPayRemissionModal.funcionarios_count || 1

      setShowPayRemissionModal(null)
      fetchRemissions()
      fetchAgreements()
      fetchData()

      // Descarga automática del Recibo Oficial de Cobranza (A5 Vertical) y apertura del modal de confirmación
      if (remId) {
        api.accountsReceivable.downloadRemisionReciboPdf(remId, remNum)
      }
      if (res.payment_id) {
        setCompletedReceipt({
          id: res.payment_id,
          numero_recibo: res.numero_recibo || `REC-${remNum}`,
          monto_total: monto,
          documentos_afectados: docsCount,
        })
      }
    } catch (e: any) {
      toast.error("Error al registrar pago", e.message || "No se pudo registrar el pago de la remisión")
    } finally {
      setPayingRemission(false)
    }
  }

  const handleRevertRemissionPayment = async () => {
    if (!revertRemissionModal) return
    setRevertingRemission(true)
    try {
      const res = await api.accountsReceivable.revertCorporateRemissionPayment(revertRemissionModal.id, {
        motivo: revertMotivo.trim() || undefined,
      })
      toast.success("Pago Revertido", res.message || "El pago fue revertido y los comprobantes volvieron a estar pendientes.")
      setRevertRemissionModal(null)
      setRevertMotivo("")
      fetchRemissions()
      fetchAgreements()
      fetchData()
    } catch (e: any) {
      toast.error("Error al revertir pago", e.message || "No se pudo revertir el pago de la remisión")
    } finally {
      setRevertingRemission(false)
    }
  }

  const handleCancelRemission = async () => {
    if (!cancelRemissionModal) return
    setCancelingRemission(true)
    try {
      const res = await api.accountsReceivable.cancelCorporateRemission(cancelRemissionModal.id, {
        motivo: cancelMotivo.trim() || undefined,
      })
      toast.success("Remisión Anulada", res.message || "La remisión fue anulada y los comprobantes quedaron libres para corte.")
      setCancelRemissionModal(null)
      setCancelMotivo("")
      fetchRemissions()
      fetchAgreements()
      fetchData()
    } catch (e: any) {
      toast.error("Error al anular remisión", e.message || "No se pudo anular la remisión")
    } finally {
      setCancelingRemission(false)
    }
  }

  const handleOpenEditRemission = async (rem: any) => {
    setShowEditRemissionModal(rem)
    setEditPeriodo(rem.periodo_mes || "")
    setEditFechaCorte(rem.fecha_corte ? String(rem.fecha_corte).slice(0, 10) : "")
    setEditNotas(rem.notas || "")
    setEditRemLoading(true)
    setEditShowAddPending(false)
    setEditSearchQuery("")
    setExpandedEditFuncIds(new Set())
    try {
      const detail = await api.accountsReceivable.getCorporateRemissionDetail(rem.id)
      setEditRemDetail(detail)
      const docIds = new Set<string>()
      detail?.funcionarios?.forEach((f: any) => {
        f.documentos?.forEach((d: any) => {
          docIds.add(d.id)
        })
      })
      setEditSelectedDocIds(docIds)

      try {
        const pending = await api.accountsReceivable.corporateAgreementPendingDocs(rem.empresa_vinculada_nombre)
        const unassigned: any[] = []
        pending?.funcionarios?.forEach((f: any) => {
          f.documentos?.forEach((d: any) => {
            if (!docIds.has(d.id)) {
              unassigned.push({ ...d, funcionario_nombre: f.customer_name, funcionario_ci: f.ci_numero, customer_id: f.customer_id })
            }
          })
        })
        setEditAvailablePendingDocs(unassigned)
      } catch {
        setEditAvailablePendingDocs([])
      }
    } catch (e: any) {
      toast.error("Error", e.message || "No se pudo cargar el detalle del remito")
      setShowEditRemissionModal(null)
    } finally {
      setEditRemLoading(false)
    }
  }

  const handleSaveEditRemission = async () => {
    if (!showEditRemissionModal) return
    if (editSelectedDocIds.size === 0) {
      toast.warning("Comprobantes requeridos", "El remito debe contener al menos un comprobante. Si desea cancelarlo por completo, use la opción Anular.")
      return
    }
    setEditRemSaving(true)
    try {
      await api.accountsReceivable.updateCorporateRemission(showEditRemissionModal.id, {
        periodo_mes: editPeriodo,
        fecha_corte: editFechaCorte || undefined,
        notas: editNotas,
        accounts_receivable_ids: Array.from(editSelectedDocIds),
      })
      toast.success("Remito actualizado", `El remito ${showEditRemissionModal.numero_remision} se actualizó correctamente`)
      setShowEditRemissionModal(null)
      fetchRemissions()
      fetchAgreements()
      fetchData()
    } catch (e: any) {
      toast.error("Error al actualizar remito", e.message || "No se pudieron guardar los cambios")
    } finally {
      setEditRemSaving(false)
    }
  }


  const fetchData = async () => {
    setLoading(true)
    try {
      const estadoParam = filterStatus !== "todos" ? filterStatus : undefined
      const corteParam = fechaHasta && fechaHasta < getTodayAsuncion() ? fechaHasta : undefined
      const [docsData, countData, agingData, summaryData] = await Promise.all([
        api.accountsReceivable.list({
          estado: estadoParam,
          search: debouncedSearch.trim() || undefined,
          limit: PAGE_SIZE,
          offset: page * PAGE_SIZE,
          fecha_desde: fechaDesde || undefined,
          fecha_hasta: fechaHasta || undefined,
        }),
        api.accountsReceivable.count({ estado: estadoParam }),
        api.accountsReceivable.aging({ fecha_corte: corteParam }),
        api.accountsReceivable.summary({ fecha_corte: corteParam }),
      ])
      setDocs(docsData)
      setDocsTotal(countData.total)
      setAging(agingData)
      setSummary(summaryData)
    } catch {
      setDocs([])
      setDocsTotal(0)
      setAging(null)
      setSummary(null)
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }

  useEffect(() => { setPage(0) }, [filterStatus, debouncedSearch, fechaDesde, fechaHasta])
  useEffect(() => { fetchData() }, [filterStatus, page, debouncedSearch, fechaDesde, fechaHasta])
  useEffect(() => {
    api.expenses.categories.list().then(setExpenseCategories).catch(() => [])
    api.expenses.costCenters.list().then(setCostCenters).catch(() => [])
  }, [])

  const fetchInternalDocs = async () => {
    setInternalLoading(true)
    try {
      const data = await api.accountsReceivable.list({
        customer_id: SANTA_TERESA_CUSTOMER_ID,
        limit: 300,
      })
      setInternalDocs(data || [])
    } catch (err) {
      console.error("Error al cargar facturas de Santa Teresa:", err)
    } finally {
      setInternalLoading(false)
    }
  }

  useEffect(() => {
    fetchInternalDocs()
  }, [])

  useEffect(() => {
    if (tab === "consumo_interno") {
      fetchInternalDocs()
      api.supermer.requisitions.list({ limit: 50 }).then(res => {
        if (Array.isArray(res)) {
          setAvailableRequisitions(res.filter((r: any) => r.estado !== "COMPENSADA" && r.estado !== "ANULADA"))
        }
      }).catch(() => {})
    }
  }, [tab])

  const santaTeresaPendingCount = useMemo(() => {
    return internalDocs.filter(d => d.estado === "pendiente").length
  }, [internalDocs])

  const filteredInternalDocs = useMemo(() => {
    return internalDocs.filter(d => {
      if (internalFilterStatus === "pendiente" && d.estado !== "pendiente") return false
      if (internalFilterStatus === "pagado" && d.estado !== "pagado") return false
      if (internalSearch.trim()) {
        const s = internalSearch.toLowerCase().trim()
        const matchNum = d.numero_documento?.toLowerCase().includes(s)
        const matchFecha = d.fecha_emision?.toLowerCase().includes(s)
        if (!matchNum && !matchFecha) return false
      }
      return true
    })
  }, [internalDocs, internalFilterStatus, internalSearch])

  const internalPendingDocs = useMemo(() => {
    return internalDocs.filter(d => d.estado === "pendiente")
  }, [internalDocs])

  const selectedInternalDocs = useMemo(() => {
    return internalPendingDocs.filter(d => selectedInternalDocIds[d.id])
  }, [internalPendingDocs, selectedInternalDocIds])

  const totalSelectedInternalMonto = useMemo(() => {
    return selectedInternalDocs.reduce((acc, d) => acc + (d.saldo_pendiente || 0), 0)
  }, [selectedInternalDocs])

  const handleToggleAllInternal = () => {
    const allSelected = internalPendingDocs.length > 0 && internalPendingDocs.every(d => selectedInternalDocIds[d.id])
    const next: Record<string, boolean> = {}
    if (!allSelected) {
      internalPendingDocs.forEach(d => { next[d.id] = true })
    }
    setSelectedInternalDocIds(next)
  }

  const handleOpenCompensateSingle = (doc: AccountsReceivable) => {
    setCompensateTargetDocs([doc])
    setCompObservaciones(`Consumo Interno - Factura ${doc.numero_documento} (Grupo Santa Teresa)`)
    setCompFecha(getTodayAsuncion())
    if (!compCategoryId && expenseCategories.length > 0) {
      const matPrima = expenseCategories.find(c => c.nombre.toLowerCase().includes("materia prima") || c.nombre.toLowerCase().includes("producci"))
      setCompCategoryId(matPrima?.id || expenseCategories[0].id)
    }
    setShowCompensarModal(true)
  }

  const handleOpenCompensateBatch = () => {
    if (selectedInternalDocs.length === 0) {
      toast.warning("Selección vacía", "Seleccioná al menos una factura para compensar.")
      return
    }
    setCompensateTargetDocs(selectedInternalDocs)
    setCompObservaciones(`Consumo Interno - Lote de ${selectedInternalDocs.length} facturas (Grupo Santa Teresa)`)
    setCompFecha(getTodayAsuncion())
    if (!compCategoryId && expenseCategories.length > 0) {
      const matPrima = expenseCategories.find(c => c.nombre.toLowerCase().includes("materia prima") || c.nombre.toLowerCase().includes("producci"))
      setCompCategoryId(matPrima?.id || expenseCategories[0].id)
    }
    setShowCompensarModal(true)
  }

  const handleConfirmCompensacion = async (e: React.FormEvent) => {
    e.preventDefault()
    if (compensateTargetDocs.length === 0) return
    if (!compCategoryId) {
      toast.warning("Rubro requerido", "Seleccioná el Rubro / Categoría de Gasto para imputar el egreso.")
      return
    }
    setSubmittingCompensacion(true)
    try {
      const docIds = compensateTargetDocs.map(d => d.id)
      const totalMonto = compensateTargetDocs.reduce((acc, d) => acc + (d.saldo_pendiente || 0), 0)

      await api.accountsReceivable.applyGlobalPayment({
        customer_id: SANTA_TERESA_CUSTOMER_ID,
        monto_total: totalMonto,
        forma_pago: "compensacion_interna",
        fecha: compFecha,
        observaciones: compObservaciones || `Compensación Consumo Interno (${docIds.length} facturas)`,
        accounts_receivable_ids: docIds,
        monto_facturas_canceladas: totalMonto,
        category_id: compCategoryId,
        cost_center_id: compCostCenterId || undefined,
        production_area: compProductionArea || undefined,
        requisicion_id: compRequisicionId || undefined,
      })

      toast.success(
        "Compensación Registrada",
        `Se saldaron ${docIds.length} factura(s) por ${formatPYG(totalMonto)} y se imputó al módulo de Gastos.`
      )
      setShowCompensarModal(false)
      setSelectedInternalDocIds({})
      fetchInternalDocs()
      fetchData()
    } catch (err: any) {
      toast.error("Error al compensar", err?.response?.data?.detail || err.message)
    } finally {
      setSubmittingCompensacion(false)
    }
  }

  const fetchScoring = async () => {
    setScoresLoading(true)
    try {
      const data = await api.integratedFinance.listCustomerScores(COMPANY_ID)
      setScores(data)
    } catch {
      toast.error("Error", "No se pudieron cargar los scores de crédito")
    } finally {
      setScoresLoading(false)
    }
  }

  useEffect(() => {
    if (tab === "scoring" && scores.length === 0) fetchScoring()
  }, [tab])

  const fetchReceipts = async (searchOverride?: string, tipoOverride?: "todos" | "individual" | "convenio") => {
    setReceiptsLoading(true)
    try {
      const q = searchOverride !== undefined ? searchOverride : receiptsSearch
      const tipo = tipoOverride !== undefined ? tipoOverride : receiptsTipoCliente
      const data = await api.accountsReceivable.listPayments({
        search: q.trim() || undefined,
        tipo_cliente: tipo === "todos" ? undefined : tipo,
        fecha_desde: fechaDesde || undefined,
        fecha_hasta: fechaHasta || undefined,
        limit: 200,
      })
      setReceiptsList(Array.isArray(data) ? data : [])
    } catch (err: any) {
      toast.error("Error", err?.message || "No se pudieron cargar los recibos emitidos")
    } finally {
      setReceiptsLoading(false)
    }
  }

  useEffect(() => {
    if (tab === "recibos") {
      fetchReceipts()
    }
  }, [tab, receiptsTipoCliente, fechaDesde, fechaHasta])

  const fetchCreditBalances = async (estadoOverride?: string, searchOverride?: string) => {
    setCreditBalancesLoading(true)
    try {
      const est = estadoOverride !== undefined ? estadoOverride : creditBalancesEstado
      const q = searchOverride !== undefined ? searchOverride : creditBalancesSearch
      const data = await api.accountsReceivable.creditBalances({
        estado: est === "todos" ? undefined : est,
        search: q.trim() || undefined,
      })
      if (data) setCreditBalancesData(data)
    } catch (err: any) {
      toast.error("Error", err?.message || "No se pudieron cargar los saldos a favor")
    } finally {
      setCreditBalancesLoading(false)
    }
  }

  useEffect(() => {
    fetchCreditBalances()
  }, [])

  useEffect(() => {
    if (tab === "saldos_favor") {
      fetchCreditBalances()
    }
  }, [tab, creditBalancesEstado])

  const fetchCreditPolicy = async () => {
    try {
      const policy = await api.accountsReceivable.getCreditBlockingPolicy()
      if (policy) {
        setCreditPolicy(policy)
        setFormPolicyActivo(!!policy.bloqueo_mora_activo)
        setFormPolicyDias(Number(policy.dias_mora_limite) || 60)
      }
    } catch (err) {
      console.error("Error al cargar política de crédito:", err)
    }
  }

  useEffect(() => {
    fetchCreditPolicy()
  }, [])

  const handleSavePolicy = async () => {
    setSavingPolicy(true)
    try {
      const updated = await api.accountsReceivable.updateCreditBlockingPolicy({
        bloqueo_mora_activo: formPolicyActivo,
        dias_mora_limite: formPolicyDias > 0 ? formPolicyDias : 60,
      })
      setCreditPolicy(updated)
      toast.success(
        "Política Actualizada",
        formPolicyActivo
          ? `Bloqueo activo para atrasos superiores a ${updated.dias_mora_limite} días.`
          : "Bloqueo por mora desactivado. Se permite facturar con cupo disponible."
      )
      setShowPolicyModal(false)
      fetchData()
    } catch (err: any) {
      toast.error("Error", err?.message || "No se pudo actualizar la política de mora")
    } finally {
      setSavingPolicy(false)
    }
  }

  const openInvoice = async (doc: AccountsReceivable) => {
    setSelectedDoc(doc)
    setInvoiceSale(null)
    setInvoiceItems([])
    setDocPayments([])
    api.accountsReceivable.documentPayments(doc.id).then(setDocPayments).catch(() => setDocPayments([]))
    if (!doc.sale_id) return
    setInvoiceLoading(true)
    try {
      const [sale, items] = await Promise.all([
        api.sales.get(doc.sale_id),
        api.sales.items(doc.sale_id),
      ])
      setInvoiceSale(sale)
      setInvoiceItems(items)
    } catch {
      toast.error("Error", "No se pudo cargar el detalle de la factura")
    } finally {
      setInvoiceLoading(false)
    }
  }

  const openCustomer = async (customerId: string) => {
    if (expandedCustomer === customerId) {
      setExpandedCustomer(null)
      return
    }
    setExpandedCustomer(customerId)
    setCollectionActions([])
    setCreditAccount(null)
    setCustomerDocs([])
    api.integratedFinance.listCollectionActions(COMPANY_ID, customerId).then(setCollectionActions).catch(() => setCollectionActions([]))
    api.creditAccounts.getByCustomer(customerId).then(setCreditAccount).catch(() => setCreditAccount(null))
    api.accountsReceivable.list({ customer_id: customerId, limit: 500 }).then(setCustomerDocs).catch(() => setCustomerDocs([]))
  }

  const openPaymentModal = async (
    customerId: string,
    custInfo?: { razon_social: string; ruc?: string; empresa_vinculada?: string; es_agente_retencion?: boolean; regimen_retencion?: string; porcentaje_retencion_iva?: number },
    targetDoc?: { id: string; saldo_pendiente: number }
  ) => {
    setShowPaymentModal(customerId)
    setAplicaRetencion(false)
    setMontoRetencionManual("")
    setRetencionNumeroComprobante("")
    setRetencionFecha(getTodayAsuncion())
    setRetencionPorcentaje(30)
    setPayChequesList([])
    setPayMontoCheque(0)
    setUsarSaldoFavor(false)
    setUsarSaldoFavorMonto(0)
    setCustomerCreditBalance({ disponible: 0, retenido_por_cheque: 0, items: [] })
    api.accountsReceivable.customerCreditBalance(customerId)
      .then(res => setCustomerCreditBalance(res || { disponible: 0, retenido_por_cheque: 0, items: [] }))
      .catch(() => setCustomerCreditBalance({ disponible: 0, retenido_por_cheque: 0, items: [] }))

    if (custInfo) {
      const reg = custInfo.regimen_retencion || (custInfo.porcentaje_retencion_iva === 100 ? "maquila" : (custInfo.porcentaje_retencion_iva === 70 ? "agro_exportador" : "general"))
      setRetencionRegimen(reg)
      setPaymentCustomerInfo(custInfo)
      if (custInfo.porcentaje_retencion_iva) {
        setRetencionPorcentaje(Number(custInfo.porcentaje_retencion_iva))
      } else if (reg === "maquila") {
        setRetencionPorcentaje(100)
      } else if (reg === "agro_exportador") {
        setRetencionPorcentaje(70)
      } else if (reg === "agro_granos") {
        setRetencionPorcentaje(10)
      }
    } else {
      // Intentar obtener datos del cliente si no vinieron
      const foundDoc = docs.find(d => (d.customer_id === customerId || (d as any).customer?.id === customerId))
      if (foundDoc) {
        const cObj = (foundDoc as any).customer
        const reg = cObj?.regimen_retencion || (cObj?.porcentaje_retencion_iva === 100 ? "maquila" : (cObj?.porcentaje_retencion_iva === 70 ? "agro_exportador" : "general"))
        setRetencionRegimen(reg)
        setPaymentCustomerInfo({
          razon_social: foundDoc.customer_name || cObj?.razon_social || "Cliente",
          ruc: foundDoc.customer_ruc || cObj?.ruc,
          empresa_vinculada: cObj?.empresa_vinculada_nombre,
          es_agente_retencion: cObj?.es_agente_retencion,
          regimen_retencion: reg,
          porcentaje_retencion_iva: cObj?.porcentaje_retencion_iva,
        })
        if (cObj?.porcentaje_retencion_iva) {
          setRetencionPorcentaje(Number(cObj.porcentaje_retencion_iva))
        } else if (reg === "maquila") {
          setRetencionPorcentaje(100)
        } else if (reg === "agro_exportador") {
          setRetencionPorcentaje(70)
        }
      } else {
        setPaymentCustomerInfo(null)
      }
    }

    // Consultar datos completos del cliente para verificar si es Agente de Retención DNIT / Agro / Maquila
    api.customers.get(customerId).then(fullCust => {
      if (fullCust) {
        const esAgente = Boolean(fullCust.es_agente_retencion)
        const regimen = (fullCust as any).regimen_retencion || (fullCust.porcentaje_retencion_iva === 100 ? "maquila" : (fullCust.porcentaje_retencion_iva === 70 ? "agro_exportador" : "general"))
        setRetencionRegimen(regimen)
        const defaultPct = regimen === "maquila" ? 100 : (regimen === "agro_exportador" ? 70 : (regimen === "agro_granos" ? 10 : 30))
        const pctRet = fullCust.porcentaje_retencion_iva != null ? Number(fullCust.porcentaje_retencion_iva) : defaultPct

        setPaymentCustomerInfo({
          razon_social: fullCust.razon_social || fullCust.nombre || "Cliente",
          ruc: fullCust.ruc,
          empresa_vinculada: fullCust.empresa_vinculada_nombre || undefined,
          es_agente_retencion: esAgente,
          regimen_retencion: regimen,
          porcentaje_retencion_iva: pctRet,
        })
        if (pctRet) setRetencionPorcentaje(pctRet)
      }
    }).catch(() => {})

    if (targetDoc) {
      setAllocations({ [targetDoc.id]: String(targetDoc.saldo_pendiente) })
      setPayMontoGlobal(String(targetDoc.saldo_pendiente))
      setSelectedBatchDocs({ [targetDoc.id]: true })
    } else {
      setAllocations({})
      setPayMontoGlobal("")
      setSelectedBatchDocs({})
    }
    setPayReferencia("")
    setPayReferenciaTransferencia("")
    setPayFechaTransferencia(getTodayAsuncion())
    setPayObservaciones("")
    setPayDestinoFondos("boveda")
    if (bankAccounts.length > 0 && !payBankAccountId) {
      setPayBankAccountId(bankAccounts[0].id)
    }
    setPayChequeNumero("")
    setPayChequeBanco("")
    setPayChequeLibrador(custInfo?.razon_social || "")
    setPayChequeRuc(custInfo?.ruc || "")
    setPayChequeFechaEmision(getTodayAsuncion())
    setPayChequeFechaCobro(getTodayAsuncion())
    setPayCategoryId("")
    setPayCostCenterId("")
    setPayRequisicionId("")
    setPayProductionArea("")

    setPendingLoading(true)
    try {
      const fetchedDocs = await api.accountsReceivable.pendingForCustomer(customerId)
      setPendingDocs(fetchedDocs)
      const initBatch: Record<string, boolean> = {}
      fetchedDocs.forEach(d => {
        initBatch[d.id] = targetDoc ? d.id === targetDoc.id : true
      })
      setSelectedBatchDocs(initBatch)
    } catch {
      toast.error("Error", "No se pudieron cargar los documentos pendientes")
      setPendingDocs([])
    } finally {
      setPendingLoading(false)
    }
  }

  const openCompensacionModal = async (
    customerId: string,
    custInfo?: { razon_social: string; ruc?: string; empresa_vinculada?: string; es_agente_retencion?: boolean; regimen_retencion?: string; porcentaje_retencion_iva?: number },
    targetDoc?: { id: string; saldo_pendiente: number }
  ) => {
    await openPaymentModal(customerId, custInfo, targetDoc)
    setPayFormaPago("compensacion_interna")
    api.supermer.requisitions.list({ limit: 50 }).then(res => {
      if (Array.isArray(res)) {
        setAvailableRequisitions(res.filter((r: any) => r.estado !== "COMPENSADA" && r.estado !== "ANULADA"))
      }
    }).catch(() => {})
  }

  const montoTotalPago = Object.values(allocations).reduce((sum, v) => sum + (parseFloat(v) || 0), 0)

  // ⚖️ Reglas de Retención DNIT / SET (Ley 6380/19 - Dto 3107/19):
  // Umbral: 10 jornales mínimos diarios vigentes en Paraguay (aprox. Gs. 1.076.270)
  const UMBRAL_RETENCION_GS = 1076270
  const isAgenteRetentor = Boolean(paymentCustomerInfo?.es_agente_retencion)
  const superaUmbralRetencion = montoTotalPago >= UMBRAL_RETENCION_GS

  // ⚖️ Cálculo Exacto de IVA y Retención Fiscal (Ley 6380/19, Dto 3107/19, Ley 1064/97 Maquila)
  // Las facturas de supermercado contienen una mezcla de IVA 10%, IVA 5% (canasta básica) y Exentas.
  // La retención legal se calcula sobre el IVA real de cada alícuota, NO como porcentaje del total.
  const retencionDetalle = useMemo(() => {
    let totIva10 = 0
    let totIva5 = 0
    let totExenta = 0
    let tieneDesgloseReal = false

    pendingDocs.forEach(d => {
      const asignado = parseFloat(allocations[d.id]) || 0
      if (asignado <= 0) return

      const totalDoc = d.total_factura || d.monto_original || asignado
      const ratio = totalDoc > 0 ? Math.min(1, asignado / totalDoc) : 1

      if ((d.iva_10 != null && d.iva_10 > 0) || (d.iva_5 != null && d.iva_5 > 0) || (d.base_exenta != null && d.base_exenta > 0)) {
        tieneDesgloseReal = true
        totIva10 += Math.round((d.iva_10 || 0) * ratio)
        totIva5 += Math.round((d.iva_5 || 0) * ratio)
        totExenta += Math.round((d.base_exenta || 0) * ratio)
      } else {
        // Fallback para documentos sin desglose en BD
        totIva10 += Math.round(asignado / 11)
      }
    })

    const totIva = totIva10 + totIva5

    // Reglas según régimen impositivo:
    // 1. Agroexportador (Art. 37 Dto 3107/19): 70% del IVA al 10%, 30% del IVA al 5%
    // 2. Maquila (Ley 1064/97 y Ley 7547/25): 100% de todo el IVA generado (tanto 10% como 5%)
    // 3. Agro Granos (Art. 37 num 3): 10% del IVA
    // 4. Régimen General (Art. 44): 30% del IVA (o retencionPorcentaje configurable)
    let retIva10 = 0
    let retIva5 = 0

    if (retencionRegimen === "agro_exportador") {
      retIva10 = Math.round(totIva10 * 0.70)
      retIva5 = Math.round(totIva5 * 0.30)
    } else if (retencionRegimen === "maquila") {
      retIva10 = totIva10
      retIva5 = totIva5
    } else if (retencionRegimen === "agro_granos") {
      retIva10 = Math.round(totIva10 * 0.10)
      retIva5 = Math.round(totIva5 * 0.10)
    } else {
      const pct = (retencionPorcentaje != null ? retencionPorcentaje : 30) / 100
      retIva10 = Math.round(totIva10 * pct)
      retIva5 = Math.round(totIva5 * pct)
    }

    const retTotal = retIva10 + retIva5

    return {
      totIva10,
      totIva5,
      totExenta,
      totIva,
      retIva10,
      retIva5,
      retTotal,
      tieneDesgloseReal,
    }
  }, [pendingDocs, allocations, retencionRegimen, retencionPorcentaje])

  const montoRetencionSugerido = useMemo(() => {
    if (!aplicaRetencion || montoTotalPago <= 0) return 0
    return retencionDetalle.retTotal
  }, [aplicaRetencion, montoTotalPago, retencionDetalle])

  const montoRetencionFinal = useMemo(() => {
    if (!aplicaRetencion) return 0
    if (montoRetencionManual !== "") {
      const parsed = parseFloat(montoRetencionManual)
      return isNaN(parsed) ? 0 : parsed
    }
    return montoRetencionSugerido
  }, [aplicaRetencion, montoRetencionManual, montoRetencionSugerido])

  const montoEfectivoRecibido = Math.max(0, montoTotalPago - montoRetencionFinal)

  // Cotizaciones de Configuración (las mismas de las cajas)
  useEffect(() => {
    if (cotizacion.BRL > 0) setPayTasaBRL(cotizacion.BRL)
    if (cotizacion.USD > 0) setPayTasaUSD(cotizacion.USD)
  }, [cotizacion])

  // Suma total cargada en cobro combinado / multimedio para cliente individual
  const totalMixtoClienteCargado = useMemo(() => {
    const efectivo = (payMontoPYG || 0) + Math.round((payMontoBRL || 0) * payTasaBRL) + Math.round((payMontoUSD || 0) * payTasaUSD)
    const transf = payMontoTransferencia || 0
    const dep = payMontoDeposito || 0
    const deb = payMontoTarjetaDebito || 0
    const cred = payMontoTarjetaCredito || 0
    const qr = payMontoQR || 0
    const pix = payMontoPIX || 0
    const chqs = payChequesList.length > 0 ? payChequesList.reduce((acc, c) => acc + (c.monto || 0), 0) : (payMontoCheque || 0)
    const ret = aplicaRetencion ? montoRetencionFinal : 0
    return efectivo + transf + dep + deb + cred + qr + pix + chqs + ret
  }, [
    payMontoPYG, payMontoBRL, payMontoUSD, payTasaBRL, payTasaUSD,
    payMontoTransferencia, payMontoDeposito, payMontoTarjetaDebito, payMontoTarjetaCredito,
    payMontoQR, payMontoPIX, payMontoCheque, payChequesList, aplicaRetencion, montoRetencionFinal
  ])

  const montoExigibleCliente = aplicaRetencion ? montoEfectivoRecibido : montoTotalPago
  const diferenciaCierreCliente = montoExigibleCliente - totalMixtoClienteCargado

  // Auto-calces para cliente individual
  const calzarDiferenciaCliente = (tipo: "pyg" | "transferencia" | "cheque" | "deposito") => {
    if (diferenciaCierreCliente <= 0) return
    if (tipo === "pyg") {
      setPayMontoPYG(prev => (prev || 0) + diferenciaCierreCliente)
    } else if (tipo === "transferencia") {
      setPayMontoTransferencia(prev => (prev || 0) + diferenciaCierreCliente)
    } else if (tipo === "deposito") {
      setPayMontoDeposito(prev => (prev || 0) + diferenciaCierreCliente)
    } else if (tipo === "cheque") {
      if (payChequesList.length > 0) {
        const nuevoCheque: ChequeItem = {
          id: Math.random().toString(36).substring(2, 9),
          numero: "",
          banco: "BANCO CONTINENTAL",
          librador: paymentCustomerInfo?.razon_social || "",
          ruc: paymentCustomerInfo?.ruc || "",
          monto: diferenciaCierreCliente,
          fecha_emision: getTodayAsuncion(),
          fecha_cobro: getTodayAsuncion(),
          es_diferido: false,
        }
        setPayChequesList(prev => [...prev, nuevoCheque])
      } else {
        setPayMontoCheque(prev => (prev || 0) + diferenciaCierreCliente)
      }
    }
  }

  const agregarChequeCliente = () => {
    const defaultMonto = diferenciaCierreCliente > 0 ? diferenciaCierreCliente : 0
    const nuevo: ChequeItem = {
      id: Math.random().toString(36).substring(2, 9),
      numero: "",
      banco: "BANCO CONTINENTAL",
      librador: paymentCustomerInfo?.razon_social || "",
      ruc: paymentCustomerInfo?.ruc || "",
      monto: defaultMonto,
      fecha_emision: getTodayAsuncion(),
      fecha_cobro: getTodayAsuncion(),
      es_diferido: false,
    }
    if (payChequesList.length === 0 && payMontoCheque > 0) {
      const primero: ChequeItem = {
        id: Math.random().toString(36).substring(2, 9),
        numero: payChequeNumero || "",
        banco: payChequeBanco || "BANCO CONTINENTAL",
        librador: payChequeLibrador || paymentCustomerInfo?.razon_social || "",
        ruc: payChequeRuc || paymentCustomerInfo?.ruc || "",
        monto: payMontoCheque,
        fecha_emision: payChequeFechaEmision || getTodayAsuncion(),
        fecha_cobro: payChequeFechaCobro || getTodayAsuncion(),
        es_diferido: payChequeFechaCobro > getTodayAsuncion(),
      }
      setPayChequesList([primero, nuevo])
      setPayMontoCheque(0)
    } else {
      setPayChequesList(prev => [...prev, nuevo])
    }
  }

  const actualizarChequeCliente = (id: string, campo: keyof ChequeItem, valor: any) => {
    setPayChequesList(prev => prev.map(c => c.id === id ? { ...c, [campo]: valor } : c))
  }

  const eliminarChequeCliente = (id: string) => {
    setPayChequesList(prev => prev.filter(c => c.id !== id))
  }

  // Suma total cargada en cobro combinado / multimedio para remisión corporativa
  const totalMixtoRemisionCargado = useMemo(() => {
    const efectivo = (payRemForm.monto_pyg || 0) + Math.round((payRemForm.monto_brl || 0) * (payRemForm.tasa_brl || cotizacion.BRL)) + Math.round((payRemForm.monto_usd || 0) * (payRemForm.tasa_usd || cotizacion.USD))
    const transf = payRemForm.monto_transferencia || 0
    const dep = payRemForm.monto_deposito || 0
    const deb = payRemForm.monto_tarjeta_debito || 0
    const cred = payRemForm.monto_tarjeta_credito || 0
    const qr = payRemForm.monto_qr || 0
    const pix = payRemForm.monto_pix || 0
    const chqs = payRemChequesList.length > 0 ? payRemChequesList.reduce((acc, c) => acc + (c.monto || 0), 0) : (payRemForm.monto_cheque || 0)
    const ret = payRemForm.aplica_retencion ? (payRemForm.monto_retencion || 0) : 0
    return efectivo + transf + dep + deb + cred + qr + pix + chqs + ret
  }, [payRemForm, payRemChequesList])

  const saldoPendienteRemision = Number(showPayRemissionModal?.saldo_pendiente || 0)
  const diferenciaCierreRemision = saldoPendienteRemision - totalMixtoRemisionCargado

  const calzarDiferenciaRemision = (tipo: "transferencia" | "cheque" | "pyg" | "deposito") => {
    if (diferenciaCierreRemision <= 0) return
    if (tipo === "transferencia") {
      setPayRemForm(prev => ({ ...prev, monto_transferencia: (prev.monto_transferencia || 0) + diferenciaCierreRemision }))
    } else if (tipo === "pyg") {
      setPayRemForm(prev => ({ ...prev, monto_pyg: (prev.monto_pyg || 0) + diferenciaCierreRemision }))
    } else if (tipo === "deposito") {
      setPayRemForm(prev => ({ ...prev, monto_deposito: (prev.monto_deposito || 0) + diferenciaCierreRemision }))
    } else if (tipo === "cheque") {
      if (payRemChequesList.length > 0) {
        const nuevoCheque: ChequeItem = {
          id: Math.random().toString(36).substring(2, 9),
          numero: "",
          banco: "BANCO CONTINENTAL",
          librador: showPayRemissionModal?.empresa_vinculada_nombre || "",
          ruc: "",
          monto: diferenciaCierreRemision,
          fecha_emision: getTodayAsuncion(),
          fecha_cobro: getTodayAsuncion(),
          es_diferido: false,
        }
        setPayRemChequesList(prev => [...prev, nuevoCheque])
      } else {
        setPayRemForm(prev => ({ ...prev, monto_cheque: (prev.monto_cheque || 0) + diferenciaCierreRemision }))
      }
    }
  }

  const agregarChequeRemision = () => {
    const remanente = diferenciaCierreRemision > 0 ? diferenciaCierreRemision : 0
    const nuevo: ChequeItem = {
      id: Math.random().toString(36).substring(2, 9),
      numero: "",
      banco: "BANCO CONTINENTAL",
      librador: showPayRemissionModal?.empresa_vinculada_nombre || "",
      ruc: "",
      monto: remanente,
      fecha_emision: getTodayAsuncion(),
      fecha_cobro: getTodayAsuncion(),
      es_diferido: false,
    }
    if (payRemChequesList.length === 0 && (payRemForm.monto_cheque || 0) > 0) {
      const primero: ChequeItem = {
        id: Math.random().toString(36).substring(2, 9),
        numero: payRemForm.numero_cheque || "",
        banco: payRemForm.banco_cheque || "BANCO CONTINENTAL",
        librador: payRemForm.titular_cheque || showPayRemissionModal?.empresa_vinculada_nombre || "",
        ruc: "",
        monto: payRemForm.monto_cheque || 0,
        fecha_emision: payRemForm.fecha_cheque_emision || getTodayAsuncion(),
        fecha_cobro: payRemForm.fecha_cheque_cobro || getTodayAsuncion(),
        es_diferido: !!payRemForm.es_cheque_diferido,
      }
      setPayRemChequesList([primero, nuevo])
      setPayRemForm(prev => ({ ...prev, monto_cheque: 0 }))
    } else {
      setPayRemChequesList(prev => [...prev, nuevo])
    }
  }

  const actualizarChequeRemision = (id: string, campo: keyof ChequeItem, valor: any) => {
    setPayRemChequesList(prev => prev.map(c => c.id === id ? { ...c, [campo]: valor } : c))
  }

  const eliminarChequeRemision = (id: string) => {
    setPayRemChequesList(prev => prev.filter(c => c.id !== id))
  }

  // Cálculo del monto total físico entregado en Guaraníes (convertido de multimonedas)
  const montoFisicoEntregadoGs = useMemo(() => {
    if (payFormaPago === "mixto") {
      return totalMixtoClienteCargado > 0 ? totalMixtoClienteCargado : montoTotalPago
    }
    if (payFormaPago === "cheque") {
      if (payChequesList.length > 0) {
        const sumChq = payChequesList.reduce((acc, c) => acc + (c.monto || 0), 0)
        return sumChq > 0 ? sumChq : montoTotalPago
      }
      return payMontoCheque > 0 ? payMontoCheque : montoTotalPago
    }
    if (payFormaPago !== "efectivo") {
      return montoTotalPago
    }
    const totalCalc = (payMontoPYG || 0) + Math.round((payMontoBRL || 0) * payTasaBRL) + Math.round((payMontoUSD || 0) * payTasaUSD)
    if (totalCalc === 0 && montoTotalPago > 0) {
      return montoTotalPago
    }
    return totalCalc
  }, [payFormaPago, totalMixtoClienteCargado, payChequesList, payMontoCheque, payMontoPYG, payMontoBRL, payMontoUSD, payTasaBRL, payTasaUSD, montoTotalPago])

  // Desbalanceo automático: si entregado < facturas -> descuento, si entregado > facturas -> gastos admin
  const diferenciaCompensacion = montoFisicoEntregadoGs - montoTotalPago
  const tipoDiferenciaCompensacion = diferenciaCompensacion < 0 ? "descuento" : (diferenciaCompensacion > 0 ? "gastos_administrativos" : "exacto")
  const montoDiferenciaCompensacion = Math.abs(diferenciaCompensacion)

  // Asumir automáticamente retención si el cliente es Agente Retentor y supera el umbral legal
  useEffect(() => {
    if (showPaymentModal && isAgenteRetentor && superaUmbralRetencion) {
      setAplicaRetencion(true)
    }
    if (showPaymentModal) {
      setPayMontoPYG(0)
      setPayMontoBRL(0)
      setPayMontoUSD(0)
      setPayMontoTransferencia(0)
      setPayMontoCheque(0)
      setPayMontoDeposito(0)
      setPayReferenciaDeposito("")
      setPayMontoTarjetaDebito(0)
      setPayVoucherTarjetaDebito("")
      setPayMontoTarjetaCredito(0)
      setPayVoucherTarjetaCredito("")
      setPayMontoQR(0)
      setPayReferenciaQR("")
      setPayMontoPIX(0)
      setPayReferenciaPIX("")
      setPayChequesList([])
    }
  }, [showPaymentModal, isAgenteRetentor, superaUmbralRetencion])

  const handleDistribuirFifo = (montoInput?: number) => {
    const total = montoInput !== undefined ? montoInput : parseFloat(payMontoGlobal) || 0
    if (total <= 0) {
      setPayMontoGlobalError("Ingresá el monto que abonó el cliente para distribuirlo en cascada.")
      return
    }
    setPayMontoGlobalError(null)
    let restante = total
    const nuevas: Record<string, string> = {}
    const docsFiltrados = pendingDocs.filter(d => selectedBatchDocs[d.id] !== false)

    for (const d of docsFiltrados) {
      if (restante <= 0) break
      const saldo = d.saldo_pendiente || 0
      const aplicar = Math.min(restante, saldo)
      if (aplicar > 0) {
        nuevas[d.id] = String(aplicar)
        restante -= aplicar
      }
    }
    setAllocations(nuevas)
    setPayMontoGlobal(String(total))
    if (payFormaPago === "efectivo" && payMontoBRL === 0 && payMontoUSD === 0) {
      setPayMontoPYG(total)
    }
  }

  const handleToggleDocBatch = (id: string) => {
    const nextState = { ...selectedBatchDocs, [id]: !selectedBatchDocs[id] }
    setSelectedBatchDocs(nextState)
    if (payMontoGlobal && parseFloat(payMontoGlobal) > 0) {
      let restante = parseFloat(payMontoGlobal)
      const nuevas: Record<string, string> = {}
      const docsFiltrados = pendingDocs.filter(d => nextState[d.id] !== false)
      for (const d of docsFiltrados) {
        if (restante <= 0) break
        const aplicar = Math.min(restante, d.saldo_pendiente || 0)
        if (aplicar > 0) {
          nuevas[d.id] = String(aplicar)
          restante -= aplicar
        }
      }
      setAllocations(nuevas)
    }
  }

  const handleSubmitPayment = async () => {
    if (!showPaymentModal) return
    if ((payMontoBRL > 0 && !(payTasaBRL > 1)) || (payMontoUSD > 0 && !(payTasaUSD > 1))) {
      toast.error("Falta la cotización", "Cargala en Configuración o escribila en la casilla antes de continuar.")
      return
    }
    if (montoTotalPago <= 0) {
      toast.warning("Monto no asignado", "Ingresá un monto a cobrar en la cascada FIFO o asigná saldo a las facturas.")
      return
    }
    const allocs = Object.entries(allocations).filter(([, v]) => parseFloat(v) > 0).map(([id, v]) => ({ accounts_receivable_id: id, monto: parseFloat(v) }))
    if (allocs.length === 0) {
      toast.warning("Monto no asignado", "Asigná o distribuí un monto a al menos una factura")
      return
    }
    if (payFormaPago === "compensacion_interna" && !payCategoryId) {
      toast.warning("Rubro requerido", "Seleccioná el Rubro de Gasto para imputar el consumo interno.")
      return
    }
    setSubmittingPayment(true)
    try {
      const selectedDocIds = Object.keys(allocations).filter(id => (parseFloat(allocations[id]) || 0) > 0)
      const isEfectivo = payFormaPago === "efectivo" || payFormaPago === "mixto"
      const montoBrutoBase = montoFisicoEntregadoGs > 0 ? montoFisicoEntregadoGs : montoTotalPago
      const montoNetoSimple = aplicaRetencion ? Math.max(0, montoBrutoBase - montoRetencionFinal) : montoBrutoBase
      const res = await api.accountsReceivable.applyGlobalPayment({
        customer_id: showPaymentModal,
        monto_total: montoBrutoBase,
        forma_pago: payFormaPago,
        referencia: payReferencia || undefined,
        fecha: payFecha,
        observaciones: payObservaciones || undefined,
        accounts_receivable_ids: selectedDocIds.length > 0 ? selectedDocIds : undefined,
        bank_account_id: (payFormaPago === "transferencia" || payFormaPago === "deposito_bancario" || payFormaPago === "pix" || payFormaPago === "qr" || payFormaPago === "mixto") ? (payBankAccountId || undefined) : undefined,
        destino_fondos: isEfectivo ? payDestinoFondos : undefined,
        monto_pyg: isEfectivo ? (payFormaPago === "efectivo" && payMontoBRL === 0 && payMontoUSD === 0 ? montoNetoSimple : (payMontoPYG || 0)) : 0,
        monto_brl: isEfectivo ? (payMontoBRL || 0) : 0,
        monto_usd: isEfectivo ? (payMontoUSD || 0) : 0,
        monto_transferencia: payFormaPago === "mixto" ? payMontoTransferencia : (payFormaPago === "transferencia" ? montoNetoSimple : 0),
        fecha_transferencia: (payFormaPago === "transferencia" || payFormaPago === "deposito_bancario" || payFormaPago === "pix" || payFormaPago === "qr" || payFormaPago === "mixto") ? (payFechaTransferencia || payFecha) : undefined,
        referencia_transferencia: payReferenciaTransferencia || undefined,
        monto_deposito: payFormaPago === "mixto" ? payMontoDeposito : (payFormaPago === "deposito_bancario" ? montoNetoSimple : 0),
        referencia_deposito: payReferenciaDeposito || undefined,
        monto_tarjeta_debito: payFormaPago === "mixto" ? payMontoTarjetaDebito : (payFormaPago === "tarjeta_debito" ? montoNetoSimple : 0),
        voucher_tarjeta_debito: payVoucherTarjetaDebito || undefined,
        monto_tarjeta_credito: payFormaPago === "mixto" ? payMontoTarjetaCredito : (payFormaPago === "tarjeta_credito" ? montoNetoSimple : 0),
        voucher_tarjeta_credito: payVoucherTarjetaCredito || undefined,
        monto_qr: payFormaPago === "mixto" ? payMontoQR : (payFormaPago === "qr" ? montoNetoSimple : 0),
        referencia_qr: payReferenciaQR || undefined,
        monto_pix: payFormaPago === "mixto" ? payMontoPIX : (payFormaPago === "pix" ? montoNetoSimple : 0),
        referencia_pix: payReferenciaPIX || undefined,
        monto_cheque: payFormaPago === "mixto"
          ? (payChequesList.length > 0 ? payChequesList.reduce((acc, c) => acc + (c.monto || 0), 0) : payMontoCheque)
          : (payFormaPago === "cheque"
            ? (payChequesList.length > 0 ? payChequesList.reduce((acc, c) => acc + (c.monto || 0), 0) : montoBrutoBase)
            : 0),
        cheques: ((payFormaPago === "mixto" || payFormaPago === "cheque") && payChequesList.length > 0) ? payChequesList.map(c => ({
          numero: c.numero,
          banco: c.banco,
          librador: c.librador,
          ruc: c.ruc,
          monto: c.monto,
          fecha_emision: c.fecha_emision,
          fecha_cobro: c.fecha_cobro,
          diferido: c.es_diferido,
        })) : undefined,
        retener_excedente_cheque: true,
        usar_saldo_favor_monto: usarSaldoFavor ? usarSaldoFavorMonto : 0,
        tasa_brl: payTasaBRL,
        tasa_usd: payTasaUSD,
        monto_facturas_canceladas: montoTotalPago,
        diferencia_monto: montoDiferenciaCompensacion,
        tipo_diferencia: tipoDiferenciaCompensacion,
        category_id: payFormaPago === "compensacion_interna" ? payCategoryId : undefined,
        cost_center_id: payFormaPago === "compensacion_interna" && payCostCenterId ? payCostCenterId : undefined,
        requisicion_id: payFormaPago === "compensacion_interna" && payRequisicionId ? payRequisicionId : undefined,
        production_area: payFormaPago === "compensacion_interna" && payProductionArea ? payProductionArea : undefined,
        cheque_numero: (payFormaPago === "cheque" || payFormaPago === "mixto") ? (payChequeNumero || undefined) : undefined,
        cheque_banco: (payFormaPago === "cheque" || payFormaPago === "mixto") ? (payChequeBanco || undefined) : undefined,
        cheque_librador: (payFormaPago === "cheque" || payFormaPago === "mixto") ? (payChequeLibrador || undefined) : undefined,
        cheque_ruc: (payFormaPago === "cheque" || payFormaPago === "mixto") ? (payChequeRuc || undefined) : undefined,
        cheque_fecha_emision: (payFormaPago === "cheque" || payFormaPago === "mixto") ? payChequeFechaEmision : undefined,
        cheque_fecha_cobro: (payFormaPago === "cheque" || payFormaPago === "mixto") ? payChequeFechaCobro : undefined,
        aplica_retencion: aplicaRetencion,
        monto_retencion: aplicaRetencion ? montoRetencionFinal : 0,
        retencion_numero_comprobante: (aplicaRetencion && retencionNumeroComprobante.trim()) ? retencionNumeroComprobante.trim() : undefined,
        retencion_fecha: aplicaRetencion ? retencionFecha : undefined,
        retencion_porcentaje: aplicaRetencion ? retencionPorcentaje : undefined,
        monto_efectivo_recibido: aplicaRetencion ? Math.max(0, (montoFisicoEntregadoGs > 0 ? montoFisicoEntregadoGs : montoTotalPago) - montoRetencionFinal) : (montoFisicoEntregadoGs > 0 ? montoFisicoEntregadoGs : montoTotalPago),
      })

      const msgExito = payFormaPago === "compensacion_interna"
        ? `Compensación de Consumo Interno de ${formatPYG(montoTotalPago)} registrada. Se imputó al módulo de Gastos y se saldaron ${selectedDocIds.length} facturas.`
        : (res?.saldo_a_favor_generado && res.saldo_a_favor_generado > 0
          ? `Cobro registrado (#${res.numero_recibo}). Excedente de ${formatPYG(res.saldo_a_favor_generado)} guardado como Saldo a Favor RETENIDO hasta efectivizar los cheques.`
          : (aplicaRetencion && montoRetencionFinal > 0
            ? `Cobro de ${formatPYG(montoTotalPago)} registrado con éxito (Retención Tesakã: ${formatPYG(montoRetencionFinal)} · Neto percibido: ${formatPYG(montoEfectivoRecibido)})`
            : `${formatPYG(montoTotalPago)} imputado en cascada FIFO`))

      toast.success("Pago registrado con éxito", msgExito)
      setShowPaymentModal(null)
      fetchData()
      if (expandedCustomer) openCustomer(expandedCustomer)

      setCompletedReceipt({
        id: res.payment_id || res.id,
        numero_recibo: res.numero_recibo || `REC-${getTodayAsuncion().replace(/-/g, "")}-0001`,
        monto_total: montoTotalPago,
        documentos_afectados: res.documentos_afectados || allocs.length,
      })
    } catch (e: any) {
      toast.error("Error", e.message || "No se pudo registrar el pago")
    } finally {
      setSubmittingPayment(false)
    }
  }

  const handleCreateCollectionAction = async () => {
    if (!expandedCustomer) return
    try {
      await api.integratedFinance.createCollectionAction({
        company_id: COMPANY_ID, customer_id: expandedCustomer,
        receivable_id: selectedDoc?.id,
        tipo: collectionForm.tipo, resultado: collectionForm.resultado || undefined,
        notas: collectionForm.notas || undefined, contacto: collectionForm.contacto || undefined,
        proximo_contacto: collectionForm.proximo_contacto || undefined,
        compromiso_pago: collectionForm.compromiso_pago || undefined,
        monto_comprometido: collectionForm.monto_comprometido ? Number(collectionForm.monto_comprometido) : undefined,
      })
      toast.success("Gestión registrada")
      setShowCollectionForm(false)
      setCollectionForm({ tipo: "llamada", resultado: "", notas: "", contacto: "", proximo_contacto: "", compromiso_pago: "", monto_comprometido: "" })
      openCustomer(expandedCustomer)
    } catch (e: any) {
      toast.error("Error", e.message || "No se pudo registrar la gestión")
    }
  }

  const handleRecalculateScoring = async () => {
    try {
      await api.integratedFinance.recalculateAllScores(COMPANY_ID)
      toast.success("Scoring actualizado", "Los puntajes de todos los clientes han sido recalculados")
      fetchScoring()
    } catch (e: any) {
      toast.error("Error", e.message || "No se pudo recalcular el scoring")
    }
  }

  const reportParams = { fecha_desde: reportFechaDesde, fecha_hasta: reportFechaHasta }
  const agingReportParams = {
    ...reportParams,
    ...(reportCustomerId ? { customer_id: reportCustomerId } : {}),
    ...(reportEmpresaVinculada.trim() ? { empresa_vinculada: reportEmpresaVinculada.trim() } : {}),
  }
  const handleDownloadAgingExcel = () => api.accountsReceivable.downloadAgingExcel(agingReportParams).catch((e: any) => toast.error("Error", e.message))
  const handleDownloadAgingPdf = () => api.accountsReceivable.downloadAgingPdf(agingReportParams).catch((e: any) => toast.error("Error", e.message))
  const handleDownloadDeudaDetalladaPdf = () =>
    api.accountsReceivable.downloadDeudaDetalladaPdf({
      customer_id: reportCustomerId || undefined,
      empresa_vinculada: reportEmpresaVinculada.trim() || undefined,
      solo_con_saldo: true,
      fecha_corte: fechaHasta && fechaHasta < getTodayAsuncion() ? fechaHasta : undefined,
    }).catch((e: any) => toast.error("Error", e.message))

  const resetReportFilters = () => {
    setReportCustomerId("")
    setReportCustomerName("")
    setReportEmpresaVinculada("")
    setCustomerSearchInput("")
    setCustomerSearchResults([])
    setEmpresaSearchInput("")
    setEmpresaSearchResults([])
  }
  const handleDownloadCobranzasExcel = () => api.accountsReceivable.downloadCobranzasExcel(reportParams).catch((e: any) => toast.error("Error", e.message))
  const handleDownloadCobranzasPdf = () => api.accountsReceivable.downloadCobranzasPdf(reportParams).catch((e: any) => toast.error("Error", e.message))

  const filteredDocs = docs.filter(d => {
    const hasConvenio = Boolean(d.empresa_vinculada_nombre || (d as any).customer?.empresa_vinculada_nombre)
    if (filterTipoCliente === "individual" && hasConvenio) return false
    if (filterTipoCliente === "convenio" && !hasConvenio) return false
    if (!search) return true
    const q = search.toLowerCase().trim()
    const qClean = q.replace(/\D/g, "")
    const rucClean = (d.customer_ruc || "").replace(/\D/g, "")
    return (
      d.numero_documento?.toLowerCase().includes(q) ||
      d.customer_name?.toLowerCase().includes(q) ||
      d.customer_ruc?.toLowerCase().includes(q) ||
      (qClean.length > 0 && rucClean.includes(qClean))
    )
  }).sort((a, b) => {
    const dateA = new Date(a.fecha_emision || a.created_at || 0).getTime()
    const dateB = new Date(b.fecha_emision || b.created_at || 0).getTime()
    return dateB - dateA
  })

  const getScoreBadge = (score: number) => {
    if (score >= 80) return { label: "Excelente", class: "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300 border-emerald-200" }
    if (score >= 60) return { label: "Bueno", class: "bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300 border-blue-200" }
    if (score >= 40) return { label: "Regular", class: "bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300 border-amber-200" }
    return { label: "Riesgoso", class: "bg-red-50 text-red-700 dark:bg-red-900/30 dark:text-red-300 border-red-200" }
  }

  return (
    <div className="space-y-6 min-w-0 animate-fade-in-up pb-16">
      {/* 🌟 LUXURY COMMAND DECK HEADER */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950/90 text-white p-7 border border-indigo-500/20 shadow-2xl shadow-indigo-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-indigo-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-1/3 -mb-20 w-60 h-60 bg-emerald-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-indigo-600 to-blue-600 border border-indigo-400/30 text-white flex items-center justify-center shadow-lg shadow-indigo-500/25">
                  <ReceiptText className="w-7 h-7" />
                </div>
                <span className="absolute -bottom-1 -right-1 flex h-4 w-4">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-indigo-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-4 w-4 bg-indigo-500 border-2 border-slate-950"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="text-[10px] font-extrabold tracking-widest text-indigo-400 uppercase bg-indigo-500/10 px-2.5 py-0.5 rounded-md border border-indigo-500/20">
                    FINANZAS & TESORERÍA · CUENTAS POR COBRAR (AR) & AGING
                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-blue-500/20 text-blue-300 border border-blue-500/30">
                    <span className="w-1.5 h-1.5 rounded-full bg-indigo-400 animate-pulse" />
                    {summary?.pendientes || 0} Facturas por Cobrar
                  </span>
                </div>
                <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                  Cuentas por Cobrar & Matriz Aging
                </h1>
                <p className="text-xs text-slate-400 font-medium mt-0.5">
                  Líneas de crédito a clientes, scoring crediticio por morosidad, seguimiento de vencimientos y planillas de cobranza
                </p>
              </div>
            </div>

            {/* Micro pills de estado */}
            <div className="flex items-center gap-2.5 pt-1 text-[11px] text-slate-300 flex-wrap">
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono">
                🏢 Extra Supermercado (Central)
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-amber-300">
                💰 {formatPYG(summary?.total_pendiente || 0)} saldo pendiente
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-indigo-300">
                ⏱️ DSO: {summary?.dso != null ? `${summary.dso.toFixed(0)} días` : "—"}
              </span>
              <span
                onClick={() => {
                  setFormPolicyActivo(creditPolicy.bloqueo_mora_activo)
                  setFormPolicyDias(creditPolicy.dias_mora_limite)
                  setShowPolicyModal(true)
                }}
                className={`cursor-pointer px-2.5 py-1 rounded-lg border font-mono transition flex items-center gap-1.5 active:scale-95 ${
                  creditPolicy.bloqueo_mora_activo
                    ? "bg-amber-950/40 text-amber-300 border-amber-700/60 hover:bg-amber-900/50"
                    : "bg-emerald-950/40 text-emerald-300 border-emerald-700/60 hover:bg-emerald-900/50"
                }`}
                title="Configuración de restricción por mora (Clic para editar)"
              >
                <ShieldAlert className="w-3 h-3" />
                <span>Bloqueo Mora: {creditPolicy.bloqueo_mora_activo ? `Activo (> ${creditPolicy.dias_mora_limite}d)` : "Desactivado"}</span>
              </span>
            </div>
          </div>

          <div className="flex items-center gap-3 self-start lg:self-auto flex-wrap">
            <button
              onClick={() => {
                setQuickCustomerSearch("")
                setShowQuickCobroModal(true)
                if (!aging && !loading) {
                  fetchData()
                }
              }}
              className="px-4 py-2.5 rounded-xl bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white font-extrabold text-xs transition flex items-center gap-2 shadow-lg shadow-emerald-950/40 border border-emerald-400/30 ring-2 ring-emerald-500/20 active:scale-95"
              title="Registrar cobro directo de cliente con imputación bimonetaria / tesorería"
            >
              <Wallet className="w-4 h-4 text-emerald-100" />
              <span>Registrar Cobro</span>
            </button>
            <button
              onClick={() => { setRefreshing(true); fetchData(); if (tab === "scoring") fetchScoring(); }}
              disabled={refreshing}
              className="p-2.5 rounded-xl bg-slate-800/80 hover:bg-slate-750 text-slate-300 hover:text-white border border-slate-700/80 backdrop-blur-md transition shadow-sm"
              title="Actualizar datos en vivo"
            >
              <RefreshCw className={`w-4 h-4 ${refreshing ? "animate-spin text-indigo-400" : ""}`} />
            </button>
            <button
              onClick={() => {
                setFormPolicyActivo(creditPolicy.bloqueo_mora_activo)
                setFormPolicyDias(creditPolicy.dias_mora_limite)
                setShowPolicyModal(true)
              }}
              className="px-3.5 py-2.5 rounded-xl bg-slate-800/80 hover:bg-slate-750 text-slate-300 hover:text-white border border-slate-700/80 backdrop-blur-md text-xs font-bold transition flex items-center gap-2 shadow-sm"
              title="Configurar política de restricción y bloqueo de facturación por mora en Extra Club"
            >
              <ShieldAlert className={`w-4 h-4 ${creditPolicy.bloqueo_mora_activo ? "text-amber-400" : "text-emerald-400"}`} />
              <span>Restricción de Mora</span>
              <span className={`text-[10px] px-1.5 py-0.5 rounded-md font-extrabold ${
                creditPolicy.bloqueo_mora_activo ? "bg-amber-500/20 text-amber-300 border border-amber-500/30" : "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30"
              }`}>
                {creditPolicy.bloqueo_mora_activo ? `${creditPolicy.dias_mora_limite}d` : "Inactiva"}
              </span>
            </button>
            <button
              onClick={() => setTab("reportes")}
              className="px-3.5 py-2.5 rounded-xl bg-indigo-500/20 hover:bg-indigo-500/30 text-indigo-300 hover:text-white border border-indigo-500/30 text-xs font-bold transition flex items-center gap-2 shadow-sm"
              title="Acceder al Centro de Reportes Ejecutivos"
            >
              <Layers className="w-4 h-4 text-indigo-400" />
              <span>Centro de Reportes</span>
            </button>
            <button
              onClick={handleDownloadDeudaDetalladaPdf}
              className="px-3.5 py-2.5 rounded-xl bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-300 hover:text-white border border-emerald-500/30 text-xs font-bold transition flex items-center gap-2 shadow-sm"
              title="Descargar PDF con estética Arqueo y desglose detallado de facturas"
            >
              <FileText className="w-4 h-4 text-emerald-400" />
              <span>Deuda Detallada (PDF)</span>
            </button>
          </div>
        </div>


        {/* 📊 BARRA DE KPIS EJECUTIVOS */}
        <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-3 mt-6 pt-6 border-t border-slate-800/80">
          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Total Pendiente</span>
              <DollarSign className="w-4 h-4 text-amber-400" />
            </div>
            <p className="text-xl font-black font-mono tracking-tight text-amber-400">
              {formatPYG(summary?.total_pendiente || 0)}
            </p>
            <p className="text-[11px] text-slate-400">{summary?.pendientes || 0} docs (Directo + Remit.)</p>
          </div>

          <button
            type="button"
            onClick={() => { setFilterStatus("pendiente"); setTab("documentos") }}
            className="text-left w-full space-y-1 bg-slate-900/60 hover:bg-slate-900/95 p-3.5 rounded-2xl border border-slate-800/80 hover:border-emerald-500/60 transition cursor-pointer group"
            title="Ver documentos pendientes NO remitidos a empresa"
          >
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 group-hover:text-emerald-300 uppercase tracking-wider transition">No Remitido</span>
              <ReceiptText className="w-4 h-4 text-emerald-400" />
            </div>
            <p className="text-xl font-black font-mono tracking-tight text-emerald-400">
              {formatPYG(summary?.monto_pendiente_directo || 0)}
            </p>
            <p className="text-[11px] text-slate-400">{summary?.pendientes_directos || 0} docs cobro directo</p>
          </button>

          <button
            type="button"
            onClick={() => setTab("empresas_vinculadas")}
            className="text-left w-full space-y-1 bg-slate-900/60 hover:bg-slate-900/95 p-3.5 rounded-2xl border border-slate-800/80 hover:border-indigo-500/60 transition cursor-pointer group"
            title="Ver lotes remitidos a empresas vinculadas"
          >
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 group-hover:text-indigo-300 uppercase tracking-wider transition">Remitido a Empresa</span>
              <Building2 className="w-4 h-4 text-indigo-400" />
            </div>
            <p className="text-xl font-black font-mono tracking-tight text-indigo-300">
              {formatPYG(summary?.monto_remitido_empresa || 0)}
            </p>
            <p className="text-[11px] text-slate-400">{summary?.remitidos_empresa || 0} docs en lotes</p>
          </button>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Monto Vencido</span>
              <AlertTriangle className="w-4 h-4 text-rose-400" />
            </div>
            <p className="text-xl font-black font-mono tracking-tight text-rose-400">
              {formatPYG(summary?.monto_vencido || 0)}
            </p>
            <p className="text-[11px] text-rose-400 font-bold">{summary?.vencidos || 0} docs en mora activa</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">DSO Promedio</span>
              <TrendingUp className="w-4 h-4 text-purple-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-purple-300">
              {summary?.dso != null ? `${summary.dso.toFixed(0)}d` : "—"}
            </p>
            <p className="text-[11px] text-slate-400">Días venta pendientes</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Doc. Totales</span>
              <FileText className="w-4 h-4 text-blue-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-blue-300">
              {docsTotal.toLocaleString("es-PY")}
            </p>
            <p className="text-[11px] text-slate-400">{summary?.pagados || 0} cancelados</p>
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
                const today = getTodayAsuncion()
                setFechaDesde("")
                setFechaHasta(today)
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
              Snapshot histórico al {formatDate(fechaHasta)}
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
          { key: "documentos", label: "Documentos por Cobrar", icon: ReceiptText, count: docsTotal },
          { key: "aging", label: "Matriz de Aging (Antigüedad)", icon: BarChart2, count: aging?.por_clientes?.length },
          { key: "recibos", label: "Recibos Emitidos", icon: Printer, count: receiptsList.length || undefined },
          { key: "saldos_favor", label: "Saldos a Favor", icon: Wallet, count: creditBalancesData.clientes_con_saldo || undefined },
          { key: "scoring", label: "Scoring Crediticio & Riesgo", icon: ShieldCheck, count: scores.length },
          { key: "empresas_vinculadas", label: "Convenios & Nóminas", icon: Building2, count: agreements?.length },
          { key: "consumo_interno", label: "Consumo Interno (Grupo Santa Teresa)", icon: Building, count: santaTeresaPendingCount },
          { key: "reportes", label: "Centro de Reportes", icon: Layers },
        ].map((t) => {
          const Icon = t.icon
          const active = tab === t.key
          return (
            <button
              key={t.key}
              onClick={() => setTab(t.key as TabType)}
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
      </div>

      {loading ? (
        <div className="flex justify-center py-20"><Loader2 className="w-8 h-8 animate-spin text-primary" /></div>
      ) : (
        <>
          {/* TAB 1: DOCUMENTOS POR COBRAR */}
          {tab === "documentos" && (
            <div className="space-y-5">
              {/* Barra de Filtros */}
              <div className="card p-4 space-y-3">
                <div className="flex flex-wrap items-center gap-3">
                  <div className="w-48">
                    <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Estado</label>
                    <select className="input-field w-full text-xs" value={filterStatus} onChange={e => setFilterStatus(e.target.value)}>
                      <option value="todos">Todos los estados</option>
                      <option value="pendiente">Solo Pendientes</option>
                      <option value="pagado">Solo Pagados</option>
                    </select>
                  </div>

                  <div className="w-56">
                    <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Tipo de Cliente</label>
                    <select className="input-field w-full text-xs" value={filterTipoCliente} onChange={e => setFilterTipoCliente(e.target.value as any)}>
                      <option value="todos">Todos los clientes</option>
                      <option value="individual">Sin Convenio (Individuales)</option>
                      <option value="convenio">Con Convenio / Empresa</option>
                    </select>
                  </div>

                  <div className="flex-1 min-w-[240px]">
                    <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Buscar</label>
                    <div className="relative">
                      <Search className="w-4 h-4 text-gray-400 absolute left-3 top-2.5" />
                      <input
                        type="text"
                        placeholder="N° factura, cliente, RUC..."
                        className="input-field pl-9 w-full text-xs"
                        value={search}
                        onChange={e => setSearch(e.target.value)}
                      />
                    </div>
                  </div>
                </div>
              </div>

              {/* Tabla de Documentos */}
              <div className="card p-0 overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-left">
                    <thead>
                      <tr className="bg-gray-50 dark:bg-slate-800/80 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-100 dark:border-gray-700">
                        <th className="p-3.5">Documento</th>
                        <th className="p-3.5">Cliente</th>
                        <th className="p-3.5">Emisión</th>
                        <th className="p-3.5">Vencimiento</th>
                        <th className="p-3.5">Monto Original</th>
                        <th className="p-3.5">Saldo Pendiente</th>
                        <th className="p-3.5">Mora</th>
                        <th className="p-3.5">Estado</th>
                        <th className="p-3.5 text-right">Acciones</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100 dark:divide-gray-700 text-sm">
                      {filteredDocs.map(d => {
                        const isMora = (d.dias_mora || 0) > 0 && d.estado === "pendiente"
                        return (
                          <tr key={d.id} className="hover:bg-gray-50 dark:hover:bg-slate-800/50 transition-colors">
                            <td className="p-3.5 font-mono font-bold text-gray-900 dark:text-white">
                              <div>{d.numero_documento || "—"}</div>
                              {d.notas_credito && d.notas_credito.length > 0 && (
                                <div className="mt-1 flex flex-col gap-1 font-sans">
                                  {d.notas_credito.map((nc: any, idx: number) => (
                                    <span
                                      key={nc.id || idx}
                                      className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-200 dark:border-amber-800/60 w-fit"
                                      title={nc.motivo || "Nota de Crédito vinculada"}
                                    >
                                      <span>↳ NC {nc.numero}:</span>
                                      <span className="font-mono font-bold text-red-600 dark:text-red-400">-{formatPYG(nc.total || nc.monto || 0)}</span>
                                    </span>
                                  ))}
                                </div>
                              )}
                            </td>
                            <td className="p-3.5 font-medium text-gray-900 dark:text-white max-w-xs truncate" title={d.customer_name}>
                              <div>{d.customer_name || "Cliente general"}</div>
                              {d.customer_ruc && (
                                <div className="text-[11px] font-mono text-gray-400 font-normal">CI/RUC: {d.customer_ruc}</div>
                              )}
                              {(d.empresa_vinculada_nombre || (d as any).customer?.empresa_vinculada_nombre) && (
                                <div className="mt-1">
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 max-w-[200px] truncate" title={`Convenio: ${d.empresa_vinculada_nombre || (d as any).customer?.empresa_vinculada_nombre}`}>
                                    <Building2 className="w-3 h-3 shrink-0 text-indigo-500" />
                                    <span className="truncate">{d.empresa_vinculada_nombre || (d as any).customer?.empresa_vinculada_nombre}</span>
                                  </span>
                                </div>
                              )}
                            </td>
                            <td className="p-3.5 text-xs text-gray-500 font-mono">
                              {d.fecha_emision ? new Date(d.fecha_emision).toLocaleDateString("es-PY") : "—"}
                            </td>
                            <td className="p-3.5 text-xs font-mono">
                              {d.fecha_vencimiento ? new Date(d.fecha_vencimiento).toLocaleDateString("es-PY") : "—"}
                            </td>
                            <td className="p-3.5 font-mono text-gray-600 dark:text-gray-300">
                              {formatPYG(d.monto_original)}
                            </td>
                            <td className="p-3.5 font-mono font-bold text-gray-900 dark:text-white">
                              {formatPYG(d.saldo_pendiente)}
                            </td>
                            <td className="p-3.5 text-xs font-mono font-semibold">
                              {isMora ? (
                                <span className="text-red-600">{d.dias_mora} días</span>
                              ) : d.estado === "pendiente" ? (
                                <span className="text-emerald-600">Al día</span>
                              ) : (
                                <span className="text-gray-400">—</span>
                              )}
                            </td>
                            <td className="p-3.5">
                              <span className={`text-xs font-semibold px-2.5 py-1 rounded-full ${
                                d.estado === "pagado"
                                  ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300 border border-emerald-200"
                                  : isMora
                                  ? "bg-red-50 text-red-700 dark:bg-red-900/30 dark:text-red-300 border border-red-200"
                                  : "bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300 border border-amber-200"
                              }`}>
                                {d.estado === "pagado" ? "Pagado" : isMora ? "Vencido" : "Pendiente"}
                              </span>
                            </td>
                            <td className="p-3.5 text-right whitespace-nowrap">
                              <div className="flex items-center justify-end gap-1.5">
                                <button
                                  onClick={() => openInvoice(d)}
                                  className="btn-outline py-1 px-2.5 text-xs flex items-center gap-1"
                                >
                                  <Eye className="w-3.5 h-3.5" /> Detalle
                                </button>
                                {d.estado === "pendiente" && d.customer_id && (
                                  <>
                                    {isSantaTeresa(d) && (
                                      <button
                                        onClick={() => handleOpenCompensateSingle(d)}
                                        className="py-1 px-2.5 text-xs rounded-lg font-semibold bg-purple-100 hover:bg-purple-200 text-purple-800 dark:bg-purple-900/40 dark:text-purple-300 flex items-center gap-1 transition-colors"
                                        title="Compensar a Gasto de Consumo Interno (Grupo Santa Teresa)"
                                      >
                                        <RotateCcw className="w-3 h-3" /> Compensar
                                      </button>
                                    )}
                                    <button
                                      onClick={() => openPaymentModal(
                                        d.customer_id!,
                                        {
                                          razon_social: d.customer_name || "Cliente",
                                          ruc: d.customer_ruc,
                                          empresa_vinculada: (d as any).customer?.empresa_vinculada_nombre,
                                        },
                                        { id: d.id, saldo_pendiente: d.saldo_pendiente || 0 }
                                      )}
                                      className="btn-primary py-1 px-2.5 text-xs"
                                    >
                                      Cobrar
                                    </button>
                                  </>
                                )}
                              </div>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>

                {/* Paginación */}
                <div className="p-4 border-t border-gray-100 dark:border-gray-700 flex items-center justify-between text-xs text-gray-500">
                  <span>Mostrando página {page + 1} de {Math.ceil(docsTotal / PAGE_SIZE) || 1}</span>
                  <div className="flex gap-2">
                    <button
                      onClick={() => setPage(p => Math.max(0, p - 1))}
                      disabled={page === 0}
                      className="btn-outline py-1 px-3 disabled:opacity-50"
                    >
                      Anterior
                    </button>
                    <button
                      onClick={() => setPage(p => p + 1)}
                      disabled={(page + 1) * PAGE_SIZE >= docsTotal}
                      className="btn-outline py-1 px-3 disabled:opacity-50"
                    >
                      Siguiente
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: MATRIZ DE AGING */}
          {tab === "aging" && (
            <div className="space-y-6">
              {/* Tarjetas de Buckets de Antigüedad */}
              {aging && (
                <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-4">
                  {aging.buckets.map((b, i) => {
                    const isMoraAlta = b.rango.includes("61-90") || b.rango.includes("+90")
                    return (
                      <div key={b.rango} className={`card p-5 ${isMoraAlta ? "border-red-200 dark:border-red-900/30 bg-red-50/10" : ""}`}>
                        <div className="text-xs font-bold uppercase tracking-wider text-gray-500">{b.rango}</div>
                        <div className={`text-xl font-extrabold mt-1 font-mono ${isMoraAlta ? "text-red-600" : "text-gray-900 dark:text-white"}`}>
                          {formatPYG(b.monto)}
                        </div>
                        <div className="flex items-center justify-between mt-2 text-xs text-gray-400">
                          <span>{b.cantidad} facturas</span>
                          <span className="font-semibold">{b.porcentaje}% del total</span>
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}

              {/* Tabla de Clientes con Deuda */}
              <div className="card p-0 overflow-hidden">
                <div className="p-4 border-b border-gray-100 dark:border-gray-700 flex flex-col lg:flex-row lg:items-center justify-between gap-3 bg-gray-50/50 dark:bg-slate-800/50">
                  <div>
                    <h3 className="font-bold text-sm text-gray-900 dark:text-white">
                      Desglose de Deuda por Cliente ({(aging?.por_clientes || []).filter(c => {
                        const hasConvenio = Boolean(c.empresa_vinculada_nombre)
                        if (agingTipoCliente === "individual" && hasConvenio) return false
                        if (agingTipoCliente === "convenio" && !hasConvenio) return false
                        if (!agingSearch.trim()) return true
                        const q = agingSearch.toLowerCase().trim()
                        return (
                          (c.customer_name || "").toLowerCase().includes(q) ||
                          (c.customer_ruc || "").toLowerCase().includes(q) ||
                          (c.customer_telefono || "").toLowerCase().includes(q)
                        )
                      }).length} de {aging?.por_clientes?.length || 0})
                    </h3>
                    <span className="text-xs text-gray-400">Hacé clic en un cliente para ver sus documentos y registrar gestiones</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="inline-flex rounded-xl bg-gray-100 dark:bg-slate-900 p-1 border border-gray-200 dark:border-slate-700 text-xs">
                      {[
                        { key: "todos", label: "Todos" },
                        { key: "individual", label: "Sin Convenio" },
                        { key: "convenio", label: "Con Convenio" },
                      ].map(opt => (
                        <button
                          key={opt.key}
                          onClick={() => setAgingTipoCliente(opt.key as any)}
                          className={`px-2.5 py-1 rounded-lg font-semibold transition-all ${
                            agingTipoCliente === opt.key
                              ? "bg-white dark:bg-slate-800 text-indigo-600 dark:text-indigo-400 shadow-sm"
                              : "text-gray-500 hover:text-gray-800 dark:hover:text-gray-200"
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                    <div className="relative min-w-[220px]">
                      <Search className="w-3.5 h-3.5 text-gray-400 absolute left-3 top-2.5" />
                      <input
                        type="text"
                        placeholder="Buscar cliente, RUC o tel..."
                        className="input-field pl-8 py-1.5 text-xs w-full"
                        value={agingSearch}
                        onChange={e => setAgingSearch(e.target.value)}
                      />
                    </div>
                  </div>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left">
                    <thead>
                      <tr className="bg-gray-50 dark:bg-slate-800/80 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-100 dark:border-gray-700">
                        <th className="p-3.5">Cliente</th>
                        <th className="p-3.5">Al Día</th>
                        <th className="p-3.5">1-30d</th>
                        <th className="p-3.5">31-60d</th>
                        <th className="p-3.5">61-90d</th>
                        <th className="p-3.5">+90d</th>
                        <th className="p-3.5">Saldo Total</th>
                        <th className="p-3.5 text-right">Acciones</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100 dark:divide-gray-700 text-sm">
                      {[...(aging?.por_clientes || [])]
                        .filter(c => {
                          const hasConvenio = Boolean(c.empresa_vinculada_nombre)
                          if (agingTipoCliente === "individual" && hasConvenio) return false
                          if (agingTipoCliente === "convenio" && !hasConvenio) return false
                          if (!agingSearch.trim()) return true
                          const q = agingSearch.toLowerCase().trim()
                          return (
                            (c.customer_name || "").toLowerCase().includes(q) ||
                            (c.customer_ruc || "").toLowerCase().includes(q) ||
                            (c.customer_telefono || "").toLowerCase().includes(q)
                          )
                        })
                        .sort((a, b) => (a.customer_name || "").localeCompare(b.customer_name || ""))
                        .map(c => {
                        const isExpanded = expandedCustomer === c.customer_id
                        return (
                          <>
                            <tr
                              key={c.customer_id}
                              onClick={() => openCustomer(c.customer_id)}
                              className={`cursor-pointer transition-colors ${isExpanded ? "bg-primary/5 dark:bg-primary/10" : "hover:bg-gray-50 dark:hover:bg-slate-800/50"}`}
                            >
                              <td className="p-3.5 font-bold text-gray-900 dark:text-white">
                                <div className="flex items-center gap-2">
                                  {isExpanded ? <ChevronDown className="w-4 h-4 text-primary" /> : <ChevronRight className="w-4 h-4 text-gray-400" />}
                                  <div>
                                    <div>{c.customer_name}</div>
                                    <div className="text-xs text-gray-400 font-mono font-normal">
                                      {c.customer_ruc ? `RUC: ${c.customer_ruc}` : ""} {c.customer_telefono ? `· Tel: ${c.customer_telefono}` : ""}
                                    </div>
                                    {c.empresa_vinculada_nombre && (
                                      <div className="mt-1">
                                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 max-w-[220px] truncate" title={`Convenio: ${c.empresa_vinculada_nombre}`}>
                                          <Building2 className="w-3 h-3 shrink-0 text-indigo-500" />
                                          <span className="truncate">{c.empresa_vinculada_nombre}</span>
                                        </span>
                                      </div>
                                    )}
                                  </div>
                                </div>
                              </td>
                              <td className="p-3.5 font-mono text-xs text-emerald-600 font-semibold">{c.current > 0 ? formatPYG(c.current) : "—"}</td>
                              <td className="p-3.5 font-mono text-xs text-amber-600">{c.days_1_30 > 0 ? formatPYG(c.days_1_30) : "—"}</td>
                              <td className="p-3.5 font-mono text-xs text-orange-600">{c.days_31_60 > 0 ? formatPYG(c.days_31_60) : "—"}</td>
                              <td className="p-3.5 font-mono text-xs text-red-500 font-bold">{c.days_61_90 > 0 ? formatPYG(c.days_61_90) : "—"}</td>
                              <td className="p-3.5 font-mono text-xs text-red-700 font-black">{c.days_91_plus > 0 ? formatPYG(c.days_91_plus) : "—"}</td>
                              <td className="p-3.5 font-mono font-extrabold text-gray-900 dark:text-white">{formatPYG(c.saldo_total)}</td>
                              <td className="p-3.5 text-right whitespace-nowrap" onClick={e => e.stopPropagation()}>
                                <div className="flex items-center justify-end gap-2">
                                  <button
                                    onClick={() => api.accountsReceivable.downloadStatementPdf(c.customer_id)}
                                    className="btn-outline py-1 px-2.5 text-xs flex items-center gap-1"
                                    title="Descargar Estado de Cuenta en PDF"
                                  >
                                    <FileDown className="w-3.5 h-3.5 text-red-500" /> Estado de Cuenta
                                  </button>
                                  {isSantaTeresa(c) && (
                                    <button
                                      onClick={() => setTab("consumo_interno")}
                                      className="py-1 px-2.5 text-xs rounded-lg font-semibold bg-purple-100 hover:bg-purple-200 text-purple-800 dark:bg-purple-900/40 dark:text-purple-300 flex items-center gap-1 transition-colors"
                                      title="Ver y Compensar Facturas de Consumo Interno"
                                    >
                                      <RotateCcw className="w-3.5 h-3.5" /> Consumo Interno
                                    </button>
                                  )}
                                  <button
                                    onClick={() => openPaymentModal(c.customer_id, {
                                      razon_social: c.customer_name || "Cliente",
                                      ruc: c.customer_ruc,
                                      empresa_vinculada: (c as any).empresa_vinculada_nombre,
                                    })}
                                    className="btn-primary py-1 px-2.5 text-xs"
                                  >
                                    Cobrar
                                  </button>
                                </div>
                              </td>
                            </tr>

                            {/* Detalle Desplegable del Cliente */}
                            {isExpanded && (
                              <tr className="bg-gray-50/70 dark:bg-slate-800/40">
                                <td colSpan={8} className="p-5">
                                  <div className="space-y-4">
                                    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-200 dark:border-gray-700 pb-3">
                                      <div className="flex items-center gap-4 text-xs">
                                        <span className="font-bold text-gray-700 dark:text-gray-300">Documentos del Cliente ({customerDocs.length})</span>
                                        {creditAccount && (
                                          <span className="px-2.5 py-0.5 rounded-full bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300 font-semibold">
                                            Límite: {formatPYG(creditAccount.limite_credito)} (Disponible: {formatPYG(creditAccount.saldo_disponible)})
                                          </span>
                                        )}
                                      </div>
                                      <div className="flex items-center gap-2">
                                        {isSantaTeresa(c) && (
                                          <button
                                            onClick={() => setTab("consumo_interno")}
                                            className="py-1 px-2.5 text-xs rounded-lg font-semibold bg-purple-100 hover:bg-purple-200 text-purple-800 dark:bg-purple-900/40 dark:text-purple-300 flex items-center gap-1 transition-colors"
                                            title="Ver panel de facturas de consumo interno"
                                          >
                                            <RotateCcw className="w-3.5 h-3.5" /> Consumo Interno
                                          </button>
                                        )}
                                        <button
                                          onClick={() => setShowCollectionForm(true)}
                                          className="btn-outline py-1 px-2.5 text-xs flex items-center gap-1"
                                        >
                                          <PhoneCall className="w-3.5 h-3.5 text-primary" /> Registrar Gestión de Cobro
                                        </button>
                                      </div>
                                    </div>

                                    {/* Lista de facturas de este cliente */}
                                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                                      {customerDocs.map(d => (
                                        <div key={d.id} className="p-3 rounded-lg border bg-white dark:bg-slate-800 flex items-center justify-between text-xs">
                                          <div>
                                            <span className="font-mono font-bold text-gray-900 dark:text-white">{d.numero_documento}</span>
                                            <div className="text-gray-400 text-[11px] mt-0.5">
                                              Emisión: {d.fecha_emision} · Vence: {d.fecha_vencimiento}
                                            </div>
                                            {d.notas_credito && d.notas_credito.length > 0 && (
                                              <div className="mt-1 flex flex-col gap-1 font-sans">
                                                {d.notas_credito.map((nc: any, idx: number) => (
                                                  <span
                                                    key={nc.id || idx}
                                                    className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-200 dark:border-amber-800/60 w-fit"
                                                    title={nc.motivo || "Nota de Crédito vinculada"}
                                                  >
                                                    <span>↳ NC {nc.numero}:</span>
                                                    <span className="font-mono font-bold text-red-600 dark:text-red-400">-{formatPYG(nc.total || nc.monto || 0)}</span>
                                                  </span>
                                                ))}
                                              </div>
                                            )}
                                          </div>
                                          <div className="flex items-center gap-2.5">
                                            <div className="text-right">
                                              <div className="font-mono font-bold text-gray-900 dark:text-white">{formatPYG(d.saldo_pendiente)}</div>
                                              <span className={`text-[10px] font-semibold ${d.estado === "pagado" ? "text-emerald-600" : "text-amber-600"}`}>
                                                {d.estado === "pagado" ? "Pagado" : `${d.dias_mora || 0}d mora`}
                                              </span>
                                            </div>
                                            {d.estado !== "pagado" && (
                                              <div className="flex items-center gap-1">
                                                {isSantaTeresa(c) && (
                                                  <button
                                                    onClick={() => handleOpenCompensateSingle(d)}
                                                    className="py-1 px-2 text-[11px] rounded font-semibold bg-purple-100 hover:bg-purple-200 text-purple-800 dark:bg-purple-900/40 dark:text-purple-300"
                                                    title="Compensar a Gasto Interno (Grupo Santa Teresa)"
                                                  >
                                                    Compensar
                                                  </button>
                                                )}
                                                <button
                                                  onClick={() => openPaymentModal(
                                                    c.customer_id,
                                                    {
                                                      razon_social: c.customer_name || "Cliente",
                                                      ruc: c.customer_ruc,
                                                      empresa_vinculada: (c as any).empresa_vinculada_nombre,
                                                    },
                                                    { id: d.id, saldo_pendiente: d.saldo_pendiente || 0 }
                                                  )}
                                                  className="btn-primary py-1 px-2 text-[11px]"
                                                  title="Cobrar esta factura puntual"
                                                >
                                                  Cobrar
                                                </button>
                                              </div>
                                            )}
                                          </div>
                                        </div>
                                      ))}
                                    </div>

                                    {/* Gestiones de Cobranza Registradas */}
                                    {collectionActions.length > 0 && (
                                      <div className="mt-4 pt-3 border-t border-gray-200 dark:border-gray-700">
                                        <h5 className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-2">Historial de Gestiones de Cobro</h5>
                                        <div className="space-y-1.5">
                                          {collectionActions.map(act => (
                                            <div key={act.id} className="p-2.5 rounded bg-white dark:bg-slate-800 text-xs flex items-center justify-between">
                                              <div>
                                                <span className="font-semibold capitalize text-primary">{act.tipo}</span>: {act.resultado || act.notas || "Sin detalle"}
                                              </div>
                                              <span className="text-[11px] text-gray-400 font-mono">{act.fecha}</span>
                                            </div>
                                          ))}
                                        </div>
                                      </div>
                                    )}
                                  </div>
                                </td>
                              </tr>
                            )}
                          </>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* TAB: RECIBOS EMITIDOS */}
          {tab === "recibos" && (
            <div className="space-y-4">
              <div className="card p-4 flex flex-wrap items-end gap-3">
                <div className="w-56">
                  <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Tipo de Cliente</label>
                  <select
                    className="input-field w-full text-xs"
                    value={receiptsTipoCliente}
                    onChange={e => setReceiptsTipoCliente(e.target.value as any)}
                  >
                    <option value="todos">Todos los clientes</option>
                    <option value="individual">Sin Convenio (Individuales)</option>
                    <option value="convenio">Con Convenio / Empresa</option>
                  </select>
                </div>

                <div className="flex-1 min-w-[240px]">
                  <label className="text-[11px] font-bold text-gray-500 uppercase tracking-wider block mb-1">Buscar Recibo o Cliente</label>
                  <div className="relative">
                    <Search className="w-4 h-4 text-gray-400 absolute left-3 top-2.5" />
                    <input
                      type="text"
                      placeholder="N° recibo (REC-...), cliente, RUC o referencia..."
                      className="input-field pl-9 w-full text-xs"
                      value={receiptsSearch}
                      onChange={e => setReceiptsSearch(e.target.value)}
                      onKeyDown={e => { if (e.key === "Enter") fetchReceipts() }}
                    />
                  </div>
                </div>

                <button
                  onClick={() => fetchReceipts()}
                  disabled={receiptsLoading}
                  className="btn-primary py-2 px-4 text-xs flex items-center gap-1.5"
                >
                  {receiptsLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Search className="w-3.5 h-3.5" />}
                  Buscar
                </button>
              </div>

              <div className="card p-0 overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-left">
                    <thead>
                      <tr className="bg-gray-50 dark:bg-slate-800/80 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-100 dark:border-gray-700">
                        <th className="p-3.5">N° Recibo</th>
                        <th className="p-3.5">Fecha</th>
                        <th className="p-3.5">Cliente</th>
                        <th className="p-3.5">Medio / Destino</th>
                        <th className="p-3.5">Facturas Imputadas</th>
                        <th className="p-3.5 text-right">Monto</th>
                        <th className="p-3.5 text-right">Acciones</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100 dark:divide-gray-700 text-sm">
                      {receiptsLoading ? (
                        <tr>
                          <td colSpan={7} className="p-10 text-center">
                            <Loader2 className="w-6 h-6 animate-spin text-primary mx-auto" />
                          </td>
                        </tr>
                      ) : receiptsList.length === 0 ? (
                        <tr>
                          <td colSpan={7} className="p-10 text-center text-xs text-gray-400">
                            No se encontraron recibos emitidos con los filtros seleccionados.
                          </td>
                        </tr>
                      ) : (
                        receiptsList.map(p => {
                          const isAnulado = p.tipo_diferencia === "anulado" || (p.observaciones && String(p.observaciones).includes("[ANULADO"))
                          return (
                          <tr key={p.id} className={`hover:bg-gray-50 dark:hover:bg-slate-800/50 transition-colors ${isAnulado ? "opacity-65 bg-rose-50/30 dark:bg-rose-950/10" : ""}`}>
                            <td className="p-3.5 font-mono font-bold text-indigo-600 dark:text-indigo-400 whitespace-nowrap">
                              <div className="flex items-center gap-1.5">
                                <span className={isAnulado ? "line-through text-slate-400" : ""}>{p.numero_recibo || p.id?.slice(0, 8)}</span>
                                {isAnulado && (
                                  <span className="px-1.5 py-0.5 rounded bg-rose-100 text-rose-700 dark:bg-rose-950/70 dark:text-rose-300 text-[9px] font-black uppercase">
                                    Anulado
                                  </span>
                                )}
                              </div>
                            </td>
                            <td className="p-3.5 text-xs font-mono text-gray-500 whitespace-nowrap">
                              {p.fecha || "—"}
                            </td>
                            <td className="p-3.5">
                              <div className="font-semibold text-gray-900 dark:text-white">{p.customer_name || "Cliente"}</div>
                              {p.customer_ruc && (
                                <div className="text-[11px] font-mono text-gray-400">RUC/CI: {p.customer_ruc}</div>
                              )}
                              {p.empresa_vinculada_nombre ? (
                                <span className="mt-1 inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800">
                                  <Building2 className="w-3 h-3" /> {p.empresa_vinculada_nombre}
                                </span>
                              ) : (
                                <span className="mt-1 inline-flex items-center px-2 py-0.5 rounded-md text-[10px] font-semibold bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                  Individual
                                </span>
                              )}
                            </td>
                            <td className="p-3.5 text-xs">
                              <div className="font-semibold capitalize text-gray-800 dark:text-gray-200">
                                {(p.forma_pago || "pago").replace(/_/g, " ")}
                              </div>
                              <div className="text-[11px] text-gray-400">
                                {p.destino_fondos ? `Destino: ${p.destino_fondos}` : ""}
                                {p.referencia ? `${p.destino_fondos ? " · " : ""}Ref: ${p.referencia}` : ""}
                              </div>
                            </td>
                            <td className="p-3.5 text-xs">
                              {Array.isArray(p.allocations) && p.allocations.length > 0 ? (
                                <div className="flex flex-wrap gap-1 max-w-xs">
                                  {p.allocations.slice(0, 3).map((a: any, i: number) => (
                                    <span key={i} className="px-1.5 py-0.5 rounded bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300 font-mono text-[10px]">
                                      {a.numero_documento || "Doc"}
                                    </span>
                                  ))}
                                  {p.allocations.length > 3 && (
                                    <span className="px-1.5 py-0.5 rounded bg-gray-100 text-gray-600 dark:bg-slate-800 dark:text-gray-300 text-[10px]">
                                      +{p.allocations.length - 3} más
                                    </span>
                                  )}
                                </div>
                              ) : (
                                <span className="text-gray-400">—</span>
                              )}
                            </td>
                            <td className={`p-3.5 text-right font-mono font-extrabold whitespace-nowrap ${isAnulado ? "line-through text-slate-400" : "text-gray-900 dark:text-white"}`}>
                              {formatPYG(p.monto_total || 0)}
                            </td>
                            <td className="p-3.5 text-right whitespace-nowrap">
                              <div className="flex items-center justify-end gap-1.5">
                                <button
                                  onClick={() => api.accountsReceivable.downloadReceiptA5Pdf(p.id)}
                                  className="btn-outline py-1 px-2.5 text-xs flex items-center gap-1"
                                  title="Reimprimir Recibo A5 PDF con QR"
                                >
                                  <Printer className="w-3.5 h-3.5 text-indigo-600" /> Reimprimir
                                </button>
                                <button
                                  onClick={() => window.open(`/verificar-recibo/${p.id}`, "_blank")}
                                  className="p-1.5 rounded-lg hover:bg-gray-100 dark:hover:bg-slate-800 text-gray-500"
                                  title="Ver comprobante QR online"
                                >
                                  <ExternalLink className="w-3.5 h-3.5" />
                                </button>
                                {!isAnulado && (
                                  <>
                                    <button
                                      onClick={() => handleOpenRectify(p)}
                                      className="p-1.5 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-950/40 text-blue-600"
                                      title="Rectificar Medio de Pago o Cuenta Bancaria"
                                    >
                                      <Pencil className="w-3.5 h-3.5" />
                                    </button>
                                    <button
                                      onClick={() => { setVoidPaymentTarget(p); setVoidPaymentMotivo("") }}
                                      className="px-2 py-1 rounded-lg bg-rose-50 hover:bg-rose-600 text-rose-700 hover:text-white dark:bg-rose-950/40 dark:text-rose-300 dark:hover:bg-rose-600 text-[11px] font-bold transition flex items-center gap-1"
                                      title="Anular cobro sin eliminar el recibo (revierte facturas, cheques y bóveda/banco)"
                                    >
                                      <Ban className="w-3.5 h-3.5" /> Anular
                                    </button>
                                  </>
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

          {/* TAB: SALDOS A FAVOR DE CLIENTES */}
          {tab === "saldos_favor" && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                <div className="card p-4 border-l-4 border-l-emerald-500">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400 block">Saldo a Favor Disponible</span>
                  <p className="text-2xl font-black font-mono text-emerald-600 dark:text-emerald-400 mt-1">
                    {formatPYG(creditBalancesData.total_disponible)}
                  </p>
                  <p className="text-[11px] text-slate-500 mt-0.5">Listo para descontar en próximos cobros</p>
                </div>
                <div className="card p-4 border-l-4 border-l-amber-500">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400 block">Retenido por Cheques</span>
                  <p className="text-2xl font-black font-mono text-amber-600 dark:text-amber-400 mt-1">
                    {formatPYG(creditBalancesData.total_retenido)}
                  </p>
                  <p className="text-[11px] text-slate-500 mt-0.5">Se libera al cobrarse todos los cheques del lote</p>
                </div>
                <div className="card p-4 border-l-4 border-l-indigo-500">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400 block">Clientes con Saldo Activo</span>
                  <p className="text-2xl font-black font-mono text-indigo-600 dark:text-indigo-400 mt-1">
                    {creditBalancesData.clientes_con_saldo}
                  </p>
                  <p className="text-[11px] text-slate-500 mt-0.5">Disponible o retenido pendiente de uso</p>
                </div>
              </div>

              <div className="card p-4 flex flex-wrap items-center gap-3 justify-between">
                <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[260px]">
                  <div className="relative flex-1 min-w-[220px]">
                    <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      className="input-field pl-9 text-xs"
                      placeholder="Buscar por cliente, RUC o N° de recibo..."
                      value={creditBalancesSearch}
                      onChange={e => setCreditBalancesSearch(e.target.value)}
                      onKeyDown={e => { if (e.key === "Enter") fetchCreditBalances() }}
                    />
                  </div>
                  <select
                    className="input-field text-xs font-semibold w-auto"
                    value={creditBalancesEstado}
                    onChange={e => setCreditBalancesEstado(e.target.value as any)}
                  >
                    <option value="todos">Todos los estados</option>
                    <option value="disponible">Disponible</option>
                    <option value="retenido_por_cheque">Retenido por Cheque</option>
                    <option value="aplicado">Ya Aplicado</option>
                  </select>
                </div>
                <button
                  type="button"
                  onClick={() => fetchCreditBalances()}
                  className="btn-outline py-2 px-3 text-xs flex items-center gap-1.5"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${creditBalancesLoading ? "animate-spin" : ""}`} />
                  Actualizar
                </button>
              </div>

              <div className="card overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-left">
                    <thead>
                      <tr className="bg-slate-50 dark:bg-slate-800/80 text-[11px] font-bold text-slate-500 uppercase tracking-wider border-b border-slate-200 dark:border-slate-700">
                        <th className="p-3">Cliente</th>
                        <th className="p-3">Recibo Origen</th>
                        <th className="p-3">Fecha</th>
                        <th className="p-3 text-right">Monto Original</th>
                        <th className="p-3 text-right">Disponible</th>
                        <th className="p-3">Estado</th>
                        <th className="p-3">Observaciones</th>
                        <th className="p-3 text-right">Acción</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-xs">
                      {creditBalancesLoading ? (
                        <tr><td colSpan={8} className="p-8 text-center text-slate-400">Cargando saldos a favor...</td></tr>
                      ) : creditBalancesData.items.length === 0 ? (
                        <tr><td colSpan={8} className="p-8 text-center text-slate-400">No hay saldos a favor registrados con este filtro.</td></tr>
                      ) : (
                        creditBalancesData.items.map((cb: any) => (
                          <tr key={cb.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/60">
                            <td className="p-3">
                              <p className="font-bold text-slate-900 dark:text-white">{cb.customer_nombre}</p>
                              <p className="text-[11px] text-slate-400 font-mono">RUC: {cb.customer_ruc || "—"}</p>
                            </td>
                            <td className="p-3 font-mono font-bold text-indigo-600 dark:text-indigo-400">{cb.numero_recibo || "—"}</td>
                            <td className="p-3 font-mono text-slate-500">{cb.created_at ? formatDate(cb.created_at) : "—"}</td>
                            <td className="p-3 text-right font-mono text-slate-600 dark:text-slate-300 whitespace-nowrap">{formatPYG(cb.monto_original)}</td>
                            <td className="p-3 text-right font-mono font-black text-emerald-600 dark:text-emerald-400 whitespace-nowrap">{formatPYG(cb.monto_disponible)}</td>
                            <td className="p-3">
                              {cb.estado === "disponible" ? (
                                <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">Disponible</span>
                              ) : cb.estado === "retenido_por_cheque" ? (
                                <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300">Retenido por Cheque</span>
                              ) : (
                                <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400">Aplicado</span>
                              )}
                            </td>
                            <td className="p-3 text-[11px] text-slate-500 max-w-xs truncate" title={cb.notas || ""}>{cb.notas || "—"}</td>
                            <td className="p-3 text-right">
                              {cb.estado === "disponible" && cb.monto_disponible > 0 && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setSearch(cb.customer_nombre)
                                    setFilterStatus("pendiente")
                                    setTab("documentos")
                                  }}
                                  className="px-2.5 py-1 rounded-lg bg-emerald-50 hover:bg-emerald-600 text-emerald-700 hover:text-white dark:bg-emerald-950/50 dark:text-emerald-300 dark:hover:bg-emerald-600 text-[11px] font-bold transition"
                                >
                                  Ver Facturas →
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
            </div>
          )}

          {/* TAB 3: SCORING & RIESGO */}
          {tab === "scoring" && (
            <div className="space-y-5">
              <div className="card p-6 bg-gradient-to-br from-blue-50 to-indigo-50/40 dark:from-slate-800/90 dark:to-slate-900 border border-blue-100 dark:border-blue-900/40 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div>
                  <span className="text-[10px] text-blue-600 dark:text-blue-400 font-black uppercase tracking-wider block">Evaluación Automatizada de Riesgo</span>
                  <h3 className="text-xl font-bold text-gray-900 dark:text-white mt-1">Scoring Crediticio de Clientes</h3>
                  <p className="text-xs text-gray-500 dark:text-gray-400 mt-1 max-w-xl">
                    El puntaje se calcula analizando el porcentaje de pagos puntuales, promedio de días de atraso, volumen total comprado y frecuencia de pago.
                  </p>
                </div>
                <button
                  onClick={handleRecalculateScoring}
                  className="btn-primary text-xs flex items-center gap-2 shrink-0"
                >
                  <Sparkles className="w-4 h-4 text-amber-300" /> Recalcular Scores
                </button>
              </div>

              {/* 🛡️ Tarjeta Informativa de Política de Bloqueo por Mora */}
              <div className={`p-4 rounded-2xl border transition-all flex flex-col sm:flex-row sm:items-center justify-between gap-4 ${
                creditPolicy.bloqueo_mora_activo
                  ? "bg-amber-950/20 border-amber-800/40 text-amber-200"
                  : "bg-emerald-950/20 border-emerald-800/40 text-emerald-200"
              }`}>
                <div className="flex items-start gap-3.5">
                  <div className={`p-2.5 rounded-xl border shrink-0 ${
                    creditPolicy.bloqueo_mora_activo
                      ? "bg-amber-500/20 border-amber-500/40 text-amber-300"
                      : "bg-emerald-500/20 border-emerald-500/40 text-emerald-300"
                  }`}>
                    <ShieldAlert className="w-5 h-5" />
                  </div>
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-black uppercase tracking-wider">
                        {creditPolicy.bloqueo_mora_activo ? "Bloqueo por Mora Activo" : "Bloqueo por Mora Desactivado"}
                      </span>
                      <span className={`text-[10px] px-2 py-0.5 rounded-full font-bold font-mono ${
                        creditPolicy.bloqueo_mora_activo
                          ? "bg-amber-500/30 text-amber-200 border border-amber-500/40"
                          : "bg-emerald-500/30 text-emerald-200 border border-emerald-500/40"
                      }`}>
                        {creditPolicy.bloqueo_mora_activo ? `Límite: > ${creditPolicy.dias_mora_limite} días` : "Facturación Libre con Cupo"}
                      </span>
                    </div>
                    <p className="text-xs opacity-80 leading-relaxed">
                      {creditPolicy.bloqueo_mora_activo
                        ? `Clientes con comprobantes vencidos hace más de ${creditPolicy.dias_mora_limite} días tienen retenida la venta a crédito en Extra Club hasta contar con autorización.`
                        : "Los clientes pueden comprar a crédito siempre que dispongan de saldo en su línea de crédito, sin restricción por facturas vencidas antiguas."}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setFormPolicyActivo(creditPolicy.bloqueo_mora_activo)
                    setFormPolicyDias(creditPolicy.dias_mora_limite)
                    setShowPolicyModal(true)
                  }}
                  className="px-4 py-2 rounded-xl bg-slate-800/80 hover:bg-slate-700 text-white font-bold text-xs border border-slate-700 transition shrink-0 flex items-center gap-1.5 shadow-sm active:scale-95"
                >
                  <ShieldAlert className="w-3.5 h-3.5 text-indigo-400" />
                  <span>Modificar Política</span>
                </button>
              </div>

              <div className="card p-0 overflow-hidden">
                {scoresLoading ? (
                  <div className="flex justify-center py-12"><Loader2 className="w-6 h-6 animate-spin text-primary" /></div>
                ) : scores.length === 0 ? (
                  <div className="text-center py-12 text-gray-400 text-sm">No hay scores calculados aún. Hacé clic en "Recalcular Scores".</div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left">
                      <thead>
                        <tr className="bg-gray-50 dark:bg-slate-800/80 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-100 dark:border-gray-700">
                          <th className="p-3.5">Cliente</th>
                          <th className="p-3.5">Score (1-100)</th>
                          <th className="p-3.5">Calificación</th>
                          <th className="p-3.5">Pago Puntual</th>
                          <th className="p-3.5">Mora Promedio</th>
                          <th className="p-3.5">Total Compras</th>
                          <th className="p-3.5">Total Pagos</th>
                          <th className="p-3.5 text-right">Acción</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100 dark:divide-gray-700 text-sm">
                        {scores.map(s => {
                          const badge = getScoreBadge(s.score)
                          return (
                            <tr key={s.id} className="hover:bg-gray-50 dark:hover:bg-slate-800/50 transition-colors">
                              <td className="p-3.5 font-bold text-gray-900 dark:text-white">
                                <div>{s.customer_nombre || "Cliente"}</div>
                                {s.customer_ruc && (
                                  <div className="text-[11px] font-mono text-gray-400 font-normal">CI/RUC: {s.customer_ruc}</div>
                                )}
                                {s.empresa_vinculada_nombre && (
                                  <div className="mt-1">
                                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 max-w-[200px] truncate" title={`Convenio: ${s.empresa_vinculada_nombre}`}>
                                      <Building2 className="w-3 h-3 shrink-0 text-indigo-500" />
                                      <span className="truncate">{s.empresa_vinculada_nombre}</span>
                                    </span>
                                  </div>
                                )}
                              </td>
                              <td className="p-3.5 font-mono font-extrabold text-base text-gray-900 dark:text-white">
                                {s.score}
                              </td>
                              <td className="p-3.5">
                                <span className={`text-xs font-semibold px-2.5 py-1 rounded-full border ${badge.class}`}>
                                  {badge.label}
                                </span>
                              </td>
                              <td className="p-3.5 font-mono text-xs">
                                <span className="font-bold text-emerald-600">{(s.pago_puntual * 100).toFixed(0)}%</span>
                              </td>
                              <td className="p-3.5 font-mono text-xs text-gray-600 dark:text-gray-300">
                                {s.dias_mora_promedio > 0 ? `${s.dias_mora_promedio} días` : "0 días"}
                              </td>
                              <td className="p-3.5 font-mono font-semibold text-gray-900 dark:text-white">
                                {formatPYG(s.total_compras)}
                              </td>
                              <td className="p-3.5 font-mono text-gray-600 dark:text-gray-300">
                                {formatPYG(s.total_pagos)}
                              </td>
                              <td className="p-3.5 text-right">
                                <button
                                  onClick={() => openPaymentModal(s.customer_id, {
                                    razon_social: s.customer_nombre || "Cliente",
                                  })}
                                  className="btn-outline py-1 px-2.5 text-xs"
                                >
                                  Cobrar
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

          {/* TAB 4: EMPRESAS VINCULADAS & NÓMINAS */}
          {tab === "empresas_vinculadas" && (
            <div className="space-y-6">
              {/* Banner Explicativo de Convenio Corporativo */}
              <div className="card p-5 bg-gradient-to-br from-slate-900 to-indigo-950 text-white border-indigo-500/20 shadow-xl">
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div className="space-y-1.5 max-w-3xl">
                    <div className="flex items-center gap-2">
                      <span className="px-2.5 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-500/30 text-[10px] font-black tracking-widest uppercase">
                        CONVENIOS EXTRA CLUB · RETENCIÓN POR NÓMINA
                      </span>
                    </div>
                    <h2 className="text-xl font-black tracking-tight text-white flex items-center gap-2">
                      <Building2 className="w-5 h-5 text-indigo-400" />
                      Gestión Integral de Convenios con Empresas Vinculadas
                    </h2>
                    <p className="text-xs text-slate-300 leading-relaxed">
                      Los funcionarios socios de Extra Club compran a crédito personal vinculado a su empleador. Al finalizar el período, el supermercado genera los extractos masivos con talón de autorización de descuento y ejecuta el <strong>Corte y Remisión</strong>. En ese acto formal, la deuda se traspasa a la empresa vinculada y se <strong>libera inmediatamente la línea de crédito</strong> del funcionario.
                    </p>
                  </div>
                  <div className="flex flex-col sm:flex-row items-stretch gap-2.5 self-start md:self-auto">
                    <button
                      onClick={() => { fetchAgreements(); fetchRemissions(); }}
                      disabled={agreementsLoading}
                      className="px-3 py-2 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-xl text-xs font-bold border border-slate-700 transition flex items-center justify-center gap-1.5"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${agreementsLoading ? "animate-spin" : ""}`} />
                      <span>Actualizar Convenios</span>
                    </button>
                  </div>
                </div>

                {/* Métricas de Convenios */}
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mt-4 pt-4 border-t border-slate-800/80">
                  <div className="bg-slate-950/60 p-3 rounded-xl border border-slate-800">
                    <span className="text-[10px] font-bold text-slate-400 uppercase">Empresas con Convenio Activo</span>
                    <p className="text-xl font-black font-mono text-white mt-0.5">{agreements.length}</p>
                  </div>
                  <div className="bg-slate-950/60 p-3 rounded-xl border border-slate-800">
                    <span className="text-[10px] font-bold text-slate-400 uppercase">Funcionarios con Saldo</span>
                    <p className="text-xl font-black font-mono text-indigo-400 mt-0.5">
                      {agreements.reduce((sum, a) => sum + (a.cantidad_funcionarios || 0), 0)}
                    </p>
                  </div>
                  <div className="bg-slate-950/60 p-3 rounded-xl border border-slate-800 col-span-2 sm:col-span-1">
                    <span className="text-[10px] font-bold text-slate-400 uppercase">Total a Facturar / Remitir</span>
                    <p className="text-xl font-black font-mono text-amber-400 mt-0.5">
                      {formatPYG(agreements.reduce((sum, a) => sum + (a.total_saldo_pendiente || 0), 0))}
                    </p>
                  </div>
                </div>
              </div>

              {/* Tabla de Empresas Vinculadas */}
              <div className="card p-0 overflow-hidden">
                <div className="p-4 border-b border-gray-100 dark:border-gray-800 flex items-center justify-between">
                  <div>
                    <h3 className="text-sm font-bold text-gray-900 dark:text-white flex items-center gap-2">
                      <Building className="w-4 h-4 text-indigo-500" />
                      Planilla de Empresas Vinculadas con Consumos Pendientes
                    </h3>
                    <p className="text-xs text-gray-500">Seleccioná una empresa para auditar los vales individuales de sus empleados o generar el corte mensual.</p>
                  </div>
                </div>

                {agreementsLoading ? (
                  <div className="flex justify-center py-12"><Loader2 className="w-6 h-6 animate-spin text-primary" /></div>
                ) : agreements.length === 0 ? (
                  <div className="text-center py-12 text-gray-400 text-xs">No hay empresas vinculadas con consumos pendientes de corte en este momento.</div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="bg-gray-50 dark:bg-slate-800/80 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-100 dark:border-gray-700">
                          <th className="p-3.5">Empresa Vinculada</th>
                          <th className="p-3.5">Funcionarios Activos</th>
                          <th className="p-3.5">Facturas / Vales</th>
                          <th className="p-3.5">Deuda Total Acumulada</th>
                          <th className="p-3.5 text-right">Acciones de Corte</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                        {agreements.map((a, idx) => {
                          const isSelected = selectedEmpresa === a.empresa_vinculada_nombre
                          return (
                            <tr
                              key={idx}
                              className={`transition-colors ${isSelected ? "bg-indigo-50/70 dark:bg-indigo-950/30" : "hover:bg-gray-50 dark:hover:bg-slate-800/50"}`}
                            >
                              <td className="p-3.5 font-bold text-gray-900 dark:text-white">
                                <div className="flex items-center gap-2">
                                  <Building2 className="w-4 h-4 text-indigo-500" />
                                  <span>{a.empresa_vinculada_nombre}</span>
                                </div>
                              </td>
                              <td className="p-3.5 font-mono font-semibold">
                                <span className="px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300 border border-blue-200">
                                  {a.cantidad_funcionarios} funcionarios
                                </span>
                              </td>
                              <td className="p-3.5 font-mono text-gray-600 dark:text-gray-300">
                                {a.cantidad_documentos} vales
                              </td>
                              <td className="p-3.5 font-mono font-black text-sm text-gray-900 dark:text-white">
                                {formatPYG(a.total_saldo_pendiente)}
                              </td>
                              <td className="p-3.5 text-right space-x-2">
                                <button
                                  onClick={() => handleSelectEmpresa(a.empresa_vinculada_nombre)}
                                  className={`py-1.5 px-3 rounded-lg text-xs font-bold transition inline-flex items-center gap-1.5 ${
                                    isSelected
                                      ? "bg-indigo-600 text-white shadow-sm"
                                      : "btn-outline text-indigo-600 dark:text-indigo-400"
                                  }`}
                                >
                                  {empresaPendingLoading && isSelected ? (
                                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                  ) : (
                                    <Users className="w-3.5 h-3.5" />
                                  )}
                                  <span>{isSelected ? "Ocultar Nómina" : "Ver Nómina"}</span>
                                </button>
                                <button
                                  onClick={() => api.accountsReceivable.downloadExtractosEmpresaPdf(a.empresa_vinculada_nombre, remitPeriodo, remitFechaCorte)}
                                  className="py-1.5 px-2.5 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 text-xs font-bold transition inline-flex items-center gap-1"
                                  title="Descargar Extractos Masivos de Funcionarios con Talón de Conformidad"
                                >
                                  <FileDown className="w-3.5 h-3.5" />
                                  <span>Extractos (PDF)</span>
                                </button>
                                <button
                                  onClick={() => handleOpenRemitModalForEmpresa(a.empresa_vinculada_nombre)}
                                  className="py-1.5 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-xs transition inline-flex items-center gap-1 shadow-sm"
                                  title="Cerrar período, transferir deuda a la empresa y liberar línea del funcionario"
                                >
                                  <Send className="w-3.5 h-3.5" />
                                  <span>Remitir a Empresa</span>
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

              {/* Panel Drilldown: Nómina y Vales de la Empresa Seleccionada */}
              {selectedEmpresa && (
                <div id="nomina-drilldown-panel" className="card p-5 border-2 border-indigo-200 dark:border-indigo-900/60 bg-white dark:bg-slate-900 space-y-4 shadow-xl animate-in fade-in slide-in-from-top-2 duration-200">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-gray-100 dark:border-gray-800">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-[10px] font-extrabold uppercase px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                          PERÍODO EN CURSO
                        </span>
                        <h4 className="text-base font-extrabold text-gray-900 dark:text-white">
                          Nómina de Descuento: {selectedEmpresa}
                        </h4>
                      </div>
                      <p className="text-xs text-gray-500 mt-0.5">
                        Vales y compras a crédito emitidos hasta la fecha de corte ({remitFechaCorte}) para descuento en el corte {remitPeriodo}.
                      </p>
                    </div>

                    <div className="flex items-center gap-2 flex-wrap">
                      <div className="flex items-center gap-1.5 bg-slate-100 dark:bg-slate-800 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-xs">
                        <Calendar className="w-3.5 h-3.5 text-indigo-500" />
                        <span className="font-bold text-gray-500 text-[11px]">Fecha Tope:</span>
                        <input
                          type="date"
                          className="bg-transparent font-bold text-gray-900 dark:text-white text-xs border-0 p-0 focus:ring-0 cursor-pointer"
                          value={remitFechaCorte}
                          onChange={(e) => handleRemitFechaCorteChange(e.target.value)}
                          title="Filtrar comprobantes emitidos hasta esta fecha de corte"
                        />
                      </div>
                      <button
                        onClick={() => api.accountsReceivable.downloadConsolidadoEmpresaPdf(selectedEmpresa, remitPeriodo, remitFechaCorte)}
                        className="btn-outline text-xs flex items-center gap-1.5 font-bold border-indigo-300 text-indigo-700 dark:text-indigo-300 bg-indigo-50/50 dark:bg-indigo-950/30 hover:bg-indigo-100 dark:hover:bg-indigo-900/50"
                        title="Descargar Planilla Consolidada con cuadro totalizador y espacio para firmas de RRHH / Supermercado"
                      >
                        <Printer className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                        <span>Planilla Consolidada con Firmas (PDF)</span>
                      </button>
                      <button
                        onClick={() => api.accountsReceivable.downloadExtractosEmpresaPdf(selectedEmpresa, remitPeriodo, remitFechaCorte)}
                        className="btn-outline text-xs flex items-center gap-1.5 font-bold"
                      >
                        <FileDown className="w-4 h-4 text-indigo-500" />
                        <span>Extractos Masivos (PDF)</span>
                      </button>
                      <button
                        onClick={() => handleOpenRemitModalForEmpresa(selectedEmpresa)}
                        className="btn-primary bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center gap-1.5 shadow-sm"
                      >
                        <Send className="w-4 h-4" />
                        <span>Generar Corte y Remitir</span>
                      </button>
                      <button
                        onClick={() => { setSelectedEmpresa(""); setEmpresaPending(null) }}
                        className="p-2 rounded-xl text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-800 transition"
                        title="Cerrar panel de nómina"
                      >
                        <X className="w-4 h-4" />
                      </button>
                    </div>
                  </div>

                  {empresaPendingLoading ? (
                    <div className="flex justify-center py-8"><Loader2 className="w-6 h-6 animate-spin text-primary" /></div>
                  ) : !empresaPending || !empresaPending.funcionarios || empresaPending.funcionarios.length === 0 ? (
                    <div className="text-center py-6 text-gray-400 text-xs">No hay documentos pendientes de remisión para esta empresa.</div>
                  ) : (
                    <div className="space-y-3">
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                        <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700">
                          <span className="text-[10px] font-bold text-gray-400 uppercase">Total Funcionarios</span>
                          <p className="text-lg font-black font-mono text-gray-900 dark:text-white">
                            {empresaPending.total_funcionarios ?? empresaPending.cantidad_funcionarios ?? empresaPending.funcionarios?.length ?? 0}
                          </p>
                        </div>
                        <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700">
                          <span className="text-[10px] font-bold text-gray-400 uppercase">Vales / Facturas</span>
                          <p className="text-lg font-black font-mono text-gray-900 dark:text-white">
                            {empresaPending.total_documentos ?? empresaPending.cantidad_documentos ?? 0}
                          </p>
                        </div>
                        <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700">
                          <span className="text-[10px] font-bold text-gray-400 uppercase">Total a Retener</span>
                          <p className="text-lg font-black font-mono text-emerald-600 dark:text-emerald-400">
                            {formatPYG(empresaPending.total_deuda ?? 0)}
                          </p>
                        </div>
                      </div>

                      <div className="divide-y divide-gray-100 dark:divide-gray-800 border rounded-xl overflow-hidden">
                        {[...empresaPending.funcionarios]
                          .sort((a: any, b: any) => (a.customer_name || a.customer_nombre || "").localeCompare(b.customer_name || b.customer_nombre || ""))
                          .map((f: any, i: number) => (
                          <div key={i} className="p-3.5 hover:bg-gray-50 dark:hover:bg-slate-800/40 transition flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
                            <div>
                              <div className="flex items-center gap-2 flex-wrap">
                                <span className="font-extrabold text-gray-900 dark:text-white">
                                  {f.customer_name || f.customer_nombre || "Funcionario"}
                                </span>
                                {(f.customer_ruc || f.ci_numero) && (
                                  <span className="font-mono text-gray-400 text-[11px]">
                                    CI/RUC: {f.customer_ruc || f.ci_numero}
                                  </span>
                                )}
                                {f.limite_credito > 0 && (
                                  <span className="text-[10px] px-2 py-0.5 rounded bg-blue-50 dark:bg-blue-950 text-blue-700 dark:text-blue-300 font-bold border border-blue-200 dark:border-blue-900">
                                    Línea: {formatPYG(f.limite_credito)}
                                  </span>
                                )}
                              </div>
                              <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                                {f.documentos?.slice()
                                  .sort((a: any, b: any) => String(a.fecha_emision || "").localeCompare(String(b.fecha_emision || "")))
                                  .map((d: any, di: number) => (
                                  <span key={di} className="px-2 py-0.5 rounded bg-gray-100 dark:bg-slate-800 font-mono text-[10px] text-gray-700 dark:text-gray-300 border border-gray-200 dark:border-slate-700">
                                    📄 {d.numero_documento}: {formatPYG(d.saldo_pendiente)}
                                  </span>
                                ))}
                              </div>
                            </div>
                            <div className="flex items-center gap-3 self-end sm:self-auto shrink-0">
                              <span className="text-gray-400 text-[11px]">{f.documentos?.length || 0} compras</span>
                              <span className="font-mono font-black text-sm text-gray-900 dark:text-white">
                                {formatPYG(f.saldo_total ?? f.total_saldo ?? 0)}
                              </span>
                              <button
                                onClick={() => openPaymentModal(f.customer_id, {
                                  razon_social: f.customer_name || f.customer_nombre,
                                  ruc: f.customer_ruc,
                                  empresa_vinculada: selectedEmpresa,
                                })}
                                className="btn-outline py-1 px-2.5 text-xs text-emerald-600 dark:text-emerald-400 border-emerald-300 hover:bg-emerald-50 dark:hover:bg-emerald-950 font-bold"
                                title="Registrar cobro individual anticipado"
                              >
                                Cobro Anticipado
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Historial de Remisiones y Lotes Emitidos a Empresas */}
              <div className="card p-0 overflow-hidden">
                <div className="p-4 border-b border-gray-100 dark:border-gray-800 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                  <div>
                    <h3 className="text-sm font-bold text-gray-900 dark:text-white flex items-center gap-2">
                      <FileCheck className="w-4 h-4 text-emerald-500" />
                      Historial de Remisiones & Deuda Corporativa de Empresas
                    </h3>
                    <p className="text-xs text-gray-500">Lotes formalmente remitidos a las empresas vinculadas. Al cobrar el lote, ingresa a tesorería y cancela la deuda corporativa.</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
                    {/* Filtros rápidos: Todos, Pendientes, Pagados */}
                    <div className="inline-flex rounded-lg border border-gray-200 dark:border-gray-700 p-0.5 bg-gray-50 dark:bg-gray-800 text-xs font-semibold">
                      <button
                        type="button"
                        onClick={() => setRemissionsFilter("todos")}
                        className={`px-2.5 py-1 rounded-md transition ${
                          remissionsFilter === "todos"
                            ? "bg-white dark:bg-gray-700 text-gray-900 dark:text-white shadow-2xs font-bold"
                            : "text-gray-500 hover:text-gray-900 dark:hover:text-white"
                        }`}
                      >
                        Todas ({remissionsCounts.total})
                      </button>
                      <button
                        type="button"
                        onClick={() => setRemissionsFilter("pendientes")}
                        className={`px-2.5 py-1 rounded-md transition inline-flex items-center gap-1 ${
                          remissionsFilter === "pendientes"
                            ? "bg-amber-500 text-white shadow-2xs font-bold"
                            : "text-amber-600 dark:text-amber-400 hover:text-amber-700"
                        }`}
                      >
                        <span className="w-1.5 h-1.5 rounded-full bg-current"></span>
                        Pendientes ({remissionsCounts.pendientes})
                      </button>
                      <button
                        type="button"
                        onClick={() => setRemissionsFilter("pagados")}
                        className={`px-2.5 py-1 rounded-md transition inline-flex items-center gap-1 ${
                          remissionsFilter === "pagados"
                            ? "bg-emerald-600 text-white shadow-2xs font-bold"
                            : "text-emerald-600 dark:text-emerald-400 hover:text-emerald-700"
                        }`}
                      >
                        <span className="w-1.5 h-1.5 rounded-full bg-current"></span>
                        Canceladas ({remissionsCounts.pagados})
                      </button>
                    </div>

                    {/* Selector de Orden */}
                    <div className="flex items-center gap-1.5 bg-gray-50 dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg px-2.5 py-1 text-xs">
                      <ArrowUpDown className="w-3.5 h-3.5 text-gray-500" />
                      <span className="text-gray-400 text-[11px] font-medium hidden md:inline">Ordenar:</span>
                      <select
                        value={remissionsSortOrder}
                        onChange={(e) => setRemissionsSortOrder(e.target.value as any)}
                        className="bg-transparent border-0 p-0 text-xs font-bold text-gray-700 dark:text-gray-200 focus:ring-0 cursor-pointer"
                      >
                        <option value="pendientes_primero">Pendientes primero</option>
                        <option value="recientes">Más recientes</option>
                        <option value="antiguos">Más antiguos</option>
                        <option value="mayor_monto">Mayor monto</option>
                      </select>
                    </div>
                  </div>
                </div>

                {remissionsLoading ? (
                  <div className="flex justify-center py-12"><Loader2 className="w-6 h-6 animate-spin text-primary" /></div>
                ) : filteredAndSortedRemissions.length === 0 ? (
                  <div className="text-center py-10 text-gray-400 text-xs">
                    {remissions.length === 0
                      ? "No hay remisiones registradas en el historial."
                      : "No hay remisiones que coincidan con el filtro seleccionado."}
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="bg-gray-50 dark:bg-slate-800/80 text-[11px] font-bold text-gray-500 uppercase tracking-wider border-b border-gray-100 dark:border-gray-700">
                          <th className="p-3.5 whitespace-nowrap">N° Remisión</th>
                          <th className="p-3.5 whitespace-nowrap">Empresa Vinculada</th>
                          <th className="p-3.5 whitespace-nowrap">Período</th>
                          <th className="p-3.5 whitespace-nowrap">Fecha Emisión</th>
                          <th className="p-3.5 whitespace-nowrap">Funcionarios</th>
                          <th className="p-3.5 whitespace-nowrap">Total Remitido</th>
                          <th className="p-3.5 whitespace-nowrap">Saldo Pendiente</th>
                          <th className="p-3.5 whitespace-nowrap">Estado</th>
                          <th className="p-3.5 text-right whitespace-nowrap">Acciones</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                        {filteredAndSortedRemissions.map((r) => {
                          const isPagado = r.estado === "PAGADO"
                          return (
                            <tr key={r.id} className="hover:bg-gray-50 dark:hover:bg-slate-800/50 transition-colors">
                              <td className="p-3.5 font-mono font-black text-indigo-600 dark:text-indigo-400 whitespace-nowrap">
                                {r.numero_remision}
                              </td>
                              <td className="p-3.5 font-bold text-gray-900 dark:text-white whitespace-nowrap">
                                {r.empresa_vinculada_nombre}
                              </td>
                              <td className="p-3.5 font-mono font-semibold whitespace-nowrap">
                                {r.periodo_mes}
                              </td>
                              <td className="p-3.5 text-gray-500 font-mono text-[11px] whitespace-nowrap">
                                {r.created_at ? new Date(r.created_at).toLocaleDateString("es-PY") : "—"}
                              </td>
                              <td className="p-3.5 font-mono whitespace-nowrap">
                                {r.cantidad_funcionarios} socios
                              </td>
                              <td className="p-3.5 font-mono font-bold text-gray-900 dark:text-white whitespace-nowrap">
                                {formatPYG(r.monto_total)}
                              </td>
                              <td className="p-3.5 font-mono font-black text-amber-600 dark:text-amber-400 whitespace-nowrap">
                                {formatPYG(r.saldo_pendiente)}
                              </td>
                              <td className="p-3.5 whitespace-nowrap">
                                <span className={`text-[10px] font-bold px-2.5 py-0.5 rounded-full whitespace-nowrap inline-block ${
                                  r.estado === "PAGADO"
                                    ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300 border border-emerald-200"
                                    : r.estado === "PAGADO_PARCIAL"
                                    ? "bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300 border border-blue-200"
                                    : r.estado === "ANULADO"
                                    ? "bg-rose-50 text-rose-700 dark:bg-rose-900/30 dark:text-rose-300 border border-rose-200 line-through"
                                    : "bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300 border border-amber-200"
                                }`}>
                                  {r.estado === "PAGADO" ? "Cancelado" : r.estado === "PAGADO_PARCIAL" ? "Pago Parcial" : r.estado === "ANULADO" ? "Anulado" : "Pendiente Pago"}
                                </span>
                              </td>
                              <td className="p-3.5 text-right space-x-1.5 whitespace-nowrap">
                                <button
                                  onClick={() => api.accountsReceivable.downloadRemisionPdf(r.id, r.numero_remision)}
                                  className="p-1.5 px-2 rounded-lg border border-indigo-200 dark:border-indigo-800 bg-indigo-50/50 dark:bg-indigo-950/30 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-100 dark:hover:bg-indigo-900/50 inline-flex items-center gap-1 text-[11px] font-bold shadow-2xs transition"
                                  title="Reimprimir Resumen Consolidado Nómina A4 con Acta de Recepción y Firmas"
                                >
                                  <Printer className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
                                  <span>Consolidado</span>
                                </button>

                                <button
                                  onClick={() => api.accountsReceivable.downloadRemisionExtractosPdf(r.id, r.numero_remision)}
                                  className="p-1.5 px-2 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 inline-flex items-center gap-1 text-[11px] font-semibold transition"
                                  title="Descargar Extractos Masivos por Funcionario (PDF) de este lote emitido"
                                >
                                  <FileDown className="w-3.5 h-3.5 text-slate-500" />
                                  <span>Extractos</span>
                                </button>

                                {(r.estado === "PAGADO" || r.estado === "PAGADO_PARCIAL") && (
                                  <>
                                    <button
                                      onClick={() => api.accountsReceivable.downloadRemisionReciboPdf(r.id, r.numero_remision)}
                                      className="p-1.5 px-2 rounded-lg border border-emerald-300 dark:border-emerald-700 bg-emerald-50/50 dark:bg-emerald-950/30 text-emerald-700 dark:text-emerald-300 hover:bg-emerald-100 dark:hover:bg-emerald-900/50 inline-flex items-center gap-1 text-[11px] font-bold shadow-2xs transition"
                                      title="Descargar / Reimprimir Recibo Oficial de Cobranza Corporativo (REC-CORP)"
                                    >
                                      <FileCheck className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                                      <span>Recibo</span>
                                    </button>
                                    <button
                                      onClick={() => api.accountsReceivable.downloadRemisionRecibosIndividualesPdf(r.id, r.numero_remision)}
                                      className="p-1.5 px-2 rounded-lg border border-teal-300 dark:border-teal-700 bg-teal-50/50 dark:bg-teal-950/30 text-teal-700 dark:text-teal-300 hover:bg-teal-100 dark:hover:bg-teal-900/50 inline-flex items-center gap-1 text-[11px] font-bold shadow-2xs transition"
                                      title="Descargar PDF Consolidado de Recibos Individuales por Funcionario (Finiquito)"
                                    >
                                      <FileDown className="w-3.5 h-3.5 text-teal-600 dark:text-teal-400" />
                                      <span>Recibos Ind.</span>
                                    </button>
                                  </>
                                )}

                                {r.estado !== "PAGADO" && r.estado !== "ANULADO" && (
                                  <button
                                    onClick={() => {
                                      setShowPayRemissionModal(r)
                                      setPayRemChequesList([])
                                      setPayRemForm({
                                        monto: Number(r.saldo_pendiente || 0),
                                        forma_pago: "transferencia",
                                        bank_account_id: bankAccounts.length > 0 ? bankAccounts[0].id : "",
                                        referencia: "",
                                        fecha_pago: getTodayAsuncion(),
                                        notas: "",
                                        numero_cheque: "",
                                        banco_cheque: "BANCO CONTINENTAL",
                                        es_cheque_diferido: false,
                                        fecha_cheque_emision: getTodayAsuncion(),
                                        fecha_cheque_cobro: getTodayAsuncion(),
                                        titular_cheque: r.empresa_vinculada_nombre || "",
                                        monto_pyg: 0,
                                        monto_brl: 0,
                                        monto_usd: 0,
                                        tasa_brl: 0,
                                        tasa_usd: 0,
                                        monto_transferencia: 0,
                                        fecha_transferencia: getTodayAsuncion(),
                                        referencia_transferencia: "",
                                        monto_deposito: 0,
                                        referencia_deposito: "",
                                        monto_cheque: 0,
                                        monto_tarjeta_debito: 0,
                                        voucher_tarjeta_debito: "",
                                        monto_tarjeta_credito: 0,
                                        voucher_tarjeta_credito: "",
                                        monto_qr: 0,
                                        referencia_qr: "",
                                        monto_pix: 0,
                                        referencia_pix: "",
                                        aplica_retencion: false,
                                        monto_retencion: 0,
                                        retencion_numero_comprobante: "",
                                        retencion_fecha: getTodayAsuncion(),
                                        retencion_porcentaje: 30,
                                      })
                                    }}
                                    className="p-1.5 px-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] inline-flex items-center gap-1 font-bold shadow-2xs transition"
                                    title="Registrar pago de la empresa en tesorería"
                                  >
                                    <DollarSign className="w-3.5 h-3.5" />
                                    <span>{r.estado === "PAGADO_PARCIAL" ? "Cobrar Saldo" : "Cobrar"}</span>
                                  </button>
                                )}

                                {(r.estado === "PAGADO" || r.estado === "PAGADO_PARCIAL") && (
                                  <button
                                    onClick={() => {
                                      setRevertRemissionModal(r)
                                      setRevertMotivo("")
                                    }}
                                    className="p-1.5 px-2 rounded-lg border border-amber-300 dark:border-amber-700 text-amber-700 dark:text-amber-400 hover:bg-amber-50 dark:hover:bg-amber-950/40 inline-flex items-center gap-1 text-[11px] font-semibold transition"
                                    title="Revertir cobro: descuenta de tesorería y reabre los comprobantes"
                                  >
                                    <RotateCcw className="w-3.5 h-3.5" />
                                    <span>Revertir</span>
                                  </button>
                                )}

                                {r.estado === "REMITIDO" && (
                                  <>
                                    <button
                                      onClick={() => handleOpenEditRemission(r)}
                                      className="p-1.5 px-2 rounded-lg border border-blue-200 dark:border-blue-800 text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950/40 inline-flex items-center gap-1 text-[11px] font-bold transition"
                                      title="Editar datos, período, observaciones o comprobantes del remito"
                                    >
                                      <Pencil className="w-3.5 h-3.5" />
                                      <span>Editar</span>
                                    </button>

                                    <button
                                      onClick={() => {
                                        setCancelRemissionModal(r)
                                        setCancelMotivo("")
                                      }}
                                      className="p-1.5 px-2 rounded-lg border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/40 inline-flex items-center gap-1 text-[11px] font-semibold transition"
                                      title="Anular remisión y devolver comprobantes a pendientes"
                                    >
                                      <Ban className="w-3.5 h-3.5" />
                                      <span>Anular</span>
                                    </button>
                                  </>
                                )}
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

          {/* 🏢 TAB: CONSUMO INTERNO (GRUPO SANTA TERESA E.A.S.) */}
          {tab === "consumo_interno" && (
            <div className="space-y-6">
              {/* Header Luxury Command Deck */}
              <div className="card p-5 bg-gradient-to-r from-purple-950 via-slate-900 to-indigo-950 text-white border border-purple-500/20 shadow-xl rounded-2xl">
                <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="px-2.5 py-0.5 rounded-full bg-purple-500/20 text-purple-300 border border-purple-500/30 text-[10px] font-black tracking-widest uppercase">
                        AUTOCONSUMO & INSUMOS INTERNOS
                      </span>
                      <span className="px-2 py-0.5 rounded-md bg-purple-900/50 text-purple-200 text-[10px] font-mono font-bold">
                        RUC 80150377-9
                      </span>
                    </div>
                    <h2 className="text-xl font-black tracking-tight text-white flex items-center gap-2">
                      <Building2 className="w-5 h-5 text-purple-400" />
                      Grupo Santa Teresa E.A.S. — Consumo Interno
                    </h2>
                    <p className="text-xs text-purple-200/80 max-w-2xl leading-relaxed">
                      Facturas de mercaderías retiradas de góndola para producción de panadería, rotisería, carnicería, o insumos de salón. Al compensar una o varias facturas, se salda la cuenta por cobrar y se traslada automáticamente el costo a <b>Materia Prima (CMV)</b> o <b>Gasto Operativo (OPEX)</b> sin mover dinero físico.
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      onClick={fetchInternalDocs}
                      disabled={internalLoading}
                      className="px-3 py-2 rounded-xl bg-purple-900/40 hover:bg-purple-900/60 text-purple-200 border border-purple-700/50 text-xs font-bold transition flex items-center gap-1.5 shadow-sm"
                      title="Refrescar lista de facturas"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${internalLoading ? "animate-spin" : ""}`} />
                      <span>Actualizar</span>
                    </button>
                    {selectedInternalDocs.length > 0 && (
                      <button
                        onClick={handleOpenCompensateBatch}
                        className="px-4 py-2 rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white text-xs font-black transition flex items-center gap-2 shadow-lg shadow-purple-950/50 active:scale-95 cursor-pointer"
                      >
                        <RotateCcw className="w-4 h-4" />
                        <span>Compensar Lote ({selectedInternalDocs.length}) · {formatPYG(totalSelectedInternalMonto)}</span>
                      </button>
                    )}
                  </div>
                </div>

                {/* Métricas rápidas */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-5 mt-4 border-t border-purple-800/30">
                  <div className="p-3 bg-purple-900/30 rounded-xl border border-purple-700/30">
                    <span className="text-[11px] font-bold text-purple-300 block uppercase">Pendientes de Compensar</span>
                    <span className="text-2xl font-black font-mono text-amber-300 mt-1 block">
                      {formatPYG(internalPendingDocs.reduce((acc, d) => acc + (d.saldo_pendiente || 0), 0))}
                    </span>
                    <span className="text-[10px] text-purple-300/80 mt-0.5 block">{internalPendingDocs.length} facturas emitidas por cobrar</span>
                  </div>

                  <div className="p-3 bg-purple-900/30 rounded-xl border border-purple-700/30">
                    <span className="text-[11px] font-bold text-purple-300 block uppercase">Compensadas / Saldadas</span>
                    <span className="text-2xl font-black font-mono text-emerald-400 mt-1 block">
                      {formatPYG(internalDocs.filter(d => d.estado === "pagado").reduce((acc, d) => acc + (d.monto_original || 0), 0))}
                    </span>
                    <span className="text-[10px] text-purple-300/80 mt-0.5 block">{internalDocs.filter(d => d.estado === "pagado").length} facturas imputadas a costos</span>
                  </div>

                  <div className="p-3 bg-purple-900/30 rounded-xl border border-purple-700/30">
                    <span className="text-[11px] font-bold text-purple-300 block uppercase">Total Histórico Registrado</span>
                    <span className="text-2xl font-black font-mono text-purple-200 mt-1 block">
                      {formatPYG(internalDocs.reduce((acc, d) => acc + (d.monto_original || 0), 0))}
                    </span>
                    <span className="text-[10px] text-purple-300/80 mt-0.5 block">{internalDocs.length} facturas totales en el ejercicio</span>
                  </div>
                </div>
              </div>

              {/* Filtros y Barra de Acciones */}
              <div className="card p-4 space-y-3">
                <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
                  <div className="flex items-center gap-2 flex-1 max-w-md">
                    <div className="relative flex-1">
                      <Search className="w-4 h-4 absolute left-3 top-3 text-gray-400" />
                      <input
                        type="text"
                        placeholder="Buscar por N° factura o fecha (ej: 001-015-...)"
                        value={internalSearch}
                        onChange={e => setInternalSearch(e.target.value)}
                        className="input-field pl-9 w-full text-xs"
                      />
                      {internalSearch && (
                        <button onClick={() => setInternalSearch("")} className="absolute right-3 top-3 text-gray-400 hover:text-gray-600">
                          <X className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>

                    <div className="flex items-center rounded-xl bg-gray-100 dark:bg-slate-800 p-1 border border-gray-200 dark:border-slate-700 text-xs font-semibold">
                      {(["pendiente", "pagado", "todos"] as const).map(st => (
                        <button
                          key={st}
                          onClick={() => setInternalFilterStatus(st)}
                          className={`px-3 py-1.5 rounded-lg transition capitalize ${
                            internalFilterStatus === st
                              ? "bg-white dark:bg-slate-900 text-purple-700 dark:text-purple-300 shadow-xs font-bold"
                              : "text-gray-500 hover:text-gray-900 dark:hover:text-white"
                          }`}
                        >
                          {st === "pendiente" ? "Pendientes" : st === "pagado" ? "Compensadas" : "Todas"}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="flex items-center gap-2 self-end sm:self-auto">
                    <button
                      type="button"
                      onClick={handleToggleAllInternal}
                      className="btn-outline text-xs py-1.5 px-3 flex items-center gap-1.5 font-bold cursor-pointer"
                    >
                      {internalPendingDocs.length > 0 && internalPendingDocs.every(d => selectedInternalDocIds[d.id]) ? (
                        <>
                          <CheckSquare className="w-4 h-4 text-purple-600" />
                          <span>Deseleccionar Todas</span>
                        </>
                      ) : (
                        <>
                          <Square className="w-4 h-4 text-gray-400" />
                          <span>Seleccionar Todas las Pendientes ({internalPendingDocs.length})</span>
                        </>
                      )}
                    </button>
                  </div>
                </div>

                {/* Barra Flotante de Selección */}
                {selectedInternalDocs.length > 0 && (
                  <div className="p-3 bg-purple-50 dark:bg-purple-950/40 border border-purple-200 dark:border-purple-800/60 rounded-xl flex items-center justify-between gap-3 text-xs animate-in fade-in">
                    <div className="flex items-center gap-2">
                      <span className="font-extrabold text-purple-900 dark:text-purple-200">
                        {selectedInternalDocs.length} factura(s) seleccionada(s)
                      </span>
                      <span className="text-gray-400">•</span>
                      <span className="font-mono font-black text-purple-700 dark:text-purple-300">
                        Total: {formatPYG(totalSelectedInternalMonto)}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setSelectedInternalDocIds({})}
                        className="text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 font-semibold px-2 py-1 cursor-pointer"
                      >
                        Limpiar selección
                      </button>
                      <button
                        type="button"
                        onClick={handleOpenCompensateBatch}
                        className="py-1.5 px-3 rounded-lg bg-purple-600 hover:bg-purple-700 text-white font-extrabold flex items-center gap-1.5 shadow-sm transition active:scale-95 cursor-pointer"
                      >
                        <RotateCcw className="w-3.5 h-3.5" />
                        <span>Compensar Selección</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* Tabla de Facturas de Santa Teresa */}
              <div className="card p-0 overflow-hidden shadow-sm">
                {internalLoading ? (
                  <div className="py-20 text-center text-gray-400 flex flex-col items-center gap-2">
                    <Loader2 className="w-6 h-6 animate-spin text-purple-600" />
                    <span className="text-xs">Cargando facturas de consumo interno...</span>
                  </div>
                ) : filteredInternalDocs.length === 0 ? (
                  <div className="py-16 text-center text-gray-400 space-y-2">
                    <CheckCircle2 className="w-10 h-10 mx-auto text-gray-300 dark:text-gray-600" />
                    <p className="text-sm font-bold text-gray-700 dark:text-gray-300">No se encontraron facturas para este filtro</p>
                    <p className="text-xs text-gray-400">Las facturas emitidas a Grupo Santa Teresa E.A.S. en caja aparecerán automáticamente aquí.</p>
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-gray-50 dark:bg-slate-800/60 border-b border-gray-200 dark:border-slate-700 font-bold text-gray-600 dark:text-gray-300">
                        <tr>
                          <th className="p-3.5 w-10 text-center">
                            <span className="sr-only">Seleccionar</span>
                          </th>
                          <th className="p-3.5">Fecha</th>
                          <th className="p-3.5">N° Factura</th>
                          <th className="p-3.5">Entidad / Razón Social</th>
                          <th className="p-3.5 text-right">Monto Original</th>
                          <th className="p-3.5 text-right">Saldo a Compensar</th>
                          <th className="p-3.5 text-center">Estado</th>
                          <th className="p-3.5 text-right">Acción</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100 dark:divide-slate-800">
                        {filteredInternalDocs.map(d => {
                          const isPend = d.estado === "pendiente"
                          const isSelected = !!selectedInternalDocIds[d.id]
                          return (
                            <tr
                              key={d.id}
                              className={`transition hover:bg-purple-50/40 dark:hover:bg-purple-950/20 ${
                                isSelected ? "bg-purple-50/80 dark:bg-purple-950/40 font-medium" : ""
                              }`}
                            >
                              <td className="p-3.5 text-center" onClick={e => e.stopPropagation()}>
                                {isPend ? (
                                  <input
                                    type="checkbox"
                                    checked={isSelected}
                                    onChange={e => {
                                      setSelectedInternalDocIds(prev => ({
                                        ...prev,
                                        [d.id]: e.target.checked,
                                      }))
                                    }}
                                    className="rounded border-gray-300 text-purple-600 focus:ring-purple-500 cursor-pointer"
                                  />
                                ) : (
                                  <Check className="w-3.5 h-3.5 text-emerald-500 mx-auto" />
                                )}
                              </td>
                              <td className="p-3.5 font-medium whitespace-nowrap">
                                {d.fecha_emision ? formatDate(d.fecha_emision) : "—"}
                              </td>
                              <td className="p-3.5 font-mono font-bold text-gray-900 dark:text-white whitespace-nowrap">
                                {d.numero_documento}
                              </td>
                              <td className="p-3.5 text-gray-600 dark:text-gray-300">
                                <div>
                                  <span className="font-semibold text-gray-900 dark:text-white block">{d.customer_name || "Grupo Santa Teresa E.A.S."}</span>
                                  <span className="text-[11px] text-gray-400 font-mono">RUC: {d.customer_ruc || "80150377-9"}</span>
                                </div>
                              </td>
                              <td className="p-3.5 text-right font-mono text-gray-600 dark:text-gray-300 whitespace-nowrap">
                                {formatPYG(d.monto_original)}
                              </td>
                              <td className="p-3.5 text-right font-mono font-black text-gray-900 dark:text-white whitespace-nowrap">
                                {formatPYG(d.saldo_pendiente)}
                              </td>
                              <td className="p-3.5 text-center whitespace-nowrap">
                                <span className={`px-2.5 py-1 rounded-full text-[10px] font-bold ${
                                  d.estado === "pagado"
                                    ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-300 border border-emerald-300/40"
                                    : "bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300 border border-amber-300/40"
                                }`}>
                                  {d.estado === "pagado" ? "Compensada" : "Pendiente de Compensar"}
                                </span>
                              </td>
                              <td className="p-3.5 text-right whitespace-nowrap">
                                <div className="flex items-center justify-end gap-1.5">
                                  <button
                                    onClick={() => openInvoice(d)}
                                    className="btn-outline py-1 px-2.5 text-xs flex items-center gap-1 cursor-pointer"
                                    title="Ver los productos retirados de góndola"
                                  >
                                    <Eye className="w-3.5 h-3.5" /> Detalle
                                  </button>
                                  {isPend && (
                                    <button
                                      type="button"
                                      onClick={() => handleOpenCompensateSingle(d)}
                                      className="py-1 px-2.5 text-xs rounded-lg font-bold bg-purple-600 hover:bg-purple-700 text-white flex items-center gap-1 transition shadow-xs active:scale-95 cursor-pointer"
                                      title="Compensar esta factura a Gastos de Producción / OPEX"
                                    >
                                      <RotateCcw className="w-3 h-3" /> Compensar
                                    </button>
                                  )}
                                </div>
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

          {/* TAB 5: CENTRO DE REPORTES EJECUTIVOS */}
          {tab === "reportes" && (
            <div className="space-y-6">
              {/* Header de la Pestaña */}
              <div className="card p-5 bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 text-white border border-indigo-500/20 shadow-xl">
                <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div>
                    <span className="px-2.5 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-500/30 text-[10px] font-black tracking-widest uppercase">
                      CATÁLOGO EJECUTIVO DE REPORTES & EXPORTACIONES
                    </span>
                    <h2 className="text-xl font-black tracking-tight text-white mt-1 flex items-center gap-2">
                      <Layers className="w-5 h-5 text-indigo-400" />
                      Centro de Reportes de Cuentas por Cobrar & Convenios
                    </h2>
                    <p className="text-xs text-slate-300 mt-1">
                      Generación directa en PDF institucional de Extra Supermercado y planillas Excel. Aplicá filtros específicos por cada necesidad de auditoría o cobranza.
                    </p>
                  </div>
                </div>
              </div>

              {/* Grid de las 6 Tarjetas Ejecutivas */}
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
                {/* TARJETA 1: Deuda Detallada */}
                <div className="card p-5 flex flex-col justify-between border-t-4 border-t-emerald-500 shadow-md hover:shadow-lg transition">
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-black tracking-wider uppercase px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                        AUDITORÍA & COBRANZAS
                      </span>
                      <FileText className="w-5 h-5 text-emerald-600" />
                    </div>
                    <div>
                      <h4 className="text-base font-extrabold text-gray-900 dark:text-white">
                        Deuda Detallada por Factura (PDF)
                      </h4>
                      <p className="text-xs text-gray-500 mt-1">
                        Reporte pormenorizado factura por factura con desglose de ítems, fechas de vencimiento, días de mora calculados y estética oficial idéntica al Arqueo de Caja.
                      </p>
                    </div>

                    <div className="p-3 bg-gray-50 dark:bg-slate-800/70 rounded-xl space-y-2.5 border border-gray-100 dark:border-gray-700/60 text-xs">
                      {/* Cliente */}
                      <div>
                        <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">Cliente (Opcional)</label>
                        {reportCustomerId ? (
                          <div className="input-field text-xs flex items-center justify-between bg-emerald-50 dark:bg-emerald-950/40 border-emerald-300 dark:border-emerald-800">
                            <span className="font-bold text-emerald-800 dark:text-emerald-300 truncate">
                              👤 {reportCustomerName}
                            </span>
                            <button
                              onClick={() => {
                                setReportCustomerId("")
                                setReportCustomerName("")
                                setCustomerSearchInput("")
                              }}
                              className="text-gray-400 hover:text-rose-500 p-0.5"
                              title="Quitar filtro de cliente"
                            >
                              <X className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        ) : (
                          <div className="relative">
                            <input
                              type="text"
                              placeholder="Todos los clientes (escribí para buscar)..."
                              className="input-field text-xs py-1.5"
                              value={customerSearchInput}
                              onChange={e => {
                                setCustomerSearchInput(e.target.value)
                              }}
                            />
                            {customerSearchLoading && (
                              <Loader2 className="w-3.5 h-3.5 animate-spin absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400" />
                            )}
                            {customerSearchResults.length > 0 && (
                              <div className="absolute z-20 left-0 right-0 mt-1 max-h-40 overflow-y-auto bg-white dark:bg-slate-800 border border-gray-200 dark:border-slate-700 rounded-lg shadow-lg">
                                {customerSearchResults.map(c => (
                                  <div
                                    key={c.id}
                                    onClick={() => {
                                      setReportCustomerId(c.id)
                                      setReportCustomerName(c.razon_social)
                                      setCustomerSearchResults([])
                                      setCustomerSearchInput("")
                                    }}
                                    className="p-2 hover:bg-gray-100 dark:hover:bg-slate-700 cursor-pointer text-xs font-medium flex items-center justify-between"
                                  >
                                    <div>
                                      <span>{c.razon_social}</span>
                                      {c.empresa_vinculada_nombre && (
                                        <div className="mt-0.5">
                                          <span className="inline-flex items-center gap-1 px-1.5 py-0.2 rounded text-[10px] font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800">
                                            <Building2 className="w-2.5 h-2.5 text-indigo-500" />
                                            {c.empresa_vinculada_nombre}
                                          </span>
                                        </div>
                                      )}
                                    </div>
                                    {c.ruc && <span className="text-[10px] text-gray-400 font-mono">({c.ruc})</span>}
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                      </div>

                      {/* Empresa Vinculada */}
                      <div>
                        <div className="flex items-center justify-between mb-1">
                          <label className="text-[10px] font-bold text-gray-400 uppercase">Empresa Vinculada (Opcional)</label>
                          {agreements.length > 0 && (
                            <span className="text-[10px] text-indigo-500 font-medium">{agreements.length} convenios</span>
                          )}
                        </div>
                        {reportEmpresaVinculada ? (
                          <div className="input-field text-xs flex items-center justify-between bg-indigo-50 dark:bg-indigo-950/40 border-indigo-300 dark:border-indigo-800">
                            <span className="font-bold text-indigo-800 dark:text-indigo-300 truncate">
                              🏢 {reportEmpresaVinculada}
                            </span>
                            <button
                              onClick={() => {
                                setReportEmpresaVinculada("")
                                setEmpresaSearchInput("")
                              }}
                              className="text-gray-400 hover:text-rose-500 p-0.5"
                              title="Quitar filtro de empresa"
                            >
                              <X className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        ) : (
                          <div className="relative">
                            <input
                              type="text"
                              placeholder="Todas las empresas vinculadas..."
                              className="input-field text-xs py-1.5"
                              value={empresaSearchInput}
                              onChange={e => {
                                setEmpresaSearchInput(e.target.value)
                                setEmpresaSearchOpen(true)
                              }}
                              onFocus={() => {
                                setEmpresaSearchOpen(true)
                                if (!empresaSearchInput.trim()) {
                                  api.accountsReceivable.searchEmpresasVinculadas("")
                                    .then(rows => setEmpresaSearchResults(rows))
                                    .catch(() => {})
                                }
                              }}
                            />
                            {empresaSearchLoading && (
                              <Loader2 className="w-3.5 h-3.5 animate-spin absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400" />
                            )}
                            {empresaSearchOpen && (
                              <div className="absolute z-20 left-0 right-0 mt-1 max-h-48 overflow-y-auto bg-white dark:bg-slate-800 border border-gray-200 dark:border-slate-700 rounded-lg shadow-lg">
                                {empresaSearchResults.length === 0 && agreements.length === 0 ? (
                                  <div className="p-2.5 text-xs text-gray-400 text-center">No se encontraron empresas</div>
                                ) : (
                                  (empresaSearchResults.length > 0 ? empresaSearchResults : agreements.map(a => a.empresa_vinculada_nombre)).map(nombre => (
                                    <div
                                      key={nombre}
                                      onClick={() => {
                                        setReportEmpresaVinculada(nombre)
                                        setEmpresaSearchOpen(false)
                                        setEmpresaSearchInput("")
                                      }}
                                      className="p-2 hover:bg-gray-100 dark:hover:bg-slate-700 cursor-pointer text-xs font-semibold text-gray-800 dark:text-gray-200 flex items-center gap-2"
                                    >
                                      <Building2 className="w-3.5 h-3.5 text-indigo-500 shrink-0" />
                                      <span className="truncate">{nombre}</span>
                                    </div>
                                  ))
                                )}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="pt-4 border-t border-gray-100 dark:border-gray-800 mt-4">
                    <button
                      onClick={handleDownloadDeudaDetalladaPdf}
                      className="w-full py-2.5 px-4 bg-emerald-600 hover:bg-emerald-500 text-white font-extrabold rounded-xl text-xs transition flex items-center justify-center gap-2 shadow-sm"
                    >
                      <FileText className="w-4 h-4" />
                      <span>Descargar Deuda Detallada (PDF)</span>
                    </button>
                  </div>
                </div>

                {/* TARJETA 2: Matriz Aging */}
                <div className="card p-5 flex flex-col justify-between border-t-4 border-t-indigo-500 shadow-md hover:shadow-lg transition">
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-black tracking-wider uppercase px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300">
                        ANÁLISIS DE RIESGO
                      </span>
                      <BarChart2 className="w-5 h-5 text-indigo-600" />
                    </div>
                    <div>
                      <h4 className="text-base font-extrabold text-gray-900 dark:text-white">
                        Matriz de Antigüedad / Aging
                      </h4>
                      <p className="text-xs text-gray-500 mt-1">
                        Clasificación de la cartera por baldes temporales (Al día, 1-30d, 31-60d, 61-90d, +90d) y cálculo automático del Days Sales Outstanding (DSO).
                      </p>
                    </div>

                    <div className="p-3 bg-gray-50 dark:bg-slate-800/70 rounded-xl space-y-2 border border-gray-100 dark:border-gray-700/60 text-xs">
                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">Desde</label>
                          <input type="date" className="input-field text-xs py-1" value={repAgingDesde} onChange={e => setRepAgingDesde(e.target.value)} />
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">Hasta</label>
                          <input type="date" className="input-field text-xs py-1" value={repAgingHasta} onChange={e => setRepAgingHasta(e.target.value)} />
                        </div>
                      </div>
                    </div>
                  </div>

                  <div className="pt-4 border-t border-gray-100 dark:border-gray-800 mt-4 grid grid-cols-2 gap-2">
                    <button
                      onClick={() => api.accountsReceivable.downloadAgingExcel({ fecha_desde: repAgingDesde, fecha_hasta: repAgingHasta })}
                      className="py-2.5 px-3 btn-outline text-xs font-bold flex items-center justify-center gap-1.5"
                    >
                      <FileSpreadsheet className="w-4 h-4 text-emerald-600" />
                      <span>Excel</span>
                    </button>
                    <button
                      onClick={() => api.accountsReceivable.downloadAgingPdf({ fecha_desde: repAgingDesde, fecha_hasta: repAgingHasta })}
                      className="py-2.5 px-3 bg-indigo-600 hover:bg-indigo-500 text-white font-bold rounded-xl text-xs flex items-center justify-center gap-1.5 shadow-sm"
                    >
                      <FileDown className="w-4 h-4" />
                      <span>Aging PDF</span>
                    </button>
                  </div>
                </div>

                {/* TARJETA 3: Extractos Masivos de Convenio */}
                <div className="card p-5 flex flex-col justify-between border-t-4 border-t-purple-500 shadow-md hover:shadow-lg transition">
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-black tracking-wider uppercase px-2 py-0.5 rounded bg-purple-100 text-purple-800 dark:bg-purple-950 dark:text-purple-300">
                        NÓMINAS & RRHH
                      </span>
                      <Users className="w-5 h-5 text-purple-600" />
                    </div>
                    <div>
                      <h4 className="text-base font-extrabold text-gray-900 dark:text-white">
                        Extractos Masivos para Nómina (PDF)
                      </h4>
                      <p className="text-xs text-gray-500 mt-1">
                        Legajo consolidado: genera 1 página A4 por funcionario con desglose de vales y el Talón de Conformidad de Descuento de Haberes para firma del empleado.
                      </p>
                    </div>

                    <div className="p-3 bg-gray-50 dark:bg-slate-800/70 rounded-xl space-y-2 border border-gray-100 dark:border-gray-700/60 text-xs">
                      <div>
                        <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">Empresa Vinculada</label>
                        <select
                          className="input-field text-xs py-1.5"
                          value={repEmpresaExtracto}
                          onChange={e => setRepEmpresaExtracto(e.target.value)}
                        >
                          <option value="">Seleccioná una empresa...</option>
                          {agreements.map((a, idx) => (
                            <option key={idx} value={a.empresa_vinculada_nombre}>
                              {a.empresa_vinculada_nombre} ({a.cantidad_funcionarios} func.)
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">Período (YYYY-MM)</label>
                        <input
                          type="month"
                          className="input-field text-xs py-1"
                          value={repPeriodoExtracto}
                          onChange={e => setRepPeriodoExtracto(e.target.value)}
                        />
                      </div>
                    </div>
                  </div>

                  <div className="pt-4 border-t border-gray-100 dark:border-gray-800 mt-4">
                    <button
                      onClick={() => {
                        if (!repEmpresaExtracto) {
                          toast.warning("Empresa requerida", "Seleccioná la empresa vinculada para generar sus extractos")
                          return
                        }
                        api.accountsReceivable.downloadExtractosEmpresaPdf(repEmpresaExtracto, repPeriodoExtracto)
                      }}
                      disabled={!repEmpresaExtracto}
                      className="w-full py-2.5 px-4 bg-purple-600 hover:bg-purple-500 disabled:opacity-50 text-white font-extrabold rounded-xl text-xs transition flex items-center justify-center gap-2 shadow-sm"
                    >
                      <DownloadCloud className="w-4 h-4" />
                      <span>Generar Extractos Masivos (PDF)</span>
                    </button>
                  </div>
                </div>

                {/* TARJETA 4: Resumen Consolidado de Remisión Corporativa */}
                <div className="card p-5 flex flex-col justify-between border-t-4 border-t-blue-500 shadow-md hover:shadow-lg transition">
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-black tracking-wider uppercase px-2 py-0.5 rounded bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300">
                        COBRANZA CORPORATIVA
                      </span>
                      <FileCheck className="w-5 h-5 text-blue-600" />
                    </div>
                    <div>
                      <h4 className="text-base font-extrabold text-gray-900 dark:text-white">
                        Resumen Consolidado Nómina A4 (con Acta y Firmas)
                      </h4>
                      <p className="text-xs text-gray-500 mt-1">
                        Reporte ejecutivo enviado a la empresa con el resumen consolidado de la deuda de sus personales, KPIs, cuadro de nómina y Acta de Recepción Conforme.
                      </p>
                    </div>

                    <div className="p-3 bg-gray-50 dark:bg-slate-800/70 rounded-xl space-y-2 border border-gray-100 dark:border-gray-700/60 text-xs">
                      <div>
                        <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">Lote / Remisión Generada</label>
                        <select
                          className="input-field text-xs py-1.5"
                          value={repSelectedRemissionId}
                          onChange={e => setRepSelectedRemissionId(e.target.value)}
                        >
                          <option value="">Seleccioná un lote remitido...</option>
                          {remissions.map(r => (
                            <option key={r.id} value={r.id}>
                              {r.numero_remision} - {r.empresa_vinculada_nombre} ({r.periodo_mes})
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>
                  </div>

                  <div className="pt-4 border-t border-gray-100 dark:border-gray-800 mt-4 space-y-2">
                    <button
                      onClick={() => {
                        if (!repSelectedRemissionId) {
                          toast.warning("Lote requerido", "Seleccioná un lote de remisión para descargar el resumen consolidado")
                          return
                        }
                        const found = remissions.find(r => r.id === repSelectedRemissionId)
                        api.accountsReceivable.downloadRemisionPdf(repSelectedRemissionId, found?.numero_remision)
                      }}
                      disabled={!repSelectedRemissionId}
                      className="w-full py-2.5 px-4 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white font-extrabold rounded-xl text-xs transition flex items-center justify-center gap-2 shadow-sm"
                    >
                      <Printer className="w-4 h-4" />
                      <span>Descargar Resumen Consolidado A4 (PDF)</span>
                    </button>
                    <button
                      onClick={() => {
                        if (!repSelectedRemissionId) {
                          toast.warning("Lote requerido", "Seleccioná un lote de remisión para descargar los extractos masivos")
                          return
                        }
                        const found = remissions.find(r => r.id === repSelectedRemissionId)
                        api.accountsReceivable.downloadRemisionExtractosPdf(repSelectedRemissionId, found?.numero_remision)
                      }}
                      disabled={!repSelectedRemissionId}
                      className="w-full py-2 px-3 btn-outline border-blue-200 dark:border-blue-900/60 text-blue-700 dark:text-blue-300 hover:bg-blue-50 dark:hover:bg-blue-950/40 disabled:opacity-50 font-bold rounded-xl text-xs transition flex items-center justify-center gap-2"
                    >
                      <FileDown className="w-4 h-4 text-blue-500" />
                      <span>Descargar Extractos Masivos del Lote (PDF)</span>
                    </button>
                  </div>
                </div>

                {/* TARJETA 5: Libro de Cobranzas */}
                <div className="card p-5 flex flex-col justify-between border-t-4 border-t-teal-500 shadow-md hover:shadow-lg transition">
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-black tracking-wider uppercase px-2 py-0.5 rounded bg-teal-100 text-teal-800 dark:bg-teal-950 dark:text-teal-300">
                        TESORERÍA & BÓVEDA
                      </span>
                      <Wallet className="w-5 h-5 text-teal-600" />
                    </div>
                    <div>
                      <h4 className="text-base font-extrabold text-gray-900 dark:text-white">
                        Libro de Cobranzas y Recaudación
                      </h4>
                      <p className="text-xs text-gray-500 mt-1">
                        Historial cronológico de todos los cobros asentados, detallando su canal de ingreso: Bóveda Central (efectivo), Cuentas Bancarias o Cheques.
                      </p>
                    </div>

                    <div className="p-3 bg-gray-50 dark:bg-slate-800/70 rounded-xl space-y-2 border border-gray-100 dark:border-gray-700/60 text-xs">
                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">Desde</label>
                          <input type="date" className="input-field text-xs py-1" value={repCobranzasDesde} onChange={e => setRepCobranzasDesde(e.target.value)} />
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-gray-400 uppercase block mb-1">Hasta</label>
                          <input type="date" className="input-field text-xs py-1" value={repCobranzasHasta} onChange={e => setRepCobranzasHasta(e.target.value)} />
                        </div>
                      </div>
                    </div>
                  </div>

                  <div className="pt-4 border-t border-gray-100 dark:border-gray-800 mt-4 grid grid-cols-2 gap-2">
                    <button
                      onClick={() => api.accountsReceivable.downloadCobranzasExcel({ fecha_desde: repCobranzasDesde, fecha_hasta: repCobranzasHasta })}
                      className="py-2.5 px-3 btn-outline text-xs font-bold flex items-center justify-center gap-1.5"
                    >
                      <FileSpreadsheet className="w-4 h-4 text-emerald-600" />
                      <span>Excel</span>
                    </button>
                    <button
                      onClick={() => api.accountsReceivable.downloadCobranzasPdf({ fecha_desde: repCobranzasDesde, fecha_hasta: repCobranzasHasta })}
                      className="py-2.5 px-3 bg-teal-600 hover:bg-teal-500 text-white font-bold rounded-xl text-xs flex items-center justify-center gap-1.5 shadow-sm"
                    >
                      <FileDown className="w-4 h-4" />
                      <span>Cobranzas PDF</span>
                    </button>
                  </div>
                </div>

                {/* TARJETA 6: Scoring & Matriz de Riesgo */}
                <div className="card p-5 flex flex-col justify-between border-t-4 border-t-amber-500 shadow-md hover:shadow-lg transition">
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-black tracking-wider uppercase px-2 py-0.5 rounded bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                        GESTIÓN DE RIESGO
                      </span>
                      <ShieldCheck className="w-5 h-5 text-amber-600" />
                    </div>
                    <div>
                      <h4 className="text-base font-extrabold text-gray-900 dark:text-white">
                        Scoring y Líneas de Crédito
                      </h4>
                      <p className="text-xs text-gray-500 mt-1">
                        Acceso a la evaluación algorítmica del comportamiento de pago (1 a 100), tasa de puntualidad, días de mora histórica y límites asignados a cada cliente.
                      </p>
                    </div>

                    <div className="p-3 bg-amber-50 dark:bg-amber-950/30 rounded-xl space-y-1.5 border border-amber-200 dark:border-amber-900/60 text-xs">
                      <p className="text-amber-800 dark:text-amber-300 text-[11px] font-medium">
                        Podés consultar la matriz de clientes clasificados por nivel de riesgo (Excelente, Bueno, Regular, Riesgoso) y recalcular automáticamente con base en el historial de ventas.
                      </p>
                    </div>
                  </div>

                  <div className="pt-4 border-t border-gray-100 dark:border-gray-800 mt-4">
                    <button
                      onClick={() => setTab("scoring")}
                      className="w-full py-2.5 px-4 bg-amber-600 hover:bg-amber-500 text-white font-extrabold rounded-xl text-xs transition flex items-center justify-center gap-2 shadow-sm"
                    >
                      <ShieldCheck className="w-4 h-4" />
                      <span>Ver Módulo de Scoring</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}
        </>
      )}

      {/* MODAL: Registrar Cobro Multi-Factura con Cascada FIFO e Imputación a Tesorería */}
      {showPaymentModal && (
        <div className="modal-overlay z-50 flex items-center justify-center p-2 sm:p-4 bg-slate-950/75 backdrop-blur-sm" onClick={() => setShowPaymentModal(null)}>
          <div className="modal-content max-w-3xl w-full flex flex-col max-h-[92vh] overflow-hidden shadow-2xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800" onClick={e => e.stopPropagation()}>
            <div className="shrink-0 p-4 sm:p-5 border-b border-gray-200 dark:border-slate-800 flex items-center justify-between gap-3 bg-white dark:bg-slate-900 z-10">
              <div className="min-w-0">
                <h3 className="text-base sm:text-lg font-bold text-gray-900 dark:text-white flex items-center gap-2 truncate">
                  <Wallet className="w-5 h-5 text-emerald-500 shrink-0" />
                  <span>Registrar Cobro de Cliente</span>
                  {isAgenteRetentor && (
                    <span className={`px-2 py-0.5 rounded-full text-[10px] font-black uppercase shrink-0 border ${
                      paymentCustomerInfo?.regimen_retencion === 'agro_exportador'
                        ? 'bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30'
                        : paymentCustomerInfo?.regimen_retencion === 'maquila'
                        ? 'bg-purple-500/15 text-purple-700 dark:text-purple-300 border-purple-500/30'
                        : paymentCustomerInfo?.regimen_retencion === 'agro_granos'
                        ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30'
                        : 'bg-indigo-500/15 text-indigo-600 dark:text-indigo-400 border-indigo-500/30'
                    }`}>
                      {paymentCustomerInfo?.regimen_retencion === 'agro_exportador'
                        ? '🌾 Agroexportador (70% al 10% · 30% al 5%)'
                        : paymentCustomerInfo?.regimen_retencion === 'maquila'
                        ? '🏭 Maquila (100% IVA)'
                        : paymentCustomerInfo?.regimen_retencion === 'agro_granos'
                        ? '🌱 Agro Granos (10% IVA)'
                        : '🏢 Agente Retentor DNIT (30% IVA)'}
                    </span>
                  )}
                </h3>
                <p className="text-xs text-gray-500 truncate">
                  Amortización en cascada a facturas más antiguas e ingreso real a Tesorería.
                </p>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={handleSubmitPayment}
                  disabled={submittingPayment}
                  className="hidden sm:flex px-3.5 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-xl text-xs font-black shadow-md shadow-emerald-600/20 items-center gap-1.5 transition active:scale-95 cursor-pointer disabled:opacity-50"
                  title="Confirmar y registrar cobro"
                >
                  {submittingPayment ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                  <span>Cobrar {formatPYG(aplicaRetencion ? montoEfectivoRecibido : montoTotalPago)}</span>
                </button>
                <button onClick={() => setShowPaymentModal(null)} className="p-1.5 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 rounded-lg transition">
                  <X className="w-5 h-5" />
                </button>
              </div>
            </div>

            <div className="p-4 sm:p-6 space-y-4 flex-1 overflow-y-auto min-h-0">
              {/* Tarjeta de Información del Cliente */}
              {paymentCustomerInfo && (
                <div className="p-3.5 rounded-xl bg-slate-900 text-white border border-slate-800 flex items-center justify-between">
                  <div>
                    <div className="text-[10px] font-bold text-slate-400 uppercase">Cliente a Cobrar</div>
                    <div className="text-sm font-black flex items-center gap-2">
                      <User className="w-4 h-4 text-emerald-400" />
                      <span>{paymentCustomerInfo.razon_social}</span>
                      {paymentCustomerInfo.ruc && (
                        <span className="text-xs font-mono text-slate-400">({paymentCustomerInfo.ruc})</span>
                      )}
                    </div>
                  </div>
                  {paymentCustomerInfo.empresa_vinculada && (
                    <div className="text-right">
                      <span className="text-[10px] font-bold text-indigo-300 uppercase block">Empresa Vinculada</span>
                      <span className="text-xs font-semibold text-white">{paymentCustomerInfo.empresa_vinculada}</span>
                    </div>
                  )}
                </div>
              )}

              {/* ⚖️ PANEL DE RETENCIÓN DE IVA DNIT / SET (Ley 6380/19 - Dto 3107/19 - Agro & Maquila) */}
              {(isAgenteRetentor || aplicaRetencion) && (
                <div className={`p-4 rounded-2xl border transition-all ${
                  aplicaRetencion
                    ? retencionRegimen === 'agro_exportador'
                      ? "bg-gradient-to-br from-amber-50/90 via-amber-50/40 to-slate-50 dark:from-amber-950/40 dark:via-slate-900 dark:to-slate-900 border-amber-300 dark:border-amber-700/60 shadow-md shadow-amber-500/5"
                      : retencionRegimen === 'maquila'
                      ? "bg-gradient-to-br from-purple-50/90 via-purple-50/40 to-slate-50 dark:from-purple-950/40 dark:via-slate-900 dark:to-slate-900 border-purple-300 dark:border-purple-700/60 shadow-md shadow-purple-500/5"
                      : "bg-gradient-to-br from-indigo-50/90 via-indigo-50/40 to-slate-50 dark:from-indigo-950/40 dark:via-slate-900 dark:to-slate-900 border-indigo-300 dark:border-indigo-800 shadow-md shadow-indigo-500/5"
                    : "bg-slate-50/80 dark:bg-slate-800/50 border-slate-200 dark:border-slate-700"
                }`}>
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-start gap-3">
                      <div className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 transition font-bold ${
                        aplicaRetencion
                          ? retencionRegimen === 'agro_exportador'
                            ? "bg-amber-600 text-white shadow-md shadow-amber-600/30"
                            : retencionRegimen === 'maquila'
                            ? "bg-purple-600 text-white shadow-md shadow-purple-600/30"
                            : retencionRegimen === 'agro_granos'
                            ? "bg-emerald-600 text-white shadow-md shadow-emerald-600/30"
                            : "bg-indigo-600 text-white shadow-md shadow-indigo-600/30"
                          : "bg-slate-200 dark:bg-slate-700 text-slate-400"
                      }`}>
                        {retencionRegimen === 'agro_exportador' || retencionRegimen === 'agro_granos' ? (
                          <span className="text-base">🌾</span>
                        ) : retencionRegimen === 'maquila' ? (
                          <span className="text-base">🏭</span>
                        ) : (
                          <Building2 className="w-5 h-5" />
                        )}
                      </div>
                      <div>
                        <div className="flex items-center gap-2 flex-wrap">
                          <h4 className="font-extrabold text-sm text-slate-900 dark:text-white">
                            {retencionRegimen === 'agro_exportador'
                              ? "Retención IVA - Sector Agro / Agroexportador"
                              : retencionRegimen === 'maquila'
                              ? "Retención IVA - Régimen Maquila (Ley 1064/97 y Ley 7547/25)"
                              : retencionRegimen === 'agro_granos'
                              ? "Retención IVA - Granos Estado Natural"
                              : "Retención IVA - Agente Retentor DNIT (Régimen General)"}
                          </h4>
                          {superaUmbralRetencion ? (
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-black uppercase bg-emerald-500 text-white">
                              Supera 10 jornales (₲ 1.076.270)
                            </span>
                          ) : (
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-slate-200 dark:bg-slate-700 text-slate-500">
                              Bajo el umbral legal
                            </span>
                          )}
                        </div>
                        <p className="text-[11px] text-slate-600 dark:text-slate-400 mt-0.5">
                          {retencionRegimen === 'agro_exportador'
                            ? "Decreto N° 3107/2019 Art. 37: 70% del IVA en compras gravadas al 10% y 30% del IVA en canasta familiar gravada al 5%."
                            : retencionRegimen === 'maquila'
                            ? "Ley N° 1064/1997 y Ley N° 7547/2025: Las empresas maquiladoras retienen el 100% de todo el IVA generado (10% y 5%) en adquisiciones locales."
                            : retencionRegimen === 'agro_granos'
                            ? "Decreto N° 3107/2019 Art. 37 num. 3: Retiene el 10% del IVA en productos agrícolas en estado natural."
                            : "Decreto N° 3107/2019 Art. 44: Retiene el 30% del IVA en compras generales de bienes y servicios."}
                        </p>
                      </div>
                    </div>

                    {/* Toggle Switch */}
                    <label className="relative inline-flex items-center cursor-pointer flex-shrink-0 mt-0.5">
                      <input
                        type="checkbox"
                        checked={aplicaRetencion}
                        onChange={e => setAplicaRetencion(e.target.checked)}
                        className="sr-only peer"
                      />
                      <div className="w-11 h-6 bg-slate-200 peer-focus:outline-none rounded-full peer dark:bg-slate-700 peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-slate-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all dark:border-slate-600 peer-checked:bg-indigo-600"></div>
                    </label>
                  </div>

                  {aplicaRetencion && (
                    <div className="mt-3.5 pt-3.5 border-t border-indigo-200 dark:border-indigo-900/60 space-y-3">
                      {/* Botones de Selección Rápida de Régimen Legal */}
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="text-[10px] font-black uppercase text-slate-500 tracking-wider">Régimen Legal:</span>
                        <button
                          type="button"
                          onClick={() => { setRetencionRegimen("agro_exportador"); setRetencionPorcentaje(70); setMontoRetencionManual(""); }}
                          className={`px-2.5 py-1 rounded-xl text-xs font-black transition border flex items-center gap-1 cursor-pointer ${
                            retencionRegimen === "agro_exportador"
                              ? "bg-amber-500 text-slate-950 border-amber-500 shadow-sm"
                              : "bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:border-amber-400"
                          }`}
                        >
                          <span>🌾 Agro (70% al 10% · 30% al 5%)</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => { setRetencionRegimen("general"); setRetencionPorcentaje(30); setMontoRetencionManual(""); }}
                          className={`px-2.5 py-1 rounded-xl text-xs font-black transition border flex items-center gap-1 cursor-pointer ${
                            retencionRegimen === "general"
                              ? "bg-indigo-600 text-white border-indigo-600 shadow-sm"
                              : "bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:border-indigo-400"
                          }`}
                        >
                          <span>🏢 General (30% IVA)</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => { setRetencionRegimen("maquila"); setRetencionPorcentaje(100); setMontoRetencionManual(""); }}
                          className={`px-2.5 py-1 rounded-xl text-xs font-black transition border flex items-center gap-1 cursor-pointer ${
                            retencionRegimen === "maquila"
                              ? "bg-purple-600 text-white border-purple-600 shadow-sm"
                              : "bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:border-purple-400"
                          }`}
                        >
                          <span>🏭 Maquila (100% IVA)</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => { setRetencionRegimen("agro_granos"); setRetencionPorcentaje(10); setMontoRetencionManual(""); }}
                          className={`px-2.5 py-1 rounded-xl text-xs font-black transition border flex items-center gap-1 cursor-pointer ${
                            retencionRegimen === "agro_granos"
                              ? "bg-emerald-600 text-white border-emerald-600 shadow-sm"
                              : "bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:border-emerald-400"
                          }`}
                        >
                          <span>🌱 Granos (10%)</span>
                        </button>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                        <div>
                          <label className="label-field text-[11px] font-bold text-indigo-950 dark:text-indigo-200">
                            N° Comprobante Virtual (Tesakã)
                          </label>
                          <input
                            type="text"
                            placeholder="Ej: 001-001-0001234"
                            className="input-field text-xs font-mono font-bold"
                            value={retencionNumeroComprobante}
                            onChange={e => setRetencionNumeroComprobante(e.target.value)}
                          />
                        </div>
                        <div>
                          <label className="label-field text-[11px] font-bold text-indigo-950 dark:text-indigo-200">
                            Fecha del Comprobante Retención
                          </label>
                          <input
                            type="date"
                            className="input-field text-xs"
                            value={retencionFecha}
                            onChange={e => setRetencionFecha(e.target.value)}
                          />
                        </div>
                        <div>
                          <div className="flex items-center justify-between">
                            <label className="label-field text-[11px] font-bold text-indigo-950 dark:text-indigo-200">
                              Monto Retención Tesakã
                            </label>
                            {montoRetencionManual !== "" && (
                              <button
                                type="button"
                                onClick={() => setMontoRetencionManual("")}
                                className="text-[10px] text-indigo-600 dark:text-indigo-400 font-bold hover:underline cursor-pointer"
                              >
                                Auto ({retencionRegimen === 'agro_exportador' ? '70%/30%' : `${retencionPorcentaje}%`})
                              </button>
                            )}
                          </div>
                          <input
                            type="number"
                            placeholder={String(montoRetencionSugerido)}
                            className="input-field text-xs font-mono font-bold text-right text-indigo-600 dark:text-indigo-400"
                            value={montoRetencionManual !== "" ? montoRetencionManual : (montoRetencionSugerido > 0 ? String(montoRetencionSugerido) : "")}
                            onChange={e => setMontoRetencionManual(e.target.value)}
                          />
                        </div>
                      </div>

                      {/* Desglose Fiscal SIFEN / Tesakã */}
                      <div className="p-3 rounded-xl bg-indigo-100/60 dark:bg-indigo-950/60 border border-indigo-200 dark:border-indigo-900 space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs border-b border-indigo-200/70 dark:border-indigo-900/80 pb-2">
                          <div className="text-[11px] text-indigo-950 dark:text-indigo-200 font-semibold flex items-center gap-2">
                            <span>Total Facturas: <b>{formatPYG(montoTotalPago)}</b></span>
                            {retencionDetalle.tieneDesgloseReal ? (
                              <span className="px-1.5 py-0.5 rounded text-[9px] font-black uppercase bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
                                SIFEN Alícuotas Reales
                              </span>
                            ) : (
                              <span className="px-1.5 py-0.5 rounded text-[9px] font-bold uppercase bg-slate-200 dark:bg-slate-800 text-slate-600 dark:text-slate-400">
                                Base Est.
                              </span>
                            )}
                          </div>
                          <div className="text-xs font-extrabold text-emerald-700 dark:text-emerald-400 font-mono">
                            Neto Efectivo/Banco a Percibir: {formatPYG(montoEfectivoRecibido)}
                          </div>
                        </div>

                        {/* Detalle por tasa impositiva (10%, 5%, Exenta) */}
                        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px]">
                          <div className="p-2 rounded-lg bg-white/70 dark:bg-slate-900/70 border border-indigo-100 dark:border-indigo-900/50">
                            <span className="text-[10px] uppercase font-bold text-slate-500 block">IVA 10% Factura</span>
                            <span className="font-mono font-bold text-slate-800 dark:text-slate-200">{formatPYG(retencionDetalle.totIva10)}</span>
                            <span className="text-[10px] text-amber-700 dark:text-amber-400 font-bold block mt-0.5">
                              Ret. -{formatPYG(retencionDetalle.retIva10)}
                            </span>
                          </div>

                          <div className="p-2 rounded-lg bg-white/70 dark:bg-slate-900/70 border border-indigo-100 dark:border-indigo-900/50">
                            <span className="text-[10px] uppercase font-bold text-slate-500 block">IVA 5% Canasta</span>
                            <span className="font-mono font-bold text-slate-800 dark:text-slate-200">{formatPYG(retencionDetalle.totIva5)}</span>
                            <span className="text-[10px] text-amber-700 dark:text-amber-400 font-bold block mt-0.5">
                              Ret. -{formatPYG(retencionDetalle.retIva5)}
                            </span>
                          </div>

                          <div className="p-2 rounded-lg bg-white/70 dark:bg-slate-900/70 border border-indigo-100 dark:border-indigo-900/50">
                            <span className="text-[10px] uppercase font-bold text-slate-500 block">Exenta / 0%</span>
                            <span className="font-mono font-bold text-slate-800 dark:text-slate-200">{formatPYG(retencionDetalle.totExenta)}</span>
                            <span className="text-[10px] text-slate-400 font-bold block mt-0.5">
                              Ret. ₲ 0
                            </span>
                          </div>

                          <div className="p-2 rounded-lg bg-amber-100/60 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60">
                            <span className="text-[10px] uppercase font-black text-amber-900 dark:text-amber-300 block">Total Retenido</span>
                            <span className="font-mono font-extrabold text-amber-700 dark:text-amber-400 block text-xs">
                              -{formatPYG(montoRetencionFinal)}
                            </span>
                            <span className="text-[9px] text-slate-500 dark:text-slate-400 block truncate">
                              Comprobante Tesakã
                            </span>
                          </div>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {!isAgenteRetentor && !aplicaRetencion && (
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => setAplicaRetencion(true)}
                    className="text-[11px] text-indigo-600 dark:text-indigo-400 hover:underline flex items-center gap-1 font-semibold"
                  >
                    <Building2 className="w-3.5 h-3.5" />
                    <span>+ Aplicar Retención de IVA (Comprobante Tesakã)</span>
                  </button>
                </div>
              )}

              {/* 💰 SALDO A FAVOR DEL CLIENTE (DISPONIBLE VS RETENIDO POR CHEQUES) */}
              {(customerCreditBalance.disponible > 0 || customerCreditBalance.retenido_por_cheque > 0) && (
                <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700 space-y-2 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-3 flex-wrap">
                      {customerCreditBalance.disponible > 0 && (
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 font-bold">
                          Saldo a Favor Disponible: <strong className="font-mono">{formatPYG(customerCreditBalance.disponible)}</strong>
                        </span>
                      )}
                      {customerCreditBalance.retenido_por_cheque > 0 && (
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 font-bold">
                          Retenido por Cheques sin Cobrar: <strong className="font-mono">{formatPYG(customerCreditBalance.retenido_por_cheque)}</strong>
                        </span>
                      )}
                    </div>
                    {customerCreditBalance.disponible > 0 && (
                      <label className="inline-flex items-center gap-2 cursor-pointer font-bold text-emerald-700 dark:text-emerald-300">
                        <input
                          type="checkbox"
                          checked={usarSaldoFavor}
                          onChange={e => {
                            const checked = e.target.checked
                            setUsarSaldoFavor(checked)
                            setUsarSaldoFavorMonto(
                              checked
                                ? Math.min(customerCreditBalance.disponible, montoTotalPago > 0 ? montoTotalPago : customerCreditBalance.disponible)
                                : 0
                            )
                          }}
                          className="rounded text-emerald-600"
                        />
                        <span>Aplicar saldo disponible a este cobro</span>
                      </label>
                    )}
                  </div>
                  {usarSaldoFavor && customerCreditBalance.disponible > 0 && (
                    <div className="flex items-center gap-3 pt-1">
                      <span className="text-[11px] text-slate-500">Monto de saldo a favor a descontar (máx {formatPYG(customerCreditBalance.disponible)}):</span>
                      <div className="w-44">
                        <CurrencyInput
                          currency="PYG"
                          value={usarSaldoFavorMonto}
                          onChangeValue={val => setUsarSaldoFavorMonto(Math.min(customerCreditBalance.disponible, Math.max(0, val)))}
                          className="input-field text-xs font-mono font-bold py-1"
                        />
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Parámetros Básicos del Cobro */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="label-field">Forma de Pago</label>
                  <select
                    className="input-field text-xs"
                    value={payFormaPago}
                    onChange={e => {
                      const val = e.target.value
                      setPayFormaPago(val)
                      if (val === "cheque" && payChequesList.length === 0) {
                        setPayChequesList([{
                          id: Math.random().toString(36).substring(2, 9),
                          numero: payChequeNumero || "",
                          banco: payChequeBanco || "BANCO CONTINENTAL",
                          librador: payChequeLibrador || paymentCustomerInfo?.razon_social || "",
                          ruc: payChequeRuc || paymentCustomerInfo?.ruc || "",
                          monto: montoTotalPago > 0 ? montoTotalPago : 0,
                          fecha_emision: getTodayAsuncion(),
                          fecha_cobro: getTodayAsuncion(),
                          es_diferido: false,
                        }])
                      }
                    }}
                  >
                    <option value="efectivo">Efectivo (Gs. / R$ / US$)</option>
                    <option value="mixto">Pago Mixto / Combinado (Multimoneda + Cheque + Banco)</option>
                    <option value="deposito_bancario">Depósito Bancario (Boleta / Cta. Cte.)</option>
                    <option value="transferencia">Transferencia Bancaria (SIPAP)</option>
                    <option value="pix">PIX (Banco Central do Brasil)</option>
                    <option value="qr">Cobro QR Dinelco / Bancard</option>
                    <option value="cheque">Cheque Recibido (Al día o Diferido)</option>
                    <option value="tarjeta_debito">Tarjeta Débito</option>
                    <option value="tarjeta_credito">Tarjeta Crédito</option>
                    <option value="compensacion_interna">🔄 Compensación Consumo Interno (Gasto Operativo)</option>
                  </select>
                </div>
                <div>
                  <label className="label-field">
                    {payFormaPago === "deposito_bancario" ? "N° Boleta de Depósito *" : (payFormaPago === "compensacion_interna" ? "Concepto / Ref. Interna" : "N° Referencia / Boleta")}
                  </label>
                  <input
                    className={`input-field text-xs ${payFormaPago === "deposito_bancario" && !payReferencia ? "border-blue-400 bg-blue-50/20" : ""}`}
                    placeholder={payFormaPago === "deposito_bancario" ? "Ej: Boleta Dep. N° 451829" : (payFormaPago === "compensacion_interna" ? "Ej: Consumo Panadería Sem. 41" : "Ej: Transf. 984124")}
                    value={payReferencia}
                    onChange={e => setPayReferencia(e.target.value)}
                  />
                </div>
                <div>
                  <label className="label-field">Fecha de Cobro / Compensación</label>
                  <input className="input-field text-xs" type="date" value={payFecha} onChange={e => setPayFecha(e.target.value)} />
                </div>
              </div>

              {/* 🔄 PANEL DE COMPENSACIÓN DE CONSUMO INTERNO A GASTOS */}
              {payFormaPago === "compensacion_interna" && (
                <div className="p-4 rounded-xl border border-purple-200 dark:border-purple-900/60 bg-gradient-to-br from-purple-50/60 to-indigo-50/40 dark:from-purple-950/25 dark:to-indigo-950/25 space-y-3">
                  <div className="flex items-start gap-2.5">
                    <div className="p-2 rounded-lg bg-purple-100 dark:bg-purple-900/40 text-purple-700 dark:text-purple-300 shrink-0">
                      <Sparkles className="w-4 h-4" />
                    </div>
                    <div>
                      <h4 className="text-xs font-bold text-purple-900 dark:text-purple-200">
                        Imputación Directa a Gastos Operativos (Sin Movimiento de Dinero)
                      </h4>
                      <p className="text-[11px] text-purple-700/80 dark:text-purple-300/80 mt-0.5 leading-relaxed">
                        Las facturas seleccionadas se saldarán en Cuentas por Cobrar y se liberará la línea de crédito de la empresa. El importe total se registrará automáticamente en el <b>Módulo de Gastos</b> bajo el rubro y centro de costo elegidos. No afectará Bóveda ni Bancos.
                      </p>
                    </div>
                  </div>

                  {/* Selector de Requisición de Producción Vinculada */}
                  <div className="p-2.5 rounded-lg bg-white/70 dark:bg-slate-800/80 border border-purple-200 dark:border-purple-800/60 space-y-2">
                    <div className="flex items-center justify-between">
                      <label className="text-[11px] font-bold text-purple-900 dark:text-purple-200 flex items-center gap-1.5">
                        <Warehouse className="w-3.5 h-3.5 text-purple-600" />
                        Vale de Requisición de Salón (Producción Propia):
                      </label>
                      <span className="text-[10px] text-purple-600 dark:text-purple-400 font-medium">
                        Opcional / Imputa a CMV Materia Prima
                      </span>
                    </div>
                    <select
                      className="input-field text-xs w-full font-mono"
                      value={payRequisicionId}
                      onChange={e => {
                        const rId = e.target.value
                        setPayRequisicionId(rId)
                        const req = availableRequisitions.find(r => r.id === rId)
                        if (req) {
                          setPayProductionArea(req.area_destino || "panaderia")
                          if (!payReferencia) setPayReferencia(`Compensación Vale ${req.numero_requisicion}`)
                        } else {
                          setPayProductionArea("")
                        }
                      }}
                    >
                      <option value="">-- Sin Vale Específico (Gasto Operativo General) --</option>
                      {availableRequisitions.map(r => (
                        <option key={r.id} value={r.id}>
                          {r.numero_requisicion} • {r.area_destino?.toUpperCase()} • {r.solicitante_nombre} ({formatPYG(r.total_costo_estimado || 0)})
                        </option>
                      ))}
                    </select>

                    {payRequisicionId && (
                      <div className="flex items-center gap-2 pt-1 text-[11px] text-emerald-700 dark:text-emerald-300 font-semibold">
                        <Check className="w-3.5 h-3.5 text-emerald-600" />
                        Se imputará al Costo de Ventas (CMV Materia Prima - {payProductionArea.toUpperCase()}) y el vale quedará COMPENSADO.
                      </div>
                    )}
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                    <div>
                      <label className="label-field text-purple-900 dark:text-purple-200">
                        Rubro / Categoría de Gasto <span className="text-rose-500">*</span>
                      </label>
                      <select
                        className={`input-field text-xs ${!payCategoryId ? "border-purple-400 bg-white dark:bg-slate-800 ring-1 ring-purple-300" : ""}`}
                        value={payCategoryId}
                        onChange={e => setPayCategoryId(e.target.value)}
                      >
                        <option value="">-- Seleccionar Rubro de Gasto --</option>
                        {expenseCategories.map(cat => (
                          <option key={cat.id} value={cat.id}>{cat.nombre}</option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label className="label-field text-purple-900 dark:text-purple-200">
                        Centro de Costo / Sector
                      </label>
                      <select
                        className="input-field text-xs"
                        value={payCostCenterId}
                        onChange={e => setPayCostCenterId(e.target.value)}
                      >
                        <option value="">-- Sin Centro de Costo Específico --</option>
                        {costCenters.map(cc => (
                          <option key={cc.id} value={cc.id}>{cc.nombre}</option>
                        ))}
                      </select>
                    </div>
                  </div>
                </div>
              )}

              {/* ⚖️ BALANZA INTERACTIVA DE COBRO COMBINADO / MULTIMEDIO */}
              {payFormaPago === "mixto" && (
                <div className={`p-4 rounded-2xl border transition-all ${
                  diferenciaCierreCliente === 0
                    ? "bg-emerald-500/10 border-emerald-500/40 text-emerald-950 dark:text-emerald-100 shadow-sm"
                    : diferenciaCierreCliente > 0
                    ? "bg-amber-500/10 border-amber-500/40 text-amber-950 dark:text-amber-100 shadow-sm"
                    : "bg-blue-500/10 border-blue-500/40 text-blue-950 dark:text-blue-100 shadow-sm"
                }`}>
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-[11px] font-black uppercase tracking-wider text-slate-500 dark:text-slate-400">
                          Balanza de Cobro Combinado
                        </span>
                        {diferenciaCierreCliente === 0 ? (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase bg-emerald-600 text-white shadow-xs flex items-center gap-1">
                            <CheckCircle2 className="w-3 h-3" />
                            Monto 100% Cubierto y Cerrado
                          </span>
                        ) : diferenciaCierreCliente > 0 ? (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase bg-amber-500 text-slate-950 shadow-xs flex items-center gap-1">
                            <AlertTriangle className="w-3 h-3 text-slate-950" />
                            Falta Cubrir: {formatPYG(diferenciaCierreCliente)}
                          </span>
                        ) : (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase bg-blue-600 text-white shadow-xs">
                            ℹ️ Excede por: {formatPYG(Math.abs(diferenciaCierreCliente))}
                          </span>
                        )}
                      </div>
                      <div className="flex items-baseline gap-4 text-xs font-bold">
                        <span>A Cobrar: <strong className="font-mono text-sm text-slate-900 dark:text-white">{formatPYG(montoExigibleCliente)}</strong></span>
                        <span>Total Cargado: <strong className="font-mono text-sm text-emerald-600 dark:text-emerald-400">{formatPYG(totalMixtoClienteCargado)}</strong></span>
                      </div>
                    </div>

                    {/* Botones de Auto-Calce Rápido de la diferencia */}
                    {diferenciaCierreCliente > 0 && (
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="text-[10px] font-black uppercase text-slate-500 tracking-wider">Calzar Restante:</span>
                        <button
                          type="button"
                          onClick={() => calzarDiferenciaCliente("pyg")}
                          className="px-2.5 py-1 rounded-lg text-xs font-bold bg-amber-600 hover:bg-amber-500 text-white shadow-xs transition cursor-pointer"
                          title="Sumar diferencia a Efectivo en Guaraníes"
                        >
                          + Efectivo Gs.
                        </button>
                        <button
                          type="button"
                          onClick={() => calzarDiferenciaCliente("transferencia")}
                          className="px-2.5 py-1 rounded-lg text-xs font-bold bg-blue-600 hover:bg-blue-500 text-white shadow-xs transition cursor-pointer"
                          title="Sumar diferencia a Transferencia SIPAP"
                        >
                          + Transferencia
                        </button>
                        <button
                          type="button"
                          onClick={() => calzarDiferenciaCliente("cheque")}
                          className="px-2.5 py-1 rounded-lg text-xs font-bold bg-purple-600 hover:bg-purple-500 text-white shadow-xs transition cursor-pointer"
                          title="Calzar en Cheque Recibido"
                        >
                          + Cheque
                        </button>
                        <button
                          type="button"
                          onClick={() => calzarDiferenciaCliente("deposito")}
                          className="px-2.5 py-1 rounded-lg text-xs font-bold bg-sky-600 hover:bg-sky-500 text-white shadow-xs transition cursor-pointer"
                          title="Sumar diferencia a Boleta de Depósito"
                        >
                          + Depósito
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* 🏛️ PANEL DINÁMICO DE TESORERÍA / DESTINO DE FONDOS Y MULTIMONEDA */}
              {(payFormaPago === "efectivo" || payFormaPago === "mixto") && (
                <div className="p-4 rounded-xl bg-amber-50/70 dark:bg-amber-950/20 border border-amber-200 dark:border-amber-900/40 space-y-3.5">
                  <div className="flex items-center justify-between text-xs font-bold text-amber-900 dark:text-amber-300">
                    <span className="flex items-center gap-2">
                      <Landmark className="w-4 h-4 text-amber-600" />
                      <span>Destino del Efectivo Cobrado</span>
                    </span>
                    <span className="text-[11px] font-normal text-amber-800 dark:text-amber-400">
                      Ingreso individual a bóveda por cada moneda física
                    </span>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                    <label className={`p-2.5 rounded-lg border flex items-center gap-2 cursor-pointer transition ${
                      payDestinoFondos === "boveda"
                        ? "bg-amber-100/60 dark:bg-amber-900/40 border-amber-400 font-bold"
                        : "border-gray-200 dark:border-slate-700"
                    }`}>
                      <input
                        type="radio"
                        name="destino_fondos"
                        value="boveda"
                        checked={payDestinoFondos === "boveda"}
                        onChange={() => setPayDestinoFondos("boveda")}
                      />
                      <span>🏛️ Bóveda Central (Ingreso directo de Tesorería)</span>
                    </label>
                    <label className={`p-2.5 rounded-lg border flex items-center gap-2 cursor-pointer transition ${
                      payDestinoFondos === "caja"
                        ? "bg-amber-100/60 dark:bg-amber-900/40 border-amber-400 font-bold"
                        : "border-gray-200 dark:border-slate-700"
                    }`}>
                      <input
                        type="radio"
                        name="destino_fondos"
                        value="caja"
                        checked={payDestinoFondos === "caja"}
                        onChange={() => setPayDestinoFondos("caja")}
                      />
                      <span>🛒 Caja de Salón (Imputar a sesión de cajera)</span>
                    </label>
                  </div>

                  {/* 💵 Desglose Multimoneda Físico (PYG, BRL, USD) */}
                  <div className="pt-2 border-t border-amber-200/80 dark:border-amber-900/50 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-black text-amber-950 dark:text-amber-200 flex items-center gap-1.5 uppercase tracking-wide">
                        <Banknote className="w-4 h-4 text-emerald-600" />
                        Desglose Multimoneda Físico Recibido
                      </span>
                      <span className="text-xs font-mono font-black text-emerald-600 dark:text-emerald-400">
                        Total Entregado: {formatPYG(montoFisicoEntregadoGs)}
                      </span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                      {/* PYG */}
                      <div className="p-2.5 rounded-xl bg-white dark:bg-slate-900 border border-amber-200/80 dark:border-slate-800 shadow-sm">
                        <label className="text-[10px] font-black text-slate-500 uppercase block mb-1">
                          🪙 Guaraníes (PYG)
                        </label>
                        <CurrencyInput
                          currency="PYG"
                          value={payMontoPYG}
                          onChangeValue={(num) => setPayMontoPYG(num)}
                          placeholder="0"
                          className="input-field text-right font-mono font-bold text-xs"
                        />
                      </div>

                      {/* BRL */}
                      <div className="p-2.5 rounded-xl bg-white dark:bg-slate-900 border border-amber-200/80 dark:border-slate-800 shadow-sm space-y-2">
                        <div className="flex items-center justify-between">
                          <label className="text-[10px] font-black text-slate-500 uppercase">
                            💵 Reales (BRL)
                          </label>
                          <div className="flex items-center gap-1">
                            <span className="text-[9px] font-bold text-slate-400">Cotiz. ₲:</span>
                            <CurrencyInput
                              currency="PYG"
                              value={payTasaBRL}
                              onChangeValue={(val) => setPayTasaBRL(val > 0 ? val : 1)}
                              placeholder="1.450"
                              className="input-field text-right font-mono font-bold text-[10px] py-0.5 px-1.5 w-20 h-6 bg-slate-100 dark:bg-slate-800"
                            />
                          </div>
                        </div>
                        <CurrencyInput
                          currency="BRL"
                          value={payMontoBRL}
                          onChangeValue={(num) => setPayMontoBRL(num)}
                          placeholder="0,00"
                          className="input-field text-right font-mono font-bold text-xs"
                        />
                        {payMontoBRL > 0 && (
                          <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-mono font-bold block text-right">
                            ≈ {formatPYG(Math.round(payMontoBRL * payTasaBRL))}
                          </span>
                        )}
                      </div>

                      {/* USD */}
                      <div className="p-2.5 rounded-xl bg-white dark:bg-slate-900 border border-amber-200/80 dark:border-slate-800 shadow-sm space-y-2">
                        <div className="flex items-center justify-between">
                          <label className="text-[10px] font-black text-slate-500 uppercase">
                            💵 Dólares (USD)
                          </label>
                          <div className="flex items-center gap-1">
                            <span className="text-[9px] font-bold text-slate-400">Cotiz. ₲:</span>
                            <CurrencyInput
                              currency="PYG"
                              value={payTasaUSD}
                              onChangeValue={(val) => setPayTasaUSD(val > 0 ? val : 1)}
                              placeholder="7.800"
                              className="input-field text-right font-mono font-bold text-[10px] py-0.5 px-1.5 w-20 h-6 bg-slate-100 dark:bg-slate-800"
                            />
                          </div>
                        </div>
                        <CurrencyInput
                          currency="USD"
                          value={payMontoUSD}
                          onChangeValue={(num) => setPayMontoUSD(num)}
                          placeholder="0.00"
                          className="input-field text-right font-mono font-bold text-xs"
                        />
                        {payMontoUSD > 0 && (
                          <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-mono font-bold block text-right">
                            ≈ {formatPYG(Math.round(payMontoUSD * payTasaUSD))}
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center justify-between text-[10px] text-slate-500">
                      <span>Cotización aplicada: 1 R$ = {formatPYG(payTasaBRL)} · 1 US$ = {formatPYG(payTasaUSD)} (Editable en cada casilla)</span>
                      {payMontoPYG === 0 && payMontoBRL === 0 && payMontoUSD === 0 && montoTotalPago > 0 && (
                        <button
                          type="button"
                          onClick={() => setPayMontoPYG(montoTotalPago)}
                          className="text-indigo-600 dark:text-indigo-400 font-bold hover:underline cursor-pointer"
                        >
                          Auto: Asignar {formatPYG(montoTotalPago)} en Gs.
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* 🏦 PANEL DE BANCOS Y MEDIOS DIGITALES */}
              {(payFormaPago === "transferencia" || payFormaPago === "deposito_bancario" || payFormaPago === "pix" || payFormaPago === "qr" || payFormaPago === "mixto") && (
                <div className="p-3.5 rounded-xl bg-blue-50/70 dark:bg-blue-950/20 border border-blue-200 dark:border-blue-900/40 space-y-3">
                  <div className="flex items-center justify-between text-xs font-bold text-blue-900 dark:text-blue-300">
                    <span className="flex items-center gap-2">
                      <Landmark className="w-4 h-4 text-blue-600" />
                      <span>{payFormaPago === "deposito_bancario" ? "Cuenta Bancaria Receptora del Depósito" : "Cuentas Bancarias y Canales Digitales"}</span>
                    </span>
                    <span className="text-[11px] font-normal text-blue-700 dark:text-blue-400">
                      Acreditación directa en cuentas de tesorería
                    </span>
                  </div>

                  {/* Selector de cuenta bancaria receptora */}
                  <div>
                    <label className="text-[10px] font-bold text-blue-900 dark:text-blue-300 uppercase block mb-1">
                      Cuenta Bancaria Receptora (Acreditación)
                    </label>
                    <select
                      className="input-field text-xs w-full font-medium"
                      value={payBankAccountId}
                      onChange={e => setPayBankAccountId(e.target.value)}
                    >
                      {bankAccounts.length === 0 ? (
                        <option value="">Cargando cuentas bancarias activas...</option>
                      ) : (
                        bankAccounts.map(b => (
                          <option key={b.id} value={b.id}>
                            {b.banco_nombre} — {b.tipo_cuenta ? b.tipo_cuenta.replace('_', ' ').toUpperCase() : 'Cuenta'} {b.numero_cuenta} ({b.moneda}) · Saldo: {formatPYG(b.saldo_actual)}
                          </option>
                        ))
                      )}
                    </select>
                  </div>

                  {/* Campos específicos cuando payFormaPago es mixto */}
                  {payFormaPago === "mixto" ? (
                    <div className="space-y-3 pt-2 border-t border-blue-200/60 dark:border-blue-900/40">
                      {/* Grid de Transferencia SIPAP y Depósito Bancario */}
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        {/* Transferencia SIPAP */}
                        <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1.5 shadow-2xs">
                          <div className="flex items-center justify-between">
                            <label className="text-[10px] font-bold text-blue-900 dark:text-blue-300 uppercase">
                              📲 Transferencia SIPAP (₲)
                            </label>
                            {payMontoTransferencia > 0 && (
                              <button type="button" onClick={() => setPayMontoTransferencia(0)} className="text-[10px] text-rose-500 font-bold hover:underline">Quitar</button>
                            )}
                          </div>
                          <CurrencyInput
                            currency="PYG"
                            value={payMontoTransferencia}
                            onChangeValue={val => setPayMontoTransferencia(val)}
                            className="input-field text-xs font-mono font-bold border-blue-300"
                            placeholder="0"
                          />
                          <div className="grid grid-cols-2 gap-1.5 pt-1">
                            <input
                              type="date"
                              className="input-field text-[11px] border-blue-200 py-1"
                              value={payFechaTransferencia}
                              onChange={e => setPayFechaTransferencia(e.target.value)}
                              title="Fecha Operación"
                            />
                            <input
                              type="text"
                              className="input-field text-[11px] font-mono border-blue-200 py-1"
                              placeholder="N° Ref. SIPAP"
                              value={payReferenciaTransferencia}
                              onChange={e => setPayReferenciaTransferencia(e.target.value)}
                            />
                          </div>
                        </div>

                        {/* Depósito Bancario en Cta. Cte. */}
                        <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1.5 shadow-2xs">
                          <div className="flex items-center justify-between">
                            <label className="text-[10px] font-bold text-blue-900 dark:text-blue-300 uppercase">
                              📄 Depósito Bancario Cta. Cte. (₲)
                            </label>
                            {payMontoDeposito > 0 && (
                              <button type="button" onClick={() => setPayMontoDeposito(0)} className="text-[10px] text-rose-500 font-bold hover:underline">Quitar</button>
                            )}
                          </div>
                          <CurrencyInput
                            currency="PYG"
                            value={payMontoDeposito}
                            onChangeValue={val => setPayMontoDeposito(val)}
                            className="input-field text-xs font-mono font-bold border-blue-300"
                            placeholder="0"
                          />
                          <input
                            type="text"
                            className="input-field text-[11px] font-mono border-blue-200 py-1"
                            placeholder="N° Boleta de Depósito"
                            value={payReferenciaDeposito}
                            onChange={e => setPayReferenciaDeposito(e.target.value)}
                          />
                        </div>
                      </div>

                      {/* Grid de Tarjetas (Débito y Crédito) y Digitales (QR y PIX) */}
                      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
                        {/* Tarjeta Débito */}
                        <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1 shadow-2xs">
                          <label className="text-[10px] font-bold text-slate-600 dark:text-slate-300 uppercase block">
                            💳 Tarjeta Débito (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payMontoTarjetaDebito}
                            onChangeValue={val => setPayMontoTarjetaDebito(val)}
                            className="input-field text-xs font-mono font-bold border-blue-200"
                            placeholder="0"
                          />
                          <input
                            type="text"
                            className="input-field text-[10px] font-mono border-blue-200 py-0.5 px-1.5"
                            placeholder="Voucher / Lote"
                            value={payVoucherTarjetaDebito}
                            onChange={e => setPayVoucherTarjetaDebito(e.target.value)}
                          />
                        </div>

                        {/* Tarjeta Crédito */}
                        <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1 shadow-2xs">
                          <label className="text-[10px] font-bold text-slate-600 dark:text-slate-300 uppercase block">
                            💳 Tarjeta Crédito (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payMontoTarjetaCredito}
                            onChangeValue={val => setPayMontoTarjetaCredito(val)}
                            className="input-field text-xs font-mono font-bold border-blue-200"
                            placeholder="0"
                          />
                          <input
                            type="text"
                            className="input-field text-[10px] font-mono border-blue-200 py-0.5 px-1.5"
                            placeholder="Voucher / Lote"
                            value={payVoucherTarjetaCredito}
                            onChange={e => setPayVoucherTarjetaCredito(e.target.value)}
                          />
                        </div>

                        {/* QR Dinelco / Bancard */}
                        <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1 shadow-2xs">
                          <label className="text-[10px] font-bold text-slate-600 dark:text-slate-300 uppercase block">
                            📱 QR Dinelco / Bancard (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payMontoQR}
                            onChangeValue={val => setPayMontoQR(val)}
                            className="input-field text-xs font-mono font-bold border-blue-200"
                            placeholder="0"
                          />
                          <input
                            type="text"
                            className="input-field text-[10px] font-mono border-blue-200 py-0.5 px-1.5"
                            placeholder="N° Transacción"
                            value={payReferenciaQR}
                            onChange={e => setPayReferenciaQR(e.target.value)}
                          />
                        </div>

                        {/* PIX Brasil */}
                        <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1 shadow-2xs">
                          <label className="text-[10px] font-bold text-slate-600 dark:text-slate-300 uppercase block">
                            💠 PIX Brasil (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payMontoPIX}
                            onChangeValue={val => setPayMontoPIX(val)}
                            className="input-field text-xs font-mono font-bold border-blue-200"
                            placeholder="0"
                          />
                          <input
                            type="text"
                            className="input-field text-[10px] font-mono border-blue-200 py-0.5 px-1.5"
                            placeholder="Ref. / Clave PIX"
                            value={payReferenciaPIX}
                            onChange={e => setPayReferenciaPIX(e.target.value)}
                          />
                        </div>
                      </div>
                    </div>
                  ) : null}
                </div>
              )}

              {/* 📑 PANEL DE CARTERA DE CHEQUES RECIBIDOS */}
              {(payFormaPago === "cheque" || payFormaPago === "mixto") && (
                <div className="p-3.5 rounded-xl bg-purple-50/70 dark:bg-purple-950/20 border border-purple-200 dark:border-purple-900/40 space-y-3">
                  <div className="flex items-center justify-between text-xs font-bold text-purple-900 dark:text-purple-300">
                    <span className="flex items-center gap-2">
                      <ReceiptText className="w-4 h-4 text-purple-600" />
                      <span>Cheques Recibidos en Pago (Cartera de Tesorería)</span>
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={agregarChequeCliente}
                        className="px-2.5 py-1 rounded-lg text-xs font-bold bg-purple-600 hover:bg-purple-500 text-white shadow-xs flex items-center gap-1 transition cursor-pointer"
                      >
                        <Plus className="w-3.5 h-3.5" />
                        <span>+ Agregar Otro Cheque</span>
                      </button>
                    </div>
                  </div>

                  {/* Lista Dinámica de Cheques Múltiples */}
                  {payChequesList.length > 0 ? (
                    <div className="space-y-2.5">
                      {payChequesList.map((chq, idx) => (
                        <div key={chq.id} className="p-3 rounded-xl bg-white dark:bg-slate-900 border border-purple-200 dark:border-slate-800 space-y-2 shadow-2xs">
                          <div className="flex items-center justify-between">
                            <span className="text-[11px] font-black uppercase text-purple-900 dark:text-purple-300 flex items-center gap-1.5">
                              <span>Cheque #{idx + 1}</span>
                              {chq.es_diferido ? (
                                <span className="px-1.5 py-0.5 rounded text-[9px] font-bold bg-amber-500/20 text-amber-600 border border-amber-500/30">Diferido</span>
                              ) : (
                                <span className="px-1.5 py-0.5 rounded text-[9px] font-bold bg-emerald-500/20 text-emerald-600 border border-emerald-500/30">Al Día</span>
                              )}
                            </span>
                            <div className="flex items-center gap-3">
                              <label className="flex items-center gap-1.5 text-[11px] text-slate-600 dark:text-slate-300 font-semibold cursor-pointer">
                                <input
                                  type="checkbox"
                                  checked={chq.es_diferido}
                                  onChange={e => actualizarChequeCliente(chq.id, "es_diferido", e.target.checked)}
                                  className="rounded text-purple-600"
                                />
                                <span>Diferido</span>
                              </label>
                              <button
                                type="button"
                                onClick={() => eliminarChequeCliente(chq.id)}
                                className="p-1 text-rose-500 hover:text-rose-700 hover:bg-rose-50 dark:hover:bg-rose-950/40 rounded transition cursor-pointer"
                                title="Eliminar Cheque"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>

                          <div className="grid grid-cols-1 sm:grid-cols-4 gap-2 text-xs">
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">N° Cheque</label>
                              <input
                                className="input-field text-xs font-mono py-1"
                                placeholder="00012345"
                                value={chq.numero}
                                onChange={e => actualizarChequeCliente(chq.id, "numero", e.target.value)}
                              />
                            </div>
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">Banco Emisor</label>
                              <select
                                className="input-field text-xs py-1"
                                value={chq.banco}
                                onChange={e => actualizarChequeCliente(chq.id, "banco", e.target.value)}
                              >
                                {BANCOS_PARAGUAY.map(b => (
                                  <option key={b} value={b}>{b}</option>
                                ))}
                                <option value="OTRO">OTRO BANCO</option>
                              </select>
                            </div>
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">Librador / Titular</label>
                              <input
                                className="input-field text-xs py-1"
                                placeholder="Nombre o Razón Social"
                                value={chq.librador}
                                onChange={e => actualizarChequeCliente(chq.id, "librador", e.target.value)}
                              />
                            </div>
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">RUC / C.I.</label>
                              <input
                                className="input-field text-xs font-mono py-1"
                                placeholder="Documento"
                                value={chq.ruc}
                                onChange={e => actualizarChequeCliente(chq.id, "ruc", e.target.value)}
                              />
                            </div>
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">Fecha Emisión</label>
                              <input
                                type="date"
                                className="input-field text-xs py-1"
                                value={chq.fecha_emision}
                                onChange={e => {
                                  const fEm = e.target.value
                                  actualizarChequeCliente(chq.id, "fecha_emision", fEm)
                                  if (chq.fecha_cobro && fEm && chq.fecha_cobro > fEm) {
                                    actualizarChequeCliente(chq.id, "es_diferido", true)
                                  }
                                }}
                              />
                            </div>
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">Fecha Cobro / Vence</label>
                              <input
                                type="date"
                                className="input-field text-xs py-1"
                                value={chq.fecha_cobro}
                                onChange={e => {
                                  const fecha = e.target.value
                                  actualizarChequeCliente(chq.id, "fecha_cobro", fecha)
                                  if (fecha > getTodayAsuncion() || (chq.fecha_emision && fecha > chq.fecha_emision)) {
                                    actualizarChequeCliente(chq.id, "es_diferido", true)
                                  }
                                }}
                              />
                            </div>
                            <div className="sm:col-span-2">
                              <label className="text-[9px] font-black text-purple-900 dark:text-purple-300 uppercase block mb-0.5">
                                Importe Cheque (₲)
                              </label>
                              <CurrencyInput
                                currency="PYG"
                                value={chq.monto}
                                onChangeValue={val => actualizarChequeCliente(chq.id, "monto", val)}
                                className="input-field text-xs font-mono font-bold bg-white dark:bg-slate-900 border-purple-300 py-1"
                              />
                            </div>
                          </div>
                        </div>
                      ))}

                      <div className="flex items-center justify-between text-xs pt-1 font-bold text-purple-900 dark:text-purple-300">
                        <span>Total ({payChequesList.length} {payChequesList.length === 1 ? "cheque" : "cheques"} en cartera):</span>
                        <span className="font-mono text-sm">{formatPYG(payChequesList.reduce((acc, c) => acc + (c.monto || 0), 0))}</span>
                      </div>

                      {(() => {
                        const totalChqs = payChequesList.reduce((acc, c) => acc + (c.monto || 0), 0)
                        const exc = totalChqs - montoTotalPago
                        if (payFormaPago === "cheque" && exc > 0 && montoTotalPago > 0) {
                          return (
                            <div className="p-2.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-300 dark:border-amber-800 text-[11px] text-amber-900 dark:text-amber-200 flex items-center justify-between gap-2">
                              <span>
                                <strong>Excedente a favor del cliente: {formatPYG(exc)}</strong> — Quedará <strong>RETENIDO</strong> hasta que se cobren en banco todos los cheques del recibo.
                              </span>
                              <span className="px-2 py-0.5 rounded-full bg-amber-200/80 dark:bg-amber-900 text-amber-900 dark:text-amber-200 font-black uppercase text-[9px] shrink-0">
                                Retenido por cheque
                              </span>
                            </div>
                          )
                        }
                        return null
                      })()}
                    </div>
                  ) : (
                    /* Formulario de Cheque Único */
                    <div className="space-y-2.5">
                      <div className={`grid grid-cols-1 ${payFormaPago === "mixto" ? "sm:grid-cols-4" : "sm:grid-cols-3"} gap-2.5 text-xs`}>
                        <div>
                          <label className="text-[10px] font-bold text-gray-500 uppercase block mb-1">N° de Cheque</label>
                          <input
                            className="input-field text-xs font-mono"
                            placeholder="00012345"
                            value={payChequeNumero}
                            onChange={e => setPayChequeNumero(e.target.value)}
                          />
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-gray-500 uppercase block mb-1">Banco Emisor</label>
                          <select
                            className="input-field text-xs"
                            value={payChequeBanco}
                            onChange={e => setPayChequeBanco(e.target.value)}
                          >
                            {BANCOS_PARAGUAY.map(b => (
                              <option key={b} value={b}>{b}</option>
                            ))}
                            <option value="OTRO">OTRO BANCO</option>
                          </select>
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-gray-500 uppercase block mb-1">Librador / Titular</label>
                          <input
                            className="input-field text-xs"
                            placeholder="Nombre o razón social"
                            value={payChequeLibrador}
                            onChange={e => setPayChequeLibrador(e.target.value)}
                          />
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-gray-500 uppercase block mb-1">RUC / CI Librador</label>
                          <input
                            className="input-field text-xs font-mono"
                            placeholder="Documento"
                            value={payChequeRuc}
                            onChange={e => setPayChequeRuc(e.target.value)}
                          />
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-gray-500 uppercase block mb-1">Fecha Emisión</label>
                          <input
                            type="date"
                            className="input-field text-xs"
                            value={payChequeFechaEmision}
                            onChange={e => setPayChequeFechaEmision(e.target.value)}
                          />
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-gray-500 uppercase block mb-1">Fecha Cobro / Vencimiento</label>
                          <input
                            type="date"
                            className="input-field text-xs"
                            value={payChequeFechaCobro}
                            onChange={e => setPayChequeFechaCobro(e.target.value)}
                          />
                        </div>
                        {payFormaPago === "mixto" && (
                          <div className="sm:col-span-2">
                            <label className="text-[10px] font-black text-purple-900 dark:text-purple-300 uppercase block mb-1">
                              Monto en Cheque (₲)
                            </label>
                            <CurrencyInput
                              currency="PYG"
                              value={payMontoCheque}
                              onChangeValue={val => setPayMontoCheque(val)}
                              className="input-field text-xs font-mono font-bold bg-white dark:bg-slate-900 border-purple-300"
                            />
                          </div>
                        )}
                      </div>

                      {payChequeFechaCobro > getTodayAsuncion() && (
                        <div className="text-[11px] font-bold text-purple-700 dark:text-purple-300 flex items-center gap-1.5">
                          <Clock className="w-3.5 h-3.5" />
                          <span>Cheque Diferido: quedará asentado en Cartera de Cheques a Depositar hasta la fecha de cobro indicada.</span>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}

              {/* 🎯 RESUMEN INTEGRAL DE COBRO MIXTO */}
              {payFormaPago === "mixto" && (
                <div className="p-3.5 rounded-xl bg-gradient-to-r from-emerald-50 via-teal-50 to-blue-50 dark:from-emerald-950/30 dark:via-teal-950/20 dark:to-blue-950/30 border border-emerald-200 dark:border-emerald-800/60 flex flex-col sm:flex-row items-center justify-between gap-3">
                  <div className="text-xs space-y-1">
                    <span className="font-black text-emerald-900 dark:text-emerald-200 block uppercase tracking-wide">
                      Resumen Desglosado del Cobro:
                    </span>
                    <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-slate-700 dark:text-slate-300 font-semibold">
                      {((payMontoPYG || 0) + Math.round((payMontoBRL || 0) * payTasaBRL) + Math.round((payMontoUSD || 0) * payTasaUSD)) > 0 && (
                        <span>💵 Efectivo: <b>{formatPYG((payMontoPYG || 0) + Math.round((payMontoBRL || 0) * payTasaBRL) + Math.round((payMontoUSD || 0) * payTasaUSD))}</b></span>
                      )}
                      {payMontoTransferencia > 0 && (
                        <span>📲 Transf: <b>{formatPYG(payMontoTransferencia)}</b></span>
                      )}
                      {payMontoDeposito > 0 && (
                        <span>📄 Depósito: <b>{formatPYG(payMontoDeposito)}</b></span>
                      )}
                      {payMontoTarjetaDebito > 0 && (
                        <span>💳 Débito: <b>{formatPYG(payMontoTarjetaDebito)}</b></span>
                      )}
                      {payMontoTarjetaCredito > 0 && (
                        <span>💳 Crédito: <b>{formatPYG(payMontoTarjetaCredito)}</b></span>
                      )}
                      {payMontoQR > 0 && (
                        <span>📱 QR: <b>{formatPYG(payMontoQR)}</b></span>
                      )}
                      {payMontoPIX > 0 && (
                        <span>💠 PIX: <b>{formatPYG(payMontoPIX)}</b></span>
                      )}
                      {(payChequesList.length > 0 ? payChequesList.reduce((acc, c) => acc + (c.monto || 0), 0) : (payMontoCheque || 0)) > 0 && (
                        <span>📑 Cheques: <b>{formatPYG(payChequesList.length > 0 ? payChequesList.reduce((acc, c) => acc + (c.monto || 0), 0) : payMontoCheque)}</b></span>
                      )}
                      {aplicaRetencion && montoRetencionFinal > 0 && (
                        <span>🏢 Ret. Tesakã: <b>{formatPYG(montoRetencionFinal)}</b></span>
                      )}
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <span className="text-[10px] uppercase font-bold text-slate-500 block">Total Cargado</span>
                    <span className="text-sm font-black font-mono text-emerald-600 dark:text-emerald-400">
                      {formatPYG(totalMixtoClienteCargado)}
                    </span>
                  </div>
                </div>
              )}

              {/* Herramienta de Pago Global en Cascada FIFO */}
              <div className="p-4 rounded-xl bg-indigo-50/60 dark:bg-slate-800/80 border border-indigo-200 dark:border-indigo-900/40 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-indigo-900 dark:text-indigo-300 flex items-center gap-1.5">
                    <Sparkles className="w-4 h-4 text-indigo-500" />
                    Pago Global en Cascada FIFO
                  </span>
                  <span className="text-[11px] text-gray-500">Amortiza las más viejas primero</span>
                </div>

                <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
                  <div className="relative flex-1">
                    <CurrencyInput
                      currency="PYG"
                      placeholder="Monto global que abonó el cliente..."
                      className={`input-field text-xs font-mono font-bold transition ${
                        payMontoGlobalError ? "border-rose-500 ring-2 ring-rose-200 dark:ring-rose-900/50" : ""
                      }`}
                      value={parseFloat(payMontoGlobal) || 0}
                      onChangeValue={(val) => {
                        setPayMontoGlobal(String(val))
                        if (payMontoGlobalError) setPayMontoGlobalError(null)
                      }}
                      onKeyDown={e => { if (e.key === "Enter") handleDistribuirFifo() }}
                    />
                  </div>
                  <button
                    onClick={() => handleDistribuirFifo()}
                    className="px-3.5 py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-bold transition flex items-center justify-center gap-1.5 shadow-sm shrink-0"
                  >
                    <span>Aplicar Cascada FIFO</span>
                  </button>
                  <button
                    onClick={() => {
                      const totalLote = pendingDocs
                        .filter(d => selectedBatchDocs[d.id] !== false)
                        .reduce((sum, d) => sum + (d.saldo_pendiente || 0), 0)
                      handleDistribuirFifo(totalLote)
                    }}
                    className="px-3 py-2 btn-outline text-xs text-gray-700 dark:text-gray-300 font-semibold shrink-0"
                    title="Cubre la totalidad de las facturas seleccionadas"
                  >
                    Saldar Lote Completo
                  </button>
                </div>
                {payMontoGlobalError && (
                  <div className="text-[11px] text-rose-600 dark:text-rose-400 font-bold flex items-center gap-1.5 mt-1.5 bg-rose-50 dark:bg-rose-950/40 p-2 rounded-lg border border-rose-200 dark:border-rose-900/60 animate-in fade-in duration-200">
                    <AlertTriangle className="w-3.5 h-3.5 text-rose-500 shrink-0" />
                    <span>{payMontoGlobalError}</span>
                  </div>
                )}
              </div>

              <div className="flex items-center justify-between pt-1">
                <span className="text-xs font-bold uppercase tracking-wider text-gray-500">
                  Lote de Facturas Pendientes ({pendingDocs.length})
                </span>
                <span className="text-[11px] text-gray-400">Podés desmarcar facturas o ajustar montos manualmente</span>
              </div>

              {pendingLoading ? (
                <div className="flex justify-center py-8"><Loader2 className="w-6 h-6 animate-spin text-primary" /></div>
              ) : pendingDocs.length === 0 ? (
                <div className="text-center py-6 text-gray-400 text-xs">Este cliente no tiene facturas pendientes de cobro</div>
              ) : (
                <div className="space-y-2">
                  {pendingDocs.map(doc => {
                    const isSelected = selectedBatchDocs[doc.id] !== false
                    const allocVal = parseFloat(allocations[doc.id] || "0")
                    const isTotal = allocVal >= doc.saldo_pendiente && allocVal > 0
                    const isPartial = allocVal > 0 && allocVal < doc.saldo_pendiente
                    const saldoRestante = Math.max(0, doc.saldo_pendiente - allocVal)

                    return (
                      <div
                        key={doc.id}
                        className={`p-3 rounded-xl border transition-all ${
                          isSelected
                            ? allocVal > 0
                              ? "bg-emerald-50/40 dark:bg-emerald-950/20 border-emerald-300 dark:border-emerald-800/60"
                              : "bg-white dark:bg-slate-800 border-gray-200 dark:border-slate-700"
                            : "bg-gray-50/50 dark:bg-slate-900/40 border-gray-200 dark:border-slate-800 opacity-60"
                        } flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs`}
                      >
                        <div className="flex items-start gap-3">
                          <button
                            type="button"
                            onClick={() => handleToggleDocBatch(doc.id)}
                            className="mt-0.5 text-gray-400 hover:text-indigo-600 dark:hover:text-indigo-400"
                            title={isSelected ? "Excluir del lote" : "Incluir en el lote"}
                          >
                            {isSelected ? (
                              <CheckSquare className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                            ) : (
                              <Square className="w-4 h-4" />
                            )}
                          </button>

                          <div>
                            <div className="flex items-center gap-2">
                              <span className="font-bold text-gray-900 dark:text-white font-mono">{doc.numero_documento}</span>
                              {isTotal && (
                                <span className="px-2 py-0.2 rounded-full bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-300 text-[10px] font-bold">
                                  Cancelada Total
                                </span>
                              )}
                              {isPartial && (
                                <span className="px-2 py-0.2 rounded-full bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300 text-[10px] font-bold">
                                  Pago Parcial
                                </span>
                              )}
                            </div>
                            <div className="text-gray-400 text-[11px] mt-0.5">
                              Vence: {doc.fecha_vencimiento || "—"} · Saldo actual: <span className="font-bold text-gray-700 dark:text-gray-300">{formatPYG(doc.saldo_pendiente)}</span>
                              {allocVal > 0 && (
                                <span className="ml-2 text-indigo-600 dark:text-indigo-400 font-medium">
                                  (Resta: {formatPYG(saldoRestante)})
                                </span>
                              )}
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-2 self-end sm:self-auto">
                          <CurrencyInput
                            currency="PYG"
                            placeholder="0"
                            className="input-field text-right w-36 font-mono font-bold text-xs"
                            value={parseFloat(allocations[doc.id]) || 0}
                            onChangeValue={(val) => setAllocations({ ...allocations, [doc.id]: String(val) })}
                            disabled={!isSelected}
                          />
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}

              {/* Resumen Total y Desglose Final con Diferencias */}
              <div className="p-4 rounded-xl bg-slate-900 text-white space-y-3 shadow-md border border-slate-800">
                <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                  <div>
                    <span className="text-xs font-bold text-slate-300 block">Facturas a Cancelar</span>
                    <span className="text-[11px] text-slate-400">
                      {Object.values(allocations).filter(v => (parseFloat(v) || 0) > 0).length} factura(s) amortizada(s) al 100%
                    </span>
                  </div>
                  <div className="text-right">
                    <span className="text-xl sm:text-2xl font-black text-white font-mono block">
                      {formatPYG(montoTotalPago)}
                    </span>
                    {payFormaPago === "efectivo" && (
                      <span className="text-xs font-bold text-amber-300 font-mono block">
                        Físico Entregado: {formatPYG(montoFisicoEntregadoGs)}
                      </span>
                    )}
                    {aplicaRetencion && montoRetencionFinal > 0 && (
                      <span className="text-xs font-bold text-emerald-400 font-mono block">
                        Neto a percibir: {formatPYG(Math.max(0, montoFisicoEntregadoGs - montoRetencionFinal))} (-{formatPYG(montoRetencionFinal)} Ret. IVA)
                      </span>
                    )}
                  </div>
                </div>

                {/* Badge de Compensación Inteligente */}
                {montoTotalPago > 0 && payFormaPago === "efectivo" && (
                  <div className="pt-2 border-t border-slate-800">
                    {tipoDiferenciaCompensacion === "descuento" && (
                      <div className="p-2.5 rounded-lg bg-amber-500/15 border border-amber-500/30 flex items-center justify-between text-xs text-amber-200">
                        <div className="flex items-center gap-2">
                          <span>🏷️</span>
                          <span>
                            Diferencia imputada a <b>Descuento Concedido</b>: <b className="font-mono text-amber-300">-{formatPYG(montoDiferenciaCompensacion)}</b> (se cancela el 100% de la deuda).
                          </span>
                        </div>
                        <span className="px-2 py-0.5 rounded text-[10px] font-black uppercase bg-amber-500 text-slate-950">
                          Cuenta 5.1.02
                        </span>
                      </div>
                    )}
                    {tipoDiferenciaCompensacion === "gastos_administrativos" && (
                      <div className="p-2.5 rounded-lg bg-blue-500/15 border border-blue-500/30 flex items-center justify-between text-xs text-blue-200">
                        <div className="flex items-center gap-2">
                          <span>💼</span>
                          <span>
                            Diferencia imputada a <b>Gastos Administrativos / Cobranza</b>: <b className="font-mono text-blue-300">+{formatPYG(montoDiferenciaCompensacion)}</b> (excedente ingresado a bóveda).
                          </span>
                        </div>
                        <span className="px-2 py-0.5 rounded text-[10px] font-black uppercase bg-blue-500 text-white">
                          Cuenta 4.2.01
                        </span>
                      </div>
                    )}
                    {tipoDiferenciaCompensacion === "exacto" && (
                      <div className="p-2 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-300 flex items-center gap-2">
                        <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                        <span>Pago 100% exacto y balanceado (₲ 0 diferencia).</span>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>

            {/* FOOTER FIJO / STICKY CON BOTÓN PROMINENTE DE COBRO */}
            <div className="shrink-0 p-4 sm:p-5 border-t border-gray-200 dark:border-slate-800 bg-white dark:bg-slate-950 z-20 shadow-2xl flex flex-col sm:flex-row items-center justify-between gap-3">
              <div className="text-xs text-gray-500 dark:text-slate-400 text-center sm:text-left">
                {montoTotalPago > 0 ? (() => {
                  const totalChqsFooter = payFormaPago === "cheque" && payChequesList.length > 0
                    ? payChequesList.reduce((acc, c) => acc + (c.monto || 0), 0)
                    : 0
                  const excChqsFooter = totalChqsFooter > montoTotalPago ? totalChqsFooter - montoTotalPago : 0
                  return (
                    <span>
                      {excChqsFooter > 0 ? (
                        <>
                          Total cheques: <b className="text-gray-900 dark:text-white font-mono">{formatPYG(totalChqsFooter)}</b>
                          <span> · Facturas: <b className="font-mono text-emerald-600 dark:text-emerald-400">{formatPYG(montoTotalPago)}</b></span>
                          <span> · Saldo retenido: <b className="font-mono text-amber-600 dark:text-amber-400">{formatPYG(excChqsFooter)}</b></span>
                        </>
                      ) : (
                        <>
                          Cobro listo: <b className="text-gray-900 dark:text-white font-mono">{formatPYG(montoTotalPago)}</b>
                          {aplicaRetencion && montoRetencionFinal > 0 && (
                            <span> · Percibido en {payFormaPago}: <b className="text-emerald-600 dark:text-emerald-400 font-mono">{formatPYG(montoEfectivoRecibido)}</b></span>
                          )}
                        </>
                      )}
                    </span>
                  )
                })() : (
                  <span className="text-amber-600 dark:text-amber-400 font-medium">
                    ⚠️ Ingresá un monto en la cascada FIFO o asigná valores a las facturas
                  </span>
                )}
              </div>

              <div className="flex items-center gap-3 w-full sm:w-auto justify-end">
                <button
                  type="button"
                  onClick={() => setShowPaymentModal(null)}
                  className="px-4 py-3 rounded-xl border border-gray-300 dark:border-slate-700 text-xs font-bold text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-slate-800 transition"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  onClick={handleSubmitPayment}
                  disabled={submittingPayment}
                  className={`w-full sm:w-auto px-7 py-3.5 rounded-xl text-sm font-black text-white shadow-xl flex items-center justify-center gap-2.5 active:scale-95 transition cursor-pointer ${
                    montoTotalPago > 0
                      ? (payFormaPago === "compensacion_interna"
                          ? "bg-gradient-to-r from-purple-600 via-indigo-600 to-indigo-700 hover:from-purple-500 hover:to-indigo-600 shadow-purple-600/30"
                          : "bg-gradient-to-r from-emerald-600 via-emerald-500 to-teal-600 hover:from-emerald-500 hover:to-teal-500 shadow-emerald-600/30")
                      : "bg-slate-500 hover:bg-slate-600 shadow-slate-900/20"
                  }`}
                >
                  {submittingPayment ? (
                    <>
                      <Loader2 className="w-5 h-5 animate-spin" />
                      <span>{payFormaPago === "compensacion_interna" ? "Procesando Compensación..." : "Procesando Cobro..."}</span>
                    </>
                  ) : payFormaPago === "compensacion_interna" ? (
                    <>
                      <RotateCcw className="w-5 h-5" />
                      <span>
                        🔄 CONFIRMAR COMPENSACIÓN ({formatPYG(montoTotalPago)})
                      </span>
                    </>
                  ) : (
                    <>
                      <CheckCircle2 className="w-5 h-5" />
                      <span>
                        💰 REGISTRAR COBRO ({formatPYG(
                          payFormaPago === "cheque" && payChequesList.length > 0
                            ? Math.max(montoTotalPago, payChequesList.reduce((acc, c) => acc + (c.monto || 0), 0))
                            : (aplicaRetencion ? montoEfectivoRecibido : montoTotalPago)
                        )})
                      </span>
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Inicio Rápido de Cobro desde Cabecera */}
      {showQuickCobroModal && (
        <div className="modal-overlay" onClick={() => setShowQuickCobroModal(false)}>
          <div className="modal-content max-w-xl" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-xl bg-emerald-500/10 text-emerald-500 flex items-center justify-center border border-emerald-500/20 shadow-sm">
                    <Wallet className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-base font-black text-gray-900 dark:text-white flex items-center gap-2">
                      Registrar Cobro · Seleccionar Cliente
                    </h3>
                    <p className="text-xs text-gray-500 mt-0.5">
                      {quickCustomerSearch.trim()
                        ? `Filtrando resultados para "${quickCustomerSearch.trim()}"`
                        : `Mostrando clientes con saldo pendiente de cobro (${debtorCustomers.length})`}
                    </p>
                  </div>
                </div>
                <button
                  onClick={() => setShowQuickCobroModal(false)}
                  className="p-1.5 rounded-lg text-gray-400 hover:text-gray-600 hover:bg-gray-100 dark:hover:bg-slate-800 transition"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>
            </div>

            <div className="p-6 space-y-4">
              <div className="relative">
                <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  placeholder="Escribí nombre, RUC o empresa vinculada..."
                  className="input-field text-xs pl-9 pr-8 w-full font-medium"
                  value={quickCustomerSearch}
                  onChange={e => setQuickCustomerSearch(e.target.value)}
                  autoFocus
                />
                {quickCustomerSearch && (
                  <button
                    onClick={() => setQuickCustomerSearch("")}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              <div className="flex items-center justify-between text-[11px] px-1 font-semibold text-gray-500">
                <span>
                  {quickCustomerSearch.trim()
                    ? `Coincidencias encontradas (${displayedQuickCustomers.length})`
                    : `Clientes con saldo pendiente (${displayedQuickCustomers.length})`}
                </span>
                {quickCustomerLoading && (
                  <span className="flex items-center gap-1 text-emerald-500">
                    <Loader2 className="w-3 h-3 animate-spin" /> Buscando...
                  </span>
                )}
              </div>

              {quickCustomerLoading && displayedQuickCustomers.length === 0 ? (
                <div className="flex flex-col items-center justify-center py-10 text-gray-400 gap-2">
                  <Loader2 className="w-6 h-6 animate-spin text-emerald-500" />
                  <span className="text-xs">Buscando clientes...</span>
                </div>
              ) : displayedQuickCustomers.length === 0 ? (
                <div className="text-center py-10 border border-dashed rounded-xl text-gray-400 space-y-1">
                  <p className="text-xs font-semibold text-gray-500">
                    {quickCustomerSearch.trim()
                      ? `No se encontraron clientes para "${quickCustomerSearch.trim()}"`
                      : "No hay clientes con saldo pendiente en este momento"}
                  </p>
                  <p className="text-[11px]">
                    Podés buscar por RUC o Razón Social para imputar un cobro anticipado.
                  </p>
                </div>
              ) : (
                <div className="max-h-80 overflow-y-auto divide-y divide-gray-100 dark:divide-gray-800 border rounded-xl shadow-inner">
                  {displayedQuickCustomers.map(c => (
                    <button
                      key={c.id}
                      onClick={() => {
                        setShowQuickCobroModal(false)
                        openPaymentModal(c.id, {
                          razon_social: c.razon_social || "Cliente sin nombre",
                          ruc: c.ruc,
                          empresa_vinculada: c.empresa_vinculada_nombre,
                        })
                      }}
                      className="w-full text-left p-3 hover:bg-emerald-50/70 dark:hover:bg-emerald-950/30 transition flex items-center justify-between text-xs group"
                    >
                      <div className="min-w-0 pr-3">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-extrabold text-gray-900 dark:text-white group-hover:text-emerald-600 dark:group-hover:text-emerald-400 transition truncate">
                            {c.razon_social || "Sin nombre"}
                          </span>
                          {c.total_documentos > 0 && (
                            <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                              {c.total_documentos} {c.total_documentos === 1 ? "factura" : "facturas"}
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-gray-400 font-mono mt-0.5">
                          CI/RUC: {c.ruc || "—"}
                        </div>
                        {c.empresa_vinculada_nombre && (
                          <div className="text-[10px] text-indigo-600 dark:text-indigo-400 font-semibold mt-0.5 flex items-center gap-1">
                            <span>🏛️ Empresa: {c.empresa_vinculada_nombre}</span>
                          </div>
                        )}
                      </div>

                      <div className="flex items-center gap-3 shrink-0">
                        {c.saldo_total > 0 ? (
                          <div className="text-right">
                            <div className="text-[9px] uppercase tracking-wider font-bold text-gray-400">
                              Saldo Pendiente
                            </div>
                            <div className="text-xs font-black text-rose-600 dark:text-rose-400 font-mono">
                              {formatPYG(c.saldo_total)}
                            </div>
                          </div>
                        ) : (
                          <div className="text-right">
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-400">
                              Al día
                            </span>
                          </div>
                        )}
                        <div className="px-2.5 py-1.5 rounded-lg bg-emerald-600 text-white font-bold flex items-center gap-1 group-hover:bg-emerald-500 transition shadow-sm">
                          <span>Cobrar</span>
                          <ArrowRight className="w-3.5 h-3.5" />
                        </div>
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="p-4 border-t bg-gray-50/50 dark:bg-slate-900/50 flex items-center justify-between rounded-b-2xl">
              <span className="text-[11px] text-gray-500">
                Tip: Imputación automática por antigüedad FIFO al seleccionar el cliente.
              </span>
              <button onClick={() => setShowQuickCobroModal(false)} className="btn-outline text-xs py-1.5 px-4">
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Confirmar Corte y Remisión a Empresa Vinculada */}
      {showRemitModal && selectedEmpresa && (
        <div className="modal-overlay" onClick={() => setShowRemitModal(false)}>
          <div
            className="modal-content max-w-2xl w-full flex flex-col max-h-[90vh] shadow-2xl rounded-2xl overflow-hidden bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800"
            onClick={e => e.stopPropagation()}
          >
            {/* Header */}
            <div className="p-5 border-b shrink-0 flex items-center justify-between bg-white dark:bg-slate-900">
              <div>
                <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                  <Send className="w-5 h-5 text-emerald-500" />
                  Corte y Remisión a Empresa Vinculada
                </h3>
                <p className="text-xs text-gray-500 mt-0.5">
                  Traspaso formal de la deuda a la empresa y liberación inmediata de crédito para los funcionarios.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowRemitModal(false)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-800 transition"
                title="Cerrar"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Body */}
            <div className="p-5 space-y-4 text-xs overflow-y-auto flex-1">
              {/* Tarjeta Empresa */}
              <div className="p-4 rounded-xl bg-slate-900 text-white space-y-2">
                <div className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Empresa Receptora</div>
                <div className="text-base font-black text-indigo-400">{selectedEmpresa}</div>
                {empresaPending && (
                  <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-800 text-[11px]">
                    <div>
                      Funcionarios con deuda: <strong className="text-white">{empresaPending.total_funcionarios ?? empresaPending.cantidad_funcionarios ?? totalFuncsInCutoff}</strong>
                    </div>
                    <div>
                      Total comprobantes: <strong className="text-emerald-400">{formatPYG(empresaPending.total_deuda ?? 0)}</strong>
                    </div>
                  </div>
                )}
              </div>

              {/* Configuración de Fechas */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="label-field">Período de Liquidación (Mes)</label>
                  <input
                    type="month"
                    className="input-field text-xs font-bold"
                    value={remitPeriodo}
                    onChange={e => setRemitPeriodo(e.target.value)}
                  />
                </div>
                <div>
                  <label className="label-field flex items-center justify-between">
                    <span>Fecha Tope de Corte</span>
                    <span className="text-[10px] text-indigo-500 font-normal">Hasta esta fecha inclusive</span>
                  </label>
                  <input
                    type="date"
                    className="input-field text-xs font-bold cursor-pointer"
                    value={remitFechaCorte}
                    onChange={e => handleRemitFechaCorteChange(e.target.value)}
                  />
                </div>
              </div>

              {/* Selector de Alcance del Lote */}
              <div className="space-y-1.5">
                <label className="label-field text-gray-700 dark:text-gray-300 font-bold flex items-center justify-between">
                  <span>Alcance / Destino del Lote</span>
                  <span className="text-[10px] text-gray-500 font-normal">Segregación de cartera</span>
                </label>
                <div className="grid grid-cols-3 gap-2">
                  <button
                    type="button"
                    onClick={() => handleRemitTipoDestinoChange("personal")}
                    className={`p-2.5 rounded-xl border text-center transition flex flex-col items-center gap-1 ${
                      remitTipoDestino === "personal"
                        ? "border-emerald-500 bg-emerald-50/70 dark:bg-emerald-950/40 text-emerald-900 dark:text-emerald-200 ring-2 ring-emerald-500/20 shadow-sm"
                        : "border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/40 text-gray-700 dark:text-gray-300"
                    }`}
                  >
                    <Users className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                    <span className="font-extrabold text-[11px]">Nómina Personal</span>
                    <span className="text-[9px] text-gray-500 dark:text-gray-400 leading-tight">Solo funcionarios</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => handleRemitTipoDestinoChange("empresa")}
                    className={`p-2.5 rounded-xl border text-center transition flex flex-col items-center gap-1 ${
                      remitTipoDestino === "empresa"
                        ? "border-blue-500 bg-blue-50/70 dark:bg-blue-950/40 text-blue-900 dark:text-blue-200 ring-2 ring-blue-500/20 shadow-sm"
                        : "border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/40 text-gray-700 dark:text-gray-300"
                    }`}
                  >
                    <Building className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                    <span className="font-extrabold text-[11px]">Empresa Directa</span>
                    <span className="text-[9px] text-gray-500 dark:text-gray-400 leading-tight">Solo institucional</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => handleRemitTipoDestinoChange("todos")}
                    className={`p-2.5 rounded-xl border text-center transition flex flex-col items-center gap-1 ${
                      remitTipoDestino === "todos"
                        ? "border-indigo-500 bg-indigo-50/70 dark:bg-indigo-950/40 text-indigo-900 dark:text-indigo-200 ring-2 ring-indigo-500/20 shadow-sm"
                        : "border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/40 text-gray-700 dark:text-gray-300"
                    }`}
                  >
                    <Layers className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                    <span className="font-extrabold text-[11px]">Consolidar Todo</span>
                    <span className="text-[9px] text-gray-500 dark:text-gray-400 leading-tight">Personal + Empresa</span>
                  </button>
                </div>
              </div>

              {/* Selector de Modalidad */}
              <div className="space-y-1.5">
                <label className="label-field text-gray-700 dark:text-gray-300 font-bold">
                  Modalidad del Corte
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <button
                    type="button"
                    onClick={() => setRemitModo("completo")}
                    className={`p-3 rounded-xl border text-left transition flex flex-col justify-between ${
                      remitModo === "completo"
                        ? "border-emerald-500 bg-emerald-50/60 dark:bg-emerald-950/30 text-emerald-900 dark:text-emerald-200 ring-2 ring-emerald-500/20 shadow-sm"
                        : "border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/40 text-gray-700 dark:text-gray-300"
                    }`}
                  >
                    <div className="flex items-center justify-between w-full mb-1">
                      <span className="font-extrabold text-xs flex items-center gap-1.5">
                        <Building2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                        Corte Completo (Todos)
                      </span>
                      {remitModo === "completo" && <CheckCircle2 className="w-4 h-4 text-emerald-500" />}
                    </div>
                    <p className="text-[11px] text-gray-500 dark:text-gray-400 leading-snug">
                      Incluir el 100% de los <strong>{totalDocsInCutoff} comprobantes</strong> emitidos hasta el {remitFechaCorte}.
                    </p>
                  </button>

                  <button
                    type="button"
                    onClick={() => setRemitModo("selectivo")}
                    className={`p-3 rounded-xl border text-left transition flex flex-col justify-between ${
                      remitModo === "selectivo"
                        ? "border-indigo-500 bg-indigo-50/60 dark:bg-indigo-950/30 text-indigo-900 dark:text-indigo-200 ring-2 ring-indigo-500/20 shadow-sm"
                        : "border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/40 text-gray-700 dark:text-gray-300"
                    }`}
                  >
                    <div className="flex items-center justify-between w-full mb-1">
                      <span className="font-extrabold text-xs flex items-center gap-1.5">
                        <Filter className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                        Corte Selectivo
                      </span>
                      {remitModo === "selectivo" && <CheckCircle2 className="w-4 h-4 text-indigo-500" />}
                    </div>
                    <p className="text-[11px] text-gray-500 dark:text-gray-400 leading-snug">
                      Elegir manualmente funcionarios o comprobantes específicos a incluir en este corte.
                    </p>
                  </button>
                </div>
              </div>

              {/* Panel de Selección para Corte Selectivo */}
              {remitModo === "selectivo" && (
                <div className="p-3.5 rounded-xl border border-indigo-200 dark:border-indigo-900/60 bg-indigo-50/30 dark:bg-slate-900/60 space-y-3">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-bold text-gray-900 dark:text-white text-xs">
                        Selección de Comprobantes
                      </span>
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-indigo-100 dark:bg-indigo-950 text-indigo-700 dark:text-indigo-300">
                        {selectedFuncsCount} de {totalFuncsInCutoff} funcionarios ({selectedRemitDocIds.size} de {totalDocsInCutoff} vales)
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => toggleSelectAllDocs(true)}
                        className="text-[11px] text-indigo-600 dark:text-indigo-400 font-bold hover:underline"
                      >
                        Marcar Todos
                      </button>
                      <span className="text-gray-300 dark:text-gray-700">|</span>
                      <button
                        type="button"
                        onClick={() => toggleSelectAllDocs(false)}
                        className="text-[11px] text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 font-bold hover:underline"
                      >
                        Desmarcar Todos
                      </button>
                    </div>
                  </div>

                  {/* Buscador */}
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
                    <input
                      type="text"
                      className="input-field text-xs pl-8 py-1.5"
                      placeholder="Filtrar por nombre o CI del funcionario..."
                      value={remitSearchFilter}
                      onChange={(e) => setRemitSearchFilter(e.target.value)}
                    />
                  </div>

                  {/* Lista de funcionarios con desglose */}
                  <div className="max-h-60 overflow-y-auto divide-y divide-gray-100 dark:divide-slate-800 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
                    {filteredFuncionarios.length === 0 ? (
                      <div className="text-center py-6 text-gray-400 text-xs">
                        No hay funcionarios que coincidan con la búsqueda.
                      </div>
                    ) : (
                      filteredFuncionarios.map((f: any) => {
                        const docs = f.documentos || []
                        const allSelected = docs.length > 0 && docs.every((d: any) => selectedRemitDocIds.has(d.id))
                        const someSelected = docs.some((d: any) => selectedRemitDocIds.has(d.id))
                        const isExpanded = expandedFuncionarioId === f.customer_id
                        const montoFuncSeleccionado = docs
                          .filter((d: any) => selectedRemitDocIds.has(d.id))
                          .reduce((acc: number, d: any) => acc + Number(d.saldo_pendiente || 0), 0)

                        return (
                          <div key={f.customer_id} className="p-2.5 hover:bg-slate-50 dark:hover:bg-slate-800/40 transition">
                            <div className="flex items-center justify-between gap-2">
                              <div className="flex items-center gap-2.5 min-w-0">
                                <button
                                  type="button"
                                  onClick={() => toggleFuncionarioDocs(f)}
                                  className="p-0.5 rounded text-gray-500 hover:text-emerald-600 transition shrink-0"
                                >
                                  {allSelected ? (
                                    <CheckSquare className="w-4 h-4 text-emerald-600" />
                                  ) : someSelected ? (
                                    <div className="w-4 h-4 border-2 border-emerald-600 rounded bg-emerald-100 dark:bg-emerald-950 flex items-center justify-center">
                                      <div className="w-2 h-2 bg-emerald-600 rounded-sm" />
                                    </div>
                                  ) : (
                                    <Square className="w-4 h-4 text-gray-400" />
                                  )}
                                </button>
                                <div className="min-w-0">
                                  <div className="font-bold text-gray-900 dark:text-white truncate text-xs flex items-center gap-1.5">
                                    <span>{f.customer_name || f.customer_nombre || "Funcionario"}</span>
                                    {(f.customer_ruc || f.ci_numero) && (
                                      <span className="text-[10px] text-gray-400 font-normal">
                                        CI: {f.ci_numero || f.customer_ruc}
                                      </span>
                                    )}
                                  </div>
                                  <div className="text-[10px] text-gray-500">
                                    {docs.length} comprobante{docs.length !== 1 ? "s" : ""}
                                    {someSelected && (
                                      <span className="ml-1 text-emerald-600 dark:text-emerald-400 font-semibold">
                                        ({formatPYG(montoFuncSeleccionado)} de {formatPYG(f.saldo_total)})
                                      </span>
                                    )}
                                  </div>
                                </div>
                              </div>

                              <div className="flex items-center gap-2 shrink-0">
                                <span className="font-mono font-bold text-xs text-gray-900 dark:text-white">
                                  {formatPYG(f.saldo_total)}
                                </span>
                                {docs.length > 0 && (
                                  <button
                                    type="button"
                                    onClick={() => setExpandedFuncionarioId(isExpanded ? null : f.customer_id)}
                                    className="p-1 rounded hover:bg-gray-100 dark:hover:bg-slate-800 text-gray-400"
                                    title="Ver comprobantes individuales"
                                  >
                                    {isExpanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                                  </button>
                                )}
                              </div>
                            </div>

                            {/* Desglose individual expandible */}
                            {isExpanded && (
                              <div className="mt-2 pl-7 pr-2 py-1.5 space-y-1 bg-slate-50/70 dark:bg-slate-800/50 rounded-lg border border-slate-200/60 dark:border-slate-700/60">
                                {docs.map((d: any) => {
                                  const isDocSelected = selectedRemitDocIds.has(d.id)
                                  return (
                                    <div
                                      key={d.id}
                                      onClick={() => toggleSingleDoc(d.id)}
                                      className="flex items-center justify-between py-1 px-1.5 rounded cursor-pointer hover:bg-white dark:hover:bg-slate-800 text-[11px]"
                                    >
                                      <div className="flex items-center gap-2">
                                        <input
                                          type="checkbox"
                                          checked={isDocSelected}
                                          onChange={() => {}}
                                          className="rounded border-gray-300 text-emerald-600 focus:ring-emerald-500 cursor-pointer"
                                        />
                                        <span className="font-mono font-medium text-gray-700 dark:text-gray-300">
                                          {d.numero_documento}
                                        </span>
                                        <span className="text-[10px] text-gray-400">
                                          {d.fecha_emision ? formatDate(d.fecha_emision) : ""}
                                        </span>
                                      </div>
                                      <span className="font-mono font-bold text-gray-900 dark:text-white">
                                        {formatPYG(d.saldo_pendiente)}
                                      </span>
                                    </div>
                                  )
                                })}
                              </div>
                            )}
                          </div>
                        )
                      })
                    )}
                  </div>
                </div>
              )}

              {/* Notas */}
              <div>
                <label className="label-field">Notas u Observaciones del Lote</label>
                <textarea
                  className="input-field text-xs h-16"
                  placeholder="Ej: Remisión nómina mensual correspondiente a los consumos de supermercado..."
                  value={remitNotas}
                  onChange={e => setRemitNotas(e.target.value)}
                />
              </div>

              {/* Resumen e Impacto de Crédito */}
              <div className="p-3.5 rounded-xl bg-emerald-50 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-800/40 text-[11px] text-emerald-900 dark:text-emerald-300 space-y-2">
                <div className="flex items-center justify-between font-bold border-b border-emerald-200/60 dark:border-emerald-800/60 pb-1.5">
                  <span>Monto Total a Remitir a la Empresa:</span>
                  <span className="font-mono text-sm font-black text-emerald-700 dark:text-emerald-300">
                    {formatPYG(remitModo === "selectivo" ? selectedTotalMonto : (empresaPending?.total_deuda ?? 0))}
                  </span>
                </div>
                <div className="grid grid-cols-2 gap-2 text-[11px]">
                  <div>
                    Funcionarios con crédito liberado: <strong>{remitModo === "selectivo" ? selectedFuncsCount : (empresaPending?.total_funcionarios ?? totalFuncsInCutoff)}</strong>
                  </div>
                  <div>
                    Comprobantes traspasados: <strong>{remitModo === "selectivo" ? selectedRemitDocIds.size : (empresaPending?.total_documentos ?? totalDocsInCutoff)}</strong>
                  </div>
                </div>
                <div className="pt-1 text-[10.5px] leading-relaxed text-emerald-800 dark:text-emerald-300/90">
                  ✅ <strong>Efecto Inmediato de Línea de Crédito:</strong> Al confirmar la remisión, los comprobantes incluidos pasarán a <code>REMITIDO_EMPRESA</code> y el cupo de crédito disponible de los funcionarios se reestablecerá instantáneamente para que sigan comprando.
                </div>
              </div>
            </div>

            {/* Footer */}
            <div className="p-4 border-t flex items-center justify-between shrink-0 bg-white dark:bg-slate-900">
              <button onClick={() => setShowRemitModal(false)} className="btn-ghost text-xs">
                Cancelar
              </button>
              <button
                onClick={handleExecuteRemit}
                disabled={remitting || (remitModo === "selectivo" && selectedRemitDocIds.size === 0)}
                className="btn-primary bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center gap-2"
              >
                {remitting ? <Loader2 className="w-4 h-4 animate-spin" /> : "Confirmar y Remitir Deuda"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Cobro de Remisión por Empresa Vinculada */}
      {showPayRemissionModal && (
        <div className="modal-overlay" onClick={() => setShowPayRemissionModal(null)}>
          <div
            className={`modal-content ${payRemForm.forma_pago === "mixto" ? "max-w-3xl" : "max-w-lg"} w-full flex flex-col max-h-[90vh] shadow-2xl rounded-2xl overflow-hidden bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 transition-all`}
            onClick={e => e.stopPropagation()}
          >
            <div className="p-5 border-b shrink-0 flex items-center justify-between bg-white dark:bg-slate-900">
              <div>
                <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                  <DollarSign className="w-5 h-5 text-emerald-500" />
                  Registrar Pago de Empresa Vinculada
                </h3>
                <p className="text-xs text-gray-500 mt-0.5">
                  Ingreso a tesorería de transferencias, cheques, retenciones o efectivo para cancelar el lote remitido.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowPayRemissionModal(null)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-800 transition"
                title="Cerrar"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-5 space-y-4 text-xs overflow-y-auto flex-1">
              <div className="p-3.5 rounded-xl bg-slate-900 text-white space-y-1">
                <div className="text-[10px] font-bold text-slate-400 uppercase">Lote de Remisión</div>
                <div className="text-sm font-black text-indigo-400">{showPayRemissionModal.numero_remision} · {showPayRemissionModal.empresa_vinculada_nombre}</div>
                <div className="text-xs text-slate-300">Saldo pendiente: <strong className="text-amber-400 font-mono">{formatPYG(showPayRemissionModal.saldo_pendiente)}</strong></div>
              </div>

              {/* Selector de Forma de Pago y Fecha */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="label-field">Forma de Pago</label>
                  <select
                    className="input-field text-xs font-semibold"
                    value={payRemForm.forma_pago}
                    onChange={e => setPayRemForm({ ...payRemForm, forma_pago: e.target.value })}
                  >
                    <option value="transferencia">Transferencia Bancaria (SIPAP)</option>
                    <option value="mixto">Pago Mixto / Combinado (Multimoneda + Cheques + Bancos + Retención)</option>
                    <option value="deposito_bancario">Depósito Bancario (Boleta / Cta. Cte.)</option>
                    <option value="cheque">Cheque Corporativo</option>
                    <option value="efectivo">Efectivo en Bóveda</option>
                  </select>
                </div>
                <div>
                  <label className="label-field">Fecha de Pago</label>
                  <input
                    type="date"
                    className="input-field text-xs"
                    value={payRemForm.fecha_pago}
                    onChange={e => setPayRemForm({ ...payRemForm, fecha_pago: e.target.value })}
                  />
                </div>
              </div>

              {/* ⚖️ BALANZA INTERACTIVA DE COBRO MIXTO DE REMISIÓN */}
              {payRemForm.forma_pago === "mixto" ? (
                <div className={`p-4 rounded-2xl border transition-all ${
                  diferenciaCierreRemision === 0
                    ? "bg-emerald-500/10 border-emerald-500/40 text-emerald-950 dark:text-emerald-100 shadow-sm"
                    : diferenciaCierreRemision > 0
                    ? "bg-amber-500/10 border-amber-500/40 text-amber-950 dark:text-amber-100 shadow-sm"
                    : "bg-blue-500/10 border-blue-500/40 text-blue-950 dark:text-blue-100 shadow-sm"
                }`}>
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-[11px] font-black uppercase tracking-wider text-slate-500 dark:text-slate-400">
                          Balanza de Cobro Combinado
                        </span>
                        {diferenciaCierreRemision === 0 ? (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase bg-emerald-600 text-white shadow-xs flex items-center gap-1">
                            <CheckCircle2 className="w-3 h-3" />
                            Monto 100% Cubierto y Cerrado
                          </span>
                        ) : diferenciaCierreRemision > 0 ? (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase bg-amber-500 text-slate-950 shadow-xs flex items-center gap-1">
                            <AlertTriangle className="w-3 h-3 text-slate-950" />
                            Falta Cubrir: {formatPYG(diferenciaCierreRemision)}
                          </span>
                        ) : (
                          <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase bg-blue-600 text-white shadow-xs">
                            ℹ️ Excede por: {formatPYG(Math.abs(diferenciaCierreRemision))}
                          </span>
                        )}
                      </div>
                      <div className="flex items-baseline gap-4 text-xs font-bold">
                        <span>Saldo Lote: <strong className="font-mono text-sm text-slate-900 dark:text-white">{formatPYG(saldoPendienteRemision)}</strong></span>
                        <span>Total Cargado: <strong className="font-mono text-sm text-emerald-600 dark:text-emerald-400">{formatPYG(totalMixtoRemisionCargado)}</strong></span>
                      </div>
                    </div>

                    {/* Botones de Auto-Calce Rápido de la diferencia */}
                    {diferenciaCierreRemision > 0 && (
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="text-[10px] font-black uppercase text-slate-500 tracking-wider">Calzar Restante:</span>
                        <button
                          type="button"
                          onClick={() => calzarDiferenciaRemision("transferencia")}
                          className="px-2.5 py-1 rounded-lg text-xs font-bold bg-blue-600 hover:bg-blue-500 text-white shadow-xs transition cursor-pointer"
                          title="Sumar diferencia a Transferencia SIPAP"
                        >
                          + Transferencia
                        </button>
                        <button
                          type="button"
                          onClick={() => calzarDiferenciaRemision("cheque")}
                          className="px-2.5 py-1 rounded-lg text-xs font-bold bg-purple-600 hover:bg-purple-500 text-white shadow-xs transition cursor-pointer"
                          title="Calzar en Cheque Corporativo"
                        >
                          + Cheque
                        </button>
                        <button
                          type="button"
                          onClick={() => calzarDiferenciaRemision("pyg")}
                          className="px-2.5 py-1 rounded-lg text-xs font-bold bg-amber-600 hover:bg-amber-500 text-white shadow-xs transition cursor-pointer"
                          title="Sumar diferencia a Efectivo en Guaraníes"
                        >
                          + Efectivo Gs.
                        </button>
                        <button
                          type="button"
                          onClick={() => calzarDiferenciaRemision("deposito")}
                          className="px-2.5 py-1 rounded-lg text-xs font-bold bg-sky-600 hover:bg-sky-500 text-white shadow-xs transition cursor-pointer"
                          title="Sumar diferencia a Boleta de Depósito"
                        >
                          + Depósito
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                /* Monto único cuando forma de pago no es mixto */
                <div>
                  <label className="label-field flex items-center justify-between">
                    <span>Monto a Cancelar (₲)</span>
                    <span className="text-[10px] text-gray-500 font-normal">
                      Saldo del lote: <strong>{formatPYG(showPayRemissionModal.saldo_pendiente)}</strong>
                    </span>
                  </label>
                  <CurrencyInput
                    value={payRemForm.monto}
                    onChangeValue={(numVal) => setPayRemForm({ ...payRemForm, monto: numVal })}
                    currency="PYG"
                    className="input-field text-xs font-mono font-bold"
                    placeholder="0"
                  />
                  {(() => {
                    const m = typeof payRemForm.monto === 'number' ? payRemForm.monto : parseFloat(String(payRemForm.monto).replace(/\./g, '').replace(',', '.')) || 0
                    const saldo = Number(showPayRemissionModal.saldo_pendiente || 0)
                    const remanente = Math.max(0, saldo - m)
                    if (m > 0 && remanente > 0) {
                      return (
                        <p className="text-[11px] text-amber-600 dark:text-amber-400 font-medium mt-1 flex items-center gap-1">
                          ⚠️ <strong>Pago Parcial:</strong> Quedará un saldo pendiente de <strong>{formatPYG(remanente)}</strong> en este lote.
                        </p>
                      )
                    }
                    if (m >= saldo && saldo > 0) {
                      return (
                        <p className="text-[11px] text-emerald-600 dark:text-emerald-400 font-medium mt-1 flex items-center gap-1">
                          ✓ <strong>Cancelación Total:</strong> Se saldará el 100% de la remisión.
                        </p>
                      )
                    }
                    return null
                  })()}
                </div>
              )}

              {/* 💵 PANEL DE EFECTIVO MULTIMONEDA PARA REMISIÓN (Cuando es mixto o efectivo) */}
              {(payRemForm.forma_pago === "efectivo" || payRemForm.forma_pago === "mixto") && (
                <div className="p-3.5 rounded-xl bg-amber-50/70 dark:bg-amber-950/20 border border-amber-200 dark:border-amber-900/40 space-y-2.5">
                  <div className="flex items-center justify-between text-xs font-bold text-amber-900 dark:text-amber-300">
                    <span className="flex items-center gap-2">
                      <Banknote className="w-4 h-4 text-emerald-600" />
                      <span>Efectivo Multimoneda en Bóveda</span>
                    </span>
                    <span className="text-xs font-mono text-emerald-600 dark:text-emerald-400">
                      Total Efectivo: {formatPYG((payRemForm.monto_pyg || 0) + Math.round((payRemForm.monto_brl || 0) * (payRemForm.tasa_brl || cotizacion.BRL)) + Math.round((payRemForm.monto_usd || 0) * (payRemForm.tasa_usd || cotizacion.USD)))}
                    </span>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                    {/* PYG */}
                    <div className="p-2.5 rounded-xl bg-white dark:bg-slate-900 border border-amber-200/80 dark:border-slate-800 shadow-2xs">
                      <label className="text-[10px] font-black text-slate-500 uppercase block mb-1">
                        🪙 Guaraníes (PYG)
                      </label>
                      <CurrencyInput
                        currency="PYG"
                        value={payRemForm.monto_pyg || 0}
                        onChangeValue={(num) => setPayRemForm({ ...payRemForm, monto_pyg: num })}
                        placeholder="0"
                        className="input-field text-right font-mono font-bold text-xs"
                      />
                    </div>

                    {/* BRL */}
                    <div className="p-2.5 rounded-xl bg-white dark:bg-slate-900 border border-amber-200/80 dark:border-slate-800 shadow-2xs space-y-1.5">
                      <div className="flex items-center justify-between">
                        <label className="text-[10px] font-black text-slate-500 uppercase">
                          💵 Reales (BRL)
                        </label>
                        <div className="flex items-center gap-1">
                          <span className="text-[9px] font-bold text-slate-400">Cotiz:</span>
                          <CurrencyInput
                            currency="PYG"
                            value={payRemForm.tasa_brl || cotizacion.BRL}
                            onChangeValue={(val) => setPayRemForm({ ...payRemForm, tasa_brl: val > 0 ? val : 1 })}
                            placeholder="1.450"
                            className="input-field text-right font-mono font-bold text-[10px] py-0.5 px-1.5 w-16 h-5 bg-slate-100 dark:bg-slate-800"
                          />
                        </div>
                      </div>
                      <CurrencyInput
                        currency="BRL"
                        value={payRemForm.monto_brl || 0}
                        onChangeValue={(num) => setPayRemForm({ ...payRemForm, monto_brl: num })}
                        placeholder="0,00"
                        className="input-field text-right font-mono font-bold text-xs"
                      />
                      {(payRemForm.monto_brl || 0) > 0 && (
                        <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-mono font-bold block text-right">
                          ≈ {formatPYG(Math.round((payRemForm.monto_brl || 0) * (payRemForm.tasa_brl || cotizacion.BRL)))}
                        </span>
                      )}
                    </div>

                    {/* USD */}
                    <div className="p-2.5 rounded-xl bg-white dark:bg-slate-900 border border-amber-200/80 dark:border-slate-800 shadow-2xs space-y-1.5">
                      <div className="flex items-center justify-between">
                        <label className="text-[10px] font-black text-slate-500 uppercase">
                          💵 Dólares (USD)
                        </label>
                        <div className="flex items-center gap-1">
                          <span className="text-[9px] font-bold text-slate-400">Cotiz:</span>
                          <CurrencyInput
                            currency="PYG"
                            value={payRemForm.tasa_usd || cotizacion.USD}
                            onChangeValue={(val) => setPayRemForm({ ...payRemForm, tasa_usd: val > 0 ? val : 1 })}
                            placeholder="7.800"
                            className="input-field text-right font-mono font-bold text-[10px] py-0.5 px-1.5 w-16 h-5 bg-slate-100 dark:bg-slate-800"
                          />
                        </div>
                      </div>
                      <CurrencyInput
                        currency="USD"
                        value={payRemForm.monto_usd || 0}
                        onChangeValue={(num) => setPayRemForm({ ...payRemForm, monto_usd: num })}
                        placeholder="0.00"
                        className="input-field text-right font-mono font-bold text-xs"
                      />
                      {(payRemForm.monto_usd || 0) > 0 && (
                        <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-mono font-bold block text-right">
                          ≈ {formatPYG(Math.round((payRemForm.monto_usd || 0) * (payRemForm.tasa_usd || cotizacion.USD)))}
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* 🏦 PANEL DE BANCOS Y CANALES DIGITALES PARA REMISIÓN */}
              {(payRemForm.forma_pago === "transferencia" || payRemForm.forma_pago === "deposito_bancario" || payRemForm.forma_pago === "mixto") && (
                <div className="p-3.5 rounded-xl bg-blue-50/70 dark:bg-blue-950/20 border border-blue-200 dark:border-blue-900/40 space-y-3">
                  <div className="flex items-center justify-between text-xs font-bold text-blue-900 dark:text-blue-300">
                    <span className="flex items-center gap-2">
                      <Landmark className="w-4 h-4 text-blue-600" />
                      <span>{payRemForm.forma_pago === "deposito_bancario" ? "Cuenta Bancaria Receptora del Depósito" : "Cuenta Bancaria Receptora"}</span>
                    </span>
                    <span className="text-[11px] font-normal text-blue-700 dark:text-blue-400">
                      Acreditación en Tesorería
                    </span>
                  </div>

                  <div>
                    <select
                      className="input-field text-xs w-full font-medium"
                      value={payRemForm.bank_account_id}
                      onChange={e => setPayRemForm({ ...payRemForm, bank_account_id: e.target.value })}
                    >
                      {bankAccounts.map(b => (
                        <option key={b.id} value={b.id}>
                          {b.banco_nombre} — {b.tipo_cuenta ? b.tipo_cuenta.replace('_', ' ').toUpperCase() : 'Cta.'} {b.numero_cuenta} ({b.moneda}) · Saldo: {formatPYG(b.saldo_actual)}
                        </option>
                      ))}
                    </select>
                  </div>

                  {payRemForm.forma_pago === "mixto" ? (
                    <div className="space-y-3 pt-2 border-t border-blue-200/60 dark:border-blue-900/40">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        {/* Transferencia SIPAP */}
                        <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1.5 shadow-2xs">
                          <label className="text-[10px] font-bold text-blue-900 dark:text-blue-300 uppercase block">
                            📲 Transferencia SIPAP (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payRemForm.monto_transferencia || 0}
                            onChangeValue={val => setPayRemForm({ ...payRemForm, monto_transferencia: val })}
                            className="input-field text-xs font-mono font-bold border-blue-300"
                            placeholder="0"
                          />
                          <div className="grid grid-cols-2 gap-1.5 pt-1">
                            <input
                              type="date"
                              className="input-field text-[11px] border-blue-200 py-1"
                              value={payRemForm.fecha_transferencia}
                              onChange={e => setPayRemForm({ ...payRemForm, fecha_transferencia: e.target.value })}
                              title="Fecha Operación"
                            />
                            <input
                              type="text"
                              className="input-field text-[11px] font-mono border-blue-200 py-1"
                              placeholder="N° Ref. SIPAP"
                              value={payRemForm.referencia_transferencia}
                              onChange={e => setPayRemForm({ ...payRemForm, referencia_transferencia: e.target.value })}
                            />
                          </div>
                        </div>

                        {/* Depósito Bancario en Cta. Cte. */}
                        <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1.5 shadow-2xs">
                          <label className="text-[10px] font-bold text-blue-900 dark:text-blue-300 uppercase block">
                            📄 Depósito Bancario Cta. Cte. (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payRemForm.monto_deposito || 0}
                            onChangeValue={val => setPayRemForm({ ...payRemForm, monto_deposito: val })}
                            className="input-field text-xs font-mono font-bold border-blue-300"
                            placeholder="0"
                          />
                          <input
                            type="text"
                            className="input-field text-[11px] font-mono border-blue-200 py-1"
                            placeholder="N° Boleta de Depósito"
                            value={payRemForm.referencia_deposito}
                            onChange={e => setPayRemForm({ ...payRemForm, referencia_deposito: e.target.value })}
                          />
                        </div>
                      </div>

                      {/* Tarjetas y Digitales */}
                      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
                        <div className="p-2 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1">
                          <label className="text-[10px] font-bold text-slate-600 dark:text-slate-300 uppercase block">
                            💳 Tarjeta Débito (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payRemForm.monto_tarjeta_debito || 0}
                            onChangeValue={val => setPayRemForm({ ...payRemForm, monto_tarjeta_debito: val })}
                            className="input-field text-xs font-mono font-bold border-blue-200"
                            placeholder="0"
                          />
                          <input
                            type="text"
                            className="input-field text-[10px] font-mono border-blue-200 py-0.5 px-1.5"
                            placeholder="Voucher"
                            value={payRemForm.voucher_tarjeta_debito}
                            onChange={e => setPayRemForm({ ...payRemForm, voucher_tarjeta_debito: e.target.value })}
                          />
                        </div>

                        <div className="p-2 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1">
                          <label className="text-[10px] font-bold text-slate-600 dark:text-slate-300 uppercase block">
                            💳 Tarjeta Crédito (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payRemForm.monto_tarjeta_credito || 0}
                            onChangeValue={val => setPayRemForm({ ...payRemForm, monto_tarjeta_credito: val })}
                            className="input-field text-xs font-mono font-bold border-blue-200"
                            placeholder="0"
                          />
                          <input
                            type="text"
                            className="input-field text-[10px] font-mono border-blue-200 py-0.5 px-1.5"
                            placeholder="Voucher"
                            value={payRemForm.voucher_tarjeta_credito}
                            onChange={e => setPayRemForm({ ...payRemForm, voucher_tarjeta_credito: e.target.value })}
                          />
                        </div>

                        <div className="p-2 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1">
                          <label className="text-[10px] font-bold text-slate-600 dark:text-slate-300 uppercase block">
                            📱 QR Dinelco / Bancard (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payRemForm.monto_qr || 0}
                            onChangeValue={val => setPayRemForm({ ...payRemForm, monto_qr: val })}
                            className="input-field text-xs font-mono font-bold border-blue-200"
                            placeholder="0"
                          />
                          <input
                            type="text"
                            className="input-field text-[10px] font-mono border-blue-200 py-0.5 px-1.5"
                            placeholder="Ref QR"
                            value={payRemForm.referencia_qr}
                            onChange={e => setPayRemForm({ ...payRemForm, referencia_qr: e.target.value })}
                          />
                        </div>

                        <div className="p-2 rounded-lg bg-white dark:bg-slate-900 border border-blue-200 dark:border-slate-800 space-y-1">
                          <label className="text-[10px] font-bold text-slate-600 dark:text-slate-300 uppercase block">
                            💠 PIX Brasil (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payRemForm.monto_pix || 0}
                            onChangeValue={val => setPayRemForm({ ...payRemForm, monto_pix: val })}
                            className="input-field text-xs font-mono font-bold border-blue-200"
                            placeholder="0"
                          />
                          <input
                            type="text"
                            className="input-field text-[10px] font-mono border-blue-200 py-0.5 px-1.5"
                            placeholder="Ref PIX"
                            value={payRemForm.referencia_pix}
                            onChange={e => setPayRemForm({ ...payRemForm, referencia_pix: e.target.value })}
                          />
                        </div>
                      </div>
                    </div>
                  ) : null}
                </div>
              )}

              {/* 📑 PANEL DE CHEQUES CORPORATIVOS (Para "cheque" o "mixto") */}
              {(payRemForm.forma_pago === "cheque" || payRemForm.forma_pago === "mixto") && (
                <div className="p-3.5 rounded-xl bg-purple-50/70 dark:bg-purple-950/20 border border-purple-200 dark:border-purple-900/40 space-y-3">
                  <div className="flex items-center justify-between text-xs font-bold text-purple-900 dark:text-purple-300">
                    <span className="flex items-center gap-2">
                      <ReceiptText className="w-4 h-4 text-purple-600" />
                      <span>Cheques Corporativos Recibidos</span>
                    </span>
                    <button
                      type="button"
                      onClick={agregarChequeRemision}
                      className="px-2.5 py-1 rounded-lg text-xs font-bold bg-purple-600 hover:bg-purple-500 text-white shadow-xs flex items-center gap-1 transition cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>+ Agregar Cheque</span>
                    </button>
                  </div>

                  {payRemChequesList.length > 0 ? (
                    <div className="space-y-2.5">
                      {payRemChequesList.map((chq, idx) => (
                        <div key={chq.id} className="p-3 rounded-xl bg-white dark:bg-slate-900 border border-purple-200 dark:border-slate-800 space-y-2 shadow-2xs">
                          <div className="flex items-center justify-between">
                            <span className="text-[11px] font-black uppercase text-purple-900 dark:text-purple-300 flex items-center gap-1.5">
                              <span>Cheque #{idx + 1}</span>
                              {chq.es_diferido ? (
                                <span className="px-1.5 py-0.5 rounded text-[9px] font-bold bg-amber-500/20 text-amber-600 border border-amber-500/30">Diferido</span>
                              ) : (
                                <span className="px-1.5 py-0.5 rounded text-[9px] font-bold bg-emerald-500/20 text-emerald-600 border border-emerald-500/30">Al Día</span>
                              )}
                            </span>
                            <div className="flex items-center gap-3">
                              <label className="flex items-center gap-1.5 text-[11px] text-slate-600 dark:text-slate-300 font-semibold cursor-pointer">
                                <input
                                  type="checkbox"
                                  checked={chq.es_diferido}
                                  onChange={e => actualizarChequeRemision(chq.id, "es_diferido", e.target.checked)}
                                  className="rounded text-purple-600"
                                />
                                <span>Diferido</span>
                              </label>
                              <button
                                type="button"
                                onClick={() => eliminarChequeRemision(chq.id)}
                                className="p-1 text-rose-500 hover:text-rose-700 hover:bg-rose-50 dark:hover:bg-rose-950/40 rounded transition cursor-pointer"
                                title="Eliminar Cheque"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </div>

                          <div className="grid grid-cols-1 sm:grid-cols-4 gap-2 text-xs">
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">N° Cheque</label>
                              <input
                                className="input-field text-xs font-mono py-1"
                                placeholder="00481920"
                                value={chq.numero}
                                onChange={e => actualizarChequeRemision(chq.id, "numero", e.target.value)}
                              />
                            </div>
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">Banco Emisor</label>
                              <select
                                className="input-field text-xs py-1"
                                value={chq.banco}
                                onChange={e => actualizarChequeRemision(chq.id, "banco", e.target.value)}
                              >
                                {BANCOS_PARAGUAY.map(b => (
                                  <option key={b} value={b}>{b}</option>
                                ))}
                                <option value="OTRO">OTRO BANCO</option>
                              </select>
                            </div>
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">Librador / Titular</label>
                              <input
                                className="input-field text-xs py-1"
                                placeholder="Nombre empresa"
                                value={chq.librador}
                                onChange={e => actualizarChequeRemision(chq.id, "librador", e.target.value)}
                              />
                            </div>
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">RUC Librador</label>
                              <input
                                className="input-field text-xs font-mono py-1"
                                placeholder="RUC"
                                value={chq.ruc}
                                onChange={e => actualizarChequeRemision(chq.id, "ruc", e.target.value)}
                              />
                            </div>
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">Fecha Emisión</label>
                              <input
                                type="date"
                                className="input-field text-xs py-1"
                                value={chq.fecha_emision}
                                onChange={e => actualizarChequeRemision(chq.id, "fecha_emision", e.target.value)}
                              />
                            </div>
                            <div>
                              <label className="text-[9px] font-bold text-slate-500 uppercase block mb-0.5">Fecha Cobro / Vence</label>
                              <input
                                type="date"
                                className="input-field text-xs py-1"
                                value={chq.fecha_cobro}
                                onChange={e => {
                                  const fecha = e.target.value
                                  actualizarChequeRemision(chq.id, "fecha_cobro", fecha)
                                  if (fecha > getTodayAsuncion()) {
                                    actualizarChequeRemision(chq.id, "es_diferido", true)
                                  }
                                }}
                              />
                            </div>
                            <div className="sm:col-span-2">
                              <label className="text-[9px] font-black text-purple-900 dark:text-purple-300 uppercase block mb-0.5">
                                Importe Cheque (₲)
                              </label>
                              <CurrencyInput
                                currency="PYG"
                                value={chq.monto}
                                onChangeValue={val => actualizarChequeRemision(chq.id, "monto", val)}
                                className="input-field text-xs font-mono font-bold bg-white dark:bg-slate-900 border-purple-300 py-1"
                              />
                            </div>
                          </div>
                        </div>
                      ))}

                      <div className="flex items-center justify-between text-xs pt-1 font-bold text-purple-900 dark:text-purple-300">
                        <span>Total ({payRemChequesList.length} cheques):</span>
                        <span className="font-mono text-sm">{formatPYG(payRemChequesList.reduce((acc, c) => acc + (c.monto || 0), 0))}</span>
                      </div>
                    </div>
                  ) : (
                    /* Cheque único corporativo */
                    <div className="space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-bold text-slate-500">Cheque Único</span>
                        <div className="flex items-center bg-white dark:bg-slate-900 p-0.5 rounded-lg border border-purple-200 dark:border-purple-800">
                          <button
                            type="button"
                            onClick={() => setPayRemForm({ ...payRemForm, es_cheque_diferido: false })}
                            className={`px-2 py-0.5 text-[10px] font-bold rounded ${
                              !payRemForm.es_cheque_diferido ? "bg-purple-600 text-white shadow-2xs" : "text-gray-500"
                            }`}
                          >
                            Al Día
                          </button>
                          <button
                            type="button"
                            onClick={() => setPayRemForm({ ...payRemForm, es_cheque_diferido: true })}
                            className={`px-2 py-0.5 text-[10px] font-bold rounded ${
                              payRemForm.es_cheque_diferido ? "bg-amber-600 text-white shadow-2xs" : "text-gray-500"
                            }`}
                          >
                            Diferido
                          </button>
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <label className="label-field text-[11px] font-semibold">N° de Cheque</label>
                          <input
                            type="text"
                            placeholder="Ej: 00481920"
                            className="input-field text-xs font-mono font-bold"
                            value={payRemForm.numero_cheque}
                            onChange={e => setPayRemForm({ ...payRemForm, numero_cheque: e.target.value })}
                          />
                        </div>
                        <div>
                          <label className="label-field text-[11px] font-semibold">Banco Emisor</label>
                          <select
                            className="input-field text-xs"
                            value={payRemForm.banco_cheque}
                            onChange={e => setPayRemForm({ ...payRemForm, banco_cheque: e.target.value })}
                          >
                            {BANCOS_PARAGUAY.map(b => (
                              <option key={b} value={b}>{b}</option>
                            ))}
                            <option value="OTRO">OTRO BANCO</option>
                          </select>
                        </div>
                      </div>

                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <label className="label-field text-[11px] font-semibold">Fecha Emisión</label>
                          <input
                            type="date"
                            className="input-field text-xs"
                            value={payRemForm.fecha_cheque_emision}
                            onChange={e => setPayRemForm({ ...payRemForm, fecha_cheque_emision: e.target.value })}
                          />
                        </div>
                        <div>
                          <label className="label-field text-[11px] font-semibold">Fecha Cobro / Vence</label>
                          <input
                            type="date"
                            className="input-field text-xs font-bold border-purple-300"
                            value={payRemForm.fecha_cheque_cobro}
                            onChange={e => setPayRemForm({ ...payRemForm, fecha_cheque_cobro: e.target.value })}
                          />
                        </div>
                      </div>

                      <div>
                        <label className="label-field text-[11px] font-semibold">Librador / Titular de la Cuenta</label>
                        <input
                          type="text"
                          placeholder="Nombre de la empresa o librador"
                          className="input-field text-xs"
                          value={payRemForm.titular_cheque}
                          onChange={e => setPayRemForm({ ...payRemForm, titular_cheque: e.target.value })}
                        />
                      </div>

                      {payRemForm.forma_pago === "mixto" && (
                        <div>
                          <label className="label-field text-[11px] font-black text-purple-900 dark:text-purple-300">
                            Monto en Cheque (₲)
                          </label>
                          <CurrencyInput
                            currency="PYG"
                            value={payRemForm.monto_cheque || 0}
                            onChangeValue={val => setPayRemForm({ ...payRemForm, monto_cheque: val })}
                            className="input-field text-xs font-mono font-bold border-purple-300"
                            placeholder="0"
                          />
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}

              {/* 🏢 PANEL DE RETENCIÓN DE IVA DNIT / TESAKÃ (Para "mixto") */}
              {payRemForm.forma_pago === "mixto" && (
                <div className={`p-3.5 rounded-xl border transition-all ${
                  payRemForm.aplica_retencion
                    ? "bg-indigo-50/80 dark:bg-indigo-950/30 border-indigo-300 dark:border-indigo-800 shadow-2xs"
                    : "bg-slate-50 dark:bg-slate-800/40 border-slate-200 dark:border-slate-700"
                }`}>
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Building2 className="w-4 h-4 text-indigo-600" />
                      <span className="text-xs font-bold text-slate-900 dark:text-white">
                        Retención de IVA (Comprobante Virtual Tesakã)
                      </span>
                    </div>
                    <label className="relative inline-flex items-center cursor-pointer">
                      <input
                        type="checkbox"
                        checked={payRemForm.aplica_retencion}
                        onChange={e => setPayRemForm({ ...payRemForm, aplica_retencion: e.target.checked })}
                        className="sr-only peer"
                      />
                      <div className="w-9 h-5 bg-slate-200 peer-focus:outline-none rounded-full peer dark:bg-slate-700 peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-slate-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all dark:border-slate-600 peer-checked:bg-indigo-600"></div>
                    </label>
                  </div>

                  {payRemForm.aplica_retencion && (
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-3 mt-2.5 border-t border-indigo-200 dark:border-indigo-900/60">
                      <div>
                        <label className="text-[10px] font-bold text-indigo-950 dark:text-indigo-200 uppercase block mb-1">
                          N° Comprobante Tesakã
                        </label>
                        <input
                          type="text"
                          placeholder="001-001-0001234"
                          className="input-field text-xs font-mono font-bold"
                          value={payRemForm.retencion_numero_comprobante}
                          onChange={e => setPayRemForm({ ...payRemForm, retencion_numero_comprobante: e.target.value })}
                        />
                      </div>
                      <div>
                        <label className="text-[10px] font-bold text-indigo-950 dark:text-indigo-200 uppercase block mb-1">
                          Fecha Comprobante
                        </label>
                        <input
                          type="date"
                          className="input-field text-xs"
                          value={payRemForm.retencion_fecha}
                          onChange={e => setPayRemForm({ ...payRemForm, retencion_fecha: e.target.value })}
                        />
                      </div>
                      <div>
                        <label className="text-[10px] font-bold text-indigo-950 dark:text-indigo-200 uppercase block mb-1">
                          Monto Retenido (₲)
                        </label>
                        <CurrencyInput
                          currency="PYG"
                          value={payRemForm.monto_retencion || 0}
                          onChangeValue={val => setPayRemForm({ ...payRemForm, monto_retencion: val })}
                          className="input-field text-xs font-mono font-bold text-right text-indigo-600 dark:text-indigo-400"
                          placeholder="0"
                        />
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* 🎯 RESUMEN INTEGRAL DE COBRO DE REMISIÓN MIXTO */}
              {payRemForm.forma_pago === "mixto" && (
                <div className="p-3.5 rounded-xl bg-gradient-to-r from-emerald-50 via-teal-50 to-blue-50 dark:from-emerald-950/30 dark:via-teal-950/20 dark:to-blue-950/30 border border-emerald-200 dark:border-emerald-800/60 flex flex-col sm:flex-row items-center justify-between gap-3">
                  <div className="text-xs space-y-1">
                    <span className="font-black text-emerald-900 dark:text-emerald-200 block uppercase tracking-wide">
                      Resumen Desglosado del Pago de Empresa:
                    </span>
                    <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-slate-700 dark:text-slate-300 font-semibold">
                      {((payRemForm.monto_pyg || 0) + Math.round((payRemForm.monto_brl || 0) * (payRemForm.tasa_brl || cotizacion.BRL)) + Math.round((payRemForm.monto_usd || 0) * (payRemForm.tasa_usd || cotizacion.USD))) > 0 && (
                        <span>💵 Efectivo: <b>{formatPYG((payRemForm.monto_pyg || 0) + Math.round((payRemForm.monto_brl || 0) * (payRemForm.tasa_brl || cotizacion.BRL)) + Math.round((payRemForm.monto_usd || 0) * (payRemForm.tasa_usd || cotizacion.USD)))}</b></span>
                      )}
                      {(payRemForm.monto_transferencia || 0) > 0 && (
                        <span>📲 Transf: <b>{formatPYG(payRemForm.monto_transferencia)}</b></span>
                      )}
                      {(payRemForm.monto_deposito || 0) > 0 && (
                        <span>📄 Depósito: <b>{formatPYG(payRemForm.monto_deposito)}</b></span>
                      )}
                      {(payRemForm.monto_tarjeta_debito || 0) > 0 && (
                        <span>💳 Débito: <b>{formatPYG(payRemForm.monto_tarjeta_debito)}</b></span>
                      )}
                      {(payRemForm.monto_tarjeta_credito || 0) > 0 && (
                        <span>💳 Crédito: <b>{formatPYG(payRemForm.monto_tarjeta_credito)}</b></span>
                      )}
                      {(payRemForm.monto_qr || 0) > 0 && (
                        <span>📱 QR: <b>{formatPYG(payRemForm.monto_qr)}</b></span>
                      )}
                      {(payRemForm.monto_pix || 0) > 0 && (
                        <span>💠 PIX: <b>{formatPYG(payRemForm.monto_pix)}</b></span>
                      )}
                      {(payRemChequesList.length > 0 ? payRemChequesList.reduce((acc, c) => acc + (c.monto || 0), 0) : (payRemForm.monto_cheque || 0)) > 0 && (
                        <span>📑 Cheques: <b>{formatPYG(payRemChequesList.length > 0 ? payRemChequesList.reduce((acc, c) => acc + (c.monto || 0), 0) : payRemForm.monto_cheque)}</b></span>
                      )}
                      {payRemForm.aplica_retencion && (payRemForm.monto_retencion || 0) > 0 && (
                        <span>🏢 Ret. Tesakã: <b>{formatPYG(payRemForm.monto_retencion)}</b></span>
                      )}
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <span className="text-[10px] uppercase font-bold text-slate-500 block">Total Cargado</span>
                    <span className="text-sm font-black font-mono text-emerald-600 dark:text-emerald-400">
                      {formatPYG(totalMixtoRemisionCargado)}
                    </span>
                  </div>
                </div>
              )}

              {/* 💵 PANEL INFORMATIVO DE EFECTIVO EN BÓVEDA */}
              {payRemForm.forma_pago === "efectivo" && (
                <div className="p-3.5 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-900/40 space-y-1">
                  <div className="flex items-center gap-2 text-xs font-bold text-emerald-900 dark:text-emerald-300">
                    <ShieldCheck className="w-4 h-4 text-emerald-600" />
                    <span>Custodia Física en Bóveda Central</span>
                  </div>
                  <p className="text-[11px] text-emerald-700 dark:text-emerald-400">
                    El dinero físico recaudado ingresa a la custodia de Bóveda Central. Para acreditarlo en una cuenta bancaria, se registra posteriormente desde el módulo de Bóveda como <strong>Depósito Bóveda a Cuenta</strong> con su correspondiente Boleta de Depósito.
                  </p>
                </div>
              )}

              {/* Referencia si no es cheque ni mixto */}
              {payRemForm.forma_pago !== "cheque" && payRemForm.forma_pago !== "mixto" && (
                <div>
                  <label className="label-field">
                    {payRemForm.forma_pago === "efectivo" ? "Referencia / N° Recibo Físico (Opcional)" : "N° Boleta / Referencia Bancaria"}
                  </label>
                  <input
                    type="text"
                    placeholder={payRemForm.forma_pago === "efectivo" ? "Ej: Recibo manual 001-002" : "Ej: SIPAP 4589201"}
                    className="input-field text-xs"
                    value={payRemForm.referencia}
                    onChange={e => setPayRemForm({ ...payRemForm, referencia: e.target.value })}
                  />
                </div>
              )}

              <div>
                <label className="label-field">Notas / Observaciones</label>
                <textarea
                  className="input-field text-xs h-16"
                  placeholder="Detalles adicionales del cobro..."
                  value={payRemForm.notas}
                  onChange={e => setPayRemForm({ ...payRemForm, notas: e.target.value })}
                />
              </div>
            </div>

            <div className="p-4 border-t shrink-0 flex items-center justify-between bg-gray-50 dark:bg-slate-900/90 border-slate-200 dark:border-slate-800">
              <span className="text-xs text-gray-500 font-medium">
                {payRemForm.forma_pago === "cheque"
                  ? (payRemForm.es_cheque_diferido ? "Cheque Diferido" : "Cheque al Día")
                  : payRemForm.forma_pago === "mixto"
                  ? "Pago Mixto / Combinado"
                  : `Medio: ${payRemForm.forma_pago.replace('_', ' ').toUpperCase()}`}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowPayRemissionModal(null)}
                  className="btn-ghost text-xs px-3 py-2"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  onClick={handlePayRemission}
                  disabled={payingRemission}
                  className="btn-primary bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold px-4 py-2 rounded-xl flex items-center gap-2 shadow-md transition"
                >
                  {payingRemission ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                  <span>{payRemForm.forma_pago === "mixto" ? `Cobrar ${formatPYG(totalMixtoRemisionCargado)}` : 'Confirmar Cobro de Empresa'}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Revertir Pago de Remisión */}
      {revertRemissionModal && (
        <div className="modal-overlay" onClick={() => setRevertRemissionModal(null)}>
          <div
            className="modal-content max-w-md w-full p-5 space-y-4 shadow-2xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800"
            onClick={e => e.stopPropagation()}
          >
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-500 flex items-center justify-center shrink-0">
                <RotateCcw className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-gray-900 dark:text-white">
                  Revertir Pago de Remisión
                </h3>
                <p className="text-xs text-gray-500">
                  Lote {revertRemissionModal.numero_remision} · {revertRemissionModal.empresa_vinculada_nombre}
                </p>
              </div>
            </div>

            <div className="p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/60 text-xs text-amber-900 dark:text-amber-200 space-y-1">
              <p className="font-bold flex items-center gap-1.5">
                <AlertTriangle className="w-4 h-4 text-amber-600" />
                Impacto de la reversión:
              </p>
              <ul className="list-disc pl-5 space-y-0.5 text-[11px] text-amber-800 dark:text-amber-300">
                <li>Se descontará de tesorería (cuenta bancaria o bóveda) el importe cobrado.</li>
                <li>Se anulará el comprobante de cobro / transacción registrada.</li>
                <li>Los comprobantes del lote volverán a estado <strong>REMITIDO_EMPRESA</strong> con saldo adeudado exigible.</li>
                <li>El lote volverá a estado <strong>REMITIDO</strong> con saldo pendiente de <strong>{formatPYG(revertRemissionModal.monto_total)}</strong>.</li>
              </ul>
            </div>

            <div>
              <label className="label-field">Motivo de la Reversión <span className="text-red-500">*</span></label>
              <textarea
                className="input-field text-xs h-20"
                placeholder="Ej: Monto ingresado incorrecto, boleta bancaria errónea, o imputación a corregir..."
                value={revertMotivo}
                onChange={e => setRevertMotivo(e.target.value)}
              />
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-200 dark:border-slate-800">
              <button
                type="button"
                onClick={() => setRevertRemissionModal(null)}
                className="btn-ghost text-xs px-3 py-2"
                disabled={revertingRemission}
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleRevertRemissionPayment}
                disabled={revertingRemission}
                className="btn-primary bg-amber-600 hover:bg-amber-500 text-white text-xs font-bold px-4 py-2 rounded-xl flex items-center gap-2 shadow-md transition"
              >
                {revertingRemission ? <Loader2 className="w-4 h-4 animate-spin" /> : <RotateCcw className="w-4 h-4" />}
                <span>Confirmar Reversión de Pago</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Anular Remisión (Desvincular comprobantes) */}
      {cancelRemissionModal && (
        <div className="modal-overlay" onClick={() => setCancelRemissionModal(null)}>
          <div
            className="modal-content max-w-md w-full p-5 space-y-4 shadow-2xl rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800"
            onClick={e => e.stopPropagation()}
          >
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-red-500/10 border border-red-500/20 text-red-500 flex items-center justify-center shrink-0">
                <Ban className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-bold text-gray-900 dark:text-white">
                  Anular Lote de Remisión
                </h3>
                <p className="text-xs text-gray-500">
                  Lote {cancelRemissionModal.numero_remision} · {cancelRemissionModal.empresa_vinculada_nombre}
                </p>
              </div>
            </div>

            <div className="p-3.5 rounded-xl bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-800/60 text-xs text-red-900 dark:text-red-200 space-y-1">
              <p className="font-bold flex items-center gap-1.5">
                <AlertTriangle className="w-4 h-4 text-red-600" />
                Desvinculación de comprobantes:
              </p>
              <ul className="list-disc pl-5 space-y-0.5 text-[11px] text-red-800 dark:text-red-300">
                <li>Se desvincularán todos los comprobantes ({cancelRemissionModal.cantidad_documentos}) del lote.</li>
                <li>Los comprobantes volverán a estado <strong>pendiente</strong> individual.</li>
                <li>Se restablecerá la deuda y el saldo utilizado en la cuenta corriente de los funcionarios.</li>
                <li>El lote quedará registrado como <strong>ANULADO</strong> para auditoría.</li>
              </ul>
            </div>

            <div>
              <label className="label-field">Motivo de Anulación <span className="text-red-500">*</span></label>
              <textarea
                className="input-field text-xs h-20"
                placeholder="Ej: Lote generado con funcionarios o fechas incorrectas, regeneración necesaria..."
                value={cancelMotivo}
                onChange={e => setCancelMotivo(e.target.value)}
              />
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-200 dark:border-slate-800">
              <button
                type="button"
                onClick={() => setCancelRemissionModal(null)}
                className="btn-ghost text-xs px-3 py-2"
                disabled={cancelingRemission}
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleCancelRemission}
                disabled={cancelingRemission}
                className="btn-primary bg-red-600 hover:bg-red-500 text-white text-xs font-bold px-4 py-2 rounded-xl flex items-center gap-2 shadow-md transition"
              >
                {cancelingRemission ? <Loader2 className="w-4 h-4 animate-spin" /> : <Ban className="w-4 h-4" />}
                <span>Confirmar Anulación del Lote</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Editar Remito de Nómina de Deuda (Metadatos y Comprobantes) */}
      {showEditRemissionModal && (
        <div className="modal-overlay" onClick={() => !editRemSaving && setShowEditRemissionModal(null)}>
          <div
            className="modal-content max-w-3xl w-full flex flex-col max-h-[90vh] shadow-2xl rounded-2xl overflow-hidden bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800"
            onClick={e => e.stopPropagation()}
          >
            {/* Header */}
            <div className="p-5 border-b shrink-0 flex items-center justify-between bg-white dark:bg-slate-900">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-blue-500/10 border border-blue-500/20 text-blue-600 dark:text-blue-400 flex items-center justify-center shrink-0">
                  <Pencil className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                    Editar Remito de Nómina de Deuda
                    <span className="text-xs font-mono px-2 py-0.5 rounded-full bg-blue-50 dark:bg-blue-950 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800">
                      {showEditRemissionModal.numero_remision}
                    </span>
                  </h3>
                  <p className="text-xs text-gray-500 mt-0.5">
                    Empresa: <strong className="text-gray-900 dark:text-white">{showEditRemissionModal.empresa_vinculada_nombre}</strong>
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => !editRemSaving && setShowEditRemissionModal(null)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-800 transition"
                title="Cerrar"
                disabled={editRemSaving}
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Body */}
            <div className="p-5 space-y-4 text-xs overflow-y-auto flex-1">
              {editRemLoading ? (
                <div className="py-16 text-center text-gray-500 flex flex-col items-center justify-center gap-3">
                  <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
                  <p className="text-sm font-semibold">Cargando nómina y comprobantes del remito...</p>
                </div>
              ) : (
                <>
                  {/* Configuración Básica del Remito */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3.5 bg-slate-50 dark:bg-slate-800/60 rounded-xl border border-slate-200/80 dark:border-slate-700/60">
                    <div>
                      <label className="label-field text-[11px] font-bold">Período de Liquidación (Mes)</label>
                      <input
                        type="month"
                        className="input-field text-xs font-bold"
                        value={editPeriodo}
                        onChange={e => setEditPeriodo(e.target.value)}
                      />
                    </div>
                    <div>
                      <label className="label-field text-[11px] font-bold">Fecha Tope de Corte</label>
                      <input
                        type="date"
                        className="input-field text-xs font-bold"
                        value={editFechaCorte}
                        onChange={e => setEditFechaCorte(e.target.value)}
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label className="label-field text-[11px] font-bold">Observaciones / Notas del Remito</label>
                      <textarea
                        rows={2}
                        className="input-field text-xs"
                        placeholder="Notas adicionales sobre este lote..."
                        value={editNotas}
                        onChange={e => setEditNotas(e.target.value)}
                      />
                    </div>
                  </div>

                  {/* Tarjeta de Resumen en Tiempo Real */}
                  <div className="p-4 rounded-xl bg-slate-900 text-white flex flex-wrap items-center justify-between gap-4 shadow-sm">
                    <div>
                      <div className="text-[10px] uppercase font-bold tracking-wider text-slate-400">Total Remitido Resultante</div>
                      <div className="text-xl font-black text-emerald-400 font-mono mt-0.5">
                        {formatPYG(editComputedTotals.total)}
                      </div>
                    </div>
                    <div className="flex items-center gap-6 text-xs">
                      <div className="text-center">
                        <div className="text-[10px] text-slate-400 uppercase font-semibold">Socios / Funcionarios</div>
                        <div className="text-base font-bold text-white font-mono">{editComputedTotals.cantFuncs}</div>
                      </div>
                      <div className="text-center">
                        <div className="text-[10px] text-slate-400 uppercase font-semibold">Comprobantes</div>
                        <div className="text-base font-bold text-indigo-400 font-mono">{editComputedTotals.cantDocs}</div>
                      </div>
                    </div>
                  </div>

                  {/* Listado de Funcionarios y Comprobantes con Buscador y Acordeón */}
                  <div className="space-y-3">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                      <div>
                        <h4 className="font-extrabold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                          <Users className="w-4 h-4 text-blue-600" />
                          Comprobantes en el Remito ({editRemDetail?.funcionarios?.length || 0} funcionarios)
                        </h4>
                        <p className="text-[11px] text-gray-500 mt-0.5">
                          Buscá al funcionario por nombre o CI para seleccionar o excluir sus facturas.
                        </p>
                      </div>

                      {/* Botones de acción rápida */}
                      <div className="flex items-center gap-2 self-end sm:self-auto text-xs">
                        <button
                          type="button"
                          onClick={expandAllEditFuncs}
                          className="px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-700 text-gray-600 dark:text-gray-300 hover:bg-slate-100 dark:hover:bg-slate-800 text-[11px] font-semibold"
                        >
                          Expandir todos
                        </button>
                        <button
                          type="button"
                          onClick={collapseAllEditFuncs}
                          className="px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-700 text-gray-600 dark:text-gray-300 hover:bg-slate-100 dark:hover:bg-slate-800 text-[11px] font-semibold"
                        >
                          Colapsar todos
                        </button>
                      </div>
                    </div>

                    {/* Buscador inteligente */}
                    <div className="relative">
                      <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                      <input
                        type="text"
                        className="input-field pl-9 pr-9 text-xs py-2 w-full font-medium"
                        placeholder="Buscar funcionario por nombre, número de CI o N° de factura (ej: Maria, 4589..., 001-014)..."
                        value={editSearchQuery}
                        onChange={e => setEditSearchQuery(e.target.value)}
                      />
                      {editSearchQuery && (
                        <button
                          type="button"
                          onClick={() => setEditSearchQuery("")}
                          className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
                          title="Limpiar búsqueda"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>

                    {/* Contador de resultados */}
                    <div className="flex items-center justify-between text-[11px] text-gray-500 px-1">
                      <span>
                        Mostrando <strong>{filteredEditFuncionarios.length}</strong> de <strong>{editRemDetail?.funcionarios?.length || 0}</strong> funcionarios
                        {editSearchQuery && ` (filtrado por "${editSearchQuery}")`}
                      </span>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            const next = new Set(editSelectedDocIds)
                            filteredEditFuncionarios.forEach((f: any) => {
                              f.documentos?.forEach((d: any) => next.add(d.id))
                            })
                            setEditSelectedDocIds(next)
                          }}
                          className="text-blue-600 dark:text-blue-400 hover:underline font-semibold"
                        >
                          Marcar visibles
                        </button>
                        <span>·</span>
                        <button
                          type="button"
                          onClick={() => {
                            const next = new Set(editSelectedDocIds)
                            filteredEditFuncionarios.forEach((f: any) => {
                              f.documentos?.forEach((d: any) => next.delete(d.id))
                            })
                            setEditSelectedDocIds(next)
                          }}
                          className="text-red-600 dark:text-red-400 hover:underline font-semibold"
                        >
                          Desmarcar visibles
                        </button>
                      </div>
                    </div>

                    {/* Acordeón de Funcionarios */}
                    <div className="space-y-2 max-h-96 overflow-y-auto border border-gray-200 dark:border-gray-800 rounded-xl p-2.5 bg-gray-50/50 dark:bg-slate-900/50">
                      {filteredEditFuncionarios.length === 0 ? (
                        <div className="py-8 text-center text-gray-500 text-xs">
                          No se encontraron funcionarios que coincidan con la búsqueda.
                        </div>
                      ) : (
                        filteredEditFuncionarios.map((f: any) => {
                          const totalFunc = f.documentos?.reduce((acc: number, d: any) => editSelectedDocIds.has(d.id) ? acc + Number(d.saldo_pendiente || d.monto_original || 0) : acc, 0) || 0
                          const totalOriginalFunc = f.documentos?.reduce((acc: number, d: any) => acc + Number(d.saldo_pendiente || d.monto_original || 0), 0) || 0
                          const selectedCount = f.documentos?.filter((d: any) => editSelectedDocIds.has(d.id)).length || 0
                          const totalCount = f.documentos?.length || 0
                          const allSelected = totalCount > 0 && selectedCount === totalCount
                          const someSelected = selectedCount > 0 && selectedCount < totalCount
                          const isExpanded = Boolean(editSearchQuery) || expandedEditFuncIds.has(f.customer_id)

                          return (
                            <div
                              key={f.customer_id}
                              className={`bg-white dark:bg-slate-800/90 rounded-xl border transition shadow-xs ${
                                selectedCount > 0
                                  ? "border-slate-200 dark:border-slate-700/80"
                                  : "border-dashed border-gray-200 dark:border-gray-800 opacity-60"
                              }`}
                            >
                              {/* Header Funcionario Clickable */}
                              <div className="flex items-center justify-between p-3 gap-3">
                                <div className="flex items-center gap-3 min-w-0">
                                  {/* Checkbox Funcionario Completo */}
                                  <input
                                    type="checkbox"
                                    checked={allSelected}
                                    ref={el => { if (el) el.indeterminate = someSelected }}
                                    onChange={e => {
                                      const next = new Set(editSelectedDocIds)
                                      f.documentos?.forEach((d: any) => {
                                        if (e.target.checked) next.add(d.id)
                                        else next.delete(d.id)
                                      })
                                      setEditSelectedDocIds(next)
                                    }}
                                    className="rounded border-gray-300 text-blue-600 focus:ring-blue-500 w-4 h-4 cursor-pointer shrink-0"
                                    title="Marcar/Desmarcar todas las facturas de este funcionario"
                                  />

                                  {/* Info Funcionario (al clickear expande/colapsa) */}
                                  <div
                                    className="cursor-pointer min-w-0 select-none"
                                    onClick={() => toggleExpandEditFunc(f.customer_id)}
                                  >
                                    <div className="flex items-center gap-2 flex-wrap">
                                      <span className="font-extrabold text-xs text-gray-900 dark:text-white truncate">
                                        {f.customer_name}
                                      </span>
                                      <span className="text-[10px] px-1.5 py-0.5 rounded bg-gray-100 dark:bg-slate-700 text-gray-600 dark:text-gray-300 font-mono">
                                        CI: {f.ci_numero || "—"}
                                      </span>
                                    </div>
                                    <div className="text-[11px] text-gray-500 flex items-center gap-2 mt-0.5">
                                      <span className={`font-semibold ${
                                        allSelected
                                          ? "text-blue-600 dark:text-blue-400"
                                          : someSelected
                                          ? "text-amber-600 dark:text-amber-400"
                                          : "text-gray-400 line-through"
                                      }`}>
                                        {selectedCount} de {totalCount} comprobantes incluidos
                                      </span>
                                    </div>
                                  </div>
                                </div>

                                {/* Montos y Botón Desplegar */}
                                <div className="flex items-center gap-3 shrink-0">
                                  <div className="text-right">
                                    <div className="text-xs font-mono font-black text-gray-900 dark:text-white">
                                      {formatPYG(totalFunc)}
                                    </div>
                                    {selectedCount < totalCount && (
                                      <div className="text-[10px] text-gray-400 font-mono line-through">
                                        Total: {formatPYG(totalOriginalFunc)}
                                      </div>
                                    )}
                                  </div>

                                  <button
                                    type="button"
                                    onClick={() => toggleExpandEditFunc(f.customer_id)}
                                    className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-700 transition"
                                    title={isExpanded ? "Colapsar comprobantes" : "Ver comprobantes"}
                                  >
                                    {isExpanded ? (
                                      <ChevronDown className="w-4 h-4" />
                                    ) : (
                                      <ChevronRight className="w-4 h-4" />
                                    )}
                                  </button>
                                </div>
                              </div>

                              {/* Comprobantes Desplegados */}
                              {isExpanded && (
                                <div className="p-3 pt-0 border-t border-gray-100 dark:border-gray-700/60 mt-1">
                                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-2.5">
                                    {f.documentos?.map((d: any) => {
                                      const isChecked = editSelectedDocIds.has(d.id)
                                      return (
                                        <label
                                          key={d.id}
                                          className={`flex items-center justify-between p-2 rounded-lg border text-[11px] cursor-pointer transition ${
                                            isChecked
                                              ? "bg-blue-50/70 dark:bg-blue-950/40 border-blue-200 dark:border-blue-900/70 text-blue-950 dark:text-blue-100 shadow-2xs"
                                              : "bg-gray-50/60 dark:bg-slate-900/40 border-gray-200 dark:border-gray-800 text-gray-400 line-through opacity-60"
                                          }`}
                                        >
                                          <div className="flex items-center gap-2">
                                            <input
                                              type="checkbox"
                                              checked={isChecked}
                                              onChange={() => {
                                                const next = new Set(editSelectedDocIds)
                                                if (isChecked) next.delete(d.id)
                                                else next.add(d.id)
                                                setEditSelectedDocIds(next)
                                              }}
                                              className="rounded border-gray-300 text-blue-600 focus:ring-blue-500 w-3.5 h-3.5 cursor-pointer"
                                            />
                                            <div>
                                              <span className="font-mono font-bold block">{d.numero_documento}</span>
                                              <span className="text-[10px] text-gray-500">
                                                {d.fecha_emision ? new Date(d.fecha_emision).toLocaleDateString("es-PY") : ""}
                                              </span>
                                            </div>
                                          </div>
                                          <span className="font-mono font-bold text-gray-900 dark:text-white">
                                            {formatPYG(d.saldo_pendiente || d.monto_original || 0)}
                                          </span>
                                        </label>
                                      )
                                    })}
                                  </div>
                                </div>
                              )}
                            </div>
                          )
                        })
                      )}
                    </div>
                  </div>

                  {/* Sección: Agregar Comprobantes Pendientes Que Quedaron Fuera */}
                  {editAvailablePendingDocs.length > 0 && (
                    <div className="p-3.5 rounded-xl border border-dashed border-indigo-300 dark:border-indigo-800 bg-indigo-50/40 dark:bg-indigo-950/20 space-y-2">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <Plus className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                          <span className="font-bold text-indigo-900 dark:text-indigo-200 text-xs">
                            Comprobantes pendientes disponibles ({filteredAvailablePendingDocs.length}{editSearchQuery ? ` de ${editAvailablePendingDocs.length}` : ""})
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() => setEditShowAddPending(!editShowAddPending)}
                          className="text-xs text-indigo-600 dark:text-indigo-400 font-bold hover:underline"
                        >
                          {editShowAddPending ? "Ocultar" : "Ver y Sumar al Remito"}
                        </button>
                      </div>

                      {editShowAddPending && (
                        <div className="space-y-1.5 pt-2 max-h-48 overflow-y-auto">
                          {filteredAvailablePendingDocs.length === 0 ? (
                            <div className="py-4 text-center text-gray-500 text-xs">
                              No hay comprobantes pendientes que coincidan con la búsqueda.
                            </div>
                          ) : (
                            filteredAvailablePendingDocs.map((d: any) => {
                              const isChecked = editSelectedDocIds.has(d.id)
                              return (
                                <label
                                  key={d.id}
                                  className={`flex items-center justify-between p-2 rounded-lg border text-xs cursor-pointer transition ${
                                    isChecked
                                      ? "bg-emerald-50 dark:bg-emerald-950/40 border-emerald-300 dark:border-emerald-700 text-emerald-950 dark:text-emerald-100"
                                      : "bg-white dark:bg-slate-800 border-gray-200 dark:border-gray-700 hover:bg-gray-50"
                                  }`}
                                >
                                  <div className="flex items-center gap-2">
                                    <input
                                      type="checkbox"
                                      checked={isChecked}
                                      onChange={() => {
                                        const next = new Set(editSelectedDocIds)
                                        if (isChecked) next.delete(d.id)
                                        else next.add(d.id)
                                        setEditSelectedDocIds(next)
                                      }}
                                      className="rounded border-gray-300 text-emerald-600 focus:ring-emerald-500 w-4 h-4"
                                    />
                                    <div>
                                      <div className="font-bold">{d.funcionario_nombre}</div>
                                      <div className="text-[10px] text-gray-500 font-mono">
                                        {d.numero_documento} · {d.fecha_emision ? new Date(d.fecha_emision).toLocaleDateString("es-PY") : ""}
                                      </div>
                                    </div>
                                  </div>
                                  <span className="font-mono font-bold text-emerald-600 dark:text-emerald-400">
                                    +{formatPYG(d.saldo_pendiente || d.monto_original || 0)}
                                  </span>
                                </label>
                              )
                            })
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </>
              )}
            </div>

            {/* Footer */}
            <div className="p-4 border-t flex items-center justify-between shrink-0 bg-slate-50 dark:bg-slate-900">
              <button
                type="button"
                onClick={() => setShowEditRemissionModal(null)}
                className="btn-ghost text-xs px-4 py-2"
                disabled={editRemSaving}
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleSaveEditRemission}
                disabled={editRemSaving || editRemLoading || editSelectedDocIds.size === 0}
                className="btn-primary bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold px-5 py-2.5 rounded-xl flex items-center gap-2 shadow-md transition disabled:opacity-50"
              >
                {editRemSaving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
                <span>Guardar Cambios del Remito</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Cobro Exitoso & Recibo A5 con QR */}
      {completedReceipt && (
        <div className="modal-overlay" onClick={() => setCompletedReceipt(null)}>
          <div className="modal-content max-w-md text-center p-6 space-y-4" onClick={e => e.stopPropagation()}>
            <div className="w-14 h-14 bg-emerald-500/10 border border-emerald-500/30 text-emerald-500 rounded-full flex items-center justify-center mx-auto">
              <CheckCircle2 className="w-8 h-8" />
            </div>

            <div>
              <h3 className="text-lg font-extrabold text-gray-900 dark:text-white">¡Cobro Registrado con Éxito!</h3>
              <p className="text-xs text-gray-500 mt-1">El saldo se ha actualizado en cascada FIFO y se emitió el recibo de cobro oficial.</p>
            </div>

            <div className="p-4 rounded-xl bg-gray-50 dark:bg-slate-800 border border-gray-200 dark:border-slate-700 space-y-1">
              <div className="text-xs text-gray-500">Recibo de Cobranza N°</div>
              <div className="text-lg font-mono font-black text-indigo-600 dark:text-indigo-400">{completedReceipt.numero_recibo}</div>
              <div className="text-sm font-bold font-mono text-emerald-600 dark:text-emerald-400">{formatPYG(completedReceipt.monto_total)}</div>
              <div className="text-[11px] text-gray-400 pt-1">{completedReceipt.documentos_afectados} factura(s) amortizada(s)</div>
            </div>

            <div className="space-y-2 pt-2">
              <button
                onClick={() => api.accountsReceivable.downloadReceiptA5Pdf(completedReceipt.id)}
                className="w-full py-2.5 px-4 bg-emerald-600 hover:bg-emerald-500 text-white font-bold rounded-xl text-xs transition flex items-center justify-center gap-2 shadow-sm"
              >
                <Printer className="w-4 h-4" />
                <span>Descargar Recibo A5 con QR (PDF)</span>
              </button>

              <button
                onClick={() => window.open(`/verificar-recibo/${completedReceipt.id}`, "_blank")}
                className="w-full py-2.5 px-4 btn-outline text-xs font-semibold flex items-center justify-center gap-2"
              >
                <QrCode className="w-4 h-4 text-indigo-500" />
                <span>Verificar Recibo en Línea (Página QR)</span>
                <ExternalLink className="w-3 h-3 text-gray-400" />
              </button>
            </div>

            <div className="border-t pt-3">
              <button onClick={() => setCompletedReceipt(null)} className="btn-ghost text-xs w-full">
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}


      {/* MODAL: Generar Reporte de Cuentas por Cobrar */}
      {showReportModal && (
        <div className="modal-overlay" onClick={() => setShowReportModal(false)}>
          <div className="modal-content max-w-lg" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b">
              <h3 className="text-lg font-bold text-gray-900 dark:text-white flex items-center gap-2">
                <FileDown className="w-5 h-5 text-primary" />
                Generar Reporte de Cuentas por Cobrar
              </h3>
              <p className="text-xs text-gray-500 mt-1">Antigüedad de saldos (aging) con desglose por cliente, filtrable por período, cliente y empresa vinculada</p>
            </div>

            <div className="p-6 space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="label-field">Fecha Desde</label>
                  <input
                    type="date" className="input-field text-xs"
                    value={reportFechaDesde}
                    onChange={e => setReportFechaDesde(e.target.value)}
                    max={reportFechaHasta}
                  />
                </div>
                <div>
                  <label className="label-field">Fecha Hasta</label>
                  <input
                    type="date" className="input-field text-xs"
                    value={reportFechaHasta}
                    onChange={e => setReportFechaHasta(e.target.value)}
                    min={reportFechaDesde}
                    max={getTodayAsuncion()}
                  />
                </div>
              </div>

              <div className="relative">
                <label className="label-field">Cliente (opcional — dejar vacío trae todos)</label>
                {reportCustomerId ? (
                  <div className="input-field text-xs flex items-center justify-between">
                    <span className="font-semibold text-gray-800 dark:text-gray-200">{reportCustomerName}</span>
                    <button
                      onClick={() => { setReportCustomerId(""); setReportCustomerName(""); setCustomerSearchInput("") }}
                      className="text-gray-400 hover:text-red-500"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ) : (
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
                    <input
                      className="input-field text-xs pl-8"
                      placeholder="Buscar por nombre, razón social o RUC..."
                      value={customerSearchInput}
                      onChange={e => { setCustomerSearchInput(e.target.value); setCustomerSearchOpen(true) }}
                      onFocus={() => setCustomerSearchOpen(true)}
                    />
                    {customerSearchOpen && customerSearchInput.trim() && (
                      <div className="absolute z-10 mt-1 w-full max-h-52 overflow-y-auto bg-white dark:bg-slate-800 border border-gray-200 dark:border-slate-700 rounded-lg shadow-lg">
                        {customerSearchLoading ? (
                          <div className="p-3 text-center"><Loader2 className="w-4 h-4 animate-spin mx-auto text-gray-400" /></div>
                        ) : customerSearchResults.length === 0 ? (
                          <div className="p-3 text-xs text-gray-400 text-center">Sin resultados</div>
                        ) : (
                          customerSearchResults.map(c => (
                            <button
                              key={c.id}
                              onClick={() => {
                                setReportCustomerId(c.id); setReportCustomerName(c.razon_social)
                                setCustomerSearchOpen(false); setCustomerSearchInput("")
                              }}
                              className="w-full text-left px-3 py-2 text-xs hover:bg-gray-50 dark:hover:bg-slate-700 flex items-center justify-between gap-2"
                            >
                              <span className="font-semibold text-gray-800 dark:text-gray-200">{c.razon_social}</span>
                              {c.ruc && <span className="text-gray-400 font-mono text-[10px]">{c.ruc}</span>}
                            </button>
                          ))
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="relative">
                <label className="label-field">Empresa Vinculada (opcional)</label>
                {reportEmpresaVinculada ? (
                  <div className="input-field text-xs flex items-center justify-between">
                    <span className="font-semibold text-gray-800 dark:text-gray-200">{reportEmpresaVinculada}</span>
                    <button
                      onClick={() => { setReportEmpresaVinculada(""); setEmpresaSearchInput("") }}
                      className="text-gray-400 hover:text-red-500"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ) : (
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
                    <input
                      className="input-field text-xs pl-8"
                      placeholder="Buscar empresa vinculada..."
                      value={empresaSearchInput}
                      onChange={e => { setEmpresaSearchInput(e.target.value); setEmpresaSearchOpen(true) }}
                      onFocus={() => setEmpresaSearchOpen(true)}
                    />
                    {empresaSearchOpen && empresaSearchInput.trim() && (
                      <div className="absolute z-10 mt-1 w-full max-h-52 overflow-y-auto bg-white dark:bg-slate-800 border border-gray-200 dark:border-slate-700 rounded-lg shadow-lg">
                        {empresaSearchLoading ? (
                          <div className="p-3 text-center"><Loader2 className="w-4 h-4 animate-spin mx-auto text-gray-400" /></div>
                        ) : empresaSearchResults.length === 0 ? (
                          <div className="p-3 text-xs text-gray-400 text-center">Sin resultados</div>
                        ) : (
                          empresaSearchResults.map(nombre => (
                            <button
                              key={nombre}
                              onClick={() => {
                                setReportEmpresaVinculada(nombre)
                                setEmpresaSearchOpen(false); setEmpresaSearchInput("")
                              }}
                              className="w-full text-left px-3 py-2 text-xs hover:bg-gray-50 dark:hover:bg-slate-700 font-semibold text-gray-800 dark:text-gray-200"
                            >
                              {nombre}
                            </button>
                          ))
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>

            <div className="p-6 border-t flex flex-col sm:flex-row items-center justify-between gap-3">
              <button onClick={resetReportFilters} className="btn-ghost text-xs self-start sm:self-auto">Limpiar filtros</button>
              <div className="flex items-center gap-2 flex-wrap justify-end w-full sm:w-auto">
                <button
                  onClick={() => { handleDownloadAgingExcel(); setShowReportModal(false) }}
                  className="btn-outline text-xs flex items-center gap-1.5"
                  title="Exportar matriz de vencimientos en Excel"
                >
                  <FileSpreadsheet className="w-4 h-4 text-emerald-500" /> Excel
                </button>
                <button
                  onClick={() => { handleDownloadAgingPdf(); setShowReportModal(false) }}
                  className="btn-outline text-xs flex items-center gap-1.5"
                  title="Descargar matriz de aging en PDF"
                >
                  <FileDown className="w-4 h-4 text-indigo-500" /> Aging PDF
                </button>
                <button
                  onClick={() => { handleDownloadDeudaDetalladaPdf(); setShowReportModal(false) }}
                  className="btn-primary bg-emerald-600 hover:bg-emerald-500 text-white text-xs flex items-center gap-1.5 shadow-sm"
                  title="Generar reporte completo con desglose factura por factura y estética oficial Arqueo"
                >
                  <FileText className="w-4 h-4" /> Deuda Detallada (PDF)
                </button>
              </div>
            </div>

          </div>
        </div>
      )}

      {/* MODAL: Detalle de Factura */}
      {selectedDoc && (
        <div className="modal-overlay" onClick={() => setSelectedDoc(null)}>
          <div className="modal-content max-w-xl" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b flex items-start justify-between">
              <div>
                <h3 className="text-lg font-bold text-gray-900 dark:text-white">Documento N° {selectedDoc.numero_documento}</h3>
                <div className="flex items-center gap-2 mt-0.5">
                  <p className="text-xs text-gray-500">{selectedDoc.customer_name}</p>
                  {(selectedDoc.empresa_vinculada_nombre || (selectedDoc as any).customer?.empresa_vinculada_nombre) && (
                    <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-bold bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800">
                      <Building2 className="w-3 h-3 text-indigo-500" />
                      {selectedDoc.empresa_vinculada_nombre || (selectedDoc as any).customer?.empresa_vinculada_nombre}
                    </span>
                  )}
                </div>
              </div>
              <button onClick={() => setSelectedDoc(null)} className="p-1 text-gray-400 hover:text-gray-600 rounded">
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-6 space-y-4 max-h-[60vh] overflow-y-auto text-xs">
              <div className="grid grid-cols-2 gap-4 p-4 rounded-lg bg-gray-50 dark:bg-slate-800">
                <div><span className="text-gray-400 block text-[11px]">Monto Original</span><span className="font-mono font-bold text-sm text-gray-900 dark:text-white">{formatPYG(selectedDoc.monto_original)}</span></div>
                <div><span className="text-gray-400 block text-[11px]">Saldo Pendiente</span><span className="font-mono font-bold text-sm text-primary">{formatPYG(selectedDoc.saldo_pendiente)}</span></div>
                <div><span className="text-gray-400 block text-[11px]">Fecha Emisión</span><span className="font-mono text-gray-700 dark:text-gray-300">{selectedDoc.fecha_emision}</span></div>
                <div><span className="text-gray-400 block text-[11px]">Fecha Vencimiento</span><span className="font-mono text-gray-700 dark:text-gray-300">{selectedDoc.fecha_vencimiento || "—"}</span></div>
              </div>

              {((selectedDoc.notas_credito && selectedDoc.notas_credito.length > 0) || selectedDoc.notas_cobranza) && (
                <div className="p-3 rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 text-amber-900 dark:text-amber-200 text-xs space-y-2">
                  <div className="font-bold flex items-center justify-between">
                    <span className="flex items-center gap-1.5">
                      <span>Notas de Crédito Vinculadas</span>
                      {selectedDoc.notas_credito && selectedDoc.notas_credito.length > 0 && (
                        <span className="px-1.5 py-0.2 rounded-full bg-amber-200/60 dark:bg-amber-900/60 text-[10px]">
                          {selectedDoc.notas_credito.length}
                        </span>
                      )}
                    </span>
                    {selectedDoc.total_nc ? (
                      <span className="font-mono text-red-600 dark:text-red-400 font-bold">Total: -{formatPYG(selectedDoc.total_nc)}</span>
                    ) : null}
                  </div>
                  {selectedDoc.notas_credito && selectedDoc.notas_credito.length > 0 ? (
                    <div className="space-y-1.5">
                      {selectedDoc.notas_credito.map((nc: any, idx: number) => (
                        <div key={nc.id || idx} className="p-2 rounded bg-white/70 dark:bg-slate-800/70 border border-amber-200/60 dark:border-amber-800/50 flex items-center justify-between text-xs">
                          <div>
                            <span className="font-mono font-bold text-gray-900 dark:text-white">NC N° {nc.numero}</span>
                            {nc.created_at && (
                              <span className="text-[10px] text-gray-400 ml-2">
                                {typeof nc.created_at === "string" ? nc.created_at.slice(0, 10) : nc.created_at}
                              </span>
                            )}
                            {nc.motivo && <div className="text-[11px] text-gray-500 mt-0.5">{nc.motivo}</div>}
                          </div>
                          <span className="font-mono font-bold text-red-600 dark:text-red-400">-{formatPYG(nc.total || nc.monto || 0)}</span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div>{selectedDoc.notas_cobranza}</div>
                  )}
                </div>
              )}

              {invoiceItems.length > 0 && (
                <div>
                  <h5 className="font-bold text-gray-500 uppercase tracking-wider mb-2 text-[11px]">Ítems Facturados</h5>
                  <div className="space-y-1">
                    {invoiceItems.map(item => (
                      <div key={item.id} className="p-2 rounded border flex items-center justify-between">
                        <span>{item.descripcion || item.producto?.nombre || "Producto"} (x{item.cantidad || 1})</span>
                        <span className="font-mono font-semibold">{formatPYG(item.total || 0)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {docPayments.length > 0 && (
                <div>
                  <h5 className="font-bold text-gray-500 uppercase tracking-wider mb-2 text-[11px]">Historial de Pagos Aplicados</h5>
                  <div className="space-y-1">
                    {docPayments.map(p => (
                      <div key={p.id} className="p-2 rounded bg-emerald-50/50 text-emerald-900 dark:bg-emerald-950/20 dark:text-emerald-300 flex items-center justify-between gap-2">
                        <span>{p.fecha} · {p.forma_pago || "Pago"} {p.referencia ? `(${p.referencia})` : ""}</span>
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-bold">{formatPYG(p.monto)}</span>
                          <button
                            onClick={() => api.accountsReceivable.downloadReceiptA5Pdf(p.id)}
                            className="p-1 rounded hover:bg-emerald-200/60 dark:hover:bg-emerald-900/60 text-emerald-700 dark:text-emerald-300 transition"
                            title="Descargar Recibo de Cobro A5 con QR (PDF)"
                          >
                            <Printer className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleOpenRectify(p)}
                            className="p-1 rounded hover:bg-blue-200/60 dark:hover:bg-blue-900/60 text-blue-700 dark:text-blue-300 transition"
                            title="Rectificar Medio de Pago o Cuenta Bancaria"
                          >
                            <Pencil className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}

                  </div>
                </div>
              )}
            </div>

            <div className="p-6 border-t flex justify-end">
              <button onClick={() => setSelectedDoc(null)} className="btn-outline text-xs">Cerrar</button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Registrar Gestión de Cobranza */}
      {showCollectionForm && (
        <div className="modal-overlay" onClick={() => setShowCollectionForm(false)}>
          <div className="modal-content max-w-md" onClick={e => e.stopPropagation()}>
            <div className="p-6 border-b">
              <h3 className="text-lg font-bold text-gray-900 dark:text-white">Registrar Gestión de Cobranza</h3>
            </div>
            <div className="p-6 space-y-3 text-xs">
              <div>
                <label className="label-field">Tipo de Contacto</label>
                <select className="input-field" value={collectionForm.tipo} onChange={e => setCollectionForm({ ...collectionForm, tipo: e.target.value })}>
                  <option value="llamada">Llamada Telefónica</option>
                  <option value="whatsapp">Mensaje de WhatsApp</option>
                  <option value="visita">Visita Presencial</option>
                  <option value="correo">Correo Electrónico</option>
                </select>
              </div>
              <div>
                <label className="label-field">Resultado / Acuerdo</label>
                <input className="input-field" placeholder="Ej: Prometió pagar el viernes" value={collectionForm.resultado} onChange={e => setCollectionForm({ ...collectionForm, resultado: e.target.value })} />
              </div>
              <div>
                <label className="label-field">Fecha Compromiso de Pago</label>
                <input className="input-field" type="date" value={collectionForm.compromiso_pago} onChange={e => setCollectionForm({ ...collectionForm, compromiso_pago: e.target.value })} />
              </div>
              <div>
                <label className="label-field">Monto Comprometido (₲)</label>
                <input className="input-field font-mono" type="number" value={collectionForm.monto_comprometido} onChange={e => setCollectionForm({ ...collectionForm, monto_comprometido: e.target.value })} />
              </div>
            </div>
            <div className="p-6 border-t flex justify-end gap-3">
              <button onClick={() => setShowCollectionForm(false)} className="btn-ghost text-xs">Cancelar</button>
              <button onClick={handleCreateCollectionAction} className="btn-primary text-xs">Guardar Gestión</button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Configuración de Política de Bloqueo por Mora */}
      {showPolicyModal && (
        <div className="modal-overlay z-50 flex items-center justify-center p-3 bg-slate-950/80 backdrop-blur-sm" onClick={() => setShowPolicyModal(false)}>
          <div
            className="modal-box max-w-lg w-full bg-slate-900 border border-slate-700/80 shadow-2xl rounded-2xl overflow-hidden p-0 animate-in fade-in zoom-in-95 duration-150"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Header */}
            <div className="p-5 border-b border-slate-800 bg-slate-950/60 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div className={`p-2.5 rounded-xl border ${formPolicyActivo ? 'bg-amber-500/10 border-amber-500/30 text-amber-400' : 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400'}`}>
                  <ShieldAlert className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-black text-white tracking-tight">Política de Restricción por Mora</h3>
                  <p className="text-xs text-slate-400">Control de ventas a crédito / Extra Club con facturas vencidas</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowPolicyModal(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Body */}
            <div className="p-6 space-y-6">
              {/* Toggle Bloqueo Activo */}
              <div className="p-4 rounded-xl bg-slate-800/60 border border-slate-700/80 flex items-start justify-between gap-4">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-bold text-white">Bloqueo de facturación por atraso</span>
                    <span className={`text-[10px] px-2 py-0.5 rounded-full font-black ${
                      formPolicyActivo
                        ? 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
                        : 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                    }`}>
                      {formPolicyActivo ? 'ACTIVADO' : 'DESACTIVADO'}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 leading-relaxed">
                    {formPolicyActivo
                      ? 'Si un cliente tiene facturas vencidas por más de los días fijados, el sistema no permitirá facturar a crédito en Extra Club sin autorización de supervisor.'
                      : 'La restricción está desactivada. Los clientes con saldo de crédito disponible podrán facturar con normalidad aunque tengan comprobantes vencidos antiguos.'}
                  </p>
                </div>
                <label className="relative inline-flex items-center cursor-pointer shrink-0 mt-1">
                  <input
                    type="checkbox"
                    checked={formPolicyActivo}
                    onChange={(e) => setFormPolicyActivo(e.target.checked)}
                    className="sr-only peer"
                  />
                  <div className="w-11 h-6 bg-slate-700 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-slate-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-amber-500"></div>
                </label>
              </div>

              {/* Días de mora límite */}
              <div className={`space-y-3 transition-opacity ${formPolicyActivo ? 'opacity-100' : 'opacity-40 pointer-events-none'}`}>
                <div className="flex items-center justify-between">
                  <label className="text-xs font-bold text-slate-300 uppercase tracking-wider">
                    Días de atraso permitidos antes del bloqueo
                  </label>
                  <span className="text-xs font-mono font-bold text-amber-400">
                    {formPolicyDias} días de mora
                  </span>
                </div>

                <div className="flex items-center gap-3">
                  <div className="relative flex-1">
                    <input
                      type="number"
                      min={1}
                      max={365}
                      value={formPolicyDias}
                      onChange={(e) => setFormPolicyDias(Math.max(1, parseInt(e.target.value) || 1))}
                      disabled={!formPolicyActivo}
                      className="w-full px-3.5 py-2.5 bg-slate-950 border border-slate-700 rounded-xl text-white font-mono text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                    <span className="absolute right-3 top-2.5 text-xs text-slate-500">días</span>
                  </div>
                </div>

                {/* Presets rápidos */}
                <div className="flex items-center gap-2 pt-1 flex-wrap">
                  <span className="text-[11px] text-slate-400">Ajustes rápidos:</span>
                  {[30, 45, 60, 90, 120].map((d) => (
                    <button
                      key={d}
                      type="button"
                      onClick={() => setFormPolicyDias(d)}
                      disabled={!formPolicyActivo}
                      className={`px-2.5 py-1 rounded-lg text-xs font-bold font-mono transition ${
                        formPolicyDias === d
                          ? 'bg-amber-500/30 text-amber-300 border border-amber-500/50'
                          : 'bg-slate-800 text-slate-400 hover:text-white hover:bg-slate-750 border border-slate-700'
                      }`}
                    >
                      {d} días
                    </button>
                  ))}
                </div>

                <p className="text-[11px] text-slate-400 leading-normal">
                  💡 <strong>Ejemplo:</strong> Establecer en {formPolicyDias} días significa que un cliente con un comprobante impago vencido hace {formPolicyDias + 1} días será retenido automáticamente en caja.
                </p>
              </div>

              {/* Convenios corporativos nota */}
              <div className="p-3 bg-blue-950/30 border border-blue-800/40 rounded-xl flex items-start gap-2.5">
                <span className="text-base">🏢</span>
                <p className="text-[11px] text-blue-200/90 leading-relaxed">
                  <strong>Convenios Empresariales:</strong> Los funcionarios con empresa vinculada (ej. Grupo Santa Teresa E.A.S.) liquidan vía remisión corporativa / descuento de nómina, por lo que están exentos del bloqueo individual de mora minorista.
                </p>
              </div>
            </div>

            {/* Footer */}
            <div className="p-4 border-t border-slate-800 bg-slate-950/60 flex items-center justify-end gap-3">
              <button
                type="button"
                onClick={() => setShowPolicyModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold text-slate-400 hover:text-white transition"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleSavePolicy}
                disabled={savingPolicy}
                className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-indigo-600 to-blue-600 hover:from-indigo-500 hover:to-blue-500 text-white font-extrabold text-xs transition flex items-center gap-2 shadow-lg shadow-indigo-950/40 disabled:opacity-50"
              >
                {savingPolicy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
                <span>Guardar Política</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Compensación de Consumo Interno (Grupo Santa Teresa E.A.S.) */}
      {showCompensarModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-3 bg-slate-950/80 backdrop-blur-sm" onClick={() => setShowCompensarModal(false)}>
          <div
            className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-2xl rounded-2xl max-w-2xl w-full max-h-[90vh] flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Cabecera */}
            <div className="p-5 border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/60 flex items-center justify-between shrink-0">
              <div className="flex items-center gap-3">
                <div className="p-2.5 rounded-xl bg-purple-500/10 border border-purple-500/30 text-purple-600 dark:text-purple-400">
                  <RotateCcw className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-black text-slate-900 dark:text-white tracking-tight">
                      Compensar Facturas de Consumo Interno
                    </h3>
                    <span className="text-[10px] px-2 py-0.5 rounded-full font-bold bg-purple-100 text-purple-800 dark:bg-purple-900/50 dark:text-purple-300 border border-purple-200 dark:border-purple-800">
                      {compensateTargetDocs.length} {compensateTargetDocs.length === 1 ? "factura" : "facturas"}
                    </span>
                  </div>
                  <p className="text-xs text-slate-500 dark:text-slate-400 font-medium">
                    Grupo Santa Teresa E.A.S. (RUC 80150377-9) · Imputación a Gastos
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowCompensarModal(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Cuerpo Scrollable */}
            <form onSubmit={handleConfirmCompensacion} className="flex-1 overflow-y-auto p-6 space-y-5 text-xs">
              {/* Tarjeta de Resumen del Lote */}
              <div className="p-4 rounded-xl bg-purple-50/60 dark:bg-purple-950/20 border border-purple-200 dark:border-purple-800/50 space-y-3">
                <div className="flex items-center justify-between">
                  <div>
                    <span className="text-[11px] font-bold text-purple-800 dark:text-purple-300 uppercase tracking-wider block">
                      Monto Total a Compensar
                    </span>
                    <span className="text-2xl font-black font-mono text-purple-900 dark:text-purple-200 tracking-tight">
                      {formatPYG(compensateTargetDocs.reduce((acc, d) => acc + (d.saldo_pendiente || 0), 0))}
                    </span>
                  </div>
                  <div className="text-right">
                    <span className="text-xs text-purple-700 dark:text-purple-400 font-bold block">
                      {compensateTargetDocs.length} factura(s) seleccionada(s)
                    </span>
                    <span className="text-[11px] text-purple-600 dark:text-purple-400">
                      Saldo Cuentas por Cobrar a cancelar
                    </span>
                  </div>
                </div>

                {/* Desglose de Facturas */}
                <div className="pt-2 border-t border-purple-200/80 dark:border-purple-800/40">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-purple-800 dark:text-purple-300 block mb-1.5">
                    Detalle de Documentos del Lote:
                  </span>
                  <div className="max-h-28 overflow-y-auto space-y-1 pr-1">
                    {compensateTargetDocs.map((d) => (
                      <div
                        key={d.id}
                        className="p-1.5 rounded-lg bg-white/80 dark:bg-slate-800/80 border border-purple-100 dark:border-purple-900/40 flex items-center justify-between text-[11px]"
                      >
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-bold text-slate-800 dark:text-slate-200">
                            {d.numero_documento || "Doc s/n"}
                          </span>
                          <span className="text-slate-400">·</span>
                          <span className="text-slate-500 font-mono">
                            {d.fecha_emision ? new Date(d.fecha_emision).toLocaleDateString("es-PY") : "—"}
                          </span>
                        </div>
                        <span className="font-mono font-bold text-purple-700 dark:text-purple-300">
                          {formatPYG(d.saldo_pendiente || 0)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              {/* Formulario de Imputación */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {/* Fecha */}
                <div>
                  <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider block mb-1">
                    Fecha de Compensación <span className="text-rose-500">*</span>
                  </label>
                  <input
                    type="date"
                    required
                    value={compFecha}
                    onChange={(e) => setCompFecha(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl text-slate-900 dark:text-white font-mono text-xs focus:outline-none focus:ring-2 focus:ring-purple-500"
                  />
                </div>

                {/* Rubro / Categoría de Gasto */}
                <div>
                  <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider block mb-1">
                    Rubro de Gasto <span className="text-rose-500">*</span>
                  </label>
                  <select
                    required
                    value={compCategoryId}
                    onChange={(e) => setCompCategoryId(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl text-slate-900 dark:text-white text-xs focus:outline-none focus:ring-2 focus:ring-purple-500"
                  >
                    <option value="">-- Seleccionar Rubro --</option>
                    {expenseCategories.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.nombre}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {/* Centro de Costo / Sector */}
                <div>
                  <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider block mb-1">
                    Centro de Costo / Sector
                  </label>
                  <select
                    value={compCostCenterId}
                    onChange={(e) => {
                      const ccId = e.target.value
                      setCompCostCenterId(ccId)
                      const cc = costCenters.find((c) => c.id === ccId)
                      if (cc) {
                        const nom = cc.nombre.toLowerCase()
                        if (nom.includes("panad") || nom.includes("confiter")) {
                          setCompProductionArea("panaderia")
                          setCompNaturaleza("CMV_MATERIA_PRIMA")
                        } else if (nom.includes("rotis") || nom.includes("cocina")) {
                          setCompProductionArea("rotiseria")
                          setCompNaturaleza("CMV_MATERIA_PRIMA")
                        } else if (nom.includes("carni")) {
                          setCompProductionArea("carniceria")
                          setCompNaturaleza("CMV_MATERIA_PRIMA")
                        } else {
                          setCompProductionArea("")
                          setCompNaturaleza("OPEX_GASTO_OPERATIVO")
                        }
                      }
                    }}
                    className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl text-slate-900 dark:text-white text-xs focus:outline-none focus:ring-2 focus:ring-purple-500"
                  >
                    <option value="">-- Sin Centro de Costo Específico --</option>
                    {costCenters.map((cc) => (
                      <option key={cc.id} value={cc.id}>
                        {cc.nombre}
                      </option>
                    ))}
                  </select>
                </div>

                {/* Naturaleza Económica */}
                <div>
                  <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider block mb-1">
                    Naturaleza Económica
                  </label>
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() => setCompNaturaleza("CMV_MATERIA_PRIMA")}
                      className={`px-2.5 py-2 rounded-xl text-xs font-bold border transition text-center ${
                        compNaturaleza === "CMV_MATERIA_PRIMA"
                          ? "bg-purple-600 text-white border-purple-600 shadow-sm"
                          : "bg-slate-50 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:bg-slate-100"
                      }`}
                    >
                      CMV Materia Prima
                    </button>
                    <button
                      type="button"
                      onClick={() => setCompNaturaleza("OPEX_GASTO_OPERATIVO")}
                      className={`px-2.5 py-2 rounded-xl text-xs font-bold border transition text-center ${
                        compNaturaleza === "OPEX_GASTO_OPERATIVO"
                          ? "bg-indigo-600 text-white border-indigo-600 shadow-sm"
                          : "bg-slate-50 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-slate-300 dark:border-slate-700 hover:bg-slate-100"
                      }`}
                    >
                      OPEX Gasto Op.
                    </button>
                  </div>
                </div>
              </div>

              {/* Selector de Requisición de Producción Vinculada (Opcional) */}
              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700/80 space-y-1.5">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
                    <Warehouse className="w-3.5 h-3.5 text-purple-600 dark:text-purple-400" />
                    Vale de Requisición de Producción Vinculado:
                  </label>
                  <span className="text-[10px] text-slate-500 font-medium">Opcional</span>
                </div>
                <select
                  value={compRequisicionId}
                  onChange={(e) => {
                    const rId = e.target.value
                    setCompRequisicionId(rId)
                    const req = availableRequisitions.find((r) => r.id === rId)
                    if (req) {
                      setCompProductionArea(req.area_destino || "panaderia")
                      setCompNaturaleza("CMV_MATERIA_PRIMA")
                      setCompObservaciones(
                        `Compensación Vale ${req.numero_requisicion} (${req.area_destino?.toUpperCase()}) - ${compensateTargetDocs.length} facturas`
                      )
                    }
                  }}
                  className="w-full px-3 py-2 bg-white dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl text-slate-900 dark:text-white font-mono text-xs focus:outline-none focus:ring-2 focus:ring-purple-500"
                >
                  <option value="">-- Sin Vale Específico --</option>
                  {availableRequisitions.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.numero_requisicion} • {r.area_destino?.toUpperCase()} • {r.solicitante_nombre} ({formatPYG(r.total_costo_estimado || 0)})
                    </option>
                  ))}
                </select>
                {compRequisicionId && (
                  <p className="text-[11px] text-emerald-600 dark:text-emerald-400 font-semibold flex items-center gap-1">
                    <Check className="w-3 h-3" />
                    El vale pasará automáticamente a estado COMPENSADA y se imputará al Costo de Ventas.
                  </p>
                )}
              </div>

              {/* Observaciones */}
              <div>
                <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300 uppercase tracking-wider block mb-1">
                  Observaciones / Justificación
                </label>
                <textarea
                  rows={2}
                  value={compObservaciones}
                  onChange={(e) => setCompObservaciones(e.target.value)}
                  placeholder="Detalle o justificación de la compensación..."
                  className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl text-slate-900 dark:text-white text-xs focus:outline-none focus:ring-2 focus:ring-purple-500 resize-none"
                />
              </div>

              {/* Info Banner */}
              <div className="p-3 bg-purple-50/70 dark:bg-purple-950/30 border border-purple-200/80 dark:border-purple-800/40 rounded-xl flex items-start gap-2.5">
                <span className="text-base shrink-0">ℹ️</span>
                <p className="text-[11px] text-purple-900 dark:text-purple-200/90 leading-relaxed">
                  <strong>Sin impacto en dinero físico:</strong> Esta operación cancela los documentos en Cuentas por Cobrar y crea el comprobante correspondiente en el módulo de Gastos con forma de pago <code>COMPENSACION_CONSUMO_INTERNO</code>. Ni los Fondos Fijos (Caja de Administración) ni Bóveda sufren variaciones de saldo.
                </p>
              </div>

              {/* Pie de Acciones anclado dentro del modal */}
              <div className="pt-4 border-t border-slate-200 dark:border-slate-800 flex items-center justify-end gap-3 shrink-0">
                <button
                  type="button"
                  onClick={() => setShowCompensarModal(false)}
                  className="px-4 py-2.5 rounded-xl text-xs font-bold text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-white transition"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={submittingCompensacion || compensateTargetDocs.length === 0}
                  className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white font-extrabold text-xs transition flex items-center gap-2 shadow-lg shadow-purple-950/30 disabled:opacity-50"
                >
                  {submittingCompensacion ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <RotateCcw className="w-4 h-4" />
                  )}
                  <span>
                    Confirmar Compensación ({formatPYG(compensateTargetDocs.reduce((acc, d) => acc + (d.saldo_pendiente || 0), 0))})
                  </span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL: Rectificar Imputación / Canal de Cobro */}
      {showRectifyModal && rectifyPaymentTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
          <div className="max-w-lg w-full max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
            {/* Cabecera */}
            <div className="p-4 sm:p-5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between shrink-0">
              <div className="flex items-center gap-2">
                <Landmark className="w-5 h-5 text-blue-600 dark:text-blue-400" />
                <div>
                  <h3 className="font-bold text-sm text-slate-900 dark:text-white">
                    Rectificar Imputación / Canal de Cobro
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    Recibo #{rectifyPaymentTarget.numero_recibo || rectifyPaymentTarget.id?.slice(0, 8)} · Monto: {formatPYG(rectifyPaymentTarget.monto || rectifyPaymentTarget.monto_total || 0)}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowRectifyModal(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 transition"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Cuerpo */}
            <div className="p-5 overflow-y-auto space-y-4 text-xs flex-1">
              <div className="p-3 rounded-xl bg-blue-50/60 dark:bg-blue-950/20 border border-blue-200/60 dark:border-blue-900/40 text-blue-900 dark:text-blue-300 space-y-1">
                <p className="font-semibold text-[11px]">¿Cómo funciona la rectificación?</p>
                <p className="text-[11px] leading-relaxed">
                  Permite corregir errores de tipeo al imputar un cobro (ej. si se cargó en Efectivo o en otro banco). Los saldos bancarios y de bóveda se recalculan y sincronizan atómicamente. Las facturas del cliente permanecen debidamente canceladas.
                </p>
              </div>

              <div>
                <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Forma de Pago de Destino
                </label>
                <select
                  value={rectifyForm.forma_pago}
                  onChange={(e) => setRectifyForm({ ...rectifyForm, forma_pago: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 font-semibold"
                >
                  <option value="transferencia">Transferencia Bancaria</option>
                  <option value="deposito_bancario">Depósito Bancario</option>
                  <option value="efectivo">Efectivo (Bóveda Central)</option>
                </select>
              </div>

              {["transferencia", "deposito_bancario"].includes(rectifyForm.forma_pago) && (
                <div>
                  <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">
                    Cuenta Bancaria de Destino *
                  </label>
                  <select
                    value={rectifyForm.bank_account_id}
                    onChange={(e) => setRectifyForm({ ...rectifyForm, bank_account_id: e.target.value })}
                    className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 font-semibold"
                  >
                    <option value="">-- Seleccionar cuenta bancaria --</option>
                    {rectifyBanks.map((b: any) => (
                      <option key={b.id} value={b.id}>
                        {b.banco} ({b.tipo} - {b.numero_cuenta})
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">
                    N° Comprobante / Voucher / Referencia
                  </label>
                  <input
                    type="text"
                    value={rectifyForm.referencia}
                    onChange={(e) => setRectifyForm({ ...rectifyForm, referencia: e.target.value })}
                    placeholder="Ej: 22661632 o 2611065519382"
                    className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 font-mono"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">
                    Fecha de la Operación
                  </label>
                  <input
                    type="date"
                    value={rectifyForm.fecha_transferencia}
                    onChange={(e) => setRectifyForm({ ...rectifyForm, fecha_transferencia: e.target.value })}
                    className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 font-mono"
                  />
                </div>
              </div>

              <div>
                <label className="block font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Motivo de la Rectificación * (Auditoría)
                </label>
                <textarea
                  rows={2}
                  value={rectifyForm.motivo}
                  onChange={(e) => setRectifyForm({ ...rectifyForm, motivo: e.target.value })}
                  placeholder="Ej: Cajero seleccionó Banco Continental por error, comprobante muestra transferencia a Interfisa"
                  className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 resize-none text-slate-900 dark:text-white"
                />
              </div>
            </div>

            {/* Pie de Acciones */}
            <div className="p-4 border-t border-slate-200 dark:border-slate-800 flex justify-end gap-2 bg-slate-50 dark:bg-slate-900/80 shrink-0">
              <button
                type="button"
                onClick={() => setShowRectifyModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white transition"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={rectifyLoading}
                onClick={handleSaveRectify}
                className="px-5 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-bold text-xs shadow-md transition flex items-center gap-1.5 disabled:opacity-50"
              >
                {rectifyLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                Guardar Rectificación
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: Anular Cobro (Sin eliminar el recibo) */}
      {voidPaymentTarget && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => !voidingPayment && setVoidPaymentTarget(null)}
        >
          <div
            className="bg-white dark:bg-slate-900 w-full max-w-lg max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl border border-slate-200 dark:border-slate-700"
            onClick={e => e.stopPropagation()}
          >
            <div className="shrink-0 px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between bg-rose-50/70 dark:bg-rose-950/20">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-rose-600 text-white">
                  <Ban className="w-4 h-4" />
                </div>
                <div>
                  <h3 className="text-base font-black text-slate-900 dark:text-white">
                    Anular Recibo de Cobro
                  </h3>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    {voidPaymentTarget.numero_recibo || voidPaymentTarget.id?.slice(0, 8)} · {voidPaymentTarget.customer_name || "Cliente"}
                  </p>
                </div>
              </div>
              <button
                type="button"
                disabled={voidingPayment}
                onClick={() => setVoidPaymentTarget(null)}
                className="p-1.5 rounded-lg hover:bg-slate-200/60 dark:hover:bg-slate-800 text-slate-400"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-6 space-y-4 text-xs">
              <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700 flex items-center justify-between">
                <div>
                  <span className="text-[10px] font-bold uppercase text-slate-400 block">Monto del Recibo</span>
                  <span className="text-lg font-black font-mono text-slate-900 dark:text-white">
                    {formatPYG(voidPaymentTarget.monto_total || 0)}
                  </span>
                </div>
                <div className="text-right">
                  <span className="text-[10px] font-bold uppercase text-slate-400 block">Forma de Pago</span>
                  <span className="font-bold capitalize text-slate-700 dark:text-slate-200">
                    {(voidPaymentTarget.forma_pago || "pago").replace(/_/g, " ")}
                  </span>
                </div>
              </div>

              <div className="p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/60 text-amber-900 dark:text-amber-200 space-y-1">
                <p className="font-bold">Esta acción conservará el recibo marcado como ANULADO y revertirá automáticamente:</p>
                <ul className="list-disc pl-4 space-y-0.5 text-[11px]">
                  <li>Los saldos pendientes de las facturas canceladas por este recibo.</li>
                  <li>Los cheques recibidos en cartera vinculados (si no fueron cobrados aún).</li>
                  <li>Los ingresos registrados en Bóveda Central o Cuentas Bancarias.</li>
                  <li>Cualquier saldo a favor retenido/disponible no utilizado generado por este recibo.</li>
                </ul>
              </div>

              <div>
                <label className="label-field font-bold text-slate-700 dark:text-slate-300">
                  Motivo de Anulación *
                </label>
                <textarea
                  rows={3}
                  placeholder="Ej: Cobro cargado por error en cheque en lugar de efectivo..."
                  value={voidPaymentMotivo}
                  onChange={e => setVoidPaymentMotivo(e.target.value)}
                  className="input-field text-xs resize-none"
                />
              </div>
            </div>

            <div className="shrink-0 px-6 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex justify-end gap-2">
              <button
                type="button"
                disabled={voidingPayment}
                onClick={() => setVoidPaymentTarget(null)}
                className="btn-outline text-xs"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={voidingPayment || voidPaymentMotivo.trim().length < 3}
                onClick={async () => {
                  setVoidingPayment(true)
                  try {
                    const res = await api.accountsReceivable.voidPayment(voidPaymentTarget.id, voidPaymentMotivo.trim())
                    toast.success(
                      "Recibo Anulado",
                      `Recibo #${res.numero_recibo} anulado. Se reabrieron ${res.documentos_reabiertos} facturas (${formatPYG(res.monto_restaurado)}).`
                    )
                    setVoidPaymentTarget(null)
                    await Promise.all([fetchReceipts(), fetchData()])
                  } catch (err: any) {
                    toast.error("No se pudo anular", err?.message || "Error al anular el recibo")
                  } finally {
                    setVoidingPayment(false)
                  }
                }}
                className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold transition flex items-center gap-1.5 disabled:opacity-50"
              >
                {voidingPayment ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Ban className="w-3.5 h-3.5" />}
                Confirmar Anulación
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
