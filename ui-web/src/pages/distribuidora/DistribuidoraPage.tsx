import { useEntityLookup, getCustomerName } from "../../hooks/useEntityLookup"
import { useState, useEffect } from "react"
import { useNavigate } from "react-router-dom"
import { api, COMPANY_ID } from "../../api"
import { useAuth } from "../../context/AuthContext"
import { useToast } from "../../context/ToastContext"
import {
  Search, Plus, Loader2, Ship, FileSignature, MapPin, CreditCard,
  BarChart3, Container, DollarSign, TrendingUp, Users, AlertTriangle,
  CheckCircle, XCircle, Truck, ShoppingBag, Globe, Anchor, RefreshCw,
  ClipboardList, Handshake, Percent, Sparkles, Trash2, Zap, ShieldAlert,
  ArrowRight, Check, Clock, User as UserIcon, Wallet, ClipboardCheck, Landmark,
} from "lucide-react"
import CustomerSearchInput, { CustomerOption } from "../../components/CustomerSearchInput"
import SupplierSearchInput from "../../components/SupplierSearchInput"
import CurrencyInput from "../../components/CurrencyInput"
import { useConfirm } from "../../components/ConfirmDialog"

const DIAS = ["Dom", "Lun", "Mar", "Mié", "Jue", "Vie", "Sáb"]
const RUTA_VACIA = { id: "", nombre: "", codigo: "", funcionario_codigo: "", division_id: "", zona: "", dias_semana: [] as number[] }

type Tab = "dashboard" | "importacion" | "acuerdos" | "rutas" | "credito"

const formatPYG = (n?: number | string) => {
  if (n == null) return "Gs 0"
  return "Gs " + Number(n).toLocaleString("es-PY")
}
const formatDate = (d?: string) => {
  if (!d) return "-"
  return new Date(d + "T00:00:00").toLocaleDateString("es-PY", { timeZone: "UTC" })
}
const StatusBadge = ({ status }: { status: string }) => {
  const colors: Record<string, string> = {
    activo: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-300",
    borrador: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400",
    pendiente: "bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300",
    en_transito: "bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300",
    en_aduanas: "bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-300",
    nacionalizado: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-300",
    en_almacen: "bg-purple-100 text-purple-800 dark:bg-purple-900/30 dark:text-purple-300",
    distribuido: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400",
    visitado: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-300",
    no_encontrado: "bg-rose-100 text-rose-800 dark:bg-rose-900/30 dark:text-rose-300",
    aprobado: "bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300",
    rechazado: "bg-rose-100 text-rose-800 dark:bg-rose-900/30 dark:text-rose-300",
  }
  return <span className={"px-2.5 py-0.5 rounded-full text-[11px] font-bold tracking-wide " + (colors[status] || "bg-slate-100 text-slate-600")}>{status.replace(/_/g, " ")}</span>
}


