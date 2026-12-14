import { useState, useEffect, useMemo, useCallback } from "react"
import {
  Zap, Clock, Calendar, ShieldAlert, TrendingUp, TrendingDown,
  ShoppingCart, Percent, Save, Plus, Trash2, RefreshCw, Loader2,
  CheckCircle2, Pause, Play, Search, X, Layers, BarChart2, Award
} from "lucide-react"
import {
  api,
  type Promotion,
  type Category,
  type Product,
  type HoraLocaAnalyticsResponse,
} from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"

interface HoraLocaPanelProps {
  promotions: Promotion[]
  categories: Category[]
  onReloadPromotions: () => Promise<void> | void
}

const DIAS_SEMANA = [
  { id: 1, label: "Lun" },
  { id: 2, label: "Mar" },
  { id: 3, label: "Mié" },
  { id: 4, label: "Jue" },
  { id: 5, label: "Vie" },
  { id: 6, label: "Sáb" },
  { id: 0, label: "Dom" },
]

function getAsuncionTodayStr(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Asuncion",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date())
}

function getAsuncionMonthEndStr(): string {
  const today = getAsuncionTodayStr()
  const [y, m] = today.split("-").map(Number)
  const lastDay = new Date(y, m, 0).getDate()
  return `${y}-${String(m).padStart(2, "0")}-${String(lastDay).padStart(2, "0")}`
}

