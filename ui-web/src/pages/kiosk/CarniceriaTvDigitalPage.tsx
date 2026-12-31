import { useState, useEffect, useCallback, useMemo, useRef } from "react"
import { useSearchParams } from "react-router-dom"
import {
  Flame, Beef, Sparkles, Maximize2,
  ShieldCheck, Tag, RefreshCw, AlertCircle,
  ChevronLeft, ChevronRight, Pause, Play,
  TrendingDown, Sun, Moon
} from "lucide-react"
import { api, type TvCutItem, type TvCutsResponse } from "../../api"

const SLIDE_DURATION_SEC = 5

// Foto protagonista estandarizada: mismo encuadre y recorte uniforme para todos los cortes
function CutHeroImage({
  corte,
  isLight,
  isPromo,
}: {
  corte: TvCutItem
  isLight: boolean
  isPromo: boolean
}) {
  const [imgError, setImgError] = useState(false)
  const isCerdo = (corte.categoria || "").toLowerCase().includes("cerdo")
  const label = isCerdo ? "CERDO" : "BOVINO"

  return (
    <div
      className={`relative flex-1 min-h-0 w-full rounded-2xl overflow-hidden border shadow-inner flex items-center justify-center ${
        isPromo
          ? isLight
            ? "border-red-300 bg-white"
            : "border-amber-500/60 bg-white"
          : isLight
            ? "border-slate-200 bg-white"
            : "border-slate-700/80 bg-white"
      }`}
    >
      {corte.imagen_url && !imgError ? (
        <>
          <img
            src={corte.imagen_url}
            alt={corte.nombre}
            onError={() => setImgError(true)}
            className="w-full h-full object-cover object-center scale-[1.12] transition-transform duration-700"
          />
          {/* Viñeta sutil para unificar contraste y legibilidad de badges */}
          <div className="absolute inset-0 bg-gradient-to-t from-slate-950/35 via-transparent to-slate-950/20 pointer-events-none" />
        </>
      ) : (
        <div
          className={`w-full h-full flex flex-col items-center justify-center bg-gradient-to-br ${
            isLight
              ? isCerdo
                ? "from-amber-100 via-orange-50 to-amber-200 text-amber-800"
                : "from-red-100 via-rose-50 to-red-200 text-red-800"
              : isCerdo
                ? "from-amber-950/90 via-orange-950/60 to-slate-900 text-amber-400"
                : "from-red-950/90 via-rose-950/60 to-slate-900 text-red-400"
          }`}
        >
          <Beef className="w-16 h-16 sm:w-24 sm:h-24 drop-shadow-md" />
          <span className="text-xs sm:text-sm font-black uppercase tracking-widest mt-2 opacity-80">
            {label}
          </span>
        </div>
      )}

      {/* Badges flotantes superiores uniformes */}
      <div className="absolute top-2.5 left-2.5 right-2.5 flex items-start justify-between gap-2 pointer-events-none">
        <div className="flex items-center gap-1.5 flex-wrap">
          {corte.plu ? (
            <span className="font-mono text-xs sm:text-sm font-black px-2.5 py-1 rounded-lg bg-slate-950/90 text-amber-300 border border-slate-700 shadow-lg backdrop-blur-sm">
              PLU {corte.plu}
            </span>
          ) : null}
          {corte.categoria && (
            <span className="text-[11px] sm:text-xs font-extrabold uppercase tracking-wider px-2.5 py-1 rounded-lg bg-slate-950/80 text-white border border-slate-700/70 shadow-md backdrop-blur-sm">
              {corte.categoria}
            </span>
          )}
        </div>
      </div>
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

  const cacheKey = `tv_carniceria_cached_data_${companyId || "default"}`
  const [tvData, setTvData] = useState<TvCutsResponse | null>(() => {
    try {
      const raw = localStorage.getItem(cacheKey)
      if (!raw) return null
      const parsed = JSON.parse(raw)
      return parsed?.cuts ? parsed : null
    } catch {
      return null
    }
  })
  const tvDataRef = useRef<TvCutsResponse | null>(null)
  tvDataRef.current = tvData
  const [isOffline, setIsOffline] = useState(false)

  // Selección de pantalla (TV 1 o TV 2) para que nunca repitan productos entre ambas TVs
  const [tvScreen, setTvScreen] = useState<1 | 2>(() => {
    const p = searchParams.get("tv") || searchParams.get("screen")
    if (p === "2") return 2
    if (p === "1") return 1
    try {
      return localStorage.getItem("tv_carniceria_screen") === "2" ? 2 : 1
    } catch {
      return 1
    }
  })

  const toggleTvScreen = () => {
    setTvScreen((prev) => {
      const next = prev === 1 ? 2 : 1
      try { localStorage.setItem("tv_carniceria_screen", String(next)) } catch {}
      return next
    })
    setCurrentPage(0)
    setProgress(0)
  }

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [time, setTime] = useState(new Date())
  const [lastSync, setLastSync] = useState<Date>(new Date())

  // Modo compacto para pantallas TV de menor altura (ej. 960x540 / 1280x720)
  const [isCompact, setIsCompact] = useState(() =>
    typeof window !== "undefined" ? window.innerHeight < 760 : true
  )

  useEffect(() => {
    const onResize = () => setIsCompact(window.innerHeight < 760)
    window.addEventListener("resize", onResize)
    return () => window.removeEventListener("resize", onResize)
  }, [])

  const itemsPerPage = 2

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

  // Carga de datos con caché local y reintento rápido si se corta el Wi-Fi
  const fetchTvCuts = useCallback(async (isSilent = false) => {
    if (!isSilent && !tvDataRef.current) setLoading(true)
    try {
      const data = await api.supermer.butchery.tvCuts(companyId)
      if (data?.cuts) {
        setTvData(data)
        setLastSync(new Date())
        setError(null)
        setIsOffline(false)
        try { localStorage.setItem(cacheKey, JSON.stringify(data)) } catch {}
      }
    } catch (err: any) {
      setIsOffline(true)
      if (!tvDataRef.current) setError(err?.message || "No se pudo conectar con el servidor de precios")
    } finally {
      if (!isSilent) setLoading(false)
    }
  }, [companyId, cacheKey])

  useEffect(() => {
    fetchTvCuts(false)
    const interval = setInterval(() => fetchTvCuts(true), isOffline ? 5000 : 20000)
    return () => clearInterval(interval)
  }, [fetchTvCuts, isOffline])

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

  // Emparejar 2 productos por pantalla particionando entre TV 1 y TV 2:
  // Prioriza mostrar todos los cortes normales (2 por slide) e intercala las promociones cada 3 slides
  const pages = useMemo(() => {
    const normals = visibleCortes.filter((c) => !c.en_promo)
    const promos = visibleCortes.filter((c) => c.en_promo)

    const myNormals =
      normals.length >= 2
        ? normals.filter((_, idx) => idx % 2 === tvScreen - 1)
        : normals

    const myPromos =
      promos.length >= 2
        ? promos.filter((_, idx) => idx % 2 === tvScreen - 1)
        : promos.length === 1
          ? tvScreen === 1
            ? [promos[0]]
            : []
          : []

    const chunks: TvCutItem[][] = []

    if (myNormals.length > 0 && myPromos.length > 0) {
      let nIdx = 0
      let pIdx = 0
      let slideIdx = 0
      // Recorrer todos los normales al menos una vez; cada 3 slides (0, 3, 6...) destaca 1 oferta + 1 normal
      while (nIdx < myNormals.length) {
        if (slideIdx % 3 === 0) {
          chunks.push([myNormals[nIdx], myPromos[pIdx % myPromos.length]])
          nIdx += 1
          pIdx += 1
        } else {
          const first = myNormals[nIdx]
          const second = myNormals[nIdx + 1]
          if (second) {
            chunks.push([first, second])
            nIdx += 2
          } else {
            // Si queda un normal impar al final, emparejarlo con la siguiente promo o el primer normal
            chunks.push([first, myPromos[pIdx % myPromos.length]])
            nIdx += 1
            pIdx += 1
          }
        }
        slideIdx += 1
      }
      // Si quedaron promos sin mostrarse en la vuelta, agregarlas al final emparejadas con un normal
      while (pIdx < myPromos.length) {
        chunks.push([myNormals[pIdx % myNormals.length], myPromos[pIdx]])
        pIdx += 1
      }
      return chunks
    }

    const pool = myPromos.length > 0 ? myPromos : myNormals
    for (let i = 0; i < pool.length; i += 2) {
      chunks.push(pool.slice(i, i + 2))
    }
    return chunks
  }, [visibleCortes, tvScreen])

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
    cardNormal: isLight
      ? "bg-white border-slate-200 shadow-lg shadow-slate-200/50"
      : "bg-slate-900/85 border-slate-800/90 shadow-xl shadow-slate-950/60",
    cardPromo: isLight
      ? "bg-gradient-to-br from-red-100 via-amber-50 to-orange-200 border-4 border-red-600 shadow-[0_0_60px_rgba(220,38,38,0.4)] ring-4 ring-amber-400/80"
      : "bg-gradient-to-br from-red-900/95 via-rose-950 to-amber-900/90 border-4 border-amber-400 shadow-[0_0_70px_rgba(245,158,11,0.65)] ring-4 ring-red-500/70",
    priceNormal: isLight ? "text-slate-950" : "text-white",
    pricePromo: isLight ? "text-red-600 drop-shadow-sm" : "text-yellow-300 drop-shadow-[0_6px_30px_rgba(253,224,71,0.7)]",
    cutName: (isPromo: boolean) => isLight ? (isPromo ? "text-red-950" : "text-slate-900") : (isPromo ? "text-amber-50" : "text-white"),
    brlBadge: isLight ? "text-emerald-800 bg-emerald-50 border-emerald-300" : "text-emerald-300 bg-emerald-950/60 border-emerald-800/60",
  }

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

          {/* Selector TV 1 / TV 2 para pantallas sin productos repetidos */}
          <button
            onClick={toggleTvScreen}
            className={`${isCompact ? "px-2.5 py-2 rounded-xl text-xs" : "px-3 py-3 rounded-2xl text-xs"} font-black font-mono border shadow-md transition whitespace-nowrap ${
              tvScreen === 2
                ? "bg-indigo-600 text-white border-indigo-500 hover:bg-indigo-700"
                : isLight
                  ? "bg-white border-slate-200 text-slate-700 hover:bg-slate-50"
                  : "bg-slate-900 border-slate-800 text-slate-200 hover:bg-slate-800"
            }`}
            title="Alternar entre TV 1 y TV 2 para mostrar productos distintos en cada pantalla"
          >
            TV {tvScreen}
          </button>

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
          <div className="flex-1 flex flex-col items-center justify-center gap-4 py-12 text-red-500">
            <AlertCircle className="w-12 h-12" />
            <p className="text-xl sm:text-2xl font-bold">Error al sincronizar pizarra</p>
            <p className="text-sm text-slate-400">{error}</p>
            <button
              type="button"
              onClick={() => fetchTvCuts(false)}
              className="mt-2 inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-black text-sm shadow-lg transition"
            >
              <RefreshCw className="w-4 h-4" /> Reintentar ahora (auto-reintento cada 5s)
            </button>
          </div>
        ) : visibleCortes.length === 0 ? (
          <div className="flex-1 flex flex-col items-center justify-center gap-3 py-12 text-slate-400">
            <Tag className="w-12 h-12 text-slate-400" />
            <p className="text-xl sm:text-2xl font-bold">No hay cortes configurados para mostrar en TV</p>
            <p className="text-sm text-slate-500">Seleccioná los cortes a exhibir desde la tablet en el Hub de Carnicería.</p>
          </div>
        ) : (
          <div
            className={`grid grid-cols-1 sm:grid-cols-12 grid-rows-1 h-full w-full min-h-0 ${
              isCompact ? "gap-3 sm:gap-4" : "gap-5 lg:gap-6"
            }`}
          >
            {currentCortes.map((corte) => {
              const isPromo = corte.en_promo
              const hasMixedPair = currentCortes.length === 2 && currentCortes.some((c) => c.en_promo) && currentCortes.some((c) => !c.en_promo)
              const colSpanClass = hasMixedPair
                ? isPromo
                  ? "sm:col-span-7"
                  : "sm:col-span-5"
                : "sm:col-span-6"
              const precioBrl = formatBRL(Number(corte.precio_brl || (Number(corte.precio) / cotizacionBrl)))

              return (
                <div
                  key={corte.producto_id}
                  className={`${colSpanClass} min-h-0 rounded-3xl ${
                    isCompact ? "p-3.5 sm:p-4" : "p-5 lg:p-6"
                  } flex flex-col justify-between gap-2.5 sm:gap-3 transition-all duration-300 relative overflow-hidden ${
                    isPromo ? t.cardPromo : `border ${t.cardNormal}`
                  }`}
                >
                  {/* Banner superior explosivo para tarjeta en promoción */}
                  {isPromo && (
                    <div className="shrink-0 -mx-3.5 -mt-3.5 sm:-mx-4 sm:-mt-4 lg:-mx-6 lg:-mt-6 px-4 py-2 bg-gradient-to-r from-red-600 via-rose-600 to-amber-500 flex items-center justify-between gap-2 shadow-lg border-b-2 border-amber-300/80">
                      <span className="inline-flex items-center gap-2 text-white font-black text-xs sm:text-sm lg:text-base tracking-widest uppercase drop-shadow">
                        <Flame className="w-4 h-4 sm:w-5 sm:h-5 text-yellow-300 animate-bounce shrink-0" />
                        <span>{corte.badge_promo || "SÚPER OFERTA IMPERDIBLE"}</span>
                      </span>
                      {corte.porcentaje_descuento && Number(corte.porcentaje_descuento) > 0 ? (
                        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-yellow-300 text-slate-950 font-black text-xs sm:text-sm lg:text-base uppercase shadow-md">
                          <TrendingDown className="w-3.5 h-3.5 sm:w-4 sm:h-4" />
                          -{Math.round(Number(corte.porcentaje_descuento))}% OFF
                        </span>
                      ) : null}
                    </div>
                  )}

                  {/* Foto protagonista grande */}
                  <CutHeroImage corte={corte} isLight={isLight} isPromo={isPromo} />

                  {/* Nombre y ahorro */}
                  <div className="shrink-0 z-10 flex items-end justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <h2 className={`font-black ${
                        isPromo
                          ? isCompact ? "text-xl sm:text-2xl lg:text-4xl" : "text-3xl lg:text-4xl xl:text-5xl"
                          : isCompact ? "text-lg sm:text-xl lg:text-2xl" : "text-2xl lg:text-3xl xl:text-4xl"
                      } uppercase tracking-tight line-clamp-1 leading-tight ${t.cutName(isPromo)}`}>
                        {corte.nombre}
                      </h2>
                      {isPromo && corte.ahorro_gs && Number(corte.ahorro_gs) > 0 ? (
                        <div className="mt-1 inline-flex items-center gap-1.5 px-3 py-1 rounded-xl bg-amber-400 text-slate-950 text-xs sm:text-sm lg:text-base font-black shadow-md">
                          <Sparkles className="w-4 h-4 text-red-600 shrink-0" />
                          <span>AHORRÁS ₲&nbsp;{formatPYG(Number(corte.ahorro_gs))} POR KILO</span>
                        </div>
                      ) : (
                        <p className={`text-[11px] sm:text-xs font-bold uppercase tracking-widest mt-0.5 flex items-center gap-1.5 ${isLight ? "text-slate-500" : "text-slate-400"}`}>
                          <Tag className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                          <span>Precio Vigente · Pesaje Balanza</span>
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Fila Inferior: Precios gigantes Gs. y R$ */}
                  <div className={`shrink-0 pt-2 border-t flex items-end justify-between gap-3 z-10 ${isPromo ? "border-amber-400/40" : t.border}`}>
                    <div className="min-w-0">
                      {isPromo && corte.precio_anterior ? (
                        <div>
                          <p className={`text-[10px] sm:text-xs font-black uppercase tracking-wider ${isLight ? "text-red-700/80" : "text-rose-200"}`}>
                            Precio Normal
                          </p>
                          <p className={`text-lg sm:text-2xl lg:text-3xl font-mono font-bold line-through whitespace-nowrap ${isLight ? "text-slate-500" : "text-rose-300/90"}`}>
                            ₲&nbsp;{formatPYG(Number(corte.precio_anterior))}
                          </p>
                        </div>
                      ) : (
                        <div className={`text-xs sm:text-sm font-bold uppercase tracking-wider ${isLight ? "text-slate-500" : "text-slate-400"}`}>
                          Corte Seleccionado
                        </div>
                      )}
                    </div>

                    <div className="text-right shrink-0">
                      <div className="flex items-baseline justify-end gap-1.5 whitespace-nowrap">
                        <span className={`${isPromo ? (isCompact ? "text-2xl sm:text-3xl" : "text-3xl lg:text-4xl") : (isCompact ? "text-xl sm:text-2xl" : "text-2xl lg:text-3xl")} font-black ${isPromo ? (isLight ? "text-red-600" : "text-yellow-300") : (isLight ? "text-slate-700" : "text-slate-300")}`}>
                          ₲
                        </span>
                        <span className={`font-mono font-black ${
                          isPromo
                            ? isCompact ? "text-5xl sm:text-6xl lg:text-7xl" : "text-6xl lg:text-7xl xl:text-8xl"
                            : isCompact ? "text-3xl sm:text-4xl lg:text-5xl" : "text-4xl lg:text-5xl xl:text-6xl"
                        } tracking-tight leading-none ${isPromo ? t.pricePromo : t.priceNormal}`}>
                          {formatPYG(Number(corte.precio))}
                        </span>
                        <span className={`text-sm sm:text-base lg:text-lg font-extrabold ${isPromo ? (isLight ? "text-red-700" : "text-amber-200") : (isLight ? "text-slate-500" : "text-slate-400")}`}>/kg</span>
                      </div>

                      {precioBrl && (
                        <div className="flex items-center justify-end gap-1.5 mt-1 whitespace-nowrap">
                          <span className="text-xs font-bold text-emerald-600">🇧🇷</span>
                          <span className={`${isCompact ? "text-sm sm:text-base" : "text-lg lg:text-xl"} font-black font-mono tracking-tight px-2.5 py-0.5 rounded-lg border shadow-inner ${t.brlBadge}`}>
                            R$&nbsp;{precioBrl}
                          </span>
                          <span className={`text-xs font-semibold ${isLight ? "text-emerald-700" : "text-emerald-400/80"}`}>/kg</span>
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
