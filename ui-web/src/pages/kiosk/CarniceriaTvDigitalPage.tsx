import { useState, useEffect, useCallback, useMemo, useRef } from "react"
import { useSearchParams } from "react-router-dom"
import {
  Flame, Beef, Sparkles, Maximize2,
  ShieldCheck, Tag, RefreshCw, AlertCircle,
  ChevronLeft, ChevronRight, Pause, Play,
  TrendingDown, Sun, Moon
} from "lucide-react"
import { api, type TvCutItem, type TvCutsResponse } from "../../api"

const SLIDE_DURATION_SEC = 9

function getGridLayout(width: number, height: number): { cols: number; rows: number; isCompact: boolean } {
  if (width < 640) {
    return { cols: 1, rows: 4, isCompact: true }
  }
  if (width < 900) {
    return { cols: 2, rows: height < 650 ? 2 : 3, isCompact: height < 760 }
  }
  // Pantallas TV / Desktop (>= 900px, incluye 960x540, 1280x720, 1366x768, 1920x1080)
  const rows = height < 820 ? 2 : 3
  return { cols: 3, rows, isCompact: height < 760 }
}

// Fallback temático gourmet conciso
function CutThumbnail({ corte, isLight, compact }: { corte: TvCutItem; isLight: boolean; compact?: boolean }) {
  const [imgError, setImgError] = useState(false)
  const isCerdo = (corte.categoria || "").toLowerCase().includes("cerdo")
  const label = isCerdo ? "CERDO" : "BOVINO"
  const sizeClass = compact ? "w-14 h-14 xl:w-20 xl:h-20 rounded-xl" : "w-16 h-16 xl:w-24 xl:h-24 rounded-2xl"

  if (corte.imagen_url && !imgError) {
    return (
      <div className={`${sizeClass} overflow-hidden border shadow-md shrink-0 ${
        isLight ? "border-slate-200 bg-slate-100" : "border-slate-700/80 bg-slate-950"
      }`}>
        <img src={corte.imagen_url} alt={corte.nombre} onError={() => setImgError(true)} className="w-full h-full object-cover" />
      </div>
    )
  }

  const bgGradient = isLight
    ? isCerdo ? "from-amber-100 via-orange-50 to-amber-200 border-amber-300 text-amber-800" : "from-red-100 via-rose-50 to-red-200 border-red-300 text-red-800"
    : isCerdo ? "from-amber-950/80 via-orange-950/50 to-slate-900 border-amber-800/60 text-amber-400" : "from-red-950/90 via-rose-950/50 to-slate-900 border-red-800/60 text-red-400"

  return (
    <div className={`${sizeClass} flex flex-col items-center justify-center shrink-0 border shadow-md relative overflow-hidden bg-gradient-to-br ${bgGradient}`}>
      <Beef className={`${compact ? "w-7 h-7" : "w-9 h-9"} drop-shadow-sm relative z-10`} />
      <span className={`text-[9px] font-black uppercase tracking-wider relative z-10 mt-0.5 ${isLight ? "text-slate-700" : "text-slate-300"}`}>
        {label}
      </span>
    </div>
  )
}

