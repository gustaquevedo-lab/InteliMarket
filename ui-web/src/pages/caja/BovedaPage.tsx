import { useState, useEffect } from "react"
import {
  Banknote, ShieldAlert, ShieldCheck, History, RefreshCw, Loader2,
  TrendingDown, TrendingUp, AlertTriangle, Clock, Landmark, CheckCircle,
  XCircle, FileText, Lock, KeyRound, DollarSign, ArrowUpRight, ArrowDownRight,
  ChevronRight, Building2, Store, Activity, Layers, Download, Check, Sparkles, X,
  PackageCheck, Inbox, Send, FileSpreadsheet, Calendar, Search, Printer, Wallet, RotateCcw,
  Coins, ArrowLeftRight, Plus
} from "lucide-react"
import {
  api, downloadAuthenticated, type BankAccount, type BankTransaction,
  type VaultDashboard, type VaultEntry, type CashierFundAssignmentItem,
  type VaultPettyFundData, type VaultPettyFundAuditItem, type TenantUser
} from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG, formatDate, formatDateTime, getTodayAsuncion, getAsuncionDateStr, formatBRL, formatUSD, formatCurrency } from "../../utils/format"
import CurrencyInput from "../../components/CurrencyInput"

const downloadPdf = (endpoint: string, filename: string) => downloadAuthenticated(endpoint, undefined, filename)

interface ApSupplierAging {
  supplier_id: string
  razon_social: string
  total_pendiente: string | number
  vencido: string | number
  por_vencer: string | number
}

interface ArCustomerAging {
  customer_id: string
  customer_name: string
  saldo_total: number
}

type ActiveVaultTab = "custodia" | "remesas" | "bancos" | "calce" | "movimientos" | "reportes"

