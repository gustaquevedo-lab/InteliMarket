import { useState, useEffect, useRef, useCallback, useMemo } from "react"
import * as XLSX from "xlsx"
import {
  ShieldAlert, AlertTriangle, Send, Bot, User, Loader2,
  RefreshCcw, ChevronRight, Package, Filter, Tag, X,
  Search, CheckCircle2, ShieldCheck, DollarSign, ArrowRight,
  SlidersHorizontal, FileSpreadsheet, TrendingDown, Percent,
} from "lucide-react"
import { api } from "../../api"
import { formatDateTime, formatPYG } from "../../utils/format"

type Tab = "dashboard" | "cajas" | "precios" | "stock" | "chat"

interface RiskEventItem {
  id: string
  accion: string
  entidad?: string
  nivel_riesgo: "BAJO" | "MEDIO" | "ALTO"
  categoria_riesgo: string
  descripcion: string
  tipo_evento_label?: string
  cajero?: string
  caja?: string
  autorizado_por?: string
  usuario?: string
  usuario_nombre?: string
  monto_gs?: number
  detalles?: Record<string, any>
  created_at: string
}

interface RiskByCajero {
  cajero: string
  total_eventos: number
  eventos_alto: number
  eventos_medio: number
  eventos_bajo: number
  score_riesgo: number
}

interface AccionDisponible {
  accion: string
  label: string
  total: number
}

interface RiskDashboard {
  periodo_dias: number
  total_eventos: number
  total_alto: number
  total_medio: number
  total_bajo: number
  total_descuentos: number
  monto_total_descuentos_pyg: number
  total_cambios_precio: number
  total_alertas_bajo_costo: number
  total_promos_riesgo: number
  total_ajustes_stock: number
  total_anulaciones: number
  por_categoria: Record<string, number>
  por_accion: Record<string, number>
  acciones_disponibles: AccionDisponible[]
  usuarios_disponibles: string[]
  top_cajeros_riesgo: RiskByCajero[]
  eventos_recientes_alto: RiskEventItem[]
  eventos_recientes_descuento: RiskEventItem[]
  resumen_ejecutivo: string
}

interface ChatMsg {
  role: "user" | "assistant"
  text: string
}

const NIVEL_COLOR: Record<string, string> = {
  ALTO: "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300 border-rose-200 dark:border-rose-800",
  MEDIO: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300 border-amber-200 dark:border-amber-800",
  BAJO: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800",
}

