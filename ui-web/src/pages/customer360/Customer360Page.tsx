import { useState, useEffect, useMemo, useCallback, useRef } from "react"
import {
  BarChart3, Users, ShoppingBag, TrendingDown, Target, Gift,
  Loader2, RefreshCcw, AlertTriangle, Clock, DollarSign, PieChart,
  ChevronRight, Search, HeartHandshake, Zap, Calendar, Sparkles,
  Phone, Mail, ArrowUpRight, TrendingUp, ShieldCheck, CheckCircle2,
  Award, MessageCircle, Send, Filter, Check, Eye, UserCheck, Star,
  Percent, ArrowRight, CreditCard, ShoppingCart, MessageSquare, Flame,
  Plus, X, Tag, Bot, BadgePercent, CheckCircle, Sparkle,
  Copy, ExternalLink, Smartphone, MessageSquareText, ChevronDown, SlidersHorizontal, Receipt
} from "lucide-react"
import { api, type Customer, type Product } from "../../api"
import { useAuth } from "../../context/AuthContext"
import { useToast } from "../../context/ToastContext"
import { formatPYG, formatDate } from "../../utils/format"
import CurrencyInput from "../../components/CurrencyInput"
import QRCode from "qrcode"

type Tab = "perfil" | "canasta_habitual" | "scoring_rfm" | "ofertas_personalizadas" | "campanias_retencion"
type BehaviorFilter = "todos" | "whatsapp_activo" | "brasil" | "paraguay" | "vip" | "ofertas_activas" | "inactivos_30" | "inactivos_60" | "riesgo_fuga" | "sin_whatsapp"

interface Customer360Profile {
  customer: {
    id: string
    razon_social: string
    ruc: string
    ci?: string | null
    telefono?: string | null
    email?: string | null
    ciudad?: string | null
    idioma?: string | null
    whatsapp_valido?: boolean | null
    arquetipo?: string | null
    tags?: string[] | null
    ia_analisis?: {
      fecha_analisis?: string
      modelo?: string
      esencia?: string
      categorias_gancho?: string[]
      producto_sugerido_promo?: string
      gancho_mensaje?: string
    } | null
    extra_club_numero?: string | null
    limite_credito: number
    credito_usado: number
    tipo: string
  }
  kpis: {
    total_tickets: number
    total_spent: number
    avg_ticket: number
    first_purchase?: string | null
    last_purchase?: string | null
    days_since_last_purchase: number
    avg_days_between_visits?: number
  }
  loyalty: {
    total_points: number
    tier: string
    tier_color: string
    redeemable_value_pyg: number
  }
  rfm: {
    segment: string
    score: number
    risk_level: string
    days_since: number
    total_tickets: number
    total_spent: number
  }
  frequent_basket: Array<{
    product_id: string
    producto: string
    categoria: string
    veces: number
    unidades: number
    total: number
  }>
  recent_sales: Array<{
    id: string
    numero: string
    fecha?: string | null
    total: number
    estado: string
    items_count: number
  }>
}

const ARCHETYPE_OPTIONS = [
  "Comprador Familiar Gourmet",
  "Abastecedor Mayorista de Frontera",
  "Cazador de Ofertas Frescos",
  "Comprador Express de Al Paso",
  "Consumidor Habitual de Frontera",
  "Cliente VIP Alto Consumo",
  "Cliente en Riesgo de Fuga",
  "Comprador Bimonetario Reales",
]