export default function DistribuidoraPage() {
  const navigate = useNavigate()
  useEntityLookup()
  const [custMap, setCustMap] = useState<Record<string, string>>({})

  useEffect(() => {
    api.customers.list({ limit: 1000 }).then((res: any) => {
      const list = Array.isArray(res) ? res : res?.data || []
      const map: Record<string, string> = {}
      list.forEach((c: any) => { if (c.id) map[c.id] = c.razon_social || c.nombre || c.ruc })
      setCustMap(map)
    }).catch(() => {})
  }, [])

  const { user } = useAuth()
  const companyId = COMPANY_ID
  const toast = useToast()
  const confirm = useConfirm()
  const [tab, setTab] = useState<Tab>("dashboard")
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState("")

  // Data states
  const [dashboard, setDashboard] = useState<any>(null)
  const [containers, setContainers] = useState<any[]>([])
  const [customerAgreements, setCustomerAgreements] = useState<any[]>([])
  const [routes, setRoutes] = useState<any[]>([])
  const [visits, setVisits] = useState<any[]>([])
  const [authorizations, setAuthorizations] = useState<any[]>([])
  const [routeCustomers, setRouteCustomers] = useState<any[]>([])

  // Form states
  const [showContainerForm, setShowContainerForm] = useState(false)
  const [contForm, setContForm] = useState<any>({ supplier_id: "", numero_contenedor: "", puerto_origen: "", puerto_destino: "", incoterm: "FOB", notas: "" })
  const [showAgreementForm, setShowAgreementForm] = useState(false)
  const [agrForm, setAgrForm] = useState<any>({ customer_id: "", numero: "", nombre: "", tipo: "precio_especial", fecha_inicio: "", fecha_fin: "", descuento_general_pct: 0, plazo_pago_dias: 0, limite_credito: 0 })
  const [showRouteForm, setShowRouteForm] = useState(false)
  const [routeForm, setRouteForm] = useState(RUTA_VACIA)
  const [opcionesRuta, setOpcionesRuta] = useState<{ vendedores: { codigo: string; nombre: string }[]; divisiones: { codigo: number; nombre: string }[] }>({ vendedores: [], divisiones: [] })
  const [buscarRuta, setBuscarRuta] = useState("")
  const [showVisitModal, setShowVisitModal] = useState(false)
  const [visitForm, setVisitForm] = useState<any>({ customer_id: "", fecha_planificada: "", estado: "pendiente" })
  const [showAuthForm, setShowAuthForm] = useState(false)
  const [authForm, setAuthForm] = useState<any>({ customer_id: "", monto_solicitado: 0, motivo: "" })
  const [showCreditForm, setShowCreditForm] = useState(false)
  const [creditForm, setCreditForm] = useState<any>({ customer_id: "", limite_credito: 0, dias_credito: 30 })
  const [showContainerDetail, setShowContainerDetail] = useState<any>(null)

  // Selected route for customers
  const [selectedRoute, setSelectedRoute] = useState<string>("")
  const [addCustomerRoute, setAddCustomerRoute] = useState("")
  const [selectedCustomerToAdd, setSelectedCustomerToAdd] = useState<CustomerOption | null>(null)
  const [optimizingRoute, setOptimizingRoute] = useState(false)

  // Crédito tab lookup
  const [searchedCreditCustomer, setSearchedCreditCustomer] = useState<CustomerOption | null>(null)
  const [creditDetails, setCreditDetails] = useState<any | null>(null)
  const [loadingCreditDetails, setLoadingCreditDetails] = useState(false)

  const handleLookupCredit = async (cust: CustomerOption) => {
    setSearchedCreditCustomer(cust)
    if (!companyId || !cust.id) return
    setLoadingCreditDetails(true)
    try {
      const res = await api.distribuidora.credit.get(companyId, cust.id)
      setCreditDetails(res)
    } catch (e: any) {
      toast.error("Error al consultar crédito", e.message || String(e))
    } finally {
      setLoadingCreditDetails(false)
    }
  }

  const fetchAll = async () => {
    if (!companyId) return
    setLoading(true)
    try {
      if (tab === "dashboard") {
        const d = await api.distribuidora.dashboard(companyId)
        setDashboard(d)
      } else if (tab === "importacion") {
        const c = await api.distribuidora.containers.list(companyId)
        setContainers(c)
      } else if (tab === "acuerdos") {
        const a = await api.distribuidora.customerAgreements.list(companyId)
        setCustomerAgreements(a)
      } else if (tab === "rutas") {
        const [r, v, o] = await Promise.all([
          api.distribuidora.routes.list(companyId),
          api.distribuidora.visits.list(companyId),
          api.distribuidora.routes.opciones(companyId),
        ])
        setRoutes(r); setVisits(v); setOpcionesRuta(o)
        if (selectedRoute) {
          const rc = await api.distribuidora.routes.customers.list(selectedRoute)
          setRouteCustomers(rc)
        }
      } else if (tab === "credito") {
        const a = await api.distribuidora.credit.authorizations.list(companyId)
        setAuthorizations(a)
      }
    } catch (e: any) { toast.error("Error", e.message) } finally { setLoading(false) }
  }

  useEffect(() => { fetchAll() }, [tab, companyId, selectedRoute])

  const handleCreateContainer = async () => {
    try {
      await api.distribuidora.containers.create(companyId, contForm)
      toast.success("Contenedor registrado")
      setShowContainerForm(false)
      setContForm({ supplier_id: "", numero_contenedor: "", puerto_origen: "", puerto_destino: "", incoterm: "FOB", notas: "" })
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleUpdateContainerStatus = async (id: string, estado: string) => {
    try {
      await api.distribuidora.containers.update(id, { estado })
      toast.success(`Estado actualizado a ${estado}`)
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleCalculateLanded = async (id: string) => {
    try {
      await api.distribuidora.containers.calculateLanded(id)
      toast.success("Costos landed calculados")
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleCreateAgreement = async () => {
    try {
      await api.distribuidora.customerAgreements.create(companyId, agrForm)
      toast.success("Acuerdo creado")
      setShowAgreementForm(false)
      setAgrForm({ customer_id: "", numero: "", nombre: "", tipo: "precio_especial", fecha_inicio: "", fecha_fin: "", descuento_general_pct: 0, plazo_pago_dias: 0, limite_credito: "" })
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleSaveRoute = async () => {
    const { id, ...datos } = { ...routeForm, nombre: routeForm.nombre.trim(), codigo: routeForm.codigo.trim(), division_id: Number(routeForm.division_id) }
    if (!datos.nombre || !datos.codigo || !datos.funcionario_codigo || !datos.division_id) return toast.error("Faltan datos", "Cargá nombre, número, vendedor y división.")
    try {
      if (id) await api.distribuidora.routes.update(id, datos)
      else await api.distribuidora.routes.create(companyId, datos)
      toast.success(id ? "Ruta actualizada" : "Ruta creada")
      setShowRouteForm(false)
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleDeleteRoute = async (r: any) => {
    if (!await confirm({ title: "Eliminar ruta", message: `¿Eliminar la ruta ${r.nombre}?`, confirmText: "Eliminar" })) return
    try {
      await api.distribuidora.routes.remove(r.id)
      toast.success("Ruta eliminada")
      setSelectedRoute("")
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleCreateVisit = async () => {
    if (!selectedRoute) return toast.error("Error", "Seleccioná una ruta primero")
    try {
      await api.distribuidora.visits.create(selectedRoute, visitForm)
      toast.success("Visita planificada")
      setShowVisitModal(false)
      setVisitForm({ customer_id: "", fecha_planificada: "", estado: "pendiente" })
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleCompleteVisit = async (visitId: string) => {
    try {
      await api.distribuidora.visits.complete(visitId, { estado: "visitado" })
      toast.success("Visita completada")
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleAddRouteCustomer = async () => {
    if (!selectedRoute || !addCustomerRoute) return
    try {
      const datos = { customer_id: addCustomerRoute }
      const r = await api.distribuidora.routes.customers.add(selectedRoute, datos)
      if (r.confirmar) {
        if (!await confirm({ title: "Cliente en otra ruta", message: r.confirmar, confirmText: "Agregar", variant: "warning" })) return
        await api.distribuidora.routes.customers.add(selectedRoute, { ...datos, confirmar: true })
      }
      toast.success("Cliente agregado a ruta")
      setAddCustomerRoute("")
      setSelectedCustomerToAdd(null)
      fetchAll()
    } catch (e: any) { toast.error("No se agregó", e.message) }
  }

  const handleRemoveRouteCustomer = async (rcId: string) => {
    if (!await confirm({ title: "Quitar cliente", message: "¿Quitar este cliente de la ruta?", confirmText: "Quitar" })) return
    try {
      await api.distribuidora.routes.customers.remove(rcId)
      toast.success("Cliente removido de la ruta")
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleOptimizeRoute = async () => {
    if (!selectedRoute) return
    setOptimizingRoute(true)
    try {
      const res = await api.distribuidora.routes.optimize(selectedRoute)
      toast.success("Ruta Optimizada (Google Routes TSP)", res.message || "Secuencia óptima calculada y enviada al vendedor.")
      fetchAll()
    } catch (e: any) {
      toast.error("Error de Optimización", e.message || "No se pudo optimizar el recorrido")
    } finally {
      setOptimizingRoute(false)
    }
  }


  const handleCreateAuth = async () => {
    try {
      await api.distribuidora.credit.authorizations.create(companyId, authForm)
      toast.success("Solicitud de crédito creada")
      setShowAuthForm(false)
      setAuthForm({ customer_id: "", monto_solicitado: "", motivo: "" })
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleApproveAuth = async (id: string, monto: number) => {
    try {
      await api.distribuidora.credit.authorizations.approve(id, monto, user?.id || "")
      toast.success("Autorización aprobada")
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleRejectAuth = async (id: string) => {
    try {
      await api.distribuidora.credit.authorizations.reject(id)
      toast.success("Autorización rechazada")
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  const handleSetCredit = async () => {
    try {
      await api.distribuidora.credit.update(companyId, creditForm.customer_id, { limite_credito: Number(creditForm.limite_credito), dias_credito: creditForm.dias_credito })
      toast.success("Límite de crédito actualizado")
      setShowCreditForm(false)
      setCreditForm({ customer_id: "", limite_credito: "", dias_credito: 0 })
      fetchAll()
    } catch (e: any) { toast.error("Error", e.message) }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Distribuidora</h1>
          <p className="text-sm text-gray-500">Importación, acuerdos con clientes, ruteo de venta, gestión de crédito</p>
        </div>
        <div className="flex gap-2">
          {tab === "importacion" && <button onClick={() => setShowContainerForm(true)} className="btn-primary flex items-center gap-2"><Plus className="w-4 h-4" />Nuevo contenedor</button>}
          {tab === "acuerdos" && <button onClick={() => setShowAgreementForm(true)} className="btn-primary flex items-center gap-2"><Plus className="w-4 h-4" />Nuevo acuerdo</button>}
          {tab === "rutas" && <button onClick={() => { setRouteForm(RUTA_VACIA); setShowRouteForm(true) }} className="btn-primary flex items-center gap-2"><Plus className="w-4 h-4" />Nueva ruta</button>}
          {tab === "credito" && <button onClick={() => setShowAuthForm(true)} className="btn-primary flex items-center gap-2"><Plus className="w-4 h-4" />Solicitar autorización</button>}
        </div>
      </div>

      <div className="flex gap-1 bg-gray-100 dark:bg-gray-800 rounded-xl p-1 w-fit flex-wrap">
        {[
          { k: "dashboard" as Tab, l: "Dashboard", i: BarChart3 },
          { k: "importacion" as Tab, l: "Importación", i: Ship },
          { k: "acuerdos" as Tab, l: "Acuerdos Clientes", i: Handshake },
          { k: "rutas" as Tab, l: "Ruteo", i: MapPin },
          { k: "credito" as Tab, l: "Crédito", i: CreditCard },
        ].map(({ k, l, i: Icon }) => (
          <button key={k} onClick={() => setTab(k)}
            className={"flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-bold transition-all " +
              (tab === k ? "bg-white dark:bg-slate-700 shadow-sm text-gray-900 dark:text-white" : "text-gray-500 hover:text-gray-700")}>
            <Icon className="w-4 h-4" />{l}
          </button>
        ))}
      </div>

      <div className="flex gap-2 flex-wrap">
        {[
          { path: "/distribuidora/rendiciones", label: "Mis rendiciones", Icon: Wallet },
          { path: "/distribuidora/liquidaciones", label: "Liquidaciones", Icon: ClipboardCheck },
          { path: "/distribuidora/tesoreria", label: "Tesorería", Icon: Landmark },
          { path: "/distribuidora/despacho", label: "Despacho", Icon: Truck },
          { path: "/distribuidora/mi-viaje", label: "Mi Viaje", Icon: MapPin },
        ].map(({ path, label, Icon }) => (
          <button key={path} onClick={() => navigate(path)}
            className="flex items-center gap-2 text-sm font-medium text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-lg px-3 py-1.5 transition">
            <Icon className="w-4 h-4" />{label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="flex justify-center py-16"><Loader2 className="w-8 h-8 animate-spin text-blue-600" /></div>
      ) : tab === "dashboard" ? (
        <div className="space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
              <div className="flex items-center gap-3">
                <div className="w-11 h-11 rounded-xl bg-blue-50 dark:bg-blue-950/50 border border-blue-200 dark:border-blue-800 flex items-center justify-center shrink-0">
                  <Users className="w-5 h-5 text-blue-600 dark:text-blue-400" />
                </div>
                <div>
                  <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Total Clientes Mayoristas</p>
                  <p className="text-2xl font-bold font-mono text-slate-900 dark:text-white">{dashboard?.total_clientes || 0}</p>
                </div>
              </div>
            </div>
            <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
              <div className="flex items-center gap-3">
                <div className="w-11 h-11 rounded-xl bg-emerald-50 dark:bg-emerald-950/50 border border-emerald-200 dark:border-emerald-800 flex items-center justify-center shrink-0">
                  <DollarSign className="w-5 h-5 text-emerald-600 dark:text-emerald-400" />
                </div>
                <div>
                  <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Ventas del Mes</p>
                  <p className="text-2xl font-bold font-mono text-emerald-600 dark:text-emerald-400">{formatPYG(dashboard?.ventas_mes)}</p>
                </div>
              </div>
            </div>
            <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
              <div className="flex items-center gap-3">
                <div className="w-11 h-11 rounded-xl bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800 flex items-center justify-center shrink-0">
                  <AlertTriangle className="w-5 h-5 text-amber-600 dark:text-amber-400" />
                </div>
                <div>
                  <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Facturas Vencidas</p>
                  <div className="flex items-baseline gap-2">
                    <p className="text-2xl font-bold font-mono text-amber-600 dark:text-amber-400">{dashboard?.facturas_vencidas || 0}</p>
                    <span className="text-xs font-mono font-bold text-rose-500">{formatPYG(dashboard?.monto_vencido)}</span>
                  </div>
                </div>
              </div>
            </div>
            <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
              <div className="flex items-center gap-3">
                <div className="w-11 h-11 rounded-xl bg-purple-50 dark:bg-purple-950/50 border border-purple-200 dark:border-purple-800 flex items-center justify-center shrink-0">
                  <Ship className="w-5 h-5 text-purple-600 dark:text-purple-400" />
                </div>
                <div>
                  <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Contenedores en Tránsito</p>
                  <p className="text-2xl font-bold font-mono text-purple-600 dark:text-purple-400">{dashboard?.contenedores_en_transito || 0}</p>
                </div>
              </div>
            </div>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-rose-50 dark:bg-rose-950/50 border border-rose-200 dark:border-rose-800 flex items-center justify-center shrink-0">
                  <ShieldAlert className="w-5 h-5 text-rose-600 dark:text-rose-400" />
                </div>
                <div>
                  <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Clientes Bloqueados por Mora</p>
                  <p className="text-xl font-bold font-mono text-rose-600 dark:text-rose-400">{dashboard?.clientes_bloqueados || 0}</p>
                </div>
              </div>
            </div>
            <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-orange-50 dark:bg-orange-950/50 border border-orange-200 dark:border-orange-800 flex items-center justify-center shrink-0">
                  <PackageIcon className="w-5 h-5 text-orange-600 dark:text-orange-400" />
                </div>
                <div>
                  <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Productos Bajo Stock de Reposición</p>
                  <p className="text-xl font-bold font-mono text-orange-600 dark:text-orange-400">{dashboard?.productos_bajo_stock || 0}</p>
                </div>
              </div>
            </div>
            <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-blue-50 dark:bg-blue-950/50 border border-blue-200 dark:border-blue-800 flex items-center justify-center shrink-0">
                  <MapPin className="w-5 h-5 text-blue-600 dark:text-blue-400" />
                </div>
                <div>
                  <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">Visitas de Preventa Hoy</p>
                  <p className="text-xl font-bold font-mono text-slate-900 dark:text-white">
                    {dashboard?.visitas_completadas_hoy || 0} <span className="text-sm font-normal text-slate-400">/ {dashboard?.visitas_hoy || 0}</span>
                  </p>
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : tab === "importacion" ? (
        <div>
          <div className="relative w-72 mb-4">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
            <input className="input-field pl-10" placeholder="Buscar contenedor..." value={search} onChange={e => setSearch(e.target.value)} />
          </div>
          <div className="card overflow-hidden">
            <table className="w-full">
              <thead><tr className="table-header">
                <th className="table-cell">Contenedor</th><th className="table-cell">Origen → Destino</th>
                <th className="table-cell">Incoterm</th><th className="table-cell">Estado</th>
                <th className="table-cell text-right">FOB</th><th className="table-cell text-right">Landed</th>
                <th className="table-cell">Acciones</th>
              </tr></thead>
              <tbody>
                {containers.filter(c => !search || c.numero_contenedor?.includes(search)).map(c => (
                  <tr key={c.id} className="table-row">
                    <td className="table-td font-mono text-xs font-bold text-primary">{c.numero_contenedor}</td>
                    <td className="table-td text-sm">{c.puerto_origen} → {c.puerto_destino}</td>
                    <td className="table-td"><span className="text-xs bg-gray-100 dark:bg-gray-700 px-2 py-0.5 rounded font-bold">{c.incoterm}</span></td>
                    <td className="table-td"><StatusBadge status={c.estado} /></td>
                    <td className="table-td text-right font-mono">{formatPYG(c.valor_fob_total)}</td>
                    <td className="table-td text-right font-mono font-bold">{formatPYG(c.costo_landed_total)}</td>
                    <td className="table-td">
                      <div className="flex gap-1">
                        <button onClick={() => setShowContainerDetail(c)} className="p-1.5 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-700 text-gray-500" title="Detalle"><Search className="w-4 h-4" /></button>
                        {c.estado === "en_transito" && <button onClick={() => handleUpdateContainerStatus(c.id, "en_aduanas")} className="p-1.5 rounded-lg hover:bg-yellow-50 dark:hover:bg-yellow-900/20 text-yellow-600" title="En aduanas"><AlertTriangle className="w-4 h-4" /></button>}
                        {c.estado === "en_aduanas" && <button onClick={() => { handleUpdateContainerStatus(c.id, "nacionalizado"); handleCalculateLanded(c.id) }} className="p-1.5 rounded-lg hover:bg-green-50 dark:hover:bg-green-900/20 text-green-600" title="Nacionalizar"><CheckCircle className="w-4 h-4" /></button>}
                        {c.estado === "nacionalizado" && <button onClick={() => handleUpdateContainerStatus(c.id, "en_almacen")} className="p-1.5 rounded-lg hover:bg-purple-50 dark:hover:bg-purple-900/20 text-purple-600" title="A almacén"><PackageIcon className="w-4 h-4" /></button>}
                        <button onClick={() => handleCalculateLanded(c.id)} className="p-1.5 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-900/20 text-blue-600" title="Calcular costos"><DollarSign className="w-4 h-4" /></button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {showContainerDetail && (
            <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowContainerDetail(null)}>
              <div className="bg-white dark:bg-slate-800 rounded-2xl p-6 w-full max-w-2xl max-h-[80vh] overflow-y-auto" onClick={e => e.stopPropagation()}>
                <h2 className="text-lg font-bold mb-4">{showContainerDetail.numero_contenedor}</h2>
                <div className="grid grid-cols-2 gap-4 text-sm mb-4">
                  <div><span className="text-gray-500">Origen:</span> {showContainerDetail.puerto_origen}</div>
                  <div><span className="text-gray-500">Destino:</span> {showContainerDetail.puerto_destino}</div>
                  <div><span className="text-gray-500">Incoterm:</span> {showContainerDetail.incoterm}</div>
                  <div><span className="text-gray-500">Estado:</span> {showContainerDetail.estado}</div>
                  {showContainerDetail.flete_total > 0 && <div><span className="text-gray-500">Flete:</span> {formatPYG(showContainerDetail.flete_total)}</div>}
                  {showContainerDetail.arancel_total > 0 && <div><span className="text-gray-500">Arancel:</span> {formatPYG(showContainerDetail.arancel_total)}</div>}
                  <div className="col-span-2 font-bold text-primary">Costo Landed: {formatPYG(showContainerDetail.costo_landed_total)}</div>
                </div>
                <div className="text-xs text-gray-400">{showContainerDetail.notas}</div>
                <button onClick={() => setShowContainerDetail(null)} className="btn-primary mt-4">Cerrar</button>
              </div>
            </div>
          )}
        </div>
      ) : tab === "acuerdos" ? (
        <div className="card overflow-hidden">
          <div className="relative w-72 mb-4">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
            <input className="input-field pl-10" placeholder="Buscar acuerdo..." value={search} onChange={e => setSearch(e.target.value)} />
          </div>
          <table className="w-full">
            <thead><tr className="table-header">
              <th className="table-cell">Número</th><th className="table-cell">Nombre</th><th className="table-cell">Tipo</th>
              <th className="table-cell">Inicio</th><th className="table-cell">Fin</th>
              <th className="table-cell text-right">Dto. %</th><th className="table-cell text-right">Límite</th><th className="table-cell">Estado</th>
            </tr></thead>
            <tbody>
              {customerAgreements.filter(a => !search || a.nombre?.toLowerCase().includes(search.toLowerCase()) || a.numero?.includes(search)).map(a => (
                <tr key={a.id} className="table-row">
                  <td className="table-td font-mono text-xs font-bold text-primary">{a.numero}</td>
                  <td className="table-td font-medium">{a.nombre}</td>
                  <td className="table-td"><span className="text-xs bg-gray-100 dark:bg-gray-700 px-2 py-0.5 rounded-full">{a.tipo}</span></td>
                  <td className="table-td text-sm">{formatDate(a.fecha_inicio)}</td>
                  <td className="table-td text-sm">{formatDate(a.fecha_fin)}</td>
                  <td className="table-td text-right">{a.descuento_general_pct}%</td>
                  <td className="table-td text-right font-mono">{formatPYG(a.limite_credito)}</td>
                  <td className="table-td"><StatusBadge status={a.estado} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : tab === "rutas" ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="col-span-1 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="font-bold text-gray-900 dark:text-white">Rutas de Preventa</h3>
              <span className="text-xs text-slate-500">{routes.length} configuradas</span>
            </div>
            <input className="input-field" name="buscar_ruta" placeholder="Buscar por ruta, vendedor o división" value={buscarRuta} onChange={e => setBuscarRuta(e.target.value)} />
            <div className="space-y-2 max-h-[70vh] overflow-y-auto">
              {routes.filter(r => [r.nombre, r.codigo, r.codigo_legacy, r.vendedor, r.funcionario_codigo, r.division].join(" ").toLowerCase().includes(buscarRuta.trim().toLowerCase())).map(r => (
                <button key={r.id} onClick={() => setSelectedRoute(r.id)}
                  className={"w-full text-left p-3.5 rounded-2xl border transition-all " + (selectedRoute === r.id ? "border-blue-500 bg-blue-50/50 dark:bg-blue-950/20 shadow-sm" : "border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:border-slate-300")}>
                  <p className="font-bold text-sm text-slate-900 dark:text-white">{r.nombre}</p>
                  <p className="text-xs text-slate-500">{r.codigo || r.codigo_legacy} · {r.division || "Sin división"} · {(r.dias_semana || []).map((d: number) => DIAS[d]).join(", ") || "Todos los días"} · {r.clientes} clientes</p>
                  <div className="flex items-center gap-1.5 text-xs text-slate-500 mt-2 pt-2 border-t border-slate-100 dark:border-slate-800/80">
                    <UserIcon className="w-3.5 h-3.5 text-slate-400" />
                    <span>Preventista:</span>
                    <span className="font-bold text-slate-800 dark:text-slate-200">{r.vendedor || r.funcionario_codigo || "No asignado"}</span>
                  </div>
                </button>
              ))}
            </div>
          </div>
          <div className="col-span-2 space-y-4">
            {selectedRoute ? (
              <>
                <div className="p-4 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 shadow-sm space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <h3 className="font-bold text-gray-900 dark:text-white flex items-center gap-2">
                        Clientes de la ruta
                        <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300">
                          {routeCustomers.length} total
                        </span>
                        <span className="text-xs font-semibold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-300">
                          {routeCustomers.filter((rc: any) => rc.tiene_gps).length} con GPS
                        </span>
                      </h3>
                      <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                        El supervisor estructura el orden de visita; el preventista lo recibe estructurado en su app Inteliforce.
                      </p>
                    </div>
                    {(() => { const r = routes.find(x => x.id === selectedRoute); return r && (
                      <div className="flex gap-2 ml-auto">
                        <button className="btn-secondary text-xs" onClick={() => { setRouteForm({ id: r.id, nombre: r.nombre, codigo: r.codigo || r.codigo_legacy || "", funcionario_codigo: r.funcionario_codigo || "", division_id: String(r.division_id || ""), zona: r.zona || "", dias_semana: r.dias_semana || [] }); setShowRouteForm(true) }}>Editar ruta</button>
                        <button className="btn-secondary text-xs" onClick={() => handleDeleteRoute(r)}>Eliminar ruta</button>
                      </div>
                    ) })()}
                    <button
                      onClick={handleOptimizeRoute}
                      disabled={optimizingRoute || routeCustomers.filter((rc: any) => rc.tiene_gps).length < 2}
                      className="text-xs px-3.5 py-2 rounded-xl font-bold flex items-center gap-1.5 bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-700 hover:to-teal-700 text-white shadow-sm disabled:opacity-50 disabled:cursor-not-allowed transition-all"
                      title={routeCustomers.filter((rc: any) => rc.tiene_gps).length < 2 ? "Se requieren al menos 2 clientes con ubicación GPS" : "Calcular el mejor camino con Google Routes API (TSP)"}
                    >
                      {optimizingRoute ? (
                        <>
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          <span>Calculando TSP...</span>
                        </>
                      ) : (
                        <>
                          <Sparkles className="w-3.5 h-3.5 text-amber-300" />
                          <span>⚡ Optimizar con Google Routes</span>
                        </>
                      )}
                    </button>
                  </div>

                  {/* Selector ágil de cliente con búsqueda predictiva */}
                  <div className="pt-2 border-t border-slate-100 dark:border-slate-800 flex flex-col sm:flex-row gap-2 items-end sm:items-center">
                    <div className="w-full sm:flex-1">
                      <CustomerSearchInput
                        placeholder="Buscar cliente por Razón Social o RUC para agregarlo a la ruta..."
                        customerId={selectedCustomerToAdd?.id}
                        onSelectCustomer={(c) => {
                          setSelectedCustomerToAdd(c)
                          setAddCustomerRoute(c.id)
                        }}
                        onClear={() => {
                          setSelectedCustomerToAdd(null)
                          setAddCustomerRoute("")
                        }}
                        showGpsBadge={true}
                      />
                    </div>
                    <button
                      type="button"
                      onClick={handleAddRouteCustomer}
                      disabled={!selectedCustomerToAdd && !addCustomerRoute}
                      className="btn-primary text-xs px-4 py-2 shrink-0 rounded-xl disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-1.5 font-bold"
                    >
                      <Plus className="w-4 h-4" />
                      <span>Agregar a Ruta</span>
                    </button>
                  </div>
                </div>

                <div className="card overflow-hidden">
                  <table className="w-full text-left">
                    <thead>
                      <tr className="table-header">
                        <th className="table-cell w-16">Orden</th>
                        <th className="table-cell">Cliente</th>
                        <th className="table-cell">Dirección</th>
                        <th className="table-cell">Ubicación GPS</th>
                        <th className="table-cell">Día</th>
                        <th className="table-cell text-right">Acción</th>
                      </tr>
                    </thead>
                    <tbody>
                      {routeCustomers.length === 0 ? (
                        <tr>
                          <td colSpan={6} className="text-center py-8 text-gray-400">
                            Esta ruta no tiene clientes asignados. Agregá clientes arriba.
                          </td>
                        </tr>
                      ) : (
                        routeCustomers.map((rc: any) => (
                          <tr key={rc.id} className="table-row">
                            <td className="table-td">
                              <span className="font-bold font-mono text-xs px-2 py-0.5 rounded bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-300">
                                #{rc.orden_visita}
                              </span>
                            </td>
                            <td className="table-td">
                              <p className="font-semibold text-xs text-gray-900 dark:text-white">
                                {rc.customer_nombre || getCustomerName(rc.customer_id)}
                              </p>
                              <p className="font-mono text-[10px] text-gray-400">Cód. {rc.customer_codigo || "-"}</p>
                            </td>
                            <td className="table-td text-xs text-gray-500 max-w-[180px] truncate">
                              {rc.customer_direccion || "-"}
                            </td>
                            <td className="table-td">
                              {rc.tiene_gps ? (
                                <span className="inline-flex items-center gap-1 text-[11px] font-mono px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300">
                                  <MapPin className="w-3 h-3 text-emerald-600" />
                                  {rc.latitud?.toFixed(4)}, {rc.longitud?.toFixed(4)}
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
                                  <AlertTriangle className="w-3 h-3 text-amber-600" />
                                  Sin GPS
                                </span>
                              )}
                            </td>
                            <td className="table-td text-xs">
                              {rc.dia_semana != null ? DIAS[rc.dia_semana] : "-"}
                            </td>
                            <td className="table-td text-right">
                              <button
                                onClick={() => handleRemoveRouteCustomer(rc.id)}
                                className="p-1 hover:bg-red-50 text-gray-400 hover:text-red-600 rounded transition-colors"
                                title="Remover de la ruta"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
                <div className="flex items-center justify-between">
                  <h3 className="font-bold text-gray-900 dark:text-white">Visitas</h3>
                  <button onClick={() => { if (selectedRoute) setShowVisitModal(true) }} className="btn-primary text-xs flex items-center gap-1"><Plus className="w-3 h-3" />Planificar visita</button>
                </div>
                <div className="card overflow-hidden">
                  <table className="w-full">
                    <thead><tr className="table-header"><th className="table-cell">Cliente</th><th className="table-cell">Fecha</th><th className="table-cell">Estado</th><th className="table-cell">Resultado</th><th className="table-cell text-right">Cobrado</th><th className="table-cell">Acciones</th></tr></thead>
                    <tbody>
                      {visits.filter(v => v.route_id === selectedRoute).length === 0 ? (
                        <tr><td colSpan={6} className="text-center py-8 text-gray-400">Sin visitas planificadas</td></tr>
                      ) : visits.filter(v => v.route_id === selectedRoute).slice(0, 20).map(v => (
                        <tr key={v.id} className="table-row">
                          <td className="table-td font-mono text-xs">{getCustomerName(v.customer_id)}</td>
                          <td className="table-td text-sm">{formatDate(v.fecha_planificada)}</td>
                          <td className="table-td"><StatusBadge status={v.estado} /></td>
                          <td className="table-td text-xs">{v.resultado || "-"}</td>
                          <td className="table-td text-right font-mono">{formatPYG(v.monto_cobrado)}</td>
                          <td className="table-td">
                            {v.estado === "pendiente" && <button onClick={() => handleCompleteVisit(v.id)} className="text-xs btn-primary px-2 py-1">Completar</button>}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : (
              <div className="flex items-center justify-center h-48 text-gray-400">Seleccioná una ruta para ver detalles</div>
            )}
          </div>
        </div>
      ) : (
        /* crédito tab con buscador vivo y tarjetas métricas */
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="font-bold text-gray-900 dark:text-white">Límites de Crédito</h3>
                <p className="text-xs text-slate-500">Consultá o asigná límites y plazos a clientes mayoristas</p>
              </div>
              <button
                onClick={() => {
                  setCreditForm({
                    customer_id: searchedCreditCustomer?.id || "",
                    limite_credito: creditDetails?.limite_credito || 0,
                    dias_credito: creditDetails?.dias_credito || 15,
                  })
                  setShowCreditForm(true)
                }}
                className="btn-primary text-xs px-3.5 py-1.5 rounded-xl font-bold flex items-center gap-1.5"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Configurar límite</span>
              </button>
            </div>

            {/* Buscador interactivo de cliente para crédito */}
            <div className="p-4 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm space-y-3">
              <label className="text-xs font-bold text-slate-700 dark:text-slate-300 block">
                Buscar cliente para consultar saldo y límite:
              </label>
              <CustomerSearchInput
                customerId={searchedCreditCustomer?.id}
                onSelectCustomer={handleLookupCredit}
                onClear={() => {
                  setSearchedCreditCustomer(null)
                  setCreditDetails(null)
                }}
                placeholder="Escribí el nombre, razón social o RUC del cliente..."
              />

              {loadingCreditDetails ? (
                <div className="py-8 flex justify-center">
                  <Loader2 className="w-6 h-6 animate-spin text-blue-500" />
                </div>
              ) : creditDetails && searchedCreditCustomer ? (
                <div className="pt-3 border-t border-slate-100 dark:border-slate-800 space-y-3">
                  <div className="grid grid-cols-2 gap-3 text-xs">
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700/60">
                      <span className="text-slate-500 text-[11px] block">Límite Total Aprobado</span>
                      <span className="text-base font-bold font-mono text-slate-900 dark:text-white">
                        {formatPYG(creditDetails.limite_credito)}
                      </span>
                    </div>
                    <div className="p-3 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800/60">
                      <span className="text-emerald-700 dark:text-emerald-400 text-[11px] block">Crédito Disponible</span>
                      <span className="text-base font-bold font-mono text-emerald-700 dark:text-emerald-300">
                        {formatPYG(creditDetails.limite_disponible)}
                      </span>
                    </div>
                    <div className="p-3 rounded-xl bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/60">
                      <span className="text-amber-700 dark:text-amber-400 text-[11px] block">Saldo en Uso / Deuda</span>
                      <span className="text-base font-bold font-mono text-amber-700 dark:text-amber-300">
                        {formatPYG(creditDetails.saldo_utilizado)}
                      </span>
                    </div>
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700/60">
                      <span className="text-slate-500 text-[11px] block">Estado Crediticio</span>
                      <div className="mt-1">
                        {creditDetails.bloqueado_por_mora ? (
                          <span className="inline-flex items-center gap-1 text-[11px] font-bold text-rose-700 bg-rose-100 dark:bg-rose-950/60 px-2 py-0.5 rounded-full">
                            <ShieldAlert className="w-3 h-3" /> Bloqueado por mora
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-[11px] font-bold text-emerald-700 bg-emerald-100 dark:bg-emerald-950/60 px-2 py-0.5 rounded-full">
                            <Check className="w-3 h-3" /> Habilitado Normal
                          </span>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="flex justify-end pt-1">
                    <button
                      onClick={() => {
                        setCreditForm({
                          customer_id: searchedCreditCustomer.id,
                          limite_credito: creditDetails.limite_credito || 0,
                          dias_credito: creditDetails.dias_credito || 15,
                        })
                        setShowCreditForm(true)
                      }}
                      className="text-xs font-bold text-blue-600 hover:text-blue-700 dark:text-blue-400 flex items-center gap-1"
                    >
                      <span>Modificar límite de este cliente</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ) : (
                <div className="p-4 rounded-xl border border-dashed border-slate-200 dark:border-slate-800 text-center text-xs text-slate-400">
                  Seleccioná un cliente arriba para ver en vivo su límite, deuda pendiente y disponibilidad para nuevos pedidos.
                </div>
              )}
            </div>
          </div>

          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="font-bold text-gray-900 dark:text-white">Autorizaciones Excepcionales</h3>
                <p className="text-xs text-slate-500">Aprobación de pedidos que exceden el límite</p>
              </div>
              <button onClick={() => setShowAuthForm(true)} className="btn-primary text-xs px-3.5 py-1.5 rounded-xl font-bold flex items-center gap-1.5">
                <Plus className="w-3.5 h-3.5" />
                <span>Nueva solicitud</span>
              </button>
            </div>
            <div className="card overflow-hidden">
              <table className="w-full">
                <thead><tr className="table-header"><th className="table-cell">Cliente</th><th className="table-cell text-right">Solicitado</th><th className="table-cell text-right">Autorizado</th><th className="table-cell">Estado</th><th className="table-cell">Acciones</th></tr></thead>
                <tbody>
                  {authorizations.length === 0 ? (
                    <tr><td colSpan={5} className="text-center py-8 text-gray-400">Sin autorizaciones registradas</td></tr>
                  ) : authorizations.map(a => (
                    <tr key={a.id} className="table-row">
                      <td className="table-td font-semibold text-xs text-slate-800 dark:text-slate-200">{getCustomerName(a.customer_id)}</td>
                      <td className="table-td text-right font-mono">{formatPYG(a.monto_solicitado)}</td>
                      <td className="table-td text-right font-mono font-bold text-emerald-600">{a.monto_autorizado ? formatPYG(a.monto_autorizado) : "-"}</td>
                      <td className="table-td"><StatusBadge status={a.estado} /></td>
                      <td className="table-td">
                        {a.estado === "pendiente" && (
                          <div className="flex gap-1">
                            <button onClick={() => handleApproveAuth(a.id, a.monto_solicitado)} className="p-1.5 rounded-lg hover:bg-green-50 text-green-600" title="Aprobar"><CheckCircle className="w-4 h-4" /></button>
                            <button onClick={() => handleRejectAuth(a.id)} className="p-1.5 rounded-lg hover:bg-red-50 text-red-600" title="Rechazar"><XCircle className="w-4 h-4" /></button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Modals */}
      {showContainerForm && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowContainerForm(false)}>
          <div className="bg-white dark:bg-slate-800 rounded-2xl p-6 w-full max-w-lg max-h-[80vh] overflow-y-auto" onClick={e => e.stopPropagation()}>
            <h2 className="text-lg font-bold mb-4 text-slate-900 dark:text-white">Nuevo Contenedor de Importación</h2>
            <div className="space-y-3">
              <SupplierSearchInput
                label="Proveedor Internacional *"
                supplierId={contForm.supplier_id}
                onSelectSupplier={s => setContForm({ ...contForm, supplier_id: s.id || "" })}
                onClear={() => setContForm({ ...contForm, supplier_id: "" })}
                required
              />
              <div>
                <label className="label-field">Número de Contenedor *</label>
                <input
                  className="input-field font-mono uppercase"
                  placeholder="Ej: MSCU1234567"
                  value={contForm.numero_contenedor}
                  onChange={e => setContForm({ ...contForm, numero_contenedor: e.target.value })}
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div><label className="label-field">Puerto origen</label><input className="input-field" placeholder="Ej: Santos, Brasil" value={contForm.puerto_origen} onChange={e => setContForm({ ...contForm, puerto_origen: e.target.value })} /></div>
                <div><label className="label-field">Puerto destino</label><input className="input-field" placeholder="Ej: Villeta, Paraguay" value={contForm.puerto_destino} onChange={e => setContForm({ ...contForm, puerto_destino: e.target.value })} /></div>
              </div>
              <div><label className="label-field">Incoterm</label><select className="input-field" value={contForm.incoterm} onChange={e => setContForm({ ...contForm, incoterm: e.target.value })}>
                <option value="FOB">FOB (Free on Board)</option><option value="CIF">CIF (Cost, Insurance & Freight)</option><option value="EXW">EXW (Ex Works)</option><option value="DDP">DDP (Delivered Duty Paid)</option>
              </select></div>
              <div><label className="label-field">Notas / Referencias</label><textarea className="input-field" rows={3} value={contForm.notas} onChange={e => setContForm({ ...contForm, notas: e.target.value })} /></div>
            </div>
            <div className="flex gap-3 mt-6">
              <button onClick={() => setShowContainerForm(false)} className="btn-secondary flex-1">Cancelar</button>
              <button onClick={handleCreateContainer} className="btn-primary flex-1">Crear Contenedor</button>
            </div>
          </div>
        </div>
      )}

      {showAgreementForm && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowAgreementForm(false)}>
          <div className="bg-white dark:bg-slate-800 rounded-2xl p-6 w-full max-w-lg max-h-[85vh] overflow-y-auto" onClick={e => e.stopPropagation()}>
            <h2 className="text-lg font-bold mb-4 text-slate-900 dark:text-white">Nuevo Acuerdo Comercial con Cliente</h2>
            <div className="space-y-3">
              <CustomerSearchInput
                label="Cliente Mayorista *"
                customerId={agrForm.customer_id}
                onSelectCustomer={c => setAgrForm({ ...agrForm, customer_id: c.id })}
                onClear={() => setAgrForm({ ...agrForm, customer_id: "" })}
                required
              />
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="label-field">N° de Acuerdo *</label>
                  <input className="input-field font-mono" placeholder="ACU-2026-001" value={agrForm.numero} onChange={e => setAgrForm({ ...agrForm, numero: e.target.value })} />
                </div>
                <div>
                  <label className="label-field">Tipo de Acuerdo</label>
                  <select className="input-field" value={agrForm.tipo} onChange={e => setAgrForm({ ...agrForm, tipo: e.target.value })}>
                    <option value="precio_especial">Precio especial</option>
                    <option value="descuento_volumen">Descuento por volumen</option>
                    <option value="bonificacion">Bonificación</option>
                    <option value="contrato">Contrato institucional</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="label-field">Nombre Descriptivo *</label>
                <input className="input-field" placeholder="Ej: Bonificación Trimestral Supermercados" value={agrForm.nombre} onChange={e => setAgrForm({ ...agrForm, nombre: e.target.value })} />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div><label className="label-field">Fecha Inicio</label><input type="date" className="input-field" value={agrForm.fecha_inicio} onChange={e => setAgrForm({ ...agrForm, fecha_inicio: e.target.value })} /></div>
                <div><label className="label-field">Fecha Fin</label><input type="date" className="input-field" value={agrForm.fecha_fin} onChange={e => setAgrForm({ ...agrForm, fecha_fin: e.target.value })} /></div>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="label-field">Descuento %</label>
                  <input type="number" min={0} max={100} className="input-field" value={agrForm.descuento_general_pct} onChange={e => setAgrForm({ ...agrForm, descuento_general_pct: +e.target.value })} />
                </div>
                <div>
                  <label className="label-field">Plazo Días</label>
                  <input type="number" min={0} className="input-field" value={agrForm.plazo_pago_dias} onChange={e => setAgrForm({ ...agrForm, plazo_pago_dias: +e.target.value })} />
                </div>
                <div>
                  <label className="label-field">Límite Crédito</label>
                  <CurrencyInput
                    currency="PYG"
                    value={agrForm.limite_credito}
                    onChangeValue={val => setAgrForm({ ...agrForm, limite_credito: val })}
                    className="input-field font-mono font-bold"
                  />
                </div>
              </div>
            </div>
            <div className="flex gap-3 mt-6">
              <button onClick={() => setShowAgreementForm(false)} className="btn-secondary flex-1">Cancelar</button>
              <button onClick={handleCreateAgreement} className="btn-primary flex-1">Crear Acuerdo</button>
            </div>
          </div>
        </div>
      )}

      {showRouteForm && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowRouteForm(false)}>
          <div className="bg-white dark:bg-slate-800 rounded-2xl p-6 w-full max-w-lg" onClick={e => e.stopPropagation()}>
            <h2 className="text-lg font-bold mb-4 text-slate-900 dark:text-white">{routeForm.id ? "Editar ruta" : "Nueva Ruta de Preventa"}</h2>
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="label-field">Nombre de la Ruta *</label>
                  <input name="nombre_ruta" maxLength={100} className="input-field" placeholder="Ej: Zona Norte - Mayoristas" value={routeForm.nombre} onChange={e => setRouteForm({ ...routeForm, nombre: e.target.value })} />
                </div>
                <div>
                  <label className="label-field">Número de Ruta *</label>
                  <input name="codigo_ruta" maxLength={20} className="input-field font-mono" placeholder="Ej: 460" value={routeForm.codigo} onChange={e => setRouteForm({ ...routeForm, codigo: e.target.value })} />
                </div>
              </div>
              <div>
                <label className="label-field">Vendedor *</label>
                <select name="vendedor_ruta" className="input-field" value={routeForm.funcionario_codigo} onChange={e => setRouteForm({ ...routeForm, funcionario_codigo: e.target.value })}>
                  <option value="">Elegir vendedor</option>
                  {opcionesRuta.vendedores.map(v => <option key={v.codigo} value={v.codigo}>{v.codigo} · {v.nombre}</option>)}
                  {routeForm.funcionario_codigo && !opcionesRuta.vendedores.some(v => v.codigo === routeForm.funcionario_codigo) && <option value={routeForm.funcionario_codigo}>{routeForm.funcionario_codigo} (inactivo)</option>}
                </select>
              </div>
              <div>
                <label className="label-field">División *</label>
                <select name="division_ruta" className="input-field" value={routeForm.division_id} onChange={e => setRouteForm({ ...routeForm, division_id: e.target.value })}>
                  <option value="">Elegir división</option>
                  {opcionesRuta.divisiones.map(d => <option key={d.codigo} value={d.codigo}>{d.nombre}</option>)}
                </select>
              </div>
              <div>
                <label className="label-field">Zona Geográfica</label>
                <input className="input-field" placeholder="Ej: Luque / Mariano Roque Alonso" value={routeForm.zona} onChange={e => setRouteForm({ ...routeForm, zona: e.target.value })} />
              </div>
              <div>
                <label className="label-field">Días de Semana de Recorrido</label>
                <div className="flex gap-2">
                  {DIAS.map((d, i) => (
                    <button key={i} type="button" onClick={() => {
                      const arr = [...(routeForm.dias_semana || [])]
                      const idx = arr.indexOf(i)
                      idx >= 0 ? arr.splice(idx, 1) : arr.push(i)
                      setRouteForm({ ...routeForm, dias_semana: arr.sort() })
                    }}
                      className={"w-10 h-10 rounded-xl text-xs font-bold transition-all " + (routeForm.dias_semana?.includes(i) ? "bg-blue-600 text-white shadow-sm" : "bg-slate-100 dark:bg-slate-700 text-slate-500 hover:text-slate-800")}>
                      {d}
                    </button>
                  ))}
                </div>
              </div>
            </div>
            <div className="flex gap-3 mt-6">
              <button onClick={() => setShowRouteForm(false)} className="btn-secondary flex-1">Cancelar</button>
              <button onClick={handleSaveRoute} className="btn-primary flex-1">{routeForm.id ? "Guardar" : "Crear Ruta"}</button>
            </div>
          </div>
        </div>
      )}

      {showVisitModal && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowVisitModal(false)}>
          <div className="bg-white dark:bg-slate-800 rounded-2xl p-6 w-full max-w-md" onClick={e => e.stopPropagation()}>
            <h2 className="text-lg font-bold mb-4 text-slate-900 dark:text-white">Planificar Visita de Preventa</h2>
            <div className="space-y-3">
              <CustomerSearchInput
                label="Cliente a Visitar *"
                customerId={visitForm.customer_id}
                onSelectCustomer={c => setVisitForm({ ...visitForm, customer_id: c.id })}
                onClear={() => setVisitForm({ ...visitForm, customer_id: "" })}
                showGpsBadge={true}
                required
              />
              <div>
                <label className="label-field">Fecha Planificada *</label>
                <input type="date" className="input-field" value={visitForm.fecha_planificada} onChange={e => setVisitForm({ ...visitForm, fecha_planificada: e.target.value })} />
              </div>
            </div>
            <div className="flex gap-3 mt-6">
              <button onClick={() => setShowVisitModal(false)} className="btn-secondary flex-1">Cancelar</button>
              <button onClick={handleCreateVisit} className="btn-primary flex-1">Planificar Visita</button>
            </div>
          </div>
        </div>
      )}

      {showAuthForm && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowAuthForm(false)}>
          <div className="bg-white dark:bg-slate-800 rounded-2xl p-6 w-full max-w-md" onClick={e => e.stopPropagation()}>
            <h2 className="text-lg font-bold mb-4 text-slate-900 dark:text-white">Solicitud de Autorización de Crédito</h2>
            <div className="space-y-3">
              <CustomerSearchInput
                label="Cliente Solicitante *"
                customerId={authForm.customer_id}
                onSelectCustomer={c => setAuthForm({ ...authForm, customer_id: c.id })}
                onClear={() => setAuthForm({ ...authForm, customer_id: "" })}
                required
              />
              <div>
                <label className="label-field">Monto Solicitado (Gs) *</label>
                <CurrencyInput
                  currency="PYG"
                  value={authForm.monto_solicitado}
                  onChangeValue={val => setAuthForm({ ...authForm, monto_solicitado: val })}
                  className="input-field font-mono font-bold text-right"
                />
              </div>
              <div>
                <label className="label-field">Motivo de la Solicitud *</label>
                <textarea
                  className="input-field"
                  rows={3}
                  placeholder="Justificación del crédito extraordinario..."
                  value={authForm.motivo}
                  onChange={e => setAuthForm({ ...authForm, motivo: e.target.value })}
                />
              </div>
            </div>
            <div className="flex gap-3 mt-6">
              <button onClick={() => setShowAuthForm(false)} className="btn-secondary flex-1">Cancelar</button>
              <button onClick={handleCreateAuth} className="btn-primary flex-1">Enviar Solicitud</button>
            </div>
          </div>
        </div>
      )}

      {showCreditForm && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setShowCreditForm(false)}>
          <div className="bg-white dark:bg-slate-800 rounded-2xl p-6 w-full max-w-md" onClick={e => e.stopPropagation()}>
            <h2 className="text-lg font-bold mb-4 text-slate-900 dark:text-white">Configurar Límite de Crédito</h2>
            <div className="space-y-3">
              <CustomerSearchInput
                label="Cliente Mayorista *"
                customerId={creditForm.customer_id}
                onSelectCustomer={c => setCreditForm({ ...creditForm, customer_id: c.id })}
                onClear={() => setCreditForm({ ...creditForm, customer_id: "" })}
                required
              />
              <div>
                <label className="label-field">Límite de Crédito (Gs) *</label>
                <CurrencyInput
                  currency="PYG"
                  value={creditForm.limite_credito}
                  onChangeValue={val => setCreditForm({ ...creditForm, limite_credito: val })}
                  className="input-field font-mono font-bold text-right"
                />
              </div>
              <div>
                <label className="label-field">Días de Crédito (Plazo Máximo)</label>
                <input
                  type="number"
                  min={0}
                  className="input-field"
                  value={creditForm.dias_credito}
                  onChange={e => setCreditForm({ ...creditForm, dias_credito: +e.target.value })}
                />
              </div>
            </div>
            <div className="flex gap-3 mt-6">
              <button onClick={() => setShowCreditForm(false)} className="btn-secondary flex-1">Cancelar</button>
              <button onClick={handleSetCredit} className="btn-primary flex-1">Guardar Límite</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

// Inline icon component to avoid import conflict
function PackageIcon(props: any) { return <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}><path d="M16.5 9.4 7.55 4.24" /><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><polyline points="3.29 7 12 12 20.71 7" /><line x1="12" y1="22" x2="12" y2="12" /></svg>}