export default function RiskAgentPage() {
  const [tab, setTab] = useState<Tab>("dashboard")
  const [dias, setDias] = useState<number>(30)
  const [dashboard, setDashboard] = useState<RiskDashboard | null>(null)
  const [loading, setLoading] = useState(true)

  // Tab Cajas & Descuentos
  const [eventos, setEventos] = useState<RiskEventItem[]>([])
  const [loadingEventos, setLoadingEventos] = useState(false)
  const [filtroNivel, setFiltroNivel] = useState("")
  const [filtroUsuario, setFiltroUsuario] = useState("")
  const [filtroAccion, setFiltroAccion] = useState("")
  const [soloDescuentos, setSoloDescuentos] = useState(false)
  const [searchTerm, setSearchTerm] = useState("")
  const [selectedEvent, setSelectedEvent] = useState<RiskEventItem | null>(null)

  // Tab Precios & Promociones
  const [preciosSubTab, setPreciosSubTab] = useState<"precios" | "promos">("precios")
  const [priceData, setPriceData] = useState<any>(null)
  const [loadingPrices, setLoadingPrices] = useState(false)
  const [soloAlertasPrecio, setSoloAlertasPrecio] = useState(false)
  const [precioUsuario, setPrecioUsuario] = useState("")
  const [precioSearch, setPrecioSearch] = useState("")
  const [promos, setPromos] = useState<any[]>([])
  const [loadingPromos, setLoadingPromos] = useState(false)
  const [soloAlertasPromo, setSoloAlertasPromo] = useState(false)

  // Tab Stock & Anulaciones
  const [stockVoids, setStockVoids] = useState<any[]>([])
  const [loadingStockVoids, setLoadingStockVoids] = useState(false)
  const [stockSearch, setStockSearch] = useState("")
  const [stockUsuario, setStockUsuario] = useState("")

  // Tab Chat IA
  const [messages, setMessages] = useState<ChatMsg[]>([
    {
      role: "assistant",
      text: "Hola. Soy el Gerente de Riesgo IA. Consulto en tiempo real descuentos en caja, anulaciones, cambios de precios bajo costo, promociones y ajustes de stock. ¿Qué querés auditar hoy?",
    },
  ])
  const [inputMsg, setInputMsg] = useState("")
  const [sending, setSending] = useState(false)
  const [suggestedPrompts, setSuggestedPrompts] = useState<string[]>([
    "Ver descuentos en caja",
    "¿Quién tiene más riesgo?",
    "Ver eventos de riesgo alto",
    "¿Qué categoría predomina?",
  ])
  const chatEndRef = useRef<HTMLDivElement>(null)

  const loadDashboard = useCallback(async () => {
    setLoading(true)
    try {
      const data = await api.riskAgent.dashboard(dias)
      setDashboard(data)
    } catch (err) {
      console.error("Error cargando dashboard de riesgo:", err)
    } finally {
      setLoading(false)
    }
  }, [dias])

  const loadEventos = useCallback(async () => {
    setLoadingEventos(true)
    try {
      const data = await api.riskAgent.events({
        dias,
        nivel: filtroNivel || undefined,
        usuario: filtroUsuario || undefined,
        accion: filtroAccion || undefined,
        solo_descuentos: soloDescuentos || undefined,
        limit: 300,
      })
      setEventos(Array.isArray(data) ? data : [])
    } catch (err) {
      console.error("Error cargando eventos de cajas:", err)
    } finally {
      setLoadingEventos(false)
    }
  }, [dias, filtroNivel, filtroUsuario, filtroAccion, soloDescuentos])

  const loadPrices = useCallback(async () => {
    setLoadingPrices(true)
    try {
      const data = await api.riskAgent.priceChanges({
        dias,
        usuario: precioUsuario || undefined,
        solo_alertas: soloAlertasPrecio || undefined,
        search: precioSearch || undefined,
        limit: 300,
      })
      setPriceData(data)
    } catch (err) {
      console.error("Error cargando cambios de precios:", err)
    } finally {
      setLoadingPrices(false)
    }
  }, [dias, precioUsuario, soloAlertasPrecio, precioSearch])

  const loadPromos = useCallback(async () => {
    setLoadingPromos(true)
    try {
      const data = await api.riskAgent.promotions({
        dias,
        solo_alertas: soloAlertasPromo || undefined,
        search: precioSearch || undefined,
      })
      setPromos(Array.isArray(data) ? data : [])
    } catch (err) {
      console.error("Error cargando auditoría de promociones:", err)
    } finally {
      setLoadingPromos(false)
    }
  }, [dias, soloAlertasPromo, precioSearch])

  const loadStockVoids = useCallback(async () => {
    setLoadingStockVoids(true)
    try {
      const data = await api.riskAgent.stockAndVoids({
        dias,
        usuario: stockUsuario || undefined,
        search: stockSearch || undefined,
        limit: 300,
      })
      setStockVoids(Array.isArray(data) ? data : [])
    } catch (err) {
      console.error("Error cargando stock y anulaciones:", err)
    } finally {
      setLoadingStockVoids(false)
    }
  }, [dias, stockUsuario, stockSearch])

  useEffect(() => {
    loadDashboard()
  }, [loadDashboard])

  useEffect(() => {
    if (tab === "cajas") loadEventos()
    else if (tab === "precios") {
      if (preciosSubTab === "precios") loadPrices()
      else loadPromos()
    } else if (tab === "stock") loadStockVoids()
  }, [tab, preciosSubTab, loadEventos, loadPrices, loadPromos, loadStockVoids])

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" })
  }, [messages])

  const filteredEventos = useMemo(() => {
    if (!searchTerm.trim()) return eventos
    const q = searchTerm.toLowerCase()
    return eventos.filter(
      (e) =>
        (e.descripcion || "").toLowerCase().includes(q) ||
        (e.cajero || "").toLowerCase().includes(q) ||
        (e.autorizado_por || "").toLowerCase().includes(q) ||
        (e.usuario || "").toLowerCase().includes(q) ||
        (e.tipo_evento_label || "").toLowerCase().includes(q)
    )
  }, [eventos, searchTerm])

  const exportToExcel = (rows: any[], sheetName: string, filename: string) => {
    if (!rows || rows.length === 0) return
    const ws = XLSX.utils.json_to_sheet(rows)
    const wb = XLSX.utils.book_new()
    XLSX.utils.book_append_sheet(wb, ws, sheetName)
    XLSX.writeFile(wb, `${filename}_${dias}d.xlsx`)
  }

  const handleSendChat = async (textOverride?: string) => {
    const msg = (textOverride ?? inputMsg).trim()
    if (!msg || sending) return
    setInputMsg("")
    setMessages((prev) => [...prev, { role: "user", text: msg }])
    setSending(true)
    try {
      const resp = await api.riskAgent.chat({
        message: msg,
        conversation_history: messages.map((m) => ({ role: m.role, content: m.text })),
      })
      setMessages((prev) => [...prev, { role: "assistant", text: resp.reply }])
      if (resp.suggested_prompts?.length) setSuggestedPrompts(resp.suggested_prompts)
    } catch {
      setMessages((prev) => [...prev, { role: "assistant", text: "Error al consultar al agente de riesgo." }])
    } finally {
      setSending(false)
    }
  }

  const irADescuentos = () => {
    setSoloDescuentos(true)
    setFiltroAccion("")
    setFiltroNivel("")
    setTab("cajas")
  }

  return (
    <div className="space-y-6 animate-fade-in-up pb-16">
      {/* ── HERO HEADER ── */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-rose-950/80 text-white p-7 border border-rose-500/20 shadow-2xl shadow-rose-950/20">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-rose-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="flex items-center gap-4">
            <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-rose-600 via-red-600 to-orange-500 border border-rose-400/30 flex items-center justify-center shadow-lg">
              <ShieldAlert className="w-7 h-7" />
            </div>
            <div>
              <span className="text-[10px] font-extrabold tracking-widest text-rose-400 uppercase bg-rose-500/10 px-2.5 py-0.5 rounded-md border border-rose-500/20">
                TORRE DE CONTROL · AUDITORÍA INTEGRAL 360°
              </span>
              <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                Auditoría & Prevención de Riesgos
              </h1>
              <p className="text-xs text-slate-400 font-medium mt-0.5">
                Control unificado de Cajas y Descuentos, Cambios de Precios/Costos, Promociones, Stock y Anulaciones (sin ruido de balanza).
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <select
              value={dias}
              onChange={(e) => setDias(Number(e.target.value))}
              className="px-3.5 py-2.5 rounded-2xl border border-slate-700 bg-slate-800/90 text-xs font-bold text-slate-200 cursor-pointer outline-none"
            >
              <option value={7}>Últimos 7 días</option>
              <option value={30}>Últimos 30 días</option>
              <option value={90}>Últimos 90 días</option>
            </select>
            <button
              onClick={() => {
                loadDashboard()
                if (tab === "cajas") loadEventos()
                else if (tab === "precios") (preciosSubTab === "precios" ? loadPrices() : loadPromos())
                else if (tab === "stock") loadStockVoids()
              }}
              disabled={loading}
              className="flex items-center gap-1.5 px-4 py-2.5 rounded-2xl border border-slate-700 bg-slate-800/80 text-xs font-bold text-slate-200 hover:bg-slate-700 transition cursor-pointer disabled:opacity-50"
            >
              <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
              Actualizar
            </button>
          </div>
        </div>
      </div>

      {/* ── PESTAÑAS PRINCIPALES ── */}
      <div className="flex flex-wrap gap-2 border-b border-gray-200 dark:border-slate-700/60 pb-2">
        {[
          { id: "dashboard", label: "1. Resumen Gerencial" },
          { id: "cajas", label: `2. Cajas & Descuentos (${dashboard?.total_eventos || 0})` },
          { id: "precios", label: `3. Precios & Promociones (${dashboard?.total_cambios_precio || 0})` },
          { id: "stock", label: `4. Stock & Anulaciones (${(dashboard?.total_ajustes_stock || 0) + (dashboard?.total_anulaciones || 0)})` },
          { id: "chat", label: "5. Consultar al Agente IA" },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id as Tab)}
            className={`px-4 py-2 text-xs font-bold rounded-xl transition-all cursor-pointer ${
              tab === t.id
                ? "bg-rose-600 text-white shadow-sm"
                : "text-gray-600 dark:text-slate-400 hover:bg-gray-100 dark:hover:bg-slate-800"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* TAB 1: RESUMEN GERENCIAL                                            */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {tab === "dashboard" && (
        <div className="space-y-6">
          {loading && !dashboard ? (
            <div className="flex justify-center py-12"><Loader2 className="w-6 h-6 animate-spin text-rose-600" /></div>
          ) : dashboard ? (
            <>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                <div
                  onClick={() => setTab("cajas")}
                  className="cursor-pointer rounded-2xl p-4 bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition"
                >
                  <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Eventos Críticos Cajas</span>
                  <p className="text-2xl font-black font-mono text-slate-900 dark:text-white mt-1">{dashboard.total_eventos}</p>
                  <p className="text-[11px] text-rose-600 font-bold mt-1">{dashboard.total_alto} riesgo alto · sin ruido de balanza</p>
                </div>

                <div
                  onClick={irADescuentos}
                  className="cursor-pointer rounded-2xl p-4 bg-rose-50/70 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-800 shadow-sm hover:shadow-md transition"
                >
                  <span className="text-[11px] font-bold uppercase tracking-wider text-rose-700 dark:text-rose-300 flex items-center gap-1">
                    <Tag className="w-3.5 h-3.5" /> Descuentos en Caja
                  </span>
                  <p className="text-2xl font-black font-mono text-rose-600 dark:text-rose-400 mt-1">{dashboard.total_descuentos}</p>
                  <p className="text-[11px] font-mono font-bold text-rose-700 dark:text-rose-300 mt-1">
                    Total cedido: {formatPYG(dashboard.monto_total_descuentos_pyg || 0)}
                  </p>
                </div>

                <div
                  onClick={() => setTab("precios")}
                  className="cursor-pointer rounded-2xl p-4 bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 shadow-sm hover:shadow-md transition"
                >
                  <span className="text-[11px] font-bold uppercase tracking-wider text-amber-700 dark:text-amber-300 flex items-center gap-1">
                    <Percent className="w-3.5 h-3.5" /> Cambios de Precio & Promos
                  </span>
                  <p className="text-2xl font-black font-mono text-amber-600 dark:text-amber-400 mt-1">{dashboard.total_cambios_precio}</p>
                  <p className="text-[11px] font-bold text-rose-600 mt-1">
                    {dashboard.total_alertas_bajo_costo} bajo costo · {dashboard.total_promos_riesgo} promos c/ alerta
                  </p>
                </div>

                <div
                  onClick={() => setTab("stock")}
                  className="cursor-pointer rounded-2xl p-4 bg-indigo-50/70 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-800 shadow-sm hover:shadow-md transition"
                >
                  <span className="text-[11px] font-bold uppercase tracking-wider text-indigo-700 dark:text-indigo-300 flex items-center gap-1">
                    <Package className="w-3.5 h-3.5" /> Stock & Anulaciones
                  </span>
                  <p className="text-2xl font-black font-mono text-indigo-600 dark:text-indigo-400 mt-1">
                    {dashboard.total_ajustes_stock + dashboard.total_anulaciones}
                  </p>
                  <p className="text-[11px] font-bold text-slate-600 dark:text-slate-300 mt-1">
                    {dashboard.total_ajustes_stock} ajustes stock · {dashboard.total_anulaciones} anulaciones
                  </p>
                </div>
              </div>

              <div className="p-4 rounded-2xl bg-white dark:bg-slate-800/80 border border-slate-200 dark:border-slate-700 flex items-start gap-3">
                <ShieldCheck className="w-5 h-5 text-rose-500 mt-0.5 shrink-0" />
                <p className="text-sm text-slate-700 dark:text-slate-200 leading-relaxed">{dashboard.resumen_ejecutivo}</p>
              </div>

              {/* Descuentos recientes en caja */}
              {dashboard.eventos_recientes_descuento.length > 0 && (
                <div className="p-5 rounded-2xl bg-white dark:bg-slate-800/90 border border-rose-200/70 dark:border-rose-900/40 shadow-sm space-y-3">
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-black text-slate-900 dark:text-white flex items-center gap-2">
                      <Tag className="w-4 h-4 text-rose-500" />
                      Últimos Descuentos Aplicados en Caja ({dashboard.total_descuentos})
                    </h2>
                    <button onClick={irADescuentos} className="text-xs font-bold text-rose-600 hover:underline flex items-center gap-1 cursor-pointer">
                      Ver todos <ChevronRight className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                    {dashboard.eventos_recientes_descuento.slice(0, 6).map((d) => (
                      <div
                        key={d.id}
                        onClick={() => setSelectedEvent(d)}
                        className="cursor-pointer p-3 rounded-xl bg-rose-50/50 dark:bg-rose-950/20 border border-rose-200/80 dark:border-rose-900/50 hover:border-rose-400 transition"
                      >
                        <div className="flex items-center justify-between mb-1">
                          <span className="px-2 py-0.5 text-[10px] font-black rounded bg-rose-600 text-white">
                            {d.detalles?.tipo_descuento === "percentage" ? `${d.detalles?.valor_descuento}%` : "FIJO"}
                          </span>
                          <span className="text-xs font-black font-mono text-rose-600">-{formatPYG(d.monto_gs || 0)}</span>
                        </div>
                        <p className="text-xs font-bold text-slate-800 dark:text-slate-200 line-clamp-1">{d.detalles?.motivo || "Sin motivo"}</p>
                        <div className="text-[10px] text-slate-500 mt-1 flex justify-between">
                          <span>{d.cajero || "Caja"} ({d.caja || "-"})</span>
                          <span>{formatDateTime(d.created_at)}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Top Cajeros / Usuarios Riesgo */}
              <div className="p-5 rounded-2xl bg-white dark:bg-slate-800/90 border border-slate-200 dark:border-slate-700/60 shadow-sm">
                <h2 className="text-sm font-black text-slate-900 dark:text-white mb-3 flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 text-amber-500" />
                  Cajeros / Usuarios con Mayor Score de Riesgo
                </h2>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 dark:bg-slate-900/50 text-[10px] font-extrabold text-slate-400 uppercase">
                      <tr>
                        <th className="py-2.5 px-3">Usuario / Cajero</th>
                        <th className="py-2.5 px-3 text-center">Total Eventos</th>
                        <th className="py-2.5 px-3 text-center">Alto</th>
                        <th className="py-2.5 px-3 text-center">Medio</th>
                        <th className="py-2.5 px-3 text-right">Score</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-700/60">
                      {dashboard.top_cajeros_riesgo.map((c) => (
                        <tr
                          key={c.cajero}
                          onClick={() => {
                            setFiltroUsuario(c.cajero)
                            setTab("cajas")
                          }}
                          className="hover:bg-slate-50 dark:hover:bg-slate-700/30 cursor-pointer"
                        >
                          <td className="py-2 px-3 font-bold text-slate-800 dark:text-slate-200">{c.cajero}</td>
                          <td className="py-2 px-3 text-center font-mono">{c.total_eventos}</td>
                          <td className="py-2 px-3 text-center font-mono text-rose-600 font-bold">{c.eventos_alto}</td>
                          <td className="py-2 px-3 text-center font-mono text-amber-600">{c.eventos_medio}</td>
                          <td className="py-2 px-3 text-right font-mono font-black">{c.score_riesgo}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : null}
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* TAB 2: CAJAS & DESCUENTOS                                           */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {tab === "cajas" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 bg-white dark:bg-slate-800 p-4 rounded-2xl border border-slate-200 dark:border-slate-700">
            <div className="flex flex-wrap items-center gap-2 flex-1">
              <div className="relative min-w-[220px]">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  placeholder="Buscar cajero, motivo, caja..."
                  className="w-full pl-8 pr-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-600 bg-slate-50 dark:bg-slate-900"
                />
              </div>
              <select
                value={filtroNivel}
                onChange={(e) => setFiltroNivel(e.target.value)}
                className="px-2.5 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900"
              >
                <option value="">Todos los niveles</option>
                <option value="ALTO">Riesgo Alto</option>
                <option value="MEDIO">Riesgo Medio</option>
                <option value="BAJO">Riesgo Bajo</option>
              </select>
              <select
                value={filtroUsuario}
                onChange={(e) => setFiltroUsuario(e.target.value)}
                className="px-2.5 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900"
              >
                <option value="">Todos los usuarios</option>
                {dashboard?.usuarios_disponibles.map((u) => (
                  <option key={u} value={u}>{u}</option>
                ))}
              </select>
              <button
                onClick={() => setSoloDescuentos(!soloDescuentos)}
                className={`px-3 py-1.5 text-xs font-bold rounded-xl border transition cursor-pointer ${
                  soloDescuentos
                    ? "bg-rose-600 text-white border-rose-600"
                    : "border-rose-200 text-rose-700 dark:text-rose-300"
                }`}
              >
                Solo Descuentos
              </button>
            </div>
            <button
              onClick={() =>
                exportToExcel(
                  filteredEventos.map((e) => ({
                    Fecha: formatDateTime(e.created_at),
                    Nivel: e.nivel_riesgo,
                    Tipo: e.tipo_evento_label || e.accion,
                    Usuario: e.cajero || e.usuario || "Sistema",
                    Autorizado_Por: e.autorizado_por || "",
                    Caja: e.caja || "",
                    Monto: e.monto_gs || 0,
                    Detalle: e.descripcion,
                  })),
                  "Cajas_Auditoria",
                  "Auditoria_Cajas_Descuentos"
                )
              }
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
            >
              <FileSpreadsheet className="w-3.5 h-3.5" /> Exportar Excel
            </button>
          </div>

          <div className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 overflow-hidden shadow-sm">
            {loadingEventos ? (
              <div className="flex justify-center py-12"><Loader2 className="w-6 h-6 animate-spin text-rose-600" /></div>
            ) : (
              <div className="overflow-x-auto max-h-[600px]">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 dark:bg-slate-900 text-[10px] font-extrabold text-slate-400 uppercase sticky top-0">
                    <tr>
                      <th className="py-3 px-4">Fecha / Hora</th>
                      <th className="py-3 px-4">Nivel</th>
                      <th className="py-3 px-4">Evento</th>
                      <th className="py-3 px-4">Cajero / Usuario</th>
                      <th className="py-3 px-4">Autorizó</th>
                      <th className="py-3 px-4">Descripción</th>
                      <th className="py-3 px-4 text-right">Monto</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
                    {filteredEventos.map((ev) => (
                      <tr
                        key={ev.id}
                        onClick={() => setSelectedEvent(ev)}
                        className="hover:bg-slate-50 dark:hover:bg-slate-700/30 cursor-pointer"
                      >
                        <td className="py-2.5 px-4 font-mono text-slate-500 whitespace-nowrap">{formatDateTime(ev.created_at)}</td>
                        <td className="py-2.5 px-4">
                          <span className={`px-2 py-0.5 rounded text-[10px] font-bold border ${NIVEL_COLOR[ev.nivel_riesgo] || ""}`}>
                            {ev.nivel_riesgo}
                          </span>
                        </td>
                        <td className="py-2.5 px-4 font-bold text-slate-800 dark:text-slate-200">{ev.tipo_evento_label || ev.accion}</td>
                        <td className="py-2.5 px-4">{ev.cajero || ev.usuario || "Sistema"}</td>
                        <td className="py-2.5 px-4 text-slate-500">{ev.autorizado_por || "—"}</td>
                        <td className="py-2.5 px-4 max-w-md">{ev.descripcion}</td>
                        <td className="py-2.5 px-4 text-right font-mono font-bold whitespace-nowrap">
                          {ev.monto_gs ? formatPYG(ev.monto_gs) : "—"}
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

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* TAB 3: PRECIOS & PROMOCIONES                                        */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {tab === "precios" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex gap-2 bg-slate-100 dark:bg-slate-800 p-1 rounded-xl">
              <button
                onClick={() => setPreciosSubTab("precios")}
                className={`px-3 py-1.5 text-xs font-bold rounded-lg cursor-pointer transition ${
                  preciosSubTab === "precios" ? "bg-white dark:bg-slate-900 shadow-sm text-rose-600" : "text-slate-600 dark:text-slate-400"
                }`}
              >
                Cambios de Precios & Costos ({priceData?.total || 0})
              </button>
              <button
                onClick={() => setPreciosSubTab("promos")}
                className={`px-3 py-1.5 text-xs font-bold rounded-lg cursor-pointer transition ${
                  preciosSubTab === "promos" ? "bg-white dark:bg-slate-900 shadow-sm text-rose-600" : "text-slate-600 dark:text-slate-400"
                }`}
              >
                Auditoría de Promociones ({promos.length})
              </button>
            </div>

            {priceData && preciosSubTab === "precios" && (
              <div className="flex items-center gap-2 text-xs">
                <span className="px-2.5 py-1 rounded-lg bg-rose-100 text-rose-800 font-bold">
                  Bajo Costo: {priceData.total_bajo_costo}
                </span>
                <span className="px-2.5 py-1 rounded-lg bg-amber-100 text-amber-800 font-bold">
                  Margen &lt; 10%: {priceData.total_margen_bajo}
                </span>
                <span className="px-2.5 py-1 rounded-lg bg-emerald-100 text-emerald-800 font-bold">
                  Subas: {priceData.total_subas}
                </span>
                <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700 font-bold">
                  Bajas: {priceData.total_bajas}
                </span>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 bg-white dark:bg-slate-800 p-4 rounded-2xl border border-slate-200 dark:border-slate-700">
            <div className="flex flex-wrap items-center gap-2 flex-1">
              <div className="relative min-w-[220px]">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  value={precioSearch}
                  onChange={(e) => setPrecioSearch(e.target.value)}
                  placeholder="Buscar producto, SKU, categoría o promoción..."
                  className="w-full pl-8 pr-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-600 bg-slate-50 dark:bg-slate-900"
                />
              </div>

              {preciosSubTab === "precios" ? (
                <>
                  <select
                    value={precioUsuario}
                    onChange={(e) => setPrecioUsuario(e.target.value)}
                    className="px-2.5 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900"
                  >
                    <option value="">Todos los usuarios</option>
                    {priceData?.usuarios_disponibles?.map((u: string) => (
                      <option key={u} value={u}>{u}</option>
                    ))}
                  </select>
                  <button
                    onClick={() => setSoloAlertasPrecio(!soloAlertasPrecio)}
                    className={`px-3 py-1.5 text-xs font-bold rounded-xl border cursor-pointer ${
                      soloAlertasPrecio ? "bg-rose-600 text-white border-rose-600" : "border-rose-200 text-rose-700"
                    }`}
                  >
                    Solo Alertas (Bajo Costo / Margen &lt; 10%)
                  </button>
                </>
              ) : (
                <button
                  onClick={() => setSoloAlertasPromo(!soloAlertasPromo)}
                  className={`px-3 py-1.5 text-xs font-bold rounded-xl border cursor-pointer ${
                    soloAlertasPromo ? "bg-rose-600 text-white border-rose-600" : "border-rose-200 text-rose-700"
                  }`}
                >
                  Solo Promos Bajo Costo / Aporte Tienda &ge; 50%
                </button>
              )}
            </div>

            <button
              onClick={() => {
                if (preciosSubTab === "precios" && priceData?.items) {
                  exportToExcel(
                    priceData.items.map((p: any) => ({
                      Fecha: formatDateTime(p.created_at),
                      Usuario: p.usuario_nombre,
                      SKU: p.product_sku || "",
                      Producto: p.product_nombre,
                      Categoria: p.categoria_nombre || "",
                      Precio_Anterior: p.precio_anterior,
                      Precio_Nuevo: p.precio_nuevo,
                      Variacion_Pct: p.diferencia_pct,
                      Costo_Actual: p.costo_referencia,
                      Margen_Resultante_Pct: p.margen_resultante_pct ?? "",
                      Alerta: p.bajo_costo ? "BAJO COSTO" : p.margen_bajo ? "MARGEN < 10%" : "OK",
                      Motivo: p.motivo || "",
                    })),
                    "Cambios_Precios",
                    "Auditoria_Cambios_Precios"
                  )
                } else if (promos.length) {
                  exportToExcel(promos, "Promociones", "Auditoria_Promociones")
                }
              }}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
            >
              <FileSpreadsheet className="w-3.5 h-3.5" /> Exportar Excel
            </button>
          </div>

          {preciosSubTab === "precios" ? (
            <div className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 overflow-hidden shadow-sm">
              {loadingPrices ? (
                <div className="flex justify-center py-12"><Loader2 className="w-6 h-6 animate-spin text-rose-600" /></div>
              ) : (
                <div className="overflow-x-auto max-h-[600px]">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 dark:bg-slate-900 text-[10px] font-extrabold text-slate-400 uppercase sticky top-0">
                      <tr>
                        <th className="py-3 px-4">Fecha / Hora</th>
                        <th className="py-3 px-4">Usuario</th>
                        <th className="py-3 px-4">Producto / SKU</th>
                        <th className="py-3 px-4 text-right">Precio Ant.</th>
                        <th className="py-3 px-4 text-right">Precio Nuevo</th>
                        <th className="py-3 px-4 text-right">Var. %</th>
                        <th className="py-3 px-4 text-right">Costo Ref.</th>
                        <th className="py-3 px-4 text-right">Margen Result.</th>
                        <th className="py-3 px-4">Motivo / Alerta</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
                      {(priceData?.items || []).map((p: any) => (
                        <tr
                          key={p.id}
                          className={
                            p.bajo_costo
                              ? "bg-rose-50/70 dark:bg-rose-950/30"
                              : p.margen_bajo
                              ? "bg-amber-50/60 dark:bg-amber-950/20"
                              : "hover:bg-slate-50 dark:hover:bg-slate-700/30"
                          }
                        >
                          <td className="py-2.5 px-4 font-mono text-slate-500 whitespace-nowrap">{formatDateTime(p.created_at)}</td>
                          <td className="py-2.5 px-4 font-bold">{p.usuario_nombre}</td>
                          <td className="py-2.5 px-4">
                            <div className="font-bold text-slate-900 dark:text-white">{p.product_nombre}</div>
                            <div className="text-[10px] text-slate-400">{p.product_sku || "—"} · {p.categoria_nombre || "Sin cat."}</div>
                          </td>
                          <td className="py-2.5 px-4 text-right font-mono text-slate-500 whitespace-nowrap">{formatPYG(p.precio_anterior)}</td>
                          <td className="py-2.5 px-4 text-right font-mono font-black whitespace-nowrap">{formatPYG(p.precio_nuevo)}</td>
                          <td className={`py-2.5 px-4 text-right font-mono font-bold ${p.diferencia_pct < 0 ? "text-rose-600" : "text-emerald-600"}`}>
                            {p.diferencia_pct > 0 ? `+${p.diferencia_pct}%` : `${p.diferencia_pct}%`}
                          </td>
                          <td className="py-2.5 px-4 text-right font-mono text-slate-600 whitespace-nowrap">
                            {p.costo_referencia > 0 ? formatPYG(p.costo_referencia) : "Sin costo"}
                          </td>
                          <td className="py-2.5 px-4 text-right font-mono font-bold">
                            {p.margen_resultante_pct !== null ? (
                              <span className={p.bajo_costo ? "text-rose-600 font-black" : p.margen_bajo ? "text-amber-600" : "text-emerald-600"}>
                                {p.margen_resultante_pct}%
                              </span>
                            ) : "—"}
                          </td>
                          <td className="py-2.5 px-4">
                            {p.bajo_costo && (
                              <span className="px-2 py-0.5 mr-1 rounded text-[10px] font-black bg-rose-600 text-white">BAJO COSTO</span>
                            )}
                            {p.margen_bajo && (
                              <span className="px-2 py-0.5 mr-1 rounded text-[10px] font-black bg-amber-500 text-white">MARGEN &lt; 10%</span>
                            )}
                            <span className="text-slate-600 dark:text-slate-300">{p.motivo || p.origen || ""}</span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ) : (
            <div className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 overflow-hidden shadow-sm">
              {loadingPromos ? (
                <div className="flex justify-center py-12"><Loader2 className="w-6 h-6 animate-spin text-rose-600" /></div>
              ) : (
                <div className="overflow-x-auto max-h-[600px]">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 dark:bg-slate-900 text-[10px] font-extrabold text-slate-400 uppercase sticky top-0">
                      <tr>
                        <th className="py-3 px-4">Promoción</th>
                        <th className="py-3 px-4">Usuario Creó</th>
                        <th className="py-3 px-4">Tipo / Beneficio</th>
                        <th className="py-3 px-4 text-right">Aporte Tienda vs Prov.</th>
                        <th className="py-3 px-4">Vigencia</th>
                        <th className="py-3 px-4 text-center">Estado</th>
                        <th className="py-3 px-4">Alerta</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
                      {promos.map((pr) => (
                        <tr key={pr.id} className={pr.alerta ? "bg-rose-50/60 dark:bg-rose-950/20" : "hover:bg-slate-50"}>
                          <td className="py-2.5 px-4 font-bold">{pr.nombre}</td>
                          <td className="py-2.5 px-4">{pr.usuario_registro}</td>
                          <td className="py-2.5 px-4 font-mono">
                            {pr.precio_fijo_promocional ? `Fijo: ${formatPYG(pr.precio_fijo_promocional)}` : `${pr.tipo} (${pr.valor || 0})`}
                          </td>
                          <td className="py-2.5 px-4 text-right font-mono">
                            Tienda {pr.porcentaje_aporte_tienda}% / Prov. {pr.porcentaje_aporte_proveedor}%
                          </td>
                          <td className="py-2.5 px-4 font-mono text-slate-500">{pr.valido_desde || "—"} al {pr.valido_hasta || "—"}</td>
                          <td className="py-2.5 px-4 text-center">
                            <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${pr.activo ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"}`}>
                              {pr.activo ? "ACTIVA" : pr.estado || "INACTIVA"}
                            </span>
                          </td>
                          <td className="py-2.5 px-4">
                            {pr.vende_bajo_costo ? (
                              <span className="px-2 py-0.5 rounded text-[10px] font-black bg-rose-600 text-white">VENDE BAJO COSTO</span>
                            ) : pr.alerta ? (
                              <span className="px-2 py-0.5 rounded text-[10px] font-bold bg-amber-500 text-white">APORTE TIENDA &ge; 50%</span>
                            ) : (
                              <span className="text-emerald-600 font-bold">OK</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* TAB 4: STOCK & ANULACIONES                                          */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {tab === "stock" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 bg-white dark:bg-slate-800 p-4 rounded-2xl border border-slate-200 dark:border-slate-700">
            <div className="flex flex-wrap items-center gap-2 flex-1">
              <div className="relative min-w-[240px]">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  value={stockSearch}
                  onChange={(e) => setStockSearch(e.target.value)}
                  placeholder="Buscar motivo, usuario, proveedor, comprobante..."
                  className="w-full pl-8 pr-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-600 bg-slate-50 dark:bg-slate-900"
                />
              </div>
              <input
                value={stockUsuario}
                onChange={(e) => setStockUsuario(e.target.value)}
                placeholder="Filtrar por usuario..."
                className="px-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-600 bg-white dark:bg-slate-900"
              />
            </div>
            <button
              onClick={() =>
                exportToExcel(
                  stockVoids.map((s) => ({
                    Fecha: formatDateTime(s.created_at),
                    Fuente: s.fuente,
                    Accion: s.accion,
                    Usuario: s.usuario_nombre,
                    Sector_o_Proveedor: s.rol_o_sector || "",
                    Descripcion: s.descripcion,
                    Monto: s.monto_gs || 0,
                  })),
                  "Stock_Anulaciones",
                  "Auditoria_Stock_y_Anulaciones"
                )
              }
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
            >
              <FileSpreadsheet className="w-3.5 h-3.5" /> Exportar Excel
            </button>
          </div>

          <div className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 overflow-hidden shadow-sm">
            {loadingStockVoids ? (
              <div className="flex justify-center py-12"><Loader2 className="w-6 h-6 animate-spin text-rose-600" /></div>
            ) : (
              <div className="overflow-x-auto max-h-[600px]">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 dark:bg-slate-900 text-[10px] font-extrabold text-slate-400 uppercase sticky top-0">
                    <tr>
                      <th className="py-3 px-4">Fecha / Hora</th>
                      <th className="py-3 px-4">Tipo / Fuente</th>
                      <th className="py-3 px-4">Usuario / Responsable</th>
                      <th className="py-3 px-4">Sector / Proveedor</th>
                      <th className="py-3 px-4">Detalle / Motivo</th>
                      <th className="py-3 px-4 text-right">Monto</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-700">
                    {stockVoids.map((s) => (
                      <tr key={s.id} className="hover:bg-slate-50 dark:hover:bg-slate-700/30">
                        <td className="py-2.5 px-4 font-mono text-slate-500 whitespace-nowrap">{formatDateTime(s.created_at)}</td>
                        <td className="py-2.5 px-4">
                          <span className={`px-2 py-0.5 rounded text-[10px] font-bold border ${NIVEL_COLOR[s.nivel_riesgo] || ""}`}>
                            {s.accion}
                          </span>
                        </td>
                        <td className="py-2.5 px-4 font-bold">{s.usuario_nombre}</td>
                        <td className="py-2.5 px-4 text-slate-500">{s.rol_o_sector || "—"}</td>
                        <td className="py-2.5 px-4 max-w-md">{s.descripcion}</td>
                        <td className="py-2.5 px-4 text-right font-mono font-bold whitespace-nowrap">
                          {s.monto_gs ? formatPYG(s.monto_gs) : "—"}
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

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* TAB 5: CHAT AGENTE IA                                               */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {tab === "chat" && (
        <div className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-sm flex flex-col h-[560px]">
          <div className="flex-1 overflow-y-auto p-4 space-y-3">
            {messages.map((m, idx) => (
              <div key={idx} className={`flex gap-2.5 ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                {m.role === "assistant" && (
                  <div className="w-7 h-7 rounded-full bg-rose-100 dark:bg-rose-950 text-rose-600 flex items-center justify-center shrink-0">
                    <Bot className="w-4 h-4" />
                  </div>
                )}
                <div
                  className={`max-w-[75%] px-3.5 py-2.5 rounded-2xl text-xs whitespace-pre-wrap ${
                    m.role === "user"
                      ? "bg-rose-600 text-white"
                      : "bg-slate-100 dark:bg-slate-900 text-slate-800 dark:text-slate-200"
                  }`}
                >
                  {m.text}
                </div>
              </div>
            ))}
            <div ref={chatEndRef} />
          </div>

          <div className="px-4 py-2 flex flex-wrap gap-1.5 border-t border-slate-100 dark:border-slate-700">
            {suggestedPrompts.map((p) => (
              <button
                key={p}
                onClick={() => handleSendChat(p)}
                className="px-2.5 py-1 text-[11px] rounded-full bg-slate-100 dark:bg-slate-900 hover:bg-rose-50 text-slate-700 dark:text-slate-300 cursor-pointer"
              >
                {p}
              </button>
            ))}
          </div>

          <div className="p-3 border-t border-slate-200 dark:border-slate-700 flex gap-2">
            <input
              value={inputMsg}
              onChange={(e) => setInputMsg(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSendChat()}
              placeholder="Preguntá sobre descuentos, cajeros o eventos críticos..."
              className="flex-1 px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-600 bg-slate-50 dark:bg-slate-900"
            />
            <button
              onClick={() => handleSendChat()}
              disabled={sending}
              className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold flex items-center gap-1 cursor-pointer disabled:opacity-50"
            >
              {sending ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
              Enviar
            </button>
          </div>
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════ */}
      {/* MODAL DETALLE EVENTO                                                */}
      {/* ════════════════════════════════════════════════════════════════════ */}
      {selectedEvent && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-900 rounded-2xl max-w-lg w-full max-h-[90vh] flex flex-col overflow-hidden shadow-xl border border-slate-200 dark:border-slate-700">
            <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between shrink-0">
              <div className="flex items-center gap-2">
                <span className={`px-2 py-0.5 rounded text-[10px] font-bold border ${NIVEL_COLOR[selectedEvent.nivel_riesgo] || ""}`}>
                  {selectedEvent.nivel_riesgo}
                </span>
                <h3 className="text-sm font-black">{selectedEvent.tipo_evento_label || selectedEvent.accion}</h3>
              </div>
              <button onClick={() => setSelectedEvent(null)} className="p-1 rounded-lg hover:bg-slate-100 cursor-pointer">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 flex-1 overflow-y-auto space-y-3 text-xs">
              <p className="font-bold text-slate-800 dark:text-slate-100">{selectedEvent.descripcion}</p>
              <div className="grid grid-cols-2 gap-2 bg-slate-50 dark:bg-slate-800 p-3 rounded-xl">
                <div><span className="text-slate-400">Fecha:</span> <span className="font-mono font-bold">{formatDateTime(selectedEvent.created_at)}</span></div>
                <div><span className="text-slate-400">Cajero / Usuario:</span> <span className="font-bold">{selectedEvent.cajero || selectedEvent.usuario}</span></div>
                <div><span className="text-slate-400">Autorizó:</span> <span className="font-bold">{selectedEvent.autorizado_por || "—"}</span></div>
                <div><span className="text-slate-400">Monto:</span> <span className="font-mono font-bold">{selectedEvent.monto_gs ? formatPYG(selectedEvent.monto_gs) : "—"}</span></div>
              </div>
              {selectedEvent.detalles && (
                <pre className="text-[11px] bg-slate-950 text-slate-200 p-3 rounded-xl overflow-x-auto">
                  {JSON.stringify(selectedEvent.detalles, null, 2)}
                </pre>
              )}
            </div>
            <div className="p-3 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex justify-end shrink-0">
              <button
                onClick={() => setSelectedEvent(null)}
                className="px-4 py-1.5 rounded-xl bg-slate-900 text-white text-xs font-bold cursor-pointer"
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