export function HoraLocaPanel({
  promotions,
  categories,
  onReloadPromotions,
}: HoraLocaPanelProps) {
  const toast = useToast()

  const horaLocaPromos = useMemo(
    () =>
      promotions.filter(
        (p) => Boolean(p.es_hora_loca) || (p.aplica_a === "carrito" && Boolean(p.horario_desde && p.horario_hasta))
      ),
    [promotions]
  )

  const [selectedId, setSelectedId] = useState<string>("")
  const [creatingNew, setCreatingNew] = useState(false)

  // Form state
  const [nombre, setNombre] = useState("Hora Loca Extra")
  const [valorPct, setValorPct] = useState<number>(10)
  const [validoDesde, setValidoDesde] = useState<string>(getAsuncionTodayStr)
  const [validoHasta, setValidoHasta] = useState<string>(getAsuncionMonthEndStr)
  const [horarioDesde, setHorarioDesde] = useState("19:00")
  const [horarioHasta, setHorarioHasta] = useState("21:00")
  const [diasSemana, setDiasSemana] = useState<number[]>([1, 2, 3, 4])
  const [excluirEnPromocion, setExcluirEnPromocion] = useState(true)
  const [excluirCatIds, setExcluirCatIds] = useState<string[]>([])
  const [excluirProdIds, setExcluirProdIds] = useState<string[]>([])
  const [excluirProdCache, setExcluirProdCache] = useState<Record<string, Product>>({})
  const [excluirFechas, setExcluirFechas] = useState<string[]>([])
  const [newExFecha, setNewExFecha] = useState("")
  const [catSearch, setCatSearch] = useState("")
  const [prodSearch, setProdSearch] = useState("")
  const [prodResults, setProdResults] = useState<Product[]>([])
  const [searchingProd, setSearchingProd] = useState(false)

  const [saving, setSaving] = useState(false)
  const [baselineDays, setBaselineDays] = useState<number>(28)
  const [analytics, setAnalytics] = useState<HoraLocaAnalyticsResponse | null>(null)
  const [loadingAnalytics, setLoadingAnalytics] = useState(false)

  const selectedPromo = useMemo(
    () => horaLocaPromos.find((p) => p.id === selectedId) || null,
    [horaLocaPromos, selectedId]
  )

  // Auto-select first Hora Loca if available
  useEffect(() => {
    if (!creatingNew && !selectedId && horaLocaPromos.length > 0) {
      setSelectedId(horaLocaPromos[0].id)
    }
  }, [horaLocaPromos, selectedId, creatingNew])

  // Sync form from selected promo
  useEffect(() => {
    if (creatingNew) return
    if (!selectedPromo) return
    setNombre(selectedPromo.nombre || "Hora Loca Extra")
    setValorPct(Number(selectedPromo.valor ?? 10))
    setValidoDesde(selectedPromo.valido_desde || getAsuncionTodayStr())
    setValidoHasta(selectedPromo.valido_hasta || getAsuncionMonthEndStr())
    setHorarioDesde(selectedPromo.horario_desde ? String(selectedPromo.horario_desde).slice(0, 5) : "19:00")
    setHorarioHasta(selectedPromo.horario_hasta ? String(selectedPromo.horario_hasta).slice(0, 5) : "21:00")
    setDiasSemana(selectedPromo.dias_semana && selectedPromo.dias_semana.length > 0 ? selectedPromo.dias_semana : [1, 2, 3, 4])
    setExcluirEnPromocion(selectedPromo.excluir_en_promocion ?? true)
    setExcluirCatIds((selectedPromo.excluir_categoria_ids || []).map(String))
    setExcluirProdIds((selectedPromo.excluir_producto_ids || []).map(String))
    setExcluirFechas((selectedPromo.excluir_fechas || []).map(String))
  }, [selectedPromo, creatingNew])

  const loadAnalytics = useCallback(async () => {
    if (!selectedPromo || creatingNew) {
      setAnalytics(null)
      return
    }
    setLoadingAnalytics(true)
    try {
      const data = await api.promotions.horaLocaAnalytics(selectedPromo.id, baselineDays)
      setAnalytics(data)
    } catch (err: any) {
      console.error("Error cargando analytics Hora Loca:", err)
    } finally {
      setLoadingAnalytics(false)
    }
  }, [selectedPromo, creatingNew, baselineDays])

  useEffect(() => {
    loadAnalytics()
  }, [loadAnalytics])

  // Search products for puntual exclusion
  useEffect(() => {
    const q = prodSearch.trim()
    if (q.length < 2) {
      setProdResults([])
      return
    }
    const timer = setTimeout(async () => {
      setSearchingProd(true)
      try {
        const res = await api.products.list({ search: q, limit: 10 })
        setProdResults(res || [])
      } catch {
        setProdResults([])
      } finally {
        setSearchingProd(false)
      }
    }, 300)
    return () => clearTimeout(timer)
  }, [prodSearch])

  const toggleDia = (dayId: number) => {
    setDiasSemana((prev) =>
      prev.includes(dayId) ? prev.filter((d) => d !== dayId) : [...prev, dayId]
    )
  }

  const toggleCat = (catId: string) => {
    setExcluirCatIds((prev) =>
      prev.includes(catId) ? prev.filter((c) => c !== catId) : [...prev, catId]
    )
  }

  const addExcludedProduct = (p: Product) => {
    setExcluirProdCache((prev) => ({ ...prev, [p.id]: p }))
    setExcluirProdIds((prev) => (prev.includes(p.id) ? prev : [...prev, p.id]))
    setProdSearch("")
    setProdResults([])
  }

  const removeExcludedProduct = (pid: string) => {
    setExcluirProdIds((prev) => prev.filter((id) => id !== pid))
  }

  const addExceptionDate = () => {
    if (!newExFecha) return
    setExcluirFechas((prev) => (prev.includes(newExFecha) ? prev : [...prev, newExFecha].sort()))
    setNewExFecha("")
  }

  const startNewHoraLoca = () => {
    setCreatingNew(true)
    setSelectedId("")
    setNombre("Hora Loca Extra")
    setValorPct(10)
    setValidoDesde(getAsuncionTodayStr())
    setValidoHasta(getAsuncionMonthEndStr())
    setHorarioDesde("19:00")
    setHorarioHasta("21:00")
    setDiasSemana([1, 2, 3, 4])
    setExcluirEnPromocion(true)
    // Pre-sugerir categorías de bebidas (cervezas/gaseosas) si existen por nombre
    const bebidaCats = categories
      .filter((c) => /cerveza|gaseosa|bebida/i.test(c.nombre))
      .map((c) => c.id)
    setExcluirCatIds(bebidaCats)
    setExcluirProdIds([])
    setExcluirFechas([])
    setAnalytics(null)
  }

  const handleSave = async () => {
    if (!nombre.trim()) {
      toast.error("Ingresá un nombre para la campaña")
      return
    }
    if (diasSemana.length === 0) {
      toast.error("Seleccioná al menos un día de la semana")
      return
    }
    if (valorPct <= 0 || valorPct > 90) {
      toast.error("El porcentaje de descuento debe estar entre 1% y 90%")
      return
    }
    setSaving(true)
    try {
      const payload = {
        nombre: nombre.trim(),
        descripcion: `Hora Loca ${valorPct}% OFF (${horarioDesde} a ${horarioHasta}) — compite con escala mayorista (gana el menor precio).`,
        tipo: "porcentaje",
        valor: valorPct,
        aplica_a: "carrito",
        es_hora_loca: true,
        excluir_en_promocion: excluirEnPromocion,
        excluir_categoria_ids: excluirCatIds,
        excluir_producto_ids: excluirProdIds,
        excluir_fechas: excluirFechas,
        valido_desde: validoDesde,
        valido_hasta: validoHasta,
        horario_desde: horarioDesde,
        horario_hasta: horarioHasta,
        dias_semana: diasSemana,
        combinable: false,
        activo: selectedPromo && !creatingNew ? selectedPromo.activo : true,
        estado: selectedPromo && !creatingNew ? selectedPromo.estado : "activa",
      }
      if (selectedPromo && !creatingNew) {
        await api.promotions.update(selectedPromo.id, payload)
        toast.success("Regla de Hora Loca actualizada y sincronizada con cajas")
      } else {
        const created = await api.promotions.create(payload)
        setCreatingNew(false)
        setSelectedId(created.id)
        toast.success("Campaña Hora Loca creada y activada en cajas")
      }
      await onReloadPromotions()
      await loadAnalytics()
    } catch (err: any) {
      toast.error(err?.message || "No se pudo guardar la Hora Loca")
    } finally {
      setSaving(false)
    }
  }

  const handleToggleActive = async () => {
    if (!selectedPromo) return
    try {
      await api.promotions.toggle(selectedPromo.id)
      toast.success(selectedPromo.activo ? "Hora Loca pausada" : "Hora Loca activada")
      await onReloadPromotions()
    } catch (err: any) {
      toast.error(err?.message || "No se pudo cambiar el estado")
    }
  }

  const filteredCategories = useMemo(() => {
    const q = catSearch.trim().toLowerCase()
    const list = q ? categories.filter((c) => c.nombre.toLowerCase().includes(q)) : categories
    return [...list].sort((a, b) => {
      const aSel = excluirCatIds.includes(a.id) ? 0 : 1
      const bSel = excluirCatIds.includes(b.id) ? 0 : 1
      if (aSel !== bSel) return aSel - bSel
      return a.nombre.localeCompare(b.nombre)
    })
  }, [categories, catSearch, excluirCatIds])

  const maxHourlyVal = useMemo(() => {
    if (!analytics?.serie_horaria?.length) return 1
    return Math.max(
      1,
      ...analytics.serie_horaria.map((h) => Math.max(h.ventas_actual_pyg, h.ventas_baseline_pyg))
    )
  }, [analytics])

  const renderLiftBadge = (val: number) => {
    const positive = val >= 0
    return (
      <span
        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-extrabold ${
          positive
            ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
            : "bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
        }`}
      >
        {positive ? <TrendingUp className="w-3 h-3" /> : <TrendingDown className="w-3 h-3" />}
        {positive ? "+" : ""}
        {val.toFixed(1)}%
      </span>
    )
  }

  return (
    <div className="space-y-6">
      {/* Selector superior de campañas Hora Loca */}
      <div className="bg-gradient-to-r from-amber-500/10 via-orange-500/10 to-rose-500/10 dark:from-amber-950/40 dark:via-orange-950/30 dark:to-slate-900 border border-amber-500/30 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-xl bg-gradient-to-tr from-amber-500 to-orange-600 text-white flex items-center justify-center shadow-md shadow-amber-500/25">
            <Zap className="w-6 h-6" />
          </div>
          <div>
            <h2 className="text-sm font-extrabold text-slate-900 dark:text-white flex items-center gap-2">
              Motor de Hora Loca & Campañas Horarias
              {selectedPromo && !creatingNew && (
                <span
                  className={`text-[10px] px-2 py-0.5 rounded-full font-bold ${
                    selectedPromo.activo
                      ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/70 dark:text-emerald-300"
                      : "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                  }`}
                >
                  {selectedPromo.activo ? "ACTIVA EN CAJAS" : "PAUSADA"}
                </span>
              )}
            </h2>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Reglas globales por días y franja horaria (America/Asuncion). Compite automáticamente contra precios de escala: siempre rige el más barato.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {horaLocaPromos.length > 0 && (
            <select
              value={creatingNew ? "" : selectedId}
              onChange={(e) => {
                setCreatingNew(false)
                setSelectedId(e.target.value)
              }}
              className="text-xs font-bold px-3 py-2 rounded-xl border border-amber-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white"
            >
              {horaLocaPromos.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.activo ? "⚡" : "⏸️"} {p.nombre} ({p.valor}% OFF · {String(p.horario_desde || "").slice(0, 5)}-{String(p.horario_hasta || "").slice(0, 5)})
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={startNewHoraLoca}
            className="px-3.5 py-2 rounded-xl bg-amber-600 hover:bg-amber-500 text-white text-xs font-bold flex items-center gap-1.5 shadow-sm cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            Nueva Hora Loca
          </button>
        </div>
      </div>

      {/* GRID PRINCIPAL: CONFIGURACIÓN (IZQ) + KPIs PERFORMANCE (DER) */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
        {/* PANEL DE CONFIGURACIÓN */}
        <div className="xl:col-span-5 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-5 space-y-5 shadow-xs">
          <div className="flex items-center justify-between border-b border-gray-100 dark:border-slate-800 pb-3">
            <h3 className="text-sm font-extrabold text-slate-900 dark:text-white flex items-center gap-2">
              <Clock className="w-4 h-4 text-amber-500" />
              {creatingNew || !selectedPromo ? "Configurar Nueva Hora Loca" : "Editar Regla Vigente"}
            </h3>
            {selectedPromo && !creatingNew && (
              <button
                type="button"
                onClick={handleToggleActive}
                className={`px-3 py-1.5 rounded-xl text-[11px] font-bold flex items-center gap-1.5 cursor-pointer transition ${
                  selectedPromo.activo
                    ? "bg-slate-100 hover:bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                    : "bg-emerald-600 hover:bg-emerald-500 text-white"
                }`}
              >
                {selectedPromo.activo ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                {selectedPromo.activo ? "Pausar" : "Activar"}
              </button>
            )}
          </div>

          {/* Nombre y % Descuento */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-1">
                Nombre de la campaña
              </label>
              <input
                type="text"
                value={nombre}
                onChange={(e) => setNombre(e.target.value)}
                placeholder="Ej. Hora Loca Navidad"
                className="w-full text-xs px-3 py-2 rounded-xl border border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-1">
                Descuento (%)
              </label>
              <div className="relative">
                <input
                  type="number"
                  min={1}
                  max={90}
                  value={valorPct}
                  onChange={(e) => setValorPct(Number(e.target.value))}
                  className="w-full text-xs font-extrabold px-3 py-2 pr-7 rounded-xl border border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
                />
                <Percent className="w-3.5 h-3.5 text-slate-400 absolute right-2.5 top-1/2 -translate-y-1/2" />
              </div>
            </div>
          </div>

          {/* Toggles de Días de la Semana */}
          <div>
            <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-2">
              Días activos (togglear)
            </label>
            <div className="grid grid-cols-7 gap-1.5">
              {DIAS_SEMANA.map((d) => {
                const active = diasSemana.includes(d.id)
                return (
                  <button
                    key={d.id}
                    type="button"
                    onClick={() => toggleDia(d.id)}
                    className={`py-2 rounded-xl text-xs font-extrabold transition cursor-pointer border ${
                      active
                        ? "bg-amber-500 text-white border-amber-600 shadow-sm"
                        : "bg-slate-50 dark:bg-slate-800/70 text-slate-500 dark:text-slate-400 border-gray-200 dark:border-slate-700 hover:bg-slate-100"
                    }`}
                  >
                    {d.label}
                  </button>
                )
              })}
            </div>
          </div>

          {/* Franja Horaria y Vigencia */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-1">
                Hora inicio
              </label>
              <input
                type="time"
                value={horarioDesde}
                onChange={(e) => setHorarioDesde(e.target.value)}
                className="w-full text-xs px-2.5 py-2 rounded-xl border border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-1">
                Hora fin
              </label>
              <input
                type="time"
                value={horarioHasta}
                onChange={(e) => setHorarioHasta(e.target.value)}
                className="w-full text-xs px-2.5 py-2 rounded-xl border border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-1">
                Válido desde
              </label>
              <input
                type="date"
                value={validoDesde}
                onChange={(e) => setValidoDesde(e.target.value)}
                className="w-full text-xs px-2.5 py-2 rounded-xl border border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-1">
                Válido hasta
              </label>
              <input
                type="date"
                value={validoHasta}
                onChange={(e) => setValidoHasta(e.target.value)}
                className="w-full text-xs px-2.5 py-2 rounded-xl border border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
              />
            </div>
          </div>

          {/* Fechas de Excepción */}
          <div className="bg-slate-50 dark:bg-slate-950/60 border border-gray-200 dark:border-slate-800 rounded-xl p-3 space-y-2">
            <label className="block text-[11px] font-bold text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
              <Calendar className="w-3.5 h-3.5 text-rose-500" />
              Fechas de excepción (días donde NO aplica, ej. 24/12 o 31/12)
            </label>
            <div className="flex gap-2">
              <input
                type="date"
                value={newExFecha}
                onChange={(e) => setNewExFecha(e.target.value)}
                className="text-xs px-2.5 py-1.5 rounded-lg border border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white"
              />
              <button
                type="button"
                onClick={addExceptionDate}
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-white text-xs font-bold cursor-pointer"
              >
                Agregar excepción
              </button>
            </div>
            {excluirFechas.length > 0 && (
              <div className="flex flex-wrap gap-1.5 pt-1">
                {excluirFechas.map((f) => (
                  <span
                    key={f}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-bold bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                  >
                    {f}
                    <button
                      type="button"
                      onClick={() => setExcluirFechas((prev) => prev.filter((x) => x !== f))}
                      className="hover:text-rose-900 cursor-pointer"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>

          {/* Reglas de competencia */}
          <div className="space-y-2.5 bg-amber-50/70 dark:bg-amber-950/20 border border-amber-200 dark:border-amber-900/50 rounded-xl p-3">
            <label className="flex items-start gap-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={excluirEnPromocion}
                onChange={(e) => setExcluirEnPromocion(e.target.checked)}
                className="mt-0.5 rounded text-amber-600 focus:ring-amber-500"
              />
              <div>
                <span className="text-xs font-bold text-slate-900 dark:text-white block">
                  Excluir productos que ya tienen otra promoción activa
                </span>
                <span className="text-[11px] text-slate-600 dark:text-slate-400">
                  Evita acumular el {valorPct}% sobre ofertas del encarte (ej. cortes de asado o electrodomésticos).
                </span>
              </div>
            </label>
            <div className="flex items-start gap-2 text-[11px] text-amber-800 dark:text-amber-300 pt-1 border-t border-amber-200/70 dark:border-amber-900/40">
              <CheckCircle2 className="w-3.5 h-3.5 mt-0.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
              <span>
                <b>Competencia con Escala Mayorista:</b> en caja rige automáticamente el menor precio entre la escala por cantidad y la Hora Loca (nunca se acumulan).
              </span>
            </div>
          </div>

          {/* Categorías Excluidas */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <label className="text-[11px] font-bold text-slate-700 dark:text-slate-300">
                Categorías excluidas ({excluirCatIds.length})
              </label>
              {excluirCatIds.length > 0 && (
                <button
                  type="button"
                  onClick={() => setExcluirCatIds([])}
                  className="text-[11px] text-rose-600 hover:underline font-bold cursor-pointer"
                >
                  Limpiar
                </button>
              )}
            </div>
            <input
              type="text"
              value={catSearch}
              onChange={(e) => setCatSearch(e.target.value)}
              placeholder="Filtrar categorías (ej. Cervezas, Gaseosas)..."
              className="w-full text-xs px-3 py-1.5 rounded-xl border border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
            />
            <div className="max-h-40 overflow-y-auto flex flex-wrap gap-1.5 p-2 rounded-xl border border-gray-100 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40">
              {filteredCategories.map((cat) => {
                const excluded = excluirCatIds.includes(cat.id)
                return (
                  <button
                    key={cat.id}
                    type="button"
                    onClick={() => toggleCat(cat.id)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-bold transition cursor-pointer border ${
                      excluded
                        ? "bg-rose-600 text-white border-rose-700 shadow-xs"
                        : "bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 border-gray-200 dark:border-slate-700 hover:border-rose-300"
                    }`}
                  >
                    {excluded ? "✕ " : ""}
                    {cat.nombre}
                  </button>
                )
              })}
            </div>
          </div>

          {/* Productos Puntuales Excluidos */}
          <div className="space-y-2">
            <label className="block text-[11px] font-bold text-slate-700 dark:text-slate-300">
              Productos puntuales excluidos ({excluirProdIds.length})
            </label>
            <div className="relative">
              <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input
                type="text"
                value={prodSearch}
                onChange={(e) => setProdSearch(e.target.value)}
                placeholder="Buscar producto a excluir por nombre o SKU..."
                className="w-full text-xs pl-8 pr-3 py-1.5 rounded-xl border border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-white"
              />
              {searchingProd && <Loader2 className="w-3.5 h-3.5 animate-spin absolute right-3 top-1/2 -translate-y-1/2 text-amber-500" />}
            </div>
            {prodResults.length > 0 && (
              <div className="border border-gray-200 dark:border-slate-700 rounded-xl bg-white dark:bg-slate-900 max-h-36 overflow-y-auto divide-y divide-gray-100 dark:divide-slate-800">
                {prodResults.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => addExcludedProduct(p)}
                    className="w-full text-left px-3 py-2 text-xs hover:bg-amber-50 dark:hover:bg-slate-800 flex items-center justify-between cursor-pointer"
                  >
                    <span className="font-semibold text-slate-800 dark:text-slate-200 truncate">{p.nombre}</span>
                    <span className="text-[10px] text-slate-400 font-mono ml-2 shrink-0">{p.sku}</span>
                  </button>
                ))}
              </div>
            )}
            {excluirProdIds.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {excluirProdIds.map((pid) => (
                  <span
                    key={pid}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-bold bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300"
                  >
                    {excluirProdCache[pid]?.nombre || `SKU ${pid.slice(0, 8)}`}
                    <button
                      type="button"
                      onClick={() => removeExcludedProduct(pid)}
                      className="hover:text-rose-600 cursor-pointer"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={handleSave}
            disabled={saving}
            className="w-full py-2.5 rounded-xl bg-gradient-to-r from-amber-500 to-orange-600 hover:from-amber-400 hover:to-orange-500 text-white text-xs font-extrabold flex items-center justify-center gap-2 shadow-lg shadow-amber-500/20 cursor-pointer disabled:opacity-60"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            {selectedPromo && !creatingNew ? "Guardar Cambios y Sincronizar Cajas" : "Crear y Activar Hora Loca"}
          </button>
        </div>

        {/* PANEL DE KPIs E INFORMES DE PERFORMANCE */}
        <div className="xl:col-span-7 space-y-5">
          {!selectedPromo || creatingNew ? (
            <div className="bg-white dark:bg-slate-900 border border-dashed border-gray-300 dark:border-slate-700 rounded-2xl p-12 text-center text-slate-500 dark:text-slate-400">
              <BarChart2 className="w-10 h-10 mx-auto mb-3 text-amber-500 opacity-70" />
              <p className="text-sm font-bold text-slate-700 dark:text-slate-200">
                Guardá o seleccioná una campaña Hora Loca para ver los KPIs comparativos
              </p>
              <p className="text-xs mt-1">
                Vas a poder comparar las ventas en la franja horaria contra la misma franja sin Hora Loca, ver el efecto halo y cuántas veces ganó la escala mayorista.
              </p>
            </div>
          ) : loadingAnalytics && !analytics ? (
            <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-12 flex items-center justify-center gap-2 text-xs text-slate-500">
              <Loader2 className="w-5 h-5 animate-spin text-amber-500" />
              Calculando performance de franja horaria vs período base...
            </div>
          ) : analytics ? (
            <>
              {/* Barra de contexto y selector de baseline */}
              <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
                <div className="text-xs space-y-0.5">
                  <div className="font-extrabold text-slate-900 dark:text-white flex items-center gap-2">
                    <span>Informe Comparativo · Franja {analytics.horario_desde} a {analytics.horario_hasta} hs</span>
                  </div>
                  <p className="text-[11px] text-slate-500">
                    Actual ({analytics.valido_desde} al {analytics.valido_hasta}, {analytics.periodo_actual.dias_operativos} días c/ ventas) vs Base sin Hora Loca ({analytics.baseline_desde} al {analytics.baseline_hasta}, {analytics.periodo_baseline.dias_operativos} días)
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={baselineDays}
                    onChange={(e) => setBaselineDays(Number(e.target.value))}
                    className="text-xs font-bold px-2.5 py-1.5 rounded-xl border border-gray-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-800 dark:text-slate-200"
                  >
                    <option value={14}>Base: 14 días previos</option>
                    <option value={28}>Base: 28 días previos (4 sem)</option>
                    <option value={60}>Base: 60 días previos</option>
                  </select>
                  <button
                    type="button"
                    onClick={loadAnalytics}
                    disabled={loadingAnalytics}
                    className="p-2 rounded-xl border border-gray-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
                    title="Actualizar KPIs"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${loadingAnalytics ? "animate-spin text-amber-500" : "text-slate-500"}`} />
                  </button>
                </div>
              </div>

              {/* Alcance de Catálogo */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-3.5">
                  <div className="text-[10px] font-bold uppercase text-slate-400">Productos Elegibles</div>
                  <div className="text-lg font-black text-emerald-600 dark:text-emerald-400 mt-0.5">
                    {analytics.productos_elegibles_count.toLocaleString("es-PY")}
                  </div>
                </div>
                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-3.5">
                  <div className="text-[10px] font-bold uppercase text-slate-400">Excl. Categoría</div>
                  <div className="text-lg font-black text-rose-600 dark:text-rose-400 mt-0.5">
                    {analytics.productos_excluidos_categoria_count.toLocaleString("es-PY")}
                  </div>
                </div>
                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-3.5">
                  <div className="text-[10px] font-bold uppercase text-slate-400">Excl. Otra Promo</div>
                  <div className="text-lg font-black text-amber-600 dark:text-amber-400 mt-0.5">
                    {analytics.productos_excluidos_promo_count.toLocaleString("es-PY")}
                  </div>
                </div>
                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-3.5">
                  <div className="text-[10px] font-bold uppercase text-slate-400">Ganó Escala vs HL</div>
                  <div className="text-lg font-black text-indigo-600 dark:text-indigo-400 mt-0.5">
                    {analytics.items_escala_ganadora_count} <span className="text-[11px] font-semibold text-slate-400">/ {analytics.items_hora_loca_count} HL</span>
                  </div>
                </div>
              </div>

              {/* KPIs Comparativos Principales */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-bold text-slate-500">Ventas en la Franja</span>
                    {renderLiftBadge(analytics.lift_ventas_pct)}
                  </div>
                  <div className="text-xl font-black text-slate-900 dark:text-white whitespace-nowrap">
                    {formatPYG(analytics.periodo_actual.ventas_total_pyg)}
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Base sin HL: {formatPYG(analytics.periodo_baseline.ventas_total_pyg)} ({analytics.periodo_baseline.dias_operativos}d)
                  </div>
                </div>

                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-bold text-slate-500">Tickets en la Franja</span>
                    {renderLiftBadge(analytics.lift_tickets_pct)}
                  </div>
                  <div className="text-xl font-black text-slate-900 dark:text-white">
                    {analytics.periodo_actual.tickets_count.toLocaleString("es-PY")}
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Base sin HL: {analytics.periodo_baseline.tickets_count.toLocaleString("es-PY")} tickets · {analytics.periodo_actual.items_por_ticket} ítems/tk
                  </div>
                </div>

                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-bold text-slate-500">Ticket Promedio</span>
                    {renderLiftBadge(analytics.lift_ticket_promedio_pct)}
                  </div>
                  <div className="text-xl font-black text-slate-900 dark:text-white whitespace-nowrap">
                    {formatPYG(analytics.periodo_actual.ticket_promedio_pyg)}
                  </div>
                  <div className="text-[11px] text-slate-400">
                    Base sin HL: {formatPYG(analytics.periodo_baseline.ticket_promedio_pyg)}
                  </div>
                </div>
              </div>

              {/* Rentabilidad & Efecto Halo */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4">
                  <div className="text-[11px] font-bold text-slate-500">Descuento Cedido (Hora Loca)</div>
                  <div className="text-lg font-black text-rose-600 dark:text-rose-400 mt-1 whitespace-nowrap">
                    {formatPYG(analytics.periodo_actual.descuento_total_pyg)}
                  </div>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    Ventas c/ HL: {formatPYG(analytics.periodo_actual.ventas_con_hora_loca_pyg)}
                  </div>
                </div>

                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4">
                  <div className="text-[11px] font-bold text-slate-500">Efecto Halo (Sin Descuento)</div>
                  <div className="text-lg font-black text-blue-600 dark:text-blue-400 mt-1 whitespace-nowrap">
                    {formatPYG(analytics.periodo_actual.ventas_halo_sin_descuento_pyg)}
                  </div>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    Bebidas, ofertas y escalas vendidas en la franja
                  </div>
                </div>

                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4">
                  <div className="text-[11px] font-bold text-slate-500">Margen Bruto en Franja</div>
                  <div className="text-lg font-black text-emerald-600 dark:text-emerald-400 mt-1 whitespace-nowrap">
                    {formatPYG(analytics.periodo_actual.margen_bruto_pyg)} ({analytics.periodo_actual.margen_bruto_pct}%)
                  </div>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    Base sin HL: {analytics.periodo_baseline.margen_bruto_pct}%
                  </div>
                </div>
              </div>

              {/* Comparativa por Hora */}
              {analytics.serie_horaria.length > 0 && (
                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4 space-y-3">
                  <h4 className="text-xs font-extrabold text-slate-800 dark:text-white flex items-center gap-2">
                    <Clock className="w-4 h-4 text-amber-500" />
                    Comparativa por Hora (Con Hora Loca vs Base sin Hora Loca)
                  </h4>
                  <div className="space-y-2.5">
                    {analytics.serie_horaria.map((h) => {
                      const pctAct = Math.round((h.ventas_actual_pyg / maxHourlyVal) * 100)
                      const pctBase = Math.round((h.ventas_baseline_pyg / maxHourlyVal) * 100)
                      return (
                        <div key={h.hora} className="space-y-1">
                          <div className="flex justify-between text-[11px] font-bold">
                            <span className="text-slate-700 dark:text-slate-300">{h.hora} hs</span>
                            <span className="text-slate-500">
                              Actual: <b className="text-amber-600 dark:text-amber-400">{formatPYG(h.ventas_actual_pyg)}</b> ({h.tickets_actual} tk) · Base: {formatPYG(h.ventas_baseline_pyg)} ({h.tickets_baseline} tk)
                            </span>
                          </div>
                          <div className="space-y-1">
                            <div className="h-2 bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden">
                              <div className="h-full bg-amber-500 rounded-full" style={{ width: `${pctAct}%` }} />
                            </div>
                            <div className="h-1.5 bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden">
                              <div className="h-full bg-slate-400 dark:bg-slate-600 rounded-full" style={{ width: `${pctBase}%` }} />
                            </div>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </div>
              )}

              {/* Top Productos & Top Categorías */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4">
                  <h4 className="text-xs font-extrabold text-slate-800 dark:text-white mb-3 flex items-center gap-1.5">
                    <Award className="w-4 h-4 text-amber-500" />
                    Top Productos en la Franja
                  </h4>
                  {analytics.top_productos.length === 0 ? (
                    <p className="text-xs text-slate-400 py-4 text-center">Sin ventas registradas aún en esta franja.</p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-[11px]">
                        <thead className="text-slate-400 border-b border-gray-100 dark:border-slate-800">
                          <tr>
                            <th className="py-1.5 text-left">Producto</th>
                            <th className="py-1.5 text-right">Unid.</th>
                            <th className="py-1.5 text-right">Venta</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-100 dark:divide-slate-800/60">
                          {analytics.top_productos.map((tp, idx) => (
                            <tr key={`${tp.id}-${idx}`}>
                              <td className="py-1.5 pr-2 font-semibold text-slate-700 dark:text-slate-300 truncate max-w-[170px]">{tp.nombre}</td>
                              <td className="py-1.5 text-right font-mono text-slate-500">{tp.unidades}</td>
                              <td className="py-1.5 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">{formatPYG(tp.ventas_pyg)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4">
                  <h4 className="text-xs font-extrabold text-slate-800 dark:text-white mb-3 flex items-center gap-1.5">
                    <Layers className="w-4 h-4 text-indigo-500" />
                    Top Categorías en la Franja
                  </h4>
                  {analytics.top_categorias.length === 0 ? (
                    <p className="text-xs text-slate-400 py-4 text-center">Sin ventas registradas aún en esta franja.</p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-[11px]">
                        <thead className="text-slate-400 border-b border-gray-100 dark:border-slate-800">
                          <tr>
                            <th className="py-1.5 text-left">Categoría</th>
                            <th className="py-1.5 text-right">Unid.</th>
                            <th className="py-1.5 text-right">Venta</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-100 dark:divide-slate-800/60">
                          {analytics.top_categorias.map((tc, idx) => (
                            <tr key={`${tc.id}-${idx}`}>
                              <td className="py-1.5 pr-2 font-semibold text-slate-700 dark:text-slate-300 truncate max-w-[170px]">{tc.nombre}</td>
                              <td className="py-1.5 text-right font-mono text-slate-500">{tc.unidades}</td>
                              <td className="py-1.5 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">{formatPYG(tc.ventas_pyg)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>

              {/* Evolución Diaria en la Franja */}
              {analytics.serie_diaria.length > 0 && (
                <div className="bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-800 rounded-2xl p-4">
                  <h4 className="text-xs font-extrabold text-slate-800 dark:text-white mb-3">
                    Detalle Diario en la Franja ({analytics.horario_desde} - {analytics.horario_hasta})
                  </h4>
                  <div className="overflow-x-auto max-h-60 overflow-y-auto">
                    <table className="w-full text-[11px]">
                      <thead className="text-slate-400 border-b border-gray-100 dark:border-slate-800 sticky top-0 bg-white dark:bg-slate-900">
                        <tr>
                          <th className="py-1.5 text-left">Fecha</th>
                          <th className="py-1.5 text-left">Estado</th>
                          <th className="py-1.5 text-right">Tickets</th>
                          <th className="py-1.5 text-right">Ticket Prom.</th>
                          <th className="py-1.5 text-right">Descuento</th>
                          <th className="py-1.5 text-right">Venta Total</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100 dark:divide-slate-800/60">
                        {analytics.serie_diaria.map((d) => (
                          <tr key={d.fecha}>
                            <td className="py-1.5 font-mono text-slate-700 dark:text-slate-300">
                              {d.dia_semana} {d.fecha}
                            </td>
                            <td className="py-1.5">
                              {d.en_hora_loca ? (
                                <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300">
                                  ⚡ Hora Loca
                                </span>
                              ) : (
                                <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-slate-100 text-slate-500 dark:bg-slate-800">
                                  Día normal
                                </span>
                              )}
                            </td>
                            <td className="py-1.5 text-right font-mono">{d.tickets}</td>
                            <td className="py-1.5 text-right font-mono whitespace-nowrap">{formatPYG(d.ticket_promedio_pyg)}</td>
                            <td className="py-1.5 text-right font-mono text-rose-600 dark:text-rose-400 whitespace-nowrap">{formatPYG(d.descuento_pyg)}</td>
                            <td className="py-1.5 text-right font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">{formatPYG(d.ventas_pyg)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </>
          ) : null}
        </div>
      </div>
    </div>
  )
}
