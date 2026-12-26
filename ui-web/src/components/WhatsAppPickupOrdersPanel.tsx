import React, { useState, useEffect, useCallback, useMemo, useRef } from "react"
import { BarcodeFormat } from "@zxing/library"
import {
  QrCode, Camera, Search, CheckCircle2, ShieldAlert, PackageCheck,
  Receipt, Printer, RefreshCw, Loader2, MapPin, Phone, Truck, Store,
  Clock, Lock, X, SwitchCamera, Flashlight, ShoppingBag, Banknote,
  Sparkles, AlertTriangle
} from "lucide-react"
import { api, type SalesOrder, type Sale } from "../api"
import { formatPYG } from "../utils/format"
import { useToast } from "../context/ToastContext"
import { useBarcodeScannerCamera } from "../hooks/useBarcodeScannerCamera"
import FacturaA4Modal from "../pages/sales/FacturaA4Modal"
import CurrencyInput from "./CurrencyInput"

interface WhatsAppPickupOrdersPanelProps {
  mode?: "pwa" | "erp"
  onPendingCountChange?: (count: number) => void
  onPositiveAction?: () => void
}

type QueueFilter = "por_facturar" | "listos_retiro" | "entregados"

function formatAsuncionDateTime(iso?: string | null): string {
  if (!iso) return "—"
  try {
    return new Intl.DateTimeFormat("es-PY", {
      timeZone: "America/Asuncion",
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(iso))
  } catch {
    return String(iso)
  }
}

function extractMapsUrl(text?: string | null): string | null {
  if (!text) return null
  const m = text.match(/https?:\/\/(?:www\.)?(?:maps\.google\.com|google\.com\/maps)[^\s)]+/i)
  return m ? m[0] : null
}

function getCustomerName(o: SalesOrder): string {
  return o.customer_nombre || o.customer?.razon_social || "Cliente WhatsApp"
}

function getCustomerDoc(o: SalesOrder): string {
  return o.customer_doc || o.customer?.ruc || (o.customer as any)?.ci || "—"
}

function getCustomerPhone(o: SalesOrder): string {
  const raw = o.customer_telefono || (o.customer as any)?.telefono || ""
  if (raw) return String(raw).replace(/\D/g, "")
  const m = String(o.observaciones || "").match(/Tel:\s*\+?(\d{8,15})/i)
  return m ? m[1] : ""
}

function isActionableWhatsAppOrder(o: SalesOrder): boolean {
  if (o.estado === "cancelado" || o.estado === "rechazado") return false
  // Ignorar carritos abandonados en borrador que nunca confirmaron pago ni retiro en caja
  if (o.estado === "borrador" && o.payment_status !== "pagado" && o.payment_status !== "al_retirar") {
    return false
  }
  return true
}

function getPaymentBadge(o: SalesOrder) {
  if (o.payment_status === "pagado") {
    const methodLabel =
      o.payment_method === "plugpay_pix"
        ? "PIX"
        : o.payment_method === "bancard_qr"
          ? "BANCARD QR"
          : (o.payment_method || "DIGITAL").toUpperCase()
    const ticketSuffix = o.payment_ticket ? ` · Boleta #${o.payment_ticket}` : ""
    return {
      isPaid: true,
      isAwaitingDigital: false,
      label: `PAGADO · ${methodLabel}${ticketSuffix}`,
      className:
        "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30",
    }
  }
  if (
    o.payment_status === "pendiente" &&
    (o.payment_method === "bancard_qr" || o.payment_method === "plugpay_pix")
  ) {
    return {
      isPaid: false,
      isAwaitingDigital: true,
      label: o.payment_method === "plugpay_pix" ? "ESPERANDO PAGO PIX" : "ESPERANDO PAGO QR",
      className:
        "bg-blue-500/15 text-blue-700 dark:text-blue-300 border border-blue-500/30",
    }
  }
  return {
    isPaid: false,
    isAwaitingDigital: false,
    label: "COBRAR EN CAJA AL RETIRAR",
    className:
      "bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30",
  }
}

