import { useEffect, useState } from "react"
import { Building, Loader2, RefreshCw, Search, Sparkles, X, TrendingUp, CreditCard, Calendar, Zap, CheckCircle2 } from "lucide-react"
import { api } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"

interface ConvenioItem {
  id: string
  razon_social: string
  ci?: string
  ruc?: string
  telefono?: string
  extra_club_numero?: string
  empresa_vinculada_nombre: string
  empresa_vinculada_ruc?: string
  linea_credito_mensual: number
  consumo_historico: number
  cantidad_compras: number
  ultima_compra?: string | null
  saldo_deuda: number
}

export function ConveniosTab() {
  const toast = useToast()
  const [empresas, setEmpresas] = useState<string[]>([])
  const [items, setItems] = useState<ConvenioItem[]>([])
  const [loading, setLoading] = useState(true)
  const [empresaFilter, setEmpresaFilter] = useState("")
  const [search, setSearch] = useState("")

  // Modal detalle + análisis IA + ofertas 1 clic
  const [selected, setSelected] = useState<ConvenioItem | null>(null)
  const [detail, setDetail] = useState<any>(null)
  const [loadingDetail, setLoadingDetail] = useState(false)
  const [loadingAi, setLoadingAi] = useState(false)
  const [activatingOfferId, setActivatingOfferId] = useState<string | null>(null)
  const [activatedOffers, setActivatedOffers] = useState<Record<string, boolean>>({})

  const loadList = async (emp = empresaFilter, q = search) => {
    setLoading(true)
    try {
      const res = await api.loyalty.convenios({ empresa: emp || undefined, search: q || undefined })
      setEmpresas(res.empresas || [])
      setItems(res.items || [])
    } catch {
      setItems([])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    const t = setTimeout(() => {
      loadList(empresaFilter, search)
    }, 250)
    return () => clearTimeout(t)
  }, [empresaFilter, search])

  const openCustomerDetail = async (item: ConvenioItem) => {
    setSelected(item)
    setDetail(null)
    setActivatedOffers({})
    setLoadingDetail(true)
    setLoadingAi(true)

    try {
      const fast = await api.loyalty.convenioDetail(item.id, { include_ai: false })
      setDetail(fast)
    } catch {
      setDetail(null)
    } finally {
      setLoadingDetail(false)
    }

    try {
      const full = await api.loyalty.convenioDetail(item.id, { include_ai: true, force_ai: false })
      setDetail(full)
    } catch {
      // mantiene el detalle mensual si IA falla
    } finally {
      setLoadingAi(false)
    }
  }

  const handleActivateOffer = async (offer: any) => {
    if (!selected) return
    setActivatingOfferId(offer.product_id)
    try {
      await api.customer360.createOffer({
        customer_id: selected.id,
        product_id: offer.product_id,
        titulo: offer.titulo,
        descripcion: offer.descripcion,
        tipo: "precio_fijo",
        valor: offer.precio_oferta,
        dias_validez: 7,
      })
      setActivatedOffers((prev) => ({ ...prev, [offer.product_id]: true }))
      toast.success("Oferta activada", `${offer.producto} a ${formatPYG(offer.precio_oferta)} lista en caja por 7 días`)
    } catch (e: any) {
      toast.error("No se pudo activar la oferta", e?.message || "Error al crear oferta en Customer 360")
    } finally {
      setActivatingOfferId(null)
    }
  }

  const reanalyzeWithQwen = async () => {
    if (!selected) return
    setLoadingAi(true)
    try {
      const full = await api.loyalty.convenioDetail(selected.id, { include_ai: true, force_ai: true })
      setDetail(full)
    } finally {
      setLoadingAi(false)
    }
  }

  const totals = items.reduce(
    (acc, it) => ({
      linea: acc.linea + (it.linea_credito_mensual || 0),
      consumo: acc.consumo + (it.consumo_historico || 0),
      deuda: acc.deuda + (it.saldo_deuda || 0),
    }),
    { linea: 0, consumo: 0, deuda: 0 }
  )

  return (
    <div className="space-y-4">
      {/* KPIs resumen */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800">
          <p className="text-[11px] font-bold uppercase text-slate-400">Clientes en Convenio</p>
          <p className="text-2xl font-black text-slate-900 dark:text-white mt-1">{items.length}</p>
        </div>
        <div className="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800">
          <p className="text-[11px] font-bold uppercase text-slate-400">Línea Mensual Total</p>
          <p className="text-xl font-black text-emerald-600 dark:text-emerald-400 mt-1 whitespace-nowrap">
            {formatPYG(totals.linea)}
          </p>
        </div>
        <div className="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800">
          <p className="text-[11px] font-bold uppercase text-slate-400">Consumo Histórico</p>
          <p className="text-xl font-black text-purple-600 dark:text-purple-400 mt-1 whitespace-nowrap">
            {formatPYG(totals.consumo)}
          </p>
        </div>
        <div className="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800">
          <p className="text-[11px] font-bold uppercase text-slate-400">Saldo Deuda Vigente</p>
          <p className="text-xl font-black text-rose-600 dark:text-rose-400 mt-1 whitespace-nowrap">
            {formatPYG(totals.deuda)}
          </p>
        </div>
      </div>

      {/* Filtros */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800 flex flex-wrap gap-3 items-center">
        <div className="flex items-center gap-2 min-w-[240px]">
          <Building className="w-4 h-4 text-purple-500 shrink-0" />
          <select
            value={empresaFilter}
            onChange={(e) => setEmpresaFilter(e.target.value)}
            className="input text-xs font-semibold py-2"
          >
            <option value="">Todos los convenios ({empresas.length} empresas)</option>
            {empresas.map((emp) => (
              <option key={emp} value={emp}>
                {emp}
              </option>
            ))}
          </select>
        </div>

        <div className="relative flex-1 min-w-[220px]">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Buscar cliente por nombre, CI, RUC o empresa..."
            className="input pl-9 text-xs py-2 w-full"
          />
        </div>

        <button
          type="button"
          onClick={() => loadList(empresaFilter, search)}
          className="px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 flex items-center gap-1.5"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          Actualizar
        </button>
      </div>

      {/* Tabla */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 overflow-hidden shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 dark:bg-slate-800/80 uppercase text-[10px] font-black tracking-wider text-slate-400 border-b border-slate-200 dark:border-slate-800">
              <tr>
                <th className="p-3.5">Cliente</th>
                <th className="p-3.5">Convenio / Empresa</th>
                <th className="p-3.5 text-right">Línea Crédito Mensual</th>
                <th className="p-3.5 text-right">Consumo Histórico</th>
                <th className="p-3.5 text-right">Saldo Deuda</th>
                <th className="p-3.5 text-center">Última Compra</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {loading ? (
                <tr>
                  <td colSpan={6} className="p-10 text-center text-slate-400">
                    <Loader2 className="w-5 h-5 animate-spin mx-auto mb-2 text-purple-500" />
                    Cargando clientes de convenios...
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="p-10 text-center text-slate-400">
                    No se encontraron clientes con convenio para este filtro.
                  </td>
                </tr>
              ) : (
                items.map((it) => (
                  <tr
                    key={it.id}
                    onClick={() => openCustomerDetail(it)}
                    className="hover:bg-purple-50/50 dark:hover:bg-purple-950/20 cursor-pointer transition-colors"
                  >
                    <td className="p-3.5">
                      <p className="font-bold text-slate-900 dark:text-white">{it.razon_social}</p>
                      <p className="text-[11px] text-slate-400 font-mono">
                        {it.ci ? `CI: ${it.ci}` : it.ruc ? `RUC: ${it.ruc}` : "Sin doc."}
                      </p>
                    </td>
                    <td className="p-3.5">
                      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-bold bg-purple-100 text-purple-800 dark:bg-purple-950/60 dark:text-purple-300">
                        <Building className="w-3 h-3" />
                        {it.empresa_vinculada_nombre}
                      </span>
                    </td>
                    <td className="p-3.5 text-right font-mono font-bold text-emerald-600 dark:text-emerald-400 whitespace-nowrap">
                      {formatPYG(it.linea_credito_mensual || 0)}
                    </td>
                    <td className="p-3.5 text-right font-mono font-black text-slate-800 dark:text-slate-100 whitespace-nowrap">
                      <div>{formatPYG(it.consumo_historico || 0)}</div>
                      <div className="text-[10px] font-normal text-slate-400">{it.cantidad_compras} tickets</div>
                    </td>
                    <td className="p-3.5 text-right font-mono font-bold whitespace-nowrap">
                      {it.saldo_deuda > 0 ? (
                        <span className="text-rose-600 dark:text-rose-400">{formatPYG(it.saldo_deuda)}</span>
                      ) : (
                        <span className="text-slate-400 font-normal">{formatPYG(0)}</span>
                      )}
                    </td>
                    <td className="p-3.5 text-center text-slate-500 whitespace-nowrap">
                      {it.ultima_compra || "—"}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Modal Canónico: Consumo Mensual + Análisis Qwen */}
      {selected && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4">
          <div className="w-full max-w-4xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
            {/* Cabecera fija */}
            <div className="shrink-0 flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <h3 className="text-base font-black text-slate-900 dark:text-white truncate">
                    {selected.razon_social}
                  </h3>
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-purple-100 text-purple-800 dark:bg-purple-950/60 dark:text-purple-300">
                    {selected.empresa_vinculada_nombre}
                  </span>
                </div>
                <p className="text-xs text-slate-500 mt-0.5 font-mono">
                  {selected.ci ? `CI: ${selected.ci}` : ""} {selected.ruc ? `· RUC: ${selected.ruc}` : ""}
                  {selected.telefono ? ` · Tel: ${selected.telefono}` : ""}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelected(null)}
                className="p-2 rounded-xl text-slate-400 hover:text-slate-700 hover:bg-slate-200/60 dark:hover:bg-slate-800"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Cuerpo scrolleable */}
            <div className="flex-1 overflow-y-auto p-6 space-y-6">
              {loadingDetail ? (
                <div className="py-12 text-center text-slate-400 text-xs">
                  <Loader2 className="w-6 h-6 animate-spin mx-auto mb-2 text-purple-500" />
                  Cargando consumo mensual...
                </div>
              ) : (
                <>
                  {/* KPIs del cliente */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700">
                      <p className="text-[10px] font-bold uppercase text-slate-400 flex items-center gap-1">
                        <CreditCard className="w-3 h-3 text-emerald-500" /> Línea Mensual
                      </p>
                      <p className="text-base font-black text-emerald-600 dark:text-emerald-400 mt-1 whitespace-nowrap">
                        {formatPYG(detail?.customer?.linea_credito_mensual ?? selected.linea_credito_mensual ?? 0)}
                      </p>
                    </div>
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700">
                      <p className="text-[10px] font-bold uppercase text-slate-400 flex items-center gap-1">
                        <TrendingUp className="w-3 h-3 text-purple-500" /> Consumo Histórico
                      </p>
                      <p className="text-base font-black text-slate-900 dark:text-white mt-1 whitespace-nowrap">
                        {formatPYG(detail?.resumen?.consumo_historico ?? selected.consumo_historico ?? 0)}
                      </p>
                    </div>
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700">
                      <p className="text-[10px] font-bold uppercase text-slate-400">Ticket Promedio</p>
                      <p className="text-base font-black text-slate-900 dark:text-white mt-1 whitespace-nowrap">
                        {formatPYG(detail?.resumen?.ticket_promedio ?? 0)}
                      </p>
                    </div>
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700">
                      <p className="text-[10px] font-bold uppercase text-slate-400">Saldo Deuda</p>
                      <p className={`text-base font-black mt-1 whitespace-nowrap ${
                        (detail?.customer?.saldo_deuda ?? selected.saldo_deuda) > 0
                          ? "text-rose-600 dark:text-rose-400"
                          : "text-slate-400"
                      }`}>
                        {formatPYG(detail?.customer?.saldo_deuda ?? selected.saldo_deuda ?? 0)}
                      </p>
                    </div>
                  </div>

                  {/* Consumo detallado por mes */}
                  <section className="space-y-2.5">
                    <h4 className="text-xs font-black uppercase tracking-wider text-slate-700 dark:text-slate-200 flex items-center gap-1.5">
                      <Calendar className="w-4 h-4 text-purple-500" /> Consumo Detallado por Mes (Últimos 12 meses)
                    </h4>
                    {(!detail?.consumo_mensual || detail.consumo_mensual.length === 0) ? (
                      <p className="text-xs text-slate-400 italic py-3">Sin compras registradas en los últimos 12 meses.</p>
                    ) : (
                      <div className="border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden">
                        <table className="w-full text-xs">
                          <thead className="bg-slate-50 dark:bg-slate-800/70 text-[10px] uppercase text-slate-400 font-bold">
                            <tr>
                              <th className="p-2.5 text-left">Mes</th>
                              <th className="p-2.5 text-center">Compras</th>
                              <th className="p-2.5 text-right">Total Consumido</th>
                              <th className="p-2.5 text-right">% Línea Mensual</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                            {detail.consumo_mensual.map((m: any) => (
                              <tr key={m.mes}>
                                <td className="p-2.5 font-mono font-bold text-slate-700 dark:text-slate-200">{m.mes}</td>
                                <td className="p-2.5 text-center text-slate-600 dark:text-slate-300">{m.cantidad_compras}</td>
                                <td className="p-2.5 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">
                                  {formatPYG(m.total_consumido)}
                                </td>
                                <td className="p-2.5 text-right">
                                  <div className="inline-flex items-center gap-2">
                                    <div className="w-16 h-1.5 bg-slate-200 dark:bg-slate-700 rounded-full overflow-hidden">
                                      <div
                                        className={`h-full ${m.pct_linea > 90 ? "bg-rose-500" : "bg-emerald-500"}`}
                                        style={{ width: `${Math.min(100, m.pct_linea)}%` }}
                                      />
                                    </div>
                                    <span className="font-mono text-[11px] font-bold text-slate-600 dark:text-slate-300 w-10 text-right">
                                      {m.pct_linea}%
                                    </span>
                                  </div>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </section>

                  {/* Análisis de Hábitos de Compra por Agente Qwen */}
                  <section className="space-y-3 bg-gradient-to-br from-purple-50/80 to-indigo-50/50 dark:from-purple-950/30 dark:to-indigo-950/20 rounded-2xl p-4 border border-purple-200/80 dark:border-purple-900/50">
                    <div className="flex items-center justify-between gap-2">
                      <h4 className="text-xs font-black uppercase tracking-wider text-purple-900 dark:text-purple-200 flex items-center gap-1.5">
                        <Sparkles className="w-4 h-4 text-purple-600" />
                        Análisis de Hábitos de Compra · Agente Qwen ({detail?.ai_model || "qwen3:4b"})
                      </h4>
                      {detail?.ai_cached && (
                        <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-purple-200/70 dark:bg-purple-900/60 text-purple-800 dark:text-purple-200">
                          Caché
                        </span>
                      )}
                    </div>

                    {loadingAi ? (
                      <div className="py-6 flex items-center justify-center gap-2 text-xs text-purple-700 dark:text-purple-300">
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Analizando historial, categorías y horarios con Qwen...
                      </div>
                    ) : detail?.ai_analysis?.error ? (
                      <p className="text-xs text-rose-600 dark:text-rose-400">{detail.ai_analysis.error}</p>
                    ) : detail?.ai_analysis ? (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                        {[
                          { key: "perfil_comprador", label: "Perfil del Comprador" },
                          { key: "habitos_frecuencia", label: "Frecuencia y Horarios" },
                          { key: "categorias_preferidas", label: "Categorías y Productos Top" },
                          { key: "salud_crediticia", label: "Uso de Línea y Salud Crediticia" },
                        ].map(
                          (f) =>
                            detail.ai_analysis[f.key] && (
                              <div
                                key={f.key}
                                className="bg-white/90 dark:bg-slate-900/80 rounded-xl p-3 border border-purple-100 dark:border-purple-900/40"
                              >
                                <p className="text-[10px] font-black uppercase text-purple-600 dark:text-purple-400 mb-1">
                                  {f.label}
                                </p>
                                <p className="text-slate-700 dark:text-slate-200 leading-relaxed">
                                  {detail.ai_analysis[f.key]}
                                </p>
                              </div>
                            )
                        )}
                        {detail.ai_analysis.recomendacion_comercial && (
                          <div className="md:col-span-2 bg-emerald-50/90 dark:bg-emerald-950/40 rounded-xl p-3 border border-emerald-200 dark:border-emerald-800">
                            <p className="text-[10px] font-black uppercase text-emerald-700 dark:text-emerald-300 mb-1">
                              Recomendación Comercial
                            </p>
                            <p className="text-emerald-900 dark:text-emerald-100 leading-relaxed font-medium">
                              {detail.ai_analysis.recomendacion_comercial}
                            </p>
                          </div>
                        )}
                        {Array.isArray(detail.ai_analysis.ofertas_sugeridas) && detail.ai_analysis.ofertas_sugeridas.length > 0 && (
                          <div className="md:col-span-2 space-y-2 pt-1">
                            <p className="text-[10px] font-black uppercase text-purple-700 dark:text-purple-300 flex items-center gap-1">
                              <Zap className="w-3.5 h-3.5 text-amber-500" /> Ofertas Directas Sugeridas (Activar en Caja a 1 Clic)
                            </p>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                              {detail.ai_analysis.ofertas_sugeridas.map((of: any) => {
                                const isDone = Boolean(activatedOffers[of.product_id])
                                const isBusy = activatingOfferId === of.product_id
                                return (
                                  <div
                                    key={of.product_id}
                                    className="bg-white dark:bg-slate-900 rounded-xl p-3 border border-purple-200 dark:border-purple-800 flex flex-col justify-between gap-2"
                                  >
                                    <div>
                                      <p className="font-bold text-slate-900 dark:text-white text-xs truncate" title={of.producto}>
                                        {of.producto}
                                      </p>
                                      <p className="text-[11px] text-slate-500 mt-0.5 line-clamp-2">{of.descripcion}</p>
                                      <div className="flex items-center gap-2 mt-1.5 font-mono">
                                        <span className="text-xs font-black text-emerald-600 dark:text-emerald-400">
                                          {formatPYG(of.precio_oferta)}
                                        </span>
                                        <span className="text-[10px] text-slate-400 line-through">
                                          {formatPYG(of.precio_normal)}
                                        </span>
                                      </div>
                                    </div>
                                    <button
                                      type="button"
                                      disabled={isDone || isBusy}
                                      onClick={() => handleActivateOffer(of)}
                                      className={`w-full py-1.5 px-3 rounded-lg text-[11px] font-bold flex items-center justify-center gap-1.5 transition-colors ${
                                        isDone
                                          ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                                          : "bg-amber-500 hover:bg-amber-600 text-white"
                                      }`}
                                    >
                                      {isBusy ? (
                                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                      ) : isDone ? (
                                        <>
                                          <CheckCircle2 className="w-3.5 h-3.5" /> Activa en Caja (7 días)
                                        </>
                                      ) : (
                                        <>
                                          <Zap className="w-3.5 h-3.5" /> Activar Oferta 1 Clic
                                        </>
                                      )}
                                    </button>
                                  </div>
                                )
                              })}
                            </div>
                          </div>
                        )}
                      </div>
                    ) : (
                      <p className="text-xs text-slate-400 italic">Sin análisis generado.</p>
                    )}
                  </section>
                </>
              )}
            </div>

            {/* Pie fijo */}
            <div className="shrink-0 flex items-center justify-between px-6 py-3 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
              <button
                type="button"
                onClick={reanalyzeWithQwen}
                disabled={loadingAi}
                className="px-4 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 disabled:opacity-50 text-white text-xs font-bold flex items-center gap-1.5 transition-colors"
              >
                <Sparkles className={`w-3.5 h-3.5 ${loadingAi ? "animate-spin" : ""}`} />
                Re-analizar con Qwen
              </button>
              <button
                type="button"
                onClick={() => setSelected(null)}
                className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800"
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