export default function Customer360Page() {
  const toast = useToast()
  const { user } = useAuth()
  const companyId = (user as any)?.company_id || "00000000-0000-0000-0000-000000000010"

  const [tab, setTab] = useState<Tab>("perfil")
  const [loadingList, setLoadingList] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [loadingProfile, setLoadingProfile] = useState(false)
  const [customers, setCustomers] = useState<Customer[]>([])
  const [searchCust, setSearchCust] = useState("")
  const [debouncedSearch, setDebouncedSearch] = useState("")
  const [selectedCustomerId, setSelectedCustomerId] = useState<string>(() => {
    try {
      return new URLSearchParams(window.location.search).get("customerId") || ""
    } catch {
      return ""
    }
  })
  const [profile, setProfile] = useState<Customer360Profile | null>(null)
  const [hasMore, setHasMore] = useState(true)
  const [offset, setOffset] = useState(0)

  // Filtros Avanzados y de Comportamiento
  const [behaviorFilter, setBehaviorFilter] = useState<BehaviorFilter>("todos")
  const [withoutActiveOffers, setWithoutActiveOffers] = useState<boolean>(false)
  const [excludeRecentDays, setExcludeRecentDays] = useState<number | null>(null)
  const [selectedArchetypeFilter, setSelectedArchetypeFilter] = useState<string>("")
  const [showFilterPanel, setShowFilterPanel] = useState<boolean>(false)
  const [sortBy, setSortBy] = useState<"reciente" | "gasto" | "compras" | "inactividad">("reciente")
  const cachedCustomersRef = useRef<Customer[]>([])

  // IA Local Qwen 2.5 & Tags interactivos
  const [reanalyzing, setReanalyzing] = useState(false)
  const [newTagInput, setNewTagInput] = useState("")
  const [showTagInput, setShowTagInput] = useState(false)
  const [editingArchetype, setEditingArchetype] = useState(false)

  // Ofertas 1-a-1 "Te Extrañamos"
  const [customerOffers, setCustomerOffers] = useState<any[]>([])
  const [loadingOffers, setLoadingOffers] = useState(false)
  const [showCreateOfferModal, setShowCreateOfferModal] = useState(false)
  const [offerSelectedProduct, setOfferSelectedProduct] = useState<any>(null)
  const [offerSelectedProducts, setOfferSelectedProducts] = useState<any[]>([])
  const [offerType, setOfferType] = useState<"precio_fijo" | "descuento_porcentaje">("precio_fijo")
  const [offerDiscountPct, setOfferDiscountPct] = useState<number>(15)
  const [offerPriceInput, setOfferPriceInput] = useState<number>(0)
  const [offerValidityDays, setOfferValidityDays] = useState<number>(7)
  const [submittingOffer, setSubmittingOffer] = useState(false)
  const [selectedBasketIds, setSelectedBasketIds] = useState<string[]>([])
  const [qrDataUrl, setQrDataUrl] = useState<string>("")
  const [attachQr, setAttachQr] = useState<boolean>(true)
  const [verifyingWhatsApp, setVerifyingWhatsApp] = useState<boolean>(false)
  const [archetypeOptions, setArchetypeOptions] = useState<string[]>(ARCHETYPE_OPTIONS)
  const [newArchetypeName, setNewArchetypeName] = useState<string>("")
  const [creatingArchetype, setCreatingArchetype] = useState<boolean>(false)
  const [reanalyzingBatch, setReanalyzingBatch] = useState<boolean>(false)
  const [bulkSelectedIds, setBulkSelectedIds] = useState<string[]>([])
  const [bulkSelectedPool, setBulkSelectedPool] = useState<Record<string, Customer>>({})
  const [bulkTargetCount, setBulkTargetCount] = useState<number>(100)
  const [selectingTopN, setSelectingTopN] = useState<boolean>(false)
  const [showBulkModal, setShowBulkModal] = useState<boolean>(false)
  const [bulkMsg, setBulkMsg] = useState<string>("{Hola|Buenas|¡Qué tal!} {nombre}{, ¿cómo estás?|!} Te {escribimos|contactamos|avisamos} desde Extra Supermercado porque {habilitamos precios especiales para vos|tenés beneficios exclusivos esta semana|preparamos descuentos en tus productos habituales}. {Pasando por caja con tu cédula ya se aplican directo.|Solo mencioná tu cédula al pagar y listo.|Al pasar por caja informá tu documento para aprovecharlos.}")
  const [bulkMetaSummary, setBulkMetaSummary] = useState<string>("")
  const [bulkSending, setBulkSending] = useState<boolean>(false)
  const [bulkUseMetaOfficial, setBulkUseMetaOfficial] = useState<boolean>(true)
  const [bulkValidityDays, setBulkValidityDays] = useState<number>(7)
  const [bulkOfferStrategy, setBulkOfferStrategy] = useState<"selected_products" | "auto_basket" | "none">("selected_products")
  const [bulkCatalogSearch, setBulkCatalogSearch] = useState<string>("")
  const [bulkCatalogResults, setBulkCatalogResults] = useState<Product[]>([])
  const [searchingBulkCatalog, setSearchingBulkCatalog] = useState<boolean>(false)
  const [bulkSelectedProducts, setBulkSelectedProducts] = useState<Array<{
    product_id: string
    nombre: string
    codigo_barra?: string
    precio_normal: number
    costo: number
    tipo: "descuento_porcentaje" | "precio_fijo"
    valor: number
  }>>([])
  const [bulkAutoOffers, setBulkAutoOffers] = useState<boolean>(true)
  const [bulkAutoProductsCount, setBulkAutoProductsCount] = useState<number>(2)
  const [bulkAutoDiscountPct, setBulkAutoDiscountPct] = useState<number>(10)
  const [bulkTemplateMode, setBulkTemplateMode] = useState<"vip" | "lto">("vip")
  const [bulkProgress, setBulkProgress] = useState<{ sent: number; failed: number; total: number } | null>(null)
  const [showMetaTrackingModal, setShowMetaTrackingModal] = useState<boolean>(false)
  const [loadingMetaTracking, setLoadingMetaTracking] = useState<boolean>(false)
  const [metaTrackingDays, setMetaTrackingDays] = useState<number>(30)
  const [metaTrackingFilter, setMetaTrackingFilter] = useState<"todos" | "con_clic" | "sin_clic" | "canjeados">("todos")
  const [metaTrackingData, setMetaTrackingData] = useState<any>(null)
  const [showAuditModal, setShowAuditModal] = useState<boolean>(false)
  const [loadingAudit, setLoadingAudit] = useState<boolean>(false)
  const [auditFilter, setAuditFilter] = useState<"todas" | "vigente" | "canjeada" | "vencida">("todas")
  const [auditSearch, setAuditSearch] = useState<string>("")
  const [auditData, setAuditData] = useState<{ summary: { total: number; vigentes: number; canjeadas: number; vencidas: number }; items: any[] } | null>(null)
  const [promoCheckInfo, setPromoCheckInfo] = useState<any>(null)

  // Selector dual de producto para ofertas
  const [offerMode, setOfferMode] = useState<"frecuentes" | "catalogo">("frecuentes")
  const [catalogSearch, setCatalogSearch] = useState("")
  const [catalogResults, setCatalogResults] = useState<Product[]>([])
  const [searchingCatalog, setSearchingCatalog] = useState(false)

  // Métricas del Dashboard
  const [dashboardStats, setDashboardStats] = useState<{
    total_customers: number
    total_with_phone: number
    total_brasil: number
    total_paraguay: number
    total_points_loyalty: number
    total_socios_vip: number
  } | null>(null)

  // Mensajería IntelliZapp & Simulador de WhatsApp
  const [customMsg, setCustomMsg] = useState("")
  const [sendingMsg, setSendingMsg] = useState(false)
  const [sentSuccess, setSentSuccess] = useState(false)
  const [msgLanguage, setMsgLanguage] = useState<"es" | "pt">("es")
  const [copiedMsg, setCopiedMsg] = useState(false)
  const [activeTemplate, setActiveTemplate] = useState<"oferta" | "reactivacion" | "ofertas_activas" | "extraclub" | "libre">("oferta")

  useEffect(() => {
    api.customer360.getArchetypes().then((res) => {
      if (Array.isArray(res?.archetypes) && res.archetypes.length > 0) {
        setArchetypeOptions(res.archetypes)
      }
    }).catch((err) => console.error("Error cargando arquetipos:", err))
  }, [])

  const handleCreateArchetype = async () => {
    const clean = newArchetypeName.trim()
    if (clean.length < 3 || creatingArchetype) return
    setCreatingArchetype(true)
    try {
      const res = await api.customer360.createArchetype(clean)
      if (Array.isArray(res?.archetypes)) setArchetypeOptions(res.archetypes)
      setNewArchetypeName("")
      toast.success("Arquetipo creado", `"${clean}" ya está disponible en filtros y fichas.`)
    } catch (e: any) {
      toast.error("Error al crear arquetipo", e.message)
    } finally {
      setCreatingArchetype(false)
    }
  }

  const handleReanalyzeBatch = async () => {
    if (reanalyzingBatch) return
    setReanalyzingBatch(true)
    try {
      const res = await api.customer360.reanalyzeBatch(20, true)
      toast.success("Re-análisis en lote completado", `${res.processed} clientes perfilados${res.errors > 0 ? `, ${res.errors} con error` : ""}.`)
      loadCustomers(true)
      if (selectedCustomerId) {
        api.customer360.getProfile(selectedCustomerId).then(setProfile).catch((err) => console.error("Error refrescando perfil:", err))
      }
    } catch (e: any) {
      toast.error("Error en re-análisis masivo", e.message)
    } finally {
      setReanalyzingBatch(false)
    }
  }

  const loadOffersAudit = useCallback(async (estadoOverride?: string, searchOverride?: string) => {
    setLoadingAudit(true)
    try {
      const est = estadoOverride !== undefined ? estadoOverride : auditFilter
      const srch = searchOverride !== undefined ? searchOverride : auditSearch
      const res = await api.customer360.getOffersAudit({
        estado: est === "todas" ? undefined : est,
        search: srch.trim() || undefined,
        limit: 150,
      })
      setAuditData(res)
    } catch (e: any) {
      toast.error("Error cargando auditoría de ofertas", e?.message || "")
    } finally {
      setLoadingAudit(false)
    }
  }, [auditFilter, auditSearch, toast])

  useEffect(() => {
    if (!showCreateOfferModal) {
      setPromoCheckInfo(null)
      return
    }
    const targetProd = offerSelectedProducts[0] || offerSelectedProduct
    const pid = targetProd?.product_id || targetProd?.id
    if (!pid) {
      setPromoCheckInfo(null)
      return
    }
    api.customer360.checkProductPromo(String(pid)).then(setPromoCheckInfo).catch(() => setPromoCheckInfo(null))
  }, [showCreateOfferModal, offerSelectedProduct, offerSelectedProducts])

  // Debounce para búsqueda remota
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchCust)
    }, 350)
    return () => clearTimeout(timer)
  }, [searchCust])

  // Cargar métricas ejecutivas de Customer 360
  const loadDashboard = useCallback(async () => {
    try {
      const res: any = await api.customer360.getDashboard(companyId)
      if (res) {
        setDashboardStats(res)
      }
    } catch (err) {
      console.error("Error al cargar KPIs de Customer 360:", err)
    }
  }, [companyId])

  useEffect(() => {
    loadDashboard()
  }, [loadDashboard])

  const buildCustomerQueryParams = useCallback((overrides?: Record<string, any>) => {
    const params: any = {
      search: debouncedSearch.trim() || undefined,
      exclude_proveedores: true,
    }
    if (behaviorFilter === "whatsapp_activo") {
      params.whatsapp_only = true
    } else if (behaviorFilter === "sin_whatsapp") {
      params.sin_whatsapp = true
    } else if (behaviorFilter === "brasil") {
      params.country = "brasil"
    } else if (behaviorFilter === "paraguay") {
      params.country = "paraguay"
    } else if (behaviorFilter === "vip") {
      params.extra_club_only = true
    } else if (behaviorFilter === "ofertas_activas") {
      params.has_offers_only = true
    } else if (behaviorFilter === "inactivos_30") {
      params.inactivos_dias = 30
    } else if (behaviorFilter === "inactivos_60") {
      params.inactivos_dias = 60
    }
    if (withoutActiveOffers && behaviorFilter !== "ofertas_activas") {
      params.without_active_offers = true
    }
    if (excludeRecentDays && excludeRecentDays > 0) {
      params.exclude_recent_offer_days = excludeRecentDays
    }
    if (selectedArchetypeFilter) {
      params.archetype = selectedArchetypeFilter
    }
    if (sortBy && sortBy !== "reciente") {
      params.sort_by = sortBy
    }
    return { ...params, ...(overrides || {}) }
  }, [debouncedSearch, behaviorFilter, withoutActiveOffers, excludeRecentDays, selectedArchetypeFilter, sortBy])

  // Cargar lista de clientes vía API con búsqueda remota y paginación
  const loadCustomers = useCallback(async (reset: boolean = true) => {
    if (reset) {
      setLoadingList(true)
    } else {
      setLoadingMore(true)
    }
    try {
      const currentOffset = reset ? 0 : offset
      const params = buildCustomerQueryParams({
        limit: 50,
        offset: currentOffset,
      })

      const res: any = await api.customers.list(params)
      const list: Customer[] = Array.isArray(res) ? res : (res?.data || [])
      if (list.length > 0) {
        setBulkSelectedPool(prev => {
          const next = { ...prev }
          for (const item of list) next[item.id] = item
          return next
        })
      }
      
      if (reset) {
        setCustomers(list)
        cachedCustomersRef.current = list
        setOffset(list.length)
        if (list.length > 0) {
          const urlCid = (() => {
            try { return new URLSearchParams(window.location.search).get("customerId") || "" } catch { return "" }
          })()
          if (!selectedCustomerId || (!urlCid && !list.some(c => c.id === selectedCustomerId))) {
            setSelectedCustomerId(list[0].id)
          }
        }
      } else {
        setCustomers(prev => {
          const merged = [...prev, ...list]
          cachedCustomersRef.current = merged
          return merged
        })
        setOffset(prev => prev + list.length)
      }
      setHasMore(list.length === 50)
    } catch (err: any) {
      console.error("Error loading customers:", err)
      if (cachedCustomersRef.current.length > 0 && reset) {
        setCustomers(cachedCustomersRef.current)
        toast.info("Modo Resiliencia", "Mostrando clientes en memoria ante problemas de red.")
      } else {
        toast.error("Error al cargar lista de clientes", err.message)
      }
    } finally {
      setLoadingList(false)
      setLoadingMore(false)
    }
  }, [offset, selectedCustomerId, buildCustomerQueryParams, toast])

  useEffect(() => {
    loadCustomers(true)
  }, [debouncedSearch, behaviorFilter, withoutActiveOffers, excludeRecentDays, selectedArchetypeFilter, sortBy])

  // Seleccionar exactamente los primeros N clientes válidos del filtro actual desde el servidor
  const handleSelectTopNValid = async (targetQty?: number) => {
    const qty = Math.max(1, Math.min(2000, Number(targetQty ?? bulkTargetCount) || 100))
    setBulkTargetCount(qty)
    if (selectingTopN) return
    setSelectingTopN(true)
    try {
      const params = buildCustomerQueryParams({
        whatsapp_only: true,
        sin_whatsapp: undefined,
        limit: qty,
        offset: 0,
      })
      const res: any = await api.customers.list(params)
      const list: Customer[] = (Array.isArray(res) ? res : (res?.data || [])).filter(
        (c: Customer) => c.telefono && c.telefono.trim().length >= 6 && (c as any).whatsapp_valido !== false
      )
      if (list.length === 0) {
        toast.warning("Sin clientes para este filtro", "No hay clientes con WhatsApp válido que cumplan todos los filtros activos.")
        setBulkSelectedIds([])
        return
      }
      setBulkSelectedPool(prev => {
        const next = { ...prev }
        for (const item of list) next[item.id] = item
        return next
      })
      setCustomers(prev => {
        const existingIds = new Set(prev.map(p => p.id))
        const extras = list.filter(item => !existingIds.has(item.id))
        const merged = [...prev, ...extras]
        cachedCustomersRef.current = merged
        return merged
      })
      setBulkSelectedIds(list.map(c => c.id))
      toast.success(
        `${list.length} cliente${list.length > 1 ? "s" : ""} seleccionado${list.length > 1 ? "s" : ""}`,
        list.length < qty
          ? `Se marcaron todos los ${list.length} clientes válidos que cumplen el filtro.`
          : `Primeros ${list.length} clientes con WhatsApp válido listos para envío masivo.`
      )
    } catch (err: any) {
      console.error("Error seleccionando lote N:", err)
      toast.error("No se pudo seleccionar el lote", err?.message || "Reintentá en unos segundos.")
    } finally {
      setSelectingTopN(false)
    }
  }

  // Buscador de catálogo dentro del Modal de Envío Masivo
  useEffect(() => {
    if (!showBulkModal || bulkOfferStrategy !== "selected_products" || !bulkCatalogSearch.trim()) {
      setBulkCatalogResults([])
      return
    }
    const timer = setTimeout(async () => {
      setSearchingBulkCatalog(true)
      try {
        const prods = await api.products.list({ search: bulkCatalogSearch.trim(), limit: 10, activo: true } as any)
        setBulkCatalogResults(Array.isArray(prods) ? (prods as Product[]) : [])
      } catch (err) {
        console.error("Error buscando productos para lote masivo:", err)
      } finally {
        setSearchingBulkCatalog(false)
      }
    }, 280)
    return () => clearTimeout(timer)
  }, [showBulkModal, bulkOfferStrategy, bulkCatalogSearch])

  const handleToggleBulkProduct = (prod: Product) => {
    const pid = String(prod.id)
    setBulkSelectedProducts(prev => {
      if (prev.some(p => p.product_id === pid)) {
        return prev.filter(p => p.product_id !== pid)
      }
      const normal = Number((prod as any).precio_venta || 0)
      const costo = Math.max(Number((prod as any).ultimo_costo || 0), Number((prod as any).costo_promedio || 0))
      return [
        ...prev,
        {
          product_id: pid,
          nombre: prod.nombre,
          codigo_barra: (prod as any).codigo_barra || undefined,
          precio_normal: normal,
          costo,
          tipo: "descuento_porcentaje",
          valor: 10,
        },
      ]
    })
  }

  // Búsqueda en vivo de productos del catálogo general para ofertas
  useEffect(() => {
    if (!catalogSearch.trim() || offerMode !== "catalogo") {
      setCatalogResults([])
      return
    }
    const timer = setTimeout(async () => {
      setSearchingCatalog(true)
      try {
        const prods = await api.products.list({ search: catalogSearch.trim(), limit: 8, activo: true } as any)
        setCatalogResults(Array.isArray(prods) ? (prods as Product[]) : [])
      } catch (err) {
        console.error("Error buscando en catálogo general:", err)
      } finally {
        setSearchingCatalog(false)
      }
    }, 300)
    return () => clearTimeout(timer)
  }, [catalogSearch, offerMode])

  // Cargar ofertas del cliente
  const loadOffers = useCallback(async (cid: string): Promise<any[]> => {
    if (!cid) return []
    setLoadingOffers(true)
    try {
      const res = await api.customer360.getCustomerOffers(cid)
      const list = Array.isArray(res) ? res : []
      setCustomerOffers(list)
      const activeIds = list.filter((o: any) => o.is_active && o.product_id).map((o: any) => o.product_id)
      if (activeIds.length > 0) {
        setSelectedBasketIds(prev => (prev.length > 0 ? prev : Array.from(new Set(activeIds))))
      }
      return list
    } catch (e) {
      setCustomerOffers([])
      return []
    } finally {
      setLoadingOffers(false)
    }
  }, [])

  // Cargar perfil 360 dinámico al cambiar selectedCustomerId
  useEffect(() => {
    if (!selectedCustomerId) return
    let isCancelled = false

    const fetchProfile = async () => {
      setLoadingProfile(true)
      try {
        const res = await api.customer360.getProfile(selectedCustomerId)
        if (!isCancelled) {
          setProfile(res)
          loadOffers(selectedCustomerId)
          setSelectedBasketIds(res.frequent_basket?.[0]?.product_id ? [res.frequent_basket[0].product_id] : [])
          const qrPayload = res.qr_token || res.customer.ci || (res.customer.ruc && res.customer.ruc !== "S/R" ? res.customer.ruc : "") || res.customer.id
          QRCode.toDataURL(qrPayload, { width: 180, margin: 1 }).then(setQrDataUrl).catch(() => setQrDataUrl(""))
          
          // Generar mensaje sugerido respetando idioma (Portugués para Brasil, Español para PY)
          const isPT = res.customer.idioma === 'pt' || res.customer.telefono?.startsWith("+55")
          setMsgLanguage(isPT ? "pt" : "es")
          const favProd = res.customer.ia_analisis?.producto_sugerido_promo || res.frequent_basket?.[0]?.producto || (isPT ? "nossos produtos" : "nuestros productos")
          const primerNombre = (res.customer.razon_social || "").split(",")[0].split(" ")[0]
          
          if (res.customer.ia_analisis?.gancho_mensaje) {
            setCustomMsg(res.customer.ia_analisis.gancho_mensaje)
          } else if (isPT) {
            setCustomMsg(
              `Olá ${primerNombre}! 👋 No Extra Supermercado estamos com saudades. Você acumulou ${res.loyalty.total_points.toLocaleString("es-PY")} pontos ExtraClub. Preparamos uma oferta exclusiva em *${favProd}*. Passe no caixa e informe seu documento!`
            )
          } else {
            setCustomMsg(
              `¡Hola ${primerNombre}! 👋 En Extra Supermercado te extrañamos. Tenés acumulados ${res.loyalty.total_points.toLocaleString("es-PY")} puntos ExtraClub. Te preparamos un descuento especial en tu favorito *${favProd}*. ¡Pedilo en caja con tu cédula!`
            )
          }
          setSentSuccess(false)
        }
      } catch (err: any) {
        console.error("Error fetching 360 profile:", err)
        if (!isCancelled) {
          toast.error("Error al cargar expediente 360", err.message)
        }
      } finally {
        if (!isCancelled) {
          setLoadingProfile(false)
        }
      }
    }

    fetchProfile()
    return () => {
      isCancelled = true
    }
  }, [selectedCustomerId, toast, loadOffers])

  // Sincronizar automáticamente los precios con descuento en el mensaje cuando cargan ofertas o cambia el %
  useEffect(() => {
    if (!profile) return
    if (activeTemplate === "libre") return
    setCustomMsg(generateTemplateMessage(activeTemplate, msgLanguage))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profile?.customer?.id, customerOffers, offerDiscountPct])

  // Filtrado reactivo manteniendo el orden exacto devuelto por SQL Server-Side
  const filteredCustomers = useMemo(() => {
    let result = [...customers]
    if (behaviorFilter === "riesgo_fuga") {
      result = result.filter(c => (c as any).arquetipo?.toLowerCase().includes("riesgo") || (c as any).dias_inactivo > 30)
    }
    return result
  }, [customers, behaviorFilter])

  // Acción: Re-analizar con Qwen 2.5 IA Local
  const handleReanalyzeWithQwen = async () => {
    if (!selectedCustomerId) return
    setReanalyzing(true)
    try {
      toast.info("⚡ Invocando Qwen 2.5 Local (Ollama)", "Analizando historial real de tickets y canasta...")
      const res = await api.customer360.reanalyzeProfile(selectedCustomerId)
      toast.success("🧠 ¡Perfilado Qwen IA Completado!", `Nuevo arquetipo: "${res.arquetipo}"`)
      // Refrescar perfil completo
      const updatedProfile = await api.customer360.getProfile(selectedCustomerId)
      setProfile(updatedProfile)
      if (updatedProfile.customer.ia_analisis?.gancho_mensaje) {
        setCustomMsg(updatedProfile.customer.ia_analisis.gancho_mensaje)
      }
    } catch (e: any) {
      console.error("Error reanalizando con Qwen:", e)
      toast.error("Error en perfilado IA", e.message || "Ollama no respondió.")
    } finally {
      setReanalyzing(false)
    }
  }

  // Acción: Agregar Tag
  const handleAddTag = async () => {
    if (!newTagInput.trim() || !profile?.customer?.id) return
    const cleanTag = newTagInput.trim().toLowerCase().replace(/\s+/g, "_")
    const currentTags = profile.customer.tags || []
    if (currentTags.includes(cleanTag)) {
      toast.warning("Tag duplicado", `El cliente ya posee el tag #${cleanTag}`)
      setNewTagInput("")
      return
    }
    const updated = [...currentTags, cleanTag]
    try {
      await api.customer360.updateTags(profile.customer.id, updated)
      setProfile(prev => prev ? { ...prev, customer: { ...prev.customer, tags: updated } } : null)
      setNewTagInput("")
      setShowTagInput(false)
      toast.success("Tag Creado", `#${cleanTag}`)
    } catch (e: any) {
      toast.error("Error guardando tag", e.message)
    }
  }

  // Acción: Eliminar Tag
  const handleRemoveTag = async (tagToRemove: string) => {
    if (!profile?.customer?.id) return
    const currentTags = profile.customer.tags || []
    const updated = currentTags.filter(t => t !== tagToRemove)
    try {
      await api.customer360.updateTags(profile.customer.id, updated)
      setProfile(prev => prev ? { ...prev, customer: { ...prev.customer, tags: updated } } : null)
      toast.info("Tag Removido", `#${tagToRemove}`)
    } catch (e: any) {
      toast.error("Error al remover tag", e.message)
    }
  }

  // Acción: Modificar Arquetipo
  const handleUpdateArchetype = async (newArch: string) => {
    if (!profile?.customer?.id) return
    try {
      await api.customer360.updateArchetype(profile.customer.id, newArch)
      setProfile(prev => prev ? { ...prev, customer: { ...prev.customer, arquetipo: newArch } } : null)
      setEditingArchetype(false)
      toast.success("Arquetipo Actualizado", newArch)
    } catch (e: any) {
      toast.error("Error al cambiar arquetipo", e.message)
    }
  }

  // Seleccionar / alternar producto para la oferta (sea frecuente o de catálogo)
  const handleSelectProductForOffer = (prod: any, multiToggle = false) => {
    if (!prod) {
      setOfferSelectedProduct(null)
      setOfferSelectedProducts([])
      setOfferPriceInput(0)
      return
    }
    const pid = prod.product_id || prod.id
    let targetForPrice = prod
    if (multiToggle) {
      const exists = offerSelectedProducts.some(x => (x.product_id || x.id) === pid)
      const next = exists
        ? offerSelectedProducts.filter(x => (x.product_id || x.id) !== pid)
        : [...offerSelectedProducts, prod]
      setOfferSelectedProducts(next)
      setOfferSelectedProduct(next[0] || null)
      if (next.length === 0) {
        setOfferPriceInput(0)
        return
      }
      targetForPrice = exists ? next[0] : prod
    } else {
      setOfferSelectedProduct(prod)
      setOfferSelectedProducts([prod])
    }
    const normal = Number(targetForPrice.precio_venta || targetForPrice.precio_normal || (targetForPrice.total ? targetForPrice.total / Math.max(1, targetForPrice.unidades) : 0))
    const costo = Number(targetForPrice.ultimo_costo || targetForPrice.costo_promedio || targetForPrice.costo || 0)
    const piso = costo > 0 ? Math.round(Math.max(costo * 1.05, 500)) : 0
    const suggested = normal > 0 ? Math.max(Math.round(normal * 0.85), piso) : 0
    setOfferPriceInput(suggested)
  }

  // Abrir Modal de Creación de Oferta (soporta 1 o varios productos preseleccionados)
  const handleOpenCreateOfferModal = (prefillProd?: any, prefillList?: any[], prefillDiscountPct?: number) => {
    setOfferMode("frecuentes")
    setCatalogSearch("")
    setCatalogResults([])
    const list = prefillList && prefillList.length > 0
      ? prefillList
      : prefillProd
      ? [prefillProd]
      : (profile?.frequent_basket?.[0] ? [profile.frequent_basket[0]] : [])
    setOfferSelectedProducts(list)
    setOfferSelectedProduct(list[0] || null)
    const pctToUse = prefillDiscountPct ?? offerDiscountPct ?? 15
    setOfferType(prefillDiscountPct || list.length > 1 ? "descuento_porcentaje" : "precio_fijo")
    setOfferDiscountPct(pctToUse)
    if (list[0]) {
      const p0 = list[0]
      const normal = Number(p0.precio_venta || p0.precio_normal || (p0.total ? p0.total / Math.max(1, p0.unidades) : 0))
      const costo = Number(p0.ultimo_costo || p0.costo_promedio || p0.costo || 0)
      const piso = costo > 0 ? Math.round(Math.max(costo * 1.05, 500)) : 0
      setOfferPriceInput(normal > 0 ? Math.max(Math.round(normal * (1 - pctToUse / 100)), piso) : 0)
    } else {
      setOfferPriceInput(0)
    }
    setOfferValidityDays(7)
    setShowCreateOfferModal(true)
  }

  // Acción: Confirmar Creación de Oferta (1 o múltiples productos) con Blindaje Anti-Costo
  const handleConfirmCreateOffer = async () => {
    const targets = offerSelectedProducts.length > 0 ? offerSelectedProducts : (offerSelectedProduct ? [offerSelectedProduct] : [])
    if (!profile?.customer?.id || targets.length === 0) {
      toast.warning("Datos incompletos", "Seleccione al menos un producto para la oferta.")
      return
    }

    if (offerType === "precio_fijo" && targets.length === 1) {
      const prod = targets[0]
      const costo = Number(prod.ultimo_costo || prod.costo_promedio || prod.costo || 0)
      const safetyFloor = Math.round(Math.max(costo * 1.05, 500))
      if (costo > 0 && offerPriceInput < safetyFloor) {
        toast.error(
          "🚫 Venta Bajo Costo Prohibida",
          `El precio propuesto (Gs. ${offerPriceInput.toLocaleString("es-PY")}) perfora el costo de compra (Piso mínimo seguro: Gs. ${safetyFloor.toLocaleString("es-PY")}).`
        )
        return
      }
    }

    setSubmittingOffer(true)
    try {
      const isPT = profile.customer.idioma === "pt" || profile.customer.telefono?.startsWith("+55")
      const primerNombre = (profile.customer.razon_social || "").split(",")[0].split(" ")[0]
      const createdIds: string[] = []
      const failedMsgs: string[] = []
      const alreadyPromoMsgs: string[] = []

      for (const prod of targets) {
        const pid = prod.product_id || prod.id
        const prodName = prod.producto || prod.nombre || "Producto"
        const promoCheck = await api.customer360.checkProductPromo(String(pid)).catch(() => null)
        if (promoCheck?.has_active_promo) {
          alreadyPromoMsgs.push(`${prodName} (${promoCheck.promo_vigente_nombre || "Promo activa"})`)
          continue
        }
        const isPct = offerType === "descuento_porcentaje" || targets.length > 1
        const val = isPct ? offerDiscountPct : offerPriceInput
        const promoTitle = isPT ? `Oferta Especial: ${prodName}` : `Promo Te Extrañamos: ${prodName}`
        const promoDesc = isPct
          ? (isPT ? `Desconto exclusivo de ${val}% OFF para ${primerNombre}.` : `Descuento exclusivo de ${val}% OFF para ${primerNombre}.`)
          : (isPT ? `Preço especial de Gs. ${val.toLocaleString("es-PY")} para ${primerNombre}.` : `Precio exclusivo de Gs. ${val.toLocaleString("es-PY")} para ${primerNombre}.`)

        try {
          await api.customer360.createOffer({
            customer_id: profile.customer.id,
            product_id: pid,
            titulo: promoTitle,
            descripcion: promoDesc,
            tipo: isPct ? "descuento_porcentaje" : "precio_fijo",
            valor: val,
            dias_validez: offerValidityDays,
          })
          createdIds.push(pid)
        } catch (itemErr: any) {
          failedMsgs.push(`${prodName}: ${itemErr?.message || "margen insuficiente"}`)
        }
      }

      if (alreadyPromoMsgs.length > 0) {
        toast.warning(
          "Producto(s) ya en promoción activa (no duplicado)",
          alreadyPromoMsgs.join(" · ")
        )
      }

      if (createdIds.length === 0) {
        if (alreadyPromoMsgs.length === 0) {
          toast.error(
            "No se pudo activar ningún producto",
            failedMsgs.join(" · ") || "Verificá el margen y precio de los productos seleccionados."
          )
        }
        return
      }

      if (failedMsgs.length > 0) {
        toast.warning(
          `${failedMsgs.length} producto(s) omitido(s) por margen`,
          failedMsgs.join(" · ")
        )
      }

      toast.success(
        `🎉 ¡${createdIds.length} Oferta${createdIds.length > 1 ? "s" : ""} Activa${createdIds.length > 1 ? "s" : ""} en Caja!`,
        "Precios especiales asignados y mensaje listo para WhatsApp Oficial."
      )
      setShowCreateOfferModal(false)
      setSelectedBasketIds(createdIds)
      const freshOffers = await loadOffers(profile.customer.id)

      setMsgLanguage(isPT ? "pt" : "es")
      setActiveTemplate("oferta")
      setTab("campanias_retencion")
      setCustomMsg(generateTemplateMessage("oferta", isPT ? "pt" : "es", createdIds, freshOffers))
    } catch (e: any) {
      toast.error("Error al crear oferta", e.message)
    } finally {
      setSubmittingOffer(false)
    }
  }

  // Generador dinámico de plantillas para WhatsApp (100% basado en datos reales del cliente)
  const generateTemplateMessage = (
    templateKey: "oferta" | "reactivacion" | "ofertas_activas" | "extraclub" | "libre",
    lang: "es" | "pt",
    overrideBasketIds?: string[],
    overrideOffers?: any[]
  ) => {
    if (!profile) return ""
    const primerNombre = (profile.customer.razon_social || "").split(",")[0].split(" ")[0]
    const isPT = lang === "pt"
    const activeOffers = (overrideOffers ?? customerOffers).filter(o => o.is_active)
    const ids = overrideBasketIds ?? selectedBasketIds
    const selectedBasket = profile.frequent_basket.filter(b => ids.includes(b.product_id))
    const basketToUse = selectedBasket.length > 0 ? selectedBasket : profile.frequent_basket.slice(0, 1)
    const fallbackPct = Math.max(1, offerDiscountPct || 10)

    const pick = <T,>(arr: T[]): T => arr[Math.floor(Math.random() * arr.length)]
    const bullet = pick(["•", "-", "▸"])
    const priceStyle = Math.floor(Math.random() * 2)

    const formatOfferLine = (nombre: string, pNorm: number, pOf: number) => {
      const pctNum = pNorm > 0 && pOf < pNorm ? Math.round(((pNorm - pOf) / pNorm) * 100) : 0
      const pct = pctNum >= 1 ? ` (${pctNum}% OFF)` : ""
      if (priceStyle === 1 && pNorm > 0) {
        return `${bullet} *${nombre}*: *${formatPYG(Math.round(pOf))}* (antes ~${formatPYG(Math.round(pNorm))}~)${pct}`
      }
      return `${bullet} *${nombre}*: ${pNorm > 0 ? `~${formatPYG(Math.round(pNorm))}~ ` : ""}*${formatPYG(Math.round(pOf))}*${pct}`
    }

    const formatProductLines = () => {
      if (ids.length > 0) {
        const seenProd = new Set<string>()
        const lines: string[] = []
        for (const id of ids) {
          if (!id || seenProd.has(id)) continue
          seenProd.add(id)
          const matched = activeOffers.find(o => o.product_id === id)
          if (matched) {
            lines.push(formatOfferLine(matched.producto_nombre, Number(matched.precio_normal || 0), Number(matched.precio_oferta || 0)))
            continue
          }
          const b = profile.frequent_basket.find(item => item.product_id === id)
          if (b) {
            const pNorm = Math.round(b.total / Math.max(1, b.unidades))
            const pOf = Math.round(pNorm * (1 - fallbackPct / 100))
            lines.push(formatOfferLine(b.producto, pNorm, pOf))
          }
        }
        if (lines.length > 0) return lines.join("\n")
      }
      if (activeOffers.length > 0) {
        const seenProd = new Set<string>()
        return activeOffers
          .filter(o => {
            const key = o.product_id || o.id
            if (seenProd.has(key)) return false
            seenProd.add(key)
            return true
          })
          .map(o => formatOfferLine(o.producto_nombre, Number(o.precio_normal || 0), Number(o.precio_oferta || 0)))
          .join("\n")
      }
      return basketToUse.map(b => {
        const pNorm = Math.round(b.total / Math.max(1, b.unidades))
        const pOf = Math.round(pNorm * (1 - fallbackPct / 100))
        return formatOfferLine(b.producto, pNorm, pOf)
      }).join("\n")
    }

    const pts = profile.loyalty.total_points.toLocaleString("es-PY")
    const vales = formatPYG(profile.loyalty.redeemable_value_pyg)
    const docTxt = profile.customer.ruc || (isPT ? "seu documento" : "tu número de cédula")
    const daysVal = Math.max(1, offerValidityDays || 7)
    const firstValidUntil = activeOffers.find(o => o.valido_hasta)?.valido_hasta
    const validUntilTxt = firstValidUntil
      ? formatDate(firstValidUntil)
      : formatDate(new Date(Date.now() + daysVal * 86400000).toISOString())
    const vigenciaLinea = isPT
      ? pick([
          `⏳ *Validade:* até ${validUntilTxt} (${daysVal} dias · uso único no caixa).`,
          `Válido por *${daysVal} dias* (até ${validUntilTxt}, uso único no caixa).`,
          `Aproveite até *${validUntilTxt}* (${daysVal} dias de validade · uso único).`,
        ])
      : pick([
          `⏳ *Vigencia:* hasta el ${validUntilTxt} (${daysVal} días · uso único en caja).`,
          `Válido por *${daysVal} días* (hasta el ${validUntilTxt}, un uso en caja).`,
          `Tenés tiempo hasta el *${validUntilTxt}* (${daysVal} días · beneficio de uso único).`,
        ])
    const cierreCaja = isPT
      ? pick([
          `Apresente o QR em anexo ou informe seu documento (${docTxt}) no caixa.`,
          `Ao passar no caixa, informe seu número de documento (${docTxt}) ou mostre o QR.`,
          `Só informar seu documento (${docTxt}) ou mostrar o QR no caixa para aplicar.`,
        ])
      : pick([
          `Presentá el QR adjunto o mencioná tu cédula (${docTxt}) en caja.`,
          `Al pasar por caja mencioná tu cédula (${docTxt}) o mostrá el QR para que se aplique.`,
          `Solo decí tu número de cédula (${docTxt}) o mostrá el QR al cajero.`,
        ])
    const cierreOferta = `${vigenciaLinea}\n${cierreCaja}`

    if (templateKey === "oferta") {
      const lines = formatProductLines()
      if (!lines) {
        return isPT
          ? `${pick([`Olá ${primerNombre}, tudo bem?`, `${primerNombre}, temos uma novidade no Extra Supermercado:`])} preparamos condições especiais para você.\n\n${cierreOferta}`
          : `${pick([`Hola ${primerNombre}, ¿cómo estás?`, `${primerNombre}, te avisamos desde Extra Supermercado:`])} ya tenés beneficios exclusivos activos.\n\n${cierreOferta}`
      }
      const header = isPT
        ? pick([
            `Olá ${primerNombre}! No Extra Supermercado preparamos preços exclusivos para você:`,
            `${primerNombre}, separamos descontos especiais nos seus favoritos no Extra:`,
            `👋 ${primerNombre}, você tem preços especiais liberados no caixa:`,
            `Oi ${primerNombre}, ativamos condições exclusivas nestes produtos para você:`,
          ])
        : pick([
            `Hola ${primerNombre}, ¿cómo estás? En Extra Supermercado te activamos precios especiales:`,
            `👋 ${primerNombre}, preparamos descuentos exclusivos en tus favoritos:`,
            `${primerNombre}, te contamos que ya tenés precios rebajados en caja en Extra Supermercado:`,
            `¡Buenas ${primerNombre}! Te separamos estos precios promocionales para vos:`,
          ])
      return `${header}\n${lines}\n\n${cierreOferta}`
    }
    if (templateKey === "reactivacion") {
      const lines = formatProductLines()
      const header = isPT
        ? pick([
            `Olá ${primerNombre}! Sentimos sua falta no Extra Supermercado e liberamos preços especiais para sua volta:`,
            `${primerNombre}, faz tempo que não te vemos por aqui! Separamos estas ofertas para você:`,
            `👋 ${primerNombre}, preparamos uma condição especial para você voltar ao Extra:`,
          ])
        : pick([
            `Hola ${primerNombre}, ¿cómo estás? Te extrañamos en Extra Supermercado y te preparamos:`,
            `${primerNombre}, hace días que no te vemos por el súper. Te activamos estos precios para tu regreso:`,
            `👋 ${primerNombre}, pasamos a dejarte una promo especial para cuando vuelvas al Extra:`,
            `¡Buenas ${primerNombre}! Queremos verte de vuelta en Extra Supermercado con estos descuentos:`,
          ])
      return `${header}\n${lines || `${bullet} Ofertas especiales en tu canasta habitual`}\n\n${cierreOferta}`
    }
    if (templateKey === "ofertas_activas") {
      if (activeOffers.length === 0) {
        return isPT
          ? `No momento não há ofertas individuais ativas para ${primerNombre}. Crie uma oferta acima para incluí-la aqui.`
          : `Todavía no hay ofertas individuales activas para ${primerNombre}. Creá una desde el selector de canasta para incluirla aquí.`
      }
      const list = activeOffers.map(o => formatOfferLine(o.producto_nombre, Number(o.precio_normal || 0), Number(o.precio_oferta || 0)) + ` · hasta ${formatDate(o.valido_hasta)}`).join("\n")
      const header = isPT
        ? pick([
            `${primerNombre}, você tem ${activeOffers.length} oferta(s) ativa(s) prontas para usar no caixa:`,
            `Olá ${primerNombre}! Lembrando que você tem ${activeOffers.length} preço(s) especial(is) vigente(s):`,
          ])
        : pick([
            `${primerNombre}, tenés ${activeOffers.length} oferta(s) activa(s) listas para usar en caja:`,
            `Hola ${primerNombre}, te recordamos tus ${activeOffers.length} precio(s) especial(es) vigentes:`,
          ])
      return `${header}\n${list}\n\n${cierreOferta}`
    }
    if (templateKey === "extraclub") {
      return isPT
        ? `${pick([`Olá ${primerNombre}!`, `${primerNombre},`])} você tem *${vales}* (${pts} pontos) no ExtraClub prontos para resgatar.\n\n${cierreCaja}`
        : `${pick([`Hola ${primerNombre},`, `¡Buenas ${primerNombre}!`])} tenés *${vales}* (${pts} puntos) en ExtraClub listos para canjear.\n\n${cierreCaja}`
    }
    return ""
  }

  // Renderizar formato WhatsApp en el simulador
  const renderFormattedWhatsAppText = (text: string) => {
    if (!text) return <span className="text-gray-400 italic">Escriba un mensaje para previsualizar...</span>
    const lines = text.split("\n")
    return lines.map((line, lIdx) => {
      const parts = line.split(/(\*[^*]+\*|~[^~]+~|_[^_]+_)/g)
      return (
        <span key={lIdx} className="block min-h-[1.25em]">
          {parts.map((part, pIdx) => {
            if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
              return <strong key={pIdx} className="font-black text-gray-950 dark:text-white">{part.slice(1, -1)}</strong>
            }
            if (part.startsWith("~") && part.endsWith("~") && part.length > 2) {
              return <del key={pIdx} className="line-through opacity-75">{part.slice(1, -1)}</del>
            }
            if (part.startsWith("_") && part.endsWith("_") && part.length > 2) {
              return <em key={pIdx} className="italic">{part.slice(1, -1)}</em>
            }
            return <span key={pIdx}>{part}</span>
          })}
        </span>
      )
    })
  }

  // Verificar lote de números WhatsApp contra Evolution API y descartar inactivos
  const handleVerifyWhatsApp = async () => {
    if (verifyingWhatsApp) return
    setVerifyingWhatsApp(true)
    try {
      const res = await api.customer360.verifyWhatsApp(200, 0)
      toast.success(
        "Verificación WhatsApp Completada",
        `${res.activos} activos · ${res.inactivos_descartados} inactivos descartados (de ${res.lote_consultado} revisados).`
      )
      loadCustomers(true)
      loadDashboard()
    } catch (e: any) {
      toast.error("Error al verificar WhatsApp", e?.message || "Verificá la conexión con Evolution API.")
    } finally {
      setVerifyingWhatsApp(false)
    }
  }

  // Envío Masivo WhatsApp al grupo de clientes marcados (por API Oficial Meta o Evolution QR)
  const handleSendBulkWhatsApp = async () => {
    if (bulkSending) return
    if (!bulkUseMetaOfficial && !bulkMsg.trim()) return

    // Resolver destinatarios desde el pool completo + lista actual (sin perder seleccionados fuera de los primeros 50)
    const byId: Record<string, Customer> = { ...bulkSelectedPool }
    for (const c of customers) byId[c.id] = c
    const selectedCusts = bulkSelectedIds
      .map(id => byId[id])
      .filter((c): c is Customer => Boolean(c && c.telefono && c.telefono.trim().length >= 6 && (c as any).whatsapp_valido !== false))

    if (selectedCusts.length === 0) {
      toast.warning("Sin destinatarios válidos", "Ninguno de los clientes marcados tiene WhatsApp activo.")
      return
    }

    // Ruta 1: WhatsApp API Oficial (Meta Cloud) — sin QR, sin pausas de 60s, sin riesgo de baneo
    if (bulkUseMetaOfficial) {
      if (bulkOfferStrategy === "selected_products") {
        if (bulkSelectedProducts.length === 0) {
          toast.warning("Elegí al menos 1 producto", "Buscá y agregá los productos que querés ofertar a esta lista de clientes.")
          return
        }
        for (const bp of bulkSelectedProducts) {
          const safetyFloor = bp.costo > 0 ? Math.round(Math.max(bp.costo * 1.05, 500)) : Math.round(bp.precio_normal * 0.5)
          if (bp.valor <= 0) {
            toast.warning("Descuento inválido", `Indicá un porcentaje o precio válido para "${bp.nombre}".`)
            return
          }
          if (bp.tipo === "precio_fijo") {
            if (bp.valor >= bp.precio_normal) {
              toast.warning("Precio sin descuento", `El precio oferta de "${bp.nombre}" debe ser menor a ${formatPYG(bp.precio_normal)}.`)
              return
            }
            if (bp.costo > 0 && bp.valor < safetyFloor) {
              toast.error("Bloqueo Anti-Costo (+5%)", `"${bp.nombre}" no puede ofertarse por debajo del piso seguro (${formatPYG(safetyFloor)}).`)
              return
            }
          } else {
            const eff = Math.max(Math.round(bp.precio_normal * (1 - bp.valor / 100)), safetyFloor)
            const realPct = bp.precio_normal > 0 ? ((bp.precio_normal - eff) / bp.precio_normal) * 100 : 0
            if (realPct < 2) {
              toast.error("Margen insuficiente (<2%)", `"${bp.nombre}" ya está al límite del costo (piso ${formatPYG(safetyFloor)}). Quitá ese producto o elegí otro.`)
              return
            }
          }
        }
      }

      setBulkSending(true)
      const totalSelected = selectedCusts.length
      setBulkProgress({ sent: 0, failed: 0, total: totalSelected })
      const CHUNK_SIZE = 8
      let accSent = 0
      let accFailed = 0
      let accActivated = 0
      let accDedup = 0
      let lastErrorMsg = ""
      const selectedOffersPayload =
        bulkOfferStrategy === "selected_products"
          ? bulkSelectedProducts.map(p => ({
              product_id: p.product_id,
              tipo: p.tipo,
              valor: p.valor,
            }))
          : undefined

      try {
        for (let i = 0; i < selectedCusts.length; i += CHUNK_SIZE) {
          const chunk = selectedCusts.slice(i, i + CHUNK_SIZE)
          try {
            const res = await api.whatsapp.sendMetaTeExtranamos({
              customer_ids: chunk.map(c => c.id),
              dias_validez: bulkValidityDays || 7,
              offer_summary: bulkMetaSummary.trim() || undefined,
              template_name: bulkTemplateMode === "lto" ? "promo_relampago_extra" : "te_extranamos_club",
              selected_offers: selectedOffersPayload,
              auto_activate_offers: bulkOfferStrategy === "auto_basket",
              auto_products_count: bulkAutoProductsCount,
              auto_discount_pct: bulkAutoDiscountPct,
            })
            accSent += Number(res.sent || 0)
            accFailed += Number(res.failed || 0)
            accDedup += Number(res.deduplicated_phones || 0)
            accActivated += (res.items || []).reduce((acc: number, it: any) => acc + Number(it?.activated_offers || 0), 0)
          } catch (chunkErr: any) {
            console.error(`Error en sub-lote ${i + 1}-${i + chunk.length}:`, chunkErr)
            accFailed += chunk.length
            lastErrorMsg = chunkErr?.message || "Error temporal en sub-lote"
          }
          setBulkProgress({ sent: accSent, failed: accFailed, total: totalSelected })
        }

        if (accSent > 0) {
          toast.success(
            "Campaña Oficial Meta Enviada",
            `${accSent} de ${totalSelected} clientes procesados${accActivated > 0 ? ` · ${accActivated} ofertas activadas en caja` : ""}${accDedup > 0 ? ` · ${accDedup} repetidos omitidos` : ""}${accFailed > 0 ? ` (${accFailed} fallidos)` : ""}.`
          )
          setBulkSelectedIds([])
          loadCustomers(true)
          loadDashboard()
          if (selectedCustomerId) {
            loadOffers(selectedCustomerId)
          }
        } else {
          toast.error("No se pudo enviar por Meta API", lastErrorMsg || "Verificá los números o revisá el detalle de plantillas aprobadas.")
        }
      } finally {
        setBulkSending(false)
      }
      return
    }

    // Ruta 2: WhatsApp QR (Evolution Interno) con protección anti-baneo
    const waStatus = await api.whatsapp.getStatus().catch(() => null)
    if (waStatus && waStatus.connected === false) {
      toast.error("WhatsApp Desconectado", `La sesión está cerrada (${waStatus.state || "close"}). Reconectá en /whatsapp antes de enviar.`)
      return
    }
    setBulkSending(true)
    setBulkProgress({ sent: 0, failed: 0, total: selectedCusts.length })
    let sent = 0
    let failed = 0
    let consecutiveErrors = 0
    const resolveSpintax = (txt: string) =>
      txt.replace(/\{([^{}]*\|[^{}]*)\}/g, (_, opts: string) => {
        const parts = opts.split("|")
        return parts[Math.floor(Math.random() * parts.length)] ?? ""
      })

    for (let idx = 0; idx < selectedCusts.length; idx++) {
      const c = selectedCusts[idx]
      const primerNombre = (c.razon_social || "Cliente").split(",")[0].split(" ")[0]
      const msgPersonalizado = resolveSpintax(bulkMsg.replace(/\{nombre\}/gi, primerNombre))
      let skippedInactive = false
      try {
        await api.whatsapp.sendTestMessage({ phone: c.telefono!, message: msgPersonalizado })
        sent++
        consecutiveErrors = 0
      } catch (err: any) {
        failed++
        const msgErr = String(err?.message || err?.detail || "")
        if (msgErr.includes("sin WhatsApp activo") || err?.status === 422) {
          skippedInactive = true
        } else if (err?.status === 503 || msgErr.toLowerCase().includes("desconectado") || msgErr.toLowerCase().includes("connection closed")) {
          toast.error("WhatsApp Desconectado", "Se detuvo el envío masivo porque la sesión de WhatsApp se cerró.")
          break
        } else {
          consecutiveErrors++
        }
      }
      setBulkProgress({ sent, failed, total: selectedCusts.length })
      if (consecutiveErrors >= 3) {
        toast.warning("Envío pausado por seguridad", "Se detectaron 3 errores seguidos. Pausado para proteger la línea de WhatsApp.")
        break
      }
      if (!skippedInactive && idx < selectedCusts.length - 1) {
        const pauseMs = sent > 0 && sent % 10 === 0
          ? 120000 + Math.floor(Math.random() * 60000)
          : 35000 + Math.floor(Math.random() * 30000)
        await new Promise(r => setTimeout(r, pauseMs))
      }
    }
    setBulkSending(false)
    toast.success("Envío Masivo Finalizado", `${sent} mensajes enviados${failed > 0 ? `, ${failed} omitidos/fallidos` : ""}.`)
  }

  // Acción: Enviar WhatsApp Oficial (Meta Cloud API) con fallback automático a Evolution QR
  const handleSendIntelliZapp = async () => {
    if (!profile?.customer?.telefono) {
      toast.error("El cliente no posee un número de teléfono registrado.")
      return
    }
    setSendingMsg(true)
    try {
      let messageToSend = customMsg
      if (["oferta", "reactivacion", "ofertas_activas"].includes(activeTemplate)) {
        const activeOffers = customerOffers.filter(o => o.is_active)
        const basketTargets = selectedBasketIds.length > 0
          ? profile.frequent_basket.filter(b => selectedBasketIds.includes(b.product_id))
          : (activeOffers.length === 0 ? profile.frequent_basket.slice(0, 1) : [])
        const pendingToActivate = basketTargets.filter(
          b => !activeOffers.some(o => o.product_id === b.product_id)
        )

        if (pendingToActivate.length === 0 && activeOffers.length === 0) {
          toast.error("Sin productos en oferta", "Seleccioná al menos un producto para activar el descuento en caja antes de enviar.")
          return
        }

        if (pendingToActivate.length > 0) {
          const isPT = msgLanguage === "pt"
          const primerNombre = (profile.customer.razon_social || "").split(",")[0].split(" ")[0]
          const pct = Math.max(2, offerDiscountPct || 10)
          const skippedIds: string[] = []
          const skippedNames: string[] = []
          for (const b of pendingToActivate) {
            const promoCheck = await api.customer360.checkProductPromo(String(b.product_id)).catch(() => null)
            if (promoCheck?.has_active_promo) {
              skippedIds.push(b.product_id)
              skippedNames.push(`${b.producto} (ya en promo vigente)`)
              continue
            }
            try {
              await api.customer360.createOffer({
                customer_id: profile.customer.id,
                product_id: b.product_id,
                titulo: isPT ? `Oferta Especial: ${b.producto}` : `Promo Exclusiva: ${b.producto}`,
                descripcion: isPT
                  ? `Desconto exclusivo de ${pct}% OFF para ${primerNombre}.`
                  : `Descuento exclusivo de ${pct}% OFF para ${primerNombre}.`,
                tipo: "descuento_porcentaje",
                valor: pct,
                dias_validez: offerValidityDays || 7,
              })
            } catch (offerErr: any) {
              skippedIds.push(b.product_id)
              skippedNames.push(`${b.producto} (${offerErr?.message || "margen insuficiente"})`)
            }
          }
          const effectiveBasketIds = selectedBasketIds.filter(id => !skippedIds.includes(id))
          if (skippedIds.length > 0) {
            setSelectedBasketIds(effectiveBasketIds)
            toast.warning(
              "Productos omitidos por margen mínimo",
              `No permiten descuento real (quedaría en 0%): ${skippedNames.join(" · ")}`
            )
          }
          const freshRes = await api.customer360.getCustomerOffers(profile.customer.id)
          const freshOffers = (Array.isArray(freshRes) ? freshRes : []).filter((o: any) => o.is_active)
          setCustomerOffers(Array.isArray(freshRes) ? freshRes : [])
          const activatedCount = pendingToActivate.length - skippedIds.length
          if (activatedCount === 0 && freshOffers.length === 0) {
            toast.error(
              "Sin descuento real aplicable",
              "Ninguno de los productos seleccionados tiene margen suficiente para ofrecer descuento. Elegí otros productos de la canasta."
            )
            return
          }
          messageToSend = generateTemplateMessage(activeTemplate, msgLanguage, effectiveBasketIds, freshOffers)
          setCustomMsg(messageToSend)
          if (activatedCount > 0) {
            toast.success(
              `✅ ${activatedCount} oferta(s) activada(s) en caja`,
              "Todos los productos del mensaje tienen descuento real vigente para pasar por caja."
            )
          }
        }
      }

      // 1) Enviar vía WhatsApp API Oficial (Meta Cloud) — sin caer silenciosamente a Evolution QR si Meta rechaza el número
      try {
        const metaRes = await api.whatsapp.sendMetaTeExtranamos({
          customer_id: profile.customer.id,
          dias_validez: offerValidityDays || 7,
          language: msgLanguage === "pt" ? "pt_BR" : "es",
          offer_summary: messageToSend,
        })
        if (metaRes.sent > 0) {
          const tplUsed = metaRes.items?.[0]?.template || "te_extranamos_club"
          toast.success(
            "¡Enviado por WhatsApp Oficial (Meta)!",
            `Plantilla ${tplUsed} enviada (${offerValidityDays || 7} días de validez). Al tocar el botón recibe sus precios y compra o pide su QR a $0.`
          )
          setSentSuccess(true)
          return
        }
        const errReason = metaRes.errors?.[0]?.reason || "No se pudo entregar la plantilla oficial a este teléfono."
        toast.error("No se pudo enviar por WhatsApp Oficial", errReason)
        return
      } catch (metaErr: any) {
        console.error("Error enviando por Meta API Oficial:", metaErr)
        toast.error(
          "Error en WhatsApp Oficial (Meta)",
          metaErr?.message || "Verificá la configuración de Meta Cloud API."
        )
        return
      }
    } catch (e: any) {
      toast.error(
        "Error al enviar por WhatsApp",
        e?.message || "No se pudo entregar el mensaje."
      )
    } finally {
      setSendingMsg(false)
    }
  }

  const loadMetaTracking = async (daysVal: number = metaTrackingDays) => {
    setLoadingMetaTracking(true)
    try {
      const res = await api.whatsapp.getMetaCampaignsAnalytics(daysVal)
      setMetaTrackingData(res)
    } catch (err: any) {
      console.error("Error cargando tracking Meta:", err)
      toast.error("Error al cargar tracking Meta", err?.message || "No se pudo consultar la analítica de clics.")
    } finally {
      setLoadingMetaTracking(false)
    }
  }

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    if (params.get("tracking") === "1") {
      setShowMetaTrackingModal(true)
      loadMetaTracking(30)
    }
  }, [])

  return (
    <div className="space-y-6 animate-fade-in-up pb-16">
      {/* 🌟 LUXURY COMMAND DECK HEADER */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950/90 text-white p-7 border border-indigo-500/20 shadow-2xl shadow-indigo-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-indigo-500/15 rounded-full blur-3xl pointer-events-none" />
        
        <div className="relative z-10 flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="space-y-2">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-cyan-500/10 border border-cyan-500/20 text-cyan-300 text-xs font-bold tracking-wide">
              <Sparkles className="w-3.5 h-3.5 text-cyan-400" />
              <span>Customer 360 · Inteligencia Comercial 1-a-1</span>
            </div>
            <h1 className="text-3xl font-black tracking-tight text-white flex items-center gap-3 flex-wrap">
              <span>Inteligencia de Clientes & Retención 1-a-1</span>
              <span className="text-xs px-2.5 py-1 rounded-xl bg-indigo-500/20 text-indigo-200 border border-indigo-400/30 font-mono font-bold">
                Gemini 3.5 + Qwen 3
              </span>
            </h1>
            <p className="text-slate-400 text-xs max-w-2xl leading-relaxed">
              Arquetipos conductuales automáticos, ofertas hiper-personalizadas "Te Extrañamos" con blindaje de costo (+5% mín.) e impacto inmediato en caja al dictar cédula.
            </p>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              onClick={() => {
                setShowMetaTrackingModal(true)
                loadMetaTracking(metaTrackingDays)
              }}
              className="px-3.5 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 text-xs font-extrabold transition flex items-center gap-1.5 shadow-lg shadow-emerald-500/20 whitespace-nowrap cursor-pointer"
              title="Ver registro en vivo de envíos Meta Oficial, clics en botones y canjes en caja"
            >
              <Send className="w-3.5 h-3.5" />
              <span>Tracking Clics Meta</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setShowAuditModal(true)
                loadOffersAudit("todas", "")
              }}
              className="px-3.5 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-extrabold transition flex items-center gap-1.5 shadow-lg shadow-amber-500/20 whitespace-nowrap cursor-pointer"
              title="Ver auditoría de todas las ofertas 1-a-1 creadas, canjeadas y vencidas"
            >
              <Receipt className="w-3.5 h-3.5" />
              <span>Auditoría de Ofertas</span>
            </button>
            <button
              type="button"
              onClick={handleReanalyzeBatch}
              disabled={reanalyzingBatch}
              className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/15 border border-violet-400/35 disabled:opacity-60 text-violet-200 text-xs font-bold transition flex items-center gap-1.5 whitespace-nowrap cursor-pointer"
              title="Re-analiza con IA hasta 20 clientes sin arquetipo definido"
            >
              {reanalyzingBatch ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5 text-violet-300" />}
              <span>{reanalyzingBatch ? "Analizando lote..." : "Re-analizar IA"}</span>
            </button>
            <button 
              type="button"
              onClick={() => { loadCustomers(true); loadDashboard(); }} 
              disabled={loadingList}
              className="px-4 py-2 rounded-xl bg-gradient-to-r from-indigo-600 to-blue-600 hover:from-indigo-500 hover:to-blue-500 text-white text-xs font-extrabold transition flex items-center gap-1.5 shadow-lg shadow-indigo-500/25 whitespace-nowrap cursor-pointer"
            >
              <RefreshCcw className={`w-4 h-4 ${loadingList ? "animate-spin" : ""}`} />
              <span>Actualizar Base</span>
            </button>
          </div>
        </div>

        {/* 📊 BARRA DE KPIS EJECUTIVOS EN VIVO */}
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 mt-6 pt-6 border-t border-slate-800/80">
          {[
            { label: "Base Clientes Retail", val: dashboardStats ? `${dashboardStats.total_customers.toLocaleString("es-PY")} clientes` : "—", sub: (dashboardStats as any)?.avg_basket ? `Ticket prom: ₲ ${Math.round((dashboardStats as any).avg_basket).toLocaleString("es-PY")}` : "Padrón & Cupones sincronizados", color: "text-cyan-300", icon: Users },
            { label: "WhatsApp Activos", val: dashboardStats ? `${dashboardStats.total_with_phone.toLocaleString("es-PY")} líneas` : "—", sub: "Formato E.164 verificado", color: "text-emerald-400", icon: MessageCircle },
            { label: "Clientes de Brasil (PT)", val: dashboardStats ? `${dashboardStats.total_brasil.toLocaleString("es-PY")} clientes` : "—", sub: "Idioma Portugués activo (+55)", color: "text-amber-300", icon: Award },
            { label: "Clientes Paraguay", val: dashboardStats ? `${dashboardStats.total_paraguay.toLocaleString("es-PY")} clientes` : "—", sub: "Nacional / Frontera (+595)", color: "text-blue-300", icon: UserCheck },
            { label: "Puntos ExtraClub", val: dashboardStats ? `${(dashboardStats.total_points_loyalty / 1000000).toFixed(2)}M pts` : "—", sub: "Programa de lealtad auditado", color: "text-purple-300", icon: Sparkles },
            { label: "Socios ExtraClub", val: dashboardStats ? `${dashboardStats.total_socios_vip.toLocaleString("es-PY")} socios` : "—", sub: "Con tarjeta física o digital", color: "text-indigo-300", icon: HeartHandshake },
          ].map((kpi) => (
            <div key={kpi.label} className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">{kpi.label}</span>
                <kpi.icon className={`w-4 h-4 ${kpi.color}`} />
              </div>
              <p className={`text-base font-black font-mono tracking-tight ${kpi.color}`}>{kpi.val}</p>
              <p className="text-[9px] text-slate-400 font-medium truncate">{kpi.sub}</p>
            </div>
          ))}
        </div>
      </div>

      {/* PANEL PRINCIPAL: LISTA DE CLIENTES + EXPEDIENTE 360 DINÁMICO */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* COLUMNA IZQUIERDA: BUSCADOR, FILTROS CONDUCTUALES & LISTA */}
        <div className="lg:col-span-4 space-y-3">
          <div className="card p-3.5 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl shadow-xs space-y-3">
            {/* CAMPO DE BÚSQUEDA MÁS GRANDE */}
            <div className="relative">
              <Search className="w-5 h-5 absolute left-3.5 top-1/2 -translate-y-1/2 text-cyan-600" />
              <input 
                type="text" 
                value={searchCust} 
                onChange={e => setSearchCust(e.target.value)}
                placeholder="Buscar cliente por Nombre, Cédula, RUC, Teléfono o Tarjeta..." 
                className="input text-sm py-3 pl-11 pr-9 w-full rounded-2xl bg-gray-50 dark:bg-slate-800/60 border-2 border-gray-200 dark:border-slate-700 focus:border-cyan-500 font-medium" 
              />
              {searchCust && (
                <button onClick={() => setSearchCust("")} className="absolute right-3 top-1/2 -translate-y-1/2 text-base font-bold text-gray-400 hover:text-gray-600 cursor-pointer">
                  ×
                </button>
              )}
            </div>

            {/* FILTROS DIVERSOS MULTIDIMENSIONALES */}
            <div className="flex items-center gap-1.5 flex-wrap text-[10px] font-extrabold">
              {[
                { id: "todos", label: "Todos" },
                { id: "whatsapp_activo", label: "✅ WhatsApp Activo" },
                { id: "paraguay", label: "🇵🇾 Paraguay" },
                { id: "brasil", label: "🇧🇷 Brasil" },
                { id: "vip", label: "⭐ ExtraClub" },
                { id: "ofertas_activas", label: "🎁 Con Ofertas" },
                { id: "inactivos_30", label: "⏳ Inactivos +30d" },
                { id: "inactivos_60", label: "🚨 Inactivos +60d" },
                { id: "sin_whatsapp", label: "🚫 Sin WhatsApp" },
              ].map((bf) => (
                <button
                  key={bf.id}
                  onClick={() => {
                    setBehaviorFilter(bf.id as BehaviorFilter)
                    if (bf.id === "ofertas_activas") setWithoutActiveOffers(false)
                  }}
                  className={`px-2.5 py-1 rounded-full border transition whitespace-nowrap cursor-pointer ${
                    behaviorFilter === bf.id
                      ? "bg-slate-900 dark:bg-cyan-600 text-white border-slate-900 dark:border-cyan-500 shadow-xs"
                      : "bg-gray-50 dark:bg-slate-800/80 text-gray-600 dark:text-gray-300 border-gray-200 dark:border-slate-700 hover:bg-gray-100 dark:hover:bg-slate-800"
                  }`}
                >
                  {bf.label}
                </button>
              ))}
            </div>

            {/* FILTROS ANTI-REPETICIÓN (SIN OFERTAS VIGENTES / SIN ENVÍO ÚLTIMOS N DÍAS) */}
            <div className="p-2.5 rounded-2xl bg-amber-50/60 dark:bg-amber-950/20 border border-amber-200/70 dark:border-amber-800/50 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-black uppercase tracking-wider text-amber-900 dark:text-amber-300">
                  🛡️ Filtros Anti-Repetición (Ahorro Meta)
                </span>
                {(withoutActiveOffers || excludeRecentDays) && (
                  <button
                    type="button"
                    onClick={() => {
                      setWithoutActiveOffers(false)
                      setExcludeRecentDays(null)
                    }}
                    className="text-[10px] font-bold text-rose-600 hover:underline cursor-pointer"
                  >
                    Quitar
                  </button>
                )}
              </div>
              <div className="flex items-center gap-1.5 flex-wrap text-[10px] font-extrabold">
                <button
                  type="button"
                  onClick={() => {
                    const next = !withoutActiveOffers
                    setWithoutActiveOffers(next)
                    if (next && behaviorFilter === "ofertas_activas") {
                      setBehaviorFilter("whatsapp_activo")
                    }
                  }}
                  className={`px-2.5 py-1 rounded-full border transition cursor-pointer ${
                    withoutActiveOffers
                      ? "bg-amber-600 text-white border-amber-600 shadow-xs"
                      : "bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-amber-200 dark:border-slate-700 hover:bg-amber-100/60"
                  }`}
                >
                  {withoutActiveOffers ? "✓ " : ""}🚫 Sin ofertas vigentes
                </button>
                {[7, 15, 30].map(days => (
                  <button
                    key={days}
                    type="button"
                    onClick={() => setExcludeRecentDays(prev => (prev === days ? null : days))}
                    className={`px-2.5 py-1 rounded-full border transition cursor-pointer ${
                      excludeRecentDays === days
                        ? "bg-amber-600 text-white border-amber-600 shadow-xs"
                        : "bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-amber-200 dark:border-slate-700 hover:bg-amber-100/60"
                    }`}
                  >
                    {excludeRecentDays === days ? "✓ " : ""}📵 Sin oferta últimos {days}d
                  </button>
                ))}
              </div>
            </div>

            {/* SELECCIÓN DE CANTIDAD EXACTA DE CLIENTES + VERIFICACIÓN WHATSAPP */}
            <div className="p-2.5 rounded-2xl bg-slate-50 dark:bg-slate-800/50 border border-gray-200/80 dark:border-slate-700/70 space-y-2">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <span className="text-[10px] font-black uppercase tracking-wider text-slate-600 dark:text-slate-300">
                  🎯 Seleccionar Cantidad de Clientes (con WhatsApp)
                </span>
                {bulkSelectedIds.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setBulkSelectedIds([])}
                    className="text-[10px] font-extrabold text-rose-600 hover:underline cursor-pointer"
                  >
                    Limpiar ({bulkSelectedIds.length})
                  </button>
                )}
              </div>

              <div className="flex items-center gap-1.5 flex-wrap">
                {[50, 100, 150, 200].map(qty => (
                  <button
                    key={qty}
                    type="button"
                    disabled={selectingTopN}
                    onClick={() => handleSelectTopNValid(qty)}
                    className={`px-2.5 py-1 rounded-lg text-[10px] font-black border transition cursor-pointer ${
                      bulkTargetCount === qty && bulkSelectedIds.length === qty
                        ? "bg-emerald-600 text-white border-emerald-600"
                        : "bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 border-gray-200 dark:border-slate-700 hover:border-emerald-500"
                    }`}
                  >
                    {qty}
                  </button>
                ))}
                <input
                  type="text"
                  inputMode="numeric"
                  value={bulkTargetCount === 0 ? "" : String(bulkTargetCount)}
                  onChange={e => {
                    const raw = e.target.value.replace(/\D/g, "")
                    setBulkTargetCount(raw === "" ? 0 : Math.min(2000, Number(raw)))
                  }}
                  onBlur={() => setBulkTargetCount(q => Math.max(1, Math.min(2000, q || 100)))}
                  placeholder="Cant."
                  className="input w-16 py-1 px-2 text-center text-[11px] font-mono font-black bg-white dark:bg-slate-900 border-gray-200 dark:border-slate-700"
                  title="Cantidad exacta de clientes a seleccionar"
                />
                <button
                  type="button"
                  disabled={selectingTopN}
                  onClick={() => handleSelectTopNValid(bulkTargetCount || 100)}
                  className="flex-1 min-w-[125px] py-1.5 px-2.5 rounded-xl bg-slate-900 dark:bg-emerald-700 hover:bg-slate-800 dark:hover:bg-emerald-600 text-white text-[10px] font-black flex items-center justify-center gap-1.5 transition cursor-pointer disabled:opacity-50"
                >
                  {selectingTopN ? <Loader2 className="w-3 h-3 animate-spin" /> : <UserCheck className="w-3 h-3" />}
                  <span>{selectingTopN ? "Seleccionando..." : `Seleccionar ${bulkTargetCount || 100} válidos`}</span>
                </button>
              </div>

              <div className="flex items-center justify-between gap-2 pt-1 border-t border-gray-200/60 dark:border-slate-700/60">
                <button
                  type="button"
                  onClick={handleVerifyWhatsApp}
                  disabled={verifyingWhatsApp}
                  className="text-[10px] font-bold text-emerald-700 dark:text-emerald-400 hover:underline flex items-center gap-1 cursor-pointer disabled:opacity-50"
                >
                  {verifyingWhatsApp ? <Loader2 className="w-3 h-3 animate-spin" /> : <CheckCircle2 className="w-3 h-3" />}
                  <span>{verifyingWhatsApp ? "Verificando líneas..." : "Verificar WhatsApp Activos"}</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    const validIds = filteredCustomers.filter(c => c.telefono && (c as any).whatsapp_valido !== false).map(c => c.id)
                    setBulkSelectedIds(validIds)
                  }}
                  className="text-[10px] font-bold text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 cursor-pointer"
                >
                  Marcar visibles ({filteredCustomers.filter(c => c.telefono && (c as any).whatsapp_valido !== false).length})
                </button>
              </div>
            </div>

            {bulkSelectedIds.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setBulkProgress(null)
                  setShowBulkModal(true)
                }}
                className="w-full py-2.5 px-3 rounded-xl bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white text-xs font-black flex items-center justify-center gap-2 shadow-sm cursor-pointer"
              >
                <Send className="w-3.5 h-3.5" />
                <span>Envío Masivo WhatsApp ({bulkSelectedIds.length} marcados)</span>
              </button>
            )}

            {/* BOTÓN Y PANEL DE FILTROS AVANZADOS (DRAWER) */}
            <div className="pt-1 border-t border-gray-100 dark:border-slate-800/80">
              <button
                type="button"
                onClick={() => setShowFilterPanel(!showFilterPanel)}
                className="w-full flex items-center justify-between text-[11px] font-bold text-gray-500 dark:text-gray-400 hover:text-cyan-600 transition py-0.5"
              >
                <span className="flex items-center gap-1.5">
                  <SlidersHorizontal className="w-3.5 h-3.5" />
                  <span>Filtros Avanzados & Orden</span>
                  {(selectedArchetypeFilter || sortBy !== "reciente") && (
                    <span className="w-2 h-2 rounded-full bg-cyan-500 animate-pulse" />
                  )}
                </span>
                <ChevronDown className={`w-3.5 h-3.5 transition-transform ${showFilterPanel ? "rotate-180" : ""}`} />
              </button>

              {showFilterPanel && (
                <div className="mt-2 p-2.5 bg-gray-50 dark:bg-slate-800/60 rounded-xl space-y-2 border border-gray-200 dark:border-slate-700 animate-in fade-in duration-150">
                  <div className="space-y-1">
                    <label className="text-[10px] font-bold text-gray-400 uppercase">Filtrar por Arquetipo:</label>
                    <select
                      value={selectedArchetypeFilter}
                      onChange={e => setSelectedArchetypeFilter(e.target.value)}
                      className="input text-[11px] py-1 w-full bg-white dark:bg-slate-900 border-gray-200 dark:border-slate-700"
                    >
                      <option value="">Todos los arquetipos</option>
                      {archetypeOptions.map(opt => (
                        <option key={opt} value={opt}>{opt}</option>
                      ))}
                    </select>
                    <div className="flex items-center gap-1 pt-1">
                      <input
                        type="text"
                        value={newArchetypeName}
                        onChange={e => setNewArchetypeName(e.target.value)}
                        onKeyDown={e => e.key === "Enter" && handleCreateArchetype()}
                        placeholder="Crear nuevo arquetipo..."
                        className="input text-[11px] py-1 px-2 flex-1 bg-white dark:bg-slate-900 border-gray-200 dark:border-slate-700"
                      />
                      <button
                        type="button"
                        disabled={creatingArchetype || newArchetypeName.trim().length < 3}
                        onClick={handleCreateArchetype}
                        className="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-40 text-white text-[10px] font-extrabold cursor-pointer shrink-0"
                      >
                        {creatingArchetype ? "..." : "+ Crear"}
                      </button>
                    </div>
                  </div>

                  <div className="space-y-1">
                    <label className="text-[10px] font-bold text-gray-400 uppercase">Ordenar por:</label>
                    <select
                      value={sortBy}
                      onChange={e => setSortBy(e.target.value as any)}
                      className="input text-[11px] py-1 w-full bg-white dark:bg-slate-900 border-gray-200 dark:border-slate-700"
                    >
                      <option value="reciente">Más Recientes / Padrón</option>
                      <option value="gasto">Mayor Gasto Acumulado</option>
                      <option value="compras">Mayor Cantidad de Compras</option>
                    </select>
                  </div>

                  {(selectedArchetypeFilter || sortBy !== "reciente") && (
                    <button
                      type="button"
                      onClick={() => { setSelectedArchetypeFilter(""); setSortBy("reciente"); }}
                      className="text-[10px] text-cyan-600 dark:text-cyan-400 font-bold hover:underline block text-right pt-1"
                    >
                      Limpiar Filtros
                    </button>
                  )}
                </div>
              )}
            </div>

            <div className="flex items-center justify-between text-[10px] text-gray-400 px-1 font-bold uppercase pt-1 border-t border-gray-100 dark:border-slate-800">
              <span>Coincidencias: {filteredCustomers.length} {dashboardStats ? `de ${dashboardStats.total_customers.toLocaleString("es-PY")}` : ""}</span>
              <span className="text-emerald-500 flex items-center gap-1 font-mono">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" /> Server-Side ✓
              </span>
            </div>
          </div>

          <div className="card bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-3xl p-2 max-h-[640px] overflow-y-auto space-y-1 shadow-sm divide-y divide-gray-50 dark:divide-slate-800/40">
            {loadingList ? (
              <div className="p-12 text-center text-gray-400 text-xs flex flex-col items-center gap-2">
                <Loader2 className="w-6 h-6 animate-spin text-cyan-600" />
                <span>Buscando en base de 10.495 clientes de Extra Supermercado...</span>
              </div>
            ) : filteredCustomers.length === 0 ? (
              <div className="p-8 text-center text-gray-400 text-xs">
                No se encontraron clientes con el filtro seleccionado.
              </div>
            ) : (
              <>
                {filteredCustomers.map((c) => {
                  const isSelected = c.id === selectedCustomerId
                  const isBulkChecked = bulkSelectedIds.includes(c.id)
                  const isBR = (c as any).idioma === 'pt' || c.telefono?.startsWith("+55")
                  const waInactivo = !c.telefono || c.telefono.trim().length < 6 || (c as any).whatsapp_valido === false
                  return (
                    <div
                      key={c.id}
                      onClick={() => setSelectedCustomerId(c.id)}
                      className={`w-full text-left p-3 rounded-2xl transition flex items-center justify-between gap-2 text-xs cursor-pointer ${
                        isSelected 
                          ? "bg-gradient-to-r from-cyan-500/10 via-blue-500/10 to-indigo-500/10 border-2 border-cyan-500 dark:border-cyan-500 shadow-md" 
                          : "hover:bg-gray-50 dark:hover:bg-slate-800/60 border border-transparent"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={isBulkChecked}
                        disabled={waInactivo}
                        onClick={e => e.stopPropagation()}
                        onChange={(e) => {
                          setBulkSelectedIds(prev =>
                            e.target.checked ? [...prev, c.id] : prev.filter(id => id !== c.id)
                          )
                        }}
                        title={waInactivo ? "Sin WhatsApp activo" : "Marcar para envío masivo"}
                        className="rounded text-emerald-600 shrink-0 cursor-pointer disabled:opacity-30"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <p className={`font-extrabold truncate text-xs ${isSelected ? "text-cyan-700 dark:text-cyan-300 font-black" : "text-gray-900 dark:text-white"}`}>
                            {c.razon_social || "Cliente Registrado"}
                          </p>
                          {isBR ? (
                            <span className="px-1.5 py-0.2 rounded text-[8px] font-black bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20 shrink-0">
                              🇧🇷 PT
                            </span>
                          ) : (
                            <span className="px-1.5 py-0.2 rounded text-[8px] font-black bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20 shrink-0">
                              🇵🇾 ES
                            </span>
                          )}
                          {waInactivo ? (
                            <span className="px-1.5 py-0.2 rounded text-[8px] font-black bg-rose-500/10 text-rose-600 border border-rose-500/20 shrink-0">
                              Sin WA
                            </span>
                          ) : (
                            <span className="px-1.5 py-0.2 rounded text-[8px] font-black bg-emerald-500/10 text-emerald-600 border border-emerald-500/20 shrink-0">
                              WA ✓
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-2 text-[10px] text-gray-400 font-mono mt-1 flex-wrap">
                          <span>DOC: {c.ruc || c.ci || "S/D"}</span>
                          <span>•</span>
                          <span>{c.telefono || "Sin Teléfono"}</span>
                        </div>
                      </div>
                      <ChevronRight className={`w-4 h-4 shrink-0 transition-transform ${isSelected ? "text-cyan-600 translate-x-1" : "text-gray-300"}`} />
                    </div>
                  )
                })}

                {hasMore && (
                  <div className="p-2 pt-3 text-center">
                    <button
                      type="button"
                      onClick={() => loadCustomers(false)}
                      disabled={loadingMore}
                      className="w-full py-2.5 rounded-xl bg-gray-50 dark:bg-slate-800/80 hover:bg-gray-100 dark:hover:bg-slate-800 text-xs font-bold text-cyan-600 dark:text-cyan-400 border border-gray-200 dark:border-slate-700 flex items-center justify-center gap-2 transition"
                    >
                      {loadingMore ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
                      <span>Cargar más clientes ({customers.length} cargados)</span>
                    </button>
                  </div>
                )}
              </>
            )}
          </div>
        </div>

        {/* COLUMNA DERECHA: EXPEDIENTE 360°, IA LOCAL Y OFERTAS */}
        <div className="lg:col-span-8 space-y-4">
          {loadingProfile ? (
            <div className="card p-16 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-3xl text-center space-y-3">
              <Loader2 className="w-8 h-8 animate-spin text-cyan-600 mx-auto" />
              <p className="text-sm font-bold text-gray-700 dark:text-gray-300">Cargando expediente 360° del cliente...</p>
              <p className="text-xs text-gray-400">Analizando historial de tickets, canasta habitual y puntos ExtraClub</p>
            </div>
          ) : profile ? (
            <div className="space-y-4 animate-in fade-in duration-200">
              {/* TARJETA HEADER DEL CLIENTE SELECCIONADO */}
              <div className="card p-5 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-3xl shadow-sm space-y-4 relative overflow-hidden">
                <div className="absolute top-0 right-0 w-64 h-64 bg-gradient-to-bl from-cyan-500/10 to-transparent rounded-bl-full pointer-events-none" />
                
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="flex items-center gap-3.5">
                    <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-cyan-600 via-blue-600 to-indigo-600 text-white font-black text-2xl flex items-center justify-center shadow-md shrink-0">
                      {(profile.customer.razon_social || "C")[0].toUpperCase()}
                    </div>
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <h2 className="text-lg font-black text-gray-900 dark:text-white tracking-tight">
                          {profile.customer.razon_social}
                        </h2>
                        
                        {/* ARQUETIPO EDITABLE */}
                        <div className="relative inline-block">
                          <button
                            type="button"
                            onClick={() => setEditingArchetype(!editingArchetype)}
                            className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase tracking-wider bg-indigo-100 text-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-300 border border-indigo-300 dark:border-indigo-800 hover:bg-indigo-200 flex items-center gap-1 transition"
                            title="Haga clic para modificar el arquetipo"
                          >
                            <Bot className="w-3 h-3 text-indigo-600 dark:text-indigo-400" />
                            <span>{profile.customer.arquetipo || "Arquetipo sin definir"}</span>
                            <span className="text-[8px] opacity-70">✎</span>
                          </button>

                          {editingArchetype && (
                            <div className="absolute left-0 mt-1 w-64 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-700 rounded-2xl shadow-xl p-2 z-50 space-y-1">
                              <p className="text-[10px] font-black text-gray-400 uppercase px-2 py-1">Seleccionar Arquetipo</p>
                              {archetypeOptions.map((opt) => (
                                <button
                                  key={opt}
                                  type="button"
                                  onClick={() => handleUpdateArchetype(opt)}
                                  className="w-full text-left px-2.5 py-1.5 rounded-xl text-xs font-bold text-gray-700 dark:text-gray-200 hover:bg-indigo-50 dark:hover:bg-indigo-950/50 hover:text-indigo-600 transition"
                                >
                                  {opt}
                                </button>
                              ))}
                            </div>
                          )}
                        </div>

                        {/* SOCIO / PAÍS */}
                        <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase tracking-wider ${
                          profile.loyalty.tier === "VIP Platino"
                            ? "bg-purple-100 text-purple-800 dark:bg-purple-950/70 dark:text-purple-300 border border-purple-300 dark:border-purple-800"
                            : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                        }`}>
                          ExtraClub {profile.loyalty.tier}
                        </span>

                        {(profile.customer.idioma === 'pt' || profile.customer.telefono?.startsWith('+55')) ? (
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-black bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-300 dark:border-amber-800 flex items-center gap-1">
                            <span>🇧🇷</span> Brasil · PT
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-black bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300 border border-blue-300 dark:border-blue-800 flex items-center gap-1">
                            <span>🇵🇾</span> Paraguay · ES
                          </span>
                        )}
                      </div>

                      <div className="text-xs text-gray-500 dark:text-gray-400 font-mono mt-1.5 flex items-center gap-2 flex-wrap">
                        <span>DOC: {profile.customer.ruc || profile.customer.ci || "S/D"}</span>
                        <span>•</span>
                        {profile.customer.telefono ? (
                          <a 
                            href={`https://wa.me/${profile.customer.telefono.replace(/[^0-9]/g, "")}`} 
                            target="_blank" 
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400 hover:text-emerald-700 font-bold hover:underline"
                          >
                            <Phone className="w-3 h-3" />
                            <span>{profile.customer.telefono}</span>
                            <span className="text-[9px] bg-emerald-100 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 px-1 rounded font-sans">WhatsApp E.164 ✓</span>
                          </a>
                        ) : (
                          <span>Sin teléfono registrado</span>
                        )}
                        <span>•</span>
                        <span>{profile.customer.ciudad || "Pedro Juan Caballero"}</span>
                      </div>
                    </div>
                  </div>

                  {/* BOTÓN RE-ANALIZAR CON QWEN IA */}
                  <div className="flex flex-col sm:items-end gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={handleReanalyzeWithQwen}
                      disabled={reanalyzing}
                      className="px-4 py-2 rounded-xl bg-gradient-to-r from-purple-600 via-indigo-600 to-cyan-600 hover:from-purple-500 hover:to-cyan-500 text-white text-xs font-black transition flex items-center gap-2 shadow-md shadow-purple-500/20"
                    >
                      <Sparkle className={`w-3.5 h-3.5 ${reanalyzing ? "animate-spin text-amber-300" : "text-cyan-300"}`} />
                      <span>{reanalyzing ? "Analizando con IA..." : "⚡ Re-analizar con IA"}</span>
                    </button>

                    <div className="text-right bg-gray-50 dark:bg-slate-800/50 px-3 py-1.5 rounded-xl border border-gray-100 dark:border-slate-700">
                      <span className="text-[9px] font-bold text-gray-400 uppercase block">Puntos ExtraClub</span>
                      <span className="font-mono font-black text-sm text-purple-600 dark:text-purple-400">
                        {profile.loyalty.total_points.toLocaleString("es-PY")} pts
                      </span>
                    </div>
                  </div>
                </div>

                {/* GESTIÓN INTERACTIVA DE TAGS DE CONDUCTA */}
                <div className="pt-2 border-t border-gray-100 dark:border-slate-800/80 flex items-center gap-2 flex-wrap text-xs">
                  <span className="text-[10px] font-black text-gray-400 uppercase flex items-center gap-1">
                    <Tag className="w-3 h-3 text-cyan-600" /> Tags Conductuales:
                  </span>
                  {(profile.customer.tags || []).map((t) => (
                    <span 
                      key={t} 
                      className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-lg bg-cyan-50 dark:bg-cyan-950/60 text-cyan-800 dark:text-cyan-300 border border-cyan-200 dark:border-cyan-800 text-[11px] font-bold"
                    >
                      <span>#{t}</span>
                      <button
                        type="button"
                        onClick={() => handleRemoveTag(t)}
                        className="hover:text-red-600 text-gray-400 ml-0.5 text-xs font-black leading-none"
                        title="Eliminar tag"
                      >
                        ×
                      </button>
                    </span>
                  ))}

                  {showTagInput ? (
                    <div className="inline-flex items-center gap-1">
                      <input
                        type="text"
                        value={newTagInput}
                        onChange={e => setNewTagInput(e.target.value)}
                        onKeyDown={e => { if (e.key === "Enter") handleAddTag() }}
                        placeholder="nuevo_tag..."
                        autoFocus
                        className="input text-[10px] py-0.5 px-2 w-28 rounded-lg bg-white dark:bg-slate-800 border-gray-300"
                      />
                      <button
                        type="button"
                        onClick={handleAddTag}
                        className="px-2 py-0.5 rounded-lg bg-cyan-600 text-white text-[10px] font-bold"
                      >
                        OK
                      </button>
                      <button
                        type="button"
                        onClick={() => { setShowTagInput(false); setNewTagInput(""); }}
                        className="text-gray-400 hover:text-gray-600 text-xs px-1"
                      >
                        ✕
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setShowTagInput(true)}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-gray-100 dark:bg-slate-800 text-gray-600 dark:text-gray-300 hover:bg-cyan-50 hover:text-cyan-700 text-[10px] font-bold border border-dashed border-gray-300 dark:border-slate-700 transition"
                    >
                      <Plus className="w-3 h-3" />
                      <span>Agregar Tag</span>
                    </button>
                  )}
                </div>

                {/* CAJA DE ESENCIA CONDUCTUAL QWEN 2.5 (SI EXISTE) */}
                {profile.customer.ia_analisis?.esencia && (
                  <div className="p-3.5 rounded-2xl bg-gradient-to-r from-purple-500/10 via-indigo-500/10 to-cyan-500/10 border border-purple-500/20 space-y-1.5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-1.5 text-purple-700 dark:text-purple-300 font-extrabold text-[11px] uppercase tracking-wide">
                        <Sparkles className="w-3.5 h-3.5" />
                        <span>Esencia Conductual (IA)</span>
                      </div>
                      {profile.customer.ia_analisis.modelo && (
                        <span className="text-[9px] text-gray-400 font-mono">
                          {profile.customer.ia_analisis.modelo}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-gray-700 dark:text-gray-200 leading-relaxed font-medium italic">
                      "{profile.customer.ia_analisis.esencia}"
                    </p>
                    {profile.customer.ia_analisis.producto_sugerido_promo && (
                      <div className="flex items-center gap-2 pt-1 text-[11px]">
                        <span className="font-bold text-gray-500">Producto Gancho Sugerido:</span>
                        <span className="font-extrabold text-cyan-600 dark:text-cyan-400 bg-cyan-50 dark:bg-cyan-950/60 px-2 py-0.5 rounded-md border border-cyan-200 dark:border-cyan-800">
                          {profile.customer.ia_analisis.producto_sugerido_promo}
                        </span>
                        <button
                          type="button"
                          onClick={() => handleOpenCreateOfferModal({ producto: profile.customer.ia_analisis?.producto_sugerido_promo })}
                          className="ml-auto text-[10px] font-black text-purple-600 dark:text-purple-400 hover:underline flex items-center gap-1"
                        >
                          <span>Crear Promo Ahora</span>
                          <ArrowRight className="w-3 h-3" />
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {/* TABS 360 SIN SCROLL (BARRA SEGMENTADA) */}
                <div className="border-t border-gray-100 dark:border-slate-800 pt-3">
                  <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-5 gap-1.5 p-1.5 rounded-2xl bg-slate-100/90 dark:bg-slate-800/70 border border-slate-200/80 dark:border-slate-700/80">
                    {[
                      { id: "perfil", label: "Visión General", badge: null as string | null, icon: UserCheck },
                      { id: "canasta_habitual", label: "Canasta", badge: String(profile.frequent_basket.length), icon: ShoppingBag },
                      { id: "ofertas_personalizadas", label: "Ofertas", badge: String(customerOffers.length), icon: Gift },
                      { id: "scoring_rfm", label: "Scoring RFM", badge: `${profile.rfm.score}`, icon: Star },
                      { id: "campanias_retencion", label: "Hub WhatsApp", badge: null as string | null, icon: MessageCircle },
                    ].map((t) => {
                      const active = tab === t.id
                      return (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => setTab(t.id as Tab)}
                          className={`flex items-center justify-center gap-1.5 px-2.5 py-2 rounded-xl text-[11px] font-extrabold transition cursor-pointer ${
                            active
                              ? "bg-white dark:bg-slate-900 text-cyan-700 dark:text-cyan-300 shadow-sm ring-1 ring-cyan-500/25"
                              : "text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white hover:bg-white/60 dark:hover:bg-slate-800"
                          }`}
                        >
                          <t.icon className={`w-3.5 h-3.5 shrink-0 ${active ? "text-cyan-600 dark:text-cyan-400" : "opacity-75"}`} />
                          <span className="truncate">{t.label}</span>
                          {t.badge !== null && (
                            <span
                              className={`px-1.5 py-0.5 rounded-full text-[9px] font-black leading-none ${
                                active
                                  ? "bg-cyan-100 text-cyan-800 dark:bg-cyan-950 dark:text-cyan-300"
                                  : "bg-slate-200/80 text-slate-600 dark:bg-slate-700 dark:text-slate-300"
                              }`}
                            >
                              {t.badge}
                            </span>
                          )}
                        </button>
                      )
                    })}
                  </div>
                </div>
              </div>

              {/* TAB 1: VISIÓN GENERAL & HISTORIAL DE TICKETS */}
              {tab === "perfil" && (
                <div className="space-y-4">
                  {/* KPIS REALES DEL CLIENTE */}
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                    <div className="card p-4 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl space-y-1 shadow-xs">
                      <div className="flex items-center justify-between">
                        <span className="text-[10px] font-bold text-gray-400 uppercase">Compras Registradas</span>
                        <ShoppingCart className="w-4 h-4 text-cyan-600" />
                      </div>
                      <p className="text-xl font-black font-mono text-cyan-600">
                        {profile.kpis.total_tickets} tickets
                      </p>
                      <span className="text-[10px] text-gray-400">
                        {profile.kpis.avg_days_between_visits ? `Visita cada ~${profile.kpis.avg_days_between_visits} días` : "Cliente con historial"}
                      </span>
                    </div>

                    <div className="card p-4 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl space-y-1 shadow-xs">
                      <div className="flex items-center justify-between">
                        <span className="text-[10px] font-bold text-gray-400 uppercase">Gasto Total Acumulado</span>
                        <DollarSign className="w-4 h-4 text-emerald-600" />
                      </div>
                      <p className="text-xl font-black font-mono text-emerald-600">
                        {formatPYG(profile.kpis.total_spent)}
                      </p>
                      <span className="text-[10px] text-gray-400">
                        Ticket medio: {formatPYG(profile.kpis.avg_ticket)}
                      </span>
                    </div>

                    <div className="card p-4 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl space-y-1 shadow-xs">
                      <div className="flex items-center justify-between">
                        <span className="text-[10px] font-bold text-gray-400 uppercase">Última Compra</span>
                        <Clock className="w-4 h-4 text-purple-600" />
                      </div>
                      <p className="text-xl font-black font-mono text-purple-600">
                        {profile.kpis.days_since_last_purchase === 0 ? "Hoy" : `Hace ${profile.kpis.days_since_last_purchase}d`}
                      </p>
                      <span className="text-[10px] text-gray-400">
                        {profile.kpis.last_purchase ? formatDate(profile.kpis.last_purchase) : "Sin fecha"}
                      </span>
                    </div>
                  </div>

                  {/* TABLA DE TICKETS RECIENTES */}
                  <div className="card bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl shadow-xs overflow-hidden text-xs">
                    <div className="p-3.5 bg-gray-50 dark:bg-slate-800/60 font-black text-gray-600 dark:text-gray-300 uppercase text-[10px] border-b border-gray-100 dark:border-slate-800 flex items-center justify-between">
                      <span>Últimos Comprobantes de Venta Emitidos</span>
                      <span className="text-gray-400 font-normal">{profile.recent_sales.length} comprobantes recientes</span>
                    </div>
                    {profile.recent_sales.length === 0 ? (
                      <div className="p-6 text-center text-gray-400 text-xs">No hay ventas registradas para este cliente.</div>
                    ) : (
                      <div className="divide-y divide-gray-100 dark:divide-slate-800/60">
                        {profile.recent_sales.map((sale) => (
                          <div key={sale.id} className="p-3 flex items-center justify-between gap-3 hover:bg-gray-50/60 dark:hover:bg-slate-800/40 transition">
                            <div className="flex items-center gap-3">
                              <div className="p-2 rounded-xl bg-cyan-50 dark:bg-cyan-950/40 text-cyan-600 font-mono font-bold text-[11px]">
                                #{sale.numero}
                              </div>
                              <div>
                                <p className="font-bold text-gray-900 dark:text-white">
                                  {sale.fecha ? formatDate(sale.fecha) : "Fecha no registrada"}
                                </p>
                                <span className="text-[10px] text-gray-400">{sale.items_count} productos</span>
                              </div>
                            </div>
                            <div className="text-right">
                              <p className="font-mono font-black text-emerald-600 text-sm">
                                {formatPYG(sale.total)}
                              </p>
                              <span className="text-[9px] uppercase px-1.5 py-0.5 rounded bg-emerald-100 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 font-bold">
                                {sale.estado}
                              </span>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* TAB 2: CANASTA HABITUAL */}
              {tab === "canasta_habitual" && (
                <div className="card bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl shadow-xs overflow-hidden text-xs">
                  <div className="p-3.5 bg-gray-50 dark:bg-slate-800/60 font-black text-gray-600 dark:text-gray-300 uppercase text-[10px] border-b border-gray-100 dark:border-slate-800 flex items-center justify-between">
                    <span>Productos Más Comprados por el Cliente</span>
                    <span className="text-gray-400 font-normal">Base para ofertas "Te Extrañamos"</span>
                  </div>
                  {profile.frequent_basket.length === 0 ? (
                    <div className="p-8 text-center text-gray-400 text-xs">Sin registros de canasta habitual aún.</div>
                  ) : (
                    <div className="divide-y divide-gray-100 dark:divide-slate-800/60">
                      {profile.frequent_basket.map((item, idx) => (
                        <div key={item.product_id} className="p-3.5 flex items-center justify-between gap-3 hover:bg-gray-50/60 dark:hover:bg-slate-800/40 transition">
                          <div className="flex items-center gap-3">
                            <span className="w-6 h-6 rounded-lg bg-gray-100 dark:bg-slate-800 font-mono font-black text-[11px] text-gray-600 dark:text-gray-300 flex items-center justify-center">
                              #{idx + 1}
                            </span>
                            <div>
                              <p className="font-extrabold text-gray-900 dark:text-white text-xs">
                                {item.producto}
                              </p>
                              <span className="text-[10px] text-gray-400 font-medium">
                                Categoría: {item.categoria} · {item.veces} compras registradas ({item.unidades.toFixed(1)} u.)
                              </span>
                            </div>
                          </div>
                          <div className="flex items-center gap-3">
                            <div className="text-right">
                              <p className="font-mono font-black text-gray-900 dark:text-white text-xs">
                                {formatPYG(item.total)}
                              </p>
                              <span className="text-[9px] text-gray-400">Total gastado</span>
                            </div>
                            <button
                              type="button"
                              onClick={() => handleOpenCreateOfferModal(item)}
                              className="px-3 py-1.5 rounded-xl bg-purple-50 dark:bg-purple-950/60 hover:bg-purple-100 text-purple-700 dark:text-purple-300 border border-purple-200 dark:border-purple-800 text-[10px] font-black transition flex items-center gap-1 shrink-0"
                            >
                              <Gift className="w-3 h-3" />
                              <span>Crear Promo</span>
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* TAB 3: OFERTAS "TE EXTRAÑAMOS" CON IMPACTO EN CAJA */}
              {tab === "ofertas_personalizadas" && (
                <div className="space-y-4 text-xs">
                  <div className="card p-4 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl shadow-xs flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div>
                      <h3 className="font-black text-sm text-gray-900 dark:text-white flex items-center gap-2">
                        <Gift className="w-4 h-4 text-purple-600" />
                        <span>Ofertas Dirigidas "Te Extrañamos"</span>
                      </h3>
                      <p className="text-[11px] text-gray-400 mt-0.5">
                        El cliente dictará su cédula en caja y el POS aplicará el precio especial de forma automática.
                      </p>
                    </div>

                    <button
                      type="button"
                      onClick={() => handleOpenCreateOfferModal()}
                      className="px-4 py-2 rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 text-white font-extrabold text-xs flex items-center gap-2 shadow-md shadow-purple-500/20 self-start sm:self-auto"
                    >
                      <Plus className="w-4 h-4" />
                      <span>Crear Nueva Oferta Anti-Costo</span>
                    </button>
                  </div>

                  {/* LISTA DE OFERTAS EXISTENTES */}
                  <div className="card bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl shadow-xs overflow-hidden">
                    <div className="p-3.5 bg-gray-50 dark:bg-slate-800/60 font-black text-gray-600 dark:text-gray-300 uppercase text-[10px] border-b border-gray-100 dark:border-slate-800">
                      Historial de Ofertas Dirigidas ({customerOffers.length})
                    </div>
                    {loadingOffers ? (
                      <div className="p-8 text-center text-gray-400">
                        <Loader2 className="w-5 h-5 animate-spin mx-auto text-purple-600 mb-1" />
                        <span>Cargando ofertas del cliente...</span>
                      </div>
                    ) : customerOffers.length === 0 ? (
                      <div className="p-8 text-center text-gray-400 space-y-2">
                        <p>No hay ofertas dirigidas creadas para este cliente aún.</p>
                        <button
                          type="button"
                          onClick={() => handleOpenCreateOfferModal()}
                          className="text-xs font-bold text-purple-600 hover:underline inline-flex items-center gap-1"
                        >
                          <span>Crear la primera oferta en sus productos favoritos</span>
                          <ArrowRight className="w-3 h-3" />
                        </button>
                      </div>
                    ) : (
                      <div className="divide-y divide-gray-100 dark:divide-slate-800/60">
                        {customerOffers.map((off) => (
                          <div key={off.id} className="p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-gray-50/50 dark:hover:bg-slate-800/40 transition">
                            <div className="space-y-1">
                              <div className="flex items-center gap-2">
                                <span className="font-extrabold text-gray-900 dark:text-white text-xs">{off.titulo}</span>
                                {off.is_active ? (
                                  <span className="px-2 py-0.5 rounded-full text-[9px] font-black uppercase tracking-wider bg-emerald-100 dark:bg-emerald-950/60 text-emerald-800 dark:text-emerald-300 border border-emerald-300 flex items-center gap-1">
                                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-ping" />
                                    Activa en Caja
                                  </span>
                                ) : (
                                  <span className="px-2 py-0.5 rounded-full text-[9px] font-black uppercase tracking-wider bg-gray-100 dark:bg-slate-800 text-gray-600 dark:text-gray-400">
                                    {off.usado ? "Canjeada en POS ✓" : "Vencida"}
                                  </span>
                                )}
                              </div>
                              <p className="text-[11px] text-gray-500 dark:text-gray-400 leading-relaxed">
                                {off.descripcion}
                              </p>
                              <div className="flex items-center gap-3 text-[10px] text-gray-400 font-mono pt-0.5">
                                <span>Producto: {off.producto_nombre}</span>
                                <span>•</span>
                                <span>Válido hasta: {off.valido_hasta ? formatDate(off.valido_hasta) : "Sin vencimiento"}</span>
                              </div>
                            </div>

                            <div className="text-right shrink-0 bg-gray-50 dark:bg-slate-800/60 p-2.5 rounded-xl border border-gray-100 dark:border-slate-700">
                              <span className="text-[9px] font-bold text-gray-400 uppercase block">Precio Oferta</span>
                              <span className="font-mono font-black text-sm text-emerald-600 dark:text-emerald-400">
                                {formatPYG(off.precio_oferta || off.valor)}
                              </span>
                              {off.precio_normal > (off.precio_oferta || off.valor) && (
                                <span className="text-[9px] line-through text-gray-400 block font-mono">
                                  {formatPYG(off.precio_normal)}
                                </span>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* TAB 4: SCORING RFM */}
              {tab === "scoring_rfm" && (
                <div className="space-y-4 text-xs">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div className="p-4 rounded-2xl bg-gray-50 dark:bg-slate-800/50 border border-gray-100 dark:border-slate-700/60 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="font-black uppercase text-[10px] text-gray-500">Recencia (R)</span>
                        <Clock className="w-4 h-4 text-cyan-500" />
                      </div>
                      <p className="text-xl font-black font-mono text-gray-900 dark:text-white">
                        {profile.rfm.days_since} días
                      </p>
                      <p className="text-[10px] text-gray-400">
                        {profile.rfm.days_since <= 15 ? "🟢 Visita muy reciente" : profile.rfm.days_since <= 30 ? "🟡 Frecuencia moderada" : "🔴 Riesgo de abandono"}
                      </p>
                    </div>

                    <div className="p-4 rounded-2xl bg-gray-50 dark:bg-slate-800/50 border border-gray-100 dark:border-slate-700/60 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="font-black uppercase text-[10px] text-gray-500">Frecuencia (F)</span>
                        <ShoppingCart className="w-4 h-4 text-purple-500" />
                      </div>
                      <p className="text-xl font-black font-mono text-gray-900 dark:text-white">
                        {profile.rfm.total_tickets} compras
                      </p>
                      <p className="text-[10px] text-gray-400">
                        {profile.rfm.total_tickets >= 10 ? "🟢 Comprador habitual VIP" : "🟡 Comprador regular"}
                      </p>
                    </div>

                    <div className="p-4 rounded-2xl bg-gray-50 dark:bg-slate-800/50 border border-gray-100 dark:border-slate-700/60 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="font-black uppercase text-[10px] text-gray-500">Monetario (M)</span>
                        <DollarSign className="w-4 h-4 text-emerald-500" />
                      </div>
                      <p className="text-xl font-black font-mono text-gray-900 dark:text-white">
                        {formatPYG(profile.rfm.total_spent)}
                      </p>
                      <p className="text-[10px] text-gray-400">
                        Gasto total acumulado en caja
                      </p>
                    </div>
                  </div>

                  <div className="p-4 rounded-2xl bg-cyan-50 dark:bg-cyan-950/30 border border-cyan-200 dark:border-cyan-800/60 flex items-start gap-3">
                    <Sparkles className="w-5 h-5 text-cyan-600 shrink-0 mt-0.5" />
                    <div>
                      <h4 className="font-extrabold text-cyan-900 dark:text-cyan-200 text-xs">
                        Estrategia Sugerida para {profile.customer.razon_social}:
                      </h4>
                      <p className="text-[11px] text-cyan-800 dark:text-cyan-300 mt-1 leading-relaxed">
                        {profile.rfm.days_since > 45 
                          ? "Cliente en riesgo de fuga (>45 días). Activar campaña 'Te Extrañamos' con oferta dirigida en su producto favorito para reactivar la visita en góndola."
                          : profile.loyalty.tier === "VIP Platino"
                          ? "Cliente VIP de alto consumo. Reconocer en cada visita y ofrecer multiplicador doble de puntos en fechas promocionales."
                          : "Cliente recurrente. Fomentar mayor ticket ofreciendo combos y acumulación de puntos ExtraClub."}
                      </p>
                    </div>
                  </div>
                </div>
              )}

              {/* TAB 5: HUB WHATSAPP INTELLIZAPP & SIMULADOR EN VIVO */}
              {tab === "campanias_retencion" && (
                <div className="card p-6 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-3xl shadow-xs space-y-6 text-xs">
                  {/* CABECERA DEL HUB & CONMUTADOR BILINGÜE */}
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-gray-100 dark:border-slate-800 pb-4">
                    <div>
                      <h3 className="font-black text-sm text-gray-900 dark:text-white uppercase flex items-center gap-2">
                        <MessageCircle className="w-4 h-4 text-emerald-500" /> 
                        <span>Hub de Comunicación WhatsApp Oficial (Meta Cloud)</span>
                      </h3>
                      <p className="text-[11px] text-gray-400 mt-0.5">
                        Envío directo desde +595 985 656668 con descuentos reales en caja, botones interactivos y entrega de QR a $0.
                      </p>
                    </div>

                    {/* SELECTOR BILINGÜE ES / PT */}
                    <div className="flex items-center gap-1 bg-gray-100 dark:bg-slate-800 p-1 rounded-xl self-start sm:self-auto shrink-0">
                      <button
                        type="button"
                        onClick={() => {
                          setMsgLanguage("es")
                          if (activeTemplate !== "libre") {
                            setCustomMsg(generateTemplateMessage(activeTemplate, "es"))
                          }
                        }}
                        className={`px-3 py-1 rounded-lg text-xs font-black transition flex items-center gap-1.5 ${
                          msgLanguage === "es"
                            ? "bg-white dark:bg-slate-700 text-blue-600 dark:text-blue-300 shadow-xs"
                            : "text-gray-500 hover:text-gray-900 dark:hover:text-white"
                        }`}
                      >
                        <span>🇵🇾</span>
                        <span>Español</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setMsgLanguage("pt")
                          if (activeTemplate !== "libre") {
                            setCustomMsg(generateTemplateMessage(activeTemplate, "pt"))
                          }
                        }}
                        className={`px-3 py-1 rounded-lg text-xs font-black transition flex items-center gap-1.5 ${
                          msgLanguage === "pt"
                            ? "bg-white dark:bg-slate-700 text-amber-600 dark:text-amber-300 shadow-xs"
                            : "text-gray-500 hover:text-gray-900 dark:hover:text-white"
                        }`}
                      >
                        <span>🇧🇷</span>
                        <span>Português</span>
                      </button>
                    </div>
                  </div>

                  {/* CONTEXTO REAL DEL CLIENTE */}
                  <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
                    <div className="p-2.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700/60">
                      <span className="text-[9px] font-bold uppercase text-slate-400 block">Inactividad</span>
                      <strong className={`text-xs font-mono font-black ${profile.rfm.days_since > 30 ? "text-rose-600" : "text-emerald-600"}`}>
                        {profile.rfm.days_since} días
                      </strong>
                    </div>
                    <div className="p-2.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700/60">
                      <span className="text-[9px] font-bold uppercase text-slate-400 block">Segmento RFM</span>
                      <strong className="text-xs font-black text-slate-900 dark:text-white truncate block">{profile.rfm.segment}</strong>
                    </div>
                    <div className="p-2.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700/60">
                      <span className="text-[9px] font-bold uppercase text-slate-400 block">Ticket Promedio</span>
                      <strong className="text-xs font-mono font-black text-slate-900 dark:text-white">{formatPYG(profile.rfm.total_spent / Math.max(1, profile.rfm.total_tickets))}</strong>
                    </div>
                    <div className="p-2.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700/60">
                      <span className="text-[9px] font-bold uppercase text-slate-400 block">ExtraClub</span>
                      <strong className="text-xs font-mono font-black text-cyan-600">{profile.loyalty.total_points.toLocaleString("es-PY")} pts</strong>
                    </div>
                    <div className="p-2.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700/60">
                      <span className="text-[9px] font-bold uppercase text-slate-400 block">Ofertas Activas</span>
                      <strong className="text-xs font-mono font-black text-purple-600">{customerOffers.filter(o => o.is_active).length} vigentes</strong>
                    </div>
                  </div>

                  {/* SELECTOR MULTI-PRODUCTO DE CANASTA FRECUENTE + CREACIÓN RÁPIDA DE OFERTA */}
                  <div className="p-3.5 rounded-2xl bg-purple-50/40 dark:bg-purple-950/20 border border-purple-200/60 dark:border-purple-800/40 space-y-2.5">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="text-[10px] font-black text-purple-900 dark:text-purple-200 uppercase tracking-wider flex items-center gap-1.5">
                        <ShoppingBag className="w-3.5 h-3.5 text-purple-600" />
                        Canasta Frecuente del Cliente (seleccioná 1 o más productos para el mensaje u oferta):
                      </span>
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <div className="flex items-center gap-1 bg-white dark:bg-slate-900 border border-purple-200 dark:border-purple-800 rounded-xl px-1.5 py-0.5">
                          {[10, 15, 20, 25].map(pct => (
                            <button
                              key={pct}
                              type="button"
                              onClick={() => setOfferDiscountPct(pct)}
                              className={`px-1.5 py-0.5 rounded-lg text-[10px] font-black transition cursor-pointer ${
                                offerDiscountPct === pct
                                  ? "bg-purple-600 text-white"
                                  : "text-purple-700 dark:text-purple-300 hover:bg-purple-100"
                              }`}
                            >
                              {pct}%
                            </button>
                          ))}
                          <input
                            type="text"
                            inputMode="numeric"
                            value={offerDiscountPct === 0 ? "" : String(offerDiscountPct)}
                            onChange={e => {
                              const raw = e.target.value.replace(/\D/g, "")
                              setOfferDiscountPct(raw === "" ? 0 : Math.min(80, Number(raw)))
                            }}
                            onBlur={() => setOfferDiscountPct(p => Math.max(2, Math.min(80, p || 10)))}
                            className="w-10 text-right text-[10px] font-mono font-black bg-transparent text-purple-700 dark:text-purple-300 focus:outline-none"
                            title="Porcentaje personalizado"
                          />
                          <span className="text-[10px] font-bold text-purple-400">%</span>
                        </div>
                        <button
                          type="button"
                          onClick={() => {
                            const picked = profile.frequent_basket.filter(b => selectedBasketIds.includes(b.product_id))
                            handleOpenCreateOfferModal(picked[0], picked, offerDiscountPct)
                          }}
                          className="px-3 py-1 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-[11px] font-extrabold flex items-center gap-1 transition cursor-pointer"
                        >
                          <Gift className="w-3 h-3" />
                          Crear Oferta "Te Extrañamos" ({selectedBasketIds.length || 1} · {offerDiscountPct}%)
                        </button>
                      </div>
                    </div>
                    {profile.frequent_basket.length === 0 ? (
                      <p className="text-[11px] text-slate-400">Este cliente aún no tiene historial de productos frecuentes.</p>
                    ) : (
                      <div className="flex flex-wrap gap-1.5">
                        {profile.frequent_basket.slice(0, 12).map((b) => {
                          const isChecked = selectedBasketIds.includes(b.product_id)
                          const unitP = Math.round(b.total / Math.max(1, b.unidades))
                          const hasOffer = customerOffers.some(o => o.is_active && o.product_id === b.product_id)
                          return (
                            <button
                              key={b.product_id}
                              type="button"
                              onClick={() => {
                                const nextIds = isChecked
                                  ? selectedBasketIds.filter(id => id !== b.product_id)
                                  : [...selectedBasketIds, b.product_id]
                                setSelectedBasketIds(nextIds)
                                if (activeTemplate !== "libre") {
                                  setCustomMsg(generateTemplateMessage(activeTemplate, msgLanguage, nextIds))
                                }
                              }}
                              className={`px-2.5 py-1.5 rounded-xl text-[11px] font-bold border transition flex items-center gap-1.5 cursor-pointer ${
                                isChecked
                                  ? "bg-purple-600 border-purple-600 text-white shadow-xs"
                                  : "bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:border-purple-400"
                              }`}
                            >
                              <span>{isChecked ? "✓" : "+"}</span>
                              <span className="truncate max-w-[180px]">{b.producto}</span>
                              <span className={`font-mono text-[10px] ${isChecked ? "text-purple-100" : "text-slate-400"}`}>
                                {formatPYG(unitP)}
                              </span>
                              {hasOffer && (
                                <span className="px-1 py-0.2 rounded bg-emerald-500 text-white text-[9px] font-black">OFERTA</span>
                              )}
                            </button>
                          )
                        })}
                      </div>
                    )}
                  </div>

                  {/* PLANTILLAS ESPECIALIZADAS */}
                  <div className="space-y-1.5">
                    <span className="text-[10px] font-black text-gray-400 uppercase tracking-wider block">
                      Seleccionar Plantilla según Tipo de Oferta:
                    </span>
                    <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                      {[
                        { id: "oferta", title: "Oferta 1-a-1", desc: "Productos seleccionados", icon: Percent, color: "text-purple-600" },
                        { id: "reactivacion", title: "Te Extrañamos", desc: `${profile.rfm.days_since}d sin comprar`, icon: HeartHandshake, color: "text-amber-500" },
                        { id: "ofertas_activas", title: "Ofertas Vigentes", desc: `${customerOffers.filter(o => o.is_active).length} activas en caja`, icon: Gift, color: "text-rose-500" },
                        { id: "extraclub", title: "Puntos ExtraClub", desc: "Saldo y vales reales", icon: Sparkles, color: "text-cyan-600" },
                        { id: "libre", title: "Redacción Libre", desc: "Mensaje con tokens reales", icon: MessageSquareText, color: "text-emerald-600" },
                      ].map((tpl) => (
                        <button
                          key={tpl.id}
                          type="button"
                          onClick={() => {
                            setActiveTemplate(tpl.id as any)
                            if (tpl.id !== "libre") {
                              setCustomMsg(generateTemplateMessage(tpl.id as any, msgLanguage))
                            }
                            setSentSuccess(false)
                          }}
                          className={`p-2.5 rounded-2xl border text-left transition space-y-1 cursor-pointer ${
                            activeTemplate === tpl.id
                              ? "bg-cyan-50 dark:bg-cyan-950/40 border-cyan-500 dark:border-cyan-500 shadow-xs"
                              : "bg-gray-50/70 dark:bg-slate-800/50 border-gray-200 dark:border-slate-700/80 hover:border-gray-300"
                          }`}
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-extrabold text-gray-900 dark:text-white text-xs">{tpl.title}</span>
                            <tpl.icon className={`w-3.5 h-3.5 ${tpl.color}`} />
                          </div>
                          <p className="text-[9px] text-gray-400 leading-tight">{tpl.desc}</p>
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* TOKENS DINÁMICOS DE INSERCIÓN RÁPIDA (100% DATOS REALES) */}
                  <div className="flex items-center gap-1.5 flex-wrap bg-gray-50 dark:bg-slate-800/40 p-2.5 rounded-2xl border border-gray-100 dark:border-slate-800">
                    <span className="text-[10px] font-black text-gray-400 uppercase flex items-center gap-1 mr-1">
                      <Tag className="w-3 h-3 text-cyan-600" /> Insertar Dato Real:
                    </span>
                    {[
                      { label: "{primer_nombre}", val: (profile.customer.razon_social || "").split(",")[0].split(" ")[0] },
                      { label: "{cedula}", val: profile.customer.ruc || "S/D" },
                      { label: "{dias_inactivo}", val: `${profile.rfm.days_since} días` },
                      {
                        label: "{productos_seleccionados}",
                        val: profile.frequent_basket
                          .filter(b => selectedBasketIds.includes(b.product_id))
                          .map(b => `*${b.producto}*`)
                          .join(", ") || profile.frequent_basket[0]?.producto || ""
                      },
                      { label: "{ticket_promedio}", val: formatPYG(profile.rfm.total_spent / Math.max(1, profile.rfm.total_tickets)) },
                      { label: "{puntos_club}", val: `${profile.loyalty.total_points.toLocaleString("es-PY")} pts (${formatPYG(profile.loyalty.redeemable_value_pyg)})` },
                    ].filter(tk => tk.val).map((tk) => (
                      <button
                        key={tk.label}
                        type="button"
                        onClick={() => setCustomMsg(prev => `${prev}${prev ? " " : ""}${tk.val}`)}
                        className="px-2 py-1 rounded-lg bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-700 text-[10px] font-mono font-bold text-gray-700 dark:text-gray-300 hover:border-cyan-500 hover:text-cyan-600 transition shadow-2xs cursor-pointer"
                        title={`Inserta: ${tk.val}`}
                      >
                        {tk.label}
                      </button>
                    ))}
                  </div>

                  {/* LAYOUT DE 2 COLUMNAS: EDITOR + SIMULADOR SMARTPHONE DE WHATSAPP */}
                  <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
                    {/* COLUMNA IZQUIERDA: EDITOR Y ACCIONES */}
                    <div className="lg:col-span-7 space-y-4">
                      {["oferta", "reactivacion", "ofertas_activas"].includes(activeTemplate) && selectedBasketIds.some(pid => !customerOffers.some(o => o.is_active && o.product_id === pid)) && (
                        <div className="p-3 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-300 dark:border-amber-700 text-[11px] text-amber-900 dark:text-amber-200 font-semibold">
                          ⚡ Al presionar <strong>Enviar WhatsApp</strong>, los productos seleccionados que aún no tengan oferta activa se activarán automáticamente en caja con <strong>{offerDiscountPct}% OFF</strong> (o podés editar uno por uno en "Crear Oferta").
                        </div>
                      )}
                      <div className="space-y-2 bg-gray-50 dark:bg-slate-800/40 p-4 rounded-2xl border border-gray-100 dark:border-slate-700/60">
                        <div className="flex items-center justify-between text-xs gap-2">
                          <span className="font-bold text-gray-700 dark:text-gray-300">
                            Cuerpo del Mensaje (con soporte *negrita* y ~tachado~):
                          </span>
                          <div className="flex items-center gap-2">
                            {activeTemplate !== "libre" && (
                              <button
                                type="button"
                                onClick={() => setCustomMsg(generateTemplateMessage(activeTemplate, msgLanguage))}
                                className="px-2 py-0.5 rounded-lg bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 text-[10px] font-extrabold hover:bg-emerald-100 transition cursor-pointer"
                                title="Generar otra redacción y estructura distinta (anti-spam)"
                              >
                                🎲 Variar texto
                              </button>
                            )}
                            <span className="text-[10px] text-gray-400 font-mono">
                              {customMsg.length} caracteres
                            </span>
                          </div>
                        </div>
                        <textarea
                          rows={7}
                          value={customMsg}
                          onChange={e => setCustomMsg(e.target.value)}
                          className="input w-full text-xs font-sans leading-relaxed bg-white dark:bg-slate-900 p-3.5 rounded-xl border-gray-200 dark:border-slate-700 focus:ring-emerald-500"
                          placeholder="Escriba o personalice el mensaje para el cliente..."
                        />

                        {/* ACCIONES DE ENVÍO */}
                        <div className="pt-2 flex items-center justify-between gap-2 flex-wrap">
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => {
                                navigator.clipboard.writeText(customMsg)
                                setCopiedMsg(true)
                                setTimeout(() => setCopiedMsg(false), 2000)
                                toast.success("Copiado al portapapeles", "Listo para pegar en WhatsApp.")
                              }}
                              className="px-3 py-2 rounded-xl bg-gray-100 dark:bg-slate-800 hover:bg-gray-200 text-gray-700 dark:text-gray-300 font-bold text-xs flex items-center gap-1.5 transition"
                            >
                              {copiedMsg ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5 text-gray-500" />}
                              <span>{copiedMsg ? "¡Copiado!" : "Copiar"}</span>
                            </button>

                            {profile.customer.telefono && (
                              <button
                                type="button"
                                onClick={() => {
                                  const cleanPhone = profile.customer.telefono?.replace(/[^0-9]/g, "") || ""
                                  window.open(`https://wa.me/${cleanPhone}?text=${encodeURIComponent(customMsg)}`, "_blank")
                                }}
                                className="px-3 py-2 rounded-xl bg-emerald-50 dark:bg-emerald-950/60 hover:bg-emerald-100 text-emerald-700 dark:text-emerald-300 font-bold text-xs flex items-center gap-1.5 border border-emerald-200 dark:border-emerald-800 transition"
                              >
                                <ExternalLink className="w-3.5 h-3.5" />
                                <span>Abrir en WhatsApp</span>
                              </button>
                            )}
                          </div>

                          <button
                            type="button"
                            onClick={handleSendIntelliZapp}
                            disabled={sendingMsg || !customMsg.trim()}
                            className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white font-extrabold text-xs flex items-center gap-2 shadow-lg shadow-emerald-600/25 transition disabled:opacity-50"
                          >
                            {sendingMsg ? (
                              <>
                                <Loader2 className="w-4 h-4 animate-spin" />
                                <span>Enviando por WhatsApp Oficial...</span>
                              </>
                            ) : (
                              <>
                                <Send className="w-4 h-4" />
                                <span>Enviar por WhatsApp Oficial</span>
                              </>
                            )}
                          </button>
                        </div>
                      </div>

                      {sentSuccess && (
                        <div className="p-3 rounded-2xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-emerald-800 dark:text-emerald-300 text-xs font-bold flex items-center gap-2">
                          <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                          <span>¡Mensaje despachado con éxito al número registrado del cliente!</span>
                        </div>
                      )}
                    </div>

                    {/* COLUMNA DERECHA: SIMULADOR DE WHATSAPP EN VIVO (SMARTPHONE MOCKUP) */}
                    <div className="lg:col-span-5 flex flex-col items-center">
                      <span className="text-[10px] font-black text-gray-400 uppercase tracking-wider mb-2 flex items-center gap-1">
                        <Smartphone className="w-3.5 h-3.5 text-emerald-500" /> Simulador de Pantalla en Vivo
                      </span>

                      {/* MARCO DEL SMARTPHONE */}
                      <div className="w-full max-w-[320px] rounded-[36px] bg-slate-900 p-3 shadow-2xl border-4 border-slate-700/80 ring-1 ring-slate-800">
                        {/* PANTALLA INTERNA */}
                        <div className="rounded-[28px] overflow-hidden bg-[#EFEAE2] dark:bg-[#0b141a] flex flex-col h-[460px] text-gray-900 dark:text-gray-100 select-none shadow-inner">
                          {/* CABECERA VERDE WHATSAPP */}
                          <div className="bg-[#075E54] dark:bg-[#1f2c34] text-white p-3 flex items-center justify-between gap-2 shrink-0">
                            <div className="flex items-center gap-2 min-w-0">
                              <span className="text-white text-xs font-bold">←</span>
                              <div className="w-7 h-7 rounded-full bg-emerald-700 font-black text-white text-xs flex items-center justify-center shrink-0">
                                {(profile.customer.razon_social || "C")[0].toUpperCase()}
                              </div>
                              <div className="min-w-0">
                                <p className="font-extrabold text-xs truncate leading-tight">
                                  {profile.customer.razon_social}
                                </p>
                                <span className="text-[9px] text-emerald-200/90 leading-none flex items-center gap-1">
                                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-300 animate-pulse" />
                                  <span>en línea</span>
                                </span>
                              </div>
                            </div>
                            <div className="flex items-center gap-2 text-white/80 text-xs">
                              <span>📞</span>
                              <span>⋮</span>
                            </div>
                          </div>

                          {/* CUERPO DEL CHAT / BURBUJA */}
                          <div className="flex-1 p-3 overflow-y-auto space-y-2 flex flex-col justify-end">
                            {/* FECHA DEL DÍA */}
                            <div className="text-center my-1">
                              <span className="bg-white/80 dark:bg-slate-800/80 text-[9px] px-2 py-0.5 rounded-md font-bold text-gray-500 shadow-2xs">
                                Hoy
                              </span>
                            </div>

                            {/* BURBUJA DE MENSAJE SALIENTE (CON IMAGEN QR SI ESTÁ ACTIVA) */}
                            <div className="self-end max-w-[92%] bg-[#D9FDD3] dark:bg-[#005c4b] text-gray-900 dark:text-white p-2 rounded-2xl rounded-tr-xs shadow-xs text-[11px] leading-relaxed relative space-y-1.5">
                              {attachQr && qrDataUrl && (
                                <div className="bg-white rounded-xl p-2 flex flex-col items-center justify-center border border-emerald-200/60">
                                  <img src={qrDataUrl} alt="QR en vista previa" className="w-28 h-28 object-contain" />
                                  <span className="text-[9px] font-mono font-bold text-slate-500 mt-0.5">
                                    CI/RUC: {profile.customer.ruc || "S/D"}
                                  </span>
                                </div>
                              )}
                              <div className="px-0.5">{renderFormattedWhatsAppText(customMsg)}</div>
                              <div className="flex items-center justify-end gap-1 text-[8px] text-gray-500 dark:text-emerald-200/80 font-mono mt-1 text-right">
                                <span>12:00</span>
                                <span className="text-sky-500 font-bold">✓✓</span>
                              </div>
                            </div>
                          </div>

                          {/* BARRA INFERIOR DE CHAT */}
                          <div className="p-2 bg-[#F0F2F5] dark:bg-[#1f2c34] flex items-center gap-2 shrink-0 border-t border-black/5">
                            <span className="text-gray-400 text-xs">😊</span>
                            <div className="flex-1 bg-white dark:bg-[#2a3942] rounded-full px-3 py-1 text-[10px] text-gray-400">
                              Mensaje...
                            </div>
                            <div className="w-6 h-6 rounded-full bg-[#00A884] text-white flex items-center justify-center text-xs">
                              🎤
                            </div>
                          </div>
                        </div>
                      </div>
                      {qrDataUrl && (
                        <div className="mt-3 p-3 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 flex items-center gap-3 w-full max-w-[320px]">
                          <img src={qrDataUrl} alt="QR Cliente" className="w-16 h-16 rounded-lg bg-white p-1 border border-slate-200 shrink-0" />
                          <div className="min-w-0 flex-1 space-y-1">
                            <span className="text-[10px] font-black uppercase text-slate-600 dark:text-slate-300 block">QR Identificación en Caja</span>
                            <span className="text-[10px] font-mono text-slate-400 block truncate">CI/RUC: {profile.customer.ruc || "S/D"}</span>
                            <label className="flex items-center gap-1.5 text-[10px] font-bold text-slate-700 dark:text-slate-200 cursor-pointer">
                              <input
                                type="checkbox"
                                checked={attachQr}
                                onChange={e => setAttachQr(e.target.checked)}
                                className="rounded text-purple-600"
                              />
                              Adjuntar QR al enviar WhatsApp
                            </label>
                            <a
                              href={qrDataUrl}
                              download={`qr-${profile.customer.ruc || profile.customer.id}.png`}
                              className="inline-block text-[10px] font-bold text-purple-600 hover:underline"
                            >
                              Descargar PNG
                            </a>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="card p-12 text-center text-gray-400 text-xs bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-3xl">
              Seleccione un cliente para ver su expediente 360°.
            </div>
          )}
        </div>
      </div>

      {/* 🎁 MODAL HÍBRIDO: CREAR OFERTA 1-A-1 (CANASTA FRECUENTE O CATÁLOGO GENERAL) CON CURRENCYINPUT */}
      {showCreateOfferModal && profile && (
        <div
          className="fixed inset-0 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4 z-50 animate-in fade-in duration-200"
          onClick={() => !submittingOffer && setShowCreateOfferModal(false)}
        >
          <div
            className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl max-w-2xl w-full max-h-[90vh] flex flex-col overflow-hidden shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {/* CABECERA FIJA */}
            <div className="shrink-0 flex items-center justify-between border-b border-gray-100 dark:border-slate-800 px-6 py-4">
              <div className="flex items-center gap-2.5 min-w-0">
                <div className="p-2 rounded-xl bg-purple-500/10 text-purple-600 shrink-0">
                  <Gift className="w-5 h-5" />
                </div>
                <div className="min-w-0">
                  <h3 className="font-black text-sm text-gray-900 dark:text-white truncate">
                    Crear Oferta Dirigida "Te Extrañamos"
                  </h3>
                  <p className="text-[11px] text-gray-500 dark:text-gray-400 truncate">
                    Cliente: {profile.customer.razon_social} (DOC: {profile.customer.ruc || profile.customer.ci})
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowCreateOfferModal(false)}
                className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 text-lg font-black px-2 py-1 rounded-lg cursor-pointer shrink-0"
              >
                ✕
              </button>
            </div>

            {/* CUERPO CENTRAL SCROLLEABLE */}
            <div className="flex-1 overflow-y-auto px-6 py-4 space-y-4">

            {/* PESTAÑAS DE SELECCIÓN DE PRODUCTO: FRECUENTES VS CATÁLOGO */}
            <div className="space-y-3">
              <div className="flex items-center gap-2 border-b border-gray-100 dark:border-slate-800 pb-2">
                <button
                  type="button"
                  onClick={() => setOfferMode("frecuentes")}
                  className={`px-3 py-1.5 rounded-xl text-xs font-bold transition flex items-center gap-1.5 ${
                    offerMode === "frecuentes"
                      ? "bg-purple-600 text-white shadow-xs"
                      : "bg-gray-100 dark:bg-slate-800 text-gray-600 dark:text-gray-300"
                  }`}
                >
                  <ShoppingBag className="w-3.5 h-3.5" />
                  <span>Top Canasta Habitual ({profile.frequent_basket.length})</span>
                </button>
                <button
                  type="button"
                  onClick={() => setOfferMode("catalogo")}
                  className={`px-3 py-1.5 rounded-xl text-xs font-bold transition flex items-center gap-1.5 ${
                    offerMode === "catalogo"
                      ? "bg-purple-600 text-white shadow-xs"
                      : "bg-gray-100 dark:bg-slate-800 text-gray-600 dark:text-gray-300"
                  }`}
                >
                  <Search className="w-3.5 h-3.5" />
                  <span>Buscar en Catálogo General</span>
                </button>
              </div>

              {/* MODO A: CANASTA FRECUENTE */}
              {offerMode === "frecuentes" && (
                <div className="space-y-1.5 max-h-48 overflow-y-auto pr-1">
                  {profile.frequent_basket.length === 0 ? (
                    <p className="text-center text-xs text-gray-400 py-4">No hay canasta habitual registrada para este cliente.</p>
                  ) : (
                    profile.frequent_basket.map((p) => {
                      const isSelected = offerSelectedProducts.some(x => (x.product_id || x.id) === p.product_id)
                      return (
                        <button
                          key={p.product_id}
                          type="button"
                          onClick={() => handleSelectProductForOffer(p, true)}
                          className={`w-full text-left p-2.5 rounded-xl transition flex items-center justify-between text-xs border cursor-pointer ${
                            isSelected
                              ? "bg-purple-50 dark:bg-purple-950/50 border-purple-500 shadow-xs"
                              : "bg-gray-50 dark:bg-slate-800/40 border-gray-100 dark:border-slate-800 hover:border-gray-200"
                          }`}
                        >
                          <div className="min-w-0 flex-1 flex items-center gap-2">
                            <span className={`w-4 h-4 rounded flex items-center justify-center text-[10px] font-black shrink-0 ${isSelected ? "bg-purple-600 text-white" : "bg-gray-200 dark:bg-slate-700 text-gray-500"}`}>
                              {isSelected ? "✓" : "+"}
                            </span>
                            <div className="min-w-0">
                              <p className="font-bold text-gray-900 dark:text-white truncate">{p.producto}</p>
                              <span className="text-[10px] text-gray-400">Comprado {p.veces} veces · {p.unidades.toFixed(1)} u.</span>
                            </div>
                          </div>
                          <div className="text-right ml-2 shrink-0">
                            <span className="font-mono font-bold text-xs text-purple-600 dark:text-purple-400">
                              {formatPYG(p.total / Math.max(1, p.unidades))}
                            </span>
                            <span className="text-[9px] text-gray-400 block">precio habitual</span>
                          </div>
                        </button>
                      )
                    })
                  )}
                </div>
              )}

              {/* MODO B: BUSCADOR EN CATÁLOGO GENERAL */}
              {offerMode === "catalogo" && (
                <div className="space-y-2">
                  <div className="relative">
                    <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
                    <input
                      type="text"
                      value={catalogSearch}
                      onChange={e => setCatalogSearch(e.target.value)}
                      placeholder="Escriba código de barras o nombre del producto..."
                      className="input pl-9 text-xs w-full bg-gray-50 dark:bg-slate-800"
                    />
                    {searchingCatalog && (
                      <Loader2 className="w-3.5 h-3.5 animate-spin absolute right-3 top-1/2 -translate-y-1/2 text-purple-600" />
                    )}
                  </div>

                  {offerSelectedProducts.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pb-1">
                      {offerSelectedProducts.map((sp: any) => {
                        const spId = sp.product_id || sp.id
                        return (
                          <span
                            key={spId}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-purple-100 dark:bg-purple-950/60 text-purple-800 dark:text-purple-200 text-[10px] font-bold border border-purple-200 dark:border-purple-800"
                          >
                            <span className="truncate max-w-[160px]">{sp.nombre || sp.producto}</span>
                            <button
                              type="button"
                              onClick={() => handleSelectProductForOffer(sp, true)}
                              className="text-purple-600 hover:text-rose-600 font-black cursor-pointer"
                              title="Quitar"
                            >
                              ×
                            </button>
                          </span>
                        )
                      })}
                    </div>
                  )}

                  <div className="max-h-44 overflow-y-auto space-y-1.5 pr-1">
                    {catalogResults.map((prod: any) => {
                      const isSelected = offerSelectedProducts.some((x: any) => (x.product_id || x.id) === prod.id)
                      const prodCosto = Number(prod.ultimo_costo || prod.costo_promedio || 0)
                      const prodVenta = Number(prod.precio_venta || 0)
                      const hasRegularPromo = Number(prod.precio_regular || 0) > prodVenta
                      return (
                        <button
                          key={prod.id}
                          type="button"
                          onClick={() => handleSelectProductForOffer(prod, true)}
                          className={`w-full text-left p-2.5 rounded-xl text-xs flex items-center justify-between border transition cursor-pointer ${
                            isSelected
                              ? "bg-purple-50 dark:bg-purple-950/50 border-purple-500 shadow-xs"
                              : "bg-gray-50 dark:bg-slate-800/40 border-gray-100 dark:border-slate-800 hover:border-gray-200"
                          }`}
                        >
                          <div className="min-w-0 flex-1 flex items-center gap-2.5">
                            <span className={`w-4 h-4 rounded flex items-center justify-center text-[10px] font-black shrink-0 ${isSelected ? "bg-purple-600 text-white" : "bg-gray-200 dark:bg-slate-700 text-gray-500"}`}>
                              {isSelected ? "✓" : "+"}
                            </span>
                            <div className="min-w-0 flex-1">
                              <p className="font-bold text-gray-900 dark:text-white truncate">{prod.nombre}</p>
                              <div className="flex items-center gap-2 text-[10px] text-gray-400 font-mono">
                                <span>Cód: {prod.codigo_barra || "S/C"}</span>
                                {prodCosto > 0 && <span>· Costo: {formatPYG(prodCosto)}</span>}
                                {hasRegularPromo && (
                                  <span className="text-amber-600 dark:text-amber-400 font-bold">
                                    · En promo (Reg: {formatPYG(prod.precio_regular)})
                                  </span>
                                )}
                              </div>
                            </div>
                          </div>
                          <div className="text-right shrink-0 ml-2">
                            <span className="font-mono font-black text-xs text-purple-600 dark:text-purple-400 block whitespace-nowrap">
                              {formatPYG(prodVenta)}
                            </span>
                            <span className="text-[9px] text-gray-400 block">Precio venta</span>
                          </div>
                        </button>
                      )
                    })}
                  </div>
                </div>
              )}
            </div>

            {/* PISO DE SEGURIDAD & PREVIEW DE PRECIOS POR PRODUCTO */}
            {offerSelectedProduct && (() => {
              const normal = Number(offerSelectedProduct.precio_venta || offerSelectedProduct.precio_normal || (offerSelectedProduct.total ? offerSelectedProduct.total / Math.max(1, offerSelectedProduct.unidades) : offerPriceInput * 1.2))
              const costo = Number(offerSelectedProduct.ultimo_costo || offerSelectedProduct.costo_promedio || offerSelectedProduct.costo || 0)
              const safetyFloor = Math.round(Math.max(costo * 1.05, 500))
              const isBelowCost = costo > 0 && offerPriceInput < safetyFloor
              const ahorro = Math.max(0, normal - offerPriceInput)
              const ahorroPct = normal > 0 ? Math.round((ahorro / normal) * 100) : 0
              const estimatedMarginPct = offerPriceInput > 0 && costo > 0
                ? Math.round(((offerPriceInput - costo) / offerPriceInput) * 100)
                : 20
              const isPctMode = offerType === "descuento_porcentaje" || offerSelectedProducts.length > 1

              return (
                <div className="space-y-3 pt-2 border-t border-gray-100 dark:border-slate-800">
                  {/* RESUMEN DETALLADO DE PRODUCTOS SELECCIONADOS Y SUS PRECIOS */}
                  <div className="rounded-2xl border border-purple-200/70 dark:border-purple-800/50 bg-purple-50/40 dark:bg-purple-950/20 overflow-hidden">
                    <div className="px-3 py-2 bg-purple-100/60 dark:bg-purple-900/30 border-b border-purple-200/60 dark:border-purple-800/40 flex items-center justify-between text-[11px] font-black text-purple-900 dark:text-purple-200">
                      <span>Productos en la oferta ({offerSelectedProducts.length})</span>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-[10px] text-purple-700 dark:text-purple-300">
                          {isPctMode ? `Simulando -${offerDiscountPct}% (piso +5%)` : "Precio Fijo"}
                        </span>
                        <button
                          type="button"
                          onClick={() => handleSelectProductForOffer(null)}
                          className="text-[10px] font-bold text-rose-600 hover:underline cursor-pointer"
                        >
                          Limpiar
                        </button>
                      </div>
                    </div>
                    <div className="divide-y divide-purple-100 dark:divide-purple-900/40 max-h-44 overflow-y-auto">
                      {offerSelectedProducts.map((sp: any) => {
                        const spId = sp.product_id || sp.id
                        const spName = sp.nombre || sp.producto
                        const spNormal = Number(
                          sp.precio_venta ||
                          sp.precio_normal ||
                          (sp.total ? sp.total / Math.max(1, sp.unidades) : 0)
                        )
                        const spCosto = Number(sp.ultimo_costo || sp.costo_promedio || sp.costo || 0)
                        const spFloor = spCosto > 0 ? Math.round(Math.max(spCosto * 1.05, 500)) : 500
                        const rawTarget = isPctMode
                          ? Math.round(spNormal * (1 - offerDiscountPct / 100))
                          : Number(offerPriceInput || 0)
                        const spFinal = isPctMode && spCosto > 0 ? Math.max(rawTarget, spFloor) : rawTarget
                        const spOffPct = spNormal > 0 && spFinal < spNormal
                          ? Math.round(((spNormal - spFinal) / spNormal) * 100)
                          : 0
                        const spTooTight = spNormal > 0 && (spOffPct < 2 || spFinal >= spNormal)
                        const spClamped = isPctMode && spCosto > 0 && rawTarget < spFloor

                        return (
                          <div key={spId} className="px-3 py-2 flex items-center justify-between gap-2 text-xs bg-white/70 dark:bg-slate-900/60">
                            <div className="min-w-0 flex-1">
                              <p className="font-bold text-gray-900 dark:text-white truncate">{spName}</p>
                              <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10px] text-gray-500 dark:text-gray-400 font-mono">
                                <span>Normal: <strong className="text-gray-700 dark:text-gray-200">{formatPYG(spNormal)}</strong></span>
                                <span>· Costo: {spCosto > 0 ? formatPYG(spCosto) : "S/D"}</span>
                                {spCosto > 0 && <span>· Piso: {formatPYG(spFloor)}</span>}
                              </div>
                            </div>
                            <div className="flex items-center gap-2 shrink-0">
                              <div className="text-right">
                                <span className={`font-mono font-black text-xs block whitespace-nowrap ${
                                  spTooTight ? "text-rose-600 dark:text-rose-400" : "text-emerald-600 dark:text-emerald-400"
                                }`}>
                                  {formatPYG(spFinal)}
                                </span>
                                <span className={`text-[10px] font-black px-1.5 py-0.5 rounded inline-block whitespace-nowrap ${
                                  spTooTight
                                    ? "bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                                    : spClamped
                                    ? "bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300"
                                    : "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                                }`}>
                                  {spTooTight
                                    ? "Margen <2% (bloqueado)"
                                    : spClamped
                                    ? `-${spOffPct}% (tope piso)`
                                    : `-${spOffPct}% OFF`}
                                </span>
                              </div>
                              <button
                                type="button"
                                onClick={() => handleSelectProductForOffer(sp, true)}
                                className="text-gray-400 hover:text-rose-600 font-black px-1 cursor-pointer"
                                title="Quitar producto"
                              >
                                ×
                              </button>
                            </div>
                          </div>
                        )
                      })}
                    </div>
                  </div>

                  {offerSelectedProducts.length === 1 && (
                    <div className="grid grid-cols-3 gap-2 p-2.5 bg-gray-50 dark:bg-slate-800/60 rounded-2xl border border-gray-100 dark:border-slate-700 text-center">
                      <div>
                        <span className="text-[9px] font-bold text-gray-400 uppercase block">Costo Base</span>
                        <span className="font-mono font-bold text-xs text-gray-700 dark:text-gray-300">
                          {costo > 0 ? formatPYG(costo) : "S/D"}
                        </span>
                      </div>
                      <div>
                        <span className="text-[9px] font-bold text-gray-400 uppercase block">Precio Regular</span>
                        <span className="font-mono font-bold text-xs text-gray-700 dark:text-gray-300">
                          {formatPYG(normal)}
                        </span>
                      </div>
                      <div>
                        <span className="text-[9px] font-bold text-gray-400 uppercase block">Piso Seguridad (+5%)</span>
                        <span className="font-mono font-black text-xs text-amber-600 dark:text-amber-400">
                          {formatPYG(safetyFloor)}
                        </span>
                      </div>
                    </div>
                  )}

                  {promoCheckInfo?.has_active_promo && (() => {
                    const isPctMode = offerType === "descuento_porcentaje" || offerSelectedProducts.length > 1
                    const proposedPx = isPctMode ? Math.round(normal * (1 - offerDiscountPct / 100)) : offerPriceInput
                    const isEqualOrWorse = promoCheckInfo.promo_vigente_precio != null && proposedPx >= promoCheckInfo.promo_vigente_precio
                    return (
                      <div className={`p-3 rounded-xl border text-xs space-y-1.5 ${
                        isEqualOrWorse
                          ? "bg-rose-50 dark:bg-rose-950/40 border-rose-300 dark:border-rose-700 text-rose-900 dark:text-rose-200"
                          : "bg-amber-50 dark:bg-amber-950/40 border-amber-300 dark:border-amber-700 text-amber-900 dark:text-amber-200"
                      }`}>
                        <p className="font-extrabold">
                          {isEqualOrWorse
                            ? `⚠️ Promo vigente (${promoCheckInfo.promo_vigente_nombre}): ${formatPYG(promoCheckInfo.promo_vigente_precio)}. Tu precio (${formatPYG(proposedPx)}) queda igual o más caro.`
                            : `ℹ️ Este producto ya tiene promo vigente (${promoCheckInfo.promo_vigente_nombre}) a ${formatPYG(promoCheckInfo.promo_vigente_precio)}.`}
                        </p>
                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <span className="text-[11px] font-semibold">
                            {promoCheckInfo.margen_al_limite
                              ? `La promo vigente ya está al límite del piso seguro (${formatPYG(promoCheckInfo.safety_floor)}).`
                              : `Precio sugerido preservando margen (+5% mín.): ${formatPYG(promoCheckInfo.precio_sugerido)}`}
                          </span>
                          {offerSelectedProducts.length <= 1 && !promoCheckInfo.margen_al_limite && (
                            <button
                              type="button"
                              onClick={() => {
                                setOfferType("precio_fijo")
                                setOfferPriceInput(promoCheckInfo.precio_sugerido)
                              }}
                              className="px-2.5 py-1 rounded-lg bg-slate-900 dark:bg-amber-500 text-white dark:text-slate-950 text-[10px] font-black cursor-pointer shrink-0"
                            >
                              Usar sugerido ({formatPYG(promoCheckInfo.precio_sugerido)})
                            </button>
                          )}
                        </div>
                      </div>
                    )
                  })()}

                  {/* TIPO DE OFERTA & INPUT CANÓNICO (REGLA #10: CURRENCYINPUT) */}
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      disabled={offerSelectedProducts.length > 1}
                      onClick={() => setOfferType("precio_fijo")}
                      className={`py-2 px-3 rounded-xl text-xs font-bold border transition ${
                        offerType === "precio_fijo" && offerSelectedProducts.length <= 1
                          ? "bg-purple-600 text-white border-purple-600"
                          : "bg-gray-50 dark:bg-slate-800 text-gray-700 dark:text-gray-300 border-gray-200 dark:border-slate-700 disabled:opacity-40"
                      }`}
                    >
                      Precio Fijo (₲)
                    </button>
                    <button
                      type="button"
                      onClick={() => setOfferType("descuento_porcentaje")}
                      className={`py-2 px-3 rounded-xl text-xs font-bold border transition ${
                        offerType === "descuento_porcentaje" || offerSelectedProducts.length > 1
                          ? "bg-purple-600 text-white border-purple-600"
                          : "bg-gray-50 dark:bg-slate-800 text-gray-700 dark:text-gray-300 border-gray-200 dark:border-slate-700"
                      }`}
                    >
                      Descuento (%) {offerSelectedProducts.length > 1 ? `· ${offerSelectedProducts.length} prods` : ""}
                    </button>
                  </div>

                  {offerType === "descuento_porcentaje" || offerSelectedProducts.length > 1 ? (
                    <div className="space-y-2">
                      <label className="text-xs font-bold text-gray-700 dark:text-gray-300 block">
                        Porcentaje de Descuento (% OFF con blindaje anti-costo +5%):
                      </label>
                      <div className="flex items-center gap-2 flex-wrap">
                        {[10, 15, 20, 25, 30].map(pct => (
                          <button
                            key={pct}
                            type="button"
                            onClick={() => setOfferDiscountPct(pct)}
                            className={`px-3 py-1.5 rounded-xl text-xs font-black border transition cursor-pointer ${
                              offerDiscountPct === pct
                                ? "bg-purple-600 text-white border-purple-600"
                                : "bg-gray-50 dark:bg-slate-800 text-gray-700 dark:text-gray-300 border-gray-200 dark:border-slate-700"
                            }`}
                          >
                            {pct}%
                          </button>
                        ))}
                        <input
                          type="text"
                          inputMode="numeric"
                          value={offerDiscountPct === 0 ? "" : String(offerDiscountPct)}
                          onChange={e => {
                            const raw = e.target.value.replace(/\D/g, "")
                            setOfferDiscountPct(raw === "" ? 0 : Math.min(80, Number(raw)))
                          }}
                          onBlur={() => setOfferDiscountPct(p => Math.max(2, Math.min(80, p || 10)))}
                          className="input w-20 text-center text-sm font-mono font-black bg-white dark:bg-slate-900 border-gray-200 dark:border-slate-700"
                          placeholder="10"
                        />
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-1">
                      <div className="flex items-center justify-between text-xs">
                        <label className="font-bold text-gray-700 dark:text-gray-300">
                          Precio Especial para este Cliente (Gs.):
                        </label>
                        <div className="flex items-center gap-2">
                          {ahorro > 0 && (
                            <span className="text-[11px] font-black text-emerald-600 bg-emerald-50 dark:bg-emerald-950/60 px-2 py-0.5 rounded-md">
                              Ahorra {formatPYG(ahorro)} ({ahorroPct}% OFF)
                            </span>
                          )}
                          <span className={`font-mono font-black text-[11px] px-2 py-0.5 rounded-md ${
                            isBelowCost
                              ? "bg-red-100 text-red-700 dark:bg-red-950/60 dark:text-red-300"
                              : "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                          }`}>
                            Margen: ~{estimatedMarginPct}%
                          </span>
                        </div>
                      </div>

                      <CurrencyInput
                        value={offerPriceInput}
                        onChangeValue={(numVal) => setOfferPriceInput(numVal)}
                        currency="PYG"
                        prefix="Gs."
                        className={`input w-full text-base font-mono font-black bg-white dark:bg-slate-900 ${
                          isBelowCost ? "border-red-500 text-red-600 focus:ring-red-500" : "border-gray-200 dark:border-slate-700"
                        }`}
                      />
                    </div>
                  )}

                  {isBelowCost && (
                    <div className="p-2.5 rounded-xl bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-300 text-[11px] flex items-center gap-2">
                      <AlertTriangle className="w-4 h-4 shrink-0 text-red-600" />
                      <span>
                        <strong>¡Bloqueo Anti-Costo!</strong> No se permite vender por debajo del costo ({formatPYG(safetyFloor)}).
                      </span>
                    </div>
                  )}

                  {/* DÍAS DE VALIDEZ */}
                  <div className="space-y-1">
                    <label className="text-xs font-bold text-gray-700 dark:text-gray-300">
                      Vigencia de la Oferta en Caja:
                    </label>
                    <div className="grid grid-cols-4 gap-2">
                      {[3, 7, 15, 30].map(d => (
                        <button
                          key={d}
                          type="button"
                          onClick={() => setOfferValidityDays(d)}
                          className={`py-1.5 rounded-xl text-xs font-bold transition ${
                            offerValidityDays === d
                              ? "bg-purple-600 text-white shadow-xs"
                              : "bg-gray-100 dark:bg-slate-800 text-gray-700 dark:text-gray-300 hover:bg-gray-200"
                          }`}
                        >
                          {d} días
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              )
            })()}

            </div>
            {/* FIN CUERPO CENTRAL SCROLLEABLE */}

            {/* PIE FIJO CON BOTONES SIEMPRE VISIBLES */}
            <div className="shrink-0 flex items-center justify-between gap-3 px-6 py-3.5 border-t border-gray-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
              <span className="text-[11px] font-bold text-gray-500 dark:text-gray-400">
                {offerSelectedProducts.length === 0
                  ? "Seleccioná al menos 1 producto"
                  : `${offerSelectedProducts.length} producto${offerSelectedProducts.length > 1 ? "s" : ""} listo${offerSelectedProducts.length > 1 ? "s" : ""}`}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowCreateOfferModal(false)}
                  className="px-4 py-2 rounded-xl text-xs font-bold text-gray-600 dark:text-gray-300 hover:bg-gray-200/70 dark:hover:bg-slate-800 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  onClick={handleConfirmCreateOffer}
                  disabled={submittingOffer || offerSelectedProducts.length === 0 || (offerSelectedProducts.length === 1 && offerType === "precio_fijo" && offerPriceInput <= 0)}
                  className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-purple-600 via-indigo-600 to-emerald-600 hover:from-purple-500 hover:to-emerald-500 text-white text-xs font-black transition flex items-center gap-2 shadow-lg shadow-purple-500/20 disabled:opacity-50 cursor-pointer"
                >
                  {submittingOffer ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin" />
                      <span>Guardando y Preparando WhatsApp...</span>
                    </>
                  ) : (
                    <>
                      <Gift className="w-4 h-4" />
                      <span>Activar Oferta & Preparar WhatsApp</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* MODAL CANÓNICO DE ENVÍO MASIVO WHATSAPP */}
      {showBulkModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4 z-50" onClick={() => !bulkSending && setShowBulkModal(false)}>
          <div
            className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl max-w-2xl w-full max-h-[90vh] flex flex-col overflow-hidden shadow-xl"
            onClick={e => e.stopPropagation()}
          >
            <div className="shrink-0 px-6 py-4 border-b border-gray-200 dark:border-slate-800 flex items-center justify-between">
              <div>
                <h3 className="text-sm font-black text-gray-900 dark:text-white flex items-center gap-2">
                  <Send className="w-4 h-4 text-emerald-600" />
                  Envío Masivo WhatsApp ({bulkSelectedIds.length} clientes seleccionados)
                </h3>
                <p className="text-[11px] text-gray-500 mt-0.5">
                  Activa descuentos reales en Caja y WhatsApp y notifica por API Oficial Meta (+595 985 656668) en ES/PT.
                </p>
              </div>
              <button
                type="button"
                disabled={bulkSending}
                onClick={() => setShowBulkModal(false)}
                className="p-1.5 rounded-lg text-gray-400 hover:text-gray-700 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-6 space-y-4">
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  disabled={bulkSending}
                  onClick={() => setBulkUseMetaOfficial(true)}
                  className={`px-3 py-2.5 rounded-xl border text-left transition cursor-pointer ${
                    bulkUseMetaOfficial
                      ? "bg-emerald-50 dark:bg-emerald-950/50 border-emerald-500 text-emerald-900 dark:text-emerald-200"
                      : "bg-slate-50 dark:bg-slate-800/60 border-gray-200 dark:border-slate-700 text-slate-600 dark:text-slate-400"
                  }`}
                >
                  <div className="text-xs font-extrabold">WhatsApp API Oficial (Meta)</div>
                  <div className="text-[10px] opacity-80 mt-0.5">Envío instantáneo en lote · Sin QR · Sin baneo</div>
                </button>
                <button
                  type="button"
                  disabled={bulkSending}
                  onClick={() => setBulkUseMetaOfficial(false)}
                  className={`px-3 py-2.5 rounded-xl border text-left transition cursor-pointer ${
                    !bulkUseMetaOfficial
                      ? "bg-indigo-50 dark:bg-indigo-950/50 border-indigo-500 text-indigo-900 dark:text-indigo-200"
                      : "bg-slate-50 dark:bg-slate-800/60 border-gray-200 dark:border-slate-700 text-slate-600 dark:text-slate-400"
                  }`}
                >
                  <div className="text-xs font-extrabold">WhatsApp QR (Evolution)</div>
                  <div className="text-[10px] opacity-80 mt-0.5">Texto libre con pausas anti-baneo (35–65s)</div>
                </button>
              </div>

              {bulkUseMetaOfficial ? (
                <>
                  <div className="p-3.5 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800/70 space-y-3">
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div className="space-y-1.5">
                        <div className="text-xs font-extrabold text-emerald-900 dark:text-emerald-200">
                          1. Formato de Plantilla Oficial
                        </div>
                        <div className="grid grid-cols-2 gap-1.5">
                          <button
                            type="button"
                            disabled={bulkSending}
                            onClick={() => setBulkTemplateMode("vip")}
                            className={`px-2.5 py-2 rounded-lg border text-left text-[11px] transition cursor-pointer ${
                              bulkTemplateMode === "vip"
                                ? "bg-emerald-600 text-white border-emerald-600 font-bold"
                                : "bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-emerald-200 dark:border-slate-700"
                            }`}
                          >
                            <div>Te Extrañamos VIP</div>
                            <div className="text-[9.5px] opacity-85">Banner + Botón $0</div>
                          </button>
                          <button
                            type="button"
                            disabled={bulkSending}
                            onClick={() => setBulkTemplateMode("lto")}
                            className={`px-2.5 py-2 rounded-lg border text-left text-[11px] transition cursor-pointer ${
                              bulkTemplateMode === "lto"
                                ? "bg-amber-600 text-white border-amber-600 font-bold"
                                : "bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-emerald-200 dark:border-slate-700"
                            }`}
                          >
                            <div>Oferta Relámpago</div>
                            <div className="text-[9.5px] opacity-85">Reloj contador vivo</div>
                          </button>
                        </div>
                      </div>

                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-extrabold text-emerald-900 dark:text-emerald-200">
                            2. Validez de las Ofertas
                          </span>
                          <span className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300">
                            {bulkValidityDays} días
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-1">
                          {[3, 5, 7, 10, 15, 30].map(d => (
                            <button
                              key={d}
                              type="button"
                              disabled={bulkSending}
                              onClick={() => setBulkValidityDays(d)}
                              className={`px-2.5 py-1.5 rounded-lg text-[11px] font-bold transition cursor-pointer ${
                                bulkValidityDays === d
                                  ? "bg-emerald-600 text-white shadow-sm"
                                  : "bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-emerald-200 dark:border-slate-700 hover:bg-emerald-100 dark:hover:bg-slate-700"
                              }`}
                            >
                              {d}d
                            </button>
                          ))}
                        </div>
                      </div>
                    </div>

                    {/* ESTRATEGIA DE PRODUCTOS Y DESCUENTOS */}
                    <div className="pt-2.5 border-t border-emerald-200/70 dark:border-emerald-800/60 space-y-3">
                      <div className="text-xs font-extrabold text-emerald-950 dark:text-emerald-100">
                        3. ¿Qué productos y descuentos activar a los {bulkSelectedIds.length} clientes?
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                        <button
                          type="button"
                          disabled={bulkSending}
                          onClick={() => setBulkOfferStrategy("selected_products")}
                          className={`p-2.5 rounded-xl border text-left transition cursor-pointer ${
                            bulkOfferStrategy === "selected_products"
                              ? "bg-purple-600 text-white border-purple-600 shadow-xs"
                              : "bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-emerald-200 dark:border-slate-700"
                          }`}
                        >
                          <div className="text-xs font-black">🎯 Elegir Productos</div>
                          <div className="text-[10px] opacity-85 mt-0.5">Lista elegida con % o ₲ por producto</div>
                        </button>
                        <button
                          type="button"
                          disabled={bulkSending}
                          onClick={() => setBulkOfferStrategy("auto_basket")}
                          className={`p-2.5 rounded-xl border text-left transition cursor-pointer ${
                            bulkOfferStrategy === "auto_basket"
                              ? "bg-emerald-600 text-white border-emerald-600 shadow-xs"
                              : "bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-emerald-200 dark:border-slate-700"
                          }`}
                        >
                          <div className="text-xs font-black">🛒 Canasta Automática</div>
                          <div className="text-[10px] opacity-85 mt-0.5">Favoritos históricos de cada cliente</div>
                        </button>
                        <button
                          type="button"
                          disabled={bulkSending}
                          onClick={() => setBulkOfferStrategy("none")}
                          className={`p-2.5 rounded-xl border text-left transition cursor-pointer ${
                            bulkOfferStrategy === "none"
                              ? "bg-slate-800 text-white border-slate-800 shadow-xs"
                              : "bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-300 border-emerald-200 dark:border-slate-700"
                          }`}
                        >
                          <div className="text-xs font-black">📨 Solo Plantilla</div>
                          <div className="text-[10px] opacity-85 mt-0.5">Usar ofertas que ya tengan activas</div>
                        </button>
                      </div>

                      {/* MODO A: LISTA DE PRODUCTOS ELEGIDOS CON DESCUENTO POR CADA UNO */}
                      {bulkOfferStrategy === "selected_products" && (
                        <div className="p-3 rounded-xl bg-white dark:bg-slate-900 border border-purple-200 dark:border-purple-800/70 space-y-3">
                          <div className="relative">
                            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-purple-500" />
                            <input
                              type="text"
                              value={bulkCatalogSearch}
                              disabled={bulkSending}
                              onChange={e => setBulkCatalogSearch(e.target.value)}
                              placeholder="Buscar producto en catálogo por nombre o código de barras..."
                              className="input pl-9 pr-8 py-2 text-xs w-full bg-slate-50 dark:bg-slate-800 border-purple-200 dark:border-slate-700"
                            />
                            {searchingBulkCatalog ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin absolute right-3 top-1/2 -translate-y-1/2 text-purple-600" />
                            ) : bulkCatalogSearch ? (
                              <button
                                type="button"
                                onClick={() => setBulkCatalogSearch("")}
                                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-700 font-black text-sm cursor-pointer"
                              >
                                ×
                              </button>
                            ) : null}
                          </div>

                          {bulkCatalogResults.length > 0 && (
                            <div className="max-h-40 overflow-y-auto divide-y divide-gray-100 dark:divide-slate-800 border border-gray-200 dark:border-slate-700 rounded-xl bg-slate-50/70 dark:bg-slate-800/60">
                              {bulkCatalogResults.map((prod: any) => {
                                const pid = String(prod.id)
                                const already = bulkSelectedProducts.some(p => p.product_id === pid)
                                const pCosto = Math.max(Number(prod.ultimo_costo || 0), Number(prod.costo_promedio || 0))
                                const pVenta = Number(prod.precio_venta || 0)
                                return (
                                  <button
                                    key={pid}
                                    type="button"
                                    onClick={() => handleToggleBulkProduct(prod)}
                                    className="w-full text-left px-3 py-2 text-xs flex items-center justify-between gap-2 hover:bg-purple-50/70 dark:hover:bg-purple-950/40 transition cursor-pointer"
                                  >
                                    <div className="min-w-0 flex-1">
                                      <div className="font-bold text-gray-900 dark:text-white truncate">{prod.nombre}</div>
                                      <div className="text-[10px] font-mono text-gray-500">
                                        Cód: {prod.codigo_barra || "S/C"} {pCosto > 0 ? `· Costo: ${formatPYG(pCosto)}` : ""}
                                      </div>
                                    </div>
                                    <div className="flex items-center gap-2 shrink-0">
                                      <span className="font-mono font-black text-xs text-slate-800 dark:text-slate-200 whitespace-nowrap">
                                        {formatPYG(pVenta)}
                                      </span>
                                      <span className={`px-2 py-0.5 rounded-lg text-[10px] font-black ${
                                        already
                                          ? "bg-emerald-600 text-white"
                                          : "bg-purple-100 dark:bg-purple-900/60 text-purple-700 dark:text-purple-200"
                                      }`}>
                                        {already ? "✓ Agregado" : "+ Agregar"}
                                      </span>
                                    </div>
                                  </button>
                                )
                              })}
                            </div>
                          )}

                          {bulkSelectedProducts.length === 0 ? (
                            <div className="p-4 text-center rounded-xl border border-dashed border-purple-200 dark:border-slate-700 text-[11px] text-gray-400">
                              Buscá arriba 1 o más productos y definí el descuento o precio especial de cada uno.
                            </div>
                          ) : (
                            <div className="space-y-2">
                              <div className="flex items-center justify-between text-[11px] font-extrabold text-purple-900 dark:text-purple-200">
                                <span>Productos seleccionados ({bulkSelectedProducts.length})</span>
                                <button
                                  type="button"
                                  onClick={() => setBulkSelectedProducts([])}
                                  className="text-[10px] font-bold text-rose-600 hover:underline cursor-pointer"
                                >
                                  Vaciar lista
                                </button>
                              </div>

                              <div className="space-y-2 max-h-60 overflow-y-auto pr-0.5">
                                {bulkSelectedProducts.map((bp, idx) => {
                                  const safetyFloor = bp.costo > 0 ? Math.round(Math.max(bp.costo * 1.05, 500)) : Math.round(bp.precio_normal * 0.5)
                                  const rawPx = bp.tipo === "descuento_porcentaje"
                                    ? Math.round(bp.precio_normal * (1 - bp.valor / 100))
                                    : bp.valor
                                  const finalPx = bp.tipo === "descuento_porcentaje" && bp.costo > 0
                                    ? Math.max(rawPx, safetyFloor)
                                    : rawPx
                                  const clamped = bp.tipo === "descuento_porcentaje" && bp.costo > 0 && rawPx < safetyFloor
                                  const belowFloor = bp.tipo === "precio_fijo" && bp.costo > 0 && bp.valor < safetyFloor
                                  const noDiscount = finalPx >= bp.precio_normal || bp.valor <= 0
                                  const realPct = bp.precio_normal > 0 && finalPx < bp.precio_normal
                                    ? Math.round(((bp.precio_normal - finalPx) / bp.precio_normal) * 100)
                                    : 0
                                  const tooTight = bp.precio_normal > 0 && ((bp.precio_normal - Math.max(finalPx, safetyFloor)) / bp.precio_normal) * 100 < 2

                                  return (
                                    <div key={bp.product_id} className="p-2.5 rounded-xl border border-gray-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-800/70 space-y-2">
                                      <div className="flex items-start justify-between gap-2">
                                        <div className="min-w-0">
                                          <div className="text-xs font-extrabold text-gray-900 dark:text-white truncate">
                                            {idx + 1}. {bp.nombre}
                                          </div>
                                          <div className="text-[10px] font-mono text-gray-500 flex flex-wrap gap-x-2">
                                            <span>Normal: <b>{formatPYG(bp.precio_normal)}</b></span>
                                            {bp.costo > 0 && <span>· Costo: {formatPYG(bp.costo)}</span>}
                                            <span>· Piso (+5%): <b className="text-amber-600 dark:text-amber-400">{formatPYG(safetyFloor)}</b></span>
                                          </div>
                                        </div>
                                        <button
                                          type="button"
                                          onClick={() => setBulkSelectedProducts(prev => prev.filter(p => p.product_id !== bp.product_id))}
                                          className="text-gray-400 hover:text-rose-600 font-black text-sm px-1 cursor-pointer shrink-0"
                                          title="Quitar producto"
                                        >
                                          ×
                                        </button>
                                      </div>

                                      <div className="flex flex-wrap items-center justify-between gap-2">
                                        <div className="flex items-center gap-1.5 flex-wrap">
                                          <div className="inline-flex rounded-lg border border-gray-200 dark:border-slate-700 overflow-hidden bg-white dark:bg-slate-900 text-[10px] font-black">
                                            <button
                                              type="button"
                                              onClick={() =>
                                                setBulkSelectedProducts(prev =>
                                                  prev.map(p => (p.product_id === bp.product_id ? { ...p, tipo: "descuento_porcentaje", valor: 10 } : p))
                                                )
                                              }
                                              className={`px-2 py-1 cursor-pointer ${
                                                bp.tipo === "descuento_porcentaje" ? "bg-purple-600 text-white" : "text-gray-600 dark:text-gray-300"
                                              }`}
                                            >
                                              % OFF
                                            </button>
                                            <button
                                              type="button"
                                              onClick={() =>
                                                setBulkSelectedProducts(prev =>
                                                  prev.map(p =>
                                                    p.product_id === bp.product_id
                                                      ? { ...p, tipo: "precio_fijo", valor: Math.max(safetyFloor, Math.round(bp.precio_normal * 0.9)) }
                                                      : p
                                                  )
                                                )
                                              }
                                              className={`px-2 py-1 cursor-pointer ${
                                                bp.tipo === "precio_fijo" ? "bg-purple-600 text-white" : "text-gray-600 dark:text-gray-300"
                                              }`}
                                            >
                                              ₲ Fijo
                                            </button>
                                          </div>

                                          {bp.tipo === "descuento_porcentaje" ? (
                                            <div className="flex items-center gap-1">
                                              {[5, 10, 15, 20].map(pct => (
                                                <button
                                                  key={pct}
                                                  type="button"
                                                  onClick={() =>
                                                    setBulkSelectedProducts(prev =>
                                                      prev.map(p => (p.product_id === bp.product_id ? { ...p, valor: pct } : p))
                                                    )
                                                  }
                                                  className={`px-2 py-1 rounded-lg text-[10px] font-black border cursor-pointer ${
                                                    bp.valor === pct
                                                      ? "bg-purple-600 text-white border-purple-600"
                                                      : "bg-white dark:bg-slate-900 text-gray-700 dark:text-gray-300 border-gray-200 dark:border-slate-700"
                                                  }`}
                                                >
                                                  {pct}%
                                                </button>
                                              ))}
                                              <input
                                                type="text"
                                                inputMode="numeric"
                                                value={bp.valor === 0 ? "" : String(bp.valor)}
                                                onChange={e => {
                                                  const raw = e.target.value.replace(/\D/g, "")
                                                  const num = raw === "" ? 0 : Math.min(80, Number(raw))
                                                  setBulkSelectedProducts(prev =>
                                                    prev.map(p => (p.product_id === bp.product_id ? { ...p, valor: num } : p))
                                                  )
                                                }}
                                                className="input w-12 py-1 px-1.5 text-center text-[11px] font-mono font-black bg-white dark:bg-slate-900 border-gray-200 dark:border-slate-700"
                                              />
                                              <span className="text-[10px] font-bold text-gray-500">%</span>
                                            </div>
                                          ) : (
                                            <div className="w-36">
                                              <CurrencyInput
                                                value={bp.valor}
                                                onChangeValue={(numVal) =>
                                                  setBulkSelectedProducts(prev =>
                                                    prev.map(p => (p.product_id === bp.product_id ? { ...p, valor: numVal } : p))
                                                  )
                                                }
                                                currency="PYG"
                                                prefix="₲"
                                                className={`input py-1 px-2 w-full text-xs font-mono font-black bg-white dark:bg-slate-900 ${
                                                  belowFloor || noDiscount ? "border-rose-500 text-rose-600" : "border-gray-200 dark:border-slate-700"
                                                }`}
                                              />
                                            </div>
                                          )}
                                        </div>

                                        <div className="text-right shrink-0">
                                          <span className={`font-mono font-black text-xs block whitespace-nowrap ${
                                            belowFloor || noDiscount || tooTight ? "text-rose-600" : "text-emerald-600 dark:text-emerald-400"
                                          }`}>
                                            {formatPYG(finalPx)}
                                          </span>
                                          <span className={`text-[9.5px] font-black px-1.5 py-0.5 rounded inline-block whitespace-nowrap ${
                                            belowFloor
                                              ? "bg-rose-100 text-rose-700"
                                              : tooTight || noDiscount
                                              ? "bg-rose-100 text-rose-700"
                                              : clamped
                                              ? "bg-amber-100 text-amber-800"
                                              : "bg-emerald-100 text-emerald-800"
                                          }`}>
                                            {belowFloor
                                              ? "Bajo piso +5%"
                                              : tooTight
                                              ? "Margen <2%"
                                              : noDiscount
                                              ? "Sin descuento"
                                              : clamped
                                              ? `-${realPct}% (tope piso)`
                                              : `-${realPct}% OFF`}
                                          </span>
                                        </div>
                                      </div>
                                    </div>
                                  )
                                })}
                              </div>
                            </div>
                          )}
                        </div>
                      )}

                      {/* MODO B: CANASTA HABITUAL AUTOMÁTICA */}
                      {bulkOfferStrategy === "auto_basket" && (
                        <div className="grid grid-cols-2 gap-3 p-3 rounded-xl bg-white dark:bg-slate-900 border border-emerald-200 dark:border-slate-700">
                          <div>
                            <div className="text-[10px] font-bold text-emerald-800 dark:text-emerald-300 mb-1">Productos favoritos / cliente</div>
                            <div className="flex gap-1">
                              {[1, 2, 3].map(n => (
                                <button
                                  key={n}
                                  type="button"
                                  disabled={bulkSending}
                                  onClick={() => setBulkAutoProductsCount(n)}
                                  className={`flex-1 py-1.5 rounded-lg text-xs font-bold cursor-pointer ${
                                    bulkAutoProductsCount === n
                                      ? "bg-emerald-600 text-white"
                                      : "bg-slate-50 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-emerald-200 dark:border-slate-700"
                                  }`}
                                >
                                  {n}
                                </button>
                              ))}
                            </div>
                          </div>
                          <div>
                            <div className="text-[10px] font-bold text-emerald-800 dark:text-emerald-300 mb-1">Descuento (respeta piso +5%)</div>
                            <div className="flex gap-1">
                              {[5, 8, 10, 12, 15].map(p => (
                                <button
                                  key={p}
                                  type="button"
                                  disabled={bulkSending}
                                  onClick={() => setBulkAutoDiscountPct(p)}
                                  className={`flex-1 py-1.5 rounded-lg text-[11px] font-bold cursor-pointer ${
                                    bulkAutoDiscountPct === p
                                      ? "bg-emerald-600 text-white"
                                      : "bg-slate-50 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-emerald-200 dark:border-slate-700"
                                  }`}
                                >
                                  {p}%
                                </button>
                              ))}
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>

                  {bulkTemplateMode === "lto" && (
                    <input
                      type="text"
                      value={bulkMetaSummary}
                      onChange={e => setBulkMetaSummary(e.target.value)}
                      disabled={bulkSending}
                      className="input w-full text-xs bg-gray-50 dark:bg-slate-800 p-3 rounded-xl border border-gray-200 dark:border-slate-700"
                      placeholder="Resumen corto opcional para Oferta Relámpago (si lo dejás vacío, se genera automático)..."
                    />
                  )}
                </>
              ) : (
                <textarea
                  rows={6}
                  value={bulkMsg}
                  onChange={e => setBulkMsg(e.target.value)}
                  disabled={bulkSending}
                  className="input w-full text-xs leading-relaxed bg-gray-50 dark:bg-slate-800 p-3.5 rounded-xl border border-gray-200 dark:border-slate-700"
                  placeholder="Escribí el mensaje de atracción o invitación..."
                />
              )}

              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                {bulkUseMetaOfficial
                  ? "Usa la plantilla oficial aprobada de Extra Supermercado (+595 985 656668) en Español o Portugués según el cliente. Al tocar [Ver mis precios], el cliente recibe sus productos con precios especiales a US$ 0."
                  : <>Protección anti-baneo activa: verifica WhatsApp activo antes de enviar, soporta variación <code className="px-1 py-0.5 rounded bg-slate-100 dark:bg-slate-800">{"{Hola|Buenas}"}</code> y aplica pausas aleatorias (35–65s, descanso cada 10 mensajes).</>}
              </p>

              {bulkProgress && (
                <div className="p-3 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 space-y-1.5 text-xs font-bold text-emerald-800 dark:text-emerald-200">
                  <div className="flex items-center justify-between">
                    <span>
                      Progreso: {bulkProgress.sent + bulkProgress.failed} / {bulkProgress.total} ({bulkProgress.sent} enviados, {bulkProgress.failed} errores)
                    </span>
                    <span className="font-mono">
                      {Math.min(100, Math.round(((bulkProgress.sent + bulkProgress.failed) / Math.max(1, bulkProgress.total)) * 100))}%
                    </span>
                  </div>
                  <div className="w-full h-2 rounded-full bg-emerald-200/70 dark:bg-emerald-900 overflow-hidden">
                    <div
                      className="h-full bg-emerald-600 transition-all duration-300"
                      style={{
                        width: `${Math.min(100, Math.round(((bulkProgress.sent + bulkProgress.failed) / Math.max(1, bulkProgress.total)) * 100))}%`,
                      }}
                    />
                  </div>
                </div>
              )}
            </div>

            <div className="shrink-0 px-6 py-3.5 border-t border-gray-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex items-center justify-end gap-2">
              <button
                type="button"
                disabled={bulkSending}
                onClick={() => setShowBulkModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold bg-slate-200 hover:bg-slate-300 text-slate-700 dark:bg-slate-800 dark:text-slate-200 cursor-pointer"
              >
                Cerrar
              </button>
              <button
                type="button"
                disabled={bulkSending || (!bulkUseMetaOfficial && !bulkMsg.trim())}
                onClick={handleSendBulkWhatsApp}
                className="px-5 py-2 rounded-xl text-xs font-extrabold bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white flex items-center gap-1.5 cursor-pointer"
              >
                {bulkSending ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                {bulkSending ? "Enviando..." : bulkUseMetaOfficial ? "Enviar Lote por API Oficial" : "Enviar Campaña Masiva"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL CANÓNICO DE TRACKING DE CLICS Y CONVERSIÓN META OFICIAL */}
      {showMetaTrackingModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4 z-50" onClick={() => setShowMetaTrackingModal(false)}>
          <div
            className="w-full max-w-6xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800"
            onClick={e => e.stopPropagation()}
          >
            <div className="shrink-0 px-6 py-4 border-b border-gray-200 dark:border-slate-800 flex items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-black text-gray-900 dark:text-white flex items-center gap-2">
                  <Send className="w-4 h-4 text-emerald-600" />
                  Tracking de Envíos, Clics en Botones y Canje en Caja (Meta API Oficial)
                </h3>
                <p className="text-[11px] text-gray-500 mt-0.5">
                  Registro real en horario Paraguay (America/Asuncion) de cada plantilla enviada, botón tocado y conversión en caja.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowMetaTrackingModal(false)}
                className="p-1.5 rounded-lg text-gray-400 hover:text-gray-700 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-6 space-y-5">
              {/* Filtros de rango y estado */}
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-1.5">
                  {[7, 30, 90].map(d => (
                    <button
                      key={d}
                      type="button"
                      onClick={() => {
                        setMetaTrackingDays(d)
                        loadMetaTracking(d)
                      }}
                      className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer ${
                        metaTrackingDays === d
                          ? "bg-emerald-600 text-white"
                          : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300"
                      }`}
                    >
                      Últimos {d} días
                    </button>
                  ))}
                </div>
                <div className="flex items-center gap-1.5">
                  {(
                    [
                      ["todos", "Todos"],
                      ["con_clic", "Con clic en botón"],
                      ["sin_clic", "Sin clic todavía"],
                      ["canjeados", "Canjeados en caja"],
                    ] as const
                  ).map(([val, lbl]) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setMetaTrackingFilter(val)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer ${
                        metaTrackingFilter === val
                          ? "bg-indigo-600 text-white"
                          : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300"
                      }`}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              </div>

              {loadingMetaTracking ? (
                <div className="py-12 flex items-center justify-center gap-2 text-xs font-bold text-slate-500">
                  <Loader2 className="w-4 h-4 animate-spin text-emerald-600" />
                  Cargando registro de envíos y clics...
                </div>
              ) : metaTrackingData ? (
                <>
                  {/* KPIs */}
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                    <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700">
                      <div className="text-[11px] font-bold text-slate-500">Enviados (Meta)</div>
                      <div className="text-2xl font-black text-slate-900 dark:text-white mt-0.5">
                        {Number(metaTrackingData.kpis.total_sent || 0).toLocaleString("es-PY")}
                      </div>
                      <div className="text-[10px] text-slate-500 mt-0.5">
                        {Number(metaTrackingData.kpis.delivered || 0).toLocaleString("es-PY")} entregados · {Number(metaTrackingData.kpis.read || 0).toLocaleString("es-PY")} leídos
                        {Number(metaTrackingData.kpis.failed || 0) > 0 && (
                          <span className="text-rose-500 font-bold"> · {Number(metaTrackingData.kpis.failed).toLocaleString("es-PY")} fallidos</span>
                        )}
                      </div>
                    </div>
                    <div className="p-3.5 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800">
                      <div className="text-[11px] font-bold text-emerald-700 dark:text-emerald-300">Clics en Botones</div>
                      <div className="text-2xl font-black text-emerald-700 dark:text-emerald-200 mt-0.5">
                        {Number(metaTrackingData.kpis.clicked || 0).toLocaleString("es-PY")} <span className="text-sm font-bold">({metaTrackingData.kpis.click_rate_pct}%)</span>
                      </div>
                      <div className="text-[10px] text-emerald-700/80 dark:text-emerald-300/80 mt-0.5">Sobre entregados · Ventana 24h a $0</div>
                    </div>
                    <div className="p-3.5 rounded-xl bg-indigo-50 dark:bg-indigo-950/40 border border-indigo-200 dark:border-indigo-800">
                      <div className="text-[11px] font-bold text-indigo-700 dark:text-indigo-300">Canjearon en Caja</div>
                      <div className="text-2xl font-black text-indigo-700 dark:text-indigo-200 mt-0.5">
                        {Number(metaTrackingData.kpis.redeemed_customers || 0).toLocaleString("es-PY")} <span className="text-sm font-bold">({metaTrackingData.kpis.conversion_rate_pct}%)</span>
                      </div>
                      <div className="text-[10px] text-indigo-700/80 dark:text-indigo-300/80 mt-0.5">Ofertas usadas en POS</div>
                    </div>
                    <div className="p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800">
                      <div className="text-[11px] font-bold text-amber-700 dark:text-amber-300">Top Botones Tocados</div>
                      <div className="mt-1 flex flex-wrap gap-1">
                        {Object.entries(metaTrackingData.kpis.clicks_by_button || {}).length > 0 ? (
                          Object.entries(metaTrackingData.kpis.clicks_by_button).slice(0, 5).map(([btn, cnt]: any) => (
                            <span key={btn} className="px-2 py-0.5 rounded-md bg-white dark:bg-slate-900 border border-amber-200 dark:border-amber-800 text-[10px] font-bold text-amber-900 dark:text-amber-200 max-w-full truncate">
                              {btn}: {Number(cnt).toLocaleString("es-PY")}
                            </span>
                          ))
                        ) : (
                          <span className="text-[10px] text-amber-700/70">Sin clics registrados aún</span>
                        )}
                      </div>
                    </div>
                  </div>
                  {metaTrackingData.kpis.total_sent > (metaTrackingData.items || []).length && (
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">
                      KPIs calculados sobre el <strong>100% ({Number(metaTrackingData.kpis.total_sent).toLocaleString("es-PY")} envíos)</strong>. La tabla muestra los últimos {(metaTrackingData.items || []).length} registros.
                    </div>
                  )}

                  {/* Tabla de envíos y clics */}
                  <div className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-x-auto">
                    <table className="w-full text-xs">
                      <thead className="bg-slate-50 dark:bg-slate-800/80 text-slate-600 dark:text-slate-300 text-[11px] uppercase">
                        <tr>
                          <th className="px-3 py-2.5 text-left">Enviado (PY)</th>
                          <th className="px-3 py-2.5 text-left">Cliente</th>
                          <th className="px-3 py-2.5 text-left">Plantilla</th>
                          <th className="px-3 py-2.5 text-center">Estado Meta</th>
                          <th className="px-3 py-2.5 text-left">Botón Tocado</th>
                          <th className="px-3 py-2.5 text-center">Canje en Caja</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                        {(metaTrackingData.items || [])
                          .filter((it: any) => {
                            if (metaTrackingFilter === "con_clic") return it.clicked
                            if (metaTrackingFilter === "sin_clic") return !it.clicked
                            if (metaTrackingFilter === "canjeados") return it.redeemed_offers > 0
                            return true
                          })
                          .map((it: any) => (
                            <tr key={it.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                              <td className="px-3 py-2.5 whitespace-nowrap font-mono text-[11px] text-slate-600 dark:text-slate-400">
                                {it.sent_at_py}
                              </td>
                              <td className="px-3 py-2.5">
                                <div className="font-bold text-slate-900 dark:text-white flex items-center gap-1.5">
                                  <span>{it.customer_name}</span>
                                  {it.extra_club && (
                                    <span className="px-1.5 py-0.5 rounded bg-orange-100 text-orange-800 dark:bg-orange-950 dark:text-orange-300 text-[9px] font-black">
                                      EXTRA CLUB
                                    </span>
                                  )}
                                </div>
                                <div className="text-[10px] text-slate-500 font-mono">{it.phone}</div>
                              </td>
                              <td className="px-3 py-2.5 font-mono text-[11px] text-indigo-700 dark:text-indigo-300">
                                {it.template}
                              </td>
                              <td className="px-3 py-2.5 text-center">
                                <span
                                  className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                    it.status === "read"
                                      ? "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300"
                                      : it.status === "delivered"
                                        ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                                        : it.status === "failed"
                                          ? "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300"
                                          : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                                  }`}
                                >
                                  {it.status === "read" ? "Leído" : it.status === "delivered" ? "Entregado" : it.status === "failed" ? "Fallido" : "Enviado"}
                                </span>
                              </td>
                              <td className="px-3 py-2.5">
                                {it.clicked ? (
                                  <div className="flex items-center gap-1.5">
                                    <span className="px-2 py-0.5 rounded-lg bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200 font-bold text-[11px]">
                                      {it.clicked_button}
                                    </span>
                                    <span className="text-[10px] text-slate-500 font-mono">{it.clicked_at_py}</span>
                                  </div>
                                ) : (
                                  <span className="text-[11px] text-slate-400 italic">Sin clic todavía</span>
                                )}
                              </td>
                              <td className="px-3 py-2.5 text-center whitespace-nowrap">
                                <div className="flex flex-col items-center gap-1">
                                  {it.redeemed_offers > 0 ? (
                                    <span className="px-2 py-0.5 rounded-full bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200 font-bold text-[10px]">
                                      Canjeado ({it.redeemed_offers})
                                    </span>
                                  ) : it.active_offers > 0 ? (
                                    <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200 font-bold text-[10px]">
                                      {it.active_offers} activa(s)
                                    </span>
                                  ) : (
                                    <span className="text-[10px] text-slate-400">—</span>
                                  )}
                                  {it.confirmed_cart_numero && (
                                    <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200 font-bold text-[9px]">
                                      Pedido {it.confirmed_cart_numero}
                                    </span>
                                  )}
                                  {it.pending_cart_numero && (
                                    <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200 font-bold text-[9px]">
                                      Carrito pendiente {it.pending_cart_numero}
                                    </span>
                                  )}
                                </div>
                              </td>
                            </tr>
                          ))}
                      </tbody>
                    </table>
                    {(metaTrackingData.items || []).length === 0 && (
                      <div className="p-8 text-center text-xs text-slate-500">
                        Todavía no hay envíos por plantilla Meta registrados en los últimos {metaTrackingDays} días.
                      </div>
                    )}
                  </div>
                </>
              ) : null}
            </div>

            <div className="shrink-0 px-6 py-3.5 border-t border-gray-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex items-center justify-between gap-2 flex-wrap">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => loadMetaTracking(metaTrackingDays)}
                  className="px-4 py-2 rounded-xl text-xs font-bold bg-emerald-600 hover:bg-emerald-700 text-white cursor-pointer"
                >
                  Actualizar datos
                </button>
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      const r = await api.whatsapp.remindAbandonedCarts(35)
                      if (r.reminded_count > 0) {
                        toast.success("Recordatorios enviados a $0", `Se recordaron ${r.reminded_count} carrito(s) pendiente(s) dentro de las 24h.`)
                      } else {
                        toast.info("Sin carritos pendientes", "No hay carritos de WhatsApp sin confirmar mayores a 35 min.")
                      }
                    } catch (err: any) {
                      toast.error("Error enviando recordatorios", err?.message || "No se pudo ejecutar.")
                    }
                  }}
                  className="px-3.5 py-2 rounded-xl text-xs font-bold bg-amber-500 hover:bg-amber-400 text-slate-950 cursor-pointer"
                  title="Envía recordatorio gratuito ($0) a carritos de catálogo WhatsApp sin confirmar pago/entrega"
                >
                  Recordar Carritos Pendientes ($0)
                </button>
              </div>
              <button
                type="button"
                onClick={() => setShowMetaTrackingModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold bg-slate-200 hover:bg-slate-300 text-slate-700 dark:bg-slate-800 dark:text-slate-200 cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL AUDITORÍA DE OFERTAS 1-A-1 */}
      {showAuditModal && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4 z-50" onClick={() => setShowAuditModal(false)}>
          <div
            className="w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800"
            onClick={e => e.stopPropagation()}
          >
            <div className="shrink-0 px-6 py-4 border-b border-gray-200 dark:border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-amber-100 dark:bg-amber-950 text-amber-700 dark:text-amber-300">
                  <Receipt className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-black text-gray-900 dark:text-white">
                    Auditoría de Ofertas Personalizadas (Uso Único)
                  </h3>
                  <p className="text-xs text-gray-500">
                    Trazabilidad de promociones 1-a-1 creadas, vigencia, canjes en caja y ticket de venta
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowAuditModal(false)}
                className="p-1.5 rounded-lg text-gray-400 hover:text-gray-600 hover:bg-gray-100 dark:hover:bg-slate-800 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-6 space-y-4">
              {auditData?.summary && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700">
                    <span className="text-[10px] font-bold uppercase text-slate-400">Total Creadas</span>
                    <p className="text-xl font-black font-mono text-slate-900 dark:text-white">{auditData.summary.total}</p>
                  </div>
                  <div className="p-3 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800">
                    <span className="text-[10px] font-bold uppercase text-emerald-700 dark:text-emerald-300">Vigentes (Sin Usar)</span>
                    <p className="text-xl font-black font-mono text-emerald-700 dark:text-emerald-300">{auditData.summary.vigentes}</p>
                  </div>
                  <div className="p-3 rounded-xl bg-indigo-50 dark:bg-indigo-950/40 border border-indigo-200 dark:border-indigo-800">
                    <span className="text-[10px] font-bold uppercase text-indigo-700 dark:text-indigo-300">Canjeadas en Caja</span>
                    <p className="text-xl font-black font-mono text-indigo-700 dark:text-indigo-300">{auditData.summary.canjeadas}</p>
                  </div>
                  <div className="p-3 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800">
                    <span className="text-[10px] font-bold uppercase text-rose-700 dark:text-rose-300">Vencidas</span>
                    <p className="text-xl font-black font-mono text-rose-700 dark:text-rose-300">{auditData.summary.vencidas}</p>
                  </div>
                </div>
              )}

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-center gap-1.5 flex-wrap">
                  {[
                    { id: "todas", label: "Todas" },
                    { id: "vigente", label: "Vigentes" },
                    { id: "canjeada", label: "Canjeadas" },
                    { id: "vencida", label: "Vencidas" },
                  ].map(f => (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => {
                        setAuditFilter(f.id as any)
                        loadOffersAudit(f.id, auditSearch)
                      }}
                      className={`px-3 py-1.5 rounded-full text-xs font-extrabold border transition cursor-pointer ${
                        auditFilter === f.id
                          ? "bg-slate-900 dark:bg-amber-500 text-white dark:text-slate-950 border-slate-900 dark:border-amber-500"
                          : "bg-gray-50 dark:bg-slate-800 text-gray-600 dark:text-gray-300 border-gray-200 dark:border-slate-700"
                      }`}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>

                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={auditSearch}
                    onChange={e => setAuditSearch(e.target.value)}
                    onKeyDown={e => e.key === "Enter" && loadOffersAudit(auditFilter, auditSearch)}
                    placeholder="Buscar cliente, cédula o producto..."
                    className="input text-xs py-1.5 px-3 w-64 bg-white dark:bg-slate-800 border-gray-200 dark:border-slate-700"
                  />
                  <button
                    type="button"
                    onClick={() => loadOffersAudit(auditFilter, auditSearch)}
                    className="px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold cursor-pointer"
                  >
                    Buscar
                  </button>
                </div>
              </div>

              {loadingAudit ? (
                <div className="py-12 text-center text-xs text-gray-400 flex flex-col items-center gap-2">
                  <Loader2 className="w-6 h-6 animate-spin text-amber-500" />
                  <span>Consultando auditoría de ofertas...</span>
                </div>
              ) : !auditData?.items?.length ? (
                <div className="py-12 text-center text-xs text-gray-400">
                  No se encontraron ofertas con ese filtro.
                </div>
              ) : (
                <div className="overflow-x-auto border border-gray-200 dark:border-slate-800 rounded-xl">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 dark:bg-slate-800/80 text-[10px] uppercase text-slate-500 font-black">
                      <tr>
                        <th className="px-3 py-2.5">Cliente</th>
                        <th className="px-3 py-2.5">Producto & Precio Promo</th>
                        <th className="px-3 py-2.5">Vigencia</th>
                        <th className="px-3 py-2.5">Estado</th>
                        <th className="px-3 py-2.5">Uso / Canje en Caja</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100 dark:divide-slate-800">
                      {auditData.items.map((it) => (
                        <tr key={it.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                          <td className="px-3 py-2.5 align-top">
                            <p className="font-bold text-slate-900 dark:text-white">{it.cliente_nombre}</p>
                            <p className="text-[10px] font-mono text-slate-400">{it.cliente_doc}</p>
                          </td>
                          <td className="px-3 py-2.5 align-top">
                            <p className="font-bold text-slate-800 dark:text-slate-200">{it.producto_nombre}</p>
                            <p className="text-[11px] font-mono">
                              <span className="font-black text-emerald-600 dark:text-emerald-400 whitespace-nowrap">{formatPYG(it.precio_oferta)}</span>
                              {it.precio_normal > 0 && (
                                <span className="text-slate-400 line-through ml-1.5 whitespace-nowrap">{formatPYG(it.precio_normal)}</span>
                              )}
                              {it.tipo === "descuento_porcentaje" && (
                                <span className="ml-1.5 px-1.5 py-0.5 rounded bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300 text-[9px] font-black">
                                  -{it.valor}%
                                </span>
                              )}
                            </p>
                          </td>
                          <td className="px-3 py-2.5 align-top text-[11px] text-slate-500">
                            <p>Creada: {it.creada_el ? formatDate(it.creada_el) : "—"}</p>
                            <p>Vence: {it.valido_hasta ? formatDate(it.valido_hasta) : "Sin límite"}</p>
                          </td>
                          <td className="px-3 py-2.5 align-top">
                            <span
                              className={`px-2 py-0.5 rounded-full text-[10px] font-black uppercase ${
                                it.estado === "canjeada"
                                  ? "bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300"
                                  : it.estado === "vigente"
                                    ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                                    : "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300"
                              }`}
                            >
                              {it.estado === "canjeada" ? "Canjeada (Usada)" : it.estado === "vigente" ? "Vigente" : "Vencida"}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 align-top text-[11px]">
                            {it.usado ? (
                              it.canje ? (
                                <div className="space-y-0.5">
                                  <p className="font-bold text-indigo-700 dark:text-indigo-300">
                                    Ticket #{it.canje.ticket_numero}
                                  </p>
                                  <p className="text-slate-500">
                                    {it.canje.cantidad} unid. · Cobrado:{" "}
                                    <span className="font-mono font-bold whitespace-nowrap">{formatPYG(it.canje.precio_cobrado || 0)}</span>
                                  </p>
                                  <p className="text-[10px] text-slate-400">
                                    {it.usado_at ? formatDate(it.usado_at) : ""}
                                  </p>
                                </div>
                              ) : (
                                <span className="text-slate-500">
                                  Canjeada el {it.usado_at ? formatDate(it.usado_at) : "—"}
                                </span>
                              )
                            ) : (
                              <span className="text-slate-400">Pendiente de uso único</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            <div className="shrink-0 px-6 py-3.5 border-t border-gray-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex items-center justify-end">
              <button
                type="button"
                onClick={() => setShowAuditModal(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold bg-slate-200 hover:bg-slate-300 text-slate-700 dark:bg-slate-800 dark:text-slate-200 cursor-pointer"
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