export default function WhatsAppPickupOrdersPanel({
  mode = "erp",
  onPendingCountChange,
  onPositiveAction,
}: WhatsAppPickupOrdersPanelProps) {
  const toast = useToast()
  const [orders, setOrders] = useState<SalesOrder[]>([])
  const [loading, setLoading] = useState(true)
  const [queueFilter, setQueueFilter] = useState<QueueFilter>("por_facturar")
  const [actionOrderId, setActionOrderId] = useState<string | null>(null)

  // Validador de Retiro (QR / Pistola USB / Cámara / PIN)
  const [verifyCode, setVerifyCode] = useState("")
  const [verifying, setVerifying] = useState(false)
  const [verifyResult, setVerifyResult] = useState<{
    valid: boolean
    not_found?: boolean
    already_delivered?: boolean
    detail: string
    order: SalesOrder | null
  } | null>(null)
  const [cameraModalOpen, setCameraModalOpen] = useState(false)
  const inputRef = useRef<HTMLInputElement | null>(null)

  // Visor Factura A4 (001-020)
  const [printingSale, setPrintingSale] = useState<Sale | null>(null)
  const [loadingSaleId, setLoadingSaleId] = useState<string | null>(null)

  // Regla Comercial de Delivery WhatsApp (Toggle Promo Gratis vs Cobrar Tarifa)
  const [deliveryEnabled, setDeliveryEnabled] = useState<boolean>(false)
  const [deliveryFeePyg, setDeliveryFeePyg] = useState<number>(15000)
  const [deliveryFreeMinPyg, setDeliveryFreeMinPyg] = useState<number>(0)
  const [savingDeliveryCfg, setSavingDeliveryCfg] = useState<boolean>(false)
  const [deliveryEditorOpen, setDeliveryEditorOpen] = useState<boolean>(false)

  const fetchDeliverySettings = useCallback(async () => {
    try {
      const cfg = await api.whatsapp.getDeliverySettings()
      setDeliveryEnabled(Boolean(cfg.delivery_charge_enabled))
      setDeliveryFeePyg(Number(cfg.delivery_fee_pyg ?? 15000))
      setDeliveryFreeMinPyg(Number(cfg.delivery_free_min_pyg ?? 0))
    } catch (err) {
      console.error("Error consultando configuración de Delivery WhatsApp:", err)
    }
  }, [])

  useEffect(() => {
    fetchDeliverySettings()
  }, [fetchDeliverySettings])

  const handleToggleDeliveryCharge = async () => {
    const nextEnabled = !deliveryEnabled
    setSavingDeliveryCfg(true)
    try {
      const res = await api.whatsapp.updateDeliverySettings({
        delivery_charge_enabled: nextEnabled,
        delivery_fee_pyg: deliveryFeePyg,
        delivery_free_min_pyg: deliveryFreeMinPyg,
      })
      setDeliveryEnabled(res.delivery_charge_enabled)
      setDeliveryFeePyg(res.delivery_fee_pyg)
      setDeliveryFreeMinPyg(res.delivery_free_min_pyg)
      if (res.delivery_charge_enabled) {
        setDeliveryEditorOpen(true)
        toast.success(
          "Cobro de Delivery Activado",
          `El bot sumará ${formatPYG(res.delivery_fee_pyg)} antes del pago y lo incluirá en la factura 001-020.`
        )
      } else {
        toast.success(
          "Promo Delivery Gratis Activada",
          "Los pedidos por WhatsApp se cotizan con envío sin cargo (₲\u00A00)."
        )
      }
    } catch (err: any) {
      toast.error("No se pudo cambiar el modo de Delivery", err?.message || "Intentá de nuevo.")
    } finally {
      setSavingDeliveryCfg(false)
    }
  }

  const handleSaveDeliveryAmounts = async (e: React.FormEvent) => {
    e.preventDefault()
    setSavingDeliveryCfg(true)
    try {
      const res = await api.whatsapp.updateDeliverySettings({
        delivery_charge_enabled: deliveryEnabled,
        delivery_fee_pyg: deliveryFeePyg,
        delivery_free_min_pyg: deliveryFreeMinPyg,
      })
      setDeliveryEnabled(res.delivery_charge_enabled)
      setDeliveryFeePyg(res.delivery_fee_pyg)
      setDeliveryFreeMinPyg(res.delivery_free_min_pyg)
      setDeliveryEditorOpen(false)
      onPositiveAction?.()
      toast.success(
        "Tarifa de Delivery Guardada",
        res.delivery_charge_enabled
          ? `Costo: ${formatPYG(res.delivery_fee_pyg)}${res.delivery_free_min_pyg > 0 ? ` · Gratis desde ${formatPYG(res.delivery_free_min_pyg)}` : ""}`
          : "Modo Promo Delivery Gratis activo."
      )
    } catch (err: any) {
      toast.error("No se pudo guardar la tarifa", err?.message || "Verificá los importes.")
    } finally {
      setSavingDeliveryCfg(false)
    }
  }

  const fetchWaOrders = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      const list = await api.salesOrders.list({
        canal: "whatsapp",
        include_items: true,
        limit: 80,
      })
      const arr = (Array.isArray(list) ? list : []).filter(isActionableWhatsAppOrder)
      setOrders(arr)
      const pendingAction = arr.filter(
        (o) =>
          !o.entregado_at &&
          o.estado !== "completado" &&
          !o.sale_id &&
          o.estado !== "listo" &&
          (o.payment_status === "pagado" || o.payment_status === "al_retirar")
      ).length
      onPendingCountChange?.(pendingAction)
    } catch (err: any) {
      console.error("Error cargando pedidos WhatsApp:", err)
      if (!silent) {
        toast.error(
          "Error al cargar pedidos WhatsApp",
          err?.message || "No se pudo consultar la bandeja de pedidos."
        )
      }
    } finally {
      if (!silent) setLoading(false)
    }
  }, [onPendingCountChange, toast])

  useEffect(() => {
    fetchWaOrders()
    const timer = setInterval(() => fetchWaOrders(true), 15000)
    return () => clearInterval(timer)
  }, [fetchWaOrders])

  const buckets = useMemo(() => {
    const porFacturar: SalesOrder[] = []
    const listosRetiro: SalesOrder[] = []
    const entregados: SalesOrder[] = []

    for (const o of orders) {
      if (o.estado === "cancelado" || o.estado === "rechazado") continue
      if (o.entregado_at || o.estado === "completado") {
        entregados.push(o)
      } else if (o.sale_id || o.estado === "facturado" || o.estado === "listo") {
        listosRetiro.push(o)
      } else {
        porFacturar.push(o)
      }
    }
    return { porFacturar, listosRetiro, entregados }
  }, [orders])

  const visibleOrders =
    queueFilter === "por_facturar"
      ? buckets.porFacturar
      : queueFilter === "listos_retiro"
        ? buckets.listosRetiro
        : buckets.entregados

  const runVerifyCode = useCallback(
    async (rawCode: string) => {
      const cleaned = rawCode.trim()
      if (!cleaned) {
        toast.warning("Código vacío", "Escaneá el QR de retiro o ingresá el PIN de 4 dígitos.")
        return
      }
      setVerifying(true)
      try {
        const res = await api.salesOrders.verifyPickup(cleaned)
        setVerifyResult(res)
        if (res.already_delivered) {
          toast.error("Retiro Bloqueado", res.detail)
        } else if (res.not_found || !res.valid) {
          toast.warning("Pase no encontrado", res.detail)
        } else {
          onPositiveAction?.()
          toast.success("Pase válido", `Pedido ${res.order?.numero || ""} verificado para entrega.`)
        }
      } catch (err: any) {
        console.error("Error verificando retiro:", err)
        toast.error("Error al verificar", err?.message || "No se pudo validar el código.")
      } finally {
        setVerifying(false)
      }
    },
    [toast, onPositiveAction]
  )

  const qrFormats = useMemo(() => [BarcodeFormat.QR_CODE, BarcodeFormat.CODE_128], [])

  const scanner = useBarcodeScannerCamera({
    formats: qrFormats,
    storageKey: "supervisor_wa_pickup_camera_id",
    onScan: async (scannedText) => {
      scanner.stopCamera()
      setCameraModalOpen(false)
      setVerifyCode(scannedText)
      await runVerifyCode(scannedText)
    },
  })

  const openCameraScanner = async () => {
    setCameraModalOpen(true)
    await scanner.startCamera()
  }

  const closeCameraScanner = () => {
    scanner.stopCamera()
    setCameraModalOpen(false)
  }

  const handleMarkPreparing = async (o: SalesOrder) => {
    setActionOrderId(o.id)
    try {
      await api.salesOrders.changeStatus(o.id, "en_preparacion")
      onPositiveAction?.()
      toast.success("En preparación", `Pedido ${o.numero} marcado en armado de bolsa.`)
      await fetchWaOrders(true)
    } catch (err: any) {
      toast.error("No se pudo actualizar", err?.message || "Intentá de nuevo.")
    } finally {
      setActionOrderId(null)
    }
  }

  const handleInvoiceAndNotify = async (o: SalesOrder) => {
    setActionOrderId(o.id)
    try {
      const updated = await api.salesOrders.invoiceAndReady(o.id)
      onPositiveAction?.()
      toast.success(
        `Factura ${updated.factura_numero || "001-020"} emitida`,
        `Se envió el Pase QR (PIN ${updated.pickup_pin || ""}) y el PDF oficial al WhatsApp del cliente.`
      )
      await fetchWaOrders(true)
      if (verifyResult?.order?.id === o.id) {
        setVerifyResult({
          valid: true,
          already_delivered: false,
          detail: "Factura emitida y pase listo para entrega.",
          order: updated,
        })
      }
      setQueueFilter("listos_retiro")
    } catch (err: any) {
      console.error("Error facturando pedido WhatsApp:", err)
      toast.error(
        "Error al facturar en 001-020",
        err?.message || "Verificá la secuencia del punto de emisión 001-020."
      )
    } finally {
      setActionOrderId(null)
    }
  }

  const handlePrepareUnpaid = async (o: SalesOrder) => {
    setActionOrderId(o.id)
    try {
      await api.salesOrders.prepareUnpaid(o.id)
      onPositiveAction?.()
      toast.success(
        "Bolsa lista notificada",
        `Se avisó al cliente por WhatsApp que pase por caja para abonar y retirar ${o.numero}.`
      )
      await fetchWaOrders(true)
      setQueueFilter("listos_retiro")
    } catch (err: any) {
      toast.error("No se pudo notificar", err?.message || "Intentá de nuevo.")
    } finally {
      setActionOrderId(null)
    }
  }

  const handleConfirmDelivery = async (o: SalesOrder) => {
    setActionOrderId(o.id)
    try {
      const updated = await api.salesOrders.confirmPickup(o.id)
      onPositiveAction?.()
      toast.success(
        "Entrega registrada y bloqueada",
        `Pedido ${updated.numero} entregado. El QR/PIN quedó invalidado contra segundo uso.`
      )
      setVerifyCode("")
      setVerifyResult(null)
      await fetchWaOrders(true)
    } catch (err: any) {
      console.error("Error confirmando entrega:", err)
      toast.error("No se pudo confirmar entrega", err?.message || "Revisá si ya fue entregado.")
    } finally {
      setActionOrderId(null)
    }
  }

  const handleOpenFacturaModal = async (saleId?: string | null) => {
    if (!saleId) return
    setLoadingSaleId(saleId)
    try {
      const sale = await api.sales.get(saleId)
      setPrintingSale(sale)
    } catch (err: any) {
      console.error("Error abriendo Factura A4:", err)
      toast.error("Error al abrir factura", err?.message || "No se pudo recuperar el comprobante.")
    } finally {
      setLoadingSaleId(null)
    }
  }

  const isPwa = mode === "pwa"

  return (
    <div className="space-y-4">
      {/* ══════════════════════════════════════════════════════════════════
          1. VALIDADOR DE RETIRO ÚNICO (QR / PISTOLA USB / CÁMARA / PIN 4)
      ══════════════════════════════════════════════════════════════════ */}
      <div className="bg-gradient-to-br from-slate-900 via-slate-900 to-slate-950 text-white rounded-2xl sm:rounded-3xl p-4 sm:p-5 border border-slate-800 shadow-lg">
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="flex items-center gap-2.5">
            <div className="w-10 h-10 rounded-2xl bg-amber-500/20 border border-amber-500/30 text-amber-400 flex items-center justify-center shrink-0">
              <QrCode className="w-5 h-5" />
            </div>
            <div>
              <h3 className="font-black text-sm sm:text-base tracking-tight text-white">
                Validador de Retiro Único (Atención al Cliente)
              </h3>
              <p className="text-[11px] text-slate-400 leading-snug">
                Escaneá el QR del celular del cliente o ingresá su PIN de 4 dígitos. Bloquea doble retiro.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => fetchWaOrders()}
            className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 transition cursor-pointer shrink-0"
            title="Actualizar bandeja"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin text-amber-400" : ""}`} />
          </button>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault()
            runVerifyCode(verifyCode)
          }}
          className="flex flex-col sm:flex-row gap-2"
        >
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              ref={inputRef}
              type="text"
              value={verifyCode}
              onChange={(e) => setVerifyCode(e.target.value)}
              placeholder="Pistola QR, PIN de 4 dígitos (ej: 4829) o Nº WA-..."
              className="w-full bg-slate-950/90 border border-slate-700/80 focus:border-amber-400 rounded-xl pl-10 pr-9 py-2.5 text-xs sm:text-sm font-mono font-bold text-white placeholder:text-slate-500 outline-none"
            />
            {verifyCode && (
              <button
                type="button"
                onClick={() => {
                  setVerifyCode("")
                  setVerifyResult(null)
                  inputRef.current?.focus()
                }}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-white p-1 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>

          <div className="flex gap-2">
            <button
              type="submit"
              disabled={verifying}
              className="flex-1 sm:flex-none px-4 py-2.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-black text-xs flex items-center justify-center gap-1.5 transition cursor-pointer disabled:opacity-50"
            >
              {verifying ? <Loader2 className="w-4 h-4 animate-spin" /> : <PackageCheck className="w-4 h-4" />}
              <span>Validar Pase</span>
            </button>

            <button
              type="button"
              onClick={openCameraScanner}
              className="flex-1 sm:flex-none px-3.5 py-2.5 rounded-xl bg-emerald-500/20 hover:bg-emerald-500/30 border border-emerald-500/40 text-emerald-300 font-black text-xs flex items-center justify-center gap-1.5 transition cursor-pointer"
            >
              <Camera className="w-4 h-4" />
              <span>Cámara QR</span>
            </button>
          </div>
        </form>

        {/* TARJETA DE RESULTADO DE VERIFICACIÓN */}
        {verifyResult && (
          <div className="mt-3">
            {verifyResult.already_delivered && verifyResult.order ? (
              <div className="rounded-2xl bg-rose-950/90 border-2 border-rose-500 p-4 space-y-2 animate-fade-in">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2 text-rose-300 font-black text-sm">
                    <Lock className="w-5 h-5 text-rose-400 shrink-0" />
                    <span>RETIRO BLOQUEADO — ESTE PEDIDO YA FUE ENTREGADO</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setVerifyResult(null)}
                    className="text-rose-300/70 hover:text-white cursor-pointer"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
                <p className="text-xs text-rose-200 font-semibold">
                  El pedido <span className="font-mono font-black">{verifyResult.order.numero}</span> de{" "}
                  <strong>{getCustomerName(verifyResult.order)}</strong> ya fue retirado el{" "}
                  <span className="font-mono font-black">
                    {formatAsuncionDateTime(verifyResult.order.entregado_at)}
                  </span>{" "}
                  por <strong>{verifyResult.order.entregado_por_nombre || "Supervisión"}</strong>.
                </p>
                <p className="text-[11px] text-rose-300/90">
                  No entregar mercadería nuevamente con este QR o PIN.
                </p>
              </div>
            ) : !verifyResult.valid || !verifyResult.order ? (
              <div className="rounded-2xl bg-amber-950/80 border border-amber-500/50 p-3.5 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs text-amber-200 font-bold">
                  <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
                  <span>{verifyResult.detail || "No se encontró ningún pedido con ese código o PIN."}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setVerifyResult(null)}
                  className="text-amber-300 hover:text-white cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            ) : (
              <div className="rounded-2xl bg-emerald-950/85 border-2 border-emerald-500 p-4 space-y-3 animate-fade-in">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2 text-emerald-300 font-black text-sm">
                      <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
                      <span>PASE VÁLIDO PARA ENTREGA — {verifyResult.order.numero}</span>
                    </div>
                    <div className="text-xs text-slate-200 mt-0.5 font-bold">
                      {getCustomerName(verifyResult.order)} · Doc:{" "}
                      <span className="font-mono">{getCustomerDoc(verifyResult.order)}</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setVerifyResult(null)}
                    className="text-emerald-300/70 hover:text-white cursor-pointer"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                <div className="flex flex-wrap gap-2 text-[11px]">
                  {verifyResult.order.factura_numero ? (
                    <span className="px-2.5 py-1 rounded-lg bg-emerald-500/20 border border-emerald-400/40 text-emerald-200 font-mono font-bold">
                      Factura {verifyResult.order.factura_numero}
                    </span>
                  ) : verifyResult.order.payment_status === "pagado" ? (
                    <span className="px-2.5 py-1 rounded-lg bg-amber-500/20 border border-amber-400/40 text-amber-200 font-bold">
                      Pagado · Falta emitir Factura 001-020
                    </span>
                  ) : (
                    <span className="px-2.5 py-1 rounded-lg bg-amber-500/25 border border-amber-400/50 text-amber-200 font-bold">
                      COBRAR EN CAJA ANTES DE ENTREGAR
                    </span>
                  )}
                  <span className="px-2.5 py-1 rounded-lg bg-slate-900/80 border border-slate-700 text-white font-mono font-black whitespace-nowrap">
                    Total: {formatPYG(verifyResult.order.total || 0)}
                  </span>
                </div>

                {/* Detalle rápido de bolsa */}
                <div className="bg-slate-950/70 rounded-xl p-2.5 border border-slate-800 divide-y divide-slate-800/80 text-xs">
                  {(verifyResult.order.items || []).map((it, i) => (
                    <div key={i} className="py-1.5 flex items-center justify-between gap-2">
                      <span className="font-bold text-slate-100">
                        <span className="text-amber-400 font-mono mr-1.5">{Number(it.cantidad || 1)}×</span>
                        {it.descripcion || it.producto?.nombre || it.product?.nombre || "Producto"}
                      </span>
                      <span className="font-mono text-slate-300 whitespace-nowrap">
                        {formatPYG(it.total ?? Number(it.cantidad || 1) * Number(it.precio_unitario || 0))}
                      </span>
                    </div>
                  ))}
                  {verifyResult.order.modalidad_entrega === "delivery" && (
                    <div className="py-1.5 flex items-center justify-between gap-2 text-blue-300">
                      <span className="font-bold">🛵 Servicio de Delivery</span>
                      <span className="font-mono font-black whitespace-nowrap">
                        {Number(verifyResult.order.costo_delivery || 0) > 0
                          ? formatPYG(Number(verifyResult.order.costo_delivery))
                          : "GRATIS"}
                      </span>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap gap-2 pt-1">
                  {verifyResult.order.payment_status === "pagado" && !verifyResult.order.sale_id && (
                    <button
                      type="button"
                      disabled={actionOrderId === verifyResult.order.id}
                      onClick={() => handleInvoiceAndNotify(verifyResult.order!)}
                      className="flex-1 px-4 py-2.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-black text-xs flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-50"
                    >
                      {actionOrderId === verifyResult.order.id ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        <Receipt className="w-4 h-4" />
                      )}
                      <span>Emitir Factura 001-020 Primero</span>
                    </button>
                  )}

                  {verifyResult.order.sale_id && (
                    <button
                      type="button"
                      disabled={loadingSaleId === verifyResult.order.sale_id}
                      onClick={() => handleOpenFacturaModal(verifyResult.order!.sale_id)}
                      className="px-3.5 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-white font-bold text-xs flex items-center justify-center gap-1.5 cursor-pointer"
                    >
                      {loadingSaleId === verifyResult.order.sale_id ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        <Printer className="w-4 h-4" />
                      )}
                      <span>Ver / Imprimir Factura</span>
                    </button>
                  )}

                  <button
                    type="button"
                    disabled={
                      actionOrderId === verifyResult.order.id ||
                      (verifyResult.order.payment_status === "pagado" && !verifyResult.order.sale_id)
                    }
                    onClick={() => handleConfirmDelivery(verifyResult.order!)}
                    className="flex-1 px-4 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-black text-xs flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-40"
                  >
                    {actionOrderId === verifyResult.order.id ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <PackageCheck className="w-4 h-4" />
                    )}
                    <span>Confirmar Entrega (Bloquear Pase)</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* ══════════════════════════════════════════════════════════════════
          1-B. REGLA COMERCIAL DE DELIVERY WHATSAPP (TOGGLE GRATIS VS CON COSTO)
      ══════════════════════════════════════════════════════════════════ */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-3.5 sm:p-4 shadow-xs space-y-3">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2.5 min-w-0">
            <div
              className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 ${
                deliveryEnabled
                  ? "bg-amber-500/15 text-amber-600 dark:text-amber-400"
                  : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
              }`}
            >
              <Truck className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-xs font-black text-slate-900 dark:text-white">
                  Delivery por WhatsApp
                </span>
                {deliveryEnabled ? (
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-black bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30 whitespace-nowrap">
                    CON COSTO · {formatPYG(deliveryFeePyg)}
                    {deliveryFreeMinPyg > 0 ? ` (Gratis ≥ ${formatPYG(deliveryFreeMinPyg)})` : ""}
                  </span>
                ) : (
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-black bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30">
                    PROMO DELIVERY GRATIS ACTIVA
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 leading-tight mt-0.5">
                Se suma automáticamente antes del QR/PIX y entra como ítem fiscal en la Factura 001-020.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => setDeliveryEditorOpen((v) => !v)}
              className="px-2.5 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700 text-[11px] font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 cursor-pointer"
            >
              {deliveryEditorOpen ? "Ocultar tarifa" : "Tarifa"}
            </button>

            <button
              type="button"
              disabled={savingDeliveryCfg}
              onClick={handleToggleDeliveryCharge}
              title={deliveryEnabled ? "Pasar a Promo Delivery Gratis" : "Activar cobro de Delivery"}
              className={`w-12 h-7 rounded-full transition-colors relative cursor-pointer shrink-0 p-0.5 disabled:opacity-50 ${
                deliveryEnabled ? "bg-amber-500" : "bg-emerald-500"
              }`}
            >
              <span
                className={`block w-6 h-6 rounded-full bg-white shadow-md transform transition-transform ${
                  deliveryEnabled ? "translate-x-5" : "translate-x-0"
                }`}
              />
            </button>
          </div>
        </div>

        {deliveryEditorOpen && (
          <form
            onSubmit={handleSaveDeliveryAmounts}
            className="pt-3 border-t border-slate-100 dark:border-slate-800 grid grid-cols-1 sm:grid-cols-3 gap-2.5 items-end"
          >
            <div>
              <label className="block text-[10px] font-black uppercase text-slate-500 dark:text-slate-400 mb-1">
                Monto a cobrar por Delivery
              </label>
              <CurrencyInput
                currency="PYG"
                prefix="₲"
                value={deliveryFeePyg}
                onChangeValue={(num) => setDeliveryFeePyg(num)}
                placeholder="15.000"
                className="w-full bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl py-2 pr-3 text-xs font-mono font-bold text-slate-900 dark:text-white outline-none focus:border-amber-500"
              />
            </div>

            <div>
              <label className="block text-[10px] font-black uppercase text-slate-500 dark:text-slate-400 mb-1">
                Gratis superando compra de (0 = siempre)
              </label>
              <CurrencyInput
                currency="PYG"
                prefix="₲"
                value={deliveryFreeMinPyg}
                onChangeValue={(num) => setDeliveryFreeMinPyg(num)}
                placeholder="0"
                className="w-full bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl py-2 pr-3 text-xs font-mono font-bold text-slate-900 dark:text-white outline-none focus:border-amber-500"
              />
            </div>

            <button
              type="submit"
              disabled={savingDeliveryCfg}
              className="px-4 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-black text-xs flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-50"
            >
              {savingDeliveryCfg ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <CheckCircle2 className="w-4 h-4" />
              )}
              <span>Guardar Tarifa</span>
            </button>
          </form>
        )}
      </div>

      {/* ══════════════════════════════════════════════════════════════════
          2. FILTROS DE COLA OPERATIVA (POR FACTURAR / LISTOS / ENTREGADOS)
      ══════════════════════════════════════════════════════════════════ */}
      <div className="grid grid-cols-3 gap-2 bg-slate-100 dark:bg-slate-900/90 p-1.5 rounded-2xl border border-slate-200 dark:border-slate-800">
        <button
          type="button"
          onClick={() => setQueueFilter("por_facturar")}
          className={`py-2 px-2 rounded-xl text-xs font-black flex items-center justify-center gap-1.5 transition cursor-pointer ${
            queueFilter === "por_facturar"
              ? "bg-white dark:bg-slate-800 text-amber-600 dark:text-amber-400 shadow-sm"
              : "text-slate-500 dark:text-slate-400"
          }`}
        >
          <span>Por Facturar</span>
          <span
            className={`px-1.5 py-0.5 rounded-full text-[10px] font-black ${
              buckets.porFacturar.length > 0
                ? "bg-rose-500 text-white"
                : "bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300"
            }`}
          >
            {buckets.porFacturar.length}
          </span>
        </button>

        <button
          type="button"
          onClick={() => setQueueFilter("listos_retiro")}
          className={`py-2 px-2 rounded-xl text-xs font-black flex items-center justify-center gap-1.5 transition cursor-pointer ${
            queueFilter === "listos_retiro"
              ? "bg-white dark:bg-slate-800 text-emerald-600 dark:text-emerald-400 shadow-sm"
              : "text-slate-500 dark:text-slate-400"
          }`}
        >
          <span>Listos Retiro</span>
          <span className="px-1.5 py-0.5 rounded-full text-[10px] font-black bg-emerald-500/15 text-emerald-600 dark:text-emerald-300">
            {buckets.listosRetiro.length}
          </span>
        </button>

        <button
          type="button"
          onClick={() => setQueueFilter("entregados")}
          className={`py-2 px-2 rounded-xl text-xs font-black flex items-center justify-center gap-1.5 transition cursor-pointer ${
            queueFilter === "entregados"
              ? "bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-sm"
              : "text-slate-500 dark:text-slate-400"
          }`}
        >
          <span>Entregados</span>
          <span className="px-1.5 py-0.5 rounded-full text-[10px] font-black bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300">
            {buckets.entregados.length}
          </span>
        </button>
      </div>

      {/* ══════════════════════════════════════════════════════════════════
          3. TARJETAS DE PEDIDOS WHATSAPP (PUNTO FISCAL 001-020)
      ══════════════════════════════════════════════════════════════════ */}
      {loading ? (
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-10 text-center">
          <Loader2 className="w-6 h-6 animate-spin text-amber-500 mx-auto mb-2" />
          <p className="text-xs text-slate-500 font-semibold">Sincronizando pedidos de WhatsApp...</p>
        </div>
      ) : visibleOrders.length === 0 ? (
        <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-8 text-center">
          <ShoppingBag className="w-8 h-8 text-slate-300 dark:text-slate-700 mx-auto mb-2" />
          <p className="text-xs font-bold text-slate-600 dark:text-slate-300">
            {queueFilter === "por_facturar"
              ? "No hay pedidos WhatsApp pendientes de armar o facturar."
              : queueFilter === "listos_retiro"
                ? "No hay bolsas pendientes de retiro en Atención al Cliente."
                : "Todavía no hay entregas registradas en esta bandeja."}
          </p>
        </div>
      ) : (
        <div className={isPwa ? "space-y-3" : "grid grid-cols-1 lg:grid-cols-2 gap-4"}>
          {visibleOrders.map((o) => {
            const payBadge = getPaymentBadge(o)
            const mapsUrl = extractMapsUrl(o.direccion_entrega || o.observaciones)
            const isDelivery =
              o.modalidad_entrega === "delivery" ||
              String(o.direccion_entrega || "").toLowerCase().includes("maps.google")
            const phone = getCustomerPhone(o)
            const busy = actionOrderId === o.id

            return (
              <div
                key={o.id}
                className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4 shadow-xs space-y-3 flex flex-col justify-between"
              >
                <div className="space-y-2.5">
                  {/* Cabecera: Nº Pedido, Hora Asunción y Total */}
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-mono font-black text-sm text-slate-900 dark:text-white">
                          {o.numero}
                        </span>
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-black ${payBadge.className}`}
                        >
                          {payBadge.label}
                        </span>
                      </div>
                      <div className="text-[11px] text-slate-500 dark:text-slate-400 flex items-center gap-1.5 mt-0.5">
                        <Clock className="w-3 h-3" />
                        <span>{formatAsuncionDateTime(o.created_at)}</span>
                        {o.estado === "en_preparacion" && (
                          <span className="px-2 py-0.2 rounded-md bg-purple-500/15 text-purple-600 dark:text-purple-300 font-bold text-[10px]">
                            Armando bolsa
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="text-right shrink-0">
                      <div className="font-mono font-black text-base text-slate-900 dark:text-white whitespace-nowrap">
                        {formatPYG(o.total || 0)}
                      </div>
                      <div className="text-[10px] font-bold text-slate-400">
                        {(o.items || []).length} ítem(s)
                      </div>
                    </div>
                  </div>

                  {/* Cliente + Modalidad */}
                  <div className="p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800 space-y-1.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-extrabold text-slate-900 dark:text-white truncate">
                        {getCustomerName(o)}
                      </span>
                      <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400 shrink-0">
                        RUC/CI: {getCustomerDoc(o)}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span
                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-[10.5px] font-extrabold ${
                          isDelivery
                            ? "bg-blue-500/15 text-blue-700 dark:text-blue-300"
                            : "bg-cyan-500/15 text-cyan-700 dark:text-cyan-300"
                        }`}
                      >
                        {isDelivery ? <Truck className="w-3 h-3" /> : <Store className="w-3 h-3" />}
                        {isDelivery
                          ? "DELIVERY A DOMICILIO"
                          : "RETIRO EN ATENCIÓN AL CLIENTE"}
                      </span>

                      <div className="flex items-center gap-2">
                        {mapsUrl && (
                          <a
                            href={mapsUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-[11px] font-extrabold text-blue-600 dark:text-blue-400 hover:underline"
                          >
                            <MapPin className="w-3.5 h-3.5" />
                            Mapa GPS
                          </a>
                        )}
                        {phone && !isPwa && (
                          <a
                            href={`/whatsapp?phone=${phone}`}
                            className="inline-flex items-center gap-1 text-[11px] font-extrabold text-emerald-600 dark:text-emerald-400 hover:underline"
                          >
                            <Phone className="w-3 h-3" />+{phone}
                          </a>
                        )}
                      </div>
                    </div>

                    {/* Si ya tiene Factura 001-020 y PIN */}
                    {(o.factura_numero || o.pickup_pin) && (
                      <div className="pt-1.5 mt-1 border-t border-slate-200/70 dark:border-slate-700/70 flex items-center justify-between gap-2 flex-wrap">
                        {o.factura_numero && (
                          <span className="text-[11px] font-mono font-black text-emerald-700 dark:text-emerald-400">
                            Factura {o.factura_numero}
                          </span>
                        )}
                        {o.pickup_pin && !o.entregado_at && (
                          <span className="text-[11px] font-mono font-bold text-amber-600 dark:text-amber-400">
                            PIN Cliente: {o.pickup_pin}
                          </span>
                        )}
                      </div>
                    )}

                    {/* Si ya fue entregado */}
                    {o.entregado_at && (
                      <div className="pt-1.5 mt-1 border-t border-slate-200/70 dark:border-slate-700/70 text-[11px] text-emerald-700 dark:text-emerald-400 font-bold">
                        Entregado el {formatAsuncionDateTime(o.entregado_at)} por{" "}
                        {o.entregado_por_nombre || "Supervisión"}
                      </div>
                    )}
                  </div>

                  {/* Lista de productos a armar */}
                  <div className="divide-y divide-slate-100 dark:divide-slate-800/80 text-xs px-1">
                    {(o.items || []).map((it, idx) => (
                      <div key={idx} className="py-1.5 flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <span className="font-mono font-black text-amber-600 dark:text-amber-400 mr-1.5">
                            {Number(it.cantidad || 1)}×
                          </span>
                          <span className="font-semibold text-slate-800 dark:text-slate-200">
                            {it.descripcion || it.producto?.nombre || it.product?.nombre || "Producto"}
                          </span>
                        </div>
                        <span className="font-mono font-bold text-slate-700 dark:text-slate-300 whitespace-nowrap shrink-0">
                          {formatPYG(it.total ?? Number(it.cantidad || 1) * Number(it.precio_unitario || 0))}
                        </span>
                      </div>
                    ))}
                    {isDelivery && (
                      <div className="py-1.5 flex items-center justify-between gap-2 text-blue-600 dark:text-blue-400">
                        <span className="font-extrabold">🛵 Servicio de Delivery</span>
                        <span className="font-mono font-black whitespace-nowrap shrink-0">
                          {Number(o.costo_delivery || 0) > 0
                            ? formatPYG(Number(o.costo_delivery))
                            : "GRATIS"}
                        </span>
                      </div>
                    )}
                  </div>
                </div>

                {/* Botonera Operativa */}
                <div className="pt-2 border-t border-slate-100 dark:border-slate-800 flex flex-wrap gap-2">
                  {/* Paso 1 opcional: Marcar En Preparación */}
                  {!o.entregado_at &&
                    !o.sale_id &&
                    o.estado !== "en_preparacion" &&
                    o.estado !== "listo" && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleMarkPreparing(o)}
                        className="px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-700 dark:text-slate-200 text-xs font-bold hover:bg-slate-100 dark:hover:bg-slate-700 transition cursor-pointer disabled:opacity-50"
                      >
                        Armar Bolsa
                      </button>
                    )}

                  {/* Paso 2A: Pedido PAGADO -> Emitir Factura 001-020 + Enviar QR Retiro + PDF Oficial */}
                  {!o.entregado_at && payBadge.isPaid && !o.sale_id && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleInvoiceAndNotify(o)}
                      className="flex-1 px-3.5 py-2.5 rounded-xl bg-gradient-to-r from-emerald-600 to-emerald-500 hover:from-emerald-500 hover:to-emerald-400 text-white font-black text-xs flex items-center justify-center gap-1.5 shadow-sm shadow-emerald-500/20 transition cursor-pointer disabled:opacity-50"
                    >
                      {busy ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        <Receipt className="w-4 h-4" />
                      )}
                      <span>Facturar (001-020) y Avisar Listo</span>
                    </button>
                  )}

                  {/* Paso 2B: Pedido AL RETIRAR -> Avisar bolsa lista para pagar en caja */}
                  {!o.entregado_at && !payBadge.isPaid && !payBadge.isAwaitingDigital && o.estado !== "listo" && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handlePrepareUnpaid(o)}
                      className="flex-1 px-3.5 py-2.5 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-black text-xs flex items-center justify-center gap-1.5 transition cursor-pointer disabled:opacity-50"
                    >
                      {busy ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        <Banknote className="w-4 h-4" />
                      )}
                      <span>Bolsa Lista (Cobrar en Caja)</span>
                    </button>
                  )}

                  {/* Ver / Imprimir Factura A4 en cualquier momento si ya se facturó */}
                  {o.sale_id && (
                    <button
                      type="button"
                      disabled={loadingSaleId === o.sale_id}
                      onClick={() => handleOpenFacturaModal(o.sale_id)}
                      className="px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-200 text-xs font-extrabold flex items-center justify-center gap-1.5 cursor-pointer"
                    >
                      {loadingSaleId === o.sale_id ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <Printer className="w-3.5 h-3.5" />
                      )}
                      <span>Factura A4</span>
                    </button>
                  )}

                  {/* Paso 3: Confirmar entrega si ya está facturado o listo */}
                  {!o.entregado_at && (o.sale_id || o.estado === "listo") && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleConfirmDelivery(o)}
                      className="flex-1 px-3.5 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-slate-950 font-black text-xs flex items-center justify-center gap-1.5 cursor-pointer disabled:opacity-50"
                    >
                      {busy ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        <PackageCheck className="w-4 h-4" />
                      )}
                      <span>Confirmar Entrega</span>
                    </button>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════
          MODAL CANÓNICO ESCÁNER QR CON CÁMARA (REGLA 14)
      ══════════════════════════════════════════════════════════════════ */}
      {cameraModalOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={closeCameraScanner}
        >
          <div
            className="w-full max-w-md max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-slate-950 border border-slate-800 text-white"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="shrink-0 px-4 py-3.5 border-b border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Camera className="w-4 h-4 text-emerald-400" />
                <span className="font-black text-sm">Escanear Pase QR de Retiro</span>
              </div>
              <button
                type="button"
                onClick={closeCameraScanner}
                className="p-1 rounded-lg text-slate-400 hover:text-white cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-4 space-y-3">
              <div className="relative aspect-square w-full bg-black rounded-2xl overflow-hidden border border-slate-800">
                <video
                  ref={scanner.videoRef}
                  className="w-full h-full object-cover"
                  playsInline
                  muted
                />
                <div className="absolute inset-8 border-2 border-emerald-400/80 rounded-2xl pointer-events-none" />
                {scanner.cameraLoading && (
                  <div className="absolute inset-0 bg-black/70 flex flex-col items-center justify-center gap-2">
                    <Loader2 className="w-7 h-7 animate-spin text-emerald-400" />
                    <span className="text-xs font-bold text-slate-300">Iniciando cámara...</span>
                  </div>
                )}
              </div>

              {scanner.cameraError && (
                <div className="p-3 rounded-xl bg-rose-500/15 border border-rose-500/30 text-xs text-rose-300 font-semibold">
                  {scanner.cameraError}
                </div>
              )}

              <p className="text-[11px] text-center text-slate-400">
                Apuntá al código QR de la tarjeta de retiro enviada al WhatsApp del cliente.
              </p>
            </div>

            <div className="shrink-0 px-4 py-3 border-t border-slate-800 bg-slate-900 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {scanner.availableCameras.length > 1 && (
                  <button
                    type="button"
                    onClick={() => scanner.switchCamera()}
                    className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-bold flex items-center gap-1.5 cursor-pointer"
                  >
                    <SwitchCamera className="w-4 h-4" />
                    <span>Girar</span>
                  </button>
                )}
                {scanner.hasTorch && (
                  <button
                    type="button"
                    onClick={() => scanner.toggleTorch()}
                    className={`px-3 py-2 rounded-xl text-xs font-bold flex items-center gap-1.5 cursor-pointer ${
                      scanner.torchActive ? "bg-amber-500 text-slate-950" : "bg-slate-800 text-white"
                    }`}
                  >
                    <Flashlight className="w-4 h-4" />
                    <span>Luz</span>
                  </button>
                )}
              </div>

              <button
                type="button"
                onClick={closeCameraScanner}
                className="px-4 py-2 rounded-xl border border-slate-700 text-xs font-bold text-slate-300 hover:text-white cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════
          VISOR / IMPRESIÓN FACTURA OFICIAL AUTOIMPRESOR A4 (001-020)
      ══════════════════════════════════════════════════════════════════ */}
      {printingSale && (
        <FacturaA4Modal
          sale={printingSale}
          customer={printingSale.customer || null}
          onClose={() => setPrintingSale(null)}
        />
      )}
    </div>
  )
}
