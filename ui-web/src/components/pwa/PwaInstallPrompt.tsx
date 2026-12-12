import { useEffect, useState } from "react"
import { Download, Share, X } from "lucide-react"

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>
}

const DISMISS_KEY = "pwa_install_dismissed_at"
const DISMISS_TTL_MS = 7 * 24 * 60 * 60 * 1000

function isStandalone(): boolean {
  if (typeof window === "undefined") return true
  return (
    window.matchMedia("(display-mode: standalone)").matches ||
    (window.navigator as { standalone?: boolean }).standalone === true
  )
}

function isDismissedRecently(): boolean {
  try {
    const raw = localStorage.getItem(DISMISS_KEY)
    if (!raw) return false
    return Date.now() - Number(raw) < DISMISS_TTL_MS
  } catch {
    return false
  }
}

function isIosSafari(): boolean {
  if (typeof navigator === "undefined") return false
  const ua = navigator.userAgent
  const ios = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)
  const safari = /Safari/.test(ua) && !/CriOS|FxiOS|EdgiOS/.test(ua)
  return ios && safari
}

/** Banner discreto para instalar la PWA unificada en Android/Chrome o iOS Safari. */
export function PwaInstallPrompt() {
  const [deferredPrompt, setDeferredPrompt] = useState<BeforeInstallPromptEvent | null>(null)
  const [showIosGuide, setShowIosGuide] = useState(false)
  const [dismissed, setDismissed] = useState(true)

  useEffect(() => {
    if (typeof window === "undefined") return
    if (window.location.pathname.startsWith("/pos") || isStandalone() || isDismissedRecently()) {
      return
    }
    setDismissed(false)

    if (isIosSafari()) {
      setShowIosGuide(true)
      return
    }

    const onBeforeInstall = (e: Event) => {
      e.preventDefault()
      setDeferredPrompt(e as BeforeInstallPromptEvent)
    }
    window.addEventListener("beforeinstallprompt", onBeforeInstall)
    return () => window.removeEventListener("beforeinstallprompt", onBeforeInstall)
  }, [])

  if (dismissed || (!deferredPrompt && !showIosGuide)) return null

  const handleDismiss = () => {
    try {
      localStorage.setItem(DISMISS_KEY, String(Date.now()))
    } catch {
      // Ignora si el almacenamiento está bloqueado
    }
    setDismissed(true)
  }

  const handleInstall = async () => {
    if (!deferredPrompt) return
    await deferredPrompt.prompt()
    const choice = await deferredPrompt.userChoice
    if (choice.outcome === "accepted") {
      setDismissed(true)
    }
    setDeferredPrompt(null)
  }

  return (
    <div
      role="region"
      aria-label="Instalar aplicación"
      className="md:hidden fixed bottom-[calc(4.5rem+env(safe-area-inset-bottom,0px))] inset-x-3 z-30 bg-slate-900/95 dark:bg-slate-800/95 text-white border border-white/10 rounded-2xl shadow-2xl backdrop-blur-md px-3.5 py-3 flex items-center gap-3"
    >
      <div className="w-9 h-9 rounded-xl bg-primary/20 text-primary-light flex items-center justify-center shrink-0">
        {showIosGuide ? <Share className="w-4 h-4" aria-hidden="true" /> : <Download className="w-4 h-4" aria-hidden="true" />}
      </div>
      <div className="flex-1 min-w-0 text-left">
        <p className="text-xs font-bold leading-tight">Instalar InteliMarket</p>
        {showIosGuide ? (
          <p className="text-[11px] text-slate-300 leading-snug mt-0.5">
            Tocá <span className="font-semibold text-white">Compartir</span> y luego{" "}
            <span className="font-semibold text-white">Agregar a inicio</span>.
          </p>
        ) : (
          <p className="text-[11px] text-slate-300 leading-snug mt-0.5 truncate">
            Acceso rápido desde tu pantalla de inicio
          </p>
        )}
      </div>
      {!showIosGuide && (
        <button
          type="button"
          onClick={handleInstall}
          className="px-3 py-2 rounded-xl bg-primary text-white text-xs font-bold shrink-0 min-h-[36px] active:scale-95"
        >
          Instalar
        </button>
      )}
      <button
        type="button"
        onClick={handleDismiss}
        aria-label="Cerrar aviso de instalación"
        className="p-2 rounded-lg text-slate-400 hover:text-white shrink-0 min-h-[36px] min-w-[36px] flex items-center justify-center"
      >
        <X className="w-4 h-4" aria-hidden="true" />
      </button>
    </div>
  )
}