export default function BovedaPage() {
  const [activeTab, setActiveTab] = useState<ActiveVaultTab>("custodia")
  const getInitialBovedaDates = () => {
    const now = new Date()
    const pyStr = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Asuncion" }).format(now)
    const dDesde = new Date()
    dDesde.setDate(dDesde.getDate() - 30)
    const desdeStr = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Asuncion" }).format(dDesde)
    return { desde: desdeStr, hasta: pyStr }
  }
  const [bovRepDesde, setBovRepDesde] = useState(() => getInitialBovedaDates().desde)
  const [bovRepHasta, setBovRepHasta] = useState(() => getInitialBovedaDates().hasta)
  const [downloadingBovPdf, setDownloadingBovPdf] = useState(false)
  const [remittances, setRemittances] = useState<any[]>([])
  const [receivingRemittanceId, setReceivingRemittanceId] = useState<string | null>(null)
  const [banks, setBanks] = useState<BankAccount[]>([])
  const [deposits, setDeposits] = useState<BankTransaction[]>([])
  const [pendientes, setPendientes] = useState<{ id: string; titulo: string; monto_relacionado?: string; entidad_relacionada?: string }[]>([])
  const [apAging, setApAging] = useState<{ aging_buckets: { rango: string; monto: string; facturas: number }[]; por_supplier: ApSupplierAging[] } | null>(null)
  const [arAging, setArAging] = useState<{ buckets: { rango: string; monto: number; cantidad: number }[]; por_clientes: ArCustomerAging[] } | null>(null)
  const [movements, setMovements] = useState<{ id: string; tipo: string; monto: number; moneda: string; fecha: string; usuario: string; observaciones: string }[]>([])
  const [vault, setVault] = useState<VaultDashboard | null>(null)
  const [vaultEntries, setVaultEntries] = useState<VaultEntry[]>([])
  const [selectedEntries, setSelectedEntries] = useState<string[]>([])
  const [depositing, setDepositing] = useState(false)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [depositApprovals, setDepositApprovals] = useState<{
    id: string
    entry_ids: string[]
    monto_total_pyg: number
    estado: string
    aprobado_supervisor_id: string | null
    aprobado_gerente_id: string | null
    created_at: string
  }[]>([])
  const [approvalActionId, setApprovalActionId] = useState<string | null>(null)
  const [exportingPdf, setExportingPdf] = useState(false)
  const [searchMovements, setSearchMovements] = useState("")
  const [fechaDesde, setFechaDesde] = useState<string>("")
  const [fechaHasta, setFechaHasta] = useState<string>(() => getTodayAsuncion())

  // Fondo Permanente de Sencillo & Asignaciones de Cajeras
  const [pettyFund, setPettyFund] = useState<VaultPettyFundData | null>(null)
  const [pettyFundAudits, setPettyFundAudits] = useState<VaultPettyFundAuditItem[]>([])
  const [cashierFunds, setCashierFunds] = useState<CashierFundAssignmentItem[]>([])
  const [tenantUsers, setTenantUsers] = useState<TenantUser[]>([])

  // Modales de Fondo Permanente de Sencillo
  const [showAdjustPettyModal, setShowAdjustPettyModal] = useState(false)
  const [adjustPettyMonto, setAdjustPettyMonto] = useState("0")
  const [adjustPettyTipo, setAdjustPettyTipo] = useState<"aumento" | "disminucion">("aumento")
  const [adjustPettyMotivo, setAdjustPettyMotivo] = useState("")
  const [adjustPettyAfectarBoveda, setAdjustPettyAfectarBoveda] = useState(true)
  const [adjustPettyLoading, setAdjustPettyLoading] = useState(false)

  const [showAuditPettyModal, setShowAuditPettyModal] = useState(false)
  const [auditPettyContado, setAuditPettyContado] = useState("0")
  const [auditPettyAjustar, setAuditPettyAjustar] = useState(false)
  const [auditPettyObs, setAuditPettyObs] = useState("")
  const [auditPettyLoading, setAuditPettyLoading] = useState(false)

  const [showPettyAuditsModal, setShowPettyAuditsModal] = useState(false)

  // Modales de Asignación y Devolución de Fondos a Cajeras
  const [showAssignCashierModal, setShowAssignCashierModal] = useState(false)
  const [assignUserId, setAssignUserId] = useState("")
  const [assignPyg, setAssignPyg] = useState("500000")
  const [assignBrl, setAssignBrl] = useState("300")
  const [assignDebitar, setAssignDebitar] = useState(true)
  const [assignObs, setAssignObs] = useState("")
  const [assignLoading, setAssignLoading] = useState(false)

  const [showReturnCashierModal, setShowReturnCashierModal] = useState<CashierFundAssignmentItem | null>(null)
  const [returnPyg, setReturnPyg] = useState("0")
  const [returnBrl, setReturnBrl] = useState("0")
  const [returnDesactivar, setReturnDesactivar] = useState(true)
  const [returnIngresar, setReturnIngresar] = useState(true)
  const [returnObs, setReturnObs] = useState("")
  const [returnLoading, setReturnLoading] = useState(false)

  // Modal de Canje / Transferencia de Divisas en Bóveda
  const [showExchangeModal, setShowExchangeModal] = useState(false)
  const [exchangeMonedaOrigen, setExchangeMonedaOrigen] = useState<"BRL" | "USD" | "PYG">("BRL")
  const [exchangeMonedaDestino, setExchangeMonedaDestino] = useState<"BRL" | "USD" | "PYG">("PYG")
  const [exchangeMontoOrigen, setExchangeMontoOrigen] = useState<number>(0)
  const [exchangeCotizacion, setExchangeCotizacion] = useState<number>(1035)
  const [exchangeMontoDestino, setExchangeMontoDestino] = useState<number>(0)
  const [exchangeEntidad, setExchangeEntidad] = useState("Cambios Chaco")
  const [exchangeObs, setExchangeObs] = useState("")
  const [exchangeLoading, setExchangeLoading] = useState(false)

  type VaultCurrency = "PYG" | "BRL" | "USD" | "CHEQUE"
  const [kardexMoneda, setKardexMoneda] = useState<VaultCurrency>("PYG")
  const [kardexDesde, setKardexDesde] = useState(() => getInitialBovedaDates().desde)
  const [kardexHasta, setKardexHasta] = useState(() => getInitialBovedaDates().hasta)
  const [kardexSearch, setKardexSearch] = useState("")
  const [kardexLoading, setKardexLoading] = useState(false)
  const [kardexData, setKardexData] = useState<{
    moneda: string
    saldo_actual: number
    total_ingresos: number
    total_egresos: number
    cantidad_movimientos: number
    movimientos: {
      id: string
      fecha: string
      fecha_str: string
      tipo: "ingreso" | "egreso"
      concepto: string
      origen: string
      referencia: string
      monto_ingreso: number
      monto_egreso: number
      saldo_acumulado: number
      estado: string
      usuario?: string
      observaciones?: string
      detalles?: any
    }[]
  } | null>(null)

  const loadKardex = async (moneda: VaultCurrency = kardexMoneda, desde = kardexDesde, hasta = kardexHasta) => {
    setKardexLoading(true)
    try {
      const res = await api.vault.kardex({
        moneda,
        fecha_desde: desde || undefined,
        fecha_hasta: hasta || undefined,
      })
      setKardexData(res)
    } catch (err) {
      console.error("Error loading vault kardex", err)
      toast.error("Error", "No se pudo cargar el kardex de la bóveda seleccionada")
    } finally {
      setKardexLoading(false)
    }
  }

  useEffect(() => {
    if (activeTab === "movimientos") {
      loadKardex(kardexMoneda, kardexDesde, kardexHasta)
    }
  }, [activeTab, kardexMoneda])

  const formatVaultMoney = (val: number, cur: string) => {
    if (cur === "BRL") return formatBRL(val)
    if (cur === "USD") return formatUSD(val)
    return formatPYG(val)
  }

  const toast = useToast()

  const handleExportMovimientos = async () => {
    setExportingPdf(true)
    try {
      const getPyDate = (d = new Date()) => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Asuncion' }).format(d)
      const hasta = getPyDate()
      const dDesde = new Date()
      dDesde.setDate(dDesde.getDate() - 30)
      const desde = getPyDate(dDesde)
      await downloadPdf(`/v1/vault/export/movimientos.pdf?fecha_desde=${desde}&fecha_hasta=${hasta}`, "libro_movimientos_boveda.pdf")
    } catch {
      toast.error("Error", "No se pudo generar el PDF de movimientos")
    } finally {
      setExportingPdf(false)
    }
  }

  const load = async () => {
    try {
      const corteParam = fechaHasta && fechaHasta < getTodayAsuncion() ? fechaHasta : undefined
      const [bankList, deps, recs, ap, ar, movs, vaultData, entriesData, approvals, remList, pFund, pAudits, cFunds, uList] = await Promise.all([
        api.financial.banks.list({ fecha_corte: corteParam }),
        api.financial.banks.allTransactions({ categoria: "deposito_caja", limit: 100 }),
        api.financeAgent.recommendations("pending").catch(() => []),
        api.financial.aging({ fecha_corte: corteParam }),
        api.accountsReceivable.aging({ fecha_corte: corteParam }),
        api.caja.registerMovements(),
        api.vault.dashboard({ fecha_corte: corteParam }),
        api.vault.entries({ estado: "en_boveda" }),
        api.vault.depositApprovals.list("pendiente"),
        api.caja.treasuryRemittances.list(),
        api.vault.pettyFund.get().catch(() => null),
        api.vault.pettyFund.listAudits().catch(() => []),
        api.caja.cashierFunds.list().catch(() => []),
        api.auth.users.list().catch(() => []),
      ])
      setBanks(bankList)
      setDeposits([...(deps || [])].sort((a: any, b: any) => new Date(b.fecha || b.created_at || 0).getTime() - new Date(a.fecha || a.created_at || 0).getTime()))
      setPendientes(recs.filter(r => r.tipo === "deposito_pendiente"))
      setApAging(ap as any)
      setArAging(ar as any)
      setMovements([...(movs || [])].sort((a: any, b: any) => new Date(b.fecha || b.created_at || 0).getTime() - new Date(a.fecha || a.created_at || 0).getTime()))
      setVault(vaultData)
      setVaultEntries([...(entriesData || [])].sort((a: any, b: any) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime()))
      setDepositApprovals([...(approvals || [])].sort((a: any, b: any) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime()))
      setRemittances([...(remList || [])].sort((a: any, b: any) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime()))
      setPettyFund(pFund)
      setPettyFundAudits(pAudits || [])
      setCashierFunds(cFunds || [])
      setTenantUsers(uList || [])
    } catch {
      setBanks([])
      setDeposits([])
      setPendientes([])
      setRemittances([])
      setPettyFundAudits([])
      setCashierFunds([])
      setTenantUsers([])
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }

  // Estados para el Modal de Punteo y Verificación de Remesas en Tesorería
  const [selectedRemittanceForPunteo, setSelectedRemittanceForPunteo] = useState<any | null>(null)
  const [loadingRemittanceDetail, setLoadingRemittanceDetail] = useState(false)
  const [punteoChecks, setPunteoChecks] = useState<Record<string, boolean>>({})
  const [punteoObservaciones, setPunteoObservaciones] = useState("")
  const [confirmingReceipt, setConfirmingReceipt] = useState(false)

  const handleOpenPunteoModal = async (remId: string) => {
    setLoadingRemittanceDetail(true)
    try {
      const fullRem = await api.caja.treasuryRemittances.get(remId)
      setSelectedRemittanceForPunteo(fullRem)
      setPunteoObservaciones(fullRem.observaciones || "")
      const initialChecks: Record<string, boolean> = {}
      if (fullRem.items) {
        fullRem.items.forEach((it: any) => {
          initialChecks[it.id] = it.verificado_tesoreria || fullRem.estado === "recibido_en_boveda"
        })
      }
      setPunteoChecks(initialChecks)
    } catch (e: any) {
      toast.error("Error al abrir remesa", e?.message || "No se pudo cargar el detalle del remito.")
    } finally {
      setLoadingRemittanceDetail(false)
    }
  }

  const handleTogglePunteoCheck = (itemId: string) => {
    setPunteoChecks(prev => ({
      ...prev,
      [itemId]: !prev[itemId]
    }))
  }

  const handleToggleAllPunteo = (checkAll: boolean) => {
    if (!selectedRemittanceForPunteo?.items) return
    const nextChecks: Record<string, boolean> = {}
    selectedRemittanceForPunteo.items.forEach((it: any) => {
      nextChecks[it.id] = checkAll
    })
    setPunteoChecks(nextChecks)
  }

  const handleConfirmPunteoAndReceive = async () => {
    if (!selectedRemittanceForPunteo) return
    const remId = selectedRemittanceForPunteo.id
    const numero = selectedRemittanceForPunteo.numero
    const items = selectedRemittanceForPunteo.items || []
    const allChecked = items.length > 0 && items.every((it: any) => punteoChecks[it.id])

    if (!allChecked && !window.confirm("Hay sobres sin tildar/verificar. ¿Desea confirmar la recepción de todas formas y asentar las observaciones?")) {
      return
    }

    setConfirmingReceipt(true)
    try {
      await api.caja.treasuryRemittances.receive(remId, { observaciones: punteoObservaciones.trim() || undefined })
      toast.success("Remesa Verificada y Recibida", `Remito ${numero} ingresado a Bóveda Central.`)
      setSelectedRemittanceForPunteo(null)
      load()
    } catch (e: any) {
      toast.error("Error al recibir", e?.message || "No se pudo confirmar la recepción.")
    } finally {
      setConfirmingReceipt(false)
    }
  }

  const handleDownloadRemitoPdf = async (remId: string, numero: string) => {
    try {
      await downloadPdf(`/v1/caja/treasury-remittances/${remId}/export/remito.pdf`, `remito_${numero}.pdf`)
      toast.success("Remito Descargado", `PDF del remito ${numero} generado.`)
    } catch {
      toast.error("Error", "No se pudo generar el PDF del remito.")
    }
  }

  useEffect(() => {
    load()
    if (activeTab === "movimientos") {
      loadKardex(kardexMoneda, fechaDesde || kardexDesde, fechaHasta || kardexHasta)
    }
  }, [fechaDesde, fechaHasta])

  const toggleEntry = (id: string) => {
    setSelectedEntries(prev => (prev.includes(id) ? prev.filter(i => i !== id) : [...prev, id]))
  }

  const [showDepositModal, setShowDepositModal] = useState(false)
  const [depositBankId, setDepositBankId] = useState("")
  const [depositBoleta, setDepositBoleta] = useState("")
  const [depositTransportadora, setDepositTransportadora] = useState("Prosegur")
  const [depositFecha, setDepositFecha] = useState(getTodayAsuncion())
  const [depositObservaciones, setDepositObservaciones] = useState("")
  const [submittingDepositToBank, setSubmittingDepositToBank] = useState(false)

  const handleOpenDepositModal = () => {
    if (selectedEntries.length === 0) return
    if (banks.length > 0 && !depositBankId) {
      setDepositBankId(banks[0].id)
    }
    setShowDepositModal(true)
  }

  const handleSubmitDepositToBank = async () => {
    if (!depositBankId) {
      toast.warning("Seleccione una cuenta", "Debe elegir la cuenta bancaria de destino.")
      return
    }
    if (!depositBoleta.trim()) {
      toast.warning("Falta número de boleta", "Ingrese el número de boleta o comprobante bancario.")
      return
    }
    setSubmittingDepositToBank(true)
    try {
      await api.vault.depositToBank({
        entry_ids: selectedEntries,
        bank_account_id: depositBankId,
        numero_boleta: depositBoleta.trim(),
        transportadora: depositTransportadora,
        fecha_deposito: depositFecha,
        observaciones: depositObservaciones.trim() || undefined,
      })
      toast.success(
        "Depósito Bancario Registrado",
        `Boleta #${depositBoleta.trim()} registrada y acreditada en cuenta bancaria.`
      )
      setShowDepositModal(false)
      setSelectedEntries([])
      setDepositBoleta("")
      setDepositObservaciones("")
      load()
    } catch (e: any) {
      toast.error("Error al registrar depósito", e?.message || "Verifique los datos de la remesa.")
    } finally {
      setSubmittingDepositToBank(false)
    }
  }

  // Estados para Modal de Depósito Libre por Monto a Banco (Opción B)
  const [showAmountDepositModal, setShowAmountDepositModal] = useState(false)
  const [amountDepositMonto, setAmountDepositMonto] = useState("")
  const [amountDepositBankId, setAmountDepositBankId] = useState("")
  const [amountDepositBoleta, setAmountDepositBoleta] = useState("")
  const [amountDepositTransportadora, setAmountDepositTransportadora] = useState("Prosegur")
  const [amountDepositFecha, setAmountDepositFecha] = useState(getTodayAsuncion())
  const [amountDepositObservaciones, setAmountDepositObservaciones] = useState("")
  const [submittingAmountDeposit, setSubmittingAmountDeposit] = useState(false)

  const handleOpenAmountDepositModal = () => {
    if (banks.length > 0 && !amountDepositBankId) {
      setAmountDepositBankId(banks[0].id)
    }
    setAmountDepositMonto(saldoBovedaPYG > 0 ? String(saldoBovedaPYG) : "")
    setAmountDepositBoleta("")
    setAmountDepositObservaciones("")
    setShowAmountDepositModal(true)
  }

  const handleSubmitAmountDeposit = async () => {
    const numericMonto = Number(amountDepositMonto.replace(/\./g, "").replace(/,/g, ""))
    if (!numericMonto || numericMonto <= 0) {
      toast.warning("Monto inválido", "Ingrese un monto mayor a 0 para depositar.")
      return
    }
    if (numericMonto > saldoBovedaPYG) {
      toast.warning("Monto excede saldo", `El monto ingresado (${formatPYG(numericMonto)}) supera el saldo disponible en bóveda (${formatPYG(saldoBovedaPYG)}).`)
      return
    }
    if (!amountDepositBankId) {
      toast.warning("Seleccione una cuenta", "Debe elegir la cuenta bancaria de destino.")
      return
    }
    if (!amountDepositBoleta.trim()) {
      toast.warning("Falta número de boleta", "Ingrese el número de boleta o comprobante bancario.")
      return
    }
    setSubmittingAmountDeposit(true)
    try {
      await api.vault.depositAmountToBank({
        monto_pyg: numericMonto,
        bank_account_id: amountDepositBankId,
        numero_boleta: amountDepositBoleta.trim(),
        transportadora: amountDepositTransportadora,
        fecha_deposito: amountDepositFecha,
        observaciones: amountDepositObservaciones.trim() || undefined,
      })
      toast.success(
        "Depósito Bancario Registrado",
        `Se acreditaron ${formatPYG(numericMonto)} en la cuenta bancaria. Boleta #${amountDepositBoleta.trim()}`
      )
      setShowAmountDepositModal(false)
      load()
    } catch (e: any) {
      toast.error("Error al registrar depósito", e?.message || "Verifique los datos del depósito.")
    } finally {
      setSubmittingAmountDeposit(false)
    }
  }

  const [revertingDepositId, setRevertingDepositId] = useState<string | null>(null)

  const handleRevertDeposit = async (txId: string, boleta: string, monto: number) => {
    if (!window.confirm(`¿Desea revertir este depósito bancario (Boleta #${boleta || "S/N"}) de ${formatPYG(monto)}?\n\nLos fondos volverán a ingresar inmediatamente a la Bóveda Central y se restará el monto del saldo bancario.`)) {
      return
    }
    setRevertingDepositId(txId)
    try {
      const res = await api.financial.banks.deleteTransaction(txId)
      toast.success("Depósito revertido", res.mensaje || "Los fondos han vuelto a ingresar a Bóveda con éxito.")
      load()
    } catch (e: any) {
      toast.error("Error al revertir depósito", e?.message || "No se pudo revertir el depósito.")
    } finally {
      setRevertingDepositId(null)
    }
  }

  const handleApprove = async (id: string) => {
    setApprovalActionId(id)
    try {
      const result = await api.vault.depositApprovals.approve(id)
      toast.success(
        result.completo ? "Remesa ejecutada y depositada" : "Primera firma registrada",
        result.completo
          ? "Ambas firmas completas — los fondos se acreditaron en banco"
          : "Falta la segunda firma (Supervisor o Gerente)"
      )
      load()
    } catch (e: any) {
      toast.error("Error", e?.message || "No se pudo aprobar")
    } finally {
      setApprovalActionId(null)
    }
  }

  const handleReject = async (id: string) => {
    const motivo = window.prompt("Motivo del rechazo de la remesa:")
    if (!motivo) return
    setApprovalActionId(id)
    try {
      await api.vault.depositApprovals.reject(id, motivo)
      toast.success("Remesa rechazada", "La transferencia fue cancelada y los fondos permanecen en bóveda")
      load()
    } catch {
      toast.error("Error", "No se pudo rechazar")
    } finally {
      setApprovalActionId(null)
    }
  }

  // Manejadores para Fondo Permanente de Sencillo
  const handleOpenAdjustPetty = () => {
    setAdjustPettyMonto("0")
    setAdjustPettyTipo("aumento")
    setAdjustPettyMotivo("")
    setAdjustPettyAfectarBoveda(true)
    setShowAdjustPettyModal(true)
  }

  const handleConfirmAdjustPetty = async () => {
    const numericMonto = parseFloat(adjustPettyMonto) || 0
    if (numericMonto <= 0) {
      toast.warning("Monto inválido", "El monto de ajuste debe ser mayor a 0.")
      return
    }
    if (!adjustPettyMotivo.trim()) {
      toast.warning("Motivo requerido", "Ingrese una justificación para el movimiento de sencillo.")
      return
    }
    setAdjustPettyLoading(true)
    try {
      await api.vault.pettyFund.adjust({
        monto_ajuste_pyg: numericMonto,
        tipo: adjustPettyTipo,
        afectar_boveda_recaudacion: adjustPettyAfectarBoveda,
        motivo: adjustPettyMotivo.trim(),
      })
      toast.success(
        "Fondo actualizado",
        adjustPettyTipo === "aumento"
          ? `Se ampliaron ₲ ${numericMonto.toLocaleString("es-PY")} al fondo de sencillo.`
          : `Se reintegraron ₲ ${numericMonto.toLocaleString("es-PY")} a la recaudación de bóveda.`
      )
      setShowAdjustPettyModal(false)
      load()
    } catch (e: any) {
      toast.error("Error al ajustar fondo", e?.message || "No se pudo procesar el ajuste.")
    } finally {
      setAdjustPettyLoading(false)
    }
  }

  const handleOpenAuditPetty = () => {
    setAuditPettyContado(pettyFund ? String(pettyFund.saldo_actual_pyg) : "0")
    setAuditPettyAjustar(false)
    setAuditPettyObs("")
    setShowAuditPettyModal(true)
  }

  const handleConfirmAuditPetty = async () => {
    const numericContado = parseFloat(auditPettyContado) || 0
    setAuditPettyLoading(true)
    try {
      const res = await api.vault.pettyFund.audit({
        monto_contado_pyg: numericContado,
        observaciones: auditPettyObs.trim() || undefined,
        ajustar_saldo: auditPettyAjustar,
      })
      toast.success(
        "Arqueo de sencillo registrado",
        `Resultado: ${res.resultado.toUpperCase()} (Diferencia: ₲ ${res.diferencia_pyg.toLocaleString("es-PY")})`
      )
      setShowAuditPettyModal(false)
      load()
    } catch (e: any) {
      toast.error("Error en arqueo", e?.message || "No se pudo registrar el arqueo.")
    } finally {
      setAuditPettyLoading(false)
    }
  }

  // Manejadores para Fondos de Cajeras
  const handleOpenAssignCashier = () => {
    const activeCashiers = tenantUsers.filter(u => (u.rol || "").toLowerCase().includes("cajer") && u.activo)
    if (activeCashiers.length > 0 && !assignUserId) {
      setAssignUserId(activeCashiers[0].id)
    }
    setAssignPyg("500000")
    setAssignBrl("300")
    setAssignDebitar(true)
    setAssignObs("")
    setShowAssignCashierModal(true)
  }

  const handleConfirmAssignCashier = async () => {
    if (!assignUserId) {
      toast.warning("Seleccione cajera", "Debe elegir una colaboradora para asignarle el fondo.")
      return
    }
    const numPyg = parseFloat(assignPyg) || 0
    const numBrl = parseFloat(assignBrl) || 0
    if (numPyg <= 0 && numBrl <= 0) {
      toast.warning("Monto requerido", "Debe asignar al menos un monto en Guaraníes o Reales.")
      return
    }
    setAssignLoading(true)
    try {
      await api.caja.cashierFunds.assign({
        user_id: assignUserId,
        monto_pyg: numPyg,
        monto_brl: numBrl,
        debitar_de_boveda: assignDebitar,
        observaciones: assignObs.trim() || undefined,
      })
      toast.success("Fondo asignado", "El fondo fijo fue registrado bajo custodia de la cajera.")
      setShowAssignCashierModal(false)
      load()
    } catch (e: any) {
      toast.error("Error al asignar fondo", e?.message || "No se pudo registrar la asignación.")
    } finally {
      setAssignLoading(false)
    }
  }

  const handleOpenReturnCashier = (item: CashierFundAssignmentItem) => {
    setShowReturnCashierModal(item)
    setReturnPyg(String(item.monto_pyg || 0))
    setReturnBrl(String(item.monto_brl || 0))
    setReturnDesactivar(true)
    setReturnIngresar(true)
    setReturnObs("")
  }

  const handleConfirmReturnCashier = async () => {
    if (!showReturnCashierModal) return
    const numPyg = parseFloat(returnPyg) || 0
    const numBrl = parseFloat(returnBrl) || 0
    setReturnLoading(true)
    try {
      await api.caja.cashierFunds.return(showReturnCashierModal.id, {
        monto_pyg: numPyg,
        monto_brl: numBrl,
        desactivar_asignacion: returnDesactivar,
        ingresar_a_boveda: returnIngresar,
        observaciones: returnObs.trim() || undefined,
      })
      toast.success("Devolución registrada", "El efectivo fue devuelto y reingresado a Bóveda Central.")
      setShowReturnCashierModal(null)
      load()
    } catch (e: any) {
      toast.error("Error al devolver fondo", e?.message || "No se pudo procesar la devolución.")
    } finally {
      setReturnLoading(false)
    }
  }

  // Manejadores para Canje de Divisas en Bóveda
  const handleOpenExchangeModal = (origen: "BRL" | "USD" | "PYG" = "BRL", destino: "BRL" | "USD" | "PYG" = "PYG") => {
    setExchangeMonedaOrigen(origen)
    setExchangeMonedaDestino(destino)
    let cotiz = 1035
    if (origen === "USD" || destino === "USD") {
      cotiz = 6175
    } else if (origen === "BRL" || destino === "BRL") {
      cotiz = 1035
    }
    setExchangeCotizacion(cotiz)
    setExchangeMontoOrigen(0)
    setExchangeMontoDestino(0)
    setExchangeEntidad("Cambios Chaco")
    setExchangeObs("")
    setShowExchangeModal(true)
  }

  const handleSelectExchangePair = (origen: "BRL" | "USD" | "PYG", destino: "BRL" | "USD" | "PYG") => {
    setExchangeMonedaOrigen(origen)
    setExchangeMonedaDestino(destino)
    let cotiz = 1035
    if (origen === "USD" || destino === "USD") {
      cotiz = 6175
    } else if (origen === "BRL" || destino === "BRL") {
      cotiz = 1035
    }
    setExchangeCotizacion(cotiz)
  }

  useEffect(() => {
    if (exchangeMontoOrigen <= 0 || exchangeCotizacion <= 0) {
      setExchangeMontoDestino(0)
      return
    }
    let res = 0
    if (exchangeMonedaDestino === "PYG") {
      res = Math.round(exchangeMontoOrigen * exchangeCotizacion)
    } else if (exchangeMonedaOrigen === "PYG") {
      res = Number((exchangeMontoOrigen / exchangeCotizacion).toFixed(2))
    } else if (exchangeMonedaOrigen === "USD" && exchangeMonedaDestino === "BRL") {
      res = Number((exchangeMontoOrigen * exchangeCotizacion).toFixed(2))
    } else if (exchangeMonedaOrigen === "BRL" && exchangeMonedaDestino === "USD") {
      res = Number((exchangeMontoOrigen / exchangeCotizacion).toFixed(2))
    } else {
      res = Math.round(exchangeMontoOrigen * exchangeCotizacion)
    }
    setExchangeMontoDestino(res)
  }, [exchangeMonedaOrigen, exchangeMonedaDestino, exchangeMontoOrigen, exchangeCotizacion])

  // Cálculos
  const saldoTotalPYG = banks.filter(b => b.moneda === "PYG").reduce((s, b) => s + Number(b.saldo_actual || 0), 0)
  const saldoBovedaPYG = vault?.saldo_en_boveda_pyg || 0
  const saldoBovedaUSD = vault?.saldo_en_boveda_usd || 0
  const saldoBovedaBRL = vault?.saldo_en_boveda_brl || 0

  const getSaldoDisponibleOrigen = () => {
    if (exchangeMonedaOrigen === "BRL") return saldoBovedaBRL
    if (exchangeMonedaOrigen === "USD") return saldoBovedaUSD
    return saldoBovedaPYG
  }

  const getSaldoDestinoActual = () => {
    if (exchangeMonedaDestino === "BRL") return saldoBovedaBRL
    if (exchangeMonedaDestino === "USD") return saldoBovedaUSD
    return saldoBovedaPYG
  }

  const handleConfirmExchange = async () => {
    const saldoDisp = getSaldoDisponibleOrigen()
    if (exchangeMontoOrigen <= 0) {
      toast.warning("Monto inválido", "El monto de origen a transferir debe ser mayor a 0.")
      return
    }
    if (exchangeMontoOrigen > saldoDisp) {
      toast.warning(
        "Saldo insuficiente",
        `El monto a canjear (${exchangeMonedaOrigen} ${exchangeMontoOrigen.toLocaleString("es-PY")}) supera el saldo disponible en bóveda (${exchangeMonedaOrigen} ${saldoDisp.toLocaleString("es-PY")}).`
      )
      return
    }
    if (exchangeCotizacion <= 0) {
      toast.warning("Cotización inválida", "La cotización pactada debe ser mayor a 0.")
      return
    }

    setExchangeLoading(true)
    try {
      const res = await api.vault.exchange({
        moneda_origen: exchangeMonedaOrigen,
        monto_origen: exchangeMontoOrigen,
        moneda_destino: exchangeMonedaDestino,
        cotizacion: exchangeCotizacion,
        monto_destino: exchangeMontoDestino,
        entidad_motivo: exchangeEntidad.trim() || undefined,
        observaciones: exchangeObs.trim() || undefined,
      })
      toast.success(
        "Canje de divisas procesado con éxito",
        res.message || `Se traspasaron ${exchangeMontoOrigen.toLocaleString("es-PY")} ${exchangeMonedaOrigen} a ${exchangeMontoDestino.toLocaleString("es-PY")} ${exchangeMonedaDestino}.`
      )
      setShowExchangeModal(false)
      load()
      loadKardex(kardexMoneda)
    } catch (e: any) {
      toast.error("Error al procesar canje", e?.message || "No se pudo realizar el canje en bóveda.")
    } finally {
      setExchangeLoading(false)
    }
  }

  const bankName = (id?: string) => {
    const b = banks.find(x => x.id === id)
    if (!b) return "Banco"
    return b.alias ? `[${b.alias}] ${b.banco}` : b.banco
  }

  const apVencido90 = Number(apAging?.aging_buckets?.find(b => b.rango.includes("+90"))?.monto || 0)
  const arVencido90 = Number(arAging?.buckets?.find(b => b.rango.includes("+90"))?.monto || 0)
  const apTotalPendiente = apAging?.aging_buckets?.reduce((s, b) => s + Number(b.monto || 0), 0) || 0

  const topProveedoresVencidos = [...(apAging?.por_supplier || [])]
    .sort((a, b) => Number(b.vencido || 0) - Number(a.vencido || 0))
    .filter(p => Number(p.vencido || 0) > 0)
    .slice(0, 5)

  const topClientesDeuda = [...(arAging?.por_clientes || [])]
    .sort((a, b) => Number(b.saldo_total || 0) - Number(a.saldo_total || 0))
    .slice(0, 5)

  const totalEntradas = movements.filter(m => m.tipo === "entrada" && m.moneda === "PYG").reduce((s, m) => s + m.monto, 0)
  const totalRetiros = movements.filter(m => m.tipo === "retiro" && m.moneda === "PYG").reduce((s, m) => s + m.monto, 0)

  const filteredMovements = movements.filter(m =>
    !searchMovements ||
    (m.usuario || "").toLowerCase().includes(searchMovements.toLowerCase()) ||
    (m.observaciones || "").toLowerCase().includes(searchMovements.toLowerCase()) ||
    (m.fecha || "").includes(searchMovements)
  ).sort((a, b) => new Date(b.fecha || 0).getTime() - new Date(a.fecha || 0).getTime())

  const filteredKardexMovements = (kardexData?.movimientos || []).filter((m) => {
    if (!kardexSearch.trim()) return true
    const q = kardexSearch.toLowerCase()
    return (
      (m.concepto || "").toLowerCase().includes(q) ||
      (m.origen || "").toLowerCase().includes(q) ||
      (m.referencia || "").toLowerCase().includes(q) ||
      (m.usuario || "").toLowerCase().includes(q) ||
      (m.observaciones || "").toLowerCase().includes(q)
    )
  })

  if (loading) {
    return (
      <div className="flex justify-center py-24">
        <Loader2 className="animate-spin text-emerald-600" size={32} />
      </div>
    )
  }

  return (
    <div className="space-y-6 min-w-0 animate-fade-in-up">
      {/* 🌟 LUXURY COMMAND DECK HEADER */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-emerald-950/90 text-white p-7 border border-emerald-500/20 shadow-2xl shadow-emerald-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-emerald-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-1/3 -mb-20 w-60 h-60 bg-indigo-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-emerald-600 to-teal-500 border border-emerald-400/30 text-white flex items-center justify-center shadow-lg shadow-emerald-500/25">
                  <Lock className="w-7 h-7" />
                </div>
                <span className="absolute -bottom-1 -right-1 flex h-4 w-4">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-4 w-4 bg-emerald-500 border-2 border-slate-950"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="text-[10px] font-extrabold tracking-widest text-emerald-400 uppercase bg-emerald-500/10 px-2.5 py-0.5 rounded-md border border-emerald-500/20">
                    FINANZAS & TESORERÍA · CUSTODIA DE CAUDALES & REMESAS
                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-teal-500/20 text-teal-300 border border-teal-500/30">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    Custodia Activa en Bóveda
                  </span>
                </div>
                <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                  Bóveda Central & Tesorería
                </h1>
                <p className="text-xs text-slate-400 font-medium mt-0.5">
                  Custodia de caudales, preparación de remesas blindadas, doble firma de seguridad (Supervisor / Gerencia) y arqueo multimoneda
                </p>
              </div>
            </div>

            {/* Micro pills de estado */}
            <div className="flex items-center gap-2.5 pt-1 text-[11px] text-slate-300 flex-wrap">
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono">
                🏢 Extra Supermercado (Central)
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-emerald-300">
                🇵🇾 {formatPYG(saldoBovedaPYG)}
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-teal-300">
                🇧🇷 R$ {saldoBovedaBRL.toLocaleString("es-PY", { minimumFractionDigits: 2 })}
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-cyan-300">
                🇺🇸 US$ {saldoBovedaUSD.toLocaleString("es-PY", { minimumFractionDigits: 2 })}
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-blue-300">
                🏦 {banks.length} cuentas bancarias
              </span>
            </div>
          </div>

          <div className="flex items-center gap-3 self-start lg:self-auto flex-wrap">
            <button
              onClick={() => { setRefreshing(true); load(); }}
              disabled={refreshing}
              className="p-2.5 rounded-xl bg-slate-800/80 hover:bg-slate-750 text-slate-300 hover:text-white border border-slate-700/80 backdrop-blur-md transition shadow-sm"
              title="Actualizar datos en vivo"
            >
              <RefreshCw className={`w-4 h-4 ${refreshing ? "animate-spin text-emerald-400" : ""}`} />
            </button>
            <button
              onClick={handleExportMovimientos}
              disabled={exportingPdf}
              className="px-4 py-2.5 rounded-xl bg-slate-800/80 hover:bg-slate-750 text-slate-300 hover:text-white border border-slate-700/80 text-xs font-bold transition flex items-center gap-2 shadow-sm"
            >
              {exportingPdf ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileText className="w-4 h-4 text-emerald-400" />}
              <span>Libro PDF</span>
            </button>
            <button
              onClick={() => handleOpenExchangeModal("BRL", "PYG")}
              className="px-4 py-2.5 rounded-xl bg-gradient-to-r from-teal-600 to-emerald-600 hover:from-teal-500 hover:to-emerald-500 text-white text-xs font-bold transition flex items-center gap-2 shadow-md shadow-emerald-950/20"
              title="Transferir o canjear divisas entre saldos de bóveda con cotización pactada"
            >
              <ArrowLeftRight className="w-4 h-4 text-emerald-200" />
              <span>Canje de Divisas</span>
            </button>
          </div>
        </div>

        {/* 📊 BARRA DE KPIS EJECUTIVOS MULTIMONEDA */}
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3.5 mt-6 pt-6 border-t border-slate-800/80">
          {/* 1. Custodia PYG */}
          <div className="space-y-1 bg-slate-900/70 p-3.5 rounded-2xl border border-emerald-500/30 shadow-sm relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-extrabold text-emerald-400 uppercase tracking-wider">Custodia PYG (Gs.)</span>
              <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 font-mono">PYG</span>
            </div>
            <p className="text-xl lg:text-2xl font-black font-mono tracking-tight text-emerald-400 mt-1">
              {formatPYG(saldoBovedaPYG)}
            </p>
            <p className="text-[10px] text-slate-400 truncate">Venta & recaudación local</p>
          </div>

          {/* 2. Custodia BRL (Reales) */}
          <div className="space-y-1 bg-slate-900/70 p-3.5 rounded-2xl border border-teal-500/30 shadow-sm relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-extrabold text-teal-400 uppercase tracking-wider">Custodia Reales (R$)</span>
              <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-teal-500/20 text-teal-300 border border-teal-500/30 font-mono">BRL</span>
            </div>
            <p className="text-xl lg:text-2xl font-black font-mono tracking-tight text-teal-300 mt-1">
              R$ {saldoBovedaBRL.toLocaleString("es-PY", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            </p>
            <p className="text-[10px] text-slate-400 truncate">Divisas cobradas en gaveta</p>
          </div>

          {/* 3. Custodia USD (Dólares) */}
          <div className="space-y-1 bg-slate-900/70 p-3.5 rounded-2xl border border-cyan-500/30 shadow-sm relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-extrabold text-cyan-400 uppercase tracking-wider">Custodia Dólares (US$)</span>
              <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-cyan-500/20 text-cyan-300 border border-cyan-500/30 font-mono">USD</span>
            </div>
            <p className="text-xl lg:text-2xl font-black font-mono tracking-tight text-cyan-300 mt-1">
              US$ {saldoBovedaUSD.toLocaleString("es-PY", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            </p>
            <p className="text-[10px] text-slate-400 truncate">Divisa extranjera en gaveta</p>
          </div>

          {/* 4. Bancos */}
          <div className="space-y-1 bg-slate-900/70 p-3.5 rounded-2xl border border-blue-500/30 shadow-sm relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-extrabold text-blue-400 uppercase tracking-wider">Saldos Bancarios</span>
              <Landmark className="w-3.5 h-3.5 text-blue-400" />
            </div>
            <p className="text-xl lg:text-2xl font-black font-mono tracking-tight text-blue-300 mt-1">
              {formatPYG(saldoTotalPYG)}
            </p>
            <p className="text-[10px] text-slate-400 truncate">{banks.length} cuentas conciliadas</p>
          </div>

          {/* 5. Entregas en Tránsito */}
          <div className="space-y-1 bg-slate-900/70 p-3.5 rounded-2xl border border-amber-500/30 shadow-sm relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-extrabold text-amber-400 uppercase tracking-wider">En Tránsito</span>
              <ShieldAlert className="w-3.5 h-3.5 text-amber-400" />
            </div>
            <p className="text-xl lg:text-2xl font-black font-mono tracking-tight text-amber-400 mt-1">
              {vault?.entregas_pendientes || 0}
            </p>
            <p className="text-[10px] text-slate-400 truncate">Cierres POS pendientes</p>
          </div>

          {/* 6. Remesas Doble Firma */}
          <div className="space-y-1 bg-slate-900/70 p-3.5 rounded-2xl border border-purple-500/30 shadow-sm relative overflow-hidden">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-extrabold text-purple-400 uppercase tracking-wider">Doble Firma</span>
              <KeyRound className="w-3.5 h-3.5 text-purple-400" />
            </div>
            <p className="text-xl lg:text-2xl font-black font-mono tracking-tight text-purple-300 mt-1">
              {depositApprovals.length}
            </p>
            <p className="text-[10px] text-slate-400 truncate">Supervisor + Gerencia</p>
          </div>
        </div>
      </div>

      {/* Alerta de Remesas con Doble Firma */}
      {depositApprovals.length > 0 && (
        <div className="p-4 border border-purple-500/30 bg-purple-500/10 rounded-3xl space-y-3 shadow-sm">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h3 className="text-xs font-black text-slate-900 dark:text-white flex items-center gap-2">
              <KeyRound className="w-4 h-4 text-purple-400" />
              Remesas de Bóveda a Banco Pendientes de Doble Autorización
            </h3>
            <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black bg-purple-500/20 text-purple-300 border border-purple-500/30">{depositApprovals.length} solicitud(es) activa(s)</span>
          </div>
          <p className="text-xs text-slate-400">
            Las remesas que superan el límite de seguridad requieren la firma de dos usuarios distintos (Supervisor de Bóveda y Gerente de Finanzas).
          </p>

          <div className="space-y-2 pt-1">
            {depositApprovals.map(appr => (
              <div
                key={appr.id}
                className="p-3.5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 flex items-center justify-between flex-wrap gap-3"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-black text-sm text-purple-400">
                      {formatPYG(appr.monto_total_pyg)}
                    </span>
                    <span className="text-xs text-slate-400">· {appr.entry_ids?.length || 1} entrega(s)</span>
                  </div>
                  <div className="flex items-center gap-3 mt-1 text-[11px] text-slate-400">
                    <span className="flex items-center gap-1">
                      {appr.aprobado_supervisor_id ? <CheckCircle className="w-3 h-3 text-emerald-400" /> : <Clock className="w-3 h-3 text-amber-400" />}
                      Supervisor: {appr.aprobado_supervisor_id ? "Aprobado" : "Pendiente"}
                    </span>
                    <span className="flex items-center gap-1">
                      {appr.aprobado_gerente_id ? <CheckCircle className="w-3 h-3 text-emerald-400" /> : <Clock className="w-3 h-3 text-amber-400" />}
                      Gerente: {appr.aprobado_gerente_id ? "Aprobado" : "Pendiente"}
                    </span>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    onClick={() => handleApprove(appr.id)}
                    disabled={approvalActionId === appr.id}
                    className="px-3.5 py-1.5 bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white text-xs flex items-center gap-1.5 rounded-xl font-bold transition shadow-sm"
                  >
                    {approvalActionId === appr.id ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                    <span>Firmar</span>
                  </button>
                  <button
                    onClick={() => handleReject(appr.id)}
                    disabled={approvalActionId === appr.id}
                    className="px-3.5 py-1.5 bg-slate-100 dark:bg-slate-800 text-rose-500 border border-slate-200 dark:border-slate-700 text-xs rounded-xl hover:bg-rose-500/10 font-bold transition"
                  >
                    Rechazar
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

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
              Snapshot histórico al {formatDate(fechaHasta)}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800">
              <CheckCircle className="w-3.5 h-3.5" />
              En vivo (al día de hoy)
            </span>
          )}
        </div>
      </div>

      {/* 🧭 NAVEGACIÓN GLASSMORPHISM POR PESTAÑAS */}
      <div className="bg-slate-100 dark:bg-slate-800/80 backdrop-blur-md p-1.5 rounded-2xl border border-slate-200 dark:border-slate-700/80 flex flex-wrap gap-1.5 shadow-sm">
        {[
          { key: "custodia", label: "Custodia Física & Bóveda", icon: Lock, count: vaultEntries.length },
          { key: "remesas", label: "Sobres de Supervisión", icon: PackageCheck, count: remittances.filter(r => r.estado === "en_transito").length },
          { key: "bancos", label: "Cuentas Bancarias & Depósitos", icon: Landmark, count: banks.length },
          { key: "calce", label: "Auditoría de Calce (AP vs AR)", icon: Activity },
          { key: "movimientos", label: "Libro Diario de Bóveda", icon: History },
          { key: "reportes", label: "📊 Centro de Reportes", icon: FileSpreadsheet },
        ].map((t) => {
          const Icon = t.icon
          const active = activeTab === t.key
          return (
            <button
              key={t.key}
              onClick={() => setActiveTab(t.key as ActiveVaultTab)}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold whitespace-nowrap transition-all ${
                active
                  ? "bg-white dark:bg-slate-900 text-emerald-600 dark:text-emerald-400 shadow-sm ring-1 ring-slate-200 dark:ring-slate-700 font-extrabold"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-white/50 dark:hover:bg-slate-800"
              }`}
            >
              <Icon className="w-4 h-4" />
              <span>{t.label}</span>
              {t.count !== undefined && t.count > 0 && (
                <span className={`px-1.5 py-0.5 rounded-full text-[10px] font-extrabold ${
                  active ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300" : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300"
                }`}>
                  {t.count}
                </span>
              )}
            </button>
          )
        })}
      </div>

      {/* TAB 1: CUSTODIA FÍSICA & REMESAS */}
      {activeTab === "custodia" && (
        <div className="space-y-5">
          {/* 🌟 CARD DESTACADA: FONDO PERMANENTE DE SENCILLO EN BÓVEDA CENTRAL */}
          <div className="card p-5 bg-gradient-to-br from-amber-500/10 via-amber-500/5 to-slate-900/60 border border-amber-500/30 rounded-3xl shadow-sm space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-amber-500/20 pb-3">
              <div className="flex items-center gap-3">
                <div className="p-3 bg-amber-500/20 text-amber-500 rounded-2xl border border-amber-500/30">
                  <Coins className="w-6 h-6" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="font-black text-base text-gray-900 dark:text-white">
                      Fondo Permanente de Sencillo en Bóveda Central
                    </h3>
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-black bg-amber-500/20 text-amber-400 border border-amber-500/30">
                      Separado de Recaudación
                    </span>
                  </div>
                  <p className="text-xs text-gray-500 dark:text-gray-400">
                    Reserva fija exclusiva para cambio y provisión de sencillo a cajeras. Aumentos o disminuciones impactan en la bóveda corriente.
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                <button
                  type="button"
                  onClick={() => setShowPettyAuditsModal(true)}
                  className="btn-outline !text-amber-500 border-amber-500/30 hover:bg-amber-500/10 text-xs flex items-center gap-1.5 font-bold"
                  title="Ver actas anteriores de arqueo de sencillo"
                >
                  <History className="w-3.5 h-3.5" />
                  <span>Historial ({pettyFundAudits.length})</span>
                </button>
                <button
                  type="button"
                  onClick={handleOpenAdjustPetty}
                  className="btn-outline !text-amber-600 dark:!text-amber-400 border-amber-400/40 hover:bg-amber-50 dark:hover:bg-amber-950/40 text-xs flex items-center gap-1.5 font-bold"
                  title="Aumentar o disminuir el fondo trasladando efectivo desde/hacia la recaudación"
                >
                  <ArrowLeftRight className="w-3.5 h-3.5" />
                  <span>Ajustar Monto</span>
                </button>
                <button
                  type="button"
                  onClick={handleOpenAuditPetty}
                  className="btn-primary !bg-amber-600 hover:!bg-amber-500 text-xs flex items-center gap-1.5 font-black shadow-md"
                  title="Auditoría física de monedas y billetes chicos custodiados en la gaveta de sencillo"
                >
                  <ShieldCheck className="w-3.5 h-3.5" />
                  <span>Arqueo de Sencillo</span>
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
              <div className="p-3.5 rounded-2xl bg-white dark:bg-slate-900 border border-amber-500/20">
                <span className="text-[10px] font-black text-amber-500 uppercase tracking-wider block">Saldo Disponible en Gaveta</span>
                <p className="text-2xl font-black font-mono text-amber-500 mt-1">
                  {formatPYG(pettyFund?.saldo_actual_pyg ?? 3800000)}
                </p>
                <span className="text-[11px] text-gray-400">Efectivo para cambio disponible</span>
              </div>
              <div className="p-3.5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
                <span className="text-[10px] font-black text-gray-400 uppercase tracking-wider block">Monto Objetivo Asignado</span>
                <p className="text-2xl font-black font-mono text-gray-800 dark:text-gray-200 mt-1">
                  {formatPYG(pettyFund?.monto_objetivo_pyg ?? 3800000)}
                </p>
                <span className="text-[11px] text-gray-400">Límite permanente configurado</span>
              </div>
              <div className="p-3.5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
                <span className="text-[10px] font-black text-gray-400 uppercase tracking-wider block">Último Arqueo Físico</span>
                <p className="text-sm font-bold text-gray-700 dark:text-gray-300 mt-1">
                  {pettyFundAudits[0] ? formatDateTime(pettyFundAudits[0].fecha) : "Sin arqueos previos"}
                </p>
                <span className="text-[11px] text-gray-400">
                  {pettyFundAudits[0] ? `Resultado: ${pettyFundAudits[0].resultado.toUpperCase()}` : "Auditoría periódica del administrador"}
                </span>
              </div>
            </div>
          </div>

          {/* 💼 SECCIÓN: FONDOS FIJOS ASIGNADOS A CAJERAS */}
          <div className="card p-5 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-gray-100 dark:border-gray-700 pb-3">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="font-bold text-base text-gray-900 dark:text-white flex items-center gap-2">
                    <Wallet className="w-5 h-5 text-indigo-600" />
                    Fondos Iniciales de Gaveta Asignados a Cajeras
                  </h3>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-extrabold bg-indigo-500/20 text-indigo-400 border border-indigo-500/30">
                    {cashierFunds.filter(c => c.estado === "activo").length} Activas
                  </span>
                </div>
                <p className="text-xs text-gray-400">
                  Responsabilidad personal de cada cajera (500.000 y R$ 300). La entrega inicial debita de Bóveda Central y la devolución reingresa.
                </p>
              </div>

              <button
                type="button"
                onClick={handleOpenAssignCashier}
                className="btn-primary !bg-indigo-600 hover:!bg-indigo-500 text-xs flex items-center gap-1.5 font-bold shadow-md self-start sm:self-auto"
                title="Registrar una nueva cajera o asignarle fondo fijo debitando de Bóveda"
              >
                <Plus className="w-4 h-4" />
                <span>Asignar Fondo a Cajera</span>
              </button>
            </div>

            {cashierFunds.length === 0 ? (
              <div className="text-center py-6 text-gray-400 text-xs">
                No hay fondos asignados registrados.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-gray-50 dark:bg-slate-800/80 text-gray-500 dark:text-gray-400 font-bold uppercase tracking-wider">
                    <tr>
                      <th className="p-3">Cajera / Colaboradora</th>
                      <th className="p-3 text-right">Fondo PYG</th>
                      <th className="p-3 text-right">Fondo R$ (BRL)</th>
                      <th className="p-3">Estado</th>
                      <th className="p-3">Fecha Entrega</th>
                      <th className="p-3">Observaciones</th>
                      <th className="p-3 text-center">Acciones</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                    {cashierFunds.map((cf) => (
                      <tr key={cf.id} className="hover:bg-gray-50/50 dark:hover:bg-slate-800/40 transition">
                        <td className="p-3 font-bold text-gray-900 dark:text-white">
                          {cf.cajero_nombre}
                        </td>
                        <td className="p-3 text-right font-mono font-bold text-gray-800 dark:text-gray-200">
                          {formatPYG(cf.monto_pyg)}
                        </td>
                        <td className="p-3 text-right font-mono font-bold text-teal-500">
                          {formatBRL(cf.monto_brl)}
                        </td>
                        <td className="p-3">
                          <span className={`px-2 py-0.5 rounded-full text-[10px] font-black ${
                            cf.estado === "activo"
                              ? "bg-emerald-500/20 text-emerald-400 border border-emerald-500/30"
                              : "bg-gray-500/20 text-gray-400 border border-gray-500/30"
                          }`}>
                            {cf.estado === "activo" ? "En Custodia" : "Inactivo / Devuelto"}
                          </span>
                        </td>
                        <td className="p-3 font-mono text-gray-500 text-[11px]">
                          {formatDateTime(cf.fecha_asignacion)}
                        </td>
                        <td className="p-3 text-gray-400 truncate max-w-[200px]">
                          {cf.observaciones || "—"}
                        </td>
                        <td className="p-3 text-center">
                          {cf.estado === "activo" && (
                            <button
                              type="button"
                              onClick={() => handleOpenReturnCashier(cf)}
                              className="px-2.5 py-1 text-[11px] rounded-lg border border-rose-300 dark:border-rose-900/50 text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/30 font-bold transition"
                              title="Registrar devolución de efectivo a Bóveda Central"
                            >
                              Devolver Fondo
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card p-5 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-gray-100 dark:border-gray-700 pb-3">
              <div>
                <h3 className="font-bold text-base text-gray-900 dark:text-white flex items-center gap-2">
                  <Banknote className="w-5 h-5 text-emerald-600" />
                  Efectivo en Bóveda Listo para Remesa Bancaria
                </h3>
                <p className="text-xs text-gray-400">
                  Registre depósitos a cuentas bancarias por monto libre o seleccionando entregas específicas de caja.
                </p>
              </div>

              <div className="flex items-center gap-2.5 flex-wrap">
                {selectedEntries.length > 0 && (
                  <button
                    onClick={handleOpenDepositModal}
                    className="btn-outline !text-indigo-600 dark:!text-indigo-400 border-indigo-200 dark:border-indigo-800 hover:bg-indigo-50 dark:hover:bg-indigo-950/40 text-xs flex items-center gap-1.5"
                    title="Depositar los sobres seleccionados exactamente"
                  >
                    <CheckCircle className="w-3.5 h-3.5" />
                    <span>Remesar {selectedEntries.length} seleccionada(s)</span>
                  </button>
                )}

                <button
                  onClick={() => handleOpenExchangeModal("BRL", "PYG")}
                  className="btn-outline !text-teal-600 dark:!text-teal-400 border-teal-200 dark:border-teal-800 hover:bg-teal-50 dark:hover:bg-teal-950/40 text-xs flex items-center gap-1.5 font-bold"
                  title="Transferir o canjear divisas (R$ / USD a Gs.) en bóveda"
                >
                  <ArrowLeftRight className="w-3.5 h-3.5 text-teal-500" />
                  <span>Canje de Divisas</span>
                </button>

                <button
                  onClick={handleOpenAmountDepositModal}
                  disabled={saldoBovedaPYG <= 0}
                  className="btn-primary !bg-emerald-600 hover:!bg-emerald-500 disabled:opacity-50 text-xs flex items-center gap-1.5 shadow-md"
                  title="Ingresar un monto determinado a depositar en banco sin depender del punteo de sobres"
                >
                  <Landmark className="w-3.5 h-3.5" />
                  <span>Nuevo Depósito a Banco (Monto Libre)</span>
                </button>
              </div>
            </div>

            {vaultEntries.length === 0 ? (
              <div className="text-center py-10 text-gray-400 space-y-2">
                <ShieldCheck className="w-10 h-10 mx-auto text-emerald-500 opacity-50" />
                <p className="font-semibold text-gray-700 dark:text-gray-300">No hay efectivo pendiente de remesa</p>
                <p className="text-xs text-gray-400">Todo el efectivo recibido de cajas ya fue depositado o está en proceso de remesa.</p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-gray-50 dark:bg-slate-800/80 text-gray-500 dark:text-gray-400 font-bold uppercase tracking-wider">
                    <tr>
                      <th className="p-3">
                        <input
                          type="checkbox"
                          checked={selectedEntries.length === vaultEntries.length}
                          onChange={() =>
                            setSelectedEntries(
                              selectedEntries.length === vaultEntries.length
                                ? []
                                : vaultEntries.map((e: VaultEntry) => e.id)
                            )
                          }
                          className="rounded text-indigo-600"
                        />
                      </th>
                      <th className="p-3">Fecha Recepción</th>
                      <th className="p-3">Origen</th>
                      <th className="p-3">Estado</th>
                      <th className="p-3 text-right">Monto (PYG)</th>
                      <th className="p-3 text-right">Divisas (R$ / US$)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                    {vaultEntries.map((e: VaultEntry) => (
                      <tr key={e.id} className="hover:bg-gray-50/50 dark:hover:bg-slate-800/40 transition">
                        <td className="p-3">
                          <input
                            type="checkbox"
                            checked={selectedEntries.includes(e.id)}
                            onChange={() => toggleEntry(e.id)}
                            className="rounded text-indigo-600"
                          />
                        </td>
                        <td className="p-3 font-mono text-gray-500">{formatDateTime(e.created_at)}</td>
                        <td className="p-3 font-bold text-gray-900 dark:text-white capitalize">{e.origen || "Recaudación de Caja"}</td>
                        <td className="p-3">
                          <span className="badge-info text-[10px]">{e.estado || "En Bóveda"}</span>
                        </td>
                        <td className="p-3 text-right font-mono font-bold text-emerald-600 dark:text-emerald-400 text-sm">
                          {formatPYG(e.monto_pyg)}
                        </td>
                        <td className="p-3 text-right font-mono text-xs">
                          {Number(e.monto_brl || 0) > 0 || Number(e.monto_usd || 0) > 0 ? (
                            <div className="flex items-center justify-end gap-1.5 flex-wrap">
                              {Number(e.monto_brl || 0) > 0 && (
                                <span className="px-1.5 py-0.5 rounded bg-teal-50 dark:bg-teal-950/50 text-teal-700 dark:text-teal-300 font-bold border border-teal-200 dark:border-teal-800 text-[11px]">
                                  R$ {Number(e.monto_brl).toLocaleString("es-PY", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                                </span>
                              )}
                              {Number(e.monto_usd || 0) > 0 && (
                                <span className="px-1.5 py-0.5 rounded bg-cyan-50 dark:bg-cyan-950/50 text-cyan-700 dark:text-cyan-300 font-bold border border-cyan-200 dark:border-cyan-800 text-[11px]">
                                  US$ {Number(e.monto_usd).toLocaleString("es-PY", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                                </span>
                              )}
                            </div>
                          ) : (
                            <span className="text-gray-400">—</span>
                          )}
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

      {/* TAB REMESAS: SOBRES ENVIADOS POR SUPERVISORES DE PISO */}
      {activeTab === "remesas" && (
        <div className="card p-5 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-gray-100 dark:border-gray-700 pb-3">
            <div>
              <h3 className="font-bold text-base text-gray-900 dark:text-white flex items-center gap-2">
                <PackageCheck className="w-5 h-5 text-indigo-600" />
                Lotes de Sobres Recibidos de Supervisores
              </h3>
              <p className="text-xs text-gray-400">
                Lotes de sobres de cierre de turno y sangrías (drop cash) entregados por supervisión para custodia en bóveda.
              </p>
            </div>
            <span className="text-xs font-bold text-slate-500 bg-slate-100 dark:bg-slate-800 px-3 py-1 rounded-xl">
              {remittances.length} remesa(s) registrada(s)
            </span>
          </div>

          {remittances.length === 0 ? (
            <div className="text-center py-12 text-gray-400 space-y-2">
              <Inbox className="w-10 h-10 mx-auto text-indigo-400 opacity-50" />
              <p className="font-semibold text-gray-700 dark:text-gray-300">No hay remesas de sobres enviadas aún</p>
              <p className="text-xs text-gray-400">Cuando un supervisor consolide los sobres de caja en su PWA, aparecerán aquí para su recepción formal.</p>
            </div>
          ) : (
            <div className="space-y-3">
              {remittances.map((r) => {
                const isPending = r.estado === "en_transito"
                return (
                  <div
                    key={r.id}
                    className={`p-4 rounded-2xl border transition-all ${
                      isPending
                        ? "bg-amber-50/40 dark:bg-amber-950/20 border-amber-200 dark:border-amber-800/60 shadow-sm"
                        : "bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800"
                    }`}
                  >
                    <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
                      <div className="space-y-1">
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-black text-sm text-slate-900 dark:text-white">
                            {r.numero}
                          </span>
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                              isPending
                                ? "bg-amber-100 text-amber-800 dark:bg-amber-900/60 dark:text-amber-300 animate-pulse"
                                : "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                            }`}
                          >
                            {isPending ? "⏳ En Tránsito (Por Recibir)" : "✓ En Bóveda Central"}
                          </span>
                        </div>
                        <div className="text-xs text-slate-500 dark:text-slate-400 flex flex-wrap items-center gap-2">
                          <span>Supervisor/a: <strong className="text-slate-700 dark:text-slate-200">{r.supervisor_nombre || "Supervisor"}</strong></span>
                          <span>·</span>
                          <span>Envío: {formatDateTime(r.fecha_envio || r.created_at)}</span>
                          {r.tesorero_nombre && (
                            <>
                              <span>·</span>
                              <span>Recibió: <strong className="text-slate-700 dark:text-slate-200">{r.tesorero_nombre}</strong> ({formatDateTime(r.fecha_recepcion)})</span>
                            </>
                          )}
                        </div>
                        {r.observaciones && (
                          <div className="text-[11px] text-slate-600 dark:text-slate-300 italic pt-0.5">
                            "{r.observaciones}"
                          </div>
                        )}
                      </div>

                      <div className="flex items-center justify-between md:justify-end gap-3 pt-2 md:pt-0 border-t md:border-t-0 border-slate-200/60 dark:border-slate-800">
                        <div className="text-left md:text-right">
                          <span className="text-[10px] font-bold uppercase text-slate-400 block">
                            {r.total_sobres} sobre(s)
                          </span>
                          <span className="text-base font-black font-mono text-emerald-600 dark:text-emerald-400">
                            {formatPYG(r.total_pyg)}
                          </span>
                          {(r.total_usd > 0 || r.total_brl > 0) && (
                            <div className="text-[10px] font-mono text-slate-500">
                              {r.total_usd > 0 ? `US$ ${r.total_usd.toFixed(2)} ` : ""}
                              {r.total_brl > 0 ? `· R$ ${r.total_brl.toFixed(2)}` : ""}
                            </div>
                          )}
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          {isPending ? (
                            <button
                              type="button"
                              onClick={() => handleOpenPunteoModal(r.id)}
                              disabled={loadingRemittanceDetail}
                              className="btn-primary !bg-emerald-600 hover:!bg-emerald-500 text-xs flex items-center gap-1.5 shadow-sm"
                            >
                              <PackageCheck className="w-3.5 h-3.5" />
                              <span>Puntear y Recibir en Bóveda</span>
                            </button>
                          ) : (
                            <button
                              type="button"
                              onClick={() => handleOpenPunteoModal(r.id)}
                              disabled={loadingRemittanceDetail}
                              className="btn-outline !text-emerald-700 dark:!text-emerald-400 !border-emerald-300 dark:!border-emerald-800 text-xs flex items-center gap-1.5"
                            >
                              <CheckCircle className="w-3.5 h-3.5" />
                              <span>Ver Punteo y Detalle</span>
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => handleDownloadRemitoPdf(r.id, r.numero)}
                            title="Descargar Remito Oficial PDF"
                            className="btn-outline !text-blue-600 dark:!text-blue-400 !border-blue-300 dark:!border-blue-800 text-xs flex items-center gap-1"
                          >
                            <FileText className="w-3.5 h-3.5" />
                            <span>Remito PDF</span>
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: CUENTAS BANCARIAS & DEPÓSITOS */}
      {activeTab === "bancos" && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {banks.map(b => (
              <div key={b.id} className="card p-5 border hover:border-indigo-300 dark:hover:border-indigo-700 transition">
                <div className="flex items-center justify-between mb-3">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    {b.alias && (
                      <span className="text-xs font-black text-indigo-600 dark:text-indigo-400 bg-indigo-50 dark:bg-indigo-950/60 px-2 py-0.5 rounded-md border border-indigo-200 dark:border-indigo-800">
                        {b.alias}
                      </span>
                    )}
                    <span className="text-xs font-bold text-slate-700 dark:text-slate-300">
                      {b.banco}
                    </span>
                  </div>
                  <span className="text-[10px] font-mono text-gray-400">{b.moneda}</span>
                </div>
                <p className="text-xl font-extrabold text-gray-900 dark:text-white font-mono">
                  {formatPYG(Number(b.saldo_actual || 0))}
                </p>
                <div className="mt-3 pt-3 border-t border-gray-100 dark:border-gray-700/60 text-xs text-gray-400 space-y-1">
                  <div className="flex justify-between">
                    <span>N° de Cuenta:</span>
                    <span className="font-mono text-gray-700 dark:text-gray-300">{b.numero_cuenta || "—"}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Tipo:</span>
                    <span className="capitalize text-gray-700 dark:text-gray-300">{b.tipo || "Corriente"}</span>
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className="card p-5 space-y-4">
            <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
              <History className="w-4 h-4 text-indigo-600" />
              Historial de Depósitos de Bóveda a Bancos
            </h3>

            {deposits.length === 0 ? (
              <p className="text-xs text-gray-400 text-center py-6">No hay registros de depósitos.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-gray-50 dark:bg-slate-800/80 text-gray-500 font-bold uppercase">
                    <tr>
                      <th className="p-3">Banco Destino</th>
                      <th className="p-3">Concepto</th>
                      <th className="p-3">Fecha</th>
                      <th className="p-3 text-right">Monto</th>
                      <th className="p-3 text-center">Conciliado</th>
                      <th className="p-3 text-center">Acciones</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                    {deposits.map(tx => (
                      <tr key={tx.id} className="hover:bg-gray-50/50 dark:hover:bg-slate-800/40 transition">
                        <td className="p-3 font-bold text-gray-900 dark:text-white">{bankName(tx.bank_account_id)}</td>
                        <td className="p-3 text-gray-600 dark:text-gray-300">{tx.descripcion || "Depósito de recaudación"}</td>
                        <td className="p-3 font-mono text-gray-500">{formatDate(tx.fecha)}</td>
                        <td className="p-3 text-right font-mono font-bold text-emerald-600 dark:text-emerald-400 text-sm">
                          +{formatPYG(tx.monto)} {tx.moneda !== "PYG" ? tx.moneda : ""}
                        </td>
                        <td className="p-3 text-center">
                          <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                            tx.conciliado
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                              : "bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-400"
                          }`}>
                            {tx.conciliado ? "✓ Conciliado" : "Pendiente"}
                          </span>
                        </td>
                        <td className="p-3 text-center">
                          {!tx.conciliado && (
                            <button
                              onClick={() => handleRevertDeposit(tx.id, tx.referencia || "", Number(tx.monto))}
                              disabled={revertingDepositId === tx.id}
                              className="inline-flex items-center gap-1 px-2.5 py-1 text-[11px] font-semibold text-rose-600 dark:text-rose-400 hover:text-rose-700 hover:bg-rose-50 dark:hover:bg-rose-950/40 rounded border border-rose-200 dark:border-rose-900/50 transition disabled:opacity-50"
                              title="Revertir depósito y reintegrar fondos a Bóveda"
                            >
                              {revertingDepositId === tx.id ? (
                                <Loader2 className="w-3 h-3 animate-spin" />
                              ) : (
                                <RotateCcw className="w-3 h-3" />
                              )}
                              Revertir
                            </button>
                          )}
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

      {/* TAB 3: CALCE DE LIQUIDEZ (AP VS AR) */}
      {activeTab === "calce" && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Pasivos Comerciales a Proveedores */}
            <div className={`card p-6 border ${apVencido90 > arVencido90 * 2 ? "border-red-500/30 bg-red-950/10" : ""}`}>
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-sm font-bold text-gray-900 dark:text-white flex items-center gap-2">
                  <TrendingDown className="w-4 h-4 text-red-500" />
                  Deuda Vencida a Proveedores (+90 días)
                </h3>
                {apVencido90 > arVencido90 * 2 && (
                  <span className="flex items-center gap-1 text-[10px] font-bold text-red-500 bg-red-500/10 px-2 py-0.5 rounded-full">
                    <AlertTriangle className="w-3 h-3" /> Atención Prioritaria
                  </span>
                )}
              </div>
              <p className="text-3xl font-extrabold text-red-500 font-mono mb-1">{formatPYG(apVencido90)}</p>
              <p className="text-xs text-gray-400 mb-4">de {formatPYG(apTotalPendiente)} total adeudado a proveedores</p>

              {topProveedoresVencidos.length > 0 ? (
                <div className="space-y-2">
                  <p className="text-[10px] font-black uppercase tracking-widest text-gray-400">Proveedores Principales:</p>
                  {topProveedoresVencidos.map(p => (
                    <div key={p.supplier_id} className="flex items-center justify-between text-xs p-2 rounded-lg bg-gray-50 dark:bg-slate-800">
                      <span className="text-gray-700 dark:text-gray-300 font-medium truncate">{p.razon_social}</span>
                      <span className="font-mono font-bold text-red-500 shrink-0 ml-2">{formatPYG(Number(p.vencido))}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-gray-400">Sin facturas vencidas a proveedores.</p>
              )}
            </div>

            {/* Cuentas por Cobrar a Clientes */}
            <div className="card p-6">
              <h3 className="text-sm font-bold text-gray-900 dark:text-white flex items-center gap-2 mb-4">
                <TrendingUp className="w-4 h-4 text-amber-500" />
                Cartera Vencida a Cobrar (+90 días)
              </h3>
              <p className="text-3xl font-extrabold text-amber-500 font-mono mb-1">{formatPYG(arVencido90)}</p>
              <p className="text-xs text-gray-400 mb-4">
                de {formatPYG(arAging?.buckets?.reduce((s, b) => s + b.monto, 0) || 0)} total a cobrar
              </p>

              {topClientesDeuda.length > 0 ? (
                <div className="space-y-2">
                  <p className="text-[10px] font-black uppercase tracking-widest text-gray-400">Clientes con Mayor Saldo:</p>
                  {topClientesDeuda.map(c => (
                    <div key={c.customer_id} className="flex items-center justify-between text-xs p-2 rounded-lg bg-gray-50 dark:bg-slate-800">
                      <span className="text-gray-700 dark:text-gray-300 font-medium truncate">{c.customer_name}</span>
                      <span className="font-mono font-bold text-amber-500 shrink-0 ml-2">{formatPYG(c.saldo_total)}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-gray-400">Sin clientes en mora prolongada.</p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* TAB 4: LIBRO DIARIO DE BÓVEDA & KARDEX INDIVIDUAL POR BÓVEDA */}
      {activeTab === "movimientos" && (
        <div className="card p-5 space-y-5 border border-slate-200 dark:border-slate-800 bg-white/90 dark:bg-slate-900/90 shadow-sm animate-fade-in">
          {/* Header & Sub-tabs */}
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-gray-100 dark:border-gray-800 pb-4">
            <div>
              <h3 className="font-bold text-base text-gray-900 dark:text-white flex items-center gap-2">
                <History className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
                Kardex Individual & Movimientos por Bóveda
              </h3>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                Selecciona una denominación para auditar ingresos, egresos y el saldo progresivo de cada valor físico
              </p>
            </div>

            {/* Sub-pestañas individuales de bóveda */}
            <div className="flex items-center gap-1.5 p-1 bg-slate-100 dark:bg-slate-800/80 rounded-xl border border-slate-200 dark:border-slate-700/60 overflow-x-auto">
              {[
                { key: "PYG" as VaultCurrency, label: "🪙 Bóveda PYG (Gs.)" },
                { key: "BRL" as VaultCurrency, label: "💵 Bóveda BRL (R$)" },
                { key: "USD" as VaultCurrency, label: "💵 Bóveda USD (US$)" },
                { key: "CHEQUE" as VaultCurrency, label: "📋 Cartera Cheques" },
              ].map((sub) => {
                const isSelected = kardexMoneda === sub.key
                return (
                  <button
                    key={sub.key}
                    type="button"
                    onClick={() => {
                      setKardexMoneda(sub.key)
                      loadKardex(sub.key, kardexDesde, kardexHasta)
                    }}
                    className={`px-3.5 py-1.5 rounded-lg text-xs font-bold transition-all flex items-center gap-1.5 whitespace-nowrap ${
                      isSelected
                        ? "bg-white dark:bg-slate-900 text-indigo-600 dark:text-indigo-400 shadow-sm ring-1 ring-slate-200 dark:ring-slate-700 font-extrabold"
                        : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-white/40 dark:hover:bg-slate-700/50"
                    }`}
                  >
                    <span>{sub.label}</span>
                  </button>
                )
              })}
            </div>
          </div>

          {/* Filtros de Fecha & Búsqueda */}
          <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-50 dark:bg-slate-800/40 p-3 rounded-xl border border-slate-200/60 dark:border-slate-700/50 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex items-center gap-1.5">
                <Calendar className="w-3.5 h-3.5 text-slate-400" />
                <span className="font-semibold text-slate-600 dark:text-slate-400">Desde:</span>
                <input
                  type="date"
                  value={kardexDesde}
                  onChange={(e) => setKardexDesde(e.target.value)}
                  className="px-2 py-1 border border-slate-300 dark:border-slate-600 rounded-lg text-xs bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-1 focus:ring-indigo-500"
                />
              </div>
              <div className="flex items-center gap-1.5">
                <span className="font-semibold text-slate-600 dark:text-slate-400">Hasta:</span>
                <input
                  type="date"
                  value={kardexHasta}
                  onChange={(e) => setKardexHasta(e.target.value)}
                  className="px-2 py-1 border border-slate-300 dark:border-slate-600 rounded-lg text-xs bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-1 focus:ring-indigo-500"
                />
              </div>
              <button
                type="button"
                onClick={() => loadKardex(kardexMoneda, kardexDesde, kardexHasta)}
                disabled={kardexLoading}
                className="px-3 py-1 bg-indigo-600 hover:bg-indigo-700 text-white font-bold rounded-lg transition flex items-center gap-1 shadow-sm"
              >
                {kardexLoading ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
                Filtrar
              </button>
            </div>

            <div className="flex items-center gap-2 flex-1 sm:max-w-xs">
              <div className="relative w-full">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  placeholder="Buscar concepto, referencia, usuario..."
                  value={kardexSearch}
                  onChange={(e) => setKardexSearch(e.target.value)}
                  className="w-full pl-8 pr-3 py-1 border border-slate-300 dark:border-slate-600 rounded-lg text-xs bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:ring-1 focus:ring-indigo-500"
                />
              </div>
            </div>
          </div>

          {/* KPI Summary Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="p-4 rounded-2xl bg-indigo-50/60 dark:bg-indigo-950/20 border border-indigo-100 dark:border-indigo-900/40 shadow-sm">
              <span className="text-[11px] font-bold uppercase tracking-wider text-indigo-700 dark:text-indigo-400">
                Saldo Actual {kardexMoneda} en Bóveda
              </span>
              <div className="text-xl font-extrabold text-indigo-950 dark:text-indigo-200 mt-1 font-mono">
                {formatVaultMoney(kardexData?.saldo_actual || 0, kardexMoneda)}
              </div>
              <span className="text-[10px] text-indigo-600/80 dark:text-indigo-400/80 mt-1 block">
                {kardexMoneda === "PYG" ? "Guaraníes físicos en custodia" : kardexMoneda === "BRL" ? "Reales físicos en custodia" : kardexMoneda === "USD" ? "Dólares físicos en custodia" : "Cheques en cartera"}
              </span>
            </div>

            <div className="p-4 rounded-2xl bg-emerald-50/60 dark:bg-emerald-950/20 border border-emerald-100 dark:border-emerald-900/40 shadow-sm">
              <span className="text-[11px] font-bold uppercase tracking-wider text-emerald-700 dark:text-emerald-400">
                Total Ingresos (Período)
              </span>
              <div className="text-xl font-extrabold text-emerald-700 dark:text-emerald-300 mt-1 font-mono">
                +{formatVaultMoney(kardexData?.total_ingresos || 0, kardexMoneda)}
              </div>
              <span className="text-[10px] text-emerald-600/80 dark:text-emerald-400/80 mt-1 block">
                Cierres POS, cobros CxC y remesas
              </span>
            </div>

            <div className="p-4 rounded-2xl bg-red-50/60 dark:bg-red-950/20 border border-red-100 dark:border-red-900/40 shadow-sm">
              <span className="text-[11px] font-bold uppercase tracking-wider text-red-700 dark:text-red-400">
                Total Salidas (Período)
              </span>
              <div className="text-xl font-extrabold text-red-600 dark:text-red-400 mt-1 font-mono">
                -{formatVaultMoney(kardexData?.total_egresos || 0, kardexMoneda)}
              </div>
              <span className="text-[10px] text-red-600/80 dark:text-red-400/80 mt-1 block">
                Depósitos bancarios y remesas
              </span>
            </div>

            <div className="p-4 rounded-2xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200 dark:border-slate-700/60 shadow-sm">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400">
                Movimientos Auditados
              </span>
              <div className="text-xl font-extrabold text-slate-800 dark:text-slate-200 mt-1 font-mono">
                {kardexData?.cantidad_movimientos || 0}
              </div>
              <span className="text-[10px] text-slate-500 mt-1 block">
                Registros con doble partida y trazabilidad
              </span>
            </div>
          </div>

          {/* Tabla de Kardex Progresivo */}
          <div className="overflow-x-auto max-h-[600px] border border-slate-200 dark:border-slate-800 rounded-xl">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-bold uppercase sticky top-0 z-10">
                <tr>
                  <th className="p-3">Fecha / Hora</th>
                  <th className="p-3">Tipo</th>
                  <th className="p-3">Concepto / Operación</th>
                  <th className="p-3">Referencia / Origen</th>
                  <th className="p-3">Responsable</th>
                  <th className="p-3 text-right">Ingreso (+)</th>
                  <th className="p-3 text-right">Egreso (-)</th>
                  <th className="p-3 text-right">Saldo Progresivo</th>
                  <th className="p-3 text-center">Estado</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-800 bg-white dark:bg-slate-900">
                {kardexLoading ? (
                  <tr>
                    <td colSpan={9} className="p-12 text-center text-slate-400">
                      <div className="flex flex-col items-center justify-center gap-2">
                        <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
                        <span>Cargando movimientos del Kardex de {kardexMoneda}...</span>
                      </div>
                    </td>
                  </tr>
                ) : filteredKardexMovements.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="p-12 text-center text-gray-400">
                      No hay movimientos registrados para la Bóveda {kardexMoneda} en el período seleccionado.
                    </td>
                  </tr>
                ) : (
                  filteredKardexMovements.map((km) => (
                    <tr key={km.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition">
                      <td className="p-3 font-mono text-gray-500 whitespace-nowrap">
                        {km.fecha ? formatDateTime(km.fecha) : "-"}
                      </td>
                      <td className="p-3 whitespace-nowrap">
                        <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                          km.tipo === "ingreso"
                            ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                            : "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300"
                        }`}>
                          {km.tipo === "ingreso" ? "↓ Ingreso" : "↑ Salida"}
                        </span>
                      </td>
                      <td className="p-3 font-semibold text-gray-800 dark:text-gray-200">
                        {km.concepto}
                        {km.observaciones && km.observaciones !== km.concepto && (
                          <span className="block text-[10px] text-gray-400 font-normal truncate max-w-xs" title={km.observaciones}>
                            {km.observaciones}
                          </span>
                        )}
                      </td>
                      <td className="p-3 text-gray-500 font-mono text-[11px]">
                        <span className="bg-slate-100 dark:bg-slate-800 px-2 py-0.5 rounded text-slate-700 dark:text-slate-300">
                          {km.referencia || km.origen || "-"}
                        </span>
                      </td>
                      <td className="p-3 text-gray-700 dark:text-gray-300 font-medium whitespace-nowrap">
                        {km.usuario || "Supervisor / Sistema"}
                      </td>
                      <td className="p-3 text-right font-mono font-bold text-emerald-600 dark:text-emerald-400 whitespace-nowrap">
                        {km.monto_ingreso > 0 ? `+${formatVaultMoney(km.monto_ingreso, kardexMoneda)}` : "-"}
                      </td>
                      <td className="p-3 text-right font-mono font-bold text-red-600 dark:text-red-400 whitespace-nowrap">
                        {km.monto_egreso > 0 ? `-${formatVaultMoney(km.monto_egreso, kardexMoneda)}` : "-"}
                      </td>
                      <td className="p-3 text-right font-mono font-extrabold text-indigo-700 dark:text-indigo-300 whitespace-nowrap bg-indigo-50/30 dark:bg-indigo-950/20">
                        {formatVaultMoney(km.saldo_acumulado, kardexMoneda)}
                      </td>
                      <td className="p-3 text-center whitespace-nowrap">
                        <span className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          km.estado === "depositado"
                            ? "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300"
                            : km.estado === "en_boveda"
                            ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                            : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                        }`}>
                          {km.estado === "en_boveda" ? "En Bóveda" : km.estado === "depositado" ? "Depositado" : km.estado}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* 📊 TAB 6: CENTRO DE REPORTES DE BÓVEDA & TESORERÍA */}
      {activeTab === "reportes" && (
        <div className="space-y-6 animate-fade-in">
          {/* Barra Superior de Filtros */}
          <div className="card p-5 space-y-4 border border-slate-200 dark:border-slate-800 bg-white/90 dark:bg-slate-900/90 backdrop-blur-md shadow-sm">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 dark:border-slate-800 pb-3">
              <div>
                <h3 className="font-bold text-base text-gray-900 dark:text-white flex items-center gap-2">
                  <FileSpreadsheet className="w-5 h-5 text-emerald-600 dark:text-emerald-400" />
                  Centro de Reportes de Bóveda & Tesorería
                </h3>
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  Libros diarios, conciliación de remesas de supervisión, blindados bancarios y fondos fijos autorizados.
                </p>
              </div>

              <div className="flex items-center gap-2">
                <button
                  onClick={async () => {
                    setDownloadingBovPdf(true)
                    try {
                      await downloadPdf(
                        `/v1/vault/export/movimientos.pdf?fecha_desde=${bovRepDesde}&fecha_hasta=${bovRepHasta}`,
                        `movimientos_de_boveda_${bovRepDesde}_${bovRepHasta}.pdf`
                      )
                    } catch {
                      toast.error("Error", "No se pudo generar el Libro Diario de Bóveda")
                    } finally {
                      setDownloadingBovPdf(false)
                    }
                  }}
                  disabled={downloadingBovPdf}
                  className="btn-primary py-2 px-3.5 text-xs font-bold flex items-center gap-2 shadow-sm"
                >
                  {downloadingBovPdf ? <Loader2 className="w-4 h-4 animate-spin" /> : <Printer className="w-4 h-4" />}
                  <span>Descargar Libro de Bóveda (PDF)</span>
                </button>
              </div>
            </div>

            {/* Selector de Rango de Fechas */}
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3 items-end">
              <div>
                <label className="block text-[11px] font-bold text-gray-500 uppercase tracking-wider mb-1">
                  Fecha Desde (Hora PY)
                </label>
                <div className="relative">
                  <Calendar className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                  <input
                    type="date"
                    value={bovRepDesde}
                    onChange={e => setBovRepDesde(e.target.value)}
                    className="w-full pl-9 pr-3 py-2 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl text-xs font-mono outline-none text-slate-900 dark:text-white"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-bold text-gray-500 uppercase tracking-wider mb-1">
                  Fecha Hasta (Hora PY)
                </label>
                <div className="relative">
                  <Calendar className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                  <input
                    type="date"
                    value={bovRepHasta}
                    onChange={e => setBovRepHasta(e.target.value)}
                    className="w-full pl-9 pr-3 py-2 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl text-xs font-mono outline-none text-slate-900 dark:text-white"
                  />
                </div>
              </div>

              <div>
                <button
                  onClick={() => load()}
                  className="w-full btn-outline py-2 text-xs font-bold flex items-center justify-center gap-2"
                >
                  <RefreshCw className="w-4 h-4" />
                  <span>Actualizar Datos</span>
                </button>
              </div>
            </div>
          </div>

          {/* Cuadrícula de 4 Reportes Especializados de Tesorería */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Tarjeta 1: Libro Diario de Custodia y Movimientos */}
            <div className="card p-5 space-y-3 border border-slate-200 dark:border-slate-800">
              <div className="flex items-center gap-3">
                <div className="p-3 rounded-2xl bg-emerald-50 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400">
                  <Lock className="w-6 h-6" />
                </div>
                <div>
                  <h4 className="font-bold text-sm text-gray-900 dark:text-white">
                    Libro Diario de Bóveda (Custodia & Traspasos)
                  </h4>
                  <p className="text-xs text-gray-400">Auditoría cronológica de ingresos y egresos de caudales</p>
                </div>
              </div>

              <div className="bg-slate-50 dark:bg-slate-800/60 p-3 rounded-xl space-y-1 text-xs font-mono">
                <div className="flex justify-between text-gray-500">
                  <span>Custodia Actual PYG:</span>
                  <span className="font-bold text-emerald-600">{formatPYG(saldoBovedaPYG)}</span>
                </div>
                <div className="flex justify-between text-gray-500">
                  <span>Divisas en Custodia:</span>
                  <span>R$ {saldoBovedaBRL.toLocaleString("es-PY")} · USD ${saldoBovedaUSD.toLocaleString("es-PY")}</span>
                </div>
                <div className="flex justify-between text-gray-500">
                  <span>Movimientos Registrados:</span>
                  <span className="font-bold text-gray-900 dark:text-white">{movements.length}</span>
                </div>
              </div>

              <button
                onClick={handleExportMovimientos}
                disabled={exportingPdf}
                className="w-full btn-outline py-2 text-xs font-bold flex items-center justify-center gap-2"
              >
                {exportingPdf ? <Loader2 className="w-4 h-4 animate-spin" /> : <Printer className="w-4 h-4 text-emerald-600" />}
                <span>Imprimir Libro Diario Oficial</span>
              </button>
            </div>

            {/* Tarjeta 2: Sobres de Supervisión & Remesas de Caja */}
            <div className="card p-5 space-y-3 border border-slate-200 dark:border-slate-800">
              <div className="flex items-center gap-3">
                <div className="p-3 rounded-2xl bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 dark:text-indigo-400">
                  <PackageCheck className="w-6 h-6" />
                </div>
                <div>
                  <h4 className="font-bold text-sm text-gray-900 dark:text-white">
                    Remesas y Sobres de Supervisión
                  </h4>
                  <p className="text-xs text-gray-400">Cotejo de remesas remitidas desde el salón de cajas</p>
                </div>
              </div>

              <div className="bg-slate-50 dark:bg-slate-800/60 p-3 rounded-xl space-y-1 text-xs font-mono">
                <div className="flex justify-between text-gray-500">
                  <span>Remesas en Tránsito:</span>
                  <span className="font-bold text-amber-500">{remittances.filter(r => r.estado === "en_transito").length}</span>
                </div>
                <div className="flex justify-between text-gray-500">
                  <span>Remesas Recibidas en Bóveda:</span>
                  <span className="font-bold text-emerald-600">{remittances.filter(r => r.estado === "recibido_en_boveda").length}</span>
                </div>
                <div className="flex justify-between text-gray-500">
                  <span>Entregas de Caja Pendientes:</span>
                  <span className="font-bold text-indigo-500">{vaultEntries.length}</span>
                </div>
              </div>

              <button
                onClick={() => setActiveTab("remesas")}
                className="w-full btn-outline py-2 text-xs font-bold flex items-center justify-center gap-2"
              >
                <PackageCheck className="w-4 h-4 text-indigo-500" />
                <span>Gestionar y Visar Sobres</span>
              </button>
            </div>

            {/* Tarjeta 3: Depósitos Bancarios & Blindados */}
            <div className="card p-5 space-y-3 border border-slate-200 dark:border-slate-800">
              <div className="flex items-center gap-3">
                <div className="p-3 rounded-2xl bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400">
                  <Landmark className="w-6 h-6" />
                </div>
                <div>
                  <h4 className="font-bold text-sm text-gray-900 dark:text-white">
                    Remesas Bancarias & Blindados
                  </h4>
                  <p className="text-xs text-gray-400">Trazabilidad Bóveda -&gt; Cuentas Corrientes del Supermercado</p>
                </div>
              </div>

              <div className="bg-slate-50 dark:bg-slate-800/60 p-3 rounded-xl space-y-1 text-xs font-mono">
                <div className="flex justify-between text-gray-500">
                  <span>Cuentas Bancarias Activas:</span>
                  <span className="font-bold text-blue-500">{banks.length}</span>
                </div>
                <div className="flex justify-between text-gray-500">
                  <span>Saldo Consolidado en Bancos:</span>
                  <span className="font-bold text-blue-600">{formatPYG(saldoTotalPYG)}</span>
                </div>
                <div className="flex justify-between text-gray-500">
                  <span>Depósitos Registrados:</span>
                  <span className="font-bold text-gray-900 dark:text-white">{deposits.length}</span>
                </div>
              </div>

              <button
                onClick={() => setActiveTab("bancos")}
                className="w-full btn-outline py-2 text-xs font-bold flex items-center justify-center gap-2"
              >
                <Landmark className="w-4 h-4 text-blue-500" />
                <span>Ver Cuentas y Conciliaciones</span>
              </button>
            </div>

            {/* Tarjeta 4: Asignación y Rendición de Fondos Fijos */}
            <div className="card p-5 space-y-3 border border-slate-200 dark:border-slate-800">
              <div className="flex items-center gap-3">
                <div className="p-3 rounded-2xl bg-purple-50 dark:bg-purple-950/60 text-purple-600 dark:text-purple-400">
                  <Wallet className="w-6 h-6" />
                </div>
                <div>
                  <h4 className="font-bold text-sm text-gray-900 dark:text-white">
                    Fondos Fijos de Sectores (Caja Chica)
                  </h4>
                  <p className="text-xs text-gray-400">Circuito de compras menores blindado sin tocar ventas</p>
                </div>
              </div>

              <p className="text-xs text-gray-500 leading-relaxed">
                Según las normas de control de Extra Supermercado, la recaudación de cajas registradoras tiene como destino exclusivo el banco. Los gastos operativos se solventan mediante fondos fijos con montos autorizados y reposición documentada.
              </p>

              <button
                onClick={() => { window.location.href = "/caja-chica" }}
                className="w-full btn-outline py-2 text-xs font-bold flex items-center justify-center gap-2 border-purple-300 text-purple-700 dark:text-purple-300 hover:bg-purple-50 dark:hover:bg-purple-950/30"
              >
                <Wallet className="w-4 h-4 text-purple-500" />
                <span>Ir al Módulo de Fondos Fijos (Caja Chica)</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL FORMAL: PREPARAR REMESA Y DEPÓSITO A BANCO ── */}
      {showDepositModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="card max-w-lg w-full p-6 space-y-4 shadow-2xl animate-fade-in-up border border-slate-200 dark:border-slate-700">
            <div className="flex items-center justify-between border-b border-gray-100 dark:border-gray-700 pb-3">
              <h3 className="font-bold text-base text-gray-900 dark:text-white flex items-center gap-2">
                <Landmark className="w-5 h-5 text-indigo-600" />
                Registrar Remesa Bancaria
              </h3>
              <button
                onClick={() => setShowDepositModal(false)}
                className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <p className="text-xs text-slate-500 dark:text-slate-400">
              Complete los datos del comprobante y transportadora de caudales para transferir formalmente las remesas de bóveda a la cuenta bancaria de Extra Supermercado.
            </p>

            {/* Resumen del Lote de Remesas Seleccionadas */}
            {(() => {
              const selectedList = vaultEntries.filter((e) => selectedEntries.includes(e.id))
              const totalPyg = selectedList.reduce((sum, e) => sum + Number(e.monto_pyg || 0), 0)
              const totalBrl = selectedList.reduce((sum, e) => sum + Number(e.monto_brl || 0), 0)
              const totalUsd = selectedList.reduce((sum, e) => sum + Number(e.monto_usd || 0), 0)

              return (
                <div className="bg-slate-50 dark:bg-slate-800/80 p-3.5 rounded-2xl border border-slate-200 dark:border-slate-700 space-y-2">
                  <div className="flex items-center justify-between">
                    <div>
                      <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500 block">Total a Depositar (PYG)</span>
                      <span className="text-lg font-black font-mono text-emerald-600 dark:text-emerald-400">
                        {formatPYG(totalPyg)}
                      </span>
                    </div>
                    <span className="px-2.5 py-1 rounded-lg bg-indigo-100 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 font-bold text-xs border border-indigo-200 dark:border-indigo-800/50">
                      {selectedEntries.length} entrega(s) de caja
                    </span>
                  </div>
                  {(totalBrl > 0 || totalUsd > 0) && (
                    <div className="pt-2 border-t border-slate-200/60 dark:border-slate-700/60 flex items-center gap-2 flex-wrap text-xs">
                      <span className="text-[10px] font-semibold text-slate-500">Divisas en el lote:</span>
                      {totalBrl > 0 && (
                        <span className="px-2 py-0.5 rounded bg-teal-50 dark:bg-teal-950/50 text-teal-700 dark:text-teal-300 font-bold border border-teal-200 dark:border-teal-800 font-mono text-[11px]">
                          R$ {totalBrl.toLocaleString("es-PY", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                        </span>
                      )}
                      {totalUsd > 0 && (
                        <span className="px-2 py-0.5 rounded bg-cyan-50 dark:bg-cyan-950/50 text-cyan-700 dark:text-cyan-300 font-bold border border-cyan-200 dark:border-cyan-800 font-mono text-[11px]">
                          US$ {totalUsd.toLocaleString("es-PY", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                        </span>
                      )}
                    </div>
                  )}
                </div>
              )
            })()}

            <div className="space-y-3 text-xs">
              {/* Selector de Cuenta Bancaria */}
              <div>
                <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                  Cuenta Bancaria Destino *
                </label>
                <select
                  value={depositBankId}
                  onChange={(e) => setDepositBankId(e.target.value)}
                  className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-indigo-500 font-medium"
                >
                  {banks.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.alias ? `[${b.alias}] ` : ""}{b.banco} — {b.numero_cuenta || "Sin número"} ({b.moneda || "PYG"}) · Saldo: {formatPYG(b.saldo_actual || 0)}
                    </option>
                  ))}
                </select>
              </div>

              {/* Número de Boleta de Depósito */}
              <div>
                <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                  Número de Boleta / Comprobante Bancario *
                </label>
                <input
                  type="text"
                  value={depositBoleta}
                  onChange={(e) => setDepositBoleta(e.target.value)}
                  placeholder="Ej: 10849201"
                  className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-indigo-500"
                />
              </div>

              {/* Transportadora de Caudales */}
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                    Transportadora / Canal
                  </label>
                  <select
                    value={depositTransportadora}
                    onChange={(e) => setDepositTransportadora(e.target.value)}
                    className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-indigo-500"
                  >
                    <option value="Prosegur">Prosegur</option>
                    <option value="Yrendagüe">Yrendagüe</option>
                    <option value="Depósito en Ventanilla">Depósito Directo en Ventanilla</option>
                    <option value="Otro">Otro medio</option>
                  </select>
                </div>
                <div>
                  <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                    Fecha de Depósito
                  </label>
                  <input
                    type="date"
                    value={depositFecha}
                    onChange={(e) => setDepositFecha(e.target.value)}
                    className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-indigo-500"
                  />
                </div>
              </div>

              {/* Observaciones */}
              <div>
                <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                  Observaciones (Opcional)
                </label>
                <input
                  type="text"
                  value={depositObservaciones}
                  onChange={(e) => setDepositObservaciones(e.target.value)}
                  placeholder="Ej: Remesa cierre de fin de semana turno tarde"
                  className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-indigo-500"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-3 border-t border-gray-100 dark:border-gray-700">
              <button
                type="button"
                onClick={() => setShowDepositModal(false)}
                disabled={submittingDepositToBank}
                className="btn-outline text-xs"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleSubmitDepositToBank}
                disabled={submittingDepositToBank}
                className="btn-primary !bg-indigo-600 hover:!bg-indigo-500 text-xs flex items-center gap-1.5"
              >
                {submittingDepositToBank ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Registrando...</span>
                  </>
                ) : (
                  <>
                    <Check className="w-3.5 h-3.5" />
                    <span>Confirmar Depósito a Banco</span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL: DEPÓSITO LIBRE POR MONTO DE BÓVEDA A BANCO (OPCIÓN B) ── */}
      {showAmountDepositModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="card max-w-lg w-full p-6 space-y-4 shadow-2xl animate-fade-in-up border border-slate-200 dark:border-slate-700">
            <div className="flex items-center justify-between border-b border-gray-100 dark:border-gray-700 pb-3">
              <div className="flex items-center gap-2">
                <div className="p-2 rounded-xl bg-emerald-100 dark:bg-emerald-950/60 text-emerald-600 dark:text-emerald-400">
                  <Landmark className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-bold text-base text-gray-900 dark:text-white">
                    Nuevo Depósito Bancario
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    Depósito por monto libre desde custodia de Bóveda Central
                  </p>
                </div>
              </div>
              <button
                onClick={() => setShowAmountDepositModal(false)}
                className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Banner de Saldo Disponible en Bóveda */}
            <div className="bg-slate-50 dark:bg-slate-800/80 p-3.5 rounded-2xl border border-slate-200 dark:border-slate-700 flex items-center justify-between">
              <div>
                <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500 block">
                  Saldo Disponible en Bóveda
                </span>
                <span className="text-xl font-black font-mono text-emerald-600 dark:text-emerald-400">
                  {formatPYG(saldoBovedaPYG)}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setAmountDepositMonto(String(saldoBovedaPYG))}
                className="px-2.5 py-1 rounded-lg bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 font-bold text-[11px] border border-emerald-200 dark:border-emerald-800 hover:bg-emerald-100 transition"
              >
                Depositar Todo
              </button>
            </div>

            <div className="space-y-3 text-xs">
              {/* Monto a Depositar */}
              <div>
                <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                  Monto a Depositar en Banco (PYG) *
                </label>
                <CurrencyInput
                  currency="PYG"
                  prefix="₲"
                  value={amountDepositMonto}
                  onChangeValue={(num, formatted) => setAmountDepositMonto(String(num))}
                  placeholder="Ej: 5.000.000"
                  className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-sm font-mono font-bold text-slate-900 dark:text-white outline-none focus:border-emerald-500 text-right"
                />
                {amountDepositMonto && Number(amountDepositMonto) > 0 && (
                  <p className="text-[11px] font-mono text-emerald-600 dark:text-emerald-400 mt-1 font-semibold">
                    Equivale a: {formatPYG(Number(amountDepositMonto))}
                    {saldoBovedaPYG - Number(amountDepositMonto) >= 0 ? (
                      <span className="text-slate-400 ml-2">
                        · Quedará en bóveda: {formatPYG(saldoBovedaPYG - Number(amountDepositMonto))}
                      </span>
                    ) : (
                      <span className="text-rose-500 ml-2 font-bold">
                        ⚠️ Supera el saldo en bóveda
                      </span>
                    )}
                  </p>
                )}
              </div>

              {/* Selector de Cuenta Bancaria */}
              <div>
                <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                  Cuenta Bancaria Destino *
                </label>
                <select
                  value={amountDepositBankId}
                  onChange={(e) => setAmountDepositBankId(e.target.value)}
                  className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-emerald-500 font-medium"
                >
                  {banks.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.alias ? `[${b.alias}] ` : ""}{b.banco} — {b.numero_cuenta || "Sin número"} ({b.moneda || "PYG"}) · Saldo: {formatPYG(b.saldo_actual || 0)}
                    </option>
                  ))}
                </select>
              </div>

              {/* Número de Boleta de Depósito */}
              <div>
                <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                  Número de Boleta / Comprobante Bancario *
                </label>
                <input
                  type="text"
                  value={amountDepositBoleta}
                  onChange={(e) => setAmountDepositBoleta(e.target.value)}
                  placeholder="Ej: 10849201"
                  className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-emerald-500"
                />
              </div>

              {/* Transportadora de Caudales y Fecha */}
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                    Transportadora / Canal
                  </label>
                  <select
                    value={amountDepositTransportadora}
                    onChange={(e) => setAmountDepositTransportadora(e.target.value)}
                    className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-emerald-500"
                  >
                    <option value="Prosegur">Prosegur</option>
                    <option value="Yrendagüe">Yrendagüe</option>
                    <option value="Depósito en Ventanilla">Depósito Directo en Ventanilla</option>
                    <option value="Otro">Otro medio</option>
                  </select>
                </div>
                <div>
                  <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                    Fecha de Depósito
                  </label>
                  <input
                    type="date"
                    value={amountDepositFecha}
                    onChange={(e) => setAmountDepositFecha(e.target.value)}
                    className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-emerald-500"
                  />
                </div>
              </div>

              {/* Observaciones */}
              <div>
                <label className="input-label font-bold text-slate-700 dark:text-slate-300 mb-1 block">
                  Concepto / Observaciones (Opcional)
                </label>
                <input
                  type="text"
                  value={amountDepositObservaciones}
                  onChange={(e) => setAmountDepositObservaciones(e.target.value)}
                  placeholder="Ej: Remesa bancaria neta tras reposición de fondo fijo y gastos"
                  className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-emerald-500"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-3 border-t border-gray-100 dark:border-gray-700">
              <button
                type="button"
                onClick={() => setShowAmountDepositModal(false)}
                disabled={submittingAmountDeposit}
                className="btn-outline text-xs"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleSubmitAmountDeposit}
                disabled={submittingAmountDeposit || !amountDepositMonto || Number(amountDepositMonto) <= 0 || Number(amountDepositMonto) > saldoBovedaPYG}
                className="btn-primary !bg-emerald-600 hover:!bg-emerald-500 disabled:opacity-50 text-xs flex items-center gap-1.5"
              >
                {submittingAmountDeposit ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Registrando y Acreditando...</span>
                  </>
                ) : (
                  <>
                    <Landmark className="w-3.5 h-3.5" />
                    <span>Acreditar en Cuenta Bancaria</span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL: PUNTEO Y CONTROL DE RECEPCIÓN DE REMESAS EN BÓVEDA (TESORERÍA) */}
      {selectedRemittanceForPunteo && (
        <div className="fixed inset-0 bg-black/75 backdrop-blur-sm z-50 flex items-center justify-center p-3 sm:p-5 animate-fade-in">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl max-w-4xl w-full max-h-[92vh] flex flex-col shadow-2xl overflow-hidden">
            {/* Header del Modal */}
            <div className="p-5 border-b border-slate-100 dark:border-slate-800 bg-gradient-to-r from-slate-900 via-slate-850 to-indigo-950 text-white flex items-center justify-between shrink-0">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-indigo-500/20 border border-indigo-400/30 flex items-center justify-center text-indigo-300">
                  <PackageCheck className="w-5 h-5" />
                </div>
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-mono font-black text-base text-white">
                      {selectedRemittanceForPunteo.numero}
                    </span>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                        selectedRemittanceForPunteo.estado === "en_transito"
                          ? "bg-amber-400/20 text-amber-300 border border-amber-400/30 animate-pulse"
                          : "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30"
                      }`}
                    >
                      {selectedRemittanceForPunteo.estado === "en_transito" ? "⏳ Por Puntear y Recibir" : "✓ Recibido en Bóveda"}
                    </span>
                  </div>
                  <p className="text-xs text-slate-300 mt-0.5">
                    Supervisor/a Remitente: <strong className="text-white">{selectedRemittanceForPunteo.supervisor_nombre || "—"}</strong> · Envío: {formatDateTime(selectedRemittanceForPunteo.fecha_envio || selectedRemittanceForPunteo.created_at)}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSelectedRemittanceForPunteo(null)}
                className="p-2 rounded-xl text-slate-400 hover:text-white hover:bg-white/10 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Cuerpo con Scroll */}
            <div className="p-5 space-y-4 overflow-y-auto flex-1 text-slate-800 dark:text-slate-200">
              {/* Tarjetas de Resumen de la Remesa */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="p-3 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700/60">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 block">Total Efectivo Declarado</span>
                  <span className="text-lg font-black font-mono text-emerald-600 dark:text-emerald-400">
                    {formatPYG(selectedRemittanceForPunteo.total_pyg)}
                  </span>
                  {(selectedRemittanceForPunteo.total_usd > 0 || selectedRemittanceForPunteo.total_brl > 0) && (
                    <div className="text-[11px] font-mono text-slate-500 pt-0.5">
                      {selectedRemittanceForPunteo.total_usd > 0 ? `US$ ${selectedRemittanceForPunteo.total_usd.toFixed(2)} ` : ""}
                      {selectedRemittanceForPunteo.total_brl > 0 ? `· R$ ${selectedRemittanceForPunteo.total_brl.toFixed(2)}` : ""}
                    </div>
                  )}
                </div>

                <div className="p-3 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700/60">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 block">Sobres Declarados</span>
                  <div className="flex items-baseline gap-1">
                    <span className="text-lg font-black font-mono text-slate-900 dark:text-white">
                      {selectedRemittanceForPunteo.items?.length || 0}
                    </span>
                    <span className="text-xs text-slate-400">sobres físicos</span>
                  </div>
                  <div className="text-[11px] text-slate-500 pt-0.5">
                    {selectedRemittanceForPunteo.items?.filter((i: any) => i.tipo_sobre === "sangria").length || 0} sangrías · {selectedRemittanceForPunteo.items?.filter((i: any) => i.tipo_sobre !== "sangria").length || 0} cierres
                  </div>
                </div>

                <div className="p-3 rounded-2xl bg-indigo-50/60 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800/50">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-indigo-500 block">Punteo Físico en Tesorería</span>
                  <div className="flex items-baseline gap-1">
                    <span className="text-lg font-black font-mono text-indigo-600 dark:text-indigo-400">
                      {Object.values(punteoChecks).filter(Boolean).length}
                    </span>
                    <span className="text-xs text-indigo-400">de {selectedRemittanceForPunteo.items?.length || 0} verificados</span>
                  </div>
                  <span className="text-[11px] text-indigo-500/80 font-medium">
                    {Object.values(punteoChecks).filter(Boolean).length === (selectedRemittanceForPunteo.items?.length || 0)
                      ? "✓ Lote completo punteado"
                      : "Verificando sobres uno a uno..."}
                  </span>
                </div>
              </div>

              {/* Botones de acción rápida de punteo */}
              {selectedRemittanceForPunteo.estado === "en_transito" && (
                <div className="flex items-center justify-between gap-2 pt-1">
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Abra cada sobre físico, coteje el importe contra la carátula y tilde la casilla de verificación:
                  </p>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => handleToggleAllPunteo(true)}
                      className="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 text-[11px] font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-200"
                    >
                      Tildar Todos
                    </button>
                    <button
                      type="button"
                      onClick={() => handleToggleAllPunteo(false)}
                      className="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 text-[11px] font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-200"
                    >
                      Desmarcar
                    </button>
                  </div>
                </div>
              )}

              {/* Tabla de Sobres */}
              <div className="border border-slate-200 dark:border-slate-800 rounded-2xl overflow-hidden">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border-b border-slate-200 dark:border-slate-700">
                      <th className="p-3 w-10 text-center">Punteo</th>
                      <th className="p-3">Tipo Sobre</th>
                      <th className="p-3">Caja / Terminal</th>
                      <th className="p-3">Cajero/a Emisor/a</th>
                      <th className="p-3 text-right">Monto PYG (Gs.)</th>
                      <th className="p-3 text-right">Divisas (R$ / US$)</th>
                      <th className="p-3 text-center">Comprobantes / Vouchers</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {(!selectedRemittanceForPunteo.items || selectedRemittanceForPunteo.items.length === 0) ? (
                      <tr>
                        <td colSpan={7} className="p-6 text-center text-slate-400">
                          No hay sobres detallados en este remito.
                        </td>
                      </tr>
                    ) : (
                      selectedRemittanceForPunteo.items.map((it: any, idx: number) => {
                        const isChecked = Boolean(punteoChecks[it.id])
                        const isSangria = it.tipo_sobre === "sangria"
                        return (
                          <tr
                            key={it.id || idx}
                            onClick={() => {
                              if (selectedRemittanceForPunteo.estado === "en_transito") {
                                handleTogglePunteoCheck(it.id)
                              }
                            }}
                            className={`cursor-pointer transition-colors ${
                              isChecked
                                ? "bg-emerald-50/50 dark:bg-emerald-950/20"
                                : "hover:bg-slate-50 dark:hover:bg-slate-800/40"
                            }`}
                          >
                            <td className="p-3 text-center" onClick={(e) => e.stopPropagation()}>
                              {selectedRemittanceForPunteo.estado === "en_transito" ? (
                                <input
                                  type="checkbox"
                                  checked={isChecked}
                                  onChange={() => handleTogglePunteoCheck(it.id)}
                                  className="w-4 h-4 rounded text-emerald-600 focus:ring-emerald-500 cursor-pointer"
                                />
                              ) : (
                                <span className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-emerald-100 dark:bg-emerald-900/60 text-emerald-600">
                                  ✓
                                </span>
                              )}
                            </td>
                            <td className="p-3">
                              <span
                                className={`px-2 py-0.5 rounded-md text-[10px] font-bold ${
                                  isSangria
                                    ? "bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-300"
                                    : "bg-blue-100 dark:bg-blue-900/50 text-blue-800 dark:text-blue-300"
                                }`}
                              >
                                {isSangria ? "SANGRÍA (DROP)" : "CIERRE DE TURNO"}
                              </span>
                            </td>
                            <td className="p-3 font-semibold text-slate-800 dark:text-slate-100">
                              {it.caja_nombre || it.caja_codigo || "Caja Central"}
                            </td>
                            <td className="p-3 text-slate-600 dark:text-slate-300">
                              {it.cajero_nombre || "—"}
                            </td>
                            <td className="p-3 text-right font-mono font-bold text-slate-900 dark:text-white">
                              {formatPYG(it.monto_pyg)}
                            </td>
                            <td className="p-3 text-right font-mono text-slate-500">
                              {(it.monto_usd > 0 || it.monto_brl > 0) ? (
                                <>
                                  {it.monto_usd > 0 ? `US$ ${it.monto_usd.toFixed(2)} ` : ""}
                                  {it.monto_brl > 0 ? `· R$ ${it.monto_brl.toFixed(2)}` : ""}
                                </>
                              ) : (
                                "—"
                              )}
                            </td>
                            <td className="p-3 text-center" onClick={(e) => e.stopPropagation()}>
                              {it.session_id ? (
                                <button
                                  type="button"
                                  onClick={() => api.caja.downloadSessionPunteoPdf(it.session_id)}
                                  className="px-2 py-1 rounded-lg bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 dark:text-indigo-400 hover:bg-indigo-100 border border-indigo-200 dark:border-indigo-800 text-[10px] font-bold flex items-center gap-1 mx-auto shadow-sm"
                                  title="Descargar planilla de vouchers y comprobantes físicos para punteo"
                                >
                                  <FileText className="w-3 h-3" />
                                  <span>Planilla Vouchers</span>
                                </button>
                              ) : (
                                <span className="text-slate-400 text-[10px]">Solo Efectivo</span>
                              )}
                            </td>
                          </tr>
                        )
                      })
                    )}
                  </tbody>
                </table>
              </div>

              {/* Observaciones de Tesorería */}
              <div className="space-y-1.5 pt-1">
                <label className="input-label font-bold text-slate-700 dark:text-slate-300 block text-xs">
                  Observaciones y Dictamen de Recepción en Tesorería
                </label>
                {selectedRemittanceForPunteo.estado === "en_transito" ? (
                  <textarea
                    rows={2}
                    value={punteoObservaciones}
                    onChange={(e) => setPunteoObservaciones(e.target.value)}
                    placeholder="Indique si el lote fue recibido conforme, estado de los precintos o si hubo alguna discrepancia física..."
                    className="w-full bg-slate-50 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl p-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-indigo-500"
                  />
                ) : (
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/40 text-xs text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                    <p className="font-semibold text-slate-700 dark:text-slate-200">
                      Recibido por: <strong>{selectedRemittanceForPunteo.tesorero_nombre || "Tesorería"}</strong> el {formatDateTime(selectedRemittanceForPunteo.fecha_recepcion)}
                    </p>
                    {selectedRemittanceForPunteo.observaciones && (
                      <p className="italic mt-1 text-slate-500">
                        "{selectedRemittanceForPunteo.observaciones}"
                      </p>
                    )}
                  </div>
                )}
              </div>
            </div>

            {/* Footer de Acciones */}
            <div className="p-4 border-t border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex items-center justify-between gap-3 shrink-0">
              <button
                type="button"
                onClick={() => handleDownloadRemitoPdf(selectedRemittanceForPunteo.id, selectedRemittanceForPunteo.numero)}
                className="btn-outline !text-blue-600 dark:!text-blue-400 text-xs flex items-center gap-1.5"
              >
                <FileText className="w-3.5 h-3.5" />
                <span>Imprimir Remito PDF</span>
              </button>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setSelectedRemittanceForPunteo(null)}
                  className="btn-outline text-xs"
                >
                  Cerrar
                </button>

                {selectedRemittanceForPunteo.estado === "en_transito" && (
                  <button
                    type="button"
                    onClick={handleConfirmPunteoAndReceive}
                    disabled={confirmingReceipt}
                    className="btn-primary !bg-emerald-600 hover:!bg-emerald-500 text-xs flex items-center gap-1.5 shadow-md"
                  >
                    {confirmingReceipt ? (
                      <>
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        <span>Consolidando en Bóveda...</span>
                      </>
                    ) : (
                      <>
                        <PackageCheck className="w-4 h-4" />
                        <span>Confirmar Recepción y Asentar en Bóveda</span>
                      </>
                    )}
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 🪙 MODAL: AJUSTAR FONDO PERMANENTE DE SENCILLO */}
      {showAdjustPettyModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="card max-w-lg w-full max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-2xl animate-fade-in-up">
            <div className="shrink-0 p-5 border-b border-gray-100 dark:border-gray-800 flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-amber-500/20 text-amber-500 rounded-xl">
                  <Coins className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-black text-sm text-gray-900 dark:text-white">
                    Ajustar Fondo Permanente de Sencillo
                  </h3>
                  <p className="text-[11px] text-gray-400">
                    Saldo actual en gaveta: {formatPYG(pettyFund?.saldo_actual_pyg ?? 3800000)}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowAdjustPettyModal(false)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
              <div>
                <label className="input-label font-bold">Tipo de Ajuste</label>
                <div className="grid grid-cols-2 gap-2 mt-1">
                  <button
                    type="button"
                    onClick={() => setAdjustPettyTipo("aumento")}
                    className={`p-3 rounded-xl border text-center font-bold transition ${
                      adjustPettyTipo === "aumento"
                        ? "bg-amber-500/10 border-amber-500 text-amber-600 dark:text-amber-400 shadow-sm"
                        : "border-gray-200 dark:border-gray-700 text-gray-500 hover:bg-gray-50 dark:hover:bg-slate-800"
                    }`}
                  >
                    ⬆️ Aumento de Sencillo
                    <span className="block text-[10px] font-normal text-gray-400 mt-0.5">
                      Sale de recaudación hacia sencillo
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setAdjustPettyTipo("disminucion")}
                    className={`p-3 rounded-xl border text-center font-bold transition ${
                      adjustPettyTipo === "disminucion"
                        ? "bg-purple-500/10 border-purple-500 text-purple-600 dark:text-purple-400 shadow-sm"
                        : "border-gray-200 dark:border-gray-700 text-gray-500 hover:bg-gray-50 dark:hover:bg-slate-800"
                    }`}
                  >
                    ⬇️ Disminución de Sencillo
                    <span className="block text-[10px] font-normal text-gray-400 mt-0.5">
                      Reintegra de sencillo a recaudación
                    </span>
                  </button>
                </div>
              </div>

              <div>
                <label className="input-label font-bold">Monto del Ajuste (PYG)</label>
                <CurrencyInput
                  value={adjustPettyMonto}
                  onChangeValue={(num) => setAdjustPettyMonto(String(num))}
                  placeholder="0"
                  currency="PYG"
                  className="input-field text-base font-bold font-mono text-amber-500"
                />
              </div>

              <div className="p-3 bg-slate-50 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700 space-y-2">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={adjustPettyAfectarBoveda}
                    onChange={(e) => setAdjustPettyAfectarBoveda(e.target.checked)}
                    className="rounded text-amber-500"
                  />
                  <span className="font-bold text-gray-800 dark:text-gray-200 text-xs">
                    Impactar en Bóveda Central (Recaudación)
                  </span>
                </label>
                <p className="text-[11px] text-gray-400 pl-5">
                  {adjustPettyTipo === "aumento"
                    ? "Deduce el importe del efectivo disponible para depósito bancario en Bóveda Central."
                    : "Suma el importe al efectivo disponible para remesa bancaria en Bóveda Central."}
                </p>
              </div>

              <div>
                <label className="input-label font-bold">Motivo / Justificación *</label>
                <textarea
                  className="input-field text-xs resize-none"
                  rows={2}
                  value={adjustPettyMotivo}
                  onChange={(e) => setAdjustPettyMotivo(e.target.value)}
                  placeholder="Ej: Dotación de monedas de 500 y 1.000 para fin de semana..."
                />
              </div>
            </div>

            <div className="shrink-0 p-4 bg-slate-50 dark:bg-slate-900 border-t border-gray-100 dark:border-gray-800 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowAdjustPettyModal(false)}
                className="btn-outline text-xs"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleConfirmAdjustPetty}
                disabled={adjustPettyLoading}
                className="btn-primary !bg-amber-600 hover:!bg-amber-500 text-xs flex items-center gap-1.5 font-bold shadow-md"
              >
                {adjustPettyLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                <span>Confirmar Ajuste</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 🔍 MODAL: ARQUEO FÍSICO DE SENCILLO EN BÓVEDA */}
      {showAuditPettyModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="card max-w-lg w-full max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-2xl animate-fade-in-up">
            <div className="shrink-0 p-5 border-b border-gray-100 dark:border-gray-800 flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-amber-500/20 text-amber-500 rounded-xl">
                  <ShieldCheck className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-black text-sm text-gray-900 dark:text-white">
                    Arqueo de Auditoría del Fondo de Sencillo
                  </h3>
                  <p className="text-[11px] text-gray-400">
                    Conteo físico de monedas y billetes chicos custodiados en bóveda
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowAuditPettyModal(false)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
              <div className="p-3.5 rounded-xl bg-amber-500/10 border border-amber-500/20 flex items-center justify-between">
                <div>
                  <span className="text-[10px] font-bold text-amber-600 dark:text-amber-400 uppercase tracking-wider block">
                    Saldo Contable Esperado
                  </span>
                  <p className="text-xl font-black font-mono text-amber-500 mt-0.5">
                    {formatPYG(pettyFund?.saldo_actual_pyg ?? 3800000)}
                  </p>
                </div>
                <div className="text-right">
                  <span className="text-[10px] font-bold text-gray-400 uppercase tracking-wider block">
                    Diferencia
                  </span>
                  {(() => {
                    const cont = parseFloat(auditPettyContado) || 0
                    const esp = pettyFund?.saldo_actual_pyg ?? 3800000
                    const dif = cont - esp
                    return (
                      <p className={`text-xl font-black font-mono mt-0.5 ${
                        dif === 0 ? "text-emerald-500" : dif > 0 ? "text-blue-500" : "text-rose-500"
                      }`}>
                        {dif === 0 ? "₲ 0 (Cuadrado)" : (dif > 0 ? `+${formatPYG(dif)}` : formatPYG(dif))}
                      </p>
                    )
                  })()}
                </div>
              </div>

              <div>
                <label className="input-label font-bold">Monto Contado Real en Gaveta (PYG) *</label>
                <CurrencyInput
                  value={auditPettyContado}
                  onChangeValue={(num) => setAuditPettyContado(String(num))}
                  placeholder="0"
                  currency="PYG"
                  className="input-field text-base font-bold font-mono text-emerald-600 dark:text-emerald-400"
                />
              </div>

              <div className="p-3 bg-slate-50 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={auditPettyAjustar}
                    onChange={(e) => setAuditPettyAjustar(e.target.checked)}
                    className="rounded text-amber-500"
                  />
                  <span className="font-bold text-gray-800 dark:text-gray-200 text-xs">
                    Actualizar saldo contable al monto contado real
                  </span>
                </label>
                <p className="text-[11px] text-gray-400 pl-5 mt-1">
                  Si hay sobrante o faltante, asienta la calibración en el saldo disponible de sencillo.
                </p>
              </div>

              <div>
                <label className="input-label font-bold">Observaciones del Arqueo</label>
                <textarea
                  className="input-field text-xs resize-none"
                  rows={2}
                  value={auditPettyObs}
                  onChange={(e) => setAuditPettyObs(e.target.value)}
                  placeholder="Ej: Conteo físico conforme de 3 paquetes de monedas de 1.000 y billetes de 2.000..."
                />
              </div>
            </div>

            <div className="shrink-0 p-4 bg-slate-50 dark:bg-slate-900 border-t border-gray-100 dark:border-gray-800 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowAuditPettyModal(false)}
                className="btn-outline text-xs"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleConfirmAuditPetty}
                disabled={auditPettyLoading}
                className="btn-primary !bg-emerald-600 hover:!bg-emerald-500 text-xs flex items-center gap-1.5 font-bold shadow-md"
              >
                {auditPettyLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                <span>Asentar Arqueo de Sencillo</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 📜 MODAL: HISTORIAL DE ARQUEOS DE SENCILLO */}
      {showPettyAuditsModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="card max-w-2xl w-full max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-2xl animate-fade-in-up">
            <div className="shrink-0 p-5 border-b border-gray-100 dark:border-gray-800 flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-amber-500/20 text-amber-500 rounded-xl">
                  <History className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-black text-sm text-gray-900 dark:text-white">
                    Historial de Arqueos del Fondo de Sencillo
                  </h3>
                  <p className="text-[11px] text-gray-400">
                    Registro de auditorías físicas realizadas por el Administrador
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowPettyAuditsModal(false)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 text-xs">
              {pettyFundAudits.length === 0 ? (
                <div className="text-center py-10 text-gray-400">
                  No hay actas de arqueo registradas aún.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-gray-50 dark:bg-slate-800 text-gray-500 font-bold uppercase tracking-wider">
                      <tr>
                        <th className="p-2.5">Fecha</th>
                        <th className="p-2.5">Auditor</th>
                        <th className="p-2.5 text-right">Esperado</th>
                        <th className="p-2.5 text-right">Contado</th>
                        <th className="p-2.5 text-right">Diferencia</th>
                        <th className="p-2.5">Resultado</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100 dark:divide-gray-800">
                      {pettyFundAudits.map((a) => (
                        <tr key={a.id} className="hover:bg-gray-50/50 dark:hover:bg-slate-800/40">
                          <td className="p-2.5 font-mono text-gray-500">{formatDateTime(a.fecha)}</td>
                          <td className="p-2.5 font-bold text-gray-800 dark:text-gray-200">{a.auditado_por_nombre || "Admin"}</td>
                          <td className="p-2.5 text-right font-mono">{formatPYG(a.monto_esperado_pyg)}</td>
                          <td className="p-2.5 text-right font-mono font-bold text-emerald-500">{formatPYG(a.monto_contado_pyg)}</td>
                          <td className="p-2.5 text-right font-mono font-bold">
                            {a.diferencia_pyg === 0 ? "0" : formatPYG(a.diferencia_pyg)}
                          </td>
                          <td className="p-2.5">
                            <span className={`px-2 py-0.5 rounded-full text-[10px] font-black ${
                              a.resultado === "cuadrado"
                                ? "bg-emerald-500/20 text-emerald-400"
                                : a.resultado === "sobrante"
                                ? "bg-blue-500/20 text-blue-400"
                                : "bg-rose-500/20 text-rose-400"
                            }`}>
                              {a.resultado.toUpperCase()}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="shrink-0 p-4 bg-slate-50 dark:bg-slate-900 border-t border-gray-100 dark:border-gray-800 flex justify-end">
              <button
                type="button"
                onClick={() => setShowPettyAuditsModal(false)}
                className="btn-outline text-xs"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 💼 MODAL: ASIGNAR FONDO INICIAL A CAJERA */}
      {showAssignCashierModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="card max-w-md w-full max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-2xl animate-fade-in-up">
            <div className="shrink-0 p-5 border-b border-gray-100 dark:border-gray-800 flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-indigo-500/20 text-indigo-500 rounded-xl">
                  <Wallet className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-black text-sm text-gray-900 dark:text-white">
                    Asignación de Fondo Fijo a Cajera
                  </h3>
                  <p className="text-[11px] text-gray-400">
                    Entrega de efectivo bajo responsabilidad personal de la cajera
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowAssignCashierModal(false)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
              <div>
                <label className="input-label font-bold">Colaboradora / Cajera *</label>
                <select
                  className="input-field text-xs font-bold"
                  value={assignUserId}
                  onChange={(e) => setAssignUserId(e.target.value)}
                >
                  <option value="">Seleccione una colaboradora...</option>
                  {tenantUsers
                    .filter((u) => u.activo)
                    .map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.nombre} ({u.rol || "cajero"})
                      </option>
                    ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="input-label font-bold">Fondo en Guaraníes (PYG)</label>
                  <CurrencyInput
                    value={assignPyg}
                    onChangeValue={(num) => setAssignPyg(String(num))}
                    placeholder="500000"
                    currency="PYG"
                    className="input-field font-bold font-mono text-sm"
                  />
                  <span className="text-[10px] text-gray-400">Default: 500.000</span>
                </div>
                <div>
                  <label className="input-label font-bold">Fondo en Reales (R$)</label>
                  <CurrencyInput
                    value={assignBrl}
                    onChangeValue={(num) => setAssignBrl(String(num))}
                    placeholder="300"
                    currency="BRL"
                    className="input-field font-bold font-mono text-sm text-teal-500"
                  />
                  <span className="text-[10px] text-gray-400">Default: R$ 300,00</span>
                </div>
              </div>

              <div className="p-3 bg-slate-50 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700 space-y-1">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={assignDebitar}
                    onChange={(e) => setAssignDebitar(e.target.checked)}
                    className="rounded text-indigo-600"
                  />
                  <span className="font-bold text-gray-800 dark:text-gray-200 text-xs">
                    Debitar efectivo de Bóveda Central
                  </span>
                </label>
                <p className="text-[11px] text-gray-400 pl-5">
                  Genera la salida de fondos de la recaudación corriente de Bóveda Central.
                </p>
              </div>

              <div>
                <label className="input-label font-bold">Observaciones</label>
                <textarea
                  className="input-field text-xs resize-none"
                  rows={2}
                  value={assignObs}
                  onChange={(e) => setAssignObs(e.target.value)}
                  placeholder="Ej: Fondo inicial para cambio de gaveta..."
                />
              </div>
            </div>

            <div className="shrink-0 p-4 bg-slate-50 dark:bg-slate-900 border-t border-gray-100 dark:border-gray-800 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowAssignCashierModal(false)}
                className="btn-outline text-xs"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleConfirmAssignCashier}
                disabled={assignLoading}
                className="btn-primary !bg-indigo-600 hover:!bg-indigo-500 text-xs flex items-center gap-1.5 font-bold shadow-md"
              >
                {assignLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                <span>Confirmar Asignación</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ↩️ MODAL: DEVOLVER FONDO DE CAJERA */}
      {showReturnCashierModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="card max-w-md w-full max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-2xl animate-fade-in-up">
            <div className="shrink-0 p-5 border-b border-gray-100 dark:border-gray-800 flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-rose-500/20 text-rose-500 rounded-xl">
                  <RotateCcw className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-black text-sm text-gray-900 dark:text-white">
                    Devolución de Fondo Inicial
                  </h3>
                  <p className="text-[11px] text-gray-400">
                    Cajera: {showReturnCashierModal.cajero_nombre}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowReturnCashierModal(null)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="input-label font-bold">Devolución Guaraníes (PYG)</label>
                  <CurrencyInput
                    value={returnPyg}
                    onChangeValue={(num) => setReturnPyg(String(num))}
                    currency="PYG"
                    className="input-field font-bold font-mono text-sm"
                  />
                </div>
                <div>
                  <label className="input-label font-bold">Devolución Reales (R$)</label>
                  <CurrencyInput
                    value={returnBrl}
                    onChangeValue={(num) => setReturnBrl(String(num))}
                    currency="BRL"
                    className="input-field font-bold font-mono text-sm text-teal-500"
                  />
                </div>
              </div>

              <div className="space-y-2 p-3 bg-slate-50 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={returnIngresar}
                    onChange={(e) => setReturnIngresar(e.target.checked)}
                    className="rounded text-rose-600"
                  />
                  <span className="font-bold text-gray-800 dark:text-gray-200 text-xs">
                    Reingresar efectivo a Bóveda Central
                  </span>
                </label>
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={returnDesactivar}
                    onChange={(e) => setReturnDesactivar(e.target.checked)}
                    className="rounded text-rose-600"
                  />
                  <span className="font-bold text-gray-800 dark:text-gray-200 text-xs">
                    Marcar asignación como Inactiva (Cajera sin fondo)
                  </span>
                </label>
              </div>

              <div>
                <label className="input-label font-bold">Observaciones</label>
                <textarea
                  className="input-field text-xs resize-none"
                  rows={2}
                  value={returnObs}
                  onChange={(e) => setReturnObs(e.target.value)}
                  placeholder="Ej: Devolución por finalización de contrato o rotación de puesto..."
                />
              </div>
            </div>

            <div className="shrink-0 p-4 bg-slate-50 dark:bg-slate-900 border-t border-gray-100 dark:border-gray-800 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowReturnCashierModal(null)}
                className="btn-outline text-xs"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleConfirmReturnCashier}
                disabled={returnLoading}
                className="btn-primary !bg-rose-600 hover:!bg-rose-500 text-xs flex items-center gap-1.5 font-bold shadow-md"
              >
                {returnLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                <span>Confirmar Reingreso a Bóveda</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 💱 MODAL: CANJE DE DIVISAS / TRANSFERENCIA ENTRE BÓVEDAS */}
      {showExchangeModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm z-50 flex items-center justify-center p-4 animate-fade-in">
          <div className="card max-w-lg w-full max-h-[90vh] flex flex-col overflow-hidden rounded-3xl shadow-2xl border border-teal-500/30 bg-white dark:bg-slate-900">
            {/* Header Shrink-0 */}
            <div className="shrink-0 p-5 border-b border-gray-100 dark:border-gray-800 flex items-center justify-between bg-gradient-to-r from-teal-500/10 via-emerald-500/10 to-transparent">
              <div className="flex items-center gap-3">
                <div className="p-2.5 bg-gradient-to-tr from-teal-600 to-emerald-500 text-white rounded-2xl shadow-md shadow-emerald-600/20">
                  <ArrowLeftRight className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-black text-sm text-gray-900 dark:text-white flex items-center gap-2">
                    Canje de Divisas en Bóveda Central
                  </h3>
                  <p className="text-[11px] text-gray-400">
                    Traspaso entre saldos declarando cotización pactada
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowExchangeModal(false)}
                className="p-1.5 rounded-xl text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-800 transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Body Overflow-Y-Auto */}
            <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
              {/* 1. Selector de Pares Frecuentes */}
              <div>
                <label className="input-label font-bold mb-1.5 block">Par de Canje / Transferencia</label>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  {[
                    { orig: "BRL" as const, dest: "PYG" as const, label: "🇧🇷 R$ ➔ 🇵🇾 Gs.", cot: 1035 },
                    { orig: "USD" as const, dest: "PYG" as const, label: "🇺🇸 US$ ➔ 🇵🇾 Gs.", cot: 6175 },
                    { orig: "PYG" as const, dest: "BRL" as const, label: "🇵🇾 Gs. ➔ 🇧🇷 R$", cot: 1035 },
                    { orig: "PYG" as const, dest: "USD" as const, label: "🇵🇾 Gs. ➔ 🇺🇸 US$", cot: 6175 },
                  ].map((p) => {
                    const active = exchangeMonedaOrigen === p.orig && exchangeMonedaDestino === p.dest
                    return (
                      <button
                        key={`${p.orig}-${p.dest}`}
                        type="button"
                        onClick={() => handleSelectExchangePair(p.orig, p.dest)}
                        className={`p-2 rounded-xl text-[11px] font-bold border transition text-center flex flex-col items-center justify-center gap-0.5 ${
                          active
                            ? "bg-teal-500/15 border-teal-500 text-teal-600 dark:text-teal-300 ring-2 ring-teal-500/20"
                            : "border-gray-200 dark:border-slate-800 hover:bg-gray-50 dark:hover:bg-slate-800 text-gray-600 dark:text-gray-400"
                        }`}
                      >
                        <span>{p.label}</span>
                      </button>
                    )
                  })}
                </div>
              </div>

              {/* 2. Monto a Retirar (Origen) + Saldo Disponible */}
              <div className="p-4 bg-slate-50 dark:bg-slate-800/60 rounded-2xl border border-gray-100 dark:border-slate-800 space-y-2">
                <div className="flex items-center justify-between">
                  <label className="input-label font-bold flex items-center gap-1.5 !mb-0">
                    <span>Monto a Entregar ({exchangeMonedaOrigen})</span>
                  </label>
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] text-gray-500 dark:text-gray-400">
                      Saldo en Bóveda:{" "}
                      <strong className="text-teal-600 dark:text-teal-400 font-mono">
                        {exchangeMonedaOrigen === "PYG"
                          ? formatPYG(saldoBovedaPYG)
                          : exchangeMonedaOrigen === "BRL"
                          ? formatBRL(saldoBovedaBRL)
                          : formatUSD(saldoBovedaUSD)}
                      </strong>
                    </span>
                    <button
                      type="button"
                      onClick={() => setExchangeMontoOrigen(getSaldoDisponibleOrigen())}
                      className="px-2 py-0.5 text-[10px] bg-teal-500/20 hover:bg-teal-500/30 text-teal-700 dark:text-teal-300 rounded font-bold transition"
                      title="Utilizar el 100% del saldo disponible"
                    >
                      Máx
                    </button>
                  </div>
                </div>

                <CurrencyInput
                  value={exchangeMontoOrigen}
                  onChangeValue={(val) => setExchangeMontoOrigen(val)}
                  currency={exchangeMonedaOrigen}
                  className="w-full text-base font-mono font-bold bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-700 rounded-xl px-3 py-2 text-gray-900 dark:text-white focus:ring-2 focus:ring-teal-500"
                />
              </div>

              {/* 3. Cotización Acordada */}
              <div className="p-4 bg-slate-50 dark:bg-slate-800/60 rounded-2xl border border-gray-100 dark:border-slate-800 space-y-2">
                <div className="flex items-center justify-between">
                  <label className="input-label font-bold !mb-0">
                    Cotización Pactada ({exchangeMonedaOrigen === "USD" || exchangeMonedaDestino === "USD" ? "PYG / USD" : "PYG / BRL"})
                  </label>
                  <span className="text-[10px] text-gray-400">Editable según comprobante</span>
                </div>
                <div className="flex items-center gap-2">
                  <div className="flex-1">
                    <CurrencyInput
                      currency="PYG"
                      allowDecimals={true}
                      value={exchangeCotizacion || ""}
                      onChangeValue={(num) => setExchangeCotizacion(num)}
                      placeholder="Ej: 1.035"
                      className="input-field font-mono font-bold text-sm"
                    />
                  </div>
                  <div className="flex gap-1 shrink-0">
                    {exchangeMonedaOrigen === "USD" || exchangeMonedaDestino === "USD" ? (
                      <>
                        <button
                          type="button"
                          onClick={() => setExchangeCotizacion(6175)}
                          className="px-2 py-1.5 rounded-lg border border-gray-200 dark:border-slate-700 text-[10px] font-bold hover:bg-gray-100 dark:hover:bg-slate-700"
                        >
                          6.175
                        </button>
                        <button
                          type="button"
                          onClick={() => setExchangeCotizacion(6200)}
                          className="px-2 py-1.5 rounded-lg border border-gray-200 dark:border-slate-700 text-[10px] font-bold hover:bg-gray-100 dark:hover:bg-slate-700"
                        >
                          6.200
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => setExchangeCotizacion(1035)}
                          className="px-2 py-1.5 rounded-lg border border-gray-200 dark:border-slate-700 text-[10px] font-bold hover:bg-gray-100 dark:hover:bg-slate-700"
                        >
                          1.035
                        </button>
                        <button
                          type="button"
                          onClick={() => setExchangeCotizacion(1040)}
                          className="px-2 py-1.5 rounded-lg border border-gray-200 dark:border-slate-700 text-[10px] font-bold hover:bg-gray-100 dark:hover:bg-slate-700"
                        >
                          1.040
                        </button>
                      </>
                    )}
                  </div>
                </div>
              </div>

              {/* 4. Contravalor Resultante a Recibir (Destino) */}
              <div className="p-4 bg-gradient-to-br from-emerald-500/15 via-teal-500/10 to-slate-900/40 rounded-2xl border border-emerald-500/30 space-y-1.5">
                <div className="flex items-center justify-between text-emerald-700 dark:text-emerald-300 font-extrabold">
                  <span className="flex items-center gap-1.5 text-xs">
                    <ArrowDownRight className="w-4 h-4 text-emerald-500" />
                    Contravalor a Ingresar en Bóveda ({exchangeMonedaDestino})
                  </span>
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/20 text-emerald-400 font-mono">
                    Resultado Automático
                  </span>
                </div>
                <p className="text-2xl font-black font-mono text-emerald-600 dark:text-emerald-400">
                  {exchangeMonedaDestino === "PYG"
                    ? formatPYG(exchangeMontoDestino)
                    : exchangeMonedaDestino === "BRL"
                    ? formatBRL(exchangeMontoDestino)
                    : formatUSD(exchangeMontoDestino)}
                </p>
                <p className="text-[11px] text-gray-500 dark:text-gray-400">
                  {exchangeMontoOrigen > 0
                    ? `Equivalente exacto por ${exchangeMontoOrigen.toLocaleString("es-PY")} ${exchangeMonedaOrigen} a cotización ${exchangeCotizacion.toLocaleString("es-PY")}`
                    : "Ingrese el monto de origen para calcular el contravalor"}
                </p>
              </div>

              {/* 5. Entidad / Casa de Cambios */}
              <div>
                <label className="input-label font-bold mb-1 block">Entidad / Casa de Cambios / Motivo</label>
                <div className="flex gap-2 mb-2 flex-wrap">
                  {["Cambios Chaco", "MaxiCambios", "Mundial Cambios", "Canje Interno"].map((ent) => (
                    <button
                      key={ent}
                      type="button"
                      onClick={() => setExchangeEntidad(ent)}
                      className={`px-2.5 py-1 rounded-lg text-[10px] font-bold border transition ${
                        exchangeEntidad === ent
                          ? "bg-teal-500/15 border-teal-500 text-teal-600 dark:text-teal-300"
                          : "border-gray-200 dark:border-slate-800 text-gray-500 hover:bg-gray-100 dark:hover:bg-slate-800"
                      }`}
                    >
                      {ent}
                    </button>
                  ))}
                </div>
                <input
                  type="text"
                  className="input-field text-xs"
                  value={exchangeEntidad}
                  onChange={(e) => setExchangeEntidad(e.target.value)}
                  placeholder="Ej: Cambios Chaco Boleta #12345..."
                />
              </div>

              {/* 6. Observaciones */}
              <div>
                <label className="input-label font-bold mb-1 block">Observaciones Adicionales (Opcional)</label>
                <textarea
                  className="input-field text-xs resize-none"
                  rows={2}
                  value={exchangeObs}
                  onChange={(e) => setExchangeObs(e.target.value)}
                  placeholder="Ej: Cambio de billetes de 100 R$ por guaraníes para cobertura de proveedores..."
                />
              </div>

              {/* 7. Impacto Proyectado en Bóveda */}
              <div className="p-3 bg-gray-50 dark:bg-slate-800/40 rounded-xl border border-gray-100 dark:border-slate-800 grid grid-cols-2 gap-3 text-[11px]">
                <div>
                  <span className="text-gray-400 block">Saldo {exchangeMonedaOrigen} Proyectado:</span>
                  <span className="font-mono font-bold text-gray-700 dark:text-gray-300">
                    {exchangeMonedaOrigen === "PYG"
                      ? formatPYG(Math.max(0, saldoBovedaPYG - exchangeMontoOrigen))
                      : exchangeMonedaOrigen === "BRL"
                      ? formatBRL(Math.max(0, saldoBovedaBRL - exchangeMontoOrigen))
                      : formatUSD(Math.max(0, saldoBovedaUSD - exchangeMontoOrigen))}
                  </span>
                </div>
                <div>
                  <span className="text-gray-400 block">Saldo {exchangeMonedaDestino} Proyectado:</span>
                  <span className="font-mono font-bold text-emerald-600 dark:text-emerald-400">
                    {exchangeMonedaDestino === "PYG"
                      ? formatPYG(saldoBovedaPYG + exchangeMontoDestino)
                      : exchangeMonedaDestino === "BRL"
                      ? formatBRL(saldoBovedaBRL + exchangeMontoDestino)
                      : formatUSD(saldoBovedaUSD + exchangeMontoDestino)}
                  </span>
                </div>
              </div>
            </div>

            {/* Footer Shrink-0 */}
            <div className="shrink-0 p-4 bg-slate-50 dark:bg-slate-900 border-t border-gray-100 dark:border-gray-800 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowExchangeModal(false)}
                className="btn-outline text-xs"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleConfirmExchange}
                disabled={
                  exchangeLoading ||
                  exchangeMontoOrigen <= 0 ||
                  exchangeMontoOrigen > getSaldoDisponibleOrigen() ||
                  exchangeCotizacion <= 0
                }
                className="btn-primary !bg-emerald-600 hover:!bg-emerald-500 disabled:opacity-50 text-xs flex items-center gap-1.5 font-bold shadow-md"
              >
                {exchangeLoading ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <ArrowLeftRight className="w-3.5 h-3.5" />
                )}
                <span>Confirmar Canje de Divisas</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
