/**
 * === BEGIN E-PIX EXPERIMENT (REMOVER ARCHIVO COMPLETO AL FINALIZAR) ===
 *
 * Validador PWA privado "e-PIX" (/epix).
 * - Accesible única y exclusivamente para dev@superextra.com.py.
 * - Cualquier otro usuario autenticado es redirigido silenciosamente a "/".
 * - Inyecta su manifest dinámico protegido por token solo cuando el usuario autorizado
 *   está autenticado; cero rastro en vite.config.ts ni en ui-web/public/.
 */

import { useState, useEffect, useCallback, FormEvent } from "react"
import { BarcodeFormat } from "@zxing/library"
import {
  Camera,
  CameraOff,
  CheckCircle2,
  Clock,
  Download,
  Flashlight,
  LogOut,
  RefreshCw,
  ScanLine,
  ShieldCheck,
  SwitchCamera,
  X,
  XCircle,
  Loader2,
  AlertTriangle,
} from "lucide-react"
import { useBarcodeScannerCamera } from "../../hooks/useBarcodeScannerCamera"
import { formatBRL, formatPYG } from "../../utils/format"

const EPIX_TOKEN_KEY = "epix_access_token"
const EPIX_REFRESH_KEY = "epix_refresh_token"

interface EpixItem {
  id: string
  id_transacao: string
  referencia_interna: string
  cpf: string
  monto_pyg: number
  value_brl: number
  value_brl_str: string
  cajero: string
  created_at: string | null
  created_at_asu: string
  decided_at_asu: string | null
  decided_by: string | null
  status: number
  status_label: string
  sale_id: string | null
  exitosa: boolean
}

function formatCpfDisplay(cpf: string): string {
  const d = (cpf || "").replace(/\D/g, "")
  if (d.length !== 11) return cpf || "—"
  return `${d.slice(0, 3)}.${d.slice(3, 6)}.${d.slice(6, 9)}-${d.slice(9)}`
}

