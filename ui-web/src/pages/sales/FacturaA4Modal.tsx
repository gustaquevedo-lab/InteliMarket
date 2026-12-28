import { useEmpresa } from "../../utils/company"
import React, { useState, useEffect, useMemo, useRef } from "react"
import {
  Printer, FileDown, X, ShieldCheck, Loader2, Layers, Receipt
} from "lucide-react"
import html2canvas from "html2canvas"
import jsPDF from "jspdf"
import { type Sale, type Customer, api } from "../../api"
import { formatDateTime } from "../../utils/format"
import { useToast } from "../../context/ToastContext"
import { useFeatures } from "../../context/FeatureContext"
import { useConfirm } from "../../components/ConfirmDialog"
import HojasFactura from "./HojasFactura"
import { imprimirHojas } from "./imprimirHojas"
import { paginarFactura, renglonesPorHoja } from "../../utils/facturaPaginas"

interface FacturaA4ModalProps {
  sale: Sale
  customer?: Customer | null
  onClose: () => void
  timbrado?: string
  timbradoVencimiento?: string
}

export default function FacturaA4Modal({
  sale,
  customer,
  onClose,
  timbrado = "",
  timbradoVencimiento = "",
}: FacturaA4ModalProps) {
  const [items, setItems] = useState<any[]>(sale.items || [])
  const [loadingItems, setLoadingItems] = useState(false)
  const [isGeneratingPdf, setIsGeneratingPdf] = useState(false)
  const printContainerRef = useRef<HTMLDivElement>(null)
  const toast = useToast()

  // Cierre con tecla Escape
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose()
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [onClose])

  // Carga reactiva de los ítems reales de la venta (con nombres y SKUs cruzados desde products)
  useEffect(() => {
    let cancelled = false
    setLoadingItems(true)
    api.sales.getItems(sale.id)
      .then((data) => {
        if (!cancelled && data && data.length > 0) {
          setItems(data)
        } else if (!cancelled && sale.items && sale.items.length > 0) {
          setItems(sale.items)
        }
      })
      .catch((err) => {
        console.warn("No se pudieron cargar los ítems detallados:", err)
        if (!cancelled && sale.items) setItems(sale.items)
      })
      .finally(() => {
        if (!cancelled) setLoadingItems(false)
      })
    return () => {
      cancelled = true
    }
  }, [sale])

  const numTimbrado = useEmpresa().timbrado || timbrado

  const [fetchedCustomer, setFetchedCustomer] = useState<Customer | null>(null)

  useEffect(() => {
    let cancelled = false
    if (!customer && sale?.customer_id) {
      api.customers.get(sale.customer_id)
        .then((c) => {
          if (!cancelled && c) setFetchedCustomer(c)
        })
        .catch(() => {})
    }
    return () => { cancelled = true }
  }, [customer, sale?.customer_id])

  const activeCustomer = customer || fetchedCustomer

  const { verticalSlug } = useFeatures()
  const conQr = verticalSlug === "distribuidora" && !!sale.cdc
  const [hoja, setHoja] = useState<Sale>(sale)
  useEffect(() => {
    let cancelled = false
    setHoja(sale)
    // el listado de ventas no trae el enlace del QR
    if (conQr) api.distribuidora.viajes.facturasParaImprimir({ sale_id: sale.id })
      .then((r) => { if (!cancelled && r.facturas[0]) setHoja({ ...sale, link_qr: (r.facturas[0] as any).link_qr } as Sale) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [sale, conQr])
  const renglones = renglonesPorHoja(conQr, items.length)
  // Una sola factura en las hojas que haga falta, con transporte entre hojas
  const pagesData = useMemo(() => paginarFactura(items, renglones), [items, renglones])

  const confirmar = useConfirm()
  const handlePrint = async (mode: "a4" | "ticket" = "a4") => {
    if (!printContainerRef.current) return
    // 03-11: queda registrado y avisa antes de repetir, como el legacy
    const registra = verticalSlug === "distribuidora"
    try {
      if (registra) {
        const antes = (await api.distribuidora.viajes.facturasParaImprimir({ sale_id: sale.id })).facturas[0]
        if (antes?.impresiones && !(await confirmar({
          title: "Esta factura ya se imprimió", message: `La última vez fue el ${formatDateTime(antes.ultima_impresion!)}. ¿Imprimirla de nuevo?`, confirmText: "Imprimir de nuevo", variant: "warning",
        }))) return
      }
      await imprimirHojas(printContainerRef.current, `Factura ${sale.numero || sale.id}`, mode)
      if (registra) await api.distribuidora.viajes.registrarImpresion([sale.id], 1)
    } catch (e: any) {
      toast.error("No se pudo imprimir", e?.message)
    }
  }

  // Generación directa de PDF 1:1 desde el DOM renderizado (HTML2Canvas + jsPDF)
  // Reemplaza por completo el backend ReportLab, garantizando fidelidad milimétrica al CSS
  const handleDownloadPdf = async () => {
    const container = printContainerRef.current
    if (!container) return

    const pageElements = container.querySelectorAll<HTMLElement>(".factura-a4-page")
    if (!pageElements || pageElements.length === 0) {
      toast.error("Error", "No se encontraron páginas para exportar.")
      return
    }

    setIsGeneratingPdf(true)
    toast.info("Generando PDF", "Generando documento A4 con fidelidad exacta 1:1...")

    try {
      const pdf = new jsPDF({
        orientation: "portrait",
        unit: "mm",
        format: "a4",
        compress: true,
      })

      for (let i = 0; i < pageElements.length; i++) {
        const el = pageElements[i]
        const canvas = await html2canvas(el, {
          scale: 2.5, // 250 DPI de alta definición para texto nítido
          useCORS: true,
          allowTaint: true,
          backgroundColor: "#ffffff",
          logging: false,
          windowWidth: 1024,
        })

        const imgData = canvas.toDataURL("image/jpeg", 0.98)
        if (i > 0) {
          pdf.addPage("a4", "portrait")
        }
        // Tamaño A4 exacto: 210mm x 297mm
        pdf.addImage(imgData, "JPEG", 0, 0, 210, 297, undefined, "FAST")
      }

      const fileName = `Factura_${sale.numero || sale.id.slice(0, 8)}.pdf`
      pdf.save(fileName)
      toast.success("Descarga Exitosa", `Factura A4 (${pageElements.length} hoja${pageElements.length > 1 ? "s" : ""}) descargada con fidelidad 1:1.`)
    } catch (err: any) {
      console.error("Error exportando PDF:", err)
      toast.error("Error al generar PDF", err?.message || "Ocurrió un inconveniente.")
    } finally {
      setIsGeneratingPdf(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-[100] bg-slate-950/80 backdrop-blur-md flex items-center justify-center p-3 sm:p-6 overflow-y-auto"
      style={{ paddingTop: "4.75rem", paddingBottom: "2rem" }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <style>{`
        @media print {
          @page {
            size: A4 portrait;
            margin: 0;
          }
          * {
            -webkit-print-color-adjust: exact !important;
            print-color-adjust: exact !important;
            color-adjust: exact !important;
          }
          body {
            background: #fff !important;
            margin: 0 !important;
            padding: 0 !important;
          }
          .no-print {
            display: none !important;
          }
          .factura-a4-page {
            page-break-after: always !important;
            break-after: page !important;
            page-break-inside: avoid !important;
            break-inside: avoid !important;
            width: 210mm !important;
            height: 297mm !important;
            max-height: 297mm !important;
            box-shadow: none !important;
            border: none !important;
            margin: 0 auto !important;
            padding: 6mm 8mm 6mm 8mm !important;
          }
          .factura-a4-page:last-child {
            page-break-after: auto !important;
            break-after: auto !important;
          }
        }

        /* ── Tipografía Nítida y de Alta Fidelidad para Factura A4 (sin alterar espacio) ── */
        .factura-a4-page {
          font-family: 'Plus Jakarta Sans', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
          font-feature-settings: 'tnum' on, 'lnum' on;
          -webkit-font-smoothing: antialiased;
          -moz-osx-font-smoothing: grayscale;
          text-rendering: optimizeLegibility;
        }
        .factura-a4-page .font-mono {
          font-family: 'JetBrains Mono', 'IBM Plex Mono', ui-monospace, monospace !important;
          font-variant-numeric: tabular-nums !important;
        }
      `}</style>

      {/* Tarjeta Envolvente del Modal */}
      <div
        className="bg-slate-100 dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl md:rounded-3xl shadow-2xl w-full max-w-5xl my-auto flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150"
        style={{ maxHeight: "calc(100vh - 6.5rem)" }}
      >
        {/* Barra Superior de Herramientas (no-print) */}
        <div className="no-print bg-white dark:bg-slate-950 border-b border-slate-200 dark:border-slate-800 px-4 py-3 sm:px-6 flex items-center justify-between gap-3 flex-shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-blue-600 text-white flex items-center justify-center shadow-md shadow-blue-500/20">
              <ShieldCheck className="w-4 h-4" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-black text-slate-900 dark:text-white leading-none">
                  Factura Legal A4 (SET / DNIT)
                </h3>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-emerald-100 dark:bg-emerald-950/70 text-emerald-700 dark:text-emerald-300 font-mono">
                  Timbrado #{numTimbrado}
                </span>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-blue-100 dark:bg-blue-950/70 text-blue-700 dark:text-blue-300 font-mono flex items-center gap-1">
                  <Layers className="w-3 h-3" /> {pagesData.length} Hoja{pagesData.length > 1 ? "s" : ""}
                </span>
              </div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                {items.length} ítems · {renglones} renglones por hoja · Foliado oficial
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => handlePrint("a4")}
              className="bg-blue-600 hover:bg-blue-700 text-white px-3.5 py-2 rounded-xl text-xs font-bold flex items-center gap-1.5 transition shadow-sm shadow-blue-500/20"
              title="Imprimir documento oficial en hoja A4"
            >
              <Printer className="w-3.5 h-3.5" />
              <span>Imprimir A4 ({pagesData.length} hoja{pagesData.length > 1 ? "s" : ""})</span>
            </button>

            <button
              onClick={handleDownloadPdf}
              disabled={isGeneratingPdf}
              className="bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 px-3 py-2 rounded-xl text-xs font-bold flex items-center gap-1.5 transition disabled:opacity-50"
              title="Descargar PDF 1:1 idéntico al render CSS"
            >
              {isGeneratingPdf ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <FileDown className="w-3.5 h-3.5" />
              )}
              <span>{isGeneratingPdf ? "Generando..." : "Descargar PDF (1:1)"}</span>
            </button>

            <button
              onClick={() => handlePrint("ticket")}
              className="hidden md:flex bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 px-2.5 py-2 rounded-xl text-xs font-medium items-center gap-1 transition"
              title="Opción secundaria para ticketera térmica 80mm"
            >
              <Receipt className="w-3.5 h-3.5" />
              <span className="text-[11px]">80mm</span>
            </button>

            <button
              onClick={onClose}
              className="p-2 text-slate-400 hover:text-slate-700 dark:hover:text-white rounded-xl hover:bg-slate-100 dark:hover:bg-slate-800 transition"
              title="Cerrar visor"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Contenedor del Visor / Hojas A4 */}
        <div className="flex-1 overflow-y-auto p-3 sm:p-6 bg-slate-200/70 dark:bg-slate-900/90 flex flex-col items-center gap-6">
          <div ref={printContainerRef} id="facturas-print-container" className="w-full flex flex-col items-center gap-6">
            <HojasFactura sale={hoja} items={items} customer={activeCustomer} cargando={loadingItems} timbrado={timbrado} timbradoVencimiento={timbradoVencimiento} />
          </div>
        </div>

        {/* Pie de modal para pantalla (no-print) */}
        <div className="no-print bg-white dark:bg-slate-950 border-t border-slate-200 dark:border-slate-800 p-3 sm:px-6 flex items-center justify-between gap-2 flex-shrink-0">
          <div className="flex items-center gap-2">
            <span className="text-[11px] text-slate-500 font-mono">
              Comprobante Nº {sale.numero || sale.id.slice(0, 8)}
            </span>
            <span className="text-[10px] bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 px-2 py-0.5 rounded font-mono">
              {items.length} ítems · {pagesData.length} hoja{pagesData.length > 1 ? "s" : ""}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={onClose}
              className="px-4 py-2 rounded-xl text-xs font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
            >
              Cerrar
            </button>
            <button
              onClick={() => handlePrint("a4")}
              className="bg-blue-600 hover:bg-blue-700 text-white px-4 py-2 rounded-xl text-xs font-bold flex items-center gap-1.5 transition shadow-sm shadow-blue-500/20"
            >
              <Printer className="w-4 h-4" />
              <span>Imprimir Factura A4 ({pagesData.length} hoja{pagesData.length > 1 ? "s" : ""})</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
