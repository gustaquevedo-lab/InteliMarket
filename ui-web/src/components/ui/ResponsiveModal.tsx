import React, { useEffect, useId, useRef } from "react"
import { X } from "lucide-react"

interface ResponsiveModalProps {
  open: boolean
  onClose: () => void
  title: string
  subtitle?: string
  children: React.ReactNode
  footer?: React.ReactNode
  maxWidthClass?: string
  closeOnBackdrop?: boolean
}

/** Modal nativo <dialog> conforme al Estándar Canónico (cabecera/pie fijos, cuerpo scrolleable). */
export function ResponsiveModal({
  open,
  onClose,
  title,
  subtitle,
  children,
  footer,
  maxWidthClass = "max-w-lg",
  closeOnBackdrop = true,
}: ResponsiveModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const pressedOutsideRef = useRef(false)

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (open && !dialog.open) {
      dialog.showModal()
    } else if (!open && dialog.open) {
      dialog.close()
    }
  }, [open])

  const isOutside = (e: React.PointerEvent<HTMLDialogElement>, dialog: HTMLDialogElement) => {
    const r = dialog.getBoundingClientRect()
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onPointerDown={(e) => {
        if (!closeOnBackdrop || !dialogRef.current) return
        pressedOutsideRef.current = isOutside(e, dialogRef.current)
      }}
      onPointerUp={(e) => {
        if (!closeOnBackdrop || !dialogRef.current) return
        if (pressedOutsideRef.current && isOutside(e, dialogRef.current)) {
          onClose()
        }
        pressedOutsideRef.current = false
      }}
      className={`p-0 m-auto w-[calc(100vw-1rem)] sm:w-full ${maxWidthClass} max-h-[90dvh] bg-white dark:bg-slate-900 text-gray-900 dark:text-gray-100 rounded-2xl shadow-2xl border border-gray-200 dark:border-gray-700 overflow-hidden backdrop:bg-slate-950/60 open:flex open:flex-col`}
    >
      <div className="shrink-0 flex items-start justify-between gap-3 px-4 sm:px-6 py-4 border-b border-gray-200 dark:border-gray-800">
        <div className="min-w-0 text-left">
          <h1 id={titleId} className="text-base sm:text-lg font-bold text-gray-900 dark:text-white leading-snug">
            {title}
          </h1>
          {subtitle && (
            <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">{subtitle}</p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Cerrar ventana"
          className="shrink-0 min-h-[40px] min-w-[40px] flex items-center justify-center rounded-xl text-gray-400 hover:text-gray-700 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors"
        >
          <X className="w-5 h-5" aria-hidden="true" />
        </button>
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto px-4 sm:px-6 py-4">
        {children}
      </div>

      {footer && (
        <div className="shrink-0 px-4 sm:px-6 py-3 border-t border-gray-200 dark:border-gray-800 bg-slate-50 dark:bg-slate-900/95 flex flex-wrap items-center justify-end gap-2">
          {footer}
        </div>
      )}
    </dialog>
  )
}
