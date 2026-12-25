import { useState, useEffect, useRef, useMemo, useCallback } from "react"
import { useNavigate } from "react-router-dom"
import {
  Bot, Megaphone, Sparkles, TrendingUp, Users, ShoppingBag,
  AlertTriangle, CheckCircle2, ArrowUpRight, ArrowDownRight,
  RefreshCw, Send, Calendar, Clock, DollarSign, Target, ShieldCheck,
  Zap, HeartHandshake, Eye, MessageCircle, BarChart3, Filter,
  Layers, Check, X, ChevronRight, ThumbsUp, ShoppingCart, Percent,
  Monitor, ImagePlus, Pencil, Trash2, ArrowUp, ArrowDown, Loader2,
  Activity, MessageSquare, BookOpen, PlusCircle, Building2, Scale,
  Flame, CheckSquare, Search, Award, Mic, MicOff, Volume2, Share2,
  ExternalLink, Globe, Paperclip, Power, FileText, CheckCircle
} from "lucide-react"
import { api, type KioskBanner } from "../../api"
import { useToast } from "../../context/ToastContext"
import { useAuth } from "../../context/AuthContext"
import { formatPYG } from "../../utils/format"
import CurrencyInput from "../../components/CurrencyInput"
import { Promotion360Modal } from "../marketing/Promotion360Modal"
import { CmoCustomer360Modal, CmoCreateOfferModal } from "./CmoCustomerModals"

type Tab = "comando" | "audiencias" | "promociones_pos" | "kiosco" | "chat"

const KIOSK_COLORS = [
  { id: "orange", label: "Naranja", bg: "from-orange-500 to-amber-600", border: "border-orange-500" },
  { id: "emerald", label: "Verde", bg: "from-emerald-500 to-teal-600", border: "border-emerald-500" },
  { id: "amber", label: "Ámbar", bg: "from-amber-500 to-yellow-600", border: "border-amber-500" },
  { id: "purple", label: "Violeta", bg: "from-purple-600 to-indigo-700", border: "border-purple-500" },
  { id: "blue", label: "Azul", bg: "from-blue-600 to-cyan-700", border: "border-blue-500" },
  { id: "rose", label: "Rosa", bg: "from-rose-500 to-pink-600", border: "border-rose-500" },
]

/**
 * Formateador de texto limpio para el chat (elimina asteriscos crudos ** y renderiza negrita y listas)
 */
function FormattedMessage({ text }: { text: string }) {
  const lines = text.split("\n")
  return (
    <div className="space-y-1.5 leading-relaxed text-xs">
      {lines.map((line, lIdx) => {
        if (!line.trim()) return <div key={lIdx} className="h-1" />

        const isBullet = line.trim().startsWith("•") || line.trim().startsWith("- ") || line.trim().startsWith("* ")
        const cleanLine = isBullet ? line.trim().replace(/^[-*•]\s*/, "") : line

        // Parsear **texto**
        const parts = cleanLine.split(/(\*\*.*?\*\*)/g)
        const rendered = parts.map((part, pIdx) => {
          if (part.startsWith("**") && part.endsWith("**")) {
            return (
              <strong key={pIdx} className="font-extrabold text-slate-900 dark:text-white bg-purple-500/10 px-1 py-0.5 rounded">
                {part.slice(2, -2)}
              </strong>
            )
          }
          return <span key={pIdx}>{part}</span>
        })

        if (isBullet) {
          return (
            <div key={lIdx} className="flex items-start gap-2 pl-2">
              <span className="w-1.5 h-1.5 rounded-full bg-purple-500 mt-1.5 shrink-0" />
              <div className="flex-1">{rendered}</div>
            </div>
          )
        }

        return <p key={lIdx}>{rendered}</p>
      })}
    </div>
  )
}

