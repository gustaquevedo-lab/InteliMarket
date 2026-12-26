import { useState, useEffect, useCallback, useMemo } from "react"
import {
  CreditCard, Search, Plus, Filter, Download, Eye, CheckCircle2,
  XCircle, AlertTriangle, Clock, Calendar, RefreshCw, Loader2,
  Building2, Landmark, User, FileText, ArrowUpRight, ArrowDownLeft, ShieldCheck,
  Check, X, FileSpreadsheet, History, Info, Sparkles, DollarSign, Receipt, Ban,
  ArrowUp, ArrowDown, ArrowUpDown, Printer, Edit3, RotateCcw
} from "lucide-react"
import { api } from "../../api"
import { useAuth } from "../../context/AuthContext"
import { useToast } from "../../context/ToastContext"
import { formatPYG, formatDate, formatCurrency, getTodayAsuncion, getAsuncionDateStr } from "../../utils/format"
import CurrencyInput from "../../components/CurrencyInput"
import SupplierSearchInput from "../../components/SupplierSearchInput"
import ImprimirChequeContinentalModal from "./ImprimirChequeContinentalModal"

type ChequeTab = "cartera" | "recibidos" | "emitidos" | "depositados" | "rechazados" | "dashboard"
type ChequeTipo = "recibido" | "emitido"

const BANCOS_PARAGUAY = [
  "BANCO ITAÚ PARAGUAY", "BANCO CONTINENTAL", "BANCO GNB PARAGUAY",
  "BANCO ATLAS", "BANCOP", "BANCO SUDAMERIS", "BANCO BASA",
  "BANCO FAMILIAR", "BANCO INTERFISA", "BANCO NACIONAL DE FOMENTO (BNF)",
  "SOLAR BANCO", "UENO BANK", "ZETA BANCO"
]

const statusConfig: Record<string, { label: string; bg: string; text: string; border: string }> = {
  en_cartera: { label: "En Cartera", bg: "bg-blue-50 dark:bg-blue-950/40", text: "text-blue-700 dark:text-blue-300", border: "border-blue-200 dark:border-blue-900/50" },
  depositado: { label: "Depositado / En Compensación", bg: "bg-amber-50 dark:bg-amber-950/40", text: "text-amber-700 dark:text-amber-300", border: "border-amber-200 dark:border-amber-900/50" },
  cobrado: { label: "Cobrado / Efectivizado", bg: "bg-emerald-50 dark:bg-emerald-950/40", text: "text-emerald-700 dark:text-emerald-300", border: "border-emerald-200 dark:border-emerald-900/50" },
  entregado: { label: "Entregado a Proveedor", bg: "bg-purple-50 dark:bg-purple-950/40", text: "text-purple-700 dark:text-purple-300", border: "border-purple-200 dark:border-purple-900/50" },
  rechazado: { label: "Rechazado / Sin Fondos", bg: "bg-red-50 dark:bg-red-950/40", text: "text-red-700 dark:text-red-300", border: "border-red-200 dark:border-red-900/50" },
  anulado: { label: "Anulado", bg: "bg-gray-100 dark:bg-slate-800", text: "text-gray-600 dark:text-gray-400", border: "border-gray-200 dark:border-slate-700" },
}