export default function EpixValidatorPage() {
  // Sesión independiente del ERP principal para no pisar la sesión de otra pestaña
  // ni rebotar a /dashboard cuando el usuario del ERP es distinto de dev@superextra.com.py.
  const [authState, setAuthState] = useState<"checking" | "need_login" | "authorized">("checking")
  const [epixToken, setEpixToken] = useState<string>("")
  const [pwaUrl, setPwaUrl] = useState<string>("")

  // Login dedicado si no hay sesión e-PIX válida en este dispositivo
  const [loginEmail, setLoginEmail] = useState("")
  const [loginPassword, setLoginPassword] = useState("")
  const [loginError, setLoginError] = useState("")
  const [loginSubmitting, setLoginSubmitting] = useState(false)

  // Estado PWA / Instalación
  const [installPrompt, setInstallPrompt] = useState<any>(null)
  const [serverTimeAsu, setServerTimeAsu] = useState<string>("")

  // Datos de bandeja
  const [pending, setPending] = useState<EpixItem[]>([])
  const [recent, setRecent] = useState<EpixItem[]>([])
  const [loadingPending, setLoadingPending] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)

  // Pegar código manual / inspección
  const [manualPayload, setManualPayload] = useState("")
  const [inspecting, setInspecting] = useState(false)
  const [feedback, setFeedback] = useState<{ type: "ok" | "error" | "warn"; text: string } | null>(null)

  // Modal canónico de confirmación
  const [selectedItem, setSelectedItem] = useState<EpixItem | null>(null)
  const [deciding, setDeciding] = useState<"approve" | "reject" | null>(null)

  const isAuthorized = authState === "authorized" && Boolean(epixToken)

  const tryRefreshEpixToken = useCallback(async (): Promise<string | null> => {
    const rt = localStorage.getItem(EPIX_REFRESH_KEY) || ""
    if (!rt) return null
    try {
      const resp = await fetch("/api/v1/auth/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: rt }),
      })
      if (!resp.ok) return null
      const data = await resp.json().catch(() => ({}))
      if (!data?.access_token) return null
      const check = await fetch("/api/v1/plugpay/epix/access-check", {
        headers: { Authorization: `Bearer ${data.access_token}` },
      })
      if (!check.ok) return null
      localStorage.setItem(EPIX_TOKEN_KEY, data.access_token)
      if (data.refresh_token) localStorage.setItem(EPIX_REFRESH_KEY, data.refresh_token)
      setEpixToken(data.access_token)
      return data.access_token
    } catch (err) {
      console.error("e-PIX refresh error:", err)
      return null
    }
  }, [])

  const epixFetch = useCallback(
    async (path: string, init?: RequestInit, tokenOverride?: string) => {
      const tok = tokenOverride ?? epixToken
      const buildHeaders = (t: string) => {
        const headers = new Headers(init?.headers)
        if (t) headers.set("Authorization", `Bearer ${t}`)
        if (init?.body && !headers.has("Content-Type")) {
          headers.set("Content-Type", "application/json")
        }
        return headers
      }
      let resp = await fetch(`/api/v1/plugpay/epix${path}`, { ...init, headers: buildHeaders(tok) })
      if (resp.status === 401 && !tokenOverride) {
        const refreshed = await tryRefreshEpixToken()
        if (refreshed) {
          resp = await fetch(`/api/v1/plugpay/epix${path}`, { ...init, headers: buildHeaders(refreshed) })
        }
      }
      return resp
    },
    [epixToken, tryRefreshEpixToken]
  )

  // Verificación inicial: extrae token del hash al aterrizar en /api/v1/plugpay/epix/app/<k>
  // y redirige desde /epix hacia el shell HTML servido por FastAPI (requerido por iOS Safari
  // para que "Agregar a inicio" tome start_url, título e ícono de e-PIX y NO del ERP).
  useEffect(() => {
    let cancelled = false
    const checkInitialAccess = async () => {
      const hashRaw = window.location.hash ? window.location.hash.slice(1) : ""
      if (hashRaw.includes("epix_t=")) {
        const hp = new URLSearchParams(hashRaw)
        const ht = hp.get("epix_t") || ""
        const hrt = hp.get("epix_rt") || ""
        if (ht) localStorage.setItem(EPIX_TOKEN_KEY, ht)
        if (hrt) localStorage.setItem(EPIX_REFRESH_KEY, hrt)
        window.history.replaceState({}, "", window.location.pathname + window.location.search)
      }

      const dedicated = localStorage.getItem(EPIX_TOKEN_KEY) || ""
      const shared = localStorage.getItem("access_token") || ""
      let candToken = dedicated || shared
      if (!candToken) {
        const refreshed = await tryRefreshEpixToken()
        candToken = refreshed || ""
      }
      if (!candToken) {
        if (!cancelled) setAuthState("need_login")
        return
      }
      try {
        let res = await fetch("/api/v1/plugpay/epix/access-check", {
          headers: { Authorization: `Bearer ${candToken}` },
        })
        if (res.status === 401) {
          const refreshed = await tryRefreshEpixToken()
          if (refreshed) {
            candToken = refreshed
            res = await fetch("/api/v1/plugpay/epix/access-check", {
              headers: { Authorization: `Bearer ${candToken}` },
            })
          }
        }
        if (cancelled) return
        if (res.ok) {
          const checkData = await res.json().catch(() => ({}))
          localStorage.setItem(EPIX_TOKEN_KEY, candToken)
          const rt = localStorage.getItem(EPIX_REFRESH_KEY) || (!dedicated ? localStorage.getItem("refresh_token") || "" : "")
          if (rt) localStorage.setItem(EPIX_REFRESH_KEY, rt)

          // Si el usuario entró por /epix, redirigir con carga completa al shell HTML de e-PIX
          // para que Safari iOS lea el manifest e ícono desde el byte 0 del servidor.
          if (window.location.pathname === "/epix" && checkData?.pwa_url) {
            const hash = `#epix_t=${encodeURIComponent(candToken)}${rt ? `&epix_rt=${encodeURIComponent(rt)}` : ""}`
            window.location.replace(`${checkData.pwa_url}${hash}`)
            return
          }
          if (checkData?.pwa_url) setPwaUrl(checkData.pwa_url)
          setEpixToken(candToken)
          setAuthState("authorized")
        } else {
          // Otro usuario del ERP o token expirado: limpiar solo la clave dedicada sin tocar el ERP
          localStorage.removeItem(EPIX_TOKEN_KEY)
          setEpixToken("")
          setAuthState("need_login")
        }
      } catch (err) {
        console.error("e-PIX access-check error:", err)
        if (!cancelled) setAuthState("need_login")
      }
    }
    void checkInitialAccess()
    return () => {
      cancelled = true
    }
  }, [tryRefreshEpixToken])

  // El HTML de /api/v1/plugpay/epix/app/<k> ya trae manifest e íconos desde el servidor.
  // Solo actualizamos document.title en cliente como refuerzo.
  useEffect(() => {
    if (!isAuthorized) return
    const originalTitle = document.title
    document.title = "e-PIX"

    const onBeforeInstallPrompt = (e: Event) => {
      e.preventDefault()
      setInstallPrompt(e)
    }
    window.addEventListener("beforeinstallprompt", onBeforeInstallPrompt)

    return () => {
      window.removeEventListener("beforeinstallprompt", onBeforeInstallPrompt)
      document.title = originalTitle
    }
  }, [isAuthorized, pwaUrl])

  const fetchPending = useCallback(async (silent = false) => {
    if (!isAuthorized) return
    if (!silent) setLoadingPending(true)
    try {
      const resp = await epixFetch("/pending")
      if (resp.status === 401 || resp.status === 404) {
        localStorage.removeItem(EPIX_TOKEN_KEY)
        setEpixToken("")
        setAuthState("need_login")
        return
      }
      const res = await resp.json()
      if (resp.ok && res.ok) {
        setPending(res.pending || [])
        setRecent(res.recent || [])
        setServerTimeAsu(res.server_time_asu || "")
        setLoadError(null)
      } else {
        setLoadError("No se pudo actualizar la bandeja de cobros.")
      }
    } catch (err: any) {
      console.error("e-PIX pending error:", err)
      setLoadError(err?.message || "Error consultando cobros pendientes.")
    } finally {
      if (!silent) setLoadingPending(false)
    }
  }, [isAuthorized, epixFetch])

  useEffect(() => {
    if (!isAuthorized) return
    void fetchPending(false)
    const id = window.setInterval(() => {
      void fetchPending(true)
    }, 3000)
    return () => window.clearInterval(id)
  }, [isAuthorized, fetchPending])

  const inspectCode = useCallback(async (raw: string) => {
    const trimmed = (raw || "").trim()
    if (!trimmed) return
    setInspecting(true)
    setFeedback(null)
    try {
      const resp = await epixFetch("/inspect", {
        method: "POST",
        body: JSON.stringify({ payload: trimmed }),
      })
      if (resp.status === 401 || resp.status === 404) {
        localStorage.removeItem(EPIX_TOKEN_KEY)
        setEpixToken("")
        setAuthState("need_login")
        return
      }
      const res = await resp.json()
      if (resp.ok && res.ok && res.item) {
        try { navigator.vibrate?.(80) } catch { /* noop */ }
        setSelectedItem(res.item)
        setManualPayload("")
      } else {
        setFeedback({
          type: "error",
          text: res.error_message || "El QR escaneado no corresponde a un cobro e-PIX.",
        })
      }
    } catch (err: any) {
      console.error("e-PIX inspect error:", err)
      setFeedback({
        type: "error",
        text: err?.message || "Error al consultar el QR escaneado.",
      })
    } finally {
      setInspecting(false)
    }
  }, [epixFetch])

  const scanner = useBarcodeScannerCamera({
    onScan: (code) => {
      void inspectCode(code)
    },
    formats: [BarcodeFormat.QR_CODE],
    scanCooldownMs: 2500,
    storageKey: "epix_preferred_camera_id",
    paused: Boolean(selectedItem) || !isAuthorized,
  })

  const handleDecide = async (decision: "approve" | "reject") => {
    if (!selectedItem || deciding) return
    setDeciding(decision)
    setFeedback(null)
    try {
      const resp = await epixFetch("/decide", {
        method: "POST",
        body: JSON.stringify({
          referencia_interna: selectedItem.referencia_interna,
          decision,
        }),
      })
      if (resp.status === 401 || resp.status === 404) {
        localStorage.removeItem(EPIX_TOKEN_KEY)
        setEpixToken("")
        setAuthState("need_login")
        return
      }
      const res = await resp.json()
      if (resp.ok && res.ok && res.item) {
        setSelectedItem(res.item)
        setFeedback({
          type: decision === "approve" ? "ok" : "warn",
          text:
            decision === "approve"
              ? `Pago PIX aprobado (ID ${res.item.id_transacao}). La caja se actualizará automáticamente.`
              : `Pago PIX cancelado (ID ${res.item.id_transacao}).`,
        })
        await fetchPending(true)
      } else {
        setFeedback({
          type: "error",
          text: res.error_message || "No se pudo procesar la decisión.",
        })
        if (res.item) setSelectedItem(res.item)
      }
    } catch (err: any) {
      console.error("e-PIX decide error:", err)
      setFeedback({
        type: "error",
        text: err?.message || "Error comunicando la decisión al servidor.",
      })
    } finally {
      setDeciding(null)
    }
  }

  const handleInstallClick = async () => {
    if (!installPrompt) return
    try {
      installPrompt.prompt()
      await installPrompt.userChoice
    } finally {
      setInstallPrompt(null)
    }
  }

  const handleEpixLogout = () => {
    localStorage.removeItem(EPIX_TOKEN_KEY)
    localStorage.removeItem(EPIX_REFRESH_KEY)
    setEpixToken("")
    setSelectedItem(null)
    setPending([])
    setRecent([])
    setFeedback(null)
    setAuthState("need_login")
  }

  const handleLoginSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setLoginError("")
    setLoginSubmitting(true)
    try {
      const resp = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: loginEmail.trim(),
          password: loginPassword,
        }),
      })
      const data = await resp.json().catch(() => ({}))
      if (!resp.ok || !data?.access_token) {
        setLoginError(data?.detail || data?.message || "Credenciales inválidas.")
        return
      }

      const check = await fetch("/api/v1/plugpay/epix/access-check", {
        headers: { Authorization: `Bearer ${data.access_token}` },
      })
      if (check.ok) {
        const checkData = await check.json().catch(() => ({}))
        localStorage.setItem(EPIX_TOKEN_KEY, data.access_token)
        if (data.refresh_token) localStorage.setItem(EPIX_REFRESH_KEY, data.refresh_token)
        setLoginPassword("")
        if (window.location.pathname === "/epix" && checkData?.pwa_url) {
          const rt = data.refresh_token || ""
          const hash = `#epix_t=${encodeURIComponent(data.access_token)}${rt ? `&epix_rt=${encodeURIComponent(rt)}` : ""}`
          window.location.replace(`${checkData.pwa_url}${hash}`)
          return
        }
        if (checkData?.pwa_url) setPwaUrl(checkData.pwa_url)
        setEpixToken(data.access_token)
        setAuthState("authorized")
      } else {
        // Usuario no autorizado: descartar token y redirigir silenciosamente al inicio
        localStorage.removeItem(EPIX_TOKEN_KEY)
        localStorage.removeItem(EPIX_REFRESH_KEY)
        window.location.replace("/")
      }
    } catch (err: any) {
      console.error("e-PIX login error:", err)
      setLoginError(err?.message || "Error al iniciar sesión.")
    } finally {
      setLoginSubmitting(false)
    }
  }

  if (authState === "checking") {
    return (
      <div className="min-h-screen bg-slate-950 flex items-center justify-center text-slate-300">
        <Loader2 className="w-7 h-7 animate-spin text-emerald-400" />
      </div>
    )
  }

  if (authState === "need_login") {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-4">
        <form
          onSubmit={handleLoginSubmit}
          className="w-full max-w-sm bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-4 shadow-xl"
        >
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-emerald-500/15 border border-emerald-500/40 flex items-center justify-center text-emerald-400">
              <ShieldCheck className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-lg font-black tracking-tight">Acceso</h1>
              <p className="text-xs text-slate-400">Iniciá sesión para continuar</p>
            </div>
          </div>

          {loginError && (
            <div className="p-2.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
              {loginError}
            </div>
          )}

          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-slate-400">Correo</label>
            <input
              type="email"
              data-keep-case="true"
              value={loginEmail}
              onChange={(e) => setLoginEmail(e.target.value)}
              required
              autoComplete="username"
              className="keep-case w-full px-3 py-2.5 rounded-xl bg-slate-950 border border-slate-700 text-sm outline-none focus:border-emerald-500"
              placeholder="usuario@dominio.com"
            />
          </div>

          <div className="space-y-1">
            <label className="text-[11px] font-bold uppercase text-slate-400">Contraseña</label>
            <input
              type="password"
              data-keep-case="true"
              value={loginPassword}
              onChange={(e) => setLoginPassword(e.target.value)}
              required
              autoComplete="current-password"
              className="keep-case w-full px-3 py-2.5 rounded-xl bg-slate-950 border border-slate-700 text-sm outline-none focus:border-emerald-500"
              placeholder="••••••••"
            />
          </div>

          <button
            type="submit"
            disabled={loginSubmitting}
            className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-60 font-bold text-sm text-white transition flex items-center justify-center gap-2 cursor-pointer"
          >
            {loginSubmitting && <Loader2 className="w-4 h-4 animate-spin" />}
            <span>Ingresar</span>
          </button>
        </form>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Cabecera */}
      <header className="sticky top-0 z-20 bg-slate-950/90 backdrop-blur-md border-b border-slate-800 px-4 py-3">
        <div className="max-w-lg mx-auto flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-9 h-9 rounded-xl bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center shrink-0">
              <ScanLine className="w-5 h-5 text-emerald-400" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="text-base font-black tracking-tight text-white">e-PIX</h1>
                <span className="px-1.5 py-0.5 rounded-md text-[10px] font-bold bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                  PRIVADO
                </span>
              </div>
              <p className="text-[11px] text-slate-400 truncate">
                Validador QR · {serverTimeAsu || "America/Asuncion"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {installPrompt && (
              <button
                type="button"
                onClick={handleInstallClick}
                className="px-2.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center gap-1 cursor-pointer"
                title="Instalar e-PIX"
              >
                <Download className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Instalar</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => void fetchPending(false)}
              className="p-2 rounded-xl bg-slate-900 border border-slate-800 text-slate-300 hover:text-white cursor-pointer"
              title="Actualizar"
            >
              <RefreshCw className={`w-4 h-4 ${loadingPending ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={handleEpixLogout}
              className="p-2 rounded-xl bg-slate-900 border border-slate-800 text-slate-400 hover:text-rose-400 cursor-pointer"
              title="Cerrar sesión"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </header>

      <main className="flex-1 w-full max-w-lg mx-auto p-4 space-y-4 pb-10">
        {feedback && (
          <div
            className={`p-3 rounded-xl border text-xs flex items-start gap-2 ${
              feedback.type === "ok"
                ? "bg-emerald-500/10 border-emerald-500/40 text-emerald-300"
                : feedback.type === "warn"
                  ? "bg-amber-500/10 border-amber-500/40 text-amber-300"
                  : "bg-rose-500/10 border-rose-500/40 text-rose-300"
            }`}
          >
            {feedback.type === "ok" ? (
              <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
            ) : feedback.type === "warn" ? (
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
            ) : (
              <XCircle className="w-4 h-4 shrink-0 mt-0.5" />
            )}
            <span className="flex-1">{feedback.text}</span>
            <button
              type="button"
              onClick={() => setFeedback(null)}
              className="opacity-70 hover:opacity-100 cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* Visor de cámara QR */}
        <section className="rounded-2xl bg-slate-900 border border-slate-800 overflow-hidden shadow-lg">
          <div className="px-4 py-2.5 border-b border-slate-800 flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-300">
              Escáner QR de Caja
            </span>
            <div className="flex items-center gap-1.5">
              {scanner.cameraActive && scanner.hasTorch && (
                <button
                  type="button"
                  onClick={() => void scanner.toggleTorch()}
                  className={`p-1.5 rounded-lg border text-xs cursor-pointer ${
                    scanner.torchActive
                      ? "bg-amber-500/20 border-amber-500/40 text-amber-300"
                      : "bg-slate-800 border-slate-700 text-slate-300"
                  }`}
                  title="Linterna"
                >
                  <Flashlight className="w-3.5 h-3.5" />
                </button>
              )}
              {scanner.cameraActive && scanner.availableCameras.length > 1 && (
                <button
                  type="button"
                  onClick={() => void scanner.switchCamera()}
                  className="p-1.5 rounded-lg bg-slate-800 border border-slate-700 text-slate-300 cursor-pointer"
                  title="Cambiar cámara"
                >
                  <SwitchCamera className="w-3.5 h-3.5" />
                </button>
              )}
              <button
                type="button"
                onClick={() =>
                  scanner.cameraActive ? scanner.stopCamera() : void scanner.startCamera()
                }
                className={`px-3 py-1.5 rounded-lg text-xs font-bold flex items-center gap-1.5 cursor-pointer ${
                  scanner.cameraActive
                    ? "bg-rose-600/20 border border-rose-500/40 text-rose-300"
                    : "bg-emerald-600 hover:bg-emerald-500 text-white"
                }`}
              >
                {scanner.cameraLoading ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : scanner.cameraActive ? (
                  <CameraOff className="w-3.5 h-3.5" />
                ) : (
                  <Camera className="w-3.5 h-3.5" />
                )}
                <span>{scanner.cameraActive ? "Detener" : "Escanear QR"}</span>
              </button>
            </div>
          </div>

          <div className="relative bg-black aspect-[4/3] flex items-center justify-center">
            <video
              ref={scanner.videoRef}
              playsInline
              muted
              autoPlay
              className={`w-full h-full object-cover ${scanner.cameraActive ? "block" : "hidden"}`}
            />
            {scanner.cameraActive && (
              <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
                <div className="w-48 h-48 rounded-2xl border-2 border-emerald-400/90 shadow-[0_0_0_9999px_rgba(2,6,23,0.45)]" />
              </div>
            )}
            {!scanner.cameraActive && (
              <div className="p-6 text-center space-y-2">
                <ScanLine className="w-10 h-10 mx-auto text-emerald-500/50" />
                <p className="text-xs text-slate-400">
                  {scanner.cameraError
                    ? scanner.cameraError
                    : "Tocá «Escanear QR» y apuntá al QR en la pantalla de caja, o seleccioná el cobro pendiente abajo."}
                </p>
              </div>
            )}
            {inspecting && (
              <div className="absolute inset-0 bg-slate-950/75 flex items-center justify-center gap-2 text-emerald-300 text-xs font-bold">
                <Loader2 className="w-4 h-4 animate-spin" />
                Consultando cobro...
              </div>
            )}
          </div>

          {/* Entrada manual de código PIX Copia y Cola / referencia */}
          <form
            onSubmit={(e) => {
              e.preventDefault()
              void inspectCode(manualPayload)
            }}
            className="p-3 border-t border-slate-800 flex items-center gap-2"
          >
            <input
              type="text"
              data-keep-case="true"
              value={manualPayload}
              onChange={(e) => setManualPayload(e.target.value)}
              placeholder="Pegar código PIX Copia y Cola o referencia..."
              className="keep-case flex-1 px-3 py-2 rounded-xl bg-slate-950 border border-slate-700 text-xs font-mono outline-none focus:border-emerald-500"
            />
            <button
              type="submit"
              disabled={!manualPayload.trim() || inspecting}
              className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-xs font-bold text-white cursor-pointer"
            >
              Validar
            </button>
          </form>
        </section>

        {/* Bandeja en vivo de cobros pendientes */}
        <section className="space-y-2.5">
          <div className="flex items-center justify-between px-1">
            <h2 className="text-xs font-black uppercase tracking-wider text-slate-300 flex items-center gap-2">
              <Clock className="w-3.5 h-3.5 text-emerald-400" />
              Cobros Pendientes ({pending.length})
            </h2>
            <span className="text-[10px] text-slate-500">CPF {formatCpfDisplay("84729163591")}</span>
          </div>

          {loadError && (
            <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
              {loadError}
            </div>
          )}

          {pending.length === 0 ? (
            <div className="p-6 rounded-2xl bg-slate-900/60 border border-slate-800 text-center text-xs text-slate-500">
              No hay QR e-PIX pendientes en este momento.
            </div>
          ) : (
            <div className="space-y-2">
              {pending.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    setFeedback(null)
                    setSelectedItem(item)
                  }}
                  className="w-full text-left p-3.5 rounded-2xl bg-slate-900 hover:bg-slate-800/90 border border-emerald-500/30 transition cursor-pointer flex items-center justify-between gap-3"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-black text-emerald-400 font-mono">
                        ID {item.id_transacao}
                      </span>
                      <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 text-[10px] font-bold">
                        PENDIENTE
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-400 truncate">
                      {item.cajero} · {item.created_at_asu}
                    </div>
                    <div className="text-[10px] text-slate-500 font-mono truncate">
                      Ref: {item.referencia_interna}
                    </div>
                  </div>

                  <div className="text-right shrink-0 space-y-0.5">
                    <div className="text-base font-black text-white whitespace-nowrap tabular-nums">
                      {formatBRL(item.value_brl)}
                    </div>
                    <div className="text-xs font-bold text-slate-400 whitespace-nowrap tabular-nums">
                      {formatPYG(item.monto_pyg)}
                    </div>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>

        {/* Últimas operaciones del día */}
        {recent.length > 0 && (
          <section className="space-y-2">
            <h2 className="text-[11px] font-bold uppercase tracking-wider text-slate-500 px-1">
              Últimas decisiones de hoy
            </h2>
            <div className="space-y-1.5">
              {recent.map((item) => (
                <div
                  key={item.id}
                  className="px-3 py-2.5 rounded-xl bg-slate-900/50 border border-slate-800/80 flex items-center justify-between gap-2 text-xs"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono font-bold text-slate-300">
                        ID {item.id_transacao}
                      </span>
                      <span
                        className={`px-1.5 py-0.5 rounded text-[9px] font-bold ${
                          item.status === 1
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {item.status_label}
                      </span>
                    </div>
                    <div className="text-[10px] text-slate-500">
                      {item.decided_at_asu || item.created_at_asu}
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <div className="font-bold text-slate-200 whitespace-nowrap tabular-nums">
                      {formatBRL(item.value_brl)}
                    </div>
                    <div className="text-[10px] text-slate-500 whitespace-nowrap tabular-nums">
                      {formatPYG(item.monto_pyg)}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}
      </main>

      {/* Modal Canónico de Confirmación (Regla 14) */}
      {selectedItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-sm">
          <div className="w-full max-w-md max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-slate-900 border border-emerald-500/30">
            {/* Cabecera fija */}
            <div className="shrink-0 px-5 py-4 border-b border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <h2 className="text-base font-black text-white">Confirmar Pago PIX</h2>
                <span className="px-2 py-0.5 rounded-md text-[10px] font-black bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
                  e-PIX
                </span>
              </div>
              <button
                type="button"
                onClick={() => setSelectedItem(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer"
                aria-label="Cerrar"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Cuerpo scrolleable */}
            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              <div className="p-4 rounded-2xl bg-slate-950 border border-slate-800 text-center space-y-1">
                <div className="text-[11px] uppercase font-bold tracking-wider text-slate-400">
                  Total a validar
                </div>
                <div className="text-3xl font-black text-emerald-400 whitespace-nowrap tabular-nums">
                  {formatBRL(selectedItem.value_brl)}
                </div>
                <div className="text-sm font-bold text-slate-300 whitespace-nowrap tabular-nums">
                  {formatPYG(selectedItem.monto_pyg)}
                </div>
              </div>

              <div className="rounded-xl bg-slate-950/60 border border-slate-800 divide-y divide-slate-800 text-xs">
                <div className="px-3.5 py-2.5 flex justify-between gap-2">
                  <span className="text-slate-400">Estado</span>
                  <span
                    className={`font-black ${
                      selectedItem.status === 1
                        ? "text-emerald-400"
                        : selectedItem.status === 6
                          ? "text-rose-400"
                          : "text-amber-300"
                    }`}
                  >
                    {selectedItem.status_label}
                  </span>
                </div>
                <div className="px-3.5 py-2.5 flex justify-between gap-2">
                  <span className="text-slate-400">CPF</span>
                  <span className="font-mono font-bold text-slate-100">
                    {formatCpfDisplay(selectedItem.cpf)}
                  </span>
                </div>
                <div className="px-3.5 py-2.5 flex justify-between gap-2">
                  <span className="text-slate-400">ID Transacción</span>
                  <span className="font-mono font-bold text-slate-100">
                    {selectedItem.id_transacao}
                  </span>
                </div>
                <div className="px-3.5 py-2.5 flex justify-between gap-2">
                  <span className="text-slate-400 shrink-0">Referencia</span>
                  <span className="font-mono text-[11px] text-slate-200 break-all text-right">
                    {selectedItem.referencia_interna}
                  </span>
                </div>
                <div className="px-3.5 py-2.5 flex justify-between gap-2">
                  <span className="text-slate-400">Cajero</span>
                  <span className="font-semibold text-slate-100 text-right">
                    {selectedItem.cajero}
                  </span>
                </div>
                <div className="px-3.5 py-2.5 flex justify-between gap-2">
                  <span className="text-slate-400">Hora (Asunción)</span>
                  <span className="font-mono text-slate-100">{selectedItem.created_at_asu}</span>
                </div>
              </div>

              {selectedItem.status === 1 && (
                <div className="p-3 rounded-xl bg-emerald-500/15 border border-emerald-500/40 text-xs text-emerald-300 font-bold flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                  <span>Pago aprobado. La caja imprimirá el voucher PIX en segundos.</span>
                </div>
              )}

              {selectedItem.status === 6 && (
                <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/40 text-xs text-rose-300 font-bold flex items-center gap-2">
                  <XCircle className="w-4 h-4 shrink-0" />
                  <span>Pago cancelado o expirado.</span>
                </div>
              )}
            </div>

            {/* Pie de acciones fijo */}
            <div className="shrink-0 px-5 py-3.5 border-t border-slate-800 bg-slate-900 flex items-center gap-2.5">
              {selectedItem.status === 0 ? (
                <>
                  <button
                    type="button"
                    disabled={deciding !== null}
                    onClick={() => void handleDecide("reject")}
                    className="flex-1 py-2.5 px-3 rounded-xl bg-rose-600/20 hover:bg-rose-600/30 border border-rose-500/40 text-rose-300 font-bold text-xs flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-50"
                  >
                    {deciding === "reject" ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <XCircle className="w-4 h-4" />
                    )}
                    <span>Rechazar / Cancelar</span>
                  </button>
                  <button
                    type="button"
                    disabled={deciding !== null}
                    onClick={() => void handleDecide("approve")}
                    className="flex-1 py-2.5 px-3 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-black text-xs flex items-center justify-center gap-1.5 cursor-pointer shadow-lg shadow-emerald-600/25 disabled:opacity-50"
                  >
                    {deciding === "approve" ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <CheckCircle2 className="w-4 h-4" />
                    )}
                    <span>Aprobar Pago PIX</span>
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  onClick={() => setSelectedItem(null)}
                  className="w-full py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-white font-bold text-xs cursor-pointer"
                >
                  Cerrar
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

/* === END E-PIX EXPERIMENT === */