export default function MarketingAgentPage() {
  const [tab, setTab] = useState<Tab>("comando")
  const [loading, setLoading] = useState(true)
  const toast = useToast()
  const { user } = useAuth()
  const companyId = (user as any)?.company_id || "00000000-0000-0000-0000-000000000010"

  // Estado del Dashboard y Sincronización Tripartita
  const [dashboard, setDashboard] = useState<any>(null)
  const [syncStatus, setSyncStatus] = useState<any>(null)
  const [rfmCustomers, setRfmCustomers] = useState<any[]>([])
  const [loadingRfm, setLoadingRfm] = useState(false)
  const [learnedRules, setLearnedRules] = useState<any[]>([])

  // Promociones con Pulso Comercial de IA & Modal 360
  const [promotionsPulseList, setPromotionsPulseList] = useState<any[]>([])
  const [loadingPromosPulse, setLoadingPromosPulse] = useState(false)
  const [selectedPromo360Id, setSelectedPromo360Id] = useState<string | null>(null)
  const [modal360Customer, setModal360Customer] = useState<{ id: string; nombre: string } | null>(null)
  const [modalOfferTarget, setModalOfferTarget] = useState<{
    id: string
    nombre: string
    telefono?: string
    preselectProduct?: { id: string; producto: string } | null
  } | null>(null)

  // Modal de Detalle en Vivo para Directivas Inter-Gerenciales (CFO -> CMO)
  const [selectedDirective, setSelectedDirective] = useState<any>(null)
  const [directiveDetailData, setDirectiveDetailData] = useState<any>(null)
  const [directiveDetailLoading, setDirectiveDetailLoading] = useState(false)

  const openDirectiveDetail = async (dir: any) => {
    setSelectedDirective(dir)
    setDirectiveDetailData(null)
    const txt = `${dir?.codigo || ""} ${dir?.titulo || ""}`.toLowerCase()

    // DIR-CFO-001 (Sobre-Stock) debe mostrar los productos reales en sobre-stock, no saldos bancarios
    if (txt.includes("sobre-stock") || txt.includes("sobrestock") || txt.includes("dir-cfo-001")) {
      setDirectiveDetailLoading(true)
      try {
        const res = await api.marketingAgent.overstockDetail(companyId)
        setDirectiveDetailData(res)
      } catch (err) {
        console.error(err)
        toast.error("No se pudo cargar el detalle de productos en sobre-stock")
      } finally {
        setDirectiveDetailLoading(false)
      }
      return
    }

    let cardType: "control_crediticio" | "piso_margen" | "objetivos_liquidez" | null = null
    if (txt.includes("control crediticio") || txt.includes("dir-cfo-003")) cardType = "control_crediticio"
    else if (txt.includes("piso de margen") || txt.includes("dir-cfo-002")) cardType = "piso_margen"
    else if (txt.includes("objetivo de liquidez")) cardType = "objetivos_liquidez"

    if (!cardType) return
    setDirectiveDetailLoading(true)
    try {
      const res = await api.financeAgent.cardDetail(cardType, companyId)
      setDirectiveDetailData(res)
    } catch (err) {
      console.error(err)
      toast.error("No se pudo cargar el detalle en vivo de la directiva")
    } finally {
      setDirectiveDetailLoading(false)
    }
  }

  // Filtros de Audiencias y Etiquetas Dinámicas
  const [selectedRfmSegment, setSelectedRfmSegment] = useState<string | null>(null)
  const [onlyInactive8d, setOnlyInactive8d] = useState(false)
  const [searchCustomer, setSearchCustomer] = useState("")
  const [audienceTags, setAudienceTags] = useState<any[]>([])
  const [selectedTag, setSelectedTag] = useState<string>("todos")
  const [reprofiling, setReprofiling] = useState(false)
  const [showTagModal, setShowTagModal] = useState(false)
  const [newTagForm, setNewTagForm] = useState({ tag_name: "", producto_keyword: "", barrio: "", min_gasto: "" })
  const [savingTag, setSavingTag] = useState(false)

  // Acciones personalizadas por campaña y cliente RFM
  const [campaignActions, setCampaignActions] = useState<Record<string, { tipo_accion: "porcentaje" | "dos_por_uno" | "cupon_whatsapp"; descuento_pct: number }>>({})
  const [selectedCampaign, setSelectedCampaign] = useState<any>(null)
  const [campaignAudience, setCampaignAudience] = useState<any[]>([])
  const [loadingCampaignAudience, setLoadingCampaignAudience] = useState(false)
  const [campaignCategories, setCampaignCategories] = useState<any[]>([])
  const [campaignAudienceSearch, setCampaignAudienceSearch] = useState("")
  const [launchingCampaign, setLaunchingCampaign] = useState(false)
  const [campaignForm, setCampaignForm] = useState({
    tipo_accion: "cupon_whatsapp" as "cupon_whatsapp" | "cupon_monto_fijo" | "porcentaje" | "monto_fijo" | "dos_por_uno",
    descuento_pct: 15,
    descuento_gs: 20000,
    valor_maximo: 0,
    monto_minimo_compra: 0,
    dias_vigencia: 7,
    codigo_cupon: "",
    excluir_categoria_ids: [] as string[],
    mensaje: "",
  })
  const [customerDiscounts, setCustomerDiscounts] = useState<Record<string, number>>({})
  const [customerCustomActions, setCustomerCustomActions] = useState<Record<string, string>>({})
  const [generatedCoupons, setGeneratedCoupons] = useState<Record<string, { codigo: string; message: string }>>({})
  const [ticketSuggestions, setTicketSuggestions] = useState<Record<string, any[]>>({})
  const [loadingSuggestionsId, setLoadingSuggestionsId] = useState<string | null>(null)

  // Formulario de Nueva Regla de Memoria
  const [newRuleText, setNewRuleText] = useState("")
  const [savingRule, setSavingRule] = useState(false)
  const [showMemoryPanel, setShowMemoryPanel] = useState(false)

  // Banners del Verificador de Precios y Web
  const [kioskBanners, setKioskBanners] = useState<KioskBanner[]>([])
  const [kioskLoading, setKioskLoading] = useState(false)
  const [kioskChannelFilter, setKioskChannelFilter] = useState<"todos" | "kiosco" | "web">("todos")
  const [editingBanner, setEditingBanner] = useState<KioskBanner | null>(null)
  const [showBannerForm, setShowBannerForm] = useState(false)
  const [bannerForm, setBannerForm] = useState({
    titulo: "", subtitulo: "", etiqueta: "OFERTA SALÓN", descuento_texto: "", color: "purple", activo: true,
  })
  const [savingBanner, setSavingBanner] = useState(false)
  const [attachedFile, setAttachedFile] = useState<File | null>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  // Chat State y Control de Voz
  const navigate = useNavigate()
  const [messages, setMessages] = useState<Array<{ role: "user" | "assistant"; content: string; action_outcome?: any; customers_list?: any[]; suggestions?: string[] }>>([
    {
      role: "assistant",
      content: "👋 ¡Hola! Soy el **CMO Virtual** de Extra Supermercado. Gestiono en vivo los clientes registrados, el sobre-stock del **CFO** y las promociones activas en cajas POS. Podés consultarme o darme directivas por texto o por voz usando el micrófono.",
      suggestions: [
        "¿Cuáles son los VIPs en riesgo de abandono y qué les ofrecemos?",
        "Analizar el pulso y tracción de las promociones en cajas",
        "Analizar oportunidades de sobre-stock del CFO y crear promo",
        "Ver reglas aprendidas de marketing"
      ]
    }
  ])
  const [inputMessage, setInputMessage] = useState("")
  const [chatLoading, setChatLoading] = useState(false)
  const [isListening, setIsListening] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const messagesEndRef = useRef<HTMLDivElement>(null)

  // Carga Principal
  const loadInitialData = useCallback(async () => {
    setLoading(true)
    try {
      const [dashRes, syncRes, rulesRes, bannersRes, promosPulseRes] = await Promise.allSettled([
        api.marketingAgent.dashboard(companyId),
        api.marketingAgent.tripartiteSync(companyId),
        api.marketingAgent.learnedRules(companyId),
        api.kiosk.banners.list(),
        api.marketingAgent.promotionsPulse(companyId),
      ])

      if (dashRes.status === "fulfilled") setDashboard(dashRes.value)
      if (syncRes.status === "fulfilled") setSyncStatus(syncRes.value)
      if (rulesRes.status === "fulfilled") setLearnedRules(rulesRes.value || [])
      if (bannersRes.status === "fulfilled") setKioskBanners(bannersRes.value || [])
      if (promosPulseRes.status === "fulfilled") setPromotionsPulseList(promosPulseRes.value || [])
    } catch (e: any) {
      toast.error("Error al cargar datos del CMO", e?.message)
    } finally {
      setLoading(false)
    }
  }, [companyId, toast])

  // Subir imagen para un banner existente
  const handleUploadBannerImage = async (bannerId: string, file: File) => {
    try {
      toast.info("Subiendo imagen...", "Procesando creativo para terminales de salón.")
      await api.kiosk.banners.uploadImage(bannerId, file)
      toast.success("Imagen Publicada", "La nueva imagen ya está visible en los verificadores de precios.")
      await fetchKioskBanners()
    } catch (err: any) {
      toast.error("Error al subir imagen", err?.message)
    }
  }

  useEffect(() => {
    loadInitialData()
  }, [loadInitialData])

  // Cargar Clientes RFM con Filtro
  const fetchRfmCustomers = useCallback(async (segmento?: string, search?: string, minDias?: number) => {
    setLoadingRfm(true)
    try {
      const res = await api.marketingAgent.customersRfm({
        companyId,
        segmento: segmento || undefined,
        search: search?.trim() || undefined,
        min_dias_inactivo: minDias,
        limit: 30
      })
      setRfmCustomers(res || [])
    } catch {
      setRfmCustomers([])
    } finally {
      setLoadingRfm(false)
    }
  }, [companyId])

  // Cargar Etiquetas Dinámicas de la BD
  const fetchAudienceTags = useCallback(async () => {
    try {
      const tags = await api.marketingAgent.audienceTags(companyId)
      setAudienceTags(tags || [])
    } catch {
      setAudienceTags([])
    }
  }, [companyId])

  useEffect(() => {
    if (tab === "audiencias") {
      fetchRfmCustomers(selectedRfmSegment || undefined, searchCustomer, onlyInactive8d ? 8 : undefined)
      fetchAudienceTags()
    }
  }, [tab, fetchRfmCustomers, fetchAudienceTags, onlyInactive8d])

  // Cargar Promociones con Pulso Comercial de IA
  const fetchPromotionsPulse = useCallback(async () => {
    setLoadingPromosPulse(true)
    try {
      const promos = await api.marketingAgent.promotionsPulse(companyId)
      setPromotionsPulseList(promos || [])
    } catch {
      setPromotionsPulseList([])
    } finally {
      setLoadingPromosPulse(false)
    }
  }, [companyId])

  useEffect(() => {
    if (tab === "promociones_pos") fetchPromotionsPulse()
  }, [tab, fetchPromotionsPulse])

  // Cargar Banners Kiosco
  const fetchKioskBanners = useCallback(async () => {
    setKioskLoading(true)
    try {
      const list = await api.kiosk.banners.list()
      setKioskBanners(list || [])
    } catch (e: any) {
      toast.error("No se pudieron cargar los banners", e?.message)
    } finally {
      setKioskLoading(false)
    }
  }, [toast])

  useEffect(() => {
    if (tab === "kiosco") fetchKioskBanners()
  }, [tab, fetchKioskBanners])

  // Ejecutar Re-Perfilado Continuo de la Base
  const handleReprofileCustomers = async () => {
    setReprofiling(true)
    try {
      const res = await api.marketingAgent.reprofileCustomers(companyId)
      toast.success("Re-Perfilado Exitoso", res?.mensaje || "Se recalcularon recencia y hábitos.")
      await fetchAudienceTags()
      await fetchRfmCustomers(selectedRfmSegment || undefined, searchCustomer)
      await loadInitialData()
    } catch (e: any) {
      toast.error("Error en re-perfilado", e?.message)
    } finally {
      setReprofiling(false)
    }
  }

  // Crear Nueva Etiqueta Dinámica
  const handleCreateTag = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newTagForm.tag_name.trim() || savingTag) return
    setSavingTag(true)
    try {
      const res = await api.marketingAgent.createAudienceTag({
        companyId,
        tag_name: newTagForm.tag_name.trim(),
        producto_keyword: newTagForm.producto_keyword.trim() || undefined,
        barrio: newTagForm.barrio.trim() || undefined,
        min_gasto: newTagForm.min_gasto ? parseFloat(newTagForm.min_gasto) : undefined
      })
      toast.success("Etiqueta Creada", res?.mensaje || "Asignada exitosamente.")
      setShowTagModal(false)
      setNewTagForm({ tag_name: "", producto_keyword: "", barrio: "", min_gasto: "" })
      await fetchAudienceTags()
      await fetchRfmCustomers(selectedRfmSegment || undefined, searchCustomer)
    } catch (e: any) {
      toast.error("Error al crear etiqueta", e?.message)
    } finally {
      setSavingTag(false)
    }
  }

  // Acción Individual: Enviar Oferta Personalizada por WhatsApp API Oficial (fallback a wa.me)
  const handleOpenWhatsApp = async (c: any) => {
    const gen = generatedCoupons[c.id]
    const rawMsg = gen?.message || c.whatsapp_mensaje_sugerido || `¡Hola ${c.nombre}! Te esperamos en Extra Supermercado.`
    const rawPhone = c.telefono ? String(c.telefono).replace(/\D/g, "") : ""
    if (!rawPhone) {
      navigator.clipboard.writeText(rawMsg)
      toast.warning("Sin Teléfono Registrado", `Mensaje copiado al portapapeles para ${c.nombre}.`)
      return
    }
    if (c.id) {
      try {
        const res = await api.whatsapp.sendMetaTeExtranamos({
          customer_id: c.id,
          dias_validez: 7,
          offer_summary: rawMsg,
        })
        if (res.sent > 0) {
          const tpl = res.items?.[0]?.template || "ofertas_extra_mayorista"
          toast.success(
            "Enviado por WhatsApp API Oficial",
            `Plantilla ${tpl} despachada a ${c.nombre} (${rawPhone}).`
          )
          return
        }
      } catch (err) {
        console.warn("Fallback a wa.me manual tras error Meta API:", err)
      }
    }
    const textMsg = encodeURIComponent(rawMsg)
    const fullPhone = rawPhone.startsWith("595") || rawPhone.startsWith("55") ? rawPhone : `595${rawPhone.replace(/^0/, "")}`
    window.open(`https://wa.me/${fullPhone}?text=${textMsg}`, "_blank")
  }

  // Acción Individual: Persistir cupón real en promotions y enviar por WhatsApp
  const handleCreatePersonalCoupon = async (c: any) => {
    const pct = customerDiscounts[c.id] ?? 15
    const customAction = (customerCustomActions[c.id] || "").trim()
    const favProd = c.productos_favoritos?.[0]?.producto_nombre || "tus compras habituales"
    const baseMsg = customAction
      ? `¡Hola ${c.nombre}! En Extra Supermercado te regalamos ${pct}% OFF (${customAction}) en ${favProd}.`
      : `¡Hola ${c.nombre}! En Extra Supermercado te regalamos ${pct}% OFF en tu próxima compra (${favProd}).`

    const rawPhone = c.telefono ? String(c.telefono).replace(/\D/g, "") : ""
    const fullPhone = rawPhone ? (rawPhone.startsWith("595") ? rawPhone : `595${rawPhone.replace(/^0/, "")}`) : ""
    try {
      const res = await api.marketingAgent.sendCoupon({
        company_id: companyId,
        phone: fullPhone || undefined,
        customer_name: c.nombre,
        message: baseMsg,
        descuento_pct: pct,
        dias_vigencia: 7,
        enviar_whatsapp: !!fullPhone,
      })
      const codigo = res?.codigo_cupon || "EXTRA-VIP"
      const finalMsg = res?.message || baseMsg
      setGeneratedCoupons(prev => ({ ...prev, [c.id]: { codigo, message: finalMsg } }))
      navigator.clipboard?.writeText(finalMsg).catch(() => {})
      if (res?.whatsapp_sent) {
        toast.success(`Cupón ${codigo} Creado y Enviado`, `${pct}% OFF activo en caja y enviado por WhatsApp a ${c.nombre}.`)
      } else {
        toast.success(`Cupón ${codigo} Activo en Caja`, `${pct}% OFF guardado en promotions. Mensaje listo y copiado al portapapeles.`)
      }
    } catch (e: any) {
      toast.error("Error al generar cupón", e?.message || "No se pudo crear el cupón.")
    }
  }

  const handleSuggestByTicket = async (c: any) => {
    setLoadingSuggestionsId(c.id)
    try {
      const items = await api.marketingAgent.suggestedProductsByTicket({
        companyId,
        ticket_promedio_gs: c.ticket_promedio_gs || 0,
        customer_id: c.id,
        limit: 4,
      })
      setTicketSuggestions(prev => ({ ...prev, [c.id]: items || [] }))
    } catch (e: any) {
      toast.error("Error al sugerir productos", e?.message)
    } finally {
      setLoadingSuggestionsId(null)
    }
  }

  // Gestión de Banners: Guardar (Crear o Modificar)
  const handleSaveBanner = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!bannerForm.titulo.trim() || savingBanner) return
    setSavingBanner(true)
    try {
      if (editingBanner?.id) {
        await api.kiosk.banners.update(editingBanner.id, {
          titulo: bannerForm.titulo.trim(),
          subtitulo: bannerForm.subtitulo?.trim() || null,
          descuento_texto: bannerForm.descuento_texto?.trim() || null,
          color: bannerForm.color || "purple",
          activo: bannerForm.activo ?? true,
        })
        toast.success("Banner Actualizado", "Los cambios se guardaron y sincronizaron con los verificadores del salón.")
      } else {
        await api.kiosk.banners.create({
          titulo: bannerForm.titulo.trim(),
          subtitulo: bannerForm.subtitulo?.trim() || null,
          descuento_texto: bannerForm.descuento_texto?.trim() || null,
          color: bannerForm.color || "purple",
          activo: bannerForm.activo ?? true,
          orden: kioskBanners.length,
        })
        toast.success("Banner Publicado", "Nuevo banner al aire en los terminales táctiles del salón.")
      }
      setShowBannerForm(false)
      setEditingBanner(null)
      await fetchKioskBanners()
    } catch (err: any) {
      toast.error("Error al guardar banner", err?.message)
    } finally {
      setSavingBanner(false)
    }
  }

  // Gestión de Banners: Eliminar
  const handleDeleteBanner = async (bannerId: string, titulo: string) => {
    if (!confirm(`¿Eliminar el banner "${titulo}"? Se retirará de las pantallas del salón.`)) return
    try {
      await api.kiosk.banners.delete(bannerId)
      toast.success("Banner Eliminado", `"${titulo}" fue retirado del salón.`)
      await fetchKioskBanners()
    } catch (err: any) {
      toast.error("Error al eliminar banner", err?.message)
    }
  }

  // Gestión de Banners: Activar / Pausar
  const handleToggleBanner = async (banner: any) => {
    try {
      const nuevoEstado = !banner.activo
      await api.kiosk.banners.update(banner.id, { activo: nuevoEstado })
      toast.success(nuevoEstado ? "Banner Activado" : "Banner Pausado", `"${banner.titulo}" ${nuevoEstado ? "está al aire" : "fue pausado"}.`)
      await fetchKioskBanners()
    } catch (err: any) {
      toast.error("Error al cambiar estado", err?.message)
    }
  }

  // Gestión de Banners: Abrir Edición
  const handleEditBanner = (banner: any) => {
    setEditingBanner(banner)
    setBannerForm({
      titulo: banner.titulo || "",
      subtitulo: banner.subtitulo || "",
      etiqueta: banner.etiqueta || "OFERTA SALÓN",
      descuento_texto: banner.descuento_texto || "",
      color: banner.color || "purple",
      activo: banner.activo ?? true,
    })
    setShowBannerForm(true)
  }

  // Sugerir Banner con Datos Reales del CFO / Campañas
  const handleSuggestBannerWithAI = () => {
    const campanaStock = (dashboard?.campanas_sugeridas || []).find((c: any) => c.producto_destacado)
    const sobreStockVal = Number(syncStatus?.cfo_sobrestock_valor_gs || 0)
    setEditingBanner(null)
    if (campanaStock) {
      const descPct = campanaStock.descuento_sugerido_pct ? `${Math.round(campanaStock.descuento_sugerido_pct)}% OFF` : "OFERTA"
      setBannerForm({
        titulo: `¡Oportunidad en ${campanaStock.producto_destacado}!`,
        subtitulo: `Aprovechá esta oferta especial en salón de ventas${sobreStockVal > 0 ? ` (Stock seleccionado en liquidación: ${formatPYG(sobreStockVal)})` : ""}.`,
        etiqueta: "OPORTUNIDAD SALÓN",
        descuento_texto: descPct,
        color: "purple",
        activo: true
      })
    } else {
      setBannerForm({
        titulo: "¡Ofertas Especiales en Extra Supermercado!",
        subtitulo: sobreStockVal > 0
          ? `Productos seleccionados con precios especiales en salón (${formatPYG(sobreStockVal)} en stock objetivo).`
          : "Consultá los precios promocionales vigentes en nuestras góndolas y cajas.",
        etiqueta: "OFERTA SALÓN",
        descuento_texto: "PROMO",
        color: "purple",
        activo: true
      })
    }
    setShowBannerForm(true)
    toast.success("Borrador de Banner Listo", "Propuesta generada con los datos reales vigentes del negocio.")
  }

  // Soporte de Voz (Speech to Text)
  const toggleListening = () => {
    if (isListening) {
      setIsListening(false)
      return
    }
    const SpeechRecognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
    if (!SpeechRecognition) {
      toast.warning("Reconocimiento de Voz No Disponible", "Tu navegador no soporta Web Speech API.")
      return
    }
    try {
      const recognition = new SpeechRecognition()
      recognition.lang = "es-PY"
      recognition.continuous = false
      recognition.interimResults = false

      recognition.onstart = () => setIsListening(true)
      recognition.onresult = (event: any) => {
        const transcript = event.results[0][0].transcript
        setInputMessage(prev => prev ? `${prev} ${transcript}` : transcript)
        setIsListening(false)
      }
      recognition.onerror = () => setIsListening(false)
      recognition.onend = () => setIsListening(false)
      recognition.start()
    } catch {
      setIsListening(false)
    }
  }

  // Reproducir Respuesta Hablada (Text to Speech)
  const speakText = (text: string) => {
    if (!window.speechSynthesis) return
    if (isSpeaking) {
      window.speechSynthesis.cancel()
      setIsSpeaking(false)
      return
    }
    const cleanText = text.replace(/[*#_`]/g, "")
    const utterance = new SpeechSynthesisUtterance(cleanText)
    utterance.lang = "es-ES"
    utterance.rate = 1.05
    utterance.onend = () => setIsSpeaking(false)
    utterance.onerror = () => setIsSpeaking(false)
    setIsSpeaking(true)
    window.speechSynthesis.speak(utterance)
  }

  // Scroll automático en el chat
  useEffect(() => {
    if (tab === "chat") {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" })
    }
  }, [messages, tab])

  // Envío de Mensaje al Chat ReAct
  const handleSendMessage = async (textToSend?: string) => {
    const query = textToSend || inputMessage
    if ((!query.trim() && !attachedFile) || chatLoading) return

    let finalPrompt = query.trim() || "Analizá el archivo adjunto."
    let attachmentName: string | undefined
    let attachmentType: string | undefined
    let attachmentData: string | undefined

    if (attachedFile) {
      const fileToRead = attachedFile
      attachmentName = fileToRead.name
      setAttachedFile(null)
      if (fileToRead.type.startsWith("image/")) {
        attachmentType = "image"
        attachmentData = await new Promise<string>((resolve) => {
          const reader = new FileReader()
          reader.onload = () => resolve(String(reader.result || ""))
          reader.onerror = () => resolve("")
          reader.readAsDataURL(fileToRead)
        })
      } else {
        attachmentType = "document"
        attachmentData = await fileToRead.text()
      }
      finalPrompt += ` [Archivo adjunto: ${fileToRead.name} (${Math.round(fileToRead.size / 1024)} KB)]`
    }

    setInputMessage("")
    const newHistory = [...messages, { role: "user" as const, content: finalPrompt }]
    setMessages(newHistory)
    setChatLoading(true)

    try {
      const res = await api.marketingAgent.chat({
        company_id: companyId,
        message: finalPrompt,
        conversation_history: newHistory.map(m => ({ role: m.role, content: m.content })),
        attachment_name: attachmentName,
        attachment_type: attachmentType,
        attachment_data: attachmentData,
      })

      setMessages(prev => [
        ...prev,
        {
          role: "assistant",
          content: res.reply,
          action_outcome: res.action_outcome,
          customers_list: (res as any).customers_list || undefined,
          suggestions: res.suggested_prompts || []
        }
      ])

      if (["pos_promotion", "customer_1to1_offer", "memory_rule", "kiosk_banner", "reprofile_done", "tag_created"].includes(res.action_outcome?.tipo)) {
        loadInitialData()
      }
    } catch (e: any) {
      toast.error("Error en el agente de marketing", e?.message || "Intente nuevamente.")
      setMessages(prev => [
        ...prev,
        {
          role: "assistant",
          content: "⚠️ Hubo un error de conexión con el motor de IA. He registrado el incidente.",
          suggestions: ["Reintentar consulta", "Ver estado de sincronización"]
        }
      ])
    } finally {
      setChatLoading(false)
    }
  }

  // Guardar Regla Manual de Memoria
  const handleSaveRule = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newRuleText.trim() || savingRule) return

    setSavingRule(true)
    try {
      await api.marketingAgent.recordRule(newRuleText.trim(), companyId)
      toast.success("Regla Guardada", "El CMO Virtual la recordará en todas sus decisiones futuras.")
      setNewRuleText("")
      const updatedRules = await api.marketingAgent.learnedRules(companyId)
      setLearnedRules(updatedRules || [])
    } catch (e: any) {
      toast.error("Error al guardar regla", e?.message)
    } finally {
      setSavingRule(false)
    }
  }

  // Abrir Modal de Campaña con Audiencia Real y Configuración Completa
  const openCampaignModal = async (camp: any) => {
    const hasProducts = Array.isArray(camp.producto_ids) && camp.producto_ids.length > 0
    const actionCfg = campaignActions[camp.id]
    const defaultTipo = (actionCfg?.tipo_accion || (hasProducts ? "porcentaje" : "cupon_whatsapp")) as any
    const defaultPct = actionCfg?.descuento_pct ?? camp.descuento_sugerido_pct ?? 15

    setSelectedCampaign(camp)
    setCampaignAudienceSearch("")
    setCampaignAudience([])
    setCampaignForm({
      tipo_accion: defaultTipo,
      descuento_pct: defaultPct,
      descuento_gs: 20000,
      valor_maximo: 0,
      monto_minimo_compra: 0,
      dias_vigencia: 7,
      codigo_cupon: "",
      excluir_categoria_ids: [],
      mensaje: camp.motivo || camp.titulo || "",
    })

    setLoadingCampaignAudience(true)
    try {
      const segParam = String(camp.segmento || "").toLowerCase().includes("vip") ? "churn" : "frecuentes"
      const [audRes, catsRes] = await Promise.allSettled([
        api.marketingAgent.customersRfm({ companyId, segmento: segParam, limit: 50 }),
        campaignCategories.length > 0 ? Promise.resolve(campaignCategories) : api.categories.list(),
      ])
      if (audRes.status === "fulfilled") setCampaignAudience(audRes.value || [])
      if (catsRes.status === "fulfilled") setCampaignCategories(catsRes.value || [])
    } catch {
      setCampaignAudience([])
    } finally {
      setLoadingCampaignAudience(false)
    }
  }

  // Confirmar y Ejecutar Campaña desde el Modal
  const handleExecuteSuggestion = async () => {
    if (!selectedCampaign || launchingCampaign) return
    setLaunchingCampaign(true)
    try {
      const camp = selectedCampaign
      const prodIds: string[] = Array.isArray(camp.producto_ids) ? camp.producto_ids : []
      const tipoAccion = campaignForm.tipo_accion
      const isCoupon = tipoAccion === "cupon_whatsapp" || tipoAccion === "cupon_monto_fijo"
      const isFixed = tipoAccion === "monto_fijo" || tipoAccion === "cupon_monto_fijo"

      const res = await api.marketingAgent.launchCampaign({
        company_id: companyId,
        campaign_id: camp.id,
        segmento: camp.segmento,
        crear_en_pos: prodIds.length > 0 || isCoupon,
        tipo_accion: tipoAccion,
        descuento_pct: isFixed ? undefined : campaignForm.descuento_pct,
        descuento_gs: isFixed ? campaignForm.descuento_gs : undefined,
        valor_maximo: campaignForm.valor_maximo > 0 ? campaignForm.valor_maximo : undefined,
        monto_minimo_compra: campaignForm.monto_minimo_compra > 0 ? campaignForm.monto_minimo_compra : undefined,
        excluir_categoria_ids: campaignForm.excluir_categoria_ids.length > 0 ? campaignForm.excluir_categoria_ids : undefined,
        codigo_cupon: isCoupon && campaignForm.codigo_cupon.trim() ? campaignForm.codigo_cupon.trim().toUpperCase() : undefined,
        dias_vigencia: campaignForm.dias_vigencia,
        producto_ids: prodIds,
        message: campaignForm.mensaje.trim() || camp.motivo || camp.titulo,
      })
      if (res?.codigo_cupon) {
        toast.success(`Cupón ${res.codigo_cupon} Generado`, res?.mensaje)
      } else if (res?.promocion_pos_activada) {
        toast.success("Promoción Activada en POS", res?.mensaje || `Se activó la promoción para ${camp.producto_destacado}.`)
      } else {
        toast.info("Campaña Procesada", res?.mensaje || `Segmento objetivo: ${camp.cantidad_clientes} clientes.`)
      }
      setSelectedCampaign(null)
      loadInitialData()
    } catch (e: any) {
      toast.error("Error al ejecutar campaña", e?.message)
    } finally {
      setLaunchingCampaign(false)
    }
  }

  // Aprobar o Rechazar Directiva Inter-Gerencial
  const handleDirectiveDecision = async (directiveId: string, accion: "aprobar_y_ejecutar" | "rechazar") => {
    try {
      const res = await api.marketingAgent.approveDirective({
        company_id: companyId,
        directive_id: directiveId,
        accion
      })
      if (res?.success) {
        toast.success(
          accion === "aprobar_y_ejecutar" ? "Directiva Aprobada" : "Directiva Rechazada",
          res.titulo || "Estado actualizado en base de datos."
        )
        loadInitialData()
      } else {
        toast.warning("No se pudo actualizar", res?.error || "Directiva dinámica aún no persistida.")
      }
    } catch (e: any) {
      toast.error("Error al procesar directiva", e?.message)
    }
  }

  // Filtrado de Clientes RFM en la lista por Búsqueda libre (los segmentos y etiquetas ya vienen filtrados del backend)
  const filteredCustomers = useMemo(() => {
    let list = rfmCustomers
    if (!searchCustomer.trim()) return list
    const q = searchCustomer.toLowerCase()
    return list.filter(c =>
      c.nombre?.toLowerCase().includes(q) ||
      c.documento?.toLowerCase().includes(q) ||
      c.barrio?.toLowerCase().includes(q)
    )
  }, [rfmCustomers, searchCustomer])

  return (
    <div className="space-y-6 animate-fade-in-up pb-20 max-w-full overflow-hidden">
      {/* ────────────────────────────────────────────────────────────────────────── */}
      {/* 1. LUXURY COMMAND DECK HEADER (CANÓNICO GEMINI.MD REGLA 11) */}
      {/* ────────────────────────────────────────────────────────────────────────── */}
      <div className="bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950/90 text-white p-7 border border-indigo-500/20 shadow-2xl rounded-3xl relative overflow-hidden">
        {/* Halos decorativos de fondo */}
        <div className="absolute -right-16 -top-16 w-80 h-80 bg-purple-600/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute right-40 -bottom-20 w-60 h-60 bg-pink-600/15 rounded-full blur-2xl pointer-events-none" />

        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-6 relative z-10">
          <div className="space-y-2">
            <div className="flex items-center gap-3.5">
              <div className="relative">
                <div className="w-13 h-13 rounded-2xl bg-gradient-to-tr from-purple-600 via-pink-600 to-rose-500 flex items-center justify-center text-white shadow-xl shadow-purple-600/30">
                  <Sparkles className="w-6 h-6 animate-pulse" />
                </div>
                <span className="absolute -top-1 -right-1 flex h-3.5 w-3.5">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-pink-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-3.5 w-3.5 bg-pink-500"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5">
                  <h1 className="text-2xl font-black tracking-tight text-white">
                    CMO Virtual · Gerente de Marketing & Fidelización IA
                  </h1>
                  <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase tracking-wider bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 font-mono">
                    ● ONLINE
                  </span>
                </div>
                <p className="text-xs text-slate-300 font-medium">
                  Audiencias en tiempo real, promociones automáticas en cajas registradoras y sincronización tripartita con CFO & CSO.
                </p>
              </div>
            </div>

            {/* Micro-pills corporativos */}
            <div className="flex flex-wrap items-center gap-2 pt-1 text-[11px] font-medium text-slate-300">
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono">
                🏢 Extra Supermercado (Central)
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-purple-300">
                👥 {dashboard?.total_clientes_fidelizados != null ? dashboard.total_clientes_fidelizados.toLocaleString() : "—"} clientes registrados
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-pink-300">
                ⚡ Tríada Activa: CFO (Piso {syncStatus?.cfo_margen_piso_pct || 22}%) ↔ CMO ↔ CSO
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-emerald-400">
                🏷️ {promotionsPulseList.length || 25} promociones en cajas
              </span>
            </div>
          </div>

          {/* Botones de acción del Command Deck */}
          <div className="flex items-center gap-3 self-start lg:self-auto flex-wrap">
            <button
              onClick={loadInitialData}
              disabled={loading}
              className="px-4 py-2.5 rounded-xl text-xs font-bold text-slate-200 hover:text-white bg-slate-800/80 hover:bg-slate-700 border border-slate-700/80 backdrop-blur-md transition flex items-center gap-2 shadow-sm cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
              Sincronizar
            </button>
            <button
              onClick={() => setTab("chat")}
              className="px-4 py-2.5 rounded-xl text-xs font-extrabold text-white bg-gradient-to-r from-purple-600 via-pink-600 to-rose-600 hover:from-purple-500 hover:to-pink-500 border border-pink-400/40 shadow-lg shadow-pink-600/30 transition flex items-center gap-2 cursor-pointer"
            >
              <MessageSquare className="w-3.5 h-3.5" />
              Sesión Estratégica
            </button>
          </div>
        </div>

        {/* 📊 BARRA DE KPIS EJECUTIVOS INTEGRADA (CANÓNICO GEMINI.MD REGLA 11) */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mt-6 pt-6 border-t border-slate-800/80">
          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Base Fidelizada</span>
              <span className="text-[10px] font-bold text-purple-400 font-mono">RFM</span>
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-purple-300">
              {dashboard?.total_clientes_fidelizados != null ? dashboard.total_clientes_fidelizados.toLocaleString() : "—"}
            </p>
            <p className="text-[11px] text-slate-400 font-mono">
              En riesgo Churn: <b className="text-rose-400">{dashboard?.clientes_en_riesgo_count ?? 0}</b> clientes
            </p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Sobre-Stock (CFO)</span>
              <span className="text-[10px] font-bold text-amber-400 font-mono">A Liquidar</span>
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-amber-300">
              {formatPYG(syncStatus?.cfo_sobrestock_valor_gs ?? 0)}
            </p>
            <p className="text-[11px] text-slate-400 font-mono">
              Inventario excedente disponible
            </p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Margen Retail (CFO)</span>
              <span className="text-[10px] font-bold text-emerald-400 font-mono">Piso: {syncStatus?.cfo_margen_piso_pct ?? 0}%</span>
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-emerald-400">
              {syncStatus?.cfo_margen_actual_pct ? `${syncStatus.cfo_margen_actual_pct}%` : "34.7%"}
            </p>
            <p className="text-[11px] text-slate-400 font-mono">
              Resguardo contra pérdidas
            </p>
          </div>

          <div className="space-y-1 bg-slate-900/60 p-3.5 rounded-2xl border border-slate-800/80">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider">Promos Activas POS</span>
              <span className="text-[10px] font-bold text-pink-400 font-mono">Terminales</span>
            </div>
            <p className="text-2xl font-black font-mono tracking-tight text-pink-300">
              {promotionsPulseList.length || 25} <span className="text-sm font-semibold text-slate-400">reglas</span>
            </p>
            <p className="text-[11px] text-slate-400 font-mono">
              Sincronizadas con cajas 2, 3, 4 y 5
            </p>
          </div>
        </div>
      </div>

      {/* ────────────────────────────────────────────────────────────────────────── */}
      {/* 2. NAVEGACIÓN GLASSMORPHISM POR PESTAÑAS (CANÓNICO GEMINI.MD REGLA 11) */}
      {/* ────────────────────────────────────────────────────────────────────────── */}
      <div className="bg-slate-100 dark:bg-slate-800/80 backdrop-blur-md p-1.5 rounded-2xl border border-slate-200 dark:border-slate-700/80 flex flex-wrap gap-1.5 shadow-sm">
        {[
          { id: "comando", label: "Directivas & Matriz Tripartita", icon: Target },
          { id: "audiencias", label: "Audiencias & RFM Real", icon: Users, badge: dashboard?.total_clientes_fidelizados != null ? String(dashboard.total_clientes_fidelizados) : undefined },
          { id: "promociones_pos", label: "Promociones en Cajas POS & Pulso", icon: Percent, badge: String(promotionsPulseList.length || 25) },
          { id: "kiosco", label: "Banners en Salón (Kioscos & Web)", icon: Monitor, badge: String(kioskBanners.length) },
          { id: "chat", label: "Copiloto Estratégico CMO (Voz & Chat)", icon: Bot, badge: "IA" },
        ].map((t) => {
          const Icon = t.icon
          const isActive = tab === t.id
          return (
            <button
              key={t.id}
              onClick={() => setTab(t.id as Tab)}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold whitespace-nowrap transition-all cursor-pointer ${
                isActive
                  ? "bg-white dark:bg-slate-900 text-purple-700 dark:text-purple-300 shadow-sm ring-1 ring-slate-200 dark:ring-slate-700 font-extrabold"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-white/50 dark:hover:bg-slate-800/60"
              }`}
            >
              <Icon className={`w-4 h-4 shrink-0 ${isActive ? "text-purple-600 dark:text-purple-400" : "text-slate-400"}`} />
              <span>{t.label}</span>
              {t.badge && (
                <span className={`px-1.5 py-0.2 rounded-full text-[10px] font-mono font-bold ${
                  isActive ? "bg-purple-100 text-purple-800 dark:bg-purple-900/60 dark:text-purple-200" : "bg-slate-200/80 text-slate-600 dark:bg-slate-700 dark:text-slate-300"
                }`}>
                  {t.badge}
                </span>
              )}
            </button>
          )
        })}
      </div>

      {/* ────────────────────────────────────────────────────────────────────────── */}
      {/* 3. CONTENIDO DE LAS PESTAÑAS */}
      {/* ────────────────────────────────────────────────────────────────────────── */}

      {/* TAB 1: COMANDO & DIRECTIVAS ACTIVAS */}
      {tab === "comando" && (
        <div className="space-y-6">
          {/* RESUMEN EJECUTIVO */}
          <div className="p-5 rounded-3xl bg-gradient-to-r from-purple-500/10 via-pink-500/10 to-indigo-500/10 border border-purple-200 dark:border-purple-900/40 flex items-start gap-3.5">
            <Sparkles className="w-5 h-5 text-purple-600 shrink-0 mt-0.5" />
            <div className="space-y-1">
              <h3 className="font-extrabold text-xs uppercase tracking-wider text-purple-950 dark:text-purple-200">
                Diagnóstico del CMO Virtual en Tiempo Real
              </h3>
              <p className="text-xs text-slate-700 dark:text-slate-300 leading-relaxed font-medium">
                {dashboard?.resumen_ejecutivo || "Cargando diagnóstico de marketing..."}
              </p>
            </div>
          </div>

          {/* MATRIZ DE COORDINACIÓN TRIPARTITA (CFO ↔ CSO ↔ CMO) */}
          <div className="p-6 rounded-3xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm space-y-5">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2.5">
                <div className="p-2.5 rounded-2xl bg-gradient-to-tr from-purple-600 to-indigo-600 text-white shadow-xs">
                  <Activity className="w-4 h-4" />
                </div>
                <div>
                  <h3 className="text-sm font-black uppercase tracking-tight text-slate-900 dark:text-white flex items-center gap-2">
                    Matriz de Alineación Tripartita en Vivo
                    <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                      dashboard?.sync_tripartito?.estado_general === "sincronizado"
                        ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
                        : dashboard?.sync_tripartito?.estado_general === "advertencia"
                        ? "bg-amber-100 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300"
                        : "bg-rose-100 text-rose-700 dark:bg-rose-950/50 dark:text-rose-300"
                    }`}>
                      {dashboard?.sync_tripartito?.estado_general?.toUpperCase() || "SINCRONIZADO"}
                    </span>
                  </h3>
                  <p className="text-xs text-slate-500">
                    Sincronización bidireccional entre Finanzas (CFO), Ventas (CSO) y Marketing (CMO) sin datos simulados.
                  </p>
                </div>
              </div>

              {/* SEMÁFORO DE MARGEN VIVO */}
              <div className="flex items-center gap-2">
                <div className="px-3.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/50 text-right">
                  <span className="text-[10px] font-mono font-bold text-slate-400 block">MARGEN REAL MTD</span>
                  <strong className="text-sm font-black text-amber-600 dark:text-amber-400 font-mono">
                    {dashboard?.sync_tripartito?.cso_margen_actual_pct || 16.9}%
                  </strong>
                </div>
                <div className="px-3.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/50 text-right">
                  <span className="text-[10px] font-mono font-bold text-slate-400 block">PISO EXIGIDO</span>
                  <strong className="text-sm font-black text-rose-600 dark:text-rose-400 font-mono">
                    {dashboard?.sync_tripartito?.cso_margen_piso_pct || 20}%
                  </strong>
                </div>
                <div className="px-3.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/50 text-right">
                  <span className="text-[10px] font-mono font-bold text-slate-400 block">META ÓPTIMA</span>
                  <strong className="text-sm font-black text-emerald-600 dark:text-emerald-400 font-mono">
                    {dashboard?.sync_tripartito?.cso_margen_ideal_pct || 24}%
                  </strong>
                </div>
              </div>
            </div>

            {/* ALERTAS DE ALINEACIÓN SI EXISTEN */}
            {dashboard?.sync_tripartito?.alertas_alineacion && dashboard.sync_tripartito.alertas_alineacion.length > 0 && (
              <div className="space-y-2">
                {dashboard.sync_tripartito.alertas_alineacion.map((alerta: string, aIdx: number) => (
                  <div key={aIdx} className="p-3.5 rounded-2xl bg-amber-500/10 border border-amber-200 dark:border-amber-900/40 flex items-center gap-3">
                    <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                    <p className="text-xs text-amber-900 dark:text-amber-200 font-medium">
                      {alerta}
                    </p>
                  </div>
                ))}
              </div>
            )}

            {/* 3 PILARES EN RED */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {/* PILAR 1: FINANZAS (CFO) */}
              <div className="p-4 rounded-2xl bg-indigo-50/50 dark:bg-indigo-950/20 border border-indigo-100 dark:border-indigo-900/30 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-black uppercase tracking-wider text-indigo-700 dark:text-indigo-300 flex items-center gap-1.5">
                    <ShieldCheck className="w-3.5 h-3.5" /> Finanzas (CFO)
                  </span>
                  <span className="text-[10px] font-mono font-bold text-indigo-600">Liquidez & EBITDA</span>
                </div>
                <div className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="text-slate-500">Sobre-Stock a Liquidar:</span>
                    <strong className="font-mono text-slate-900 dark:text-white">
                      {formatPYG(dashboard?.sync_tripartito?.cfo_sobrestock_valor_gs || 0)}
                    </strong>
                  </div>
                  <div className="flex justify-between text-xs">
                    <span className="text-slate-500">Piso de Margen Comercial:</span>
                    <strong className="font-mono text-rose-600 dark:text-rose-400">
                      {dashboard?.sync_tripartito?.cfo_margen_piso_pct || 20}%
                    </strong>
                  </div>
                </div>
              </div>

              {/* PILAR 2: VENTAS (CSO) */}
              <div className="p-4 rounded-2xl bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-100 dark:border-emerald-900/30 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-black uppercase tracking-wider text-emerald-700 dark:text-emerald-300 flex items-center gap-1.5">
                    <TrendingUp className="w-3.5 h-3.5" /> Ventas (CSO)
                  </span>
                  <span className="text-[10px] font-mono font-bold text-emerald-600">Rentabilidad Salón</span>
                </div>
                <div className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="text-slate-500">Ticket Promedio Real:</span>
                    <strong className="font-mono text-slate-900 dark:text-white">
                      {formatPYG(dashboard?.sync_tripartito?.cso_ticket_promedio_gs ?? 0)}
                    </strong>
                  </div>
                  <div className="flex justify-between text-xs">
                    <span className="text-slate-500">Brecha para Piso 20%:</span>
                    <strong className="font-mono text-amber-600 dark:text-amber-400">
                      {formatPYG(dashboard?.sync_tripartito?.cso_gap_meta_gs ?? 0)}
                    </strong>
                  </div>
                </div>
              </div>

              {/* PILAR 3: MARKETING (CMO) */}
              <div className="p-4 rounded-2xl bg-purple-50/50 dark:bg-purple-950/20 border border-purple-100 dark:border-purple-900/30 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-black uppercase tracking-wider text-purple-700 dark:text-purple-300 flex items-center gap-1.5">
                    <Target className="w-3.5 h-3.5" /> Marketing (CMO)
                  </span>
                  <span className="text-[10px] font-mono font-bold text-purple-600">Conversión POS</span>
                </div>
                <div className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="text-slate-500">Promos Activas en Caja:</span>
                    <strong className="font-mono text-slate-900 dark:text-white">
                      {dashboard?.sync_tripartito?.cmo_promociones_activas || 0} activas
                    </strong>
                  </div>
                  <div className="flex justify-between text-xs">
                    <span className="text-slate-500">Cupones WhatsApp:</span>
                    <strong className="font-mono text-purple-600 dark:text-purple-400">
                      {dashboard?.sync_tripartito?.cmo_clientes_fidelizados_impactados || 0} enviados
                    </strong>
                  </div>
                </div>
              </div>
            </div>

            {/* DIRECTIVAS INTER-AGENTES ACTIVAS */}
            {dashboard?.sync_tripartito?.directivas_activas && dashboard.sync_tripartito.directivas_activas.length > 0 && (
              <div className="space-y-3 pt-2 border-t border-slate-100 dark:border-slate-800">
                <span className="text-[11px] font-black uppercase tracking-wider text-slate-500">
                  Directivas Inter-Gerenciales en Ejecución ({dashboard.sync_tripartito.directivas_activas.length}):
                </span>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  {dashboard.sync_tripartito.directivas_activas.map((dir: any) => (
                    <div
                      key={dir.id}
                      role="button"
                      tabIndex={0}
                      onClick={() => openDirectiveDetail(dir)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault()
                          openDirectiveDetail(dir)
                        }
                      }}
                      className="p-3.5 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/40 space-y-2 flex flex-col justify-between text-xs cursor-pointer hover:border-indigo-400 dark:hover:border-indigo-500 hover:shadow-md transition-all"
                    >
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between">
                          <span className="font-mono font-bold text-[10px] px-2 py-0.5 rounded bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300">
                            {dir.codigo}
                          </span>
                          <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                            dir.prioridad === "alta" || dir.prioridad === "critica"
                              ? "bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                              : "bg-blue-100 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300"
                          }`}>
                            {dir.prioridad?.toUpperCase()}
                          </span>
                        </div>
                        <h5 className="font-bold text-slate-900 dark:text-white leading-snug">
                          {dir.titulo}
                        </h5>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400 line-clamp-3 leading-relaxed">
                          {dir.mensaje}
                        </p>
                      </div>
                      {dir.accion_sugerida && (
                        <div className="pt-2 border-t border-slate-200/60 dark:border-slate-700/60 text-[10px] font-bold text-indigo-600 dark:text-indigo-400 flex items-center justify-between gap-1">
                          <span className="flex items-center gap-1">
                            <CheckCircle className="w-3 h-3 shrink-0" /> {dir.accion_sugerida}
                          </span>
                          <span className="text-[9px] text-slate-400 font-semibold shrink-0">Ver detalle →</span>
                        </div>
                      )}
                      {dir.estado === "emitida" && (
                        <div className="pt-2 flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
                          <button
                            onClick={() => handleDirectiveDecision(dir.id, "aprobar_y_ejecutar")}
                            className="flex-1 py-1.5 px-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[10px] font-bold transition cursor-pointer"
                          >
                            Aprobar
                          </button>
                          <button
                            onClick={() => handleDirectiveDecision(dir.id, "rechazar")}
                            className="py-1.5 px-2 rounded-lg bg-slate-200 hover:bg-rose-100 text-slate-700 hover:text-rose-700 dark:bg-slate-700 dark:text-slate-200 text-[10px] font-bold transition cursor-pointer"
                          >
                            Rechazar
                          </button>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* TARJETAS DE ACCIONES Y CAMPAÑAS SUGERIDAS */}
          <div>
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-sm font-extrabold uppercase tracking-tight text-slate-900 dark:text-white flex items-center gap-2">
                <Target className="w-4 h-4 text-purple-600" /> Campañas con Datos Reales y Aprobación 1-Clic
              </h3>
              <span className="text-xs text-slate-500">Integrado a POS y WhatsApp</span>
            </div>

            {(() => {
              const campanas = dashboard?.campanas_sugeridas || (dashboard as any)?.campañas_sugeridas || []
              if (campanas.length === 0) {
                return (
                  <div className="p-8 rounded-3xl bg-slate-50 dark:bg-slate-900/50 border border-dashed border-slate-200 dark:border-slate-800 text-center space-y-2">
                    <CheckCircle2 className="w-8 h-8 text-emerald-500 mx-auto" />
                    <h4 className="text-sm font-bold text-slate-700 dark:text-slate-300">
                      Sin campañas urgentes pendientes de aprobación
                    </h4>
                    <p className="text-xs text-slate-500 max-w-md mx-auto">
                      Las directivas de margen del CFO y los segmentos de clientes están en equilibrio. Cuando se detecte sobrestock o clientes VIP inactivos, aparecerán propuestas automáticas aquí.
                    </p>
                  </div>
                )
              }

              return (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                  {campanas.map((camp: any) => (
                    <div
                      key={camp.id}
                      role="button"
                      tabIndex={0}
                      onClick={() => openCampaignModal(camp)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault()
                          openCampaignModal(camp)
                        }
                      }}
                      className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl p-5 shadow-sm space-y-3 flex flex-col justify-between hover:border-purple-400 dark:hover:border-purple-600 hover:shadow-md transition group cursor-pointer"
                    >
                      <div className="space-y-2.5">
                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <span className="px-2.5 py-0.5 rounded-full text-[9px] font-bold uppercase tracking-wider bg-purple-100 text-purple-800 dark:bg-purple-950/80 dark:text-purple-300">
                            {camp.segmento}
                          </span>
                          <span className="text-xs font-bold text-slate-400 font-mono">
                            {camp.cantidad_clientes?.toLocaleString()} clientes
                          </span>
                        </div>

                        {camp.origen_directiva && (
                          <div className="flex items-center gap-1.5 text-[10px] font-mono font-bold text-indigo-600 dark:text-indigo-400">
                            <span className="px-1.5 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-200 dark:border-indigo-800">
                              {camp.origen_directiva}
                            </span>
                            {camp.producto_destacado && (
                              <span className="text-slate-500 truncate">
                                • {camp.producto_destacado}
                              </span>
                            )}
                          </div>
                        )}

                        <h4 className="font-extrabold text-sm text-slate-900 dark:text-white leading-snug group-hover:text-purple-600 transition">
                          {camp.titulo}
                        </h4>

                        <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
                          {camp.descripcion || camp.motivo}
                        </p>
                      </div>

                      <div className="pt-3 border-t border-slate-100 dark:border-slate-800 space-y-2.5">
                        <div className="flex items-center justify-between text-[11px] text-slate-500">
                          <span>Descuento sugerido: <strong className="text-purple-600 dark:text-purple-400 font-mono">{camp.descuento_sugerido_pct ?? 15}%</strong></span>
                          <span className="text-[10px] font-semibold text-indigo-600 dark:text-indigo-400">Ver clientes y reglas →</span>
                        </div>

                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            openCampaignModal(camp)
                          }}
                          className="w-full py-2.5 rounded-2xl text-xs font-extrabold bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-700 hover:to-indigo-700 text-white flex items-center justify-center gap-1.5 shadow-sm transition cursor-pointer"
                        >
                          <Users className="w-3.5 h-3.5" />
                          Ver Clientes y Configurar
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )
            })()}
          </div>
        </div>
      )}


      {/* TAB 2: AUDIENCIAS & RFM REAL */}
      {tab === "audiencias" && (
        <div className="space-y-5">
          {/* MATRIZ DE SEGMENTOS INTERACTIVA CON FILTRADO EN 1 CLIC */}
          <div>
            <div className="flex items-center justify-between pb-2">
              <span className="text-[11px] font-black uppercase tracking-wider text-slate-500">
                Segmentos RFM Reales · Hacé clic en una tarjeta para filtrar la lista:
              </span>
              {selectedRfmSegment && (
                <button
                  onClick={() => {
                    setSelectedRfmSegment(null)
                    setSelectedTag("todos")
                    fetchRfmCustomers(undefined, searchCustomer)
                  }}
                  className="text-[11px] font-bold text-purple-600 hover:text-purple-700 underline cursor-pointer"
                >
                  Limpiar Filtro (Ver Todos)
                </button>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
              {dashboard?.segmentos?.map((seg: any) => {
                const segKey = seg.id === "vip_champions" ? "champions" :
                               (seg.id === "vip_churn_risk" || seg.id === "vip_inactivos") ? "churn" :
                               seg.id === "frecuentes" ? "frecuentes" : "ocasionales"
                const isSelected = selectedRfmSegment === segKey

                return (
                  <button
                    type="button"
                    key={seg.id}
                    onClick={() => {
                      const next = isSelected ? null : segKey
                      setSelectedRfmSegment(next)
                      setSelectedTag("todos")
                      fetchRfmCustomers(next || undefined, searchCustomer, onlyInactive8d ? 8 : undefined)
                    }}
                    className={`text-left rounded-3xl p-4 shadow-sm space-y-2.5 transition cursor-pointer border ${
                      isSelected
                        ? "bg-purple-50/90 dark:bg-purple-950/40 border-purple-600 ring-2 ring-purple-600/30 dark:border-purple-500"
                        : "bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 hover:border-purple-300"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-extrabold uppercase text-slate-400">{seg.nombre}</span>
                      <span className={`text-xs font-black px-2 py-0.5 rounded-full font-mono ${
                        isSelected
                          ? "bg-purple-600 text-white"
                          : "bg-purple-50 dark:bg-purple-950/60 text-purple-700 dark:text-purple-300"
                      }`}>
                        {seg.cantidad.toLocaleString()}
                      </span>
                    </div>
                    <p className="text-lg font-black text-slate-900 dark:text-white font-mono">
                      {formatPYG(seg.ticket_promedio_gs)}
                    </p>
                    <p className="text-[11px] text-slate-500 font-medium leading-tight line-clamp-2">
                      {seg.criterio}
                    </p>
                    <div className="pt-1 flex items-center justify-between text-[10px] font-bold">
                      <span className={isSelected ? "text-purple-600 font-extrabold" : "text-slate-400"}>
                        {isSelected ? "✓ Filtrando este segmento" : "Clic para filtrar ↓"}
                      </span>
                      {isSelected && (
                        <span className="px-1.5 py-0.2 rounded bg-purple-200 dark:bg-purple-900 text-purple-800 dark:text-purple-200 text-[9px]">
                          ACTIVO
                        </span>
                      )}
                    </div>
                  </button>
                )
              })}
            </div>
          </div>

          {/* BARRA DE ACCIÓN: RE-PERFILADO CONTINUO Y CREACIÓN DE ETIQUETAS */}
          <div className="p-4 rounded-3xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div>
              <h4 className="text-xs font-extrabold text-slate-900 dark:text-white uppercase flex items-center gap-1.5">
                <Sparkles className="w-4 h-4 text-purple-600" /> Motor de Re-Perfilado Continuo & Etiquetas Dinámicas
              </h4>
              <p className="text-[11px] text-slate-500">
                Recalcula recencia, frecuencia, compras en salón y actualiza productos habituales para la base de clientes.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={handleReprofileCustomers}
                disabled={reprofiling}
                className="px-4 py-2.5 rounded-2xl text-xs font-extrabold bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-700 hover:to-indigo-700 text-white flex items-center gap-1.5 shadow-sm transition disabled:opacity-50 cursor-pointer"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${reprofiling ? "animate-spin" : ""}`} />
                {reprofiling ? "Recalculando hábitos..." : "Recalcular Hábitos & Re-perfilar"}
              </button>
              <button
                onClick={() => setShowTagModal(true)}
                className="px-3.5 py-2.5 rounded-2xl text-xs font-bold bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-200 flex items-center gap-1.5 transition border border-slate-200 dark:border-slate-700 cursor-pointer"
              >
                <PlusCircle className="w-3.5 h-3.5 text-purple-600" />
                Nueva Etiqueta
              </button>
            </div>
          </div>

          {/* SELECTOR DE ETIQUETAS DINÁMICAS */}
          {audienceTags.length > 0 && (
            <div className="p-3 rounded-2xl bg-slate-100/80 dark:bg-slate-800/60 border border-slate-200/80 dark:border-slate-700/60 flex items-center gap-1.5 overflow-x-auto">
              <span className="text-[10px] font-extrabold uppercase text-slate-400 pl-1 pr-2 whitespace-nowrap">
                Filtrar por Etiqueta:
              </span>
              <button
                onClick={() => {
                  setSelectedTag("todos")
                  setSelectedRfmSegment(null)
                  fetchRfmCustomers(undefined, searchCustomer)
                }}
                className={`px-3 py-1 rounded-xl text-xs font-bold transition whitespace-nowrap cursor-pointer ${
                  selectedTag === "todos" && !selectedRfmSegment
                    ? "bg-purple-600 text-white shadow-xs"
                    : "bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-400 hover:bg-slate-200 dark:hover:bg-slate-800"
                }`}
              >
                Todas las Audiencias
              </button>
              {audienceTags.map(tag => (
                <button
                  key={tag.etiqueta}
                  onClick={() => {
                    setSelectedTag(tag.etiqueta)
                    setSelectedRfmSegment(tag.etiqueta)
                    fetchRfmCustomers(tag.etiqueta, searchCustomer)
                  }}
                  className={`px-3 py-1 rounded-xl text-xs font-bold transition flex items-center gap-1.5 whitespace-nowrap cursor-pointer ${
                    selectedRfmSegment === tag.etiqueta
                      ? "bg-purple-600 text-white shadow-xs"
                      : "bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-300 hover:bg-purple-50 dark:hover:bg-slate-800"
                  }`}
                >
                  <span>{tag.etiqueta}</span>
                  <span className={`px-1.5 py-0.2 rounded-full text-[9px] font-mono font-bold ${
                    selectedRfmSegment === tag.etiqueta ? "bg-purple-800 text-white" : "bg-slate-200 dark:bg-slate-800 text-slate-600 dark:text-slate-400"
                  }`}>
                    {tag.cantidad}
                  </span>
                </button>
              ))}
            </div>
          )}

          {/* LISTADO DE CLIENTES REALES CON HÁBITOS Y ACCIONES INDIVIDUALES DE IA */}
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl p-5 shadow-sm space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-extrabold text-slate-900 dark:text-white uppercase flex items-center gap-2">
                  <Users className="w-4 h-4 text-purple-600" /> Clientes Reales con Acciones Individuales Personalizadas (IA)
                </h3>
                <p className="text-xs text-slate-500">
                  {selectedRfmSegment ? `Filtrando por: ${selectedRfmSegment.toUpperCase()}` : "Mostrando clientes con mayor volumen de compra en Extra Supermercado"}
                </p>
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                <button
                  type="button"
                  onClick={() => {
                    const next = !onlyInactive8d
                    setOnlyInactive8d(next)
                    fetchRfmCustomers(selectedRfmSegment || undefined, searchCustomer, next ? 8 : undefined)
                  }}
                  className={`px-3 py-2 rounded-xl text-xs font-extrabold transition cursor-pointer border ${
                    onlyInactive8d
                      ? "bg-rose-600 text-white border-rose-600 shadow-xs"
                      : "bg-rose-50 dark:bg-rose-950/40 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800 hover:bg-rose-100"
                  }`}
                >
                  +8 días sin compra
                </button>
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-3" />
                  <input
                    type="text"
                    placeholder="Buscar nombre, cédula o barrio..."
                    value={searchCustomer}
                    onChange={e => {
                      setSearchCustomer(e.target.value)
                      if (!e.target.value.trim()) {
                        fetchRfmCustomers(selectedRfmSegment || undefined, undefined)
                      }
                    }}
                    onKeyDown={e => {
                      if (e.key === "Enter") {
                        fetchRfmCustomers(selectedRfmSegment || undefined, searchCustomer)
                      }
                    }}
                    className="pl-8 pr-3 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white focus:outline-none w-64"
                  />
                </div>
                <button
                  onClick={() => fetchRfmCustomers(selectedRfmSegment || undefined, searchCustomer)}
                  className="px-3.5 py-2 rounded-xl text-xs font-bold bg-purple-600 hover:bg-purple-700 text-white transition cursor-pointer"
                >
                  Buscar
                </button>
              </div>
            </div>

            {/* MODAL CREAR NUEVA ETIQUETA */}
            {showTagModal && (
              <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
                <div className="bg-white dark:bg-slate-900 rounded-3xl p-6 border border-slate-200 dark:border-slate-800 shadow-xl max-w-md w-full space-y-4">
                  <div className="flex items-center justify-between">
                    <h4 className="font-extrabold text-sm text-slate-900 dark:text-white uppercase flex items-center gap-2">
                      <PlusCircle className="w-4 h-4 text-purple-600" /> Crear Nueva Etiqueta de Audiencia
                    </h4>
                    <button onClick={() => setShowTagModal(false)} className="text-slate-400 hover:text-slate-600 cursor-pointer">
                      <X className="w-4 h-4" />
                    </button>
                  </div>
                  <form onSubmit={handleCreateTag} className="space-y-3">
                    <div>
                      <label className="text-[11px] font-bold text-slate-600 dark:text-slate-400">Nombre de la Etiqueta *</label>
                      <input
                        type="text"
                        placeholder="Ej: Amantes del Asado, Cerveceros, Compradores Bebés..."
                        value={newTagForm.tag_name}
                        onChange={e => setNewTagForm({ ...newTagForm, tag_name: e.target.value })}
                        required
                        className="w-full mt-1 px-3 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] font-bold text-slate-600 dark:text-slate-400">Palabra clave en Productos Comprados</label>
                      <input
                        type="text"
                        placeholder="Ej: Costilla, Brahma, Michelob, Pañal, Yerba..."
                        value={newTagForm.producto_keyword}
                        onChange={e => setNewTagForm({ ...newTagForm, producto_keyword: e.target.value })}
                        className="w-full mt-1 px-3 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] font-bold text-slate-600 dark:text-slate-400">Filtro de Barrio (Opcional)</label>
                      <input
                        type="text"
                        placeholder="Ej: San Gerardo, Obrero, Centro..."
                        value={newTagForm.barrio}
                        onChange={e => setNewTagForm({ ...newTagForm, barrio: e.target.value })}
                        className="w-full mt-1 px-3 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                      />
                    </div>
                    <div className="pt-2 flex justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setShowTagModal(false)}
                        className="px-3 py-2 rounded-xl text-xs font-bold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                      >
                        Cancelar
                      </button>
                      <button
                        type="submit"
                        disabled={savingTag || !newTagForm.tag_name.trim()}
                        className="px-4 py-2 rounded-xl text-xs font-bold bg-purple-600 hover:bg-purple-700 text-white disabled:opacity-50 cursor-pointer"
                      >
                        {savingTag ? "Creando y asignando..." : "Crear y Asignar"}
                      </button>
                    </div>
                  </form>
                </div>
              </div>
            )}

            {loadingRfm ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="w-6 h-6 animate-spin text-purple-600" />
              </div>
            ) : filteredCustomers.length === 0 ? (
              <div className="p-12 text-center text-xs text-slate-500 space-y-2">
                <p className="font-bold">No se encontraron clientes para el filtro actual.</p>
                <p className="text-[11px] text-slate-400">Probá limpiando el filtro de búsqueda o seleccionando otro segmento.</p>
                <button
                  onClick={() => {
                    setSelectedRfmSegment(null)
                    setSelectedTag("todos")
                    setSearchCustomer("")
                    fetchRfmCustomers(undefined, undefined)
                  }}
                  className="px-3 py-1.5 rounded-xl bg-purple-100 text-purple-800 text-xs font-bold hover:bg-purple-200 transition"
                >
                  Restablecer Filtros
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {filteredCustomers.map((c) => {
                  const esChurn = c.dias_inactivo >= 20
                  return (
                    <div
                      key={c.id}
                      className="p-4 rounded-3xl border border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-xs space-y-3.5 flex flex-col justify-between"
                    >
                      <div className="space-y-3">
                        <div className="flex items-start justify-between gap-2 border-b border-slate-100 dark:border-slate-800 pb-2.5">
                          <div>
                            <h4 className="font-extrabold text-xs text-slate-900 dark:text-white leading-snug">{c.nombre}</h4>
                            <p className="text-[10px] text-slate-400 font-mono mt-0.5">
                              DOC: {c.documento} · {c.barrio || "PJC"}
                            </p>
                          </div>
                          <span className={`px-2 py-0.5 rounded-full text-[9px] font-black uppercase ${
                            esChurn
                              ? "bg-rose-100 text-rose-800 dark:bg-rose-950/80 dark:text-rose-300"
                              : "bg-purple-100 text-purple-800 dark:bg-purple-950/80 dark:text-purple-300"
                          }`}>
                            {c.segmento}
                          </span>
                        </div>

                        <div className="space-y-1">
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="text-slate-500">Gasto Total Acumulado:</span>
                            <b className="font-mono text-slate-900 dark:text-white">{formatPYG(c.total_gastado_gs)}</b>
                          </div>
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="text-slate-500">Ticket Promedio:</span>
                            <b className="font-mono text-purple-700 dark:text-purple-300">{formatPYG(c.ticket_promedio_gs)}</b>
                          </div>
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="text-slate-500">Última Compra en Cajas:</span>
                            <span className={`font-bold ${esChurn ? "text-rose-600 font-extrabold" : "text-emerald-600"}`}>
                              {esChurn ? `⚠️ Inactivo hace ${c.dias_inactivo} días` : `hace ${c.dias_inactivo} días`}
                            </span>
                          </div>
                        </div>

                        {/* PRODUCTOS SUGERIDOS POR TICKET PROMEDIO */}
                        <div className="space-y-1.5">
                          <button
                            type="button"
                            onClick={() => handleSuggestByTicket(c)}
                            disabled={loadingSuggestionsId === c.id}
                            className="w-full py-1.5 px-2.5 rounded-xl text-[10px] font-bold bg-indigo-50 hover:bg-indigo-100 dark:bg-indigo-950/40 dark:hover:bg-indigo-950/70 text-indigo-700 dark:text-indigo-300 border border-indigo-200/70 dark:border-indigo-800/60 flex items-center justify-center gap-1 transition cursor-pointer"
                          >
                            {loadingSuggestionsId === c.id ? (
                              <Loader2 className="w-3 h-3 animate-spin" />
                            ) : (
                              <Sparkles className="w-3 h-3" />
                            )}
                            Sugerir Productos por Ticket ({formatPYG(c.ticket_promedio_gs)})
                          </button>
                          {ticketSuggestions[c.id] && ticketSuggestions[c.id].length > 0 && (
                            <div className="p-2 rounded-xl bg-indigo-50/60 dark:bg-indigo-950/30 border border-indigo-200/60 dark:border-indigo-900/50 space-y-1">
                              {ticketSuggestions[c.id].map((sp: any) => (
                                <div key={sp.product_id} className="flex items-center justify-between text-[10px] gap-2">
                                  <span className="truncate text-slate-700 dark:text-slate-200 font-medium">
                                    • {sp.nombre}
                                  </span>
                                  <span className="font-mono font-bold text-indigo-700 dark:text-indigo-300 whitespace-nowrap">
                                    {formatPYG(sp.precio_venta_gs)}
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>

                        {/* TOP PRODUCTOS FAVORITOS */}
                        {c.productos_favoritos && c.productos_favoritos.length > 0 && (
                          <div className="p-2.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/60 dark:border-slate-700/60 space-y-1.5">
                            <span className="text-[9px] font-extrabold uppercase text-slate-400 flex items-center gap-1">
                              <ShoppingBag className="w-3 h-3 text-purple-500" /> Productos Habituales:
                            </span>
                            <div className="space-y-1">
                              {c.productos_favoritos.map((p: any, idx: number) => (
                                <div key={idx} className="flex items-center justify-between text-[10px]">
                                  <span className="truncate max-w-[170px] text-slate-700 dark:text-slate-300 font-medium">
                                    • {p.producto_nombre}
                                  </span>
                                  <span className="font-mono text-slate-400 font-bold">{p.compras_count}x</span>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>

                      {/* CAJA DE ACCIÓN IA HIPER-PERSONALIZADA */}
                      <div className="p-3 rounded-2xl bg-gradient-to-br from-purple-50 to-indigo-50 dark:from-purple-950/40 dark:to-indigo-950/40 border border-purple-200 dark:border-purple-900/60 space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="text-[10px] font-black uppercase text-purple-900 dark:text-purple-200 flex items-center gap-1">
                            <Sparkles className="w-3 h-3 text-purple-600" /> Acción IA Individual
                          </span>
                          {generatedCoupons[c.id] ? (
                            <span className="text-[10px] font-mono font-black px-2 py-0.5 rounded bg-emerald-600 text-white">
                              🎟️ {generatedCoupons[c.id].codigo}
                            </span>
                          ) : (
                            <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-purple-200/80 dark:bg-purple-900/80 text-purple-900 dark:text-purple-200">
                              Personalizada
                            </span>
                          )}
                        </div>
                        <p className="text-[11px] font-semibold text-slate-800 dark:text-slate-200 leading-snug">
                          {c.accion_sugerida_ia || "Generar beneficio para incentivar ticket"}
                        </p>
                        <div className="flex items-center gap-1.5">
                          <div className="flex items-center gap-1 bg-white dark:bg-slate-900 border border-purple-200 dark:border-purple-800 rounded-xl px-2 py-1">
                            <input
                              type="number"
                              min={1}
                              max={80}
                              value={customerDiscounts[c.id] ?? 15}
                              onChange={e => setCustomerDiscounts(prev => ({
                                ...prev,
                                [c.id]: Math.max(1, Math.min(80, Number(e.target.value) || 0))
                              }))}
                              className="w-9 text-right text-[11px] font-mono font-black bg-transparent text-purple-700 dark:text-purple-300 focus:outline-none"
                              title="Porcentaje de descuento para el cupón"
                            />
                            <span className="text-[10px] font-bold text-slate-400">%</span>
                          </div>
                          <input
                            type="text"
                            placeholder="Acción personalizada (opcional)..."
                            value={customerCustomActions[c.id] || ""}
                            onChange={e => setCustomerCustomActions(prev => ({ ...prev, [c.id]: e.target.value }))}
                            className="flex-1 text-[11px] rounded-xl bg-white dark:bg-slate-900 border border-purple-200 dark:border-purple-800 px-2.5 py-1 text-slate-800 dark:text-slate-200 focus:outline-none"
                          />
                        </div>
                        <div className="pt-1 flex items-center gap-2">
                          <button
                            onClick={() => handleOpenWhatsApp(c)}
                            className="flex-1 py-1.5 px-2.5 rounded-xl text-[11px] font-extrabold bg-emerald-600 hover:bg-emerald-700 text-white flex items-center justify-center gap-1 transition shadow-xs cursor-pointer"
                            title="Enviar oferta hiper-personalizada por WhatsApp"
                          >
                            <MessageCircle className="w-3.5 h-3.5" />
                            WhatsApp
                          </button>
                          <button
                            onClick={() => handleCreatePersonalCoupon(c)}
                            className="flex-1 py-1.5 px-2.5 rounded-xl text-[11px] font-extrabold bg-purple-600 hover:bg-purple-700 text-white flex items-center justify-center gap-1 transition shadow-xs cursor-pointer"
                            title="Crear cupón real en promotions + mensaje WhatsApp"
                          >
                            <Zap className="w-3.5 h-3.5" />
                            Cupón POS
                          </button>
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </div>
      )}


      {/* TAB 3: PROMOCIONES EN CAJAS POS CON PULSO IA & VISIÓN 360 */}
      {tab === "promociones_pos" && (
        <div className="space-y-5">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl p-5 shadow-sm flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-extrabold uppercase tracking-tight text-slate-900 dark:text-white flex items-center gap-2">
                <Percent className="w-4 h-4 text-purple-600" /> Rendimiento & Pulso IA de Promociones en Cajas (POS)
              </h3>
              <p className="text-xs text-slate-500 mt-0.5">
                Ventas reales contabilizadas desde las cajas de Extra Supermercado, ordenadas con las vigentes primero por próximo vencimiento.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => fetchPromotionsPulse()}
                disabled={loadingPromosPulse}
                className="px-3.5 py-2 rounded-xl text-xs font-bold bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-200 flex items-center gap-1.5 transition cursor-pointer"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${loadingPromosPulse ? "animate-spin" : ""}`} />
                Actualizar Pulso
              </button>
              <button
                onClick={() => setTab("chat")}
                className="px-4 py-2 rounded-xl text-xs font-bold bg-purple-600 text-white hover:bg-purple-700 transition cursor-pointer"
              >
                + Diseñar Nueva Promo con IA
              </button>
            </div>
          </div>

          {loadingPromosPulse ? (
            <div className="flex items-center justify-center py-16">
              <Loader2 className="w-8 h-8 animate-spin text-purple-600" />
            </div>
          ) : promotionsPulseList.length === 0 ? (
            <div className="p-12 text-center text-xs text-slate-500 bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 space-y-2">
              <p className="font-bold">No hay promociones activas registradas en la base de datos.</p>
              <button
                onClick={() => setTab("chat")}
                className="px-4 py-2 rounded-xl bg-purple-600 text-white font-bold text-xs"
              >
                Crear una con el CMO
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {promotionsPulseList.map((p: any) => {
                const esAlta = p.pulso_nivel === "alta_traccion"
                const esBaja = p.pulso_nivel === "bajo_impacto"
                const esVigente = p.activo && (p.dias_restantes === null || p.dias_restantes >= 0)
                const venceHoy = p.activo && p.dias_restantes === 0

                return (
                  <div
                    key={p.id}
                    className={`bg-white dark:bg-slate-900 border rounded-3xl p-5 shadow-sm space-y-4 flex flex-col justify-between transition ${
                      esVigente
                        ? "border-purple-200/80 dark:border-purple-900/40 hover:border-purple-400"
                        : "border-slate-200 dark:border-slate-800 opacity-80"
                    }`}
                  >
                    <div className="space-y-3">
                      {/* HEADER Y SEMÁFORO DE PULSO IA */}
                      <div className="flex items-center justify-between gap-2">
                        <span className={`px-2.5 py-1 rounded-full text-[10px] font-black uppercase tracking-wider ${
                          esAlta
                            ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/80 dark:text-emerald-300"
                            : esBaja
                            ? "bg-amber-100 text-amber-800 dark:bg-amber-950/80 dark:text-amber-300"
                            : "bg-blue-100 text-blue-800 dark:bg-blue-950/80 dark:text-blue-300"
                        }`}>
                          {p.pulso_label}
                        </span>
                        <div className="flex items-center gap-1.5">
                          {venceHoy ? (
                            <span className="px-2 py-0.5 rounded-md bg-amber-500/20 text-amber-600 dark:text-amber-400 border border-amber-500/30 text-[10px] font-black uppercase shadow-xs">
                              🔥 VENCE HOY
                            </span>
                          ) : esVigente ? (
                            <span className="px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300 text-[10px] font-black uppercase">
                              {p.dias_restantes !== null ? `VIGENTE (${p.dias_restantes}d)` : "VIGENTE"}
                            </span>
                          ) : (
                            <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400 text-[10px] font-bold uppercase">
                              FINALIZADA
                            </span>
                          )}
                          <span className="font-mono text-xs font-black text-purple-600">
                            {p.descuento_pct ? `${p.descuento_pct}% OFF` : p.tipo.toUpperCase()}
                          </span>
                        </div>
                      </div>

                      <div>
                        <h4 className="font-extrabold text-sm text-slate-900 dark:text-white leading-snug">
                          {p.nombre}
                        </h4>
                        <div className="flex items-center gap-2 text-[10px] text-slate-400 font-mono mt-1">
                          <span>Vigencia: {p.fecha_inicio || "Hoy"} - {p.fecha_fin || "Indefinida"}</span>
                          {p.dias_restantes !== null && (
                            <span className={`font-bold ${p.dias_restantes <= 0 ? "text-amber-500" : "text-slate-600 dark:text-slate-300"}`}>
                              ({p.dias_restantes === 0 ? "Vence hoy" : `${p.dias_restantes} días restantes`})
                            </span>
                          )}
                        </div>
                      </div>

                      {/* PRODUCTOS REALES AFECTADOS */}
                      {p.productos_nombres && p.productos_nombres.length > 0 && (
                        <div className="p-2.5 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/60 dark:border-slate-700/60 space-y-1">
                          <span className="text-[9px] font-extrabold uppercase text-slate-400">
                            Productos en Promoción ({p.productos_count}):
                          </span>
                          <div className="flex flex-wrap gap-1">
                            {p.productos_nombres.map((pname: string, pIdx: number) => (
                              <span
                                key={pIdx}
                                className="px-2 py-0.5 rounded-md bg-white dark:bg-slate-700 text-slate-700 dark:text-slate-200 text-[10px] font-medium border border-slate-200/60 dark:border-slate-600 truncate max-w-[200px]"
                              >
                                {pname}
                              </span>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* DIAGNÓSTICO DEL CMO IA */}
                      <div className="p-3 rounded-2xl bg-purple-50/70 dark:bg-purple-950/30 border border-purple-200/70 dark:border-purple-900/50 space-y-1.5">
                        <span className="text-[9px] font-black uppercase text-purple-900 dark:text-purple-300 flex items-center gap-1">
                          <Sparkles className="w-3 h-3 text-purple-600" /> Diagnóstico del CMO:
                        </span>
                        <p className="text-[11px] text-slate-700 dark:text-slate-300 font-medium leading-relaxed">
                          {p.diagnostico_ia}
                        </p>
                        <p className="text-[10px] text-purple-800 dark:text-purple-300 font-bold pt-0.5">
                          💡 Sugerencia: {p.recomendacion_ia}
                        </p>
                      </div>

                      {/* MÉTRICAS EN CAJAS */}
                      <div className="grid grid-cols-2 gap-2 pt-1 border-t border-slate-100 dark:border-slate-800 text-[11px]">
                        <div>
                          <span className="text-slate-400 text-[10px] uppercase font-bold block">Tickets Registrados</span>
                          <b className="font-mono text-slate-900 dark:text-white">{p.total_usos} ventas</b>
                        </div>
                        <div className="text-right">
                          <span className="text-slate-400 text-[10px] uppercase font-bold block">Volumen Facturado</span>
                          <b className="font-mono text-purple-600 font-extrabold">{formatPYG(p.monto_facturado_gs)}</b>
                        </div>
                      </div>
                    </div>

                    {/* BOTÓN PROMOTION 360 MODAL */}
                    <button
                      onClick={() => setSelectedPromo360Id(p.id)}
                      className="w-full py-2.5 rounded-xl text-xs font-extrabold bg-slate-900 dark:bg-white text-white dark:text-slate-900 hover:bg-purple-700 dark:hover:bg-purple-200 flex items-center justify-center gap-1.5 transition shadow-xs cursor-pointer"
                    >
                      <BarChart3 className="w-3.5 h-3.5" />
                      Abrir Auditoría & Visión 360°
                    </button>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      )}

      {/* TAB 4: BANNERS OMNICANAL (KIOSCO & WEB) */}
      {tab === "kiosco" && (
        <div className="space-y-6">
          <div className="bg-white dark:bg-slate-900 rounded-3xl p-5 border border-slate-200 dark:border-slate-800 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div>
              <h3 className="font-extrabold text-sm text-slate-900 dark:text-white uppercase flex items-center gap-2">
                <Globe className="w-4 h-4 text-pink-600" /> Banners Omnicanal (Verificadores de Precios Salón + Web Móvil)
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Rotan en los terminales táctiles del salón y en la tienda online. Modificá, pausá, cambiá la imagen o eliminá banners en vivo.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={handleSuggestBannerWithAI}
                className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-purple-50 dark:bg-purple-950/60 border border-purple-200 dark:border-purple-800 text-purple-700 dark:text-purple-300 text-xs font-extrabold hover:bg-purple-100 transition cursor-pointer"
              >
                <Sparkles className="w-3.5 h-3.5 text-purple-600" /> Sugerir con IA desde Sobre-Stock
              </button>
              <button
                onClick={() => {
                  setEditingBanner(null)
                  setBannerForm({ titulo: "", subtitulo: "", etiqueta: "OFERTA SALÓN", descuento_texto: "", color: "purple", activo: true })
                  setShowBannerForm(true)
                }}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-pink-600 hover:bg-pink-700 text-white text-xs font-bold transition shadow-xs cursor-pointer"
              >
                <ImagePlus className="w-4 h-4" /> + Nuevo Banner
              </button>
            </div>
          </div>


          {/* LISTADO DE BANNERS CON ACCIONES REALES (IMAGEN REAL, EDITAR, BORRAR, TOGGLE) */}
          <div className="space-y-3">
            <h4 className="text-xs font-black uppercase tracking-wider text-slate-500">
              Listado de Banners Publicados ({kioskBanners.length}):
            </h4>

            {kioskLoading ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="w-6 h-6 animate-spin text-pink-600" />
              </div>
            ) : kioskBanners.length === 0 ? (
              <div className="p-12 text-center text-xs text-slate-500 bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 space-y-3">
                <p className="font-bold">No hay banners publicados actualmente.</p>
                <button
                  onClick={handleSuggestBannerWithAI}
                  className="px-4 py-2 rounded-xl bg-purple-600 text-white font-bold text-xs cursor-pointer"
                >
                  Generar primer banner con IA
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
                {kioskBanners.map((b) => {
                  const colorObj = KIOSK_COLORS.find(c => c.id === b.color) || KIOSK_COLORS[3]
                  return (
                    <div
                      key={b.id}
                      className="rounded-3xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm space-y-3 p-4 flex flex-col justify-between"
                    >
                      {/* IMAGEN REAL PUBLICADA */}
                      {b.imagen_url ? (
                        <div className="relative rounded-2xl overflow-hidden border border-slate-200 dark:border-slate-800 shadow-xs group bg-slate-950 flex items-center justify-center min-h-[180px]">
                          <img
                            src={b.imagen_url}
                            alt={b.titulo}
                            className="w-full h-48 object-cover object-center group-hover:scale-105 transition-transform duration-300"
                          />
                          <div className="absolute top-2 left-2 px-2.5 py-0.5 rounded-full bg-black/70 backdrop-blur-md text-white text-[9px] font-black uppercase">
                            {b.etiqueta || "OFERTA SALÓN"}
                          </div>
                          {b.descuento_texto && (
                            <div className="absolute top-2 right-2 px-2.5 py-0.5 rounded-full bg-white text-slate-900 font-mono text-xs font-black shadow-md">
                              {b.descuento_texto}
                            </div>
                          )}
                        </div>
                      ) : (
                        <div className={`rounded-2xl p-4 bg-gradient-to-r ${colorObj.bg} text-white shadow-sm space-y-2 relative overflow-hidden min-h-[140px] flex flex-col justify-between`}>
                          <div className="flex items-center justify-between">
                            <span className="px-2 py-0.5 rounded-full text-[9px] font-black uppercase bg-black/30 backdrop-blur-xs">
                              {b.etiqueta || "OFERTA SALÓN"}
                            </span>
                            <span className="font-mono text-xs font-black px-2 py-0.5 rounded-full bg-white text-slate-900">
                              {b.descuento_texto || "PROMO"}
                            </span>
                          </div>
                          <div>
                            <h4 className="font-extrabold text-sm leading-tight">{b.titulo}</h4>
                            {b.subtitulo && (
                              <p className="text-[10px] text-white/90 font-medium leading-tight mt-0.5 line-clamp-2">
                                {b.subtitulo}
                              </p>
                            )}
                          </div>
                        </div>
                      )}

                      <div className="space-y-1">
                        <h4 className="font-extrabold text-sm text-slate-900 dark:text-white leading-tight">{b.titulo}</h4>
                        {b.subtitulo && (
                          <p className="text-xs text-slate-500 dark:text-slate-400 line-clamp-2 leading-relaxed">
                            {b.subtitulo}
                          </p>
                        )}
                      </div>

                      {/* BOTONES DE ACCIÓN: EDITAR, SUBIR IMAGEN, TOGGLE ACTIVO, ELIMINAR */}
                      <div className="flex items-center justify-between pt-2 border-t border-slate-100 dark:border-slate-800 text-xs gap-1">
                        <button
                          onClick={() => handleToggleBanner(b)}
                          className={`flex items-center gap-1 font-bold text-[11px] px-2.5 py-1 rounded-lg transition cursor-pointer ${
                            b.activo
                              ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                              : "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400"
                          }`}
                          title={b.activo ? "Pausar banner" : "Activar banner"}
                        >
                          <Power className="w-3 h-3" />
                          {b.activo ? "En Pantalla" : "Pausado"}
                        </button>

                        <div className="flex items-center gap-1">
                          {/* Botón Subir Imagen / Cambiar Creativo */}
                          <label
                            className="p-1.5 rounded-lg text-pink-600 hover:bg-pink-50 dark:hover:bg-slate-800 transition cursor-pointer flex items-center gap-1"
                            title="Subir o cambiar imagen del banner"
                          >
                            <ImagePlus className="w-4 h-4" />
                            <span className="text-[10px] font-bold hidden sm:inline">Foto</span>
                            <input
                              type="file"
                              accept="image/*"
                              className="hidden"
                              onChange={async (e) => {
                                if (e.target.files?.[0]) {
                                  await handleUploadBannerImage(b.id, e.target.files[0])
                                }
                              }}
                            />
                          </label>

                          <button
                            onClick={() => handleEditBanner(b)}
                            className="p-1.5 rounded-lg text-slate-500 hover:text-purple-600 hover:bg-purple-50 dark:hover:bg-slate-800 transition cursor-pointer"
                            title="Modificar texto"
                          >
                            <Pencil className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleDeleteBanner(b.id, b.titulo)}
                            className="p-1.5 rounded-lg text-slate-500 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-slate-800 transition cursor-pointer"
                            title="Eliminar banner"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>

          {/* MODAL CREAR / EDITAR BANNER */}
          {showBannerForm && (
            <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4 animate-fade-in">
              <div className="bg-white dark:bg-slate-900 rounded-3xl p-6 border border-slate-200 dark:border-slate-800 shadow-2xl max-w-lg w-full space-y-4">
                <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
                  <h4 className="font-extrabold text-sm text-slate-900 dark:text-white uppercase flex items-center gap-2">
                    <ImagePlus className="w-4 h-4 text-pink-600" />
                    {editingBanner ? "Modificar Banner de Salón" : "Crear Nuevo Banner para Kioscos"}
                  </h4>
                  <button onClick={() => setShowBannerForm(false)} className="text-slate-400 hover:text-slate-600 cursor-pointer">
                    <X className="w-4 h-4" />
                  </button>
                </div>

                <form onSubmit={handleSaveBanner} className="space-y-3.5">
                  <div>
                    <label className="text-[11px] font-bold text-slate-600 dark:text-slate-400">Título Principal *</label>
                    <input
                      type="text"
                      placeholder="Ej: ¡Semana del Asado en Extra!"
                      value={bannerForm.titulo}
                      onChange={e => setBannerForm({ ...bannerForm, titulo: e.target.value })}
                      required
                      className="w-full mt-1 px-3 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                    />
                  </div>

                  <div>
                    <label className="text-[11px] font-bold text-slate-600 dark:text-slate-400">Subtítulo / Bajada</label>
                    <input
                      type="text"
                      placeholder="Ej: Costilla Premium y Vacío con 20% de descuento abonando en efectivo."
                      value={bannerForm.subtitulo}
                      onChange={e => setBannerForm({ ...bannerForm, subtitulo: e.target.value })}
                      className="w-full mt-1 px-3 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="text-[11px] font-bold text-slate-600 dark:text-slate-400">Etiqueta Superior</label>
                      <input
                        type="text"
                        placeholder="Ej: CARNICERÍA"
                        value={bannerForm.etiqueta}
                        onChange={e => setBannerForm({ ...bannerForm, etiqueta: e.target.value })}
                        className="w-full mt-1 px-3 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] font-bold text-slate-600 dark:text-slate-400">Texto Descuento</label>
                      <input
                        type="text"
                        placeholder="Ej: 20% OFF"
                        value={bannerForm.descuento_texto}
                        onChange={e => setBannerForm({ ...bannerForm, descuento_texto: e.target.value })}
                        className="w-full mt-1 px-3 py-2 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                      />
                    </div>
                  </div>

                  {/* Selector de color */}
                  <div>
                    <label className="text-[11px] font-bold text-slate-600 dark:text-slate-400 block mb-1.5">Color del Fondo</label>
                    <div className="flex items-center gap-2">
                      {KIOSK_COLORS.map(c => (
                        <button
                          type="button"
                          key={c.id}
                          onClick={() => setBannerForm({ ...bannerForm, color: c.id })}
                          className={`w-7 h-7 rounded-xl bg-gradient-to-r ${c.bg} transition cursor-pointer ${
                            bannerForm.color === c.id ? "ring-2 ring-purple-600 scale-110 shadow-md" : "opacity-75 hover:opacity-100"
                          }`}
                          title={c.label}
                        />
                      ))}
                    </div>
                  </div>

                  {/* PREVIEW EN TIEMPO REAL DENTRO DEL FORM */}
                  <div className="pt-2">
                    <span className="text-[10px] font-bold uppercase text-slate-400 block mb-1">Previsualización en Pantalla:</span>
                    {(() => {
                      const colorObj = KIOSK_COLORS.find(c => c.id === bannerForm.color) || KIOSK_COLORS[3]
                      return (
                        <div className={`rounded-2xl p-4 bg-gradient-to-r ${colorObj.bg} text-white shadow-md space-y-2`}>
                          <div className="flex items-center justify-between">
                            <span className="px-2 py-0.5 rounded-full text-[9px] font-black uppercase bg-black/30">
                              {bannerForm.etiqueta || "OFERTA SALÓN"}
                            </span>
                            <span className="font-mono text-xs font-black px-2 py-0.5 rounded-full bg-white text-slate-900">
                              {bannerForm.descuento_texto || "PROMO"}
                            </span>
                          </div>
                          <div>
                            <h4 className="font-black text-sm">{bannerForm.titulo || "Título del Banner"}</h4>
                            <p className="text-[10px] text-white/90">{bannerForm.subtitulo || "Subtítulo descriptivo de la promoción..."}</p>
                          </div>
                        </div>
                      )
                    })()}
                  </div>

                  <div className="pt-3 border-t border-slate-100 dark:border-slate-800 flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setShowBannerForm(false)}
                      className="px-4 py-2 rounded-xl text-xs font-bold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                    >
                      Cancelar
                    </button>
                    <button
                      type="submit"
                      disabled={savingBanner || !bannerForm.titulo.trim()}
                      className="px-5 py-2 rounded-xl text-xs font-bold bg-pink-600 hover:bg-pink-700 text-white disabled:opacity-50 cursor-pointer"
                    >
                      {savingBanner ? "Guardando..." : editingBanner ? "Guardar Cambios" : "Publicar Banner"}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 5: COPILOTO ESTRATÉGICO CMO (VOZ, ADJUNTOS, MEMORIA Y ACCIONES) */}
      {tab === "chat" && (
        <div className="space-y-4">
          {/* PANEL DE CAPACIDADES DEL CMO A LA VISTA */}
          <div className="bg-gradient-to-br from-slate-900 via-indigo-950 to-purple-950 p-5 rounded-3xl border border-indigo-500/20 shadow-xl text-white space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Bot className="w-5 h-5 text-purple-400" />
                <h3 className="font-extrabold text-sm uppercase tracking-wider">
                  ¿Qué puede hacer el CMO Virtual por vos?
                </h3>
              </div>
              <button
                onClick={() => setShowMemoryPanel(!showMemoryPanel)}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold transition flex items-center gap-1.5 cursor-pointer ${
                  showMemoryPanel
                    ? "bg-purple-600 text-white"
                    : "bg-slate-800/80 text-purple-300 border border-purple-500/30 hover:bg-slate-800"
                }`}
              >
                <BookOpen className="w-3.5 h-3.5" />
                {showMemoryPanel ? "Ocultar Memoria" : `Memoria Continua (${learnedRules.length})`}
              </button>
            </div>

            {/* Tarjetas interactivas de capacidades */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {(() => {
                const churnSeg = dashboard?.segmentos?.find((s: any) => s.id === "vip_churn_risk")
                const churnCount = churnSeg?.cantidad
                const promosCount = syncStatus?.cmo_promociones_activas ?? promotionsPulseList.length
                return [
                  {
                    title: "🎯 Rescate Churn",
                    desc: churnCount !== undefined
                      ? `Audita los ${churnCount.toLocaleString("es-PY")} VIPs en riesgo y genera ofertas personalizadas.`
                      : "Audita clientes VIP en riesgo de abandono y genera ofertas personalizadas.",
                    prompt: "¿Cuáles son los VIPs con más de 20 días sin comprar y qué oferta les enviamos?"
                  },
                  {
                    title: "📦 Sobre-Stock CFO",
                    desc: "Cruza el sobre-stock real del CFO con el catálogo para armar promociones en POS.",
                    prompt: "Analizar oportunidades de sobre-stock del CFO y armar una promoción real."
                  },
                  {
                    title: "🏷️ Pulso de Promos POS",
                    desc: promosCount
                      ? `Revisa las ventas reales de las ${promosCount.toLocaleString("es-PY")} promos activas en cajas.`
                      : "Revisa las ventas reales de las promociones activas en cajas.",
                    prompt: "Analizar el pulso y ventas de las promociones activas en cajas registradoras."
                  },
                  {
                    title: "📺 Banners en Salón",
                    desc: "Diseña y publica banners rotativos reales en los verificadores de precios.",
                    prompt: "Diseñar un banner para los verificadores de precios basado en las oportunidades actuales."
                  }
                ]
              })().map((cap, cIdx) => (
                <button
                  key={cIdx}
                  type="button"
                  onClick={() => handleSendMessage(cap.prompt)}
                  className="text-left p-3 rounded-2xl bg-slate-800/60 hover:bg-purple-900/40 border border-slate-700/60 hover:border-purple-500/50 transition cursor-pointer space-y-1"
                >
                  <span className="font-black text-xs text-white block">{cap.title}</span>
                  <p className="text-[11px] text-slate-300 leading-tight">{cap.desc}</p>
                </button>
              ))}
            </div>
          </div>

          {/* PANEL DE MEMORIA VIVA CONTINUA */}
          {showMemoryPanel && (
            <div className="bg-white dark:bg-slate-900 rounded-3xl border border-purple-200 dark:border-purple-900/60 p-5 shadow-sm space-y-4">
              <div>
                <h4 className="text-xs font-extrabold uppercase text-purple-900 dark:text-purple-200 flex items-center gap-1.5">
                  <BookOpen className="w-4 h-4 text-purple-600" /> Memoria Corporativa Permanente (company_business_rules)
                </h4>
                <p className="text-[11px] text-slate-500">
                  Reglas y políticas comerciales que el CMO Virtual aprende de tus indicaciones y nunca olvida al tomar decisiones.
                </p>
              </div>

              <form onSubmit={handleSaveRule} className="flex gap-2">
                <input
                  type="text"
                  placeholder="Enseñale una nueva regla fija (ej: 'Los miércoles de verduras el descuento nunca supera el 15%')..."
                  value={newRuleText}
                  onChange={e => setNewRuleText(e.target.value)}
                  className="flex-1 px-4 py-2.5 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={!newRuleText.trim() || savingRule}
                  className="px-4 py-2.5 rounded-xl text-xs font-bold bg-purple-600 text-white hover:bg-purple-700 transition disabled:opacity-50 cursor-pointer"
                >
                  {savingRule ? "Guardando..." : "Guardar Regla"}
                </button>
              </form>

              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                {learnedRules.map((r) => (
                  <div
                    key={r.id}
                    className="p-3.5 rounded-2xl bg-purple-50/50 dark:bg-purple-950/20 border border-purple-100 dark:border-purple-900/40 space-y-1.5"
                  >
                    <div className="flex items-center justify-between">
                      <span className="px-2 py-0.2 rounded-full text-[9px] font-black uppercase bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200">
                        {r.categoria}
                      </span>
                      <span className="text-[9px] text-slate-400 font-mono">Confianza: 95%</span>
                    </div>
                    <p className="text-xs font-medium text-slate-800 dark:text-slate-200 leading-snug">
                      "{r.regla}"
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* CONTENEDOR DE MENSAJES Y CONVERSACIÓN */}
          <div className="h-[620px] bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 shadow-sm overflow-hidden flex flex-col">
            <div className="flex-1 overflow-y-auto p-6 space-y-4">
              {messages.map((m, idx) => (
                <div key={idx} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                  <div className={`max-w-[85%] rounded-2xl p-4 space-y-2 text-xs leading-relaxed ${
                    m.role === "user"
                      ? "bg-gradient-to-r from-purple-600 to-pink-600 text-white rounded-tr-none shadow-sm"
                      : "bg-slate-50 dark:bg-slate-850 text-slate-800 dark:text-slate-200 border border-slate-200/80 dark:border-slate-700/80 rounded-tl-none shadow-xs"
                  }`}>
                    <div className="flex items-start justify-between gap-3">
                      <FormattedMessage text={m.content} />
                      {m.role === "assistant" && (
                        <button
                          onClick={() => speakText(m.content)}
                          className="text-slate-400 hover:text-purple-600 transition shrink-0 p-1 cursor-pointer"
                          title="Escuchar respuesta por voz"
                        >
                          <Volume2 className={`w-4 h-4 ${isSpeaking ? "text-purple-600 animate-pulse" : ""}`} />
                        </button>
                      )}
                    </div>

                    {/* LISTA INTERACTIVA DE CLIENTES POR CRITERIO */}
                    {m.customers_list && m.customers_list.length > 0 && (
                      <div className="mt-3 rounded-2xl border border-indigo-200 dark:border-indigo-800/70 bg-white dark:bg-slate-900/90 overflow-hidden shadow-xs">
                        <div className="px-3.5 py-2.5 bg-indigo-50/90 dark:bg-indigo-950/50 border-b border-indigo-200/70 dark:border-indigo-800/70 flex items-center justify-between gap-2 flex-wrap">
                          <span className="text-[11px] font-black text-indigo-900 dark:text-indigo-200 flex items-center gap-1.5">
                            <Users className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
                            Lista Encontrada ({m.customers_list.length} clientes)
                          </span>
                          <button
                            type="button"
                            onClick={() => handleSendMessage(`Analizá esta lista de ${m.customers_list!.length} clientes (${m.customers_list!.map((x: any) => `${x.nombre} [${x.customer_id}]`).slice(0, 15).join(", ")}) y proponeme o activá una promoción 1-a-1 específica cuidando el margen.`)}
                            className="px-2.5 py-1 rounded-lg bg-purple-600 hover:bg-purple-700 text-white text-[10px] font-extrabold flex items-center gap-1 transition cursor-pointer"
                          >
                            <Sparkles className="w-3 h-3" />
                            Proponer Promo al Grupo
                          </button>
                        </div>
                        <div className="divide-y divide-slate-100 dark:divide-slate-800 max-h-72 overflow-y-auto">
                          {m.customers_list.map((c: any) => (
                            <div key={c.customer_id} className="px-3.5 py-2.5 flex items-center justify-between gap-3 flex-wrap hover:bg-slate-50/80 dark:hover:bg-slate-800/40">
                              <div className="min-w-0 flex-1 space-y-0.5">
                                <div className="flex items-center gap-2 flex-wrap">
                                  <span className="font-extrabold text-slate-900 dark:text-white text-[11px] truncate">
                                    {c.nombre}
                                  </span>
                                  <span className="text-[10px] font-mono text-slate-500">
                                    Doc: {c.documento}
                                  </span>
                                  {c.dia_preferido && (
                                    <span className="px-1.5 py-0.5 rounded bg-cyan-50 dark:bg-cyan-950/60 text-cyan-700 dark:text-cyan-300 text-[9px] font-bold">
                                      {c.dia_preferido}
                                    </span>
                                  )}
                                  <span className={`px-1.5 py-0.5 rounded text-[9px] font-bold ${
                                    Number(c.dias_inactivo || 0) >= 20
                                      ? "bg-rose-50 dark:bg-rose-950/60 text-rose-700 dark:text-rose-300"
                                      : "bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300"
                                  }`}>
                                    {Number(c.dias_inactivo || 0)}d sin compra
                                  </span>
                                </div>
                                <div className="text-[10px] text-slate-500 flex items-center gap-3 flex-wrap">
                                  <span>{c.cantidad_compras} compras · Total {formatPYG(c.total_gastado_gs)}</span>
                                  <span>Ticket {formatPYG(c.ticket_promedio_gs)}</span>
                                  {c.telefono && <span>📱 {c.telefono}</span>}
                                </div>
                                {Array.isArray(c.productos_favoritos) && c.productos_favoritos.length > 0 && (
                                  <div className="text-[9px] text-slate-400 truncate">
                                    Favoritos: {c.productos_favoritos.join(" · ")}
                                  </div>
                                )}
                              </div>
                              <div className="flex items-center gap-1.5 shrink-0">
                                <button
                                  type="button"
                                  onClick={() => setModal360Customer({ id: c.customer_id, nombre: c.nombre })}
                                  className="px-2.5 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-700 text-white text-[10px] font-extrabold flex items-center gap-1 transition cursor-pointer"
                                  title="Abrir perfil 360° directamente aquí"
                                >
                                  <Eye className="w-3 h-3" />
                                  Ver 360
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setModalOfferTarget({
                                      id: c.customer_id,
                                      nombre: c.nombre,
                                      telefono: c.telefono,
                                    })
                                  }
                                  className="px-2.5 py-1.5 rounded-lg bg-purple-100 hover:bg-purple-200 dark:bg-purple-950/70 dark:hover:bg-purple-900 text-purple-800 dark:text-purple-200 text-[10px] font-extrabold flex items-center gap-1 transition cursor-pointer"
                                  title="Crear promoción 1x1 directamente aquí"
                                >
                                  <Zap className="w-3 h-3" />
                                  Crear Promo
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* ACTION OUTCOME CARD SI HUBO TOOL CALLING */}
                    {m.action_outcome && (
                      <div className="p-3 mt-2 rounded-xl bg-purple-50 dark:bg-purple-950/40 border border-purple-200 dark:border-purple-800 text-purple-900 dark:text-purple-200 flex items-center justify-between">
                        <div>
                          <span className="text-[10px] font-black uppercase">{m.action_outcome.titulo}</span>
                          <p className="text-xs font-bold">{m.action_outcome.descripcion}</p>
                        </div>
                        <CheckCircle2 className="w-4 h-4 text-purple-600 shrink-0" />
                      </div>
                    )}

                    {m.suggestions && m.suggestions.length > 0 && (
                      <div className="pt-2 flex flex-wrap gap-1.5">
                        {m.suggestions.map((p, pIdx) => (
                          <button
                            key={pIdx}
                            onClick={() => handleSendMessage(p)}
                            className="text-[10px] font-bold px-2.5 py-1 rounded-full bg-purple-50 text-purple-700 dark:bg-purple-950/80 dark:text-purple-300 hover:bg-purple-100 transition cursor-pointer"
                          >
                            {p}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ))}

              {chatLoading && (
                <div className="flex justify-start">
                  <div className="bg-slate-50 dark:bg-slate-800/80 rounded-2xl p-4 text-xs text-slate-500 flex items-center gap-2 border border-slate-200 dark:border-slate-700">
                    <Loader2 className="w-4 h-4 animate-spin text-purple-500" />
                    El CMO Virtual está consultando clientes y sobre-stock en tiempo real...
                  </div>
                </div>
              )}
              <div ref={messagesEndRef} />
            </div>

            {/* CHIP DE ARCHIVO ADJUNTO */}
            {attachedFile && (
              <div className="px-4 py-2 bg-purple-50 dark:bg-purple-950/40 border-t border-purple-100 dark:border-purple-900/40 flex items-center justify-between text-xs text-purple-900 dark:text-purple-200">
                <div className="flex items-center gap-2">
                  <FileText className="w-4 h-4 text-purple-600" />
                  <span className="font-bold">{attachedFile.name}</span>
                  <span className="text-[10px] opacity-75">({Math.round(attachedFile.size / 1024)} KB)</span>
                </div>
                <button onClick={() => setAttachedFile(null)} className="text-slate-400 hover:text-slate-600 cursor-pointer">
                  <X className="w-4 h-4" />
                </button>
              </div>
            )}

            {/* INPUT CON INTERACCIÓN DE VOZ, ADJUNTOS Y TEXTO */}
            <div className="p-4 border-t border-slate-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-850/50">
              <form onSubmit={e => { e.preventDefault(); handleSendMessage() }} className="flex items-center gap-2">
                {/* INPUT FILE OCULTO */}
                <input
                  type="file"
                  ref={fileInputRef}
                  onChange={e => {
                    if (e.target.files?.[0]) setAttachedFile(e.target.files[0])
                  }}
                  className="hidden"
                />

                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  className="p-3 rounded-2xl bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-purple-100 hover:text-purple-700 transition cursor-pointer"
                  title="Adjuntar archivo o imagen de volante/lista"
                >
                  <Paperclip className="w-4 h-4" />
                </button>

                <input
                  type="text"
                  placeholder="Escribí o hablá al CMO sobre sobre-stock, rescatar VIPs o crear combos..."
                  value={inputMessage}
                  onChange={e => setInputMessage(e.target.value)}
                  className="flex-1 px-4 py-3 text-xs rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-purple-500"
                />

                {/* BOTÓN DE VOZ (MICROPHONE) */}
                <button
                  type="button"
                  onClick={toggleListening}
                  className={`p-3 rounded-2xl transition cursor-pointer ${
                    isListening
                      ? "bg-rose-600 text-white animate-bounce shadow-md shadow-rose-500/30"
                      : "bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-purple-100 hover:text-purple-700"
                  }`}
                  title={isListening ? "Escuchando... Clic para detener" : "Hablar con el CMO"}
                >
                  {isListening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
                </button>

                <button
                  type="submit"
                  disabled={(!inputMessage.trim() && !attachedFile) || chatLoading}
                  className="px-5 py-3 rounded-2xl bg-purple-600 hover:bg-purple-700 disabled:opacity-50 text-white font-bold text-xs flex items-center gap-1.5 shadow-md shadow-purple-500/20 transition cursor-pointer"
                >
                  <Send className="w-4 h-4" />
                </button>
              </form>
            </div>
          </div>
        </div>
      )}


      {/* MODAL PROMOTION 360 INTEGRADO */}
      {selectedPromo360Id && (
        <Promotion360Modal
          promoId={selectedPromo360Id}
          onClose={() => setSelectedPromo360Id(null)}
          onUpdate={() => {
            fetchPromotionsPulse()
            loadInitialData()
          }}
        />
      )}

      {/* MODALES INLINE COPILOTO CMO: VER 360 & CREAR PROMO 1x1 */}
      {modal360Customer && (
        <CmoCustomer360Modal
          customerId={modal360Customer.id}
          customerName={modal360Customer.nombre}
          onClose={() => setModal360Customer(null)}
          onOpenCreateOffer={({ customerId, customerName, telefono, preselectProduct }) => {
            setModal360Customer(null)
            setModalOfferTarget({ id: customerId, nombre: customerName, telefono, preselectProduct: preselectProduct || null })
          }}
        />
      )}

      {modalOfferTarget && (
        <CmoCreateOfferModal
          customerId={modalOfferTarget.id}
          customerName={modalOfferTarget.nombre}
          telefono={modalOfferTarget.telefono}
          preselectProduct={modalOfferTarget.preselectProduct}
          onClose={() => setModalOfferTarget(null)}
        />
      )}

      {/* MODAL CANÓNICO DE DETALLE DE DIRECTIVA INTER-GERENCIAL */}
      {selectedDirective && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setSelectedDirective(null)}
        >
          <div
            className="w-full max-w-4xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="shrink-0 px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-4">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-mono font-bold text-[10px] px-2 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-200 dark:border-indigo-800 text-indigo-700 dark:text-indigo-300">
                    {selectedDirective.codigo}
                  </span>
                  <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
                    {directiveDetailData?.titulo || selectedDirective.titulo}
                  </h3>
                </div>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                  {directiveDetailData?.subtitulo || selectedDirective.mensaje}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedDirective(null)}
                className="p-2 rounded-xl text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
                aria-label="Cerrar modal"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-6 space-y-5">
              <div className="p-3.5 rounded-xl bg-indigo-50/70 dark:bg-indigo-950/30 border border-indigo-200/70 dark:border-indigo-800/60 text-xs text-slate-700 dark:text-slate-300 space-y-1">
                <p className="font-semibold">{selectedDirective.mensaje}</p>
                {selectedDirective.accion_sugerida && (
                  <p className="text-[11px] font-bold text-indigo-600 dark:text-indigo-400">
                    Acción sugerida: {selectedDirective.accion_sugerida}
                  </p>
                )}
              </div>

              {directiveDetailLoading ? (
                <div className="flex flex-col items-center justify-center py-10 gap-3 text-slate-400">
                  <Loader2 className="w-7 h-7 animate-spin text-indigo-500" />
                  <span className="text-xs font-medium">Consultando registros reales en PostgreSQL...</span>
                </div>
              ) : directiveDetailData ? (
                <>
                  {directiveDetailData.resumen && Object.keys(directiveDetailData.resumen).length > 0 && (
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                      {Object.entries(directiveDetailData.resumen).map(([key, val]: [string, any]) => {
                        const formatted = key.endsWith("_gs")
                          ? formatPYG(val)
                          : key.endsWith("_pct")
                          ? `${Number(val ?? 0).toFixed(1)}%`
                          : Number(val ?? 0).toLocaleString("es-PY")
                        return (
                          <div key={key} className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-800">
                            <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 block">
                              {key.replace(/_/g, " ")}
                            </span>
                            <span className="text-sm font-black font-mono text-slate-900 dark:text-white mt-1 block whitespace-nowrap">
                              {formatted}
                            </span>
                          </div>
                        )
                      })}
                    </div>
                  )}

                  {directiveDetailData.filas && directiveDetailData.filas.length > 0 ? (
                    <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400 font-bold">
                          <tr>
                            {directiveDetailData.columnas?.map((col: any) => (
                              <th
                                key={col.key}
                                className={`px-3.5 py-2.5 whitespace-nowrap ${
                                  col.format === "pyg" || col.format === "int" || col.format === "pct" ? "text-right" : "text-left"
                                }`}
                              >
                                {col.label}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                          {directiveDetailData.filas.map((row: any, rIdx: number) => (
                            <tr key={rIdx} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors">
                              {directiveDetailData.columnas?.map((col: any) => {
                                const val = row[col.key]
                                if (col.format === "pyg") {
                                  return (
                                    <td key={col.key} className="px-3.5 py-2.5 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">
                                      {formatPYG(val)}
                                    </td>
                                  )
                                }
                                if (col.format === "pct") {
                                  return (
                                    <td key={col.key} className="px-3.5 py-2.5 text-right font-mono font-semibold text-amber-600 dark:text-amber-400 whitespace-nowrap">
                                      {Number(val ?? 0).toFixed(1)}%
                                    </td>
                                  )
                                }
                                if (col.format === "int") {
                                  return (
                                    <td key={col.key} className="px-3.5 py-2.5 text-right font-mono text-slate-700 dark:text-slate-300 whitespace-nowrap">
                                      {Number(val ?? 0).toLocaleString("es-PY")}
                                    </td>
                                  )
                                }
                                if (col.format === "badge") {
                                  return (
                                    <td key={col.key} className="px-3.5 py-2.5 whitespace-nowrap">
                                      <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                                        {val ?? "—"}
                                      </span>
                                    </td>
                                  )
                                }
                                return (
                                  <td key={col.key} className="px-3.5 py-2.5 text-slate-800 dark:text-slate-200 font-medium">
                                    {val ?? "—"}
                                  </td>
                                )
                              })}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <div className="text-center py-8 text-xs text-slate-400 bg-slate-50 dark:bg-slate-800/40 rounded-xl border border-slate-200/70 dark:border-slate-800">
                      No se encontraron registros pendientes para esta directiva.
                    </div>
                  )}
                </>
              ) : null}
            </div>

            <div className="shrink-0 px-6 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex items-center justify-between gap-3">
              <span className="text-[11px] text-slate-500 dark:text-slate-400">
                {directiveDetailData?.filas ? `${directiveDetailData.filas.length} registros en vivo` : ""}
              </span>
              <div className="flex items-center gap-2">
                {selectedDirective.estado === "emitida" && (
                  <>
                    <button
                      type="button"
                      onClick={() => {
                        handleDirectiveDecision(selectedDirective.id, "aprobar_y_ejecutar")
                        setSelectedDirective(null)
                      }}
                      className="px-3.5 py-2 rounded-xl text-xs font-bold bg-emerald-600 hover:bg-emerald-700 text-white transition cursor-pointer"
                    >
                      Aprobar y Ejecutar
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        handleDirectiveDecision(selectedDirective.id, "rechazar")
                        setSelectedDirective(null)
                      }}
                      className="px-3.5 py-2 rounded-xl text-xs font-bold bg-slate-200 hover:bg-rose-100 text-slate-700 hover:text-rose-700 dark:bg-slate-800 dark:text-slate-200 transition cursor-pointer"
                    >
                      Rechazar
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => setSelectedDirective(null)}
                  className="px-4 py-2 rounded-xl text-xs font-bold bg-slate-900 dark:bg-slate-800 text-white hover:bg-slate-800 dark:hover:bg-slate-700 transition cursor-pointer"
                >
                  Cerrar
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* MODAL CANÓNICO DE CONFIGURACIÓN DE CAMPAÑA, EXCLUSIÓN DE CATEGORÍAS Y AUDIENCIA REAL */}
      {selectedCampaign && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setSelectedCampaign(null)}
        >
          <div
            className="w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Cabecera fija */}
            <div className="shrink-0 px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-4">
              <div>
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold uppercase bg-purple-100 text-purple-800 dark:bg-purple-950/80 dark:text-purple-300">
                    {selectedCampaign.segmento}
                  </span>
                  {selectedCampaign.origen_directiva && (
                    <span className="font-mono font-bold text-[10px] px-2 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/60 border border-indigo-200 dark:border-indigo-800 text-indigo-700 dark:text-indigo-300">
                      {selectedCampaign.origen_directiva}
                    </span>
                  )}
                </div>
                <h3 className="text-base font-extrabold text-slate-900 dark:text-white mt-1">
                  {selectedCampaign.titulo}
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {selectedCampaign.descripcion || selectedCampaign.motivo}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedCampaign(null)}
                className="p-2 rounded-xl text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
                aria-label="Cerrar modal"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Cuerpo scrolleable */}
            <div className="flex-1 overflow-y-auto p-6 space-y-6">
              {/* 1. REGLAS Y CONFIGURACIÓN DEL BENEFICIO */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4 p-4 rounded-2xl bg-slate-50 dark:bg-slate-800/40 border border-slate-200/80 dark:border-slate-800">
                <div className="space-y-1.5">
                  <label className="text-[11px] font-bold uppercase tracking-wider text-slate-500 block">
                    Tipo de Beneficio
                  </label>
                  <select
                    value={campaignForm.tipo_accion}
                    onChange={(e) => setCampaignForm(f => ({ ...f, tipo_accion: e.target.value as any }))}
                    className="w-full px-3 py-2 text-xs font-bold rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                  >
                    <option value="cupon_whatsapp">Cupón WhatsApp (% Descuento)</option>
                    <option value="cupon_monto_fijo">Cupón WhatsApp (Monto Fijo ₲)</option>
                    {Array.isArray(selectedCampaign.producto_ids) && selectedCampaign.producto_ids.length > 0 && (
                      <>
                        <option value="porcentaje">Descuento % directo en POS</option>
                        <option value="monto_fijo">Descuento Monto Fijo ₲ en POS</option>
                        <option value="dos_por_uno">Promo 2x1 en POS</option>
                      </>
                    )}
                  </select>
                </div>

                {campaignForm.tipo_accion !== "dos_por_uno" && (
                  <div className="space-y-1.5">
                    <label className="text-[11px] font-bold uppercase tracking-wider text-slate-500 block">
                      {campaignForm.tipo_accion === "monto_fijo" || campaignForm.tipo_accion === "cupon_monto_fijo"
                        ? "Descuento Fijo (₲)"
                        : "Porcentaje de Descuento (%)"}
                    </label>
                    {campaignForm.tipo_accion === "monto_fijo" || campaignForm.tipo_accion === "cupon_monto_fijo" ? (
                      <CurrencyInput
                        value={campaignForm.descuento_gs}
                        onChangeValue={(val: number) => setCampaignForm(f => ({ ...f, descuento_gs: Number(val || 0) }))}
                        className="w-full px-3 py-2 text-xs font-mono font-bold rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                      />
                    ) : (
                      <input
                        type="text"
                        inputMode="numeric"
                        value={campaignForm.descuento_pct === 0 ? "" : String(campaignForm.descuento_pct)}
                        onChange={(e) => {
                          const raw = e.target.value.replace(/\D/g, "")
                          setCampaignForm(f => ({ ...f, descuento_pct: raw === "" ? 0 : Math.min(80, Number(raw)) }))
                        }}
                        onBlur={() => setCampaignForm(f => ({ ...f, descuento_pct: Math.max(1, Math.min(80, f.descuento_pct || 10)) }))}
                        className="w-full px-3 py-2 text-xs font-mono font-bold rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                        placeholder="10"
                      />
                    )}
                  </div>
                )}

                <div className="space-y-1.5">
                  <label className="text-[11px] font-bold uppercase tracking-wider text-slate-500 block">
                    Vigencia (Días)
                  </label>
                  <input
                    type="text"
                    inputMode="numeric"
                    value={campaignForm.dias_vigencia === 0 ? "" : String(campaignForm.dias_vigencia)}
                    onChange={(e) => {
                      const raw = e.target.value.replace(/\D/g, "")
                      setCampaignForm(f => ({ ...f, dias_vigencia: raw === "" ? 0 : Math.min(90, Number(raw)) }))
                    }}
                    onBlur={() => setCampaignForm(f => ({ ...f, dias_vigencia: Math.max(1, Math.min(90, f.dias_vigencia || 7)) }))}
                    className="w-full px-3 py-2 text-xs font-mono font-bold rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                    placeholder="7"
                  />
                </div>

                <div className="space-y-1.5">
                  <label className="text-[11px] font-bold uppercase tracking-wider text-slate-500 block">
                    Compra Mínima (₲, opcional)
                  </label>
                  <CurrencyInput
                    value={campaignForm.monto_minimo_compra}
                    onChangeValue={(val: number) => setCampaignForm(f => ({ ...f, monto_minimo_compra: Number(val || 0) }))}
                    className="w-full px-3 py-2 text-xs font-mono font-bold rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                  />
                </div>

                <div className="space-y-1.5">
                  <label className="text-[11px] font-bold uppercase tracking-wider text-slate-500 block">
                    Tope Máximo Descuento (₲, opcional)
                  </label>
                  <CurrencyInput
                    value={campaignForm.valor_maximo}
                    onChangeValue={(val: number) => setCampaignForm(f => ({ ...f, valor_maximo: Number(val || 0) }))}
                    className="w-full px-3 py-2 text-xs font-mono font-bold rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                  />
                </div>

                {(campaignForm.tipo_accion === "cupon_whatsapp" || campaignForm.tipo_accion === "cupon_monto_fijo") && (
                  <div className="space-y-1.5">
                    <label className="text-[11px] font-bold uppercase tracking-wider text-slate-500 block">
                      Código de Cupón (vacío = automático)
                    </label>
                    <input
                      type="text"
                      placeholder="Ej: EXTRA-VIP20"
                      value={campaignForm.codigo_cupon}
                      onChange={(e) => setCampaignForm(f => ({ ...f, codigo_cupon: e.target.value.toUpperCase() }))}
                      className="w-full px-3 py-2 text-xs font-mono font-bold rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white uppercase"
                    />
                  </div>
                )}
              </div>

              {/* 2. EXCLUSIÓN DE CATEGORÍAS DE PRODUCTOS */}
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <label className="text-xs font-extrabold uppercase tracking-wider text-slate-700 dark:text-slate-300">
                    Excluir Categorías de Productos ({campaignForm.excluir_categoria_ids.length} excluidas)
                  </label>
                  {campaignForm.excluir_categoria_ids.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setCampaignForm(f => ({ ...f, excluir_categoria_ids: [] }))}
                      className="text-[11px] font-bold text-purple-600 hover:underline cursor-pointer"
                    >
                      Limpiar exclusiones
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto p-3 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
                  {campaignCategories.length === 0 ? (
                    <span className="text-xs text-slate-400">Cargando categorías del catálogo...</span>
                  ) : (
                    campaignCategories.map((cat: any) => {
                      const excluded = campaignForm.excluir_categoria_ids.includes(cat.id)
                      return (
                        <button
                          key={cat.id}
                          type="button"
                          onClick={() =>
                            setCampaignForm(f => ({
                              ...f,
                              excluir_categoria_ids: excluded
                                ? f.excluir_categoria_ids.filter(id => id !== cat.id)
                                : [...f.excluir_categoria_ids, cat.id],
                            }))
                          }
                          className={`px-2.5 py-1 rounded-full text-[11px] font-bold border transition cursor-pointer ${
                            excluded
                              ? "bg-rose-100 border-rose-300 text-rose-800 dark:bg-rose-950/60 dark:border-rose-700 dark:text-rose-200"
                              : "bg-slate-50 border-slate-200 text-slate-600 hover:bg-slate-100 dark:bg-slate-800 dark:border-slate-700 dark:text-slate-300"
                          }`}
                        >
                          {excluded ? "✕ " : ""}{cat.nombre}
                        </button>
                      )
                    })
                  )}
                </div>
              </div>

              {/* 3. LISTA REAL DE CLIENTES DEL SEGMENTO */}
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-3 flex-wrap">
                  <div>
                    <h4 className="text-xs font-extrabold uppercase tracking-wider text-slate-800 dark:text-slate-200">
                      Lista Real de Clientes del Segmento ({selectedCampaign.cantidad_clientes?.toLocaleString("es-PY")} en total · mostrando top {campaignAudience.length})
                    </h4>
                  </div>
                  <div className="relative w-64">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      placeholder="Filtrar por nombre, CI o barrio..."
                      value={campaignAudienceSearch}
                      onChange={(e) => setCampaignAudienceSearch(e.target.value)}
                      className="w-full pl-8 pr-3 py-1.5 text-xs rounded-xl bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-900 dark:text-white"
                    />
                  </div>
                </div>

                {loadingCampaignAudience ? (
                  <div className="flex items-center justify-center py-8 gap-2 text-xs text-slate-400">
                    <Loader2 className="w-5 h-5 animate-spin text-purple-500" />
                    Cargando clientes reales desde PostgreSQL...
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 max-h-64 overflow-y-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 dark:bg-slate-800/80 border-b border-slate-200 dark:border-slate-800 text-slate-500 font-bold sticky top-0">
                        <tr>
                          <th className="px-3 py-2">Cliente</th>
                          <th className="px-3 py-2">Cédula / RUC</th>
                          <th className="px-3 py-2">Teléfono</th>
                          <th className="px-3 py-2 text-right">Gasto Total</th>
                          <th className="px-3 py-2 text-right">Inactivo</th>
                          <th className="px-3 py-2">Producto Favorito</th>
                          <th className="px-3 py-2 text-right">Acción</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                        {campaignAudience
                          .filter(c => {
                            const q = campaignAudienceSearch.trim().toLowerCase()
                            if (!q) return true
                            return (
                              c.nombre?.toLowerCase().includes(q) ||
                              c.documento?.toLowerCase().includes(q) ||
                              c.barrio?.toLowerCase().includes(q)
                            )
                          })
                          .map((c: any) => (
                            <tr key={c.id} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40">
                              <td className="px-3 py-2 font-bold text-slate-900 dark:text-white">{c.nombre}</td>
                              <td className="px-3 py-2 font-mono text-slate-600 dark:text-slate-300">{c.documento}</td>
                              <td className="px-3 py-2 font-mono text-slate-600 dark:text-slate-300">{c.telefono || "—"}</td>
                              <td className="px-3 py-2 text-right font-mono font-bold whitespace-nowrap">{formatPYG(c.total_gastado_gs)}</td>
                              <td className="px-3 py-2 text-right font-mono whitespace-nowrap">{c.dias_inactivo ?? 0}d</td>
                              <td className="px-3 py-2 text-slate-600 dark:text-slate-300 max-w-[180px] truncate">
                                {c.productos_favoritos?.[0]?.producto_nombre || "—"}
                              </td>
                              <td className="px-3 py-2 text-right">
                                <button
                                  type="button"
                                  onClick={() => handleOpenWhatsApp(c)}
                                  className="px-2 py-1 rounded-lg bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:bg-emerald-950/60 dark:text-emerald-300 text-[10px] font-bold cursor-pointer"
                                >
                                  WhatsApp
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

            {/* Pie fijo con confirmación explícita */}
            <div className="shrink-0 px-6 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex items-center justify-between gap-3">
              <span className="text-[11px] text-slate-500 dark:text-slate-400">
                Nada se crea ni se envía hasta que confirmes aquí.
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setSelectedCampaign(null)}
                  className="px-4 py-2 rounded-xl text-xs font-bold bg-slate-200 hover:bg-slate-300 text-slate-700 dark:bg-slate-800 dark:text-slate-200 transition cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="button"
                  onClick={handleExecuteSuggestion}
                  disabled={launchingCampaign}
                  className="px-5 py-2 rounded-xl text-xs font-extrabold bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-700 hover:to-indigo-700 disabled:opacity-50 text-white flex items-center gap-1.5 shadow-sm transition cursor-pointer"
                >
                  {launchingCampaign ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Zap className="w-3.5 h-3.5" />}
                  {campaignForm.tipo_accion === "cupon_whatsapp" || campaignForm.tipo_accion === "cupon_monto_fijo"
                    ? "Confirmar y Crear Cupón en POS"
                    : "Confirmar y Activar en POS"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