export default function ChequesPage() {
  const toast = useToast()
  const [tab, setTab] = useState<ChequeTab>("dashboard")
  const [loading, setLoading] = useState(true)

  // Datos reales
  const [cheques, setCheques] = useState<any[]>([])
  const [suppliers, setSuppliers] = useState<any[]>([])
  const [bankAccounts, setBankAccounts] = useState<any[]>([])

  // Filtros
  const [search, setSearch] = useState("")
  const [filterBanco, setFilterBanco] = useState("all")
  const [filterEstado, setFilterEstado] = useState("all")
  const [filterTipo, setFilterTipo] = useState<string>("all")
  const [fechaDesde, setFechaDesde] = useState<string>("")
  const [fechaHasta, setFechaHasta] = useState<string>(() => getTodayAsuncion())
  const [fechaCampo, setFechaCampo] = useState<"emision" | "pago">("emision")

  // Modal Nuevo Cheque
  const [showModal, setShowModal] = useState(false)
  const [saving, setSaving] = useState(false)
  const [form, setForm] = useState({
    numero: "",
    banco_emisor: BANCOS_PARAGUAY[0],
    bank_account_id: "",
    beneficiario: "",
    supplier_id: "",
    monto: "",
    moneda: "PYG",
    fecha_emision: getTodayAsuncion(),
    fecha_pago: getTodayAsuncion(),
    fecha_entrega: "",
    tipo: "emitido",
    diferido: false,
    cruzado: true,
    no_a_la_orden: false,
    observaciones: "",
    clasificacion_pasivo: "comercial",
  })

  // Modal Historial
  const [selectedCheque, setSelectedCheque] = useState<any>(null)
  const [historial, setHistorial] = useState<any[]>([])
  const [loadingHistorial, setLoadingHistorial] = useState(false)

  // Modal Anulación
  const [chequeAAnular, setChequeAAnular] = useState<any>(null)
  const [motivoAnulacion, setMotivoAnulacion] = useState("")
  const [anulando, setAnulando] = useState(false)

  // Modal Rechazo & Imputación de Costos
  const [chequeARechazar, setChequeARechazar] = useState<any>(null)
  const [motivoRechazo, setMotivoRechazo] = useState("Falta de fondos suficientes")

  // Modal Impresión Cheque Continental (Epson LX-300+ ESC/P)
  const [showPrintModal, setShowPrintModal] = useState(false)
  const [chequeAImprimir, setChequeAImprimir] = useState<any | null>(null)
  const [otroMotivo, setOtroMotivo] = useState("")
  const [imputarCosto, setImputarCosto] = useState(false)
  const [costoRechazo, setCostoRechazo] = useState("")
  const [cuentaRechazoId, setCuentaRechazoId] = useState("")
  const [notasRechazo, setNotasRechazo] = useState("")
  const [rechazando, setRechazando] = useState(false)

  // Modal Edición Completa de Cheque (N°, Fechas, Monto, Estado, etc.)
  const [chequeAEditar, setChequeAEditar] = useState<any | null>(null)
  const [savingEdit, setSavingEdit] = useState(false)

  // Modal Depósito / Efectivización de Cheque Recibido
  const [chequeADepositar, setChequeADepositar] = useState<any | null>(null)
  const [depositoModo, setDepositoModo] = useState<"depositado" | "cobrado">("depositado")
  const [depositoBankId, setDepositoBankId] = useState("")
  const [depositoBoleta, setDepositoBoleta] = useState("")
  const [depositoFecha, setDepositoFecha] = useState(() => getTodayAsuncion())
  const [depositando, setDepositando] = useState(false)
  const [editForm, setEditForm] = useState({
    numero: "",
    banco_emisor: BANCOS_PARAGUAY[0],
    bank_account_id: "",
    beneficiario: "",
    supplier_id: "",
    monto: "",
    moneda: "PYG",
    fecha_emision: getTodayAsuncion(),
    fecha_pago: getTodayAsuncion(),
    fecha_entrega: "",
    tipo: "emitido",
    diferido: false,
    estado: "pendiente",
    concepto: "",
    notas: "",
    clasificacion_pasivo: "comercial",
  })

  // Modal Reversión Rápida de Compensación (Cheques cobrados que aún no compensaron)
  const [chequeARevertir, setChequeARevertir] = useState<any | null>(null)
  const [estadoDestinoReversion, setEstadoDestinoReversion] = useState<string>("entregado")
  const [motivoReversion, setMotivoReversion] = useState<string>("")
  const [revertiendo, setRevertiendo] = useState<boolean>(false)

  // Filtro rápido de cronograma de vencimiento diferidos
  const [filtroVencimiento, setFiltroVencimiento] = useState<string>("all")

  // Ordenamiento interactivo (Estándar: Vencimiento de más recientes a más antiguos)
  type SortField = "fecha_vencimiento" | "fecha_emision" | "monto" | "numero" | "beneficiario"
  type SortOrder = "asc" | "desc"
  const [sortField, setSortField] = useState<SortField>("fecha_vencimiento")
  const [sortOrder, setSortOrder] = useState<SortOrder>("desc")

  const handleToggleSort = (field: SortField) => {
    if (sortField === field) {
      setSortOrder(prev => prev === "desc" ? "asc" : "desc")
    } else {
      setSortField(field)
      setSortOrder(field === "fecha_vencimiento" || field === "fecha_emision" || field === "monto" ? "desc" : "asc")
    }
  }

  const loadData = useCallback(async () => {
    setLoading(true)
    try {
      const [chqRes, supRes, bnkRes] = await Promise.allSettled([
        api.cheques.list({ limit: 5000 } as any),
        api.purchases.listSuppliers(),
        api.financial.banks.list(),
      ])

      if (chqRes.status === "fulfilled" && Array.isArray(chqRes.value)) setCheques(chqRes.value)
      if (supRes.status === "fulfilled" && Array.isArray(supRes.value)) setSuppliers(supRes.value)
      if (bnkRes.status === "fulfilled" && Array.isArray(bnkRes.value)) setBankAccounts(bnkRes.value)
    } catch (e: any) {
      toast.error("Error al cargar cartera de cheques", e.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { loadData() }, [loadData])

  const supplierMap = useMemo(() => {
    const map: Record<string, string> = {}
    suppliers.forEach((s: any) => { map[s.id] = s.razon_social || s.nombre || s.ruc })
    return map
  }, [suppliers])

  // Snapshot de cheques a la fecha de corte (fechaHasta)
  const snapshotCheques = useMemo(() => {
    const todayStr = getTodayAsuncion()
    const isSnap = Boolean(fechaHasta && fechaHasta < todayStr)
    if (!isSnap) return cheques
    return cheques
      .filter(c => {
        const fEmision = String(c.fecha_emision || c.created_at || "").slice(0, 10)
        return !fEmision || fEmision <= fechaHasta
      })
      .map(c => {
        const estado = String(c.estado || "").toLowerCase()
        const fComp = String(c.fecha_cobro_real || c.fecha_pago || "").slice(0, 10)
        if ((estado === "cobrado" || estado === "depositado") && fComp && fComp > fechaHasta) {
          return { ...c, estado: "en_cartera" }
        }
        return c
      })
  }, [cheques, fechaHasta])

  const isChequeEmitido = (c: any) => {
    if (c.tipo === "recibido" || c.tipo_cheque === "recibido") return false
    if (c.tipo === "emitido" || c.tipo_cheque === "emitido") return true
    return Boolean(c.bank_account_id || c.supplier_id)
  }

  // KPIs
  const analytics = useMemo(() => {
    const enCartera = snapshotCheques.filter(c => c.estado === "en_cartera" || c.estado === "pendiente" || c.estado === "entregado")
    const recibidosCartera = snapshotCheques.filter(c => !isChequeEmitido(c) && ["en_cartera", "pendiente", "depositado"].includes(c.estado))
    const depositados = snapshotCheques.filter(c => c.estado === "depositado")
    const cobrados = snapshotCheques.filter(c => c.estado === "cobrado")
    const rechazados = snapshotCheques.filter(c => c.estado === "rechazado")
    const emitidos = snapshotCheques.filter(c => isChequeEmitido(c))

    const montoCartera = enCartera.reduce((s, c) => s + Number(c.monto || 0), 0)
    const montoRecibidosCartera = recibidosCartera.reduce((s, c) => s + Number(c.monto || 0), 0)
    const montoCobrado = cobrados.reduce((s, c) => s + Number(c.monto || 0), 0)
    const montoRechazado = rechazados.reduce((s, c) => s + Number(c.monto || 0), 0)
    const montoEmitidos = emitidos.reduce((s, c) => s + Number(c.monto || 0), 0)

    const tasaRechazo = snapshotCheques.length > 0 ? ((rechazados.length / snapshotCheques.length) * 100).toFixed(1) : "0.0"

    return {
      totalCheques: snapshotCheques.length,
      enCarteraCount: enCartera.length,
      montoCartera,
      recibidosCarteraCount: recibidosCartera.length,
      montoRecibidosCartera,
      depositadosCount: depositados.length,
      cobradosCount: cobrados.length,
      montoCobrado,
      rechazadosCount: rechazados.length,
      montoRechazado,
      emitidosCount: emitidos.length,
      montoEmitidos,
      tasaRechazo
    }
  }, [snapshotCheques])

  // 📅 Cronograma de Compensación de Cheques Diferidos Emitidos
  const cronogramaDiferidos = useMemo(() => {
    const todayStr = fechaHasta || getTodayAsuncion()
    const today = new Date(todayStr + "T00:00:00")

    const buckets = {
      vencidos: { label: "Vencidos (Sin debitar)", count: 0, monto: 0, color: "text-rose-400 bg-rose-950/40 border-rose-800/60" },
      hoy: { label: "Compensan Hoy", count: 0, monto: 0, color: "text-amber-400 bg-amber-950/40 border-amber-800/60" },
      proximos7: { label: "Próximos 7 días", count: 0, monto: 0, color: "text-blue-400 bg-blue-950/40 border-blue-800/60" },
      proximos15: { label: "Próximos 15 días", count: 0, monto: 0, color: "text-indigo-400 bg-indigo-950/40 border-indigo-800/60" },
      proximos30: { label: "Próximos 30 días", count: 0, monto: 0, color: "text-purple-400 bg-purple-950/40 border-purple-800/60" },
      mas30: { label: "Más de 30 días", count: 0, monto: 0, color: "text-emerald-400 bg-emerald-950/40 border-emerald-800/60" },
    }

    snapshotCheques.forEach(c => {
      const esEmitidoActivo = isChequeEmitido(c) &&
        (c.estado === "entregado" || c.estado === "pendiente")
      if (!esEmitidoActivo) return

      const monto = Number(c.monto || 0)
      if (!c.fecha_pago) {
        buckets.hoy.count++
        buckets.hoy.monto += monto
        return
      }
      const fechaPago = new Date(c.fecha_pago + "T00:00:00")
      const diffDays = Math.round((fechaPago.getTime() - today.getTime()) / (1000 * 60 * 60 * 24))

      if (diffDays < 0) {
        buckets.vencidos.count++
        buckets.vencidos.monto += monto
      } else if (diffDays === 0) {
        buckets.hoy.count++
        buckets.hoy.monto += monto
      } else if (diffDays <= 7) {
        buckets.proximos7.count++
        buckets.proximos7.monto += monto
      } else if (diffDays <= 15) {
        buckets.proximos15.count++
        buckets.proximos15.monto += monto
      } else if (diffDays <= 30) {
        buckets.proximos30.count++
        buckets.proximos30.monto += monto
      } else {
        buckets.mas30.count++
        buckets.mas30.monto += monto
      }
    })

    return buckets
  }, [snapshotCheques, fechaHasta])

  const filteredCheques = useMemo(() => {
    return snapshotCheques.filter(c => {
      const fRef = String((fechaCampo === "pago" ? c.fecha_pago : c.fecha_emision) || c.created_at || "").slice(0, 10)
      if (fechaDesde && fRef && fRef < fechaDesde) return false
      if (fechaHasta && fRef && fRef > fechaHasta) return false
      const matchesSearch = !search ||
        (c.numero || "").toLowerCase().includes(search.toLowerCase()) ||
        (c.beneficiario || "").toLowerCase().includes(search.toLowerCase()) ||
        (c.librador_nombre || "").toLowerCase().includes(search.toLowerCase()) ||
        (c.librador_documento || "").toLowerCase().includes(search.toLowerCase()) ||
        (c.concepto || "").toLowerCase().includes(search.toLowerCase()) ||
        (c.banco_emisor || "").toLowerCase().includes(search.toLowerCase()) ||
        (supplierMap[c.supplier_id] || "").toLowerCase().includes(search.toLowerCase())

      const matchesBanco = filterBanco === "all" || c.banco_emisor === filterBanco
      const matchesEstado = filterEstado === "all" || c.estado === filterEstado
      const matchesTipo = filterTipo === "all" || (filterTipo === "emitido" ? isChequeEmitido(c) : !isChequeEmitido(c))

      // Tab matching
      const esRecibido = !isChequeEmitido(c)
      if (tab === "cartera" && !["en_cartera", "pendiente", "entregado"].includes(c.estado)) return false
      if (tab === "recibidos" && !(esRecibido && ["en_cartera", "pendiente", "depositado"].includes(c.estado))) return false
      if (tab === "depositados" && c.estado !== "cobrado" && c.estado !== "depositado") return false
      if (tab === "rechazados" && c.estado !== "rechazado") return false
      if (tab === "emitidos" && !isChequeEmitido(c)) return false

      // Filtro interactivo de Cronograma de Vencimientos
      if (filtroVencimiento !== "all") {
        const esEmitidoActivo = isChequeEmitido(c) &&
          (c.estado === "entregado" || c.estado === "pendiente")
        if (!esEmitidoActivo) return false
        const todayStr = getTodayAsuncion()
        const today = new Date(todayStr + "T00:00:00")
        if (!c.fecha_pago) {
          if (filtroVencimiento !== "hoy") return false
        } else {
          const fechaPago = new Date(c.fecha_pago + "T00:00:00")
          const diffDays = Math.round((fechaPago.getTime() - today.getTime()) / (1000 * 60 * 60 * 24))
          if (filtroVencimiento === "vencidos" && diffDays >= 0) return false
          if (filtroVencimiento === "hoy" && diffDays !== 0) return false
          if (filtroVencimiento === "proximos7" && (diffDays <= 0 || diffDays > 7)) return false
          if (filtroVencimiento === "proximos15" && (diffDays <= 7 || diffDays > 15)) return false
          if (filtroVencimiento === "proximos30" && (diffDays <= 15 || diffDays > 30)) return false
          if (filtroVencimiento === "mas30" && diffDays <= 30) return false
        }
      }

      return matchesSearch && matchesBanco && matchesEstado && matchesTipo
    }).sort((a, b) => {
      let valA: any
      let valB: any

      if (sortField === "fecha_vencimiento") {
        valA = new Date(a.fecha_pago || a.fecha_emision || a.created_at || 0).getTime()
        valB = new Date(b.fecha_pago || b.fecha_emision || b.created_at || 0).getTime()
      } else if (sortField === "fecha_emision") {
        valA = new Date(a.fecha_emision || a.created_at || 0).getTime()
        valB = new Date(b.fecha_emision || b.created_at || 0).getTime()
      } else if (sortField === "monto") {
        valA = Number(a.monto || 0)
        valB = Number(b.monto || 0)
      } else if (sortField === "numero") {
        valA = String(a.numero || "").toLowerCase()
        valB = String(b.numero || "").toLowerCase()
        return sortOrder === "asc" ? valA.localeCompare(valB) : valB.localeCompare(valA)
      } else if (sortField === "beneficiario") {
        valA = String(a.beneficiario || a.supplier_nombre || supplierMap[a.supplier_id] || "").toLowerCase()
        valB = String(b.beneficiario || b.supplier_nombre || supplierMap[b.supplier_id] || "").toLowerCase()
        return sortOrder === "asc" ? valA.localeCompare(valB) : valB.localeCompare(valA)
      } else {
        valA = new Date(a.fecha_pago || a.fecha_emision || 0).getTime()
        valB = new Date(b.fecha_pago || b.fecha_emision || 0).getTime()
      }

      if (valA < valB) return sortOrder === "asc" ? -1 : 1
      if (valA > valB) return sortOrder === "asc" ? 1 : -1
      return 0
    })
  }, [cheques, search, filterBanco, filterEstado, filterTipo, tab, supplierMap, filtroVencimiento, sortField, sortOrder])

  const handleUpdateEstado = async (id: string, nuevoEstado: string, notas?: string) => {
    try {
      await api.cheques.updateEstado(id, { estado: nuevoEstado, notas })
      toast.success("Estado de Cheque Actualizado", `El cheque pasó a estado ${nuevoEstado}.`)
      loadData()
    } catch (e: any) {
      toast.error("Error al actualizar estado", e.message)
    }
  }

  const openDepositoModal = (cheque: any, modo: "depositado" | "cobrado") => {
    const boletaMatch = String(cheque.notas || "").match(/Boleta\s*#([A-Za-z0-9-]+)/i)
    const defaultBank =
      cheque.bank_account_id ||
      bankAccounts.find((b: any) => b.tipo === "corriente" && b.moneda === (cheque.moneda || "PYG"))?.id ||
      bankAccounts[0]?.id ||
      ""
    setChequeADepositar(cheque)
    setDepositoModo(modo)
    setDepositoBankId(defaultBank)
    setDepositoBoleta(boletaMatch ? boletaMatch[1] : "")
    setDepositoFecha(cheque.fecha_deposito ? String(cheque.fecha_deposito).slice(0, 10) : getTodayAsuncion())
  }

  const handleConfirmarDeposito = async () => {
    if (!chequeADepositar || !depositoBankId || !depositoBoleta.trim()) return
    setDepositando(true)
    try {
      await api.cheques.updateEstado(chequeADepositar.id, {
        estado: depositoModo,
        bank_account_id: depositoBankId,
        numero_boleta: depositoBoleta.trim(),
        fecha_deposito: depositoFecha || getTodayAsuncion(),
        notas: depositoModo === "depositado"
          ? `Depositado en banco con Boleta #${depositoBoleta.trim()}`
          : `Efectivizado en banco con Boleta #${depositoBoleta.trim()}`,
      })
      toast.success(
        depositoModo === "depositado" ? "Cheque Depositado" : "Cheque Efectivizado",
        depositoModo === "depositado"
          ? `Cheque #${chequeADepositar.numero} marcado en compensación (Boleta #${depositoBoleta.trim()}).`
          : `Cheque #${chequeADepositar.numero} acreditado en cuenta bancaria (Boleta #${depositoBoleta.trim()}).`
      )
      setChequeADepositar(null)
      loadData()
    } catch (e: any) {
      toast.error("Error al procesar depósito", e.message)
    } finally {
      setDepositando(false)
    }
  }

  const handleEntregar = async (cheque: any) => {
    try {
      await api.cheques.update(cheque.id, {
        estado: "entregado",
        fecha_entrega: getTodayAsuncion(),
      })
      toast.success("Cheque Entregado al Proveedor", `Cheque N° ${cheque.numero} registrado como entregado con fecha de hoy.`)
      loadData()
    } catch (e: any) {
      toast.error("Error al registrar entrega", e.message)
    }
  }

  const handleRechazar = async () => {
    if (!chequeARechazar) return
    const motivoFinal = motivoRechazo === "Otro motivo" ? otroMotivo.trim() : motivoRechazo
    if (!motivoFinal) {
      toast.error("Motivo requerido", "Por favor seleccioná o escribí el motivo de rechazo.")
      return
    }
    const costoNum = imputarCosto ? (Number(costoRechazo) || 0) : 0
    if (imputarCosto && costoNum > 0 && !cuentaRechazoId) {
      toast.error("Cuenta bancaria requerida", "Seleccioná la cuenta bancaria de donde se debitó la comisión de rechazo.")
      return
    }
    setRechazando(true)
    try {
      await api.cheques.updateEstado(chequeARechazar.id, {
        estado: "rechazado",
        motivo_rechazo: motivoFinal,
        costo_rechazo: costoNum > 0 ? costoNum : undefined,
        bank_account_id: (imputarCosto && costoNum > 0) ? cuentaRechazoId : undefined,
        notas: notasRechazo.trim() || undefined,
      })
      toast.success("Cheque Rechazado", `El cheque N° ${chequeARechazar.numero} fue registrado como rechazado.${costoNum > 0 ? ` Se debitó Gs. ${costoNum.toLocaleString("es-PY")} de comisión bancaria.` : ""}`)
      setChequeARechazar(null)
      setMotivoRechazo("Falta de fondos suficientes")
      setOtroMotivo("")
      setImputarCosto(false)
      setCostoRechazo("")
      setCuentaRechazoId("")
      setNotasRechazo("")
      loadData()
    } catch (e: any) {
      toast.error("Error al rechazar cheque", e.message)
    } finally {
      setRechazando(false)
    }
  }

  const handleAnular = async () => {
    if (!chequeAAnular) return
    if (!motivoAnulacion.trim()) {
      toast.error("Motivo requerido", "Ingresá el motivo de anulación antes de confirmar.")
      return
    }
    setAnulando(true)
    try {
      await api.cheques.updateEstado(chequeAAnular.id, { estado: "anulado", notas: motivoAnulacion.trim() })
      toast.success("Cheque Anulado", `El cheque N° ${chequeAAnular.numero} fue anulado correctamente.`)
      setChequeAAnular(null)
      setMotivoAnulacion("")
      loadData()
    } catch (e: any) {
      toast.error("Error al anular cheque", e.message)
    } finally {
      setAnulando(false)
    }
  }

  const handleVerHistorial = async (cheque: any) => {
    setSelectedCheque(cheque)
    setLoadingHistorial(true)
    try {
      const res = await api.cheques.historial(cheque.id)
      setHistorial(Array.isArray(res) ? res : [])
    } catch {
      setHistorial([])
    } finally {
      setLoadingHistorial(false)
    }
  }

  const handleSaveCheque = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!form.numero.trim()) { toast.error("Ingresá el número de cheque", ""); return }
    if (!form.beneficiario.trim()) { toast.error("Ingresá el beneficiario o cliente librador", ""); return }
    if (!form.monto || parseFloat(form.monto) <= 0) { toast.error("Ingresá un monto válido", ""); return }
    if (form.tipo === "emitido" && !form.bank_account_id) { toast.error("Seleccioná la cuenta bancaria emisora", ""); return }
    const selectedAccount = bankAccounts.find((ba: any) => ba.id === form.bank_account_id)
    setSaving(true)
    try {
      await api.cheques.create({
        ...form,
        banco_emisor: form.tipo === "emitido" && selectedAccount?.banco ? selectedAccount.banco : form.banco_emisor,
        numero: form.numero.trim(),
        beneficiario: form.beneficiario.trim(),
        monto: parseFloat(form.monto),
        supplier_id: form.supplier_id || undefined,
        bank_account_id: form.tipo === "emitido" ? (form.bank_account_id || undefined) : undefined,
        fecha_entrega: form.fecha_entrega ? form.fecha_entrega : undefined,
        fecha_pago: form.diferido ? (form.fecha_pago || undefined) : form.fecha_emision,
        concepto: form.observaciones?.trim() || undefined,
        clasificacion_pasivo: form.clasificacion_pasivo || "comercial",
        estado: form.tipo === "emitido" ? "entregado" : "en_cartera",
      })
      toast.success("Cheque Registrado", `El cheque N° ${form.numero} fue guardado correctamente.`)
      setShowModal(false)
      setForm({
        numero: "", banco_emisor: bankAccounts[0]?.banco || BANCOS_PARAGUAY[0], bank_account_id: bankAccounts.length > 0 ? bankAccounts[0].id : "", beneficiario: "",
        supplier_id: "", monto: "", moneda: bankAccounts[0]?.moneda || "PYG", fecha_emision: getTodayAsuncion(),
        fecha_pago: getTodayAsuncion(), fecha_entrega: "", tipo: "emitido",
        diferido: false, cruzado: true, no_a_la_orden: false, observaciones: "", clasificacion_pasivo: "comercial"
      })
      loadData()
    } catch (err: any) {
      toast.error("Error al registrar cheque", err.message)
    } finally {
      setSaving(false)
    }
  }

  const handleAbrirEditar = (c: any) => {
    const esEmitido = isChequeEmitido(c)
    const bancoDetectado = c.banco_emisor || (bankAccounts.find((b: any) => b.id === c.bank_account_id)?.banco || BANCOS_PARAGUAY[0])
    setChequeAEditar(c)
    setEditForm({
      numero: c.numero || "",
      banco_emisor: bancoDetectado,
      bank_account_id: c.bank_account_id || (bankAccounts.length > 0 ? bankAccounts[0].id : ""),
      beneficiario: c.beneficiario || c.supplier_nombre || supplierMap[c.supplier_id] || "",
      supplier_id: c.supplier_id || "",
      monto: String(c.monto || ""),
      moneda: c.moneda || "PYG",
      fecha_emision: c.fecha_emision ? String(c.fecha_emision).slice(0, 10) : getTodayAsuncion(),
      fecha_pago: c.fecha_pago ? String(c.fecha_pago).slice(0, 10) : (c.fecha_emision ? String(c.fecha_emision).slice(0, 10) : getTodayAsuncion()),
      fecha_entrega: c.fecha_entrega ? String(c.fecha_entrega).slice(0, 10) : "",
      tipo: esEmitido ? "emitido" : "recibido",
      diferido: Boolean(c.diferido),
      estado: c.estado || "pendiente",
      concepto: c.observaciones || c.concepto || "",
      notas: "",
      clasificacion_pasivo: c.clasificacion_pasivo || "comercial",
    })
  }

  const handleGuardarEdicion = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!chequeAEditar) return
    if (!editForm.numero.trim()) { toast.error("Ingresá el número de cheque", ""); return }
    if (!editForm.beneficiario.trim()) { toast.error("Ingresá el beneficiario o proveedor", ""); return }
    const montoNum = parseFloat(editForm.monto)
    if (!montoNum || montoNum <= 0) { toast.error("Ingresá un monto válido", ""); return }
    if (editForm.tipo === "emitido" && !editForm.bank_account_id) {
      toast.error("Seleccioná la cuenta bancaria emisora", "")
      return
    }

    setSavingEdit(true)
    try {
      const payload: any = {
        numero: editForm.numero.trim(),
        banco_emisor: editForm.banco_emisor || undefined,
        bank_account_id: editForm.tipo === "emitido" ? (editForm.bank_account_id || undefined) : undefined,
        beneficiario: editForm.beneficiario.trim(),
        supplier_id: editForm.supplier_id || undefined,
        monto: montoNum,
        moneda: editForm.moneda,
        fecha_emision: editForm.fecha_emision,
        fecha_pago: editForm.diferido ? editForm.fecha_pago : (editForm.fecha_pago || editForm.fecha_emision),
        fecha_entrega: editForm.fecha_entrega || undefined,
        diferido: editForm.diferido,
        estado: editForm.estado,
        concepto: editForm.concepto?.trim() || undefined,
        notas: editForm.notas?.trim() || undefined,
        clasificacion_pasivo: editForm.clasificacion_pasivo || "comercial",
      }

      await api.cheques.update(chequeAEditar.id, payload)
      toast.success("Cheque Modificado con Éxito", `El cheque N° ${editForm.numero} fue actualizado correctamente.`)
      setChequeAEditar(null)
      loadData()
    } catch (err: any) {
      toast.error("Error al actualizar cheque", err.message)
    } finally {
      setSavingEdit(false)
    }
  }

  const handleRevertirCompensacion = async () => {
    if (!chequeARevertir) return
    setRevertiendo(true)
    try {
      const notaFinal = motivoReversion.trim() || "Reversión de compensación bancaria: cheque diferido no debitado en banco aún."
      await api.cheques.updateEstado(chequeARevertir.id, {
        estado: estadoDestinoReversion,
        notas: notaFinal,
      })
      toast.success(
        "Compensación Revertida",
        `El cheque N° ${chequeARevertir.numero} volvió a estado '${statusConfig[estadoDestinoReversion]?.label || estadoDestinoReversion}'.`
      )
      setChequeARevertir(null)
      setMotivoReversion("")
      setEstadoDestinoReversion("entregado")
      loadData()
    } catch (err: any) {
      toast.error("Error al revertir compensación", err.message)
    } finally {
      setRevertiendo(false)
    }
  }

  return (
    <div className="space-y-6 animate-fade-in-up pb-16">
      {/* 🌟 LUXURY COMMAND DECK HEADER */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-purple-950/90 text-white p-7 border border-purple-500/20 shadow-2xl shadow-purple-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-purple-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-1/3 -mb-20 w-60 h-60 bg-indigo-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-purple-600 to-indigo-600 border border-purple-400/30 text-white flex items-center justify-center shadow-lg shadow-purple-500/25">
                  <CreditCard className="w-7 h-7" />
                </div>
                <span className="absolute -bottom-1 -right-1 flex h-4 w-4">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-purple-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-4 w-4 bg-purple-500 border-2 border-slate-950"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="text-[10px] font-extrabold tracking-widest text-purple-400 uppercase bg-purple-500/10 px-2.5 py-0.5 rounded-md border border-purple-500/20">
                    FINANZAS & TESORERÍA · CARTERA DE CHEQUES & CLEARING BANCARIO
                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-indigo-500/20 text-indigo-300 border border-indigo-500/30">
                    <span className="w-1.5 h-1.5 rounded-full bg-purple-400 animate-pulse" />
                    {analytics.enCarteraCount} Cheques en Cartera
                  </span>
                </div>
                <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                  Gestión de Cheques & Cartera
                </h1>
                <p className="text-xs text-slate-400 font-medium mt-0.5">
                  Custodia de cheques de clientes, clearing compensador bancario, cheques diferidos a proveedores y control de rechazos
                </p>
              </div>
            </div>

            {/* Micro pills de estado */}
            <div className="flex items-center gap-2.5 pt-1 text-[11px] text-slate-300 flex-wrap">
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono">
                🏢 Extra Supermercado (Central)
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-purple-300">
                💼 {formatPYG(analytics.montoCartera)} en custodia
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-emerald-400">
                ✅ {formatPYG(analytics.montoCobrado)} compensados
              </span>
            </div>
          </div>

          <div className="flex items-center gap-3 self-start lg:self-auto flex-wrap">
            <button
              onClick={loadData}
              disabled={loading}
              className="p-2.5 rounded-xl bg-slate-800/80 hover:bg-slate-750 text-slate-300 hover:text-white border border-slate-700/80 backdrop-blur-md transition shadow-sm"
              title="Actualizar datos en vivo"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin text-purple-400" : ""}`} />
            </button>
            <button
              onClick={() => api.cheques.downloadPdf()}
              className="px-3.5 py-2.5 rounded-xl bg-slate-800/80 hover:bg-slate-750 text-slate-300 hover:text-white border border-slate-700/80 text-xs font-bold transition flex items-center gap-2 shadow-sm"
            >
              <Download className="w-4 h-4 text-rose-400" />
              <span>PDF</span>
            </button>
            <button
              onClick={() => api.cheques.downloadExcel()}
              className="px-3.5 py-2.5 rounded-xl bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-300 hover:text-white border border-emerald-500/30 text-xs font-bold transition flex items-center gap-2 shadow-sm"
            >
              <FileSpreadsheet className="w-4 h-4 text-emerald-400" />
              <span>Excel</span>
            </button>
            <button
              onClick={() => {
                setChequeAImprimir(null)
                setShowPrintModal(true)
              }}
              className="px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-black transition flex items-center gap-2 shadow-lg shadow-emerald-600/25"
              title="Imprimir Cheque Banco Continental en Epson LX-300+ (Formulario Continuo ESC/P)"
            >
              <Printer className="w-4 h-4" />
              <span>Imprimir Cheque</span>
            </button>

            <button
              onClick={() => {
                setForm({
                  numero: "",
                  banco_emisor: bankAccounts[0]?.banco || BANCOS_PARAGUAY[0],
                  bank_account_id: bankAccounts.length > 0 ? bankAccounts[0].id : "",
                  beneficiario: "",
                  supplier_id: "",
                  monto: "",
                  moneda: bankAccounts[0]?.moneda || "PYG",
                  fecha_emision: getTodayAsuncion(),
                  fecha_pago: getTodayAsuncion(),
                  fecha_entrega: "",
                  tipo: "emitido",
                  diferido: false,
                  cruzado: true,
                  no_a_la_orden: false,
                  observaciones: "",
                  clasificacion_pasivo: "comercial",
                })
                setShowModal(true)
              }}
              className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white text-xs font-extrabold transition flex items-center gap-2 shadow-lg shadow-purple-500/25"
            >
              <Plus className="w-4 h-4" />
              <span>Registrar Cheque</span>
            </button>
          </div>
        </div>

        {/* 📊 BARRA DE KPIS EJECUTIVOS */}
        <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-3 mt-6 pt-6 border-t border-slate-800/80">
          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Cheques en Base</span>
              <CreditCard className="w-4 h-4 text-blue-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-blue-300">
              {analytics.totalCheques.toLocaleString("es-PY")}
            </p>
            <p className="text-[11px] text-slate-400">Historial registrado</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Monto en Cartera</span>
              <DollarSign className="w-4 h-4 text-purple-400" />
            </div>
            <p className="text-xl font-black font-mono tracking-tight text-purple-300">
              {formatPYG(analytics.montoCartera)}
            </p>
            <p className="text-[11px] text-purple-300 font-bold">{analytics.enCarteraCount} en custodia</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Total Cobrado</span>
              <CheckCircle2 className="w-4 h-4 text-emerald-400" />
            </div>
            <p className="text-xl font-black font-mono tracking-tight text-emerald-400">
              {formatPYG(analytics.montoCobrado)}
            </p>
            <p className="text-[11px] text-slate-400">{analytics.cobradosCount} compensados</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Emitidos Prov.</span>
              <ArrowUpRight className="w-4 h-4 text-indigo-400" />
            </div>
            <p className="text-xl font-black font-mono tracking-tight text-indigo-300">
              {formatPYG(analytics.montoEmitidos)}
            </p>
            <p className="text-[11px] text-slate-400">{analytics.emitidosCount} diferidos</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Rechazados</span>
              <AlertTriangle className="w-4 h-4 text-rose-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-rose-400">
              {analytics.rechazadosCount}
            </p>
            <p className="text-[11px] text-rose-400 font-mono font-bold">{formatPYG(analytics.montoRechazado)}</p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Tasa Rechazo</span>
              <ShieldCheck className="w-4 h-4 text-amber-400" />
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-amber-400">
              {analytics.tasaRechazo}%
            </p>
            <p className="text-[11px] text-slate-400">Tolerancia &lt; 2%</p>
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
          <select
            value={fechaCampo}
            onChange={e => setFechaCampo(e.target.value as any)}
            className="input-field py-1 px-2 text-xs w-36"
          >
            <option value="emision">Por Emisión</option>
            <option value="pago">Por Vencimiento</option>
          </select>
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
              <CheckCircle2 className="w-3.5 h-3.5" />
              En vivo (al día de hoy)
            </span>
          )}
        </div>
      </div>

      {/* 🧭 NAVEGACIÓN GLASSMORPHISM POR PESTAÑAS */}
      <div className="bg-slate-100 dark:bg-slate-800/80 backdrop-blur-md p-1.5 rounded-2xl border border-slate-200 dark:border-slate-700/80 flex flex-wrap gap-1.5 shadow-sm">
        {[
          { id: "dashboard", label: "Torre de Control", icon: Sparkles },
          { id: "recibidos", label: "Recibidos en Cartera", icon: Receipt, count: analytics.recibidosCarteraCount },
          { id: "cartera", label: "Diferidos en Cartera", icon: CreditCard, count: analytics.enCarteraCount },
          { id: "depositados", label: "Cobrados / Compensados", icon: CheckCircle2, count: analytics.cobradosCount },
          { id: "emitidos", label: "Emitidos a Proveedores", icon: Building2, count: analytics.emitidosCount },
          { id: "rechazados", label: "Rechazados / En Mora", icon: AlertTriangle, count: analytics.rechazadosCount },
        ].map((t) => {
          const Icon = t.icon
          const active = tab === t.id
          return (
            <button
              key={t.id}
              onClick={() => setTab(t.id as ChequeTab)}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold whitespace-nowrap transition-all ${
                active
                  ? "bg-white dark:bg-slate-900 text-purple-600 dark:text-purple-400 shadow-sm ring-1 ring-slate-200 dark:ring-slate-700 font-extrabold"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-white/50 dark:hover:bg-slate-800"
              }`}
            >
              <Icon className="w-4 h-4" />
              <span>{t.label}</span>
              {t.count !== undefined && t.count > 0 && (
                <span className={`px-1.5 py-0.5 rounded-full text-[10px] font-extrabold ${
                  active ? "bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300" : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300"
                }`}>
                  {t.count}
                </span>
              )}
            </button>
          )
        })}
      </div>

      {/* 📅 CRONOGRAMA DE PREVISIÓN DE COMPENSACIÓN (CHEQUES DIFERIDOS EMITIDOS) */}
      {(tab === "dashboard" || tab === "emitidos") && (
        <div className="card p-4 bg-slate-900 border border-slate-800 rounded-2xl space-y-3">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-2">
              <Calendar className="w-4 h-4 text-purple-400" />
              <h2 className="text-xs font-black uppercase tracking-wider text-slate-200">
                Previsión de Compensación · Cheques Diferidos Emitidos
              </h2>
              <span className="text-[10px] text-slate-400">
                (Vencimientos de cheques pendientes y entregados a proveedores)
              </span>
            </div>
            {filtroVencimiento !== "all" && (
              <button
                type="button"
                onClick={() => setFiltroVencimiento("all")}
                className="text-[10px] font-bold text-purple-400 hover:text-purple-300 underline"
              >
                Limpiar filtro de vencimiento (Ver todos)
              </button>
            )}
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
            {[
              { id: "vencidos", ...cronogramaDiferidos.vencidos },
              { id: "hoy", ...cronogramaDiferidos.hoy },
              { id: "proximos7", ...cronogramaDiferidos.proximos7 },
              { id: "proximos15", ...cronogramaDiferidos.proximos15 },
              { id: "proximos30", ...cronogramaDiferidos.proximos30 },
              { id: "mas30", ...cronogramaDiferidos.mas30 },
            ].map(b => {
              const active = filtroVencimiento === b.id
              return (
                <button
                  key={b.id}
                  type="button"
                  onClick={() => setFiltroVencimiento(active ? "all" : b.id)}
                  className={`p-3 rounded-xl border text-left transition-all ${b.color} ${
                    active ? "ring-2 ring-white scale-[1.02] shadow-lg" : "hover:brightness-110 opacity-90 hover:opacity-100"
                  }`}
                >
                  <p className="text-[10px] font-black uppercase tracking-wider">{b.label}</p>
                  <p className="text-sm font-black font-mono mt-1 text-white">
                    {formatPYG(b.monto)}
                  </p>
                  <p className="text-[10px] opacity-80 mt-0.5">
                    {b.count} {b.count === 1 ? "cheque" : "cheques"}
                  </p>
                </button>
              )
            })}
          </div>
        </div>
      )}

      {/* FILTROS Y BUSCADOR */}
      <div className="card p-3 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl flex items-center gap-3 flex-wrap text-xs">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
          <input type="text" value={search} onChange={e => setSearch(e.target.value)} placeholder="Buscar por número, beneficiario, proveedor o banco..." className="input text-xs pl-8 w-full" />
        </div>
        <select value={filterBanco} onChange={e => setFilterBanco(e.target.value)} className="input text-xs w-auto">
          <option value="all">Todos los Bancos</option>
          {BANCOS_PARAGUAY.map(b => <option key={b} value={b}>{b}</option>)}
        </select>
        <select value={filterEstado} onChange={e => setFilterEstado(e.target.value)} className="input text-xs w-auto">
          <option value="all">Todos los Estados</option>
          <option value="en_cartera">En Cartera</option>
          <option value="depositado">Depositado</option>
          <option value="cobrado">Cobrado</option>
          <option value="entregado">Entregado</option>
          <option value="rechazado">Rechazado</option>
          <option value="anulado">Anulado</option>
        </select>
        <select value={filterTipo} onChange={e => setFilterTipo(e.target.value)} className="input text-xs w-auto">
          <option value="all">Todos los Tipos</option>
          <option value="recibido">Recibidos de Clientes</option>
          <option value="emitido">Emitidos a Proveedores</option>
        </select>
      </div>

      {/* TABLA PRINCIPAL DE CHEQUES */}
      <div className="card bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl shadow-xs overflow-hidden">
        {loading ? (
          <div className="flex items-center justify-center py-16 text-gray-400 text-xs gap-2">
            <Loader2 className="w-5 h-5 animate-spin" /> Cargando {cheques.length || "..."} cheques de tesorería...
          </div>
        ) : filteredCheques.length === 0 ? (
          <div className="text-center py-16 text-gray-400 text-xs">
            <CreditCard className="w-10 h-10 mx-auto mb-3 opacity-40" />
            <p className="font-bold text-sm text-gray-600 dark:text-gray-300">No se encontraron cheques con los filtros seleccionados</p>
            <p className="mt-1">Probá cambiando los criterios de búsqueda o registrá un nuevo cheque.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs min-w-[850px]">
              <thead className="bg-gray-50 dark:bg-slate-800/60 text-gray-500 font-bold uppercase text-[10px] border-b border-gray-100 dark:border-slate-800 select-none">
                <tr>
                  <th
                    onClick={() => handleToggleSort("numero")}
                    className="p-3.5 text-left cursor-pointer hover:text-slate-900 dark:hover:text-white transition group"
                    title="Ordenar por N° de Cheque"
                  >
                    <div className="flex items-center gap-1">
                      <span>N° Cheque / Banco</span>
                      {sortField === "numero" ? (
                        sortOrder === "asc" ? <ArrowUp className="w-3 h-3 text-rose-500" /> : <ArrowDown className="w-3 h-3 text-rose-500" />
                      ) : (
                        <ArrowUpDown className="w-3 h-3 opacity-0 group-hover:opacity-60 transition" />
                      )}
                    </div>
                  </th>
                  <th
                    onClick={() => handleToggleSort("beneficiario")}
                    className="p-3.5 text-left cursor-pointer hover:text-slate-900 dark:hover:text-white transition group"
                    title="Ordenar por Beneficiario o Proveedor"
                  >
                    <div className="flex items-center gap-1">
                      <span>Beneficiario / Proveedor</span>
                      {sortField === "beneficiario" ? (
                        sortOrder === "asc" ? <ArrowUp className="w-3 h-3 text-rose-500" /> : <ArrowDown className="w-3 h-3 text-rose-500" />
                      ) : (
                        <ArrowUpDown className="w-3 h-3 opacity-0 group-hover:opacity-60 transition" />
                      )}
                    </div>
                  </th>
                  <th
                    onClick={() => handleToggleSort("fecha_vencimiento")}
                    className={`p-3.5 text-left cursor-pointer hover:text-slate-900 dark:hover:text-white transition group ${
                      sortField === "fecha_vencimiento" ? "bg-rose-500/10 dark:bg-rose-500/15" : ""
                    }`}
                    title="Clic para ordenar por Fecha de Vencimiento / Cobro (Más recientes a más antiguos)"
                  >
                    <div className="flex items-center gap-1.5">
                      <span className={sortField === "fecha_vencimiento" ? "text-rose-600 dark:text-rose-400 font-black" : ""}>
                        Emisión & Vencimiento
                      </span>
                      {sortField === "fecha_vencimiento" ? (
                        sortOrder === "desc" ? (
                          <span className="flex items-center text-[9px] font-black text-rose-600 dark:text-rose-400 gap-0.5 bg-rose-500/20 px-1 py-0.2 rounded">
                            <ArrowDown className="w-3 h-3" /> Recientes
                          </span>
                        ) : (
                          <span className="flex items-center text-[9px] font-black text-rose-600 dark:text-rose-400 gap-0.5 bg-rose-500/20 px-1 py-0.2 rounded">
                            <ArrowUp className="w-3 h-3" /> Antiguos
                          </span>
                        )
                      ) : (
                        <ArrowUpDown className="w-3 h-3 opacity-40 group-hover:opacity-100 transition" />
                      )}
                    </div>
                  </th>
                  <th
                    onClick={() => handleToggleSort("monto")}
                    className="p-3.5 text-right cursor-pointer hover:text-slate-900 dark:hover:text-white transition group"
                    title="Ordenar por Monto del Cheque"
                  >
                    <div className="flex items-center justify-end gap-1">
                      <span>Monto</span>
                      {sortField === "monto" ? (
                        sortOrder === "asc" ? <ArrowUp className="w-3 h-3 text-rose-500" /> : <ArrowDown className="w-3 h-3 text-rose-500" />
                      ) : (
                        <ArrowUpDown className="w-3 h-3 opacity-0 group-hover:opacity-60 transition" />
                      )}
                    </div>
                  </th>
                  <th className="p-3.5 text-center">Tipo</th>
                  <th className="p-3.5 text-center">Estado</th>
                  <th className="p-3.5 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-slate-800/60">
                {filteredCheques.slice(0, 100).map((c: any) => {
                  const cfg = statusConfig[c.estado] || statusConfig.en_cartera
                  const esEmitido = isChequeEmitido(c)
                  return (
                    <tr key={c.id} className="hover:bg-gray-50/50 dark:hover:bg-slate-800/40 transition">
                      <td className="p-3.5">
                        <p className="font-extrabold text-gray-900 dark:text-white font-mono flex items-center gap-1.5">
                          {c.numero}
                          {c.cruzado && <span className="text-[9px] px-1 py-0.2 bg-gray-200 dark:bg-slate-700 rounded text-gray-600 dark:text-gray-300 font-sans">Cruzado</span>}
                        </p>
                        <p className="text-[10px] text-gray-400 font-semibold">{c.banco_emisor || "Banco Local"}</p>
                      </td>
                      <td className="p-3.5">
                        {!esEmitido && c.librador_nombre ? (
                          <>
                            <p className="font-bold text-gray-800 dark:text-gray-200">{c.librador_nombre}</p>
                            <p className="text-[10px] text-gray-400">
                              {c.librador_documento ? `CI/RUC: ${c.librador_documento}` : ""}
                              {c.concepto ? ` · ${c.concepto}` : ""}
                            </p>
                          </>
                        ) : (
                          <>
                            <p className="font-bold text-gray-800 dark:text-gray-200">{c.beneficiario || c.supplier_nombre || supplierMap[c.supplier_id] || "Al Portador"}</p>
                            {c.supplier_id && <p className="text-[10px] text-gray-400">Prov: {supplierMap[c.supplier_id] || "Registrado"}</p>}
                          </>
                        )}
                      </td>
                      <td className="p-3.5">
                        <p className="font-mono text-gray-700 dark:text-gray-300 font-bold flex items-center gap-1.5 flex-wrap">
                          <span>Pago: {c.fecha_pago ? formatDate(c.fecha_pago) : "Al día"}</span>
                          {c.diferido && (
                            <span className="text-[9px] px-1.5 py-0.2 rounded font-black tracking-wider uppercase bg-amber-100 dark:bg-amber-950/60 text-amber-800 dark:text-amber-300 border border-amber-300 dark:border-amber-700">
                              Diferido
                            </span>
                          )}
                        </p>
                        <p className="text-[10px] text-gray-400">Emisión: {c.fecha_emision ? formatDate(c.fecha_emision) : "—"}</p>
                      </td>
                      <td className="p-3.5 text-right font-mono font-black text-gray-900 dark:text-white text-sm">
                        {formatCurrency(c.monto, c.moneda)}
                      </td>
                      <td className="p-3.5 text-center">
                        <span className={`px-2 py-0.5 rounded-full text-[9px] font-black uppercase ${esEmitido ? "bg-purple-50 text-purple-700 dark:bg-purple-950/40" : "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40"}`}>
                          {esEmitido ? "Emitido" : "Recibido"}
                        </span>
                      </td>
                      <td className="p-3.5 text-center">
                        <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase border ${cfg.bg} ${cfg.text} ${cfg.border}`}>
                          {cfg.label}
                        </span>
                        {c.motivo_rechazo && c.estado === "rechazado" && (
                          <p className="text-[10px] text-red-500 font-medium mt-0.5 max-w-[140px] truncate mx-auto" title={c.motivo_rechazo}>
                            {c.motivo_rechazo}
                          </p>
                        )}
                      </td>
                      <td className="p-3.5 text-right">
                        <div className="flex items-center justify-end gap-1.5 flex-nowrap">
                          {/* IMPRIMIR CHEQUE EN EPSON LX-300+ */}
                          <button
                            onClick={() => {
                              setChequeAImprimir({
                                id: c.id,
                                numero: c.numero,
                                monto: c.monto,
                                beneficiario: c.beneficiario || c.supplier_nombre || supplierMap[c.supplier_id] || "",
                                esDiferido: c.diferido,
                                fechaEmision: c.fecha_emision,
                                fechaPago: c.fecha_pago,
                                cruzado: c.cruzado ?? true,
                                noALaOrden: c.no_a_la_orden ?? true,
                                concepto: c.observaciones || c.concepto || "",
                              })
                              setShowPrintModal(true)
                            }}
                            className="p-1.5 rounded-lg text-emerald-400 hover:text-emerald-200 hover:bg-emerald-950/60 border border-emerald-500/30 transition"
                            title="Imprimir Cheque en Epson LX-300+ (Banco Continental)"
                          >
                            <Printer className="w-3.5 h-3.5" />
                          </button>

                          {/* HISTORIAL (Icon-only sobrio) */}
                          <button
                            onClick={() => handleVerHistorial(c)}
                            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-100 hover:bg-slate-800 border border-slate-700/60 transition"
                            title="Ver Historial"
                          >
                            <History className="w-3.5 h-3.5" />
                          </button>

                          {/* EDITAR CHEQUE (Número, Banco, Beneficiario, Fechas, Monto, Estado) */}
                          <button
                            onClick={() => handleAbrirEditar(c)}
                            className="p-1.5 rounded-lg text-indigo-400 hover:text-indigo-200 hover:bg-indigo-950/60 border border-indigo-500/30 transition"
                            title="Editar datos del cheque (corregir número, banco, fechas, monto o estado)"
                          >
                            <Edit3 className="w-3.5 h-3.5" />
                          </button>

                          {/* ACCIONES CHEQUES RECIBIDOS DE CLIENTES */}
                          {!esEmitido && c.estado === "en_cartera" && (
                            <button
                              onClick={() => openDepositoModal(c, "depositado")}
                              className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-blue-500/10 text-blue-400 border border-blue-500/25 hover:bg-blue-500/20 transition"
                              title="Depositar cheque en cuenta bancaria con N° de Boleta"
                            >
                              Depositar
                            </button>
                          )}
                          {!esEmitido && (c.estado === "depositado" || c.estado === "en_cartera") && (
                            <button
                              onClick={() => openDepositoModal(c, "cobrado")}
                              className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30 hover:bg-emerald-500/25 transition flex items-center gap-1"
                              title="Efectivizar cobro de cheque y acreditar en cuenta bancaria"
                            >
                              <Check className="w-3 h-3" />Efectivizar
                            </button>
                          )}
                          {!esEmitido && c.estado === "cobrado" && (
                            <button
                              onClick={() => {
                                setChequeARevertir(c)
                                setEstadoDestinoReversion("en_cartera")
                                setMotivoReversion("")
                              }}
                              className="px-2 py-1 rounded-lg text-[11px] font-bold bg-amber-500/15 text-amber-300 border border-amber-500/30 hover:bg-amber-500/25 transition flex items-center gap-1"
                              title="Revertir cobro de cheque de cliente a cartera"
                            >
                              <RotateCcw className="w-3 h-3" />Revertir
                            </button>
                          )}

                          {/* ACCIONES CHEQUES EMITIDOS A PROVEEDORES */}
                          {esEmitido && c.estado === "pendiente" && (
                            <button
                              onClick={() => handleEntregar(c)}
                              className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-purple-500/15 text-purple-300 border border-purple-500/30 hover:bg-purple-500/25 transition flex items-center gap-1"
                              title="Marcar cheque entregado al proveedor"
                            >
                              <ArrowUpRight className="w-3 h-3" />Entregar
                            </button>
                          )}
                          {esEmitido && (c.estado === "entregado" || c.estado === "pendiente") && (
                            <button
                              onClick={() => handleUpdateEstado(c.id, "cobrado", "Compensado en banco")}
                              className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30 hover:bg-emerald-500/25 transition flex items-center gap-1"
                              title="Marcar cheque como compensado / debitado por el banco"
                            >
                              <Check className="w-3 h-3" />Compensó
                            </button>
                          )}
                          {esEmitido && c.estado === "cobrado" && (
                            <button
                              onClick={() => {
                                setChequeARevertir(c)
                                setEstadoDestinoReversion("entregado")
                                setMotivoReversion("")
                              }}
                              className="px-2 py-1 rounded-lg text-[11px] font-bold bg-amber-500/15 text-amber-300 border border-amber-500/30 hover:bg-amber-500/25 transition flex items-center gap-1"
                              title="Revertir compensación: volver a cheque diferido en tránsito pendiente de cobro"
                            >
                              <RotateCcw className="w-3 h-3" />Revertir
                            </button>
                          )}

                          {/* RECHAZAR */}
                          {c.estado !== "cobrado" && c.estado !== "anulado" && c.estado !== "rechazado" && (
                            <button
                              onClick={() => {
                                setChequeARechazar(c)
                                setMotivoRechazo("Falta de fondos suficientes")
                                setOtroMotivo("")
                                setImputarCosto(false)
                                setCostoRechazo("")
                                setCuentaRechazoId(c.bank_account_id || (bankAccounts[0]?.id || ""))
                                setNotasRechazo("")
                              }}
                              className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-rose-500/10 text-rose-400 border border-rose-500/20 hover:bg-rose-500/20 transition"
                              title="Registrar rechazo bancario"
                            >
                              Rechazar
                            </button>
                          )}

                          {/* REACTIVAR TRAS RECHAZO */}
                          {c.estado === "rechazado" && (
                            <button
                              onClick={() => handleUpdateEstado(c.id, "pendiente", "Reactivado tras rechazo")}
                              className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-amber-500/10 text-amber-400 border border-amber-500/20 hover:bg-amber-500/20 transition"
                              title="Reintentar / volver a pendiente"
                            >
                              Reactivar
                            </button>
                          )}

                          {/* ANULAR */}
                          {esEmitido && (c.estado === "pendiente" || c.estado === "entregado") && (
                            <button
                              onClick={() => { setChequeAAnular(c); setMotivoAnulacion("") }}
                              className="px-2 py-1 rounded-lg text-[11px] font-bold text-slate-400 hover:text-amber-400 hover:bg-amber-500/10 border border-slate-700/60 hover:border-amber-500/30 transition flex items-center gap-1"
                              title="Anular cheque emitido"
                            >
                              <Ban className="w-3 h-3" />Anular
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            {filteredCheques.length > 100 && (
              <div className="p-3 bg-gray-50 dark:bg-slate-800 text-center text-xs text-gray-500 border-t border-gray-100 dark:border-slate-700">
                Mostrando los primeros 100 de {filteredCheques.length.toLocaleString("es-PY")} cheques. Utilizá los filtros para acotar los resultados.
              </div>
            )}
          </div>
        )}
      </div>

      {/* MODAL REGISTRAR NUEVO CHEQUE */}
      {showModal && (() => {
        const selectedAccount = bankAccounts.find((ba: any) => ba.id === form.bank_account_id)
        const currentSaldo = selectedAccount ? Number(selectedAccount.saldo_actual || 0) : 0
        const montoNum = Number(form.monto) || 0
        const saldoProyectado = currentSaldo - montoNum
        const currency = form.tipo === "emitido" ? (selectedAccount?.moneda || "PYG") : form.moneda
        const prefix = currency === "USD" ? "US$" : "₲"

        return (
          <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onClick={() => setShowModal(false)}>
            <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl w-full max-w-2xl border border-slate-200 dark:border-slate-800 overflow-hidden" onClick={e => e.stopPropagation()}>
              {/* Header */}
              <div className="px-6 py-4 border-b border-gray-100 dark:border-gray-800 flex items-center justify-between bg-gradient-to-r from-purple-500/10 via-purple-500/5 to-transparent dark:from-purple-950/40 dark:via-purple-950/20">
                <div className="flex items-center gap-3">
                  <div className="p-2.5 rounded-xl bg-purple-500/15 text-purple-600 dark:text-purple-400 border border-purple-500/20">
                    <Receipt className="w-5 h-5" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-base font-bold text-gray-900 dark:text-white">Registrar Cheque en Tesorería</h3>
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-purple-100 text-purple-700 dark:bg-purple-900/60 dark:text-purple-300">
                        Extra Supermercado
                      </span>
                    </div>
                    <p className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5">
                      Control integral de cheques propios emitidos y recibidos en cartera
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setShowModal(false)}
                  className="p-1.5 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-800 transition-colors"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              {/* Selector de Tipo (Tabs de Modo) */}
              <div className="grid grid-cols-2 p-1.5 bg-gray-100/70 dark:bg-slate-800/60 border-b border-gray-200 dark:border-gray-800 gap-1.5">
                <button
                  type="button"
                  onClick={() => setForm(f => ({ ...f, tipo: "emitido", bank_account_id: f.bank_account_id || (bankAccounts[0]?.id || "") }))}
                  className={`flex items-center justify-center gap-2 py-2 px-3 rounded-xl text-xs font-bold transition-all ${
                    form.tipo === "emitido"
                      ? "bg-white dark:bg-slate-900 text-purple-700 dark:text-purple-300 shadow-sm border border-purple-200 dark:border-purple-800/80"
                      : "text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 hover:bg-white/40 dark:hover:bg-slate-800/40"
                  }`}
                >
                  <ArrowUpRight className="w-4 h-4 text-purple-600 dark:text-purple-400" />
                  <span>Cheque Emitido a Proveedor</span>
                </button>
                <button
                  type="button"
                  onClick={() => setForm(f => ({ ...f, tipo: "recibido", bank_account_id: "" }))}
                  className={`flex items-center justify-center gap-2 py-2 px-3 rounded-xl text-xs font-bold transition-all ${
                    form.tipo === "recibido"
                      ? "bg-white dark:bg-slate-900 text-emerald-700 dark:text-emerald-300 shadow-sm border border-emerald-200 dark:border-emerald-800/80"
                      : "text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 hover:bg-white/40 dark:hover:bg-slate-800/40"
                  }`}
                >
                  <ArrowDownLeft className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                  <span>Cheque Recibido de Cliente</span>
                </button>
              </div>

              <form onSubmit={handleSaveCheque}>
                <div className="p-6 space-y-5 overflow-y-auto max-h-[72vh]">
                  {/* Banner Contextual */}
                  {form.tipo === "emitido" ? (
                    <div className="p-3.5 rounded-2xl bg-purple-50/80 dark:bg-purple-950/30 border border-purple-200/80 dark:border-purple-800/60 flex items-start gap-2.5">
                      <div className="p-2 rounded-xl bg-purple-100 dark:bg-purple-900/60 text-purple-600 dark:text-purple-400 mt-0.5">
                        <ArrowUpRight className="w-4 h-4" />
                      </div>
                      <div>
                        <span className="text-xs font-bold text-purple-900 dark:text-purple-200">Emisión de Cheque Propio (Pago Proveedor)</span>
                        <p className="text-[11px] text-purple-700/80 dark:text-purple-300/80 mt-0.5">
                          El cheque se librará contra una cuenta corriente de Extra Supermercado para cancelar obligaciones comerciales.
                        </p>
                      </div>
                    </div>
                  ) : (
                    <div className="p-3.5 rounded-2xl bg-emerald-50/80 dark:bg-emerald-950/30 border border-emerald-200/80 dark:border-emerald-800/60 flex items-start gap-2.5">
                      <div className="p-2 rounded-xl bg-emerald-100 dark:bg-emerald-900/60 text-emerald-600 dark:text-emerald-400 mt-0.5">
                        <ArrowDownLeft className="w-4 h-4" />
                      </div>
                      <div>
                        <span className="text-xs font-bold text-emerald-900 dark:text-emerald-200">Recepción de Cheque en Cartera (Cobranza Cliente)</span>
                        <p className="text-[11px] text-emerald-700/80 dark:text-emerald-300/80 mt-0.5">
                          El documento ingresará formalmente a <strong>Bóveda Central</strong> en custodia física hasta su depósito en banco o efectivización.
                        </p>
                      </div>
                    </div>
                  )}

                  {/* BLOQUE 1: BANCO Y NÚMERO */}
                  <div className="bg-slate-50/60 dark:bg-slate-800/40 p-4 rounded-2xl border border-slate-200/80 dark:border-slate-700/60 space-y-4">
                    <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-2">
                      <span className="w-2 h-2 rounded-full bg-purple-500" />
                      1. Entidad Bancaria y Número de Cheque
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-12 gap-4 items-start">
                      {form.tipo === "emitido" ? (
                        <div className="sm:col-span-7">
                          <label className="label-field mb-1">Cuenta Bancaria Emisora *</label>
                          <select
                            className="input-field text-xs font-medium"
                            value={form.bank_account_id}
                            onChange={e => {
                              const ba = bankAccounts.find((b: any) => b.id === e.target.value)
                              setForm(f => ({
                                ...f,
                                bank_account_id: e.target.value,
                                banco_emisor: ba?.banco || f.banco_emisor,
                                moneda: ba?.moneda || f.moneda,
                              }))
                            }}
                          >
                            <option value="">— Seleccionar cuenta corriente —</option>
                            {bankAccounts.map((ba: any) => (
                              <option key={ba.id} value={ba.id}>
                                {ba.alias ? `[${ba.alias}] ` : ""}{ba.banco} — {ba.numero_cuenta} ({ba.moneda}) · Saldo: Gs. {Number(ba.saldo_actual || 0).toLocaleString("es-PY")}
                              </option>
                            ))}
                          </select>
                          {selectedAccount && (
                            <div className="mt-1.5 flex items-center justify-between text-[11px] text-gray-500 dark:text-gray-400 px-1">
                              <span>Titular: <strong>{selectedAccount.titular || "Extra Supermercado"}</strong></span>
                              <span className="font-mono">Saldo actual: <strong className="text-gray-800 dark:text-gray-200">Gs. {Number(selectedAccount.saldo_actual || 0).toLocaleString("es-PY")}</strong></span>
                            </div>
                          )}
                        </div>
                      ) : (
                        <div className="sm:col-span-7">
                          <label className="label-field mb-1">Banco Emisor del Cheque *</label>
                          <select
                            className="input-field text-xs font-medium"
                            value={form.banco_emisor}
                            onChange={e => setForm(f => ({ ...f, banco_emisor: e.target.value }))}
                          >
                            {BANCOS_PARAGUAY.map(b => (
                              <option key={b} value={b}>{b}</option>
                            ))}
                          </select>
                          <p className="text-[10px] text-gray-400 mt-1">Entidad bancaria emisora del cheque del cliente</p>
                        </div>
                      )}

                      <div className="sm:col-span-5">
                        <label className="label-field mb-1">Número de Cheque *</label>
                        <input
                          type="text"
                          required
                          className="input-field font-mono text-xs font-bold"
                          placeholder="Ej: 00482910"
                          value={form.numero}
                          onChange={e => setForm(f => ({ ...f, numero: e.target.value }))}
                        />
                        <p className="text-[10px] text-gray-400 mt-1">Número preimpreso en el cheque</p>
                      </div>
                    </div>
                  </div>

                  {/* BLOQUE 2: BENEFICIARIO / PROVEEDOR / CLIENTE Y MONTO */}
                  <div className="bg-slate-50/60 dark:bg-slate-800/40 p-4 rounded-2xl border border-slate-200/80 dark:border-slate-700/60 space-y-4">
                    <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-2">
                      <span className="w-2 h-2 rounded-full bg-emerald-500" />
                      2. Contraparte y Monto del Cheque
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-12 gap-4 items-start">
                      {form.tipo === "emitido" ? (
                        <div className="md:col-span-7">
                          <SupplierSearchInput
                            label="Beneficiario / Proveedor"
                            required
                            suppliers={suppliers}
                            value={form.beneficiario}
                            supplierId={form.supplier_id}
                            onSelectSupplier={({ id, name }) => setForm(f => ({ ...f, beneficiario: name, supplier_id: id || "" }))}
                            onClear={() => setForm(f => ({ ...f, beneficiario: "", supplier_id: "" }))}
                            placeholder="Buscar proveedor por Razón Social o RUC..."
                          />
                        </div>
                      ) : (
                        <div className="md:col-span-7">
                          <label className="label-field mb-1">Cliente Librador / Titular *</label>
                          <div className="relative">
                            <User className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                            <input
                              type="text"
                              required
                              className="input-field pl-9 text-xs font-semibold"
                              placeholder="Nombre o razón social del cliente librador..."
                              value={form.beneficiario}
                              onChange={e => setForm(f => ({ ...f, beneficiario: e.target.value }))}
                            />
                          </div>
                          <p className="text-[10px] text-gray-400 mt-1">Nombre que figura en la firma del cheque</p>
                        </div>
                      )}

                      {/* Monto con CurrencyInput canónico */}
                      <div className="md:col-span-5">
                        <div className="flex items-center justify-between mb-1">
                          <label className="label-field mb-0">Monto del Cheque *</label>
                          {form.tipo === "recibido" && (
                            <div className="flex gap-1">
                              <button
                                type="button"
                                onClick={() => setForm(f => ({ ...f, moneda: "PYG" }))}
                                className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${form.moneda === "PYG" ? "bg-emerald-600 text-white" : "bg-gray-200 dark:bg-slate-700 text-gray-600 dark:text-gray-300"}`}
                              >
                                Gs.
                              </button>
                              <button
                                type="button"
                                onClick={() => setForm(f => ({ ...f, moneda: "USD" }))}
                                className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${form.moneda === "USD" ? "bg-emerald-600 text-white" : "bg-gray-200 dark:bg-slate-700 text-gray-600 dark:text-gray-300"}`}
                              >
                                USD
                              </button>
                            </div>
                          )}
                        </div>
                        <CurrencyInput
                          currency={currency === "USD" ? "USD" : "PYG"}
                          prefix={prefix}
                          placeholder={currency === "USD" ? "0.00" : "0"}
                          value={form.monto}
                          onChangeValue={(num) => setForm(f => ({ ...f, monto: String(num) }))}
                          className="input-field font-mono text-base font-black text-right shadow-xs focus:ring-2 focus:ring-purple-500/20"
                        />
                        {montoNum > 0 && (
                          <p className="text-[11px] font-mono text-right text-purple-600 dark:text-purple-400 font-bold mt-1">
                            {currency === "USD" ? `US$ ${montoNum.toLocaleString("en-US", { minimumFractionDigits: 2 })}` : `Gs. ${montoNum.toLocaleString("es-PY")}`}
                          </p>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* BLOQUE 3: FECHAS Y MODALIDAD */}
                  <div className="bg-slate-50/60 dark:bg-slate-800/40 p-4 rounded-2xl border border-slate-200/80 dark:border-slate-700/60 space-y-4">
                    <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center justify-between">
                      <span className="flex items-center gap-2">
                        <span className="w-2 h-2 rounded-full bg-blue-500" />
                        3. Fechas y Modalidad de Pago
                      </span>

                      {/* Selector Al Día vs Diferido */}
                      <div className="flex p-0.5 bg-slate-200/70 dark:bg-slate-700 rounded-lg text-[11px]">
                        <button
                          type="button"
                          onClick={() => setForm(f => ({ ...f, diferido: false, fecha_pago: f.fecha_emision }))}
                          className={`px-2.5 py-1 rounded-md font-bold transition ${
                            !form.diferido
                              ? "bg-white dark:bg-slate-900 text-purple-700 dark:text-purple-300 shadow-xs"
                              : "text-gray-500 hover:text-gray-800 dark:hover:text-gray-200"
                          }`}
                        >
                          Al Día (A la vista)
                        </button>
                        <button
                          type="button"
                          onClick={() => setForm(f => ({ ...f, diferido: true }))}
                          className={`px-2.5 py-1 rounded-md font-bold transition ${
                            form.diferido
                              ? "bg-white dark:bg-slate-900 text-purple-700 dark:text-purple-300 shadow-xs"
                              : "text-gray-500 hover:text-gray-800 dark:hover:text-gray-200"
                          }`}
                        >
                          Pago Diferido
                        </button>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <div>
                        <label className="label-field mb-1">Fecha de Emisión *</label>
                        <input
                          type="date"
                          required
                          className="input-field text-xs font-mono"
                          value={form.fecha_emision}
                          onChange={e => {
                            const val = e.target.value
                            setForm(f => ({ ...f, fecha_emision: val, ...(!f.diferido ? { fecha_pago: val } : {}) }))
                          }}
                        />
                        <p className="text-[10px] text-gray-400 mt-1">Fecha impresa en el cheque</p>
                      </div>

                      <div>
                        <label className="label-field mb-1">
                          {form.diferido ? "Fecha de Cobro / Vencimiento *" : "Fecha de Cobro (Al Día)"}
                        </label>
                        <input
                          type="date"
                          required
                          disabled={!form.diferido}
                          className={`input-field text-xs font-mono ${!form.diferido ? "opacity-60 bg-gray-100 dark:bg-slate-800 cursor-not-allowed" : ""}`}
                          value={form.fecha_pago}
                          onChange={e => setForm(f => ({ ...f, fecha_pago: e.target.value }))}
                        />
                        <p className="text-[10px] text-gray-400 mt-1">
                          {form.diferido ? "Fecha a partir de la cual puede depositarse o efectivizarse" : "Efectivizable inmediatamente"}
                        </p>
                      </div>
                    </div>

                    {/* Cláusulas y Concepto */}
                    <div className="pt-2 border-t border-slate-200/60 dark:border-slate-700/60 space-y-3">
                      <div className="flex flex-wrap gap-4">
                        <label className="flex items-center gap-2 cursor-pointer select-none">
                          <input
                            type="checkbox"
                            checked={form.cruzado}
                            onChange={e => setForm(f => ({ ...f, cruzado: e.target.checked }))}
                            className="rounded text-purple-600 focus:ring-purple-500 w-4 h-4"
                          />
                          <span className="text-xs font-bold text-gray-700 dark:text-gray-300">
                            Cheque Cruzado (Solo para depósito en cuenta)
                          </span>
                        </label>
                        <label className="flex items-center gap-2 cursor-pointer select-none">
                          <input
                            type="checkbox"
                            checked={form.no_a_la_orden}
                            onChange={e => setForm(f => ({ ...f, no_a_la_orden: e.target.checked }))}
                            className="rounded text-purple-600 focus:ring-purple-500 w-4 h-4"
                          />
                          <span className="text-xs font-bold text-gray-700 dark:text-gray-300">
                            No a la Orden (Intransferible por endoso)
                          </span>
                        </label>
                      </div>

                      <div>
                        <label className="label-field mb-1">Concepto / Facturas / Observaciones</label>
                        <input
                          type="text"
                          className="input-field text-xs"
                          placeholder="Ej: Factura 001-002-123456 / Entrega en mano / Cobranza de crédito"
                          value={form.observaciones}
                          onChange={e => setForm(f => ({ ...f, observaciones: e.target.value }))}
                        />
                      </div>
                      {form.tipo === "emitido" && (
                        <div>
                          <label className="label-field mb-1">Clasificación de Obligación / Pasivo</label>
                          <select
                            className="input-field text-xs font-semibold"
                            value={form.clasificacion_pasivo}
                            onChange={e => setForm(f => ({ ...f, clasificacion_pasivo: e.target.value }))}
                          >
                            <option value="comercial">Comercial (Pago a Proveedor de Mercadería / Servicio)</option>
                            <option value="financiera">Financiera (Descuento de Cheques / Préstamo Financiero)</option>
                          </select>
                        </div>
                      )}
                    </div>
                  </div>

                  {/* BLOQUE 4: IMPACTO FINANCIERO O CUSTODIA */}
                  {form.tipo === "emitido" && selectedAccount && montoNum > 0 && (
                    <div className="p-4 rounded-2xl bg-gradient-to-br from-purple-500/10 via-purple-500/5 to-transparent dark:from-purple-950/40 dark:via-purple-950/20 border border-purple-500/30 space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-bold text-purple-800 dark:text-purple-300 uppercase tracking-wide flex items-center gap-1.5">
                          <CheckCircle2 className="w-4 h-4 text-purple-600" />
                          Impacto Financiero Proyectado
                        </span>
                        <span className="text-[10px] font-mono text-purple-700 dark:text-purple-400 bg-purple-100/80 dark:bg-purple-900/60 px-2 py-0.5 rounded-full font-bold">
                          {selectedAccount.banco} ({currency})
                        </span>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
                        <div className="bg-white/80 dark:bg-slate-900/80 p-2.5 rounded-xl border border-purple-200/60 dark:border-purple-800/40 text-center">
                          <span className="text-[10px] text-gray-500 dark:text-gray-400 font-semibold block">Saldo Actual Cuenta</span>
                          <span className="text-xs font-bold font-mono text-gray-800 dark:text-gray-200">
                            Gs. {currentSaldo.toLocaleString("es-PY")}
                          </span>
                        </div>
                        <div className="bg-white/80 dark:bg-slate-900/80 p-2.5 rounded-xl border border-rose-300/80 dark:border-rose-700/60 text-center ring-1 ring-rose-500/20">
                          <span className="text-[10px] text-rose-600 dark:text-rose-400 font-bold block">- Importe del Cheque</span>
                          <span className="text-xs font-black font-mono text-rose-600 dark:text-rose-400">
                            - Gs. {montoNum.toLocaleString("es-PY")}
                          </span>
                        </div>
                        <div className="bg-white/80 dark:bg-slate-900/80 p-2.5 rounded-xl border border-purple-400/80 dark:border-purple-600/60 text-center shadow-xs">
                          <span className="text-[10px] text-purple-800 dark:text-purple-300 font-extrabold block">= Saldo Proyectado</span>
                          <span className={`text-xs font-black font-mono ${saldoProyectado < 0 ? "text-rose-600 dark:text-rose-400" : "text-purple-700 dark:text-purple-300"}`}>
                            Gs. {saldoProyectado.toLocaleString("es-PY")}
                          </span>
                        </div>
                      </div>

                      {saldoProyectado < 0 && (
                        <div className="p-2.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-[11px] text-amber-800 dark:text-amber-200 flex items-center gap-2">
                          <AlertTriangle className="w-4 h-4 shrink-0 text-amber-600" />
                          <span>
                            <strong>Advertencia:</strong> El importe del cheque excede el saldo actual en cuenta corriente. Asegurar fondos suficientes antes del {form.fecha_pago || form.fecha_emision}.
                          </span>
                        </div>
                      )}
                    </div>
                  )}

                  {form.tipo === "recibido" && (
                    <div className="p-3.5 rounded-2xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 text-xs flex items-center gap-3">
                      <div className="p-2 rounded-xl bg-emerald-100 dark:bg-emerald-900/40 text-emerald-600 dark:text-emerald-400 shrink-0">
                        <ShieldCheck className="w-4 h-4" />
                      </div>
                      <div className="text-[11px]">
                        <strong>Custodia Garantizada:</strong> El cheque se registrará con estado <em>"En Cartera"</em> en la Bóveda Central de Extra Supermercado hasta su depósito bancario o cobro por ventanilla.
                      </div>
                    </div>
                  )}
                </div>

                {/* Footer */}
                <div className="px-6 py-4 border-t border-gray-100 dark:border-gray-800 flex items-center justify-between bg-gray-50/70 dark:bg-slate-900/50">
                  <button
                    type="button"
                    onClick={() => setShowModal(false)}
                    disabled={saving}
                    className="btn-outline text-xs px-4 py-2"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={saving || !form.numero.trim() || !form.beneficiario.trim() || montoNum <= 0 || (form.tipo === "emitido" && !form.bank_account_id)}
                    className="px-5 py-2.5 rounded-xl bg-purple-600 hover:bg-purple-500 text-white text-xs font-black transition disabled:opacity-50 flex items-center gap-2 shadow-sm"
                  >
                    {saving ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        <span>Guardando...</span>
                      </>
                    ) : (
                      <>
                        <Check className="w-4 h-4" />
                        <span>Guardar Cheque {montoNum > 0 ? `(${currency} ${montoNum.toLocaleString("es-PY")})` : ""}</span>
                      </>
                    )}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )
      })()}

      {/* MODAL HISTORIAL DE CHEQUE */}
      {selectedCheque && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-900 rounded-3xl shadow-2xl w-full max-w-md border border-gray-200 dark:border-slate-800 p-6 space-y-4">
            <div className="flex items-center justify-between border-b border-gray-100 dark:border-slate-800 pb-3">
              <div>
                <h2 className="font-extrabold text-base text-gray-900 dark:text-white uppercase">Historial del Cheque N° {selectedCheque.numero}</h2>
                <p className="text-[11px] text-gray-400">{selectedCheque.banco_emisor} · {formatPYG(selectedCheque.monto)}</p>
              </div>
              <button onClick={() => setSelectedCheque(null)} className="btn-ghost p-1"><X className="w-4 h-4" /></button>
            </div>

            {loadingHistorial ? (
              <div className="flex items-center justify-center py-8 text-xs text-gray-400 gap-2"><Loader2 className="w-4 h-4 animate-spin" /> Cargando bitácora...</div>
            ) : historial.length === 0 ? (
              <div className="text-center py-8 text-xs text-gray-400">
                <p>Sin transiciones intermedias registradas.</p>
                <p className="mt-1 font-bold text-gray-600 dark:text-gray-300">Estado actual: {selectedCheque.estado}</p>
              </div>
            ) : (
              <div className="space-y-2.5 max-h-60 overflow-y-auto">
                {historial.map((h: any, idx: number) => (
                  <div key={idx} className="p-3 bg-gray-50 dark:bg-slate-800 rounded-xl text-xs space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-extrabold uppercase text-blue-600 dark:text-blue-400">{h.estado_nuevo || h.estado}</span>
                      <span className="text-[10px] text-gray-400 font-mono">{h.created_at ? formatDate(h.created_at) : "—"}</span>
                    </div>
                    {h.notas && <p className="text-gray-500">{h.notas}</p>}
                    <p className="text-[10px] text-gray-400">Por: {h.usuario_nombre || "Sistema"}</p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* MODAL ANULACIÓN DE CHEQUE EMITIDO */}
      {chequeAAnular && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onClick={() => { if (!anulando) { setChequeAAnular(null); setMotivoAnulacion("") } }}>
          <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl w-full max-w-md border border-amber-300/60 dark:border-amber-700/40 overflow-hidden" onClick={e => e.stopPropagation()}>
            {/* Header */}
            <div className="px-6 py-4 border-b border-amber-100 dark:border-amber-900/40 bg-gradient-to-r from-amber-50 dark:from-amber-950/30 to-transparent flex items-center gap-3">
              <div className="p-2.5 rounded-xl bg-amber-100 dark:bg-amber-900/50 text-amber-600 dark:text-amber-400 border border-amber-200 dark:border-amber-700/60">
                <Ban className="w-5 h-5" />
              </div>
              <div className="flex-1">
                <h3 className="text-base font-bold text-gray-900 dark:text-white">Anular Cheque Emitido</h3>
                <p className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5">
                  N° <strong className="font-mono">{chequeAAnular.numero}</strong> · {chequeAAnular.banco_emisor || "Banco"} · {chequeAAnular.beneficiario}
                </p>
              </div>
              <button
                type="button"
                disabled={anulando}
                onClick={() => { setChequeAAnular(null); setMotivoAnulacion("") }}
                className="p-1.5 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-800 transition-colors disabled:opacity-40"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-6 space-y-4">
              {/* Alerta informativa */}
              <div className="p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60 flex items-start gap-2.5">
                <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
                <div className="text-[11px] text-amber-800 dark:text-amber-200">
                  <strong>Acción irreversible.</strong> El cheque pasará a estado <em>"Anulado"</em> y no podrá retomarse. Se registrará en el historial con el motivo indicado.
                </div>
              </div>

              {/* Resumen del cheque */}
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="bg-gray-50 dark:bg-slate-800/60 rounded-xl p-3 border border-gray-100 dark:border-slate-700">
                  <p className="text-[10px] text-gray-400 font-semibold uppercase tracking-wider">Monto</p>
                  <p className="font-black font-mono text-gray-900 dark:text-white mt-0.5">{chequeAAnular.moneda === "USD" ? `US$ ${Number(chequeAAnular.monto).toLocaleString("en-US", { minimumFractionDigits: 2 })}` : `Gs. ${Number(chequeAAnular.monto).toLocaleString("es-PY")}`}</p>
                </div>
                <div className="bg-gray-50 dark:bg-slate-800/60 rounded-xl p-3 border border-gray-100 dark:border-slate-700">
                  <p className="text-[10px] text-gray-400 font-semibold uppercase tracking-wider">Estado Actual</p>
                  <p className="font-bold text-gray-800 dark:text-gray-200 mt-0.5 capitalize">{chequeAAnular.estado}</p>
                </div>
              </div>

              {/* Campo motivo */}
              <div>
                <label className="text-xs font-bold text-gray-700 dark:text-gray-300 block mb-1.5">
                  Motivo de Anulación <span className="text-red-500">*</span>
                </label>
                <textarea
                  rows={3}
                  autoFocus
                  disabled={anulando}
                  value={motivoAnulacion}
                  onChange={e => setMotivoAnulacion(e.target.value)}
                  placeholder="Ej: Error en monto, cheque extraviado, acuerdo cancelado con proveedor..."
                  className="w-full rounded-xl border border-gray-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs px-3 py-2.5 text-gray-800 dark:text-gray-200 placeholder-gray-400 resize-none focus:outline-none focus:ring-2 focus:ring-amber-400/40 focus:border-amber-400 disabled:opacity-60"
                />
                {!motivoAnulacion.trim() && (
                  <p className="text-[10px] text-red-500 mt-1">El motivo es obligatorio para anular un cheque.</p>
                )}
              </div>
            </div>

            {/* Footer */}
            <div className="px-6 py-4 border-t border-gray-100 dark:border-slate-800 flex items-center justify-between bg-gray-50/70 dark:bg-slate-900/50">
              <button
                type="button"
                disabled={anulando}
                onClick={() => { setChequeAAnular(null); setMotivoAnulacion("") }}
                className="btn-outline text-xs px-4 py-2 disabled:opacity-50"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={anulando || !motivoAnulacion.trim()}
                onClick={handleAnular}
                className="px-5 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-500 text-white text-xs font-black transition disabled:opacity-50 flex items-center gap-2 shadow-sm"
              >
                {anulando ? (
                  <><Loader2 className="w-4 h-4 animate-spin" /><span>Anulando...</span></>
                ) : (
                  <><Ban className="w-4 h-4" /><span>Confirmar Anulación</span></>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL RECHAZO DE CHEQUE & COSTOS BANCARIOS */}
      {chequeARechazar && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onClick={() => setChequeARechazar(null)}>
          <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl w-full max-w-lg border border-slate-200 dark:border-slate-800 flex flex-col max-h-[90vh] overflow-hidden" onClick={e => e.stopPropagation()}>
            {/* Header */}
            <div className="px-6 py-4 border-b border-gray-100 dark:border-slate-800 flex items-center justify-between bg-red-50/60 dark:bg-red-950/30 shrink-0">
              <div className="flex items-center gap-3">
                <div className="p-2 rounded-xl bg-red-100 dark:bg-red-900/50 text-red-600 dark:text-red-400">
                  <AlertTriangle className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-gray-900 dark:text-white">Registrar Rechazo de Cheque</h3>
                  <p className="text-[11px] text-gray-500 font-mono">N° {chequeARechazar.numero} · {chequeARechazar.banco_emisor || "Banco Local"}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setChequeARechazar(null)}
                className="p-1 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Body */}
            <div className="p-6 space-y-4 flex-1 overflow-y-auto text-xs">
              {/* Resumen del cheque */}
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="bg-gray-50 dark:bg-slate-800/60 rounded-xl p-3 border border-gray-100 dark:border-slate-700">
                  <p className="text-[10px] text-gray-400 font-semibold uppercase tracking-wider">Monto del Cheque</p>
                  <p className="font-black font-mono text-gray-900 dark:text-white mt-0.5">
                    {formatCurrency(chequeARechazar.monto, chequeARechazar.moneda)}
                  </p>
                </div>
                <div className="bg-gray-50 dark:bg-slate-800/60 rounded-xl p-3 border border-gray-100 dark:border-slate-700">
                  <p className="text-[10px] text-gray-400 font-semibold uppercase tracking-wider">Beneficiario / Proveedor</p>
                  <p className="font-bold text-gray-800 dark:text-gray-200 mt-0.5 truncate">
                    {chequeARechazar.beneficiario || supplierMap[chequeARechazar.supplier_id] || "Al Portador"}
                  </p>
                </div>
              </div>

              {/* Selector de Motivo */}
              <div>
                <label className="text-xs font-bold text-gray-700 dark:text-gray-300 block mb-1.5">
                  Motivo Formal de Rechazo Bancario <span className="text-red-500">*</span>
                </label>
                <select
                  value={motivoRechazo}
                  onChange={e => setMotivoRechazo(e.target.value)}
                  className="input text-xs w-full font-medium"
                >
                  <option value="Falta de fondos suficientes">Falta de fondos suficientes (Sin fondos / Insuficiencia)</option>
                  <option value="Defecto formal / firma no conforme">Defecto formal / Firma no conforme / Texto discordante</option>
                  <option value="Orden de no pago / Denuncia">Orden de no pago / Denuncia de extravío / Disconformidad</option>
                  <option value="Caducidad del plazo de cobro">Caducidad del plazo de cobro / Cheque vencido</option>
                  <option value="Cuenta corriente cancelada o suspendida">Cuenta corriente cancelada, bloqueada o suspendida</option>
                  <option value="Otro motivo">Otro motivo específico...</option>
                </select>
              </div>

              {motivoRechazo === "Otro motivo" && (
                <div>
                  <label className="text-xs font-bold text-gray-700 dark:text-gray-300 block mb-1">
                    Especificar Motivo <span className="text-red-500">*</span>
                  </label>
                  <input
                    type="text"
                    required
                    value={otroMotivo}
                    onChange={e => setOtroMotivo(e.target.value)}
                    placeholder="Describí el motivo informado por la entidad bancaria..."
                    className="input text-xs w-full"
                  />
                </div>
              )}

              {/* Imputación de Costos Bancarios */}
              <div className="p-3.5 rounded-2xl bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/60 space-y-3">
                <label className="flex items-center gap-2 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={imputarCosto}
                    onChange={e => {
                      setImputarCosto(e.target.checked)
                      if (e.target.checked && !cuentaRechazoId) {
                        setCuentaRechazoId(chequeARechazar.bank_account_id || (bankAccounts[0]?.id || ""))
                      }
                    }}
                    className="rounded border-gray-300 text-purple-600 focus:ring-purple-500 w-4 h-4"
                  />
                  <span className="text-xs font-bold text-amber-950 dark:text-amber-200">
                    Imputar comisión / gasto bancario por rechazo
                  </span>
                </label>

                {imputarCosto && (
                  <div className="pt-1.5 space-y-3">
                    <div>
                      <label className="text-[11px] font-bold text-amber-950 dark:text-amber-200 block mb-1">
                        Cuenta Bancaria a Debitar *
                      </label>
                      <select
                        value={cuentaRechazoId}
                        onChange={e => setCuentaRechazoId(e.target.value)}
                        className="input text-xs w-full font-medium"
                      >
                        <option value="">— Seleccionar cuenta bancaria —</option>
                        {bankAccounts.map((ba: any) => (
                          <option key={ba.id} value={ba.id}>
                            {ba.alias ? `[${ba.alias}] ` : ""}{ba.banco} — {ba.numero_cuenta} ({ba.moneda}) · Saldo: Gs. {Number(ba.saldo_actual || 0).toLocaleString("es-PY")}
                          </option>
                        ))}
                      </select>
                      {!chequeARechazar.bank_account_id && (
                        <p className="text-[10px] text-amber-800 dark:text-amber-300 mt-1">
                          (Cheque sin cuenta previa: se asociará a esta cuenta y registrará el débito bancario).
                        </p>
                      )}
                    </div>

                    <div className="space-y-1">
                      <label className="text-[11px] font-bold text-amber-950 dark:text-amber-200 block">
                        Costo / Comisión del Banco (Gs.) *
                      </label>
                      <CurrencyInput
                        value={costoRechazo}
                        onChangeValue={(num) => setCostoRechazo(String(num))}
                        placeholder="Ej: 55.000"
                        currency="PYG"
                        className="input-field text-xs font-mono font-bold"
                      />
                      <p className="text-[10px] text-amber-800 dark:text-amber-300">
                        Se registrará automáticamente una transacción de egreso (comisión) en la cuenta bancaria seleccionada.
                      </p>
                    </div>
                  </div>
                )}
              </div>

              {/* Observaciones adicionales */}
              <div>
                <label className="text-xs font-bold text-gray-700 dark:text-gray-300 block mb-1">
                  Notas u Observaciones Adicionales
                </label>
                <textarea
                  rows={2}
                  value={notasRechazo}
                  onChange={e => setNotasRechazo(e.target.value)}
                  placeholder="Detalles sobre contacto con el proveedor, plazo de reposición o nuevo cheque..."
                  className="w-full rounded-xl border border-gray-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs px-3 py-2 text-gray-800 dark:text-gray-200 placeholder-gray-400 resize-none focus:outline-none focus:ring-2 focus:ring-red-400/40"
                />
              </div>
            </div>

            {/* Footer */}
            <div className="px-6 py-4 border-t border-gray-100 dark:border-slate-800 flex items-center justify-between bg-gray-50/70 dark:bg-slate-900/50 shrink-0">
              <button
                type="button"
                disabled={rechazando}
                onClick={() => setChequeARechazar(null)}
                className="btn-outline text-xs px-4 py-2 disabled:opacity-50"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={rechazando || (motivoRechazo === "Otro motivo" && !otroMotivo.trim())}
                onClick={handleRechazar}
                className="px-5 py-2.5 rounded-xl bg-red-600 hover:bg-red-500 text-white text-xs font-black transition disabled:opacity-50 flex items-center gap-2 shadow-sm"
              >
                {rechazando ? (
                  <><Loader2 className="w-4 h-4 animate-spin" /><span>Procesando...</span></>
                ) : (
                  <><AlertTriangle className="w-4 h-4" /><span>Confirmar Rechazo</span></>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL REVERSIÓN DE COMPENSACIÓN BANCARIA */}
      {chequeARevertir && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onClick={() => { if (!revertiendo) setChequeARevertir(null) }}>
          <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl w-full max-w-lg border border-amber-300/60 dark:border-amber-700/40 flex flex-col max-h-[90vh] overflow-hidden" onClick={e => e.stopPropagation()}>
            {/* Header */}
            <div className="px-6 py-4 border-b border-amber-100 dark:border-amber-900/40 bg-gradient-to-r from-amber-500/15 via-amber-500/5 to-transparent flex items-center justify-between shrink-0">
              <div className="flex items-center gap-3">
                <div className="p-2.5 rounded-xl bg-amber-500/20 text-amber-600 dark:text-amber-400 border border-amber-400/30">
                  <RotateCcw className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-gray-900 dark:text-white">Revertir Compensación de Cheque</h3>
                  <p className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5">
                    N° <strong className="font-mono text-purple-600 dark:text-purple-400">{chequeARevertir.numero}</strong> · {chequeARevertir.banco_emisor || "Banco"}
                  </p>
                </div>
              </div>
              <button
                type="button"
                disabled={revertiendo}
                onClick={() => setChequeARevertir(null)}
                className="p-1.5 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-800 disabled:opacity-40"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Body */}
            <div className="p-6 space-y-4 flex-1 overflow-y-auto text-xs">
              <div className="p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800/60 flex items-start gap-2.5">
                <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
                <div className="text-[11px] text-amber-800 dark:text-amber-200 space-y-1">
                  <p>
                    <strong>Ajuste de cartera:</strong> Este cheque figura actualmente como <span className="underline font-bold">Cobrado / Compensado</span>.
                  </p>
                  <p>
                    Si aún no compensó en el banco o fue marcado por error, al confirmar volverá al estado seleccionado y se reincorporará a los cheques diferidos pendientes de débito.
                  </p>
                  <p className="text-[10px] text-amber-700 dark:text-amber-300">
                    ℹ️ Si existía una transacción bancaria de débito asociada a este cobro, será cancelada automáticamente y se restituirá el saldo en la cuenta bancaria.
                  </p>
                </div>
              </div>

              {/* Resumen del cheque */}
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="bg-gray-50 dark:bg-slate-800/60 rounded-xl p-3 border border-gray-100 dark:border-slate-700">
                  <p className="text-[10px] text-gray-400 font-semibold uppercase tracking-wider">Monto del Cheque</p>
                  <p className="font-black font-mono text-gray-900 dark:text-white mt-0.5">
                    {formatCurrency(chequeARevertir.monto, chequeARevertir.moneda)}
                  </p>
                </div>
                <div className="bg-gray-50 dark:bg-slate-800/60 rounded-xl p-3 border border-gray-100 dark:border-slate-700">
                  <p className="text-[10px] text-gray-400 font-semibold uppercase tracking-wider">Beneficiario / Proveedor</p>
                  <p className="font-bold text-gray-800 dark:text-gray-200 mt-0.5 truncate">
                    {chequeARevertir.beneficiario || supplierMap[chequeARevertir.supplier_id] || "Al Portador"}
                  </p>
                </div>
              </div>

              {/* Estado de destino */}
              <div>
                <label className="text-xs font-bold text-gray-700 dark:text-gray-300 block mb-1.5">
                  Revertir cheque al estado <span className="text-red-500">*</span>
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setEstadoDestinoReversion("entregado")}
                    className={`p-3 rounded-xl border text-left transition ${
                      estadoDestinoReversion === "entregado"
                        ? "border-purple-500 bg-purple-50/80 dark:bg-purple-950/40 text-purple-900 dark:text-purple-200 ring-2 ring-purple-500/20"
                        : "border-gray-200 dark:border-slate-700 hover:bg-gray-50 dark:hover:bg-slate-800 text-gray-700 dark:text-gray-300"
                    }`}
                  >
                    <p className="font-extrabold text-xs">Entregado a Proveedor</p>
                    <p className="text-[10px] opacity-75 mt-0.5">En poder del proveedor, aguarda compensación (Recomendado)</p>
                  </button>
                  <button
                    type="button"
                    onClick={() => setEstadoDestinoReversion("pendiente")}
                    className={`p-3 rounded-xl border text-left transition ${
                      estadoDestinoReversion === "pendiente"
                        ? "border-purple-500 bg-purple-50/80 dark:bg-purple-950/40 text-purple-900 dark:text-purple-200 ring-2 ring-purple-500/20"
                        : "border-gray-200 dark:border-slate-700 hover:bg-gray-50 dark:hover:bg-slate-800 text-gray-700 dark:text-gray-300"
                    }`}
                  >
                    <p className="font-extrabold text-xs">Pendiente de Entrega</p>
                    <p className="text-[10px] opacity-75 mt-0.5">En gaveta / caja, aún no entregado físicamente</p>
                  </button>
                </div>
              </div>

              {/* Motivo de reversión */}
              <div>
                <label className="text-xs font-bold text-gray-700 dark:text-gray-300 block mb-1">
                  Motivo de la Reversión (para auditoría)
                </label>
                <input
                  type="text"
                  value={motivoReversion}
                  onChange={e => setMotivoReversion(e.target.value)}
                  placeholder="Ej: Aún no compensó en banco / Marcado cobrado por error..."
                  className="input text-xs w-full"
                />
              </div>
            </div>

            {/* Footer */}
            <div className="px-6 py-4 border-t border-gray-100 dark:border-slate-800 flex items-center justify-between bg-gray-50/70 dark:bg-slate-900/50 shrink-0">
              <button
                type="button"
                disabled={revertiendo}
                onClick={() => setChequeARevertir(null)}
                className="btn-outline text-xs px-4 py-2 disabled:opacity-50"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={revertiendo}
                onClick={handleRevertirCompensacion}
                className="px-5 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-500 text-white text-xs font-black transition disabled:opacity-50 flex items-center gap-2 shadow-sm"
              >
                {revertiendo ? (
                  <><Loader2 className="w-4 h-4 animate-spin" /><span>Revirtiendo...</span></>
                ) : (
                  <><RotateCcw className="w-4 h-4" /><span>Confirmar Reversión</span></>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL EDICIÓN COMPLETA DE CHEQUE */}
      {chequeAEditar && (() => {
        const esEmitido = editForm.tipo === "emitido"
        const selectedAccount = bankAccounts.find((ba: any) => ba.id === editForm.bank_account_id)
        const currentSaldo = selectedAccount ? Number(selectedAccount.saldo_actual || 0) : 0
        const montoNum = Number(editForm.monto) || 0
        const currency = esEmitido ? (selectedAccount?.moneda || "PYG") : editForm.moneda

        return (
          <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onClick={() => { if (!savingEdit) setChequeAEditar(null) }}>
            <div className="bg-white dark:bg-slate-900 rounded-3xl shadow-2xl w-full max-w-2xl border border-slate-200 dark:border-slate-800 max-h-[90vh] flex flex-col overflow-hidden" onClick={e => e.stopPropagation()}>
              {/* Header */}
              <div className="px-6 py-4 border-b border-gray-100 dark:border-gray-800 flex items-center justify-between bg-gradient-to-r from-indigo-500/10 via-purple-500/5 to-transparent shrink-0">
                <div className="flex items-center gap-3">
                  <div className="p-2.5 rounded-xl bg-indigo-500/15 text-indigo-600 dark:text-indigo-400 border border-indigo-500/20">
                    <Edit3 className="w-5 h-5" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-base font-extrabold text-gray-900 dark:text-white">
                        Editar Cheque N° {editForm.numero || chequeAEditar.numero}
                      </h3>
                      <span className={`px-2 py-0.5 rounded-full text-[9px] font-black uppercase ${esEmitido ? "bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300" : "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"}`}>
                        {esEmitido ? "Emitido a Proveedor" : "Recibido de Cliente"}
                      </span>
                    </div>
                    <p className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5">
                      Corregí número de cheque, banco, contraparte, fechas, monto o estado de compensación
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  disabled={savingEdit}
                  onClick={() => setChequeAEditar(null)}
                  className="p-1.5 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-800 disabled:opacity-40"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              {/* Form Content */}
              <form onSubmit={handleGuardarEdicion} className="flex-1 flex flex-col overflow-hidden">
                <div className="p-6 space-y-4 flex-1 overflow-y-auto text-xs">
                  {/* BLOQUE 1: IDENTIFICACIÓN Y BANCO */}
                  <div className="bg-slate-50/60 dark:bg-slate-800/40 p-4 rounded-2xl border border-slate-200/80 dark:border-slate-700/60 space-y-4">
                    <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-2">
                      <span className="w-2 h-2 rounded-full bg-indigo-500" />
                      1. Identificación y Entidad Bancaria
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-12 gap-3 items-start">
                      <div className="sm:col-span-5">
                        <label className="label-field mb-1">
                          Número de Cheque <span className="text-red-500">*</span>
                        </label>
                        <input
                          type="text"
                          required
                          className="input-field font-mono text-xs font-bold"
                          placeholder="Ej: 00482910"
                          value={editForm.numero}
                          onChange={e => setEditForm(f => ({ ...f, numero: e.target.value }))}
                        />
                        <p className="text-[10px] text-gray-400 mt-1">Podés corregir cualquier error de número aquí</p>
                      </div>

                      {esEmitido ? (
                        <div className="sm:col-span-7">
                          <label className="label-field mb-1">
                            Cuenta Bancaria Emisora <span className="text-red-500">*</span>
                          </label>
                          <select
                            className="input-field text-xs font-medium"
                            value={editForm.bank_account_id}
                            onChange={e => {
                              const ba = bankAccounts.find((a: any) => a.id === e.target.value)
                              setEditForm(f => ({
                                ...f,
                                bank_account_id: e.target.value,
                                banco_emisor: ba?.banco || f.banco_emisor
                              }))
                            }}
                          >
                            <option value="">— Seleccionar Cuenta Bancaria —</option>
                            {bankAccounts.map((ba: any) => (
                              <option key={ba.id} value={ba.id}>
                                {ba.alias ? `[${ba.alias}] ` : ""}{ba.banco} — {ba.numero_cuenta} ({ba.moneda})
                              </option>
                            ))}
                          </select>
                          {selectedAccount && (
                            <p className="text-[10px] text-gray-500 mt-1 font-mono">
                              Saldo actual: Gs. {currentSaldo.toLocaleString("es-PY")}
                            </p>
                          )}
                        </div>
                      ) : (
                        <div className="sm:col-span-7">
                          <label className="label-field mb-1">Banco Emisor del Cheque</label>
                          <select
                            className="input-field text-xs font-medium"
                            value={editForm.banco_emisor}
                            onChange={e => setEditForm(f => ({ ...f, banco_emisor: e.target.value }))}
                          >
                            {BANCOS_PARAGUAY.map(b => (
                              <option key={b} value={b}>{b}</option>
                            ))}
                          </select>
                        </div>
                      )}
                    </div>
                  </div>

                  {/* BLOQUE 2: CONTRAPARTE Y MONTO */}
                  <div className="bg-slate-50/60 dark:bg-slate-800/40 p-4 rounded-2xl border border-slate-200/80 dark:border-slate-700/60 space-y-4">
                    <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-2">
                      <span className="w-2 h-2 rounded-full bg-emerald-500" />
                      2. Contraparte y Monto
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-12 gap-3 items-start">
                      {esEmitido ? (
                        <div className="md:col-span-7">
                          <SupplierSearchInput
                            label="Beneficiario / Proveedor"
                            required
                            suppliers={suppliers}
                            value={editForm.beneficiario}
                            supplierId={editForm.supplier_id}
                            onSelectSupplier={({ id, name }) => setEditForm(f => ({ ...f, beneficiario: name, supplier_id: id || "" }))}
                            onClear={() => setEditForm(f => ({ ...f, beneficiario: "", supplier_id: "" }))}
                            placeholder="Buscar proveedor por Razón Social o RUC..."
                          />
                        </div>
                      ) : (
                        <div className="md:col-span-7">
                          <label className="label-field mb-1">
                            Cliente Librador / Titular <span className="text-red-500">*</span>
                          </label>
                          <div className="relative">
                            <User className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                            <input
                              type="text"
                              required
                              className="input-field pl-9 text-xs font-semibold"
                              placeholder="Nombre del librador..."
                              value={editForm.beneficiario}
                              onChange={e => setEditForm(f => ({ ...f, beneficiario: e.target.value }))}
                            />
                          </div>
                        </div>
                      )}

                      <div className="md:col-span-5">
                        <label className="label-field mb-1">
                          Monto del Cheque <span className="text-red-500">*</span>
                        </label>
                        <CurrencyInput
                          value={editForm.monto}
                          onChangeValue={num => setEditForm(f => ({ ...f, monto: String(num) }))}
                          currency={currency}
                          placeholder="0"
                          className="input-field text-xs font-mono font-black text-gray-900 dark:text-white"
                        />
                      </div>
                    </div>
                  </div>

                  {/* BLOQUE 3: MODALIDAD Y FECHAS */}
                  <div className="bg-slate-50/60 dark:bg-slate-800/40 p-4 rounded-2xl border border-slate-200/80 dark:border-slate-700/60 space-y-4">
                    <div className="flex items-center justify-between">
                      <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-2">
                        <span className="w-2 h-2 rounded-full bg-amber-500" />
                        3. Modalidad y Fechas
                      </div>
                      <label className="flex items-center gap-2 cursor-pointer select-none">
                        <input
                          type="checkbox"
                          checked={editForm.diferido}
                          onChange={e => setEditForm(f => ({ ...f, diferido: e.target.checked }))}
                          className="rounded border-gray-300 text-purple-600 focus:ring-purple-500 w-4 h-4"
                        />
                        <span className="text-xs font-bold text-gray-800 dark:text-gray-200">
                          ¿Es Cheque Diferido?
                        </span>
                      </label>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                      <div>
                        <label className="label-field mb-1">Fecha de Emisión *</label>
                        <input
                          type="date"
                          required
                          className="input-field text-xs font-mono"
                          value={editForm.fecha_emision}
                          onChange={e => setEditForm(f => ({ ...f, fecha_emision: e.target.value }))}
                        />
                      </div>
                      <div>
                        <label className="label-field mb-1">
                          Fecha de Vencimiento / Pago *
                        </label>
                        <input
                          type="date"
                          required
                          className="input-field text-xs font-mono font-bold text-purple-600 dark:text-purple-400"
                          value={editForm.fecha_pago}
                          onChange={e => setEditForm(f => ({ ...f, fecha_pago: e.target.value }))}
                        />
                      </div>
                      <div>
                        <label className="label-field mb-1">Fecha de Entrega</label>
                        <input
                          type="date"
                          className="input-field text-xs font-mono"
                          value={editForm.fecha_entrega}
                          onChange={e => setEditForm(f => ({ ...f, fecha_entrega: e.target.value }))}
                        />
                      </div>
                    </div>
                  </div>

                  {/* BLOQUE 4: ESTADO Y CLEARING BANCARIO */}
                  <div className="bg-slate-50/60 dark:bg-slate-800/40 p-4 rounded-2xl border border-slate-200/80 dark:border-slate-700/60 space-y-3">
                    <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400 flex items-center gap-2">
                      <span className="w-2 h-2 rounded-full bg-purple-500" />
                      4. Estado y Clearing Bancario
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-center">
                      <div>
                        <label className="label-field mb-1">
                          Estado Actual del Cheque <span className="text-red-500">*</span>
                        </label>
                        <select
                          className="input-field text-xs font-bold"
                          value={editForm.estado}
                          onChange={e => setEditForm(f => ({ ...f, estado: e.target.value }))}
                        >
                          <option value="pendiente">Pendiente de Entrega (en gaveta)</option>
                          <option value="entregado">Entregado a Proveedor (aguarda cobro / en tránsito)</option>
                          <option value="cobrado">Cobrado / Compensado en Banco (debitado)</option>
                          <option value="rechazado">Rechazado / Sin Fondos</option>
                          <option value="anulado">Anulado</option>
                          {!esEmitido && <option value="en_cartera">En Cartera</option>}
                          {!esEmitido && <option value="depositado">Depositado</option>}
                        </select>
                      </div>

                      {esEmitido && (
                        <div className="sm:col-span-2">
                          <label className="label-field mb-1">Clasificación de Obligación / Pasivo</label>
                          <select
                            className="input-field text-xs font-semibold"
                            value={editForm.clasificacion_pasivo}
                            onChange={e => setEditForm(f => ({ ...f, clasificacion_pasivo: e.target.value }))}
                          >
                            <option value="comercial">Comercial (Pago a Proveedor de Mercadería / Servicio)</option>
                            <option value="financiera">Financiera (Descuento de Cheques / Préstamo Financiero)</option>
                          </select>
                        </div>
                      )}

                      <div className="text-[11px] p-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white/70 dark:bg-slate-900/60">
                        {editForm.estado === "cobrado" ? (
                          <span className="text-emerald-700 dark:text-emerald-400 font-medium">
                            ✅ <strong>Compensado:</strong> El cheque se considera debitado por el banco.
                          </span>
                        ) : chequeAEditar.estado === "cobrado" && editForm.estado !== "cobrado" ? (
                          <span className="text-amber-700 dark:text-amber-400 font-bold">
                            ⚠️ <strong>Reversión activa:</strong> Se eliminará el débito bancario asociado y se restituirá el saldo de la cuenta.
                          </span>
                        ) : (
                          <span className="text-slate-600 dark:text-slate-400">
                            Estado: <strong>{statusConfig[editForm.estado]?.label || editForm.estado}</strong>.
                          </span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* BLOQUE 5: OBSERVACIONES Y NOTA DE AUDITORÍA */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="label-field mb-1">Concepto / Facturas Cubiertas</label>
                      <input
                        type="text"
                        className="input-field text-xs"
                        placeholder="Ej: Pago Fac 001-002-123456..."
                        value={editForm.concepto}
                        onChange={e => setEditForm(f => ({ ...f, concepto: e.target.value }))}
                      />
                    </div>
                    <div>
                      <label className="label-field mb-1">Motivo / Nota de la Modificación</label>
                      <input
                        type="text"
                        className="input-field text-xs"
                        placeholder="Ej: Corrección de número de cheque / Reversión de cobro..."
                        value={editForm.notas}
                        onChange={e => setEditForm(f => ({ ...f, notas: e.target.value }))}
                      />
                    </div>
                  </div>
                </div>

                {/* Footer siempre visible */}
                <div className="px-6 py-4 border-t border-gray-100 dark:border-slate-800 flex items-center justify-between bg-slate-50 dark:bg-slate-900 shrink-0">
                  <button
                    type="button"
                    onClick={() => setChequeAEditar(null)}
                    disabled={savingEdit}
                    className="btn-outline text-xs px-4 py-2"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={savingEdit || !editForm.numero.trim() || !editForm.beneficiario.trim() || montoNum <= 0}
                    className="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-black transition disabled:opacity-50 flex items-center gap-2 shadow-sm"
                  >
                    {savingEdit ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        <span>Guardando Cambios...</span>
                      </>
                    ) : (
                      <>
                        <Check className="w-4 h-4" />
                        <span>Guardar Modificación</span>
                      </>
                    )}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )
      })()}

      {/* MODAL DEPÓSITO / EFECTIVIZACIÓN DE CHEQUE RECIBIDO */}
      {chequeADepositar && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onClick={() => { if (!depositando) setChequeADepositar(null) }}>
          <div className="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl w-full max-w-md border border-blue-300/60 dark:border-blue-700/40 flex flex-col max-h-[90vh] overflow-hidden" onClick={e => e.stopPropagation()}>
            <div className="px-6 py-4 border-b border-gray-100 dark:border-slate-800 bg-gradient-to-r from-blue-500/15 via-blue-500/5 to-transparent flex items-center justify-between shrink-0">
              <div className="flex items-center gap-3">
                <div className="p-2.5 rounded-xl bg-blue-500/20 text-blue-600 dark:text-blue-400 border border-blue-400/30">
                  <Building2 className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-gray-900 dark:text-white">
                    {depositoModo === "depositado" ? "Depositar Cheque en Banco" : "Efectivizar Cheque Depositado"}
                  </h3>
                  <p className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5">
                    Cheque N° <strong className="font-mono text-blue-600 dark:text-blue-400">{chequeADepositar.numero}</strong> · {formatCurrency(chequeADepositar.monto, chequeADepositar.moneda)}
                  </p>
                </div>
              </div>
              <button
                type="button"
                disabled={depositando}
                onClick={() => setChequeADepositar(null)}
                className="p-1.5 rounded-lg text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 hover:bg-gray-100 dark:hover:bg-slate-800 disabled:opacity-40"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-6 space-y-4 flex-1 overflow-y-auto text-xs">
              <div className="bg-gray-50 dark:bg-slate-800/60 rounded-xl p-3 border border-gray-100 dark:border-slate-700 space-y-1">
                <div className="flex justify-between">
                  <span className="text-gray-400">Banco Emisor:</span>
                  <span className="font-bold text-gray-800 dark:text-gray-200">{chequeADepositar.banco_emisor || "—"}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-gray-400">Librador:</span>
                  <span className="font-bold text-gray-800 dark:text-gray-200">{chequeADepositar.librador_nombre || chequeADepositar.beneficiario || "—"}</span>
                </div>
              </div>

              <div>
                <label className="text-xs font-bold text-gray-700 dark:text-gray-300 block mb-1.5">
                  Cuenta Bancaria Destino <span className="text-red-500">*</span>
                </label>
                <select
                  className="input-field w-full text-xs"
                  value={depositoBankId}
                  onChange={e => setDepositoBankId(e.target.value)}
                >
                  <option value="">Seleccionar cuenta bancaria...</option>
                  {bankAccounts.map((b: any) => (
                    <option key={b.id} value={b.id}>
                      {b.alias || b.banco} ({b.numero_cuenta}) · {b.moneda}
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-bold text-gray-700 dark:text-gray-300 block mb-1.5">
                    N° de Boleta <span className="text-red-500">*</span>
                  </label>
                  <input
                    type="text"
                    placeholder="Ej: 42204308"
                    className="input-field w-full text-xs font-mono"
                    value={depositoBoleta}
                    onChange={e => setDepositoBoleta(e.target.value)}
                  />
                </div>
                <div>
                  <label className="text-xs font-bold text-gray-700 dark:text-gray-300 block mb-1.5">
                    Fecha de Depósito <span className="text-red-500">*</span>
                  </label>
                  <input
                    type="date"
                    className="input-field w-full text-xs font-mono"
                    value={depositoFecha}
                    onChange={e => setDepositoFecha(e.target.value)}
                  />
                </div>
              </div>

              <div className={`p-3 rounded-xl border text-[11px] ${
                depositoModo === "depositado"
                  ? "bg-blue-50 dark:bg-blue-950/40 border-blue-200 dark:border-blue-800/60 text-blue-800 dark:text-blue-200"
                  : "bg-emerald-50 dark:bg-emerald-950/40 border-emerald-200 dark:border-emerald-800/60 text-emerald-800 dark:text-emerald-200"
              }`}>
                {depositoModo === "depositado"
                  ? "El cheque quedará en estado Depositado / En Compensación vinculado a la cuenta elegida. Cuando acredite en banco, pulsá Efectivizar."
                  : "El cheque pasará a Cobrado y se acreditará automáticamente en la cuenta bancaria seleccionada (sin duplicar si la boleta ya vino en el extracto)."}
              </div>
            </div>

            <div className="px-6 py-4 border-t border-gray-100 dark:border-slate-800 flex items-center justify-between bg-slate-50 dark:bg-slate-900 shrink-0">
              <button
                type="button"
                disabled={depositando}
                onClick={() => setChequeADepositar(null)}
                className="btn-outline text-xs px-4 py-2 disabled:opacity-50"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={depositando || !depositoBankId || !depositoBoleta.trim()}
                onClick={handleConfirmarDeposito}
                className={`px-5 py-2.5 rounded-xl text-white text-xs font-black transition disabled:opacity-50 flex items-center gap-2 shadow-sm ${
                  depositoModo === "depositado" ? "bg-blue-600 hover:bg-blue-500" : "bg-emerald-600 hover:bg-emerald-500"
                }`}
              >
                {depositando ? (
                  <><Loader2 className="w-4 h-4 animate-spin" /><span>Procesando...</span></>
                ) : (
                  <><Check className="w-4 h-4" /><span>{depositoModo === "depositado" ? "Confirmar Depósito" : "Confirmar Efectivización"}</span></>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL IMPRESIÓN CHEQUE BANCO CONTINENTAL (EPSON LX-300+ ESC/P) */}
      <ImprimirChequeContinentalModal
        isOpen={showPrintModal}
        onClose={() => {
          setShowPrintModal(false)
          setChequeAImprimir(null)
        }}
        chequeData={chequeAImprimir}
        onChequeImpreso={() => {
          loadData()
        }}
      />
    </div>
  )
}