export default function CarniceriaTvDigitalPage() {
  const [searchParams] = useSearchParams()
  const companyId = searchParams.get("company_id") || undefined

  // Modo Claro / Oscuro con soporte en URL y persistencia local
  const [isLight, setIsLight] = useState<boolean>(() => {
    const p = searchParams.get("theme")
    if (p === "light") return true
    if (p === "dark") return false
    try { return localStorage.getItem("tv_carniceria_theme") === "light" } catch { return false }
  })

  const toggleTheme = () => {
    setIsLight((prev) => {
      const next = !prev
      try { localStorage.setItem("tv_carniceria_theme", next ? "light" : "dark") } catch {}
      return next
    })
  }

  const [tvData, setTvData] = useState<TvCutsResponse | null>(null)
  const tvDataRef = useRef<TvCutsResponse | null>(null)
  tvDataRef.current = tvData

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [time, setTime] = useState(new Date())
  const [lastSync, setLastSync] = useState<Date>(new Date())

  // Layout dinámico según resolución real de la TV
  const [layout, setLayout] = useState(() =>
    typeof window !== "undefined"
      ? getGridLayout(window.innerWidth, window.innerHeight)
      : { cols: 3, rows: 2, isCompact: true }
  )

  useEffect(() => {
    const onResize = () => setLayout(getGridLayout(window.innerWidth, window.innerHeight))
    window.addEventListener("resize", onResize)
    return () => window.removeEventListener("resize", onResize)
  }, [])

  const itemsPerPage = layout.cols * layout.rows

  // Carrusel
  const [currentPage, setCurrentPage] = useState(0)
  const [progress, setProgress] = useState(0)
  const [isPaused, setIsPaused] = useState(false)
  const isPausedRef = useRef(isPaused)
  isPausedRef.current = isPaused

  // Reloj
  useEffect(() => {
    const timer = setInterval(() => setTime(new Date()), 1000)
    return () => clearInterval(timer)
  }, [])

  // Carga de datos
  const fetchTvCuts = useCallback(async (isSilent = false) => {
    if (!isSilent) setLoading(true)
    try {
      const data = await api.supermer.butchery.tvCuts(companyId)
      if (data?.cuts) {
        setTvData(data)
        setLastSync(new Date())
        setError(null)
      }
    } catch (err: any) {
      if (!tvDataRef.current) setError(err?.message || "No se pudo conectar con el servidor de precios")
    } finally {
      if (!isSilent) setLoading(false)
    }
  }, [companyId])

  useEffect(() => {
    fetchTvCuts(false)
    const interval = setInterval(() => fetchTvCuts(true), 20000)
    return () => clearInterval(interval)
  }, [fetchTvCuts])

  // Auto-recarga automática para pantallas TV/Kiosco cuando hay un nuevo deploy
  const initialIndexHashRef = useRef<string | null>(null)
  useEffect(() => {
    const checkForUpdates = async () => {
      try {
        if ("serviceWorker" in navigator) {
          const reg = await navigator.serviceWorker.getRegistration()
          reg?.update().catch(() => {})
        }
        const res = await fetch(`/index.html?t=${Date.now()}`, { cache: "no-store" })
        if (!res.ok) return
        const html = await res.text()
        const match = html.match(/\/assets\/index-[a-zA-Z0-9_-]+\.js/)
        const bundle = match ? match[0] : null
        if (!bundle) return
        if (!initialIndexHashRef.current) {
          initialIndexHashRef.current = bundle
        } else if (initialIndexHashRef.current !== bundle) {
          window.location.reload()
        }
      } catch {
        // Silencioso si hay micro-corte de red; reintenta en el próximo ciclo
      }
    }

    const onSwControllerChange = () => {
      window.location.reload()
    }
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.addEventListener("controllerchange", onSwControllerChange)
    }

    checkForUpdates()
    const updateTimer = setInterval(checkForUpdates, 60000)
    return () => {
      clearInterval(updateTimer)
      if ("serviceWorker" in navigator) {
        navigator.serviceWorker.removeEventListener("controllerchange", onSwControllerChange)
      }
    }
  }, [])

  const visibleCortes = useMemo(() => tvData?.cuts?.filter((c) => c.visible_en_tv) || [], [tvData])

  const pages = useMemo(() => {
    const chunks: TvCutItem[][] = []
    for (let i = 0; i < visibleCortes.length; i += itemsPerPage) {
      chunks.push(visibleCortes.slice(i, i + itemsPerPage))
    }
    return chunks
  }, [visibleCortes, itemsPerPage])

  const totalPages = pages.length || 1

  useEffect(() => {
    if (currentPage >= totalPages && totalPages > 0) {
      setCurrentPage(0)
      setProgress(0)
    }
  }, [currentPage, totalPages])

  // Temporizador de rotación
  useEffect(() => {
    if (totalPages <= 1) return
    const tick = 100
    const step = (tick / (SLIDE_DURATION_SEC * 1000)) * 100

    const timer = setInterval(() => {
      if (isPausedRef.current) return
      setProgress((prev) => {
        if (prev + step >= 100) {
          setCurrentPage((curr) => (curr + 1) % totalPages)
          return 0
        }
        return prev + step
      })
    }, tick)

    return () => clearInterval(timer)
  }, [totalPages])

  const formatPYG = (n: number) => Math.round(n || 0).toLocaleString("es-PY")
  const formatBRL = (n?: number) => n && n > 0 ? Number(n).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : null

  const formattedDate = useMemo(() => time.toLocaleDateString("es-PY", { weekday: "long", day: "numeric", month: "long", year: "numeric" }), [time])
  const formattedTime = useMemo(() => time.toLocaleTimeString("es-PY", { hour: "2-digit", minute: "2-digit", second: "2-digit" }), [time])

  const currentCortes = pages[currentPage] || []
  const currentOffersCount = useMemo(() => currentCortes.filter((c) => c.en_promo).length, [currentCortes])
  const cotizacionBrl = tvData?.cotizacion_brl || 1100

  // Clases semánticas por tema
  const t = {
    bg: isLight ? "bg-slate-100 text-slate-800" : "bg-[#070A0F] text-slate-100",
    border: isLight ? "border-slate-200" : "border-slate-800/90",
    headerTitle: isLight ? "text-slate-900" : "text-white",
    cardNormal: isLight ? "bg-white border-slate-200 shadow-lg shadow-slate-200/50" : "bg-slate-900/80 border-slate-800/90 shadow-xl shadow-slate-950/60",
    cardPromo: isLight
      ? "bg-gradient-to-br from-red-50 via-white to-amber-50/80 border-2 border-red-500 shadow-xl ring-2 ring-red-400/40"
      : "bg-gradient-to-br from-red-950/70 via-slate-900/95 to-amber-950/60 border-2 border-amber-500/90 shadow-[0_0_35px_rgba(245,158,11,0.35)] ring-2 ring-amber-500/60",
    priceNormal: isLight ? "text-slate-950" : "text-white",
    pricePromo: isLight ? "text-red-600 drop-shadow-sm" : "text-amber-400 drop-shadow-[0_4px_25px_rgba(251,191,36,0.5)]",
    cutName: (isPromo: boolean) => isLight ? (isPromo ? "text-red-950" : "text-slate-900") : (isPromo ? "text-amber-100" : "text-white"),
    brlBadge: isLight ? "text-emerald-800 bg-emerald-50 border-emerald-300" : "text-emerald-300 bg-emerald-950/60 border-emerald-800/60",
  }

  const isCompact = layout.isCompact

  return (
    <div
      className={`h-screen w-screen flex flex-col justify-between select-none overflow-hidden font-sans transition-colors duration-300 ${
        isCompact ? "p-3 sm:p-4" : "p-5 lg:p-6"
      } ${t.bg}`}
      onMouseEnter={() => setIsPaused(true)}
      onMouseLeave={() => setIsPaused(false)}
    >
      {/* ── CABECERA ── */}
      <header className={`shrink-0 flex items-center justify-between gap-3 border-b ${
        isCompact ? "pb-2.5 mb-2.5" : "pb-4 mb-3"
      } ${t.border}`}>
        <div className="flex items-center gap-3 sm:gap-4 min-w-0">
          <div className={`${
            isCompact ? "w-11 h-11 rounded-xl" : "w-14 h-14 xl:w-16 xl:h-16 rounded-2xl"
          } bg-gradient-to-br from-red-600 via-rose-600 to-amber-600 flex items-center justify-center shadow-xl shadow-red-600/40 border border-red-500/40 shrink-0`}>
            <Flame className={`${isCompact ? "w-6 h-6" : "w-8 h-8 xl:w-9 xl:h-9"} text-white animate-pulse`} />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 sm:gap-2 flex-wrap">
              <span className="text-[10px] sm:text-xs font-black tracking-widest uppercase bg-red-600 text-white px-2 sm:px-2.5 py-0.5 rounded-md shadow-md whitespace-nowrap">
                EXTRA SUPERMERCADO
              </span>
              <span className={`flex items-center gap-1.5 text-[10px] sm:text-xs font-bold px-2 sm:px-2.5 py-0.5 rounded-md border whitespace-nowrap ${
                isLight ? "bg-emerald-100 text-emerald-800 border-emerald-300" : "bg-emerald-950/70 text-emerald-400 border-emerald-800/60"
              }`}>
                <span className="w-1.5 h-1.5 sm:w-2 sm:h-2 rounded-full bg-emerald-500 animate-ping" />
                PRECIOS EN VIVO
              </span>
              <span className={`flex items-center gap-1 text-[10px] sm:text-xs font-black px-2 sm:px-2.5 py-0.5 rounded-md shadow-sm border whitespace-nowrap ${
                isLight ? "bg-white text-emerald-800 border-emerald-300" : "bg-emerald-950/80 text-emerald-300 border-emerald-500/50"
              }`}>
                <span>🇧🇷</span> R$&nbsp;1&nbsp;=&nbsp;₲&nbsp;{formatPYG(cotizacionBrl)}
              </span>
              {currentOffersCount > 0 && (
                <span className="flex items-center gap-1 text-[10px] sm:text-xs font-black bg-gradient-to-r from-red-600 via-rose-600 to-amber-600 text-white border border-amber-400/80 px-2 sm:px-2.5 py-0.5 rounded-md shadow-lg shadow-red-600/30 whitespace-nowrap">
                  <Sparkles className="w-3 h-3 text-yellow-300" />
                  {currentOffersCount} {currentOffersCount === 1 ? "OFERTA" : "OFERTAS"}
                </span>
              )}
            </div>
            <h1 className={`${
              isCompact ? "text-xl sm:text-2xl mt-1" : "text-2xl lg:text-3xl xl:text-4xl mt-1.5"
            } font-black tracking-tight flex items-center gap-2 truncate ${t.headerTitle}`}>
              <Beef className={`${isCompact ? "w-5 h-5 sm:w-6 sm:h-6" : "w-7 h-7 xl:w-8 xl:h-8"} text-amber-500 inline shrink-0`} />
              <span className="truncate">PIZARRA DE CARNICERÍA &amp; CORTES</span>
            </h1>
          </div>
        </div>

        {/* Lado derecho: Paginador, Switch Theme, Reloj y Fullscreen */}
        <div className="text-right flex items-center gap-2.5 sm:gap-3 lg:gap-5 shrink-0">
          {totalPages > 1 && (
            <div className={`flex flex-col items-end gap-1 px-3 py-1.5 rounded-xl shadow-lg border ${
              isLight ? "bg-white border-slate-200" : "bg-slate-900/90 border-slate-800"
            }`}>
              <div className="flex items-center gap-1.5">
                <button onClick={() => { setCurrentPage((c) => (c - 1 + totalPages) % totalPages); setProgress(0) }} className="p-0.5 rounded-lg hover:opacity-80 transition">
                  <ChevronLeft className="w-4 h-4" />
                </button>
                <span className={`text-[11px] sm:text-xs font-black font-mono tracking-wider uppercase whitespace-nowrap ${isLight ? "text-red-600" : "text-amber-400"}`}>
                  PÁG {currentPage + 1}/{totalPages}
                </span>
                <button onClick={() => { setCurrentPage((c) => (c + 1) % totalPages); setProgress(0) }} className="p-0.5 rounded-lg hover:opacity-80 transition">
                  <ChevronRight className="w-4 h-4" />
                </button>
                <button onClick={() => setIsPaused((p) => !p)} className="p-0.5 rounded-lg hover:opacity-80 transition ml-0.5">
                  {isPaused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                </button>
              </div>
              <div className={`w-28 sm:w-32 h-1.5 rounded-full overflow-hidden ${isLight ? "bg-slate-200" : "bg-slate-800"}`}>
                <div className="h-full bg-gradient-to-r from-amber-500 via-rose-500 to-red-500 rounded-full transition-all duration-100 ease-linear" style={{ width: `${progress}%` }} />
              </div>
              <div className="flex items-center gap-1">
                {pages.map((_, idx) => (
                  <button
                    key={idx}
                    onClick={() => { setCurrentPage(idx); setProgress(0) }}
                    className={`h-1.5 rounded-full transition-all ${
                      idx === currentPage ? (isLight ? "w-5 bg-red-600" : "w-5 bg-amber-400 shadow-sm") : (isLight ? "w-1.5 bg-slate-300" : "w-1.5 bg-slate-700")
                    }`}
                  />
                ))}
              </div>
            </div>
          )}

          {/* Toggle Modo Claro / Oscuro */}
          <button
            onClick={toggleTheme}
            className={`${isCompact ? "p-2.5 rounded-xl" : "p-3.5 rounded-2xl"} border shadow-md transition ${
              isLight ? "bg-white border-slate-200 text-amber-600 hover:bg-slate-50" : "bg-slate-900 border-slate-800 text-amber-400 hover:bg-slate-800"
            }`}
            title={isLight ? "Cambiar a Modo Oscuro" : "Cambiar a Modo Claro"}
          >
            {isLight ? <Moon className="w-4 h-4 sm:w-5 sm:h-5 text-indigo-600" /> : <Sun className="w-4 h-4 sm:w-5 sm:h-5 text-amber-400" />}
          </button>

          <div className="hidden xl:block text-right">
            <p className={`text-xs font-bold uppercase tracking-wider capitalize ${isLight ? "text-slate-500" : "text-slate-400"}`}>{formattedDate}</p>
            <p className={`text-3xl font-mono font-black tracking-tight whitespace-nowrap ${isLight ? "text-slate-900" : "text-amber-400 drop-shadow-[0_2px_10px_rgba(251,191,36,0.2)]"}`}>{formattedTime}</p>
          </div>

          <button
            onClick={() => (!document.fullscreenElement ? document.documentElement.requestFullscreen().catch(() => {}) : document.exitFullscreen?.().catch(() => {}))}
            className={`${isCompact ? "p-2.5 rounded-xl" : "p-3.5 rounded-2xl"} border shadow-md transition ${isLight ? "bg-white border-slate-200 text-slate-600 hover:text-slate-900" : "bg-slate-900 border-slate-800 text-slate-400 hover:text-white"}`}
            title="Pantalla Completa"
          >
            <Maximize2 className="w-4 h-4 sm:w-5 sm:h-5" />
          </button>
        </div>
      </header>

      {/* ── CUADRÍCULA RESPONSIVA SIN APLASTAMIENTO ── */}
      <main className="flex-1 min-h-0 flex flex-col">
        {loading && !tvData ? (
          <div className="flex-1 flex flex-col items-center justify-center gap-4 py-12 text-slate-400">
            <RefreshCw className="w-12 h-12 animate-spin text-amber-500" />
            <p className="text-xl sm:text-2xl font-bold">Cargando pizarra de cortes y ofertas...</p>
          </div>
        ) : error && !visibleCortes.length ? (
          <div className="flex-1 flex flex-col items-center justify-center gap-3 py-12 text-red-500">
            <AlertCircle className="w-12 h-12" />
            <p className="text-xl sm:text-2xl font-bold">Error al sincronizar pizarra</p>
            <p className="text-sm text-slate-500">{error}</p>
          </div>
        ) : visibleCortes.length === 0 ? (
          <div className="flex-1 flex flex-col items-center justify-center gap-3 py-12 text-slate-400">
            <Tag className="w-12 h-12 text-slate-400" />
            <p className="text-xl sm:text-2xl font-bold">No hay cortes configurados para mostrar en TV</p>
            <p className="text-sm text-slate-500">Seleccioná los cortes a exhibir desde la tablet en el Hub de Carnicería.</p>
          </div>
        ) : (
          <div
            className={`grid h-full w-full min-h-0 ${isCompact ? "gap-2.5 sm:gap-3" : "gap-4 lg:gap-5"}`}
            style={{
              gridTemplateColumns: `repeat(${layout.cols}, minmax(0, 1fr))`,
              gridTemplateRows: `repeat(${layout.rows}, minmax(0, 1fr))`,
            }}
          >
            {currentCortes.map((corte) => {
              const isPromo = corte.en_promo
              const precioBrl = formatBRL(Number(corte.precio_brl || (Number(corte.precio) / cotizacionBrl)))

              return (
                <div
                  key={corte.producto_id}
                  className={`min-h-0 rounded-2xl xl:rounded-3xl ${
                    isCompact ? "p-3 sm:p-3.5" : "p-4 lg:p-5"
                  } flex flex-col justify-between transition-all duration-300 border relative overflow-hidden ${
                    isPromo ? t.cardPromo : t.cardNormal
                  }`}
                >
                  {/* Fila Superior: Badges */}
                  <div className="shrink-0 flex items-center justify-between gap-1.5 z-10">
                    <div className="flex items-center gap-1.5 min-w-0">
                      {corte.plu ? (
                        <span className={`font-mono text-[10px] sm:text-xs font-black px-2 py-0.5 rounded-md border whitespace-nowrap ${
                          isLight ? "bg-slate-100 text-slate-800 border-slate-300" : "bg-slate-800 text-amber-300 border-slate-700 shadow-inner"
                        }`}>
                          PLU {corte.plu}
                        </span>
                      ) : null}
                      {corte.categoria && (
                        <span className={`text-[10px] font-extrabold uppercase tracking-wider px-1.5 py-0.5 rounded-md border truncate ${
                          isLight ? "bg-slate-100 text-slate-600 border-slate-200" : "bg-slate-800/80 text-slate-300 border-slate-700/60"
                        }`}>
                          {corte.categoria}
                        </span>
                      )}
                    </div>

                    {isPromo && (
                      <div className="flex items-center gap-1 shrink-0">
                        {corte.porcentaje_descuento && Number(corte.porcentaje_descuento) > 0 ? (
                          <span className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md font-black text-[10px] sm:text-xs uppercase shadow-sm whitespace-nowrap ${
                            isLight ? "bg-red-600 text-white" : "bg-amber-500 text-slate-950"
                          }`}>
                            <TrendingDown className="w-3 h-3" />
                            -{Math.round(Number(corte.porcentaje_descuento))}%
                          </span>
                        ) : null}
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-gradient-to-r from-red-600 via-rose-600 to-amber-600 text-white font-black text-[10px] sm:text-xs tracking-wider uppercase shadow-lg shadow-red-600/40 border border-amber-300/40 whitespace-nowrap">
                          <Flame className="w-3 h-3 text-yellow-300" />
                          {corte.badge_promo || "OFERTA"}
                        </span>
                      </div>
                    )}
                  </div>

                  {/* Fila Central: Thumbnail + Nombre */}
                  <div className="flex-1 min-h-0 flex items-center gap-3 z-10 py-1">
                    <CutThumbnail corte={corte} isLight={isLight} compact={isCompact} />
                    <div className="flex-1 min-w-0">
                      <h2 className={`font-black ${
                        isCompact ? "text-base sm:text-lg xl:text-2xl" : "text-xl lg:text-2xl xl:text-3xl"
                      } uppercase tracking-tight line-clamp-2 leading-tight ${t.cutName(isPromo)}`}>
                        {corte.nombre}
                      </h2>
                      {isPromo && corte.ahorro_gs && Number(corte.ahorro_gs) > 0 ? (
                        <p className={`text-[11px] font-black mt-0.5 flex items-center gap-1 truncate ${isLight ? "text-red-600" : "text-amber-300"}`}>
                          <Sparkles className="w-3 h-3 text-amber-500 shrink-0" />
                          <span className="truncate">Ahorrás ₲&nbsp;{formatPYG(Number(corte.ahorro_gs))}/kg</span>
                        </p>
                      ) : null}
                    </div>
                  </div>

                  {/* Fila Inferior: Precios Gs. y R$ */}
                  <div className={`shrink-0 pt-1.5 border-t flex items-end justify-between gap-2 z-10 ${t.border}`}>
                    <div className="min-w-0">
                      {isPromo && corte.precio_anterior ? (
                        <div>
                          <p className={`text-[9px] sm:text-[10px] font-bold uppercase tracking-wider ${isLight ? "text-slate-500" : "text-slate-400"}`}>Antes</p>
                          <p className={`text-xs sm:text-sm xl:text-base font-mono font-bold line-through whitespace-nowrap ${isLight ? "text-slate-400" : "text-rose-300/80"}`}>
                            ₲&nbsp;{formatPYG(Number(corte.precio_anterior))}
                          </p>
                        </div>
                      ) : (
                        <div className={`text-[10px] font-bold uppercase tracking-wider flex items-center gap-1 whitespace-nowrap ${isLight ? "text-slate-500" : "text-slate-400"}`}>
                          <Tag className="w-3 h-3 text-slate-400 shrink-0" />
                          <span className="hidden sm:inline">Pesaje Balanza</span>
                        </div>
                      )}
                    </div>

                    <div className="text-right shrink-0">
                      <div className="flex items-baseline justify-end gap-1 whitespace-nowrap">
                        <span className={`${isCompact ? "text-base sm:text-lg" : "text-xl lg:text-2xl"} font-black ${isPromo ? (isLight ? "text-red-600" : "text-amber-400") : (isLight ? "text-slate-700" : "text-slate-300")}`}>
                          ₲
                        </span>
                        <span className={`font-mono font-black ${
                          isCompact ? "text-2xl sm:text-3xl xl:text-4xl" : "text-4xl lg:text-5xl xl:text-6xl"
                        } tracking-tight leading-none ${isPromo ? t.pricePromo : t.priceNormal}`}>
                          {formatPYG(Number(corte.precio))}
                        </span>
                        <span className={`text-xs sm:text-sm font-extrabold ${isLight ? "text-slate-500" : "text-slate-400"}`}>/kg</span>
                      </div>

                      {precioBrl && (
                        <div className="flex items-center justify-end gap-1 mt-1 whitespace-nowrap">
                          <span className="text-[10px] font-bold text-emerald-600">🇧🇷</span>
                          <span className={`${isCompact ? "text-xs sm:text-sm" : "text-base lg:text-lg"} font-black font-mono tracking-tight px-1.5 py-0.5 rounded-md border shadow-inner ${t.brlBadge}`}>
                            R$&nbsp;{precioBrl}
                          </span>
                          <span className={`text-[10px] font-semibold ${isLight ? "text-emerald-700" : "text-emerald-400/80"}`}>/kg</span>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </main>

      {/* ── PIE ── */}
      <footer className={`shrink-0 border-t ${
        isCompact ? "pt-2 mt-2 text-[11px]" : "pt-3 mt-3 text-xs lg:text-sm"
      } flex items-center justify-between gap-4 font-semibold ${isLight ? "border-slate-200 text-slate-600" : "border-slate-800/90 text-slate-400"}`}>
        <div className="flex items-center gap-6 min-w-0">
          <span className={`flex items-center gap-1.5 truncate ${isLight ? "text-slate-800" : "text-slate-200"}`}>
            <ShieldCheck className="w-4 h-4 text-emerald-600 shrink-0" />
            <span className="truncate">Faena del Día y Cortes Seleccionados de Primera Calidad</span>
          </span>
          <span className="hidden lg:inline-flex items-center gap-1.5 text-slate-500 whitespace-nowrap">
            <Tag className="w-4 h-4 text-amber-500 shrink-0" />
            Pesaje Directo en Balanzas Balmak Edge Calibradas
          </span>
        </div>
        <div className="flex items-center gap-3 text-slate-500 font-mono text-[11px] shrink-0">
          {totalPages > 1 && (
            <span className={`px-2.5 py-0.5 rounded-lg border whitespace-nowrap ${isLight ? "bg-white border-slate-200 text-slate-700" : "text-slate-300 bg-slate-900 border-slate-800"}`}>
              Cortes {currentPage * itemsPerPage + 1}–{Math.min((currentPage + 1) * itemsPerPage, visibleCortes.length)} de {visibleCortes.length}
            </span>
          )}
          <span className="whitespace-nowrap">Sinc: {lastSync.toLocaleTimeString("es-PY")}</span>
        </div>
      </footer>
    </div>
  )
}
