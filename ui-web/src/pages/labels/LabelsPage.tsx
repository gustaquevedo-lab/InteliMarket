import { getEmpresa } from "../../utils/company"
import { copyToClipboard } from "../../utils/clipboard"
import React, { useState, useEffect, useMemo, useRef, useCallback } from "react"
import {
  Tags,
  Search,
  Loader2,
  Printer,
  Truck,
  FileText,
  Layers,
  Trash2,
  Plus,
  Minus,
  Settings,
  Sparkles,
  Sliders,
  Eye,
  RefreshCw,
  Copy,
  Zap,
  CheckCircle2,
  AlertCircle,
  Maximize2,
  Columns,
  Grid,
  TrendingUp,
  X,
  ChevronRight,
  Barcode,
  ShoppingBag,
  Clock,
  LayoutGrid,
  Check,
  Tag,
  ArrowUpDown,
  Edit3,
  Wrench,
  Save,
  RefreshCcw,
  Usb,
  Wifi,
  ShieldCheck,
} from "lucide-react"
import { api, type Product, type Supplier, type Category } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"
import { renderGondola, DISENO_GONDOLA_DEFAULT, FUENTES_ETIQUETA, type DisenoGondola } from "../../utils/labelCanvas"
import { precioEstandar } from "../../utils/precios"
import { gs } from "../../utils/money"
import { useFeatures } from "../../context/FeatureContext"
// Estático: ver el comentario en GondolaPage -- el import dinámico rompía la
// impresión en pestañas abiertas desde antes de un despliegue.
import { printRawViaQz, listarImpresoras } from "../../utils/qzTray"

// ── GENERADOR CODE128 VECTORIAL NATIVO (100% OFFLINE & ZERO-DEPENDENCY) ─────
const CODE128_PATTERNS = [
  "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",
  "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",
  "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",
  "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
  "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",
  "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",
  "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",
  "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
  "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",
  "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",
  "114131", "311141", "411131", "211412", "211214", "211232", "2331112"
]

function renderCode128Svg(code: string): string {
  if (!code) return ""
  let checksum = 104
  const patterns: string[] = [CODE128_PATTERNS[104]]
  for (let i = 0; i < code.length; i++) {
    const charCode = code.charCodeAt(i) - 32
    if (charCode >= 0 && charCode <= 95) {
      patterns.push(CODE128_PATTERNS[charCode])
      checksum += charCode * (i + 1)
    }
  }
  patterns.push(CODE128_PATTERNS[checksum % 103])
  patterns.push(CODE128_PATTERNS[106]) // STOP
  
  const fullSequence = patterns.join("")
  let x = 0
  const bars: string[] = []
  for (let i = 0; i < fullSequence.length; i++) {
    const width = parseInt(fullSequence[i], 10) || 1
    if (i % 2 === 0) {
      bars.push(`<rect x="${x}" y="0" width="${width}" height="24" fill="#000" />`)
    }
    x += width
  }
  return `<svg viewBox="0 0 ${x} 24" preserveAspectRatio="none" style="width: 100%; height: 16px; display: block;">${bars.join("")}</svg>`
}

type Origen = "productos" | "proveedor" | "recepcion" | "categoria" | "precios" | "factura"
type TipoImpresora = "pantum_rollo" | "zebra_zpl"
type JerarquiaPrecio = "minorista_gigante" | "mayorista_gigante" | "doble_destacado"

interface PriceScaleTier {
  min_qty: number
  precio_unitario: number
}

interface ResolvedItem {
  product_id: string
  nombre: string
  sku?: string
  codigo_barra?: string
  precio_venta: number
  costo_unitario?: number
  proveedor_nombre?: string
  fecha?: string
  cantidad: number
  categoria_nombre?: string
  escalas?: PriceScaleTier[]
}

const DEFAULT_CAMPOS = {
  mostrar_nombre: true,
  mostrar_precio: true,
  // La etiqueta de producto (33x22mm) no tiene lugar para el precio de escala
  // y el generador TSPL no lo imprime: mostrarlo en la previa seria prometer
  // algo que no sale. El precio de escala vive en la etiqueta de gondola.
  mostrar_escalas: false,
  jerarquia_precio: "minorista_gigante" as JerarquiaPrecio,
  mostrar_costo: false,
  mostrar_barcode: true,
  mostrar_sku: false,
  mostrar_proveedor: false,
  mostrar_fecha: false,
  mostrar_encabezado: true,
  texto_encabezado: "",
  fuente_tamano_nombre: 8,
  fuente_tamano_precio: 14,
  fuente_tamano_escala: 8,
}

const MM_TO_PX = 3.7795
const fechaCorta = (f?: string) => (f ? f.slice(0, 10).split("-").reverse().join("/") : "")
const hoyMenos = (dias: number) => new Date(Date.now() - dias * 86400000).toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })

// ── RENDERIZADOR ÚNICO DE LA ETIQUETA (HTML autocontenido) ──────────────────
// Fuente de verdad única para TODO: el simulador en pantalla, la ventana de
// impresión y el envío a QZ Tray. Así el diseño y lo impreso son siempre
// exactamente lo mismo -- ver LabelPreviewCell (usa esto para el preview) y
// handlePrintPantum (usa esto para imprimir).
function renderLabelCellHtml(item: ResolvedItem, campos: typeof DEFAULT_CAMPOS, anchoMm: number, altoMm: number): string {
  const anchoPx = anchoMm * MM_TO_PX
  const altoPx = altoMm * MM_TO_PX
  const escalaMayorista = item.escalas && item.escalas.length > 0 ? item.escalas[0] : null
  const escalaFardo = item.escalas && item.escalas.length > 1 ? item.escalas[1] : null
  const esc = (s: string) => (s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")

  let priceBlock = ""
  if (campos.mostrar_precio) {
    if (campos.jerarquia_precio === "minorista_gigante" || !escalaMayorista) {
      priceBlock = `
        <div style="width:100%;background:#0f172a;color:#fff;border-radius:2px;padding:1px 0;text-align:center;display:flex;align-items:center;justify-content:center;gap:2px;">
          <span style="font-size:5.5px;font-weight:700;">Gs.</span>
          <span style="font-weight:900;font-size:${campos.fuente_tamano_precio}px;letter-spacing:-0.2px;">${esc(formatPYG(item.precio_venta).replace("₲", "").trim())}</span>
          <span style="font-size:5px;font-weight:600;color:#cbd5e1;">/un</span>
        </div>
        ${campos.mostrar_escalas && escalaMayorista ? `
        <div style="width:100%;background:#fef3c7;border:1px solid #d97706;color:#451a03;border-radius:2px;padding:0.5px 2px;display:flex;align-items:center;justify-content:space-between;font-weight:900;font-size:${campos.fuente_tamano_escala}px;">
          <span style="font-weight:700;text-transform:uppercase;font-size:5px;">Llevando ${escalaMayorista.min_qty}+:</span>
          <span>${esc(formatPYG(escalaMayorista.precio_unitario))} c/u</span>
        </div>` : ""}
      `
    } else if (campos.jerarquia_precio === "mayorista_gigante") {
      const may = escalaMayorista.precio_unitario
      priceBlock = `
        <div style="display:flex;align-items:center;justify-content:space-between;padding:0 2px;color:#1e293b;font-size:5.5px;font-weight:700;">
          <span>Minorista (1 un):</span>
          <span style="font-weight:900;">${esc(formatPYG(item.precio_venta))}</span>
        </div>
        <div style="width:100%;background:#f59e0b;color:#0f172a;border:1px solid #b45309;border-radius:2px;padding:1px 0;text-align:center;display:flex;align-items:center;justify-content:center;gap:2px;">
          <span style="font-weight:900;text-transform:uppercase;font-size:5px;">MAYORISTA (${escalaMayorista.min_qty}+):</span>
          <span style="font-weight:900;font-size:${campos.fuente_tamano_precio}px;letter-spacing:-0.2px;">${esc(formatPYG(may).replace("₲", "").trim())}</span>
        </div>
      `
    } else {
      const may = escalaMayorista.precio_unitario
      priceBlock = `
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:1px;width:100%;">
          <div style="background:#0f172a;color:#fff;border-radius:2px;padding:0.5px;text-align:center;">
            <div style="font-size:4.5px;font-weight:700;text-transform:uppercase;color:#cbd5e1;">1 Unidad</div>
            <div style="font-weight:900;font-size:${campos.fuente_tamano_precio * 0.75}px;">${esc(formatPYG(item.precio_venta).replace("₲", "").trim())}</div>
          </div>
          <div style="background:#f59e0b;color:#0f172a;border:1px solid #b45309;border-radius:2px;padding:0.5px;text-align:center;">
            <div style="font-size:4.5px;font-weight:900;text-transform:uppercase;">${escalaMayorista.min_qty}+ Unidades</div>
            <div style="font-weight:900;font-size:${campos.fuente_tamano_precio * 0.75}px;">${esc(formatPYG(may).replace("₲", "").trim())}</div>
          </div>
        </div>
      `
    }
    if (campos.mostrar_escalas && escalaFardo) {
      priceBlock += `<div style="font-size:4.5px;text-align:center;font-weight:700;color:#475569;">Pack ${escalaFardo.min_qty}+: ${esc(formatPYG(escalaFardo.precio_unitario))} c/u</div>`
    }
  }

  return `
    <div style="box-sizing:border-box;width:${anchoPx}px;height:${altoPx}px;padding:2.5px 3px;background:#fff;color:#0f172a;display:flex;flex-direction:column;justify-content:space-between;align-items:center;overflow:hidden;font-family:'Helvetica Neue',Arial,sans-serif;">
      ${campos.mostrar_encabezado ? `<div style="width:100%;text-align:center;letter-spacing:0.5px;border-bottom:1px solid #000;padding-bottom:0.5px;text-transform:uppercase;font-size:5.5px;font-weight:900;">${esc(campos.texto_encabezado || getEmpresa().nombre)}</div>` : ""}
      ${campos.mostrar_nombre ? `<div style="width:100%;text-align:center;line-height:1.05;font-weight:800;text-transform:uppercase;padding:0 1px;margin-top:1px;font-size:${campos.fuente_tamano_nombre}px;max-height:${campos.fuente_tamano_nombre * 2.2}px;overflow:hidden;">${esc(item.nombre)}</div>` : ""}
      <div style="display:flex;align-items:center;justify-content:space-between;width:100%;padding:0 2px;color:#334155;font-size:5px;font-weight:600;">
        ${campos.mostrar_sku && item.sku ? `<span>SKU: ${esc(item.sku)}</span>` : ""}
        ${campos.mostrar_proveedor && item.proveedor_nombre ? `<span style="max-width:70px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(item.proveedor_nombre)}</span>` : ""}
        ${campos.mostrar_fecha ? `<span>${esc(item.fecha || new Date().toISOString().slice(0, 10))}</span>` : ""}
      </div>
      ${campos.mostrar_barcode && item.codigo_barra ? `
        <div style="width:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;margin:1px 0;overflow:hidden;">
          <div style="width:100%;display:flex;justify-content:center;padding:0 2px;">${renderCode128Svg(item.codigo_barra)}</div>
          <div style="font-family:monospace;text-align:center;letter-spacing:1px;font-size:5.5px;font-weight:700;">${esc(item.codigo_barra)}</div>
        </div>
      ` : ""}
      ${campos.mostrar_precio ? `<div style="width:100%;margin-top:auto;display:flex;flex-direction:column;gap:1px;">${priceBlock}</div>` : ""}
      ${campos.mostrar_costo && item.costo_unitario != null ? `<div style="font-family:monospace;color:#64748b;text-align:right;width:100%;padding-right:1px;font-size:5px;">Costo: ${esc(formatPYG(item.costo_unitario))}</div>` : ""}
    </div>
  `
}

// ── CELDA DE PREVIEW REALISTA DE ALTA FIDELIDAD ─────────────────────────────
function LabelPreviewCell({
  item,
  campos,
  anchoMm,
  altoMm,
  scale = 3.5,
  showRuler = false,
}: {
  item: ResolvedItem
  campos: typeof DEFAULT_CAMPOS
  anchoMm: number
  altoMm: number
  scale?: number
  showRuler?: boolean
}) {
  const anchoPx = anchoMm * MM_TO_PX
  const altoPx = altoMm * MM_TO_PX

  return (
    <div className="relative flex flex-col items-center">
      {/* Cotas / Regla Milimétrica Superior */}
      {showRuler && (
        <div
          className="flex items-center justify-between text-[9px] font-mono text-slate-500 dark:text-slate-400 mb-1 px-1 border-b border-dashed border-slate-300 dark:border-slate-700"
          style={{ width: anchoPx * scale }}
        >
          <span>0mm</span>
          <span className="font-bold text-amber-600 dark:text-amber-400">{anchoMm} mm</span>
        </div>
      )}

      <div
        className="shrink-0 relative rounded-lg shadow-xl overflow-hidden border border-slate-300 dark:border-slate-700 bg-white"
        style={{
          width: anchoPx * scale,
          height: altoPx * scale,
        }}
      >
        <div
          className="select-none"
          style={{
            transform: `scale(${scale})`,
            transformOrigin: "top left",
          }}
          dangerouslySetInnerHTML={{ __html: renderLabelCellHtml(item, campos, anchoMm, altoMm) }}
        />
      </div>

      {/* Cota Lateral */}
      {showRuler && (
        <div className="text-[9px] font-mono text-slate-500 dark:text-slate-400 mt-1">
          Alto: <span className="font-bold text-amber-600 dark:text-amber-400">{altoMm} mm</span>
        </div>
      )}
    </div>
  )
}

const SAMPLE_ITEM: ResolvedItem = {
  product_id: "sample",
  nombre: "YERBA MATE KURUPÍ MENTA Y LIMÓN 500G",
  sku: "010482",
  codigo_barra: "7840058001887",
  precio_venta: 15000,
  costo_unitario: 9800,
  proveedor_nombre: "PROVEEDOR S.A.",
  fecha: "2026-09-02",
  cantidad: 1,
  categoria_nombre: "Almacén",
  escalas: [
    { min_qty: 3, precio_unitario: 13500 },
    { min_qty: 12, precio_unitario: 12000 },
  ],
}

export default function LabelsPage() {
  const toast = useToast()

  const distribuidora = useFeatures().verticalSlug === "distribuidora"
  const [origen, setOrigen] = useState<Origen>("productos")
  const [buscaFactura, setBuscaFactura] = useState("")
  const [facturas, setFacturas] = useState<any[]>([])
  useEffect(() => {
    if (origen !== "factura") return
    let vigente = true
    const t = setTimeout(() => {
      api.purchases.listPOs(buscaFactura.trim() ? { search: buscaFactura.trim() } : { dias: 15 })
        .then((r) => { if (vigente) setFacturas([...r].sort((a, b) => String(b.fecha).localeCompare(String(a.fecha))).slice(0, 40)) })
        .catch(() => { if (vigente) setFacturas([]) })
    }, 300)
    return () => { vigente = false; clearTimeout(t) }
  }, [origen, buscaFactura])
  const [tipoImpresora, setTipoImpresora] = useState<TipoImpresora>("pantum_rollo")
  const [campos, setCampos] = useState(DEFAULT_CAMPOS)
  const [previewScale, setPreviewScale] = useState<number>(3.5)

  // Productos sueltos
  const [productSearch, setProductSearch] = useState("")
  const [productResults, setProductResults] = useState<Product[]>([])
  const [searchingProducts, setSearchingProducts] = useState(false)

  // Proveedores, Recepciones, Categorías
  const [suppliers, setSuppliers] = useState<Supplier[]>([])
  const [receipts, setReceipts] = useState<any[]>([])
  const [categories, setCategories] = useState<Category[]>([])
  const [selectedSupplierId, setSelectedSupplierId] = useState("")
  const [selectedReceiptId, setSelectedReceiptId] = useState("")
  const [selectedCategoryId, setSelectedCategoryId] = useState("")

  // Pestaña Principal: Impresión vs Calibración & Hardware
  const [mainTab, setMainTab] = useState<"impresion" | "calibracion">("impresion")

  const [pantumConfig, setPantumConfig] = useState({
    nombre: "Pantum PT-D160",
    qz_printer_name: "Pantum PT-D160",
    ancho_mm: 33,
    alto_mm: 22,
    columnas: 3,
    gap_horizontal_mm: 2,
    gap_vertical_mm: 3,
    margen_izquierdo_mm: 0,
  })

  const [zebraConfig, setZebraConfig] = useState({
    nombre: "Zebra ZD-220",
    conexion: "qz_tray" as "qz_tray" | "red_tcp",
    qz_printer_name: "ZDesigner ZD220-203dpi ZPL",
    host: "192.168.0.50",
    puerto_tcp: 9100,
    ancho_mm: 105,
    alto_mm: 30,
    columnas: 1,
    offset_vertical_mm: 0,
  })

  const [loadingPrinters, setLoadingPrinters] = useState(false)
  const [savingPantum, setSavingPantum] = useState(false)
  const [savingZebra, setSavingZebra] = useState(false)

  const loadLabelPrinters = useCallback(async () => {
    setLoadingPrinters(true)
    try {
      const [pantum, zebra] = await Promise.all([
        api.labelPrinting.getPrinterConfig("pantum_rollo").catch(() => null),
        api.labelPrinting.getPrinterConfig("zebra_zpl").catch(() => null),
      ])
      if (pantum) {
        setPantumConfig({
          nombre: pantum.nombre || "Pantum PT-D160",
          qz_printer_name: pantum.qz_printer_name || "",
          ancho_mm: Number(pantum.ancho_mm) || 33,
          alto_mm: Number(pantum.alto_mm) || 22,
          columnas: Number(pantum.columnas) || 3,
          gap_horizontal_mm: Number(pantum.gap_horizontal_mm) || 0,
          gap_vertical_mm: Number(pantum.gap_vertical_mm) || 0,
          margen_izquierdo_mm: Number(pantum.margen_izquierdo_mm) || 0,
        })
      }
      if (zebra) {
        setZebraConfig({
          nombre: zebra.nombre || "Zebra ZD-220",
          conexion: zebra.conexion || "qz_tray",
          qz_printer_name: zebra.qz_printer_name || "",
          host: zebra.host || "",
          puerto_tcp: Number(zebra.puerto_tcp) || 9100,
          ancho_mm: Number(zebra.ancho_mm) || 105,
          alto_mm: Number(zebra.alto_mm) || 30,
          columnas: Number(zebra.columnas) || 1,
          offset_vertical_mm: Number(zebra.offset_vertical_mm) || 0,
        })
      }
    } finally {
      setLoadingPrinters(false)
    }
  }, [])

  useEffect(() => {
    if (mainTab === "calibracion") {
      loadLabelPrinters()
    }
  }, [mainTab, loadLabelPrinters])

  async function handleSavePantum() {
    setSavingPantum(true)
    try {
      await api.labelPrinting.updatePrinterConfig("pantum_rollo", pantumConfig)
      toast.success("Configuración Guardada", "Parámetros de la Pantum PT-D160 actualizados.")
      if (tipoImpresora === "pantum_rollo") {
        api.labelPrinting.getPrinterConfig("pantum_rollo").then(setPrinterConfig).catch(() => {})
      }
    } catch {
      toast.error("Error", "No se pudo guardar la configuración de la Pantum.")
    } finally {
      setSavingPantum(false)
    }
  }

  async function handleSaveZebra() {
    setSavingZebra(true)
    try {
      await api.labelPrinting.updatePrinterConfig("zebra_zpl", zebraConfig)
      toast.success("Configuración Guardada", "Parámetros de la Zebra ZD-220 actualizados.")
      if (tipoImpresora === "zebra_zpl") {
        api.labelPrinting.getPrinterConfig("zebra_zpl").then(setPrinterConfig).catch(() => {})
      }
    } catch {
      toast.error("Error", "No se pudo guardar la configuración de la Zebra.")
    } finally {
      setSavingZebra(false)
    }
  }

  const [items, setItems] = useState<ResolvedItem[]>([])
  const [loadingResolve, setLoadingResolve] = useState(false)
  const [printerConfig, setPrinterConfig] = useState<any>(null)
  const [printing, setPrinting] = useState(false)

  // Modal para edición manual de escalas de precio por producto
  const [editingScalesItem, setEditingScalesItem] = useState<ResolvedItem | null>(null)

  useEffect(() => {
    api.purchases.listSuppliers().then(setSuppliers).catch(() => {})
    api.purchases.listReceipts().then((r) => setReceipts(r.slice(0, 40))).catch(() => {})
    api.categories.list().then(setCategories).catch(() => {})
  }, [])

  useEffect(() => {
    api.labelPrinting.getPrinterConfig(tipoImpresora).then(setPrinterConfig).catch(() => setPrinterConfig(null))
  }, [tipoImpresora])

  // Precarga desde Compras (recepción) via query param ?receipt_id=...
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const receiptId = params.get("receipt_id")
    if (receiptId) {
      setOrigen("recepcion")
      setSelectedReceiptId(receiptId)
    }
  }, [])

  const runResolve = useCallback(
    async (filtro: Record<string, any>) => {
      setLoadingResolve(true)
      try {
        const resolved = await api.labelPrinting.resolve(filtro)
        setItems(resolved as ResolvedItem[])
        if (!resolved.length) {
          toast.warning("Sin resultados", "No se encontraron productos para los filtros seleccionados.")
        } else {
          toast.success("Cola Cargada", `Se agregaron ${resolved.length} productos con sus escalas de precio.`)
        }
      } catch (e: any) {
        toast.error("Error", "No se pudo resolver la lista de etiquetas.")
      } finally {
        setLoadingResolve(false)
      }
    },
    [toast]
  )

  useEffect(() => {
    if (origen === "recepcion" && selectedReceiptId) runResolve({ receipt_id: selectedReceiptId })
  }, [origen, selectedReceiptId, runResolve])

  useEffect(() => {
    if (origen === "proveedor" && selectedSupplierId) runResolve({ proveedor_id: selectedSupplierId, cantidad_default: 1 })
  }, [origen, selectedSupplierId, runResolve])

  useEffect(() => {
    if (origen === "categoria" && selectedCategoryId) runResolve({ categoria_id: selectedCategoryId, cantidad_default: 1 })
  }, [origen, selectedCategoryId, runResolve])

  const searchProducts = useCallback(async (q: string) => {
    setProductSearch(q)
    if (q.trim().length < 2) {
      setProductResults([])
      return
    }
    setSearchingProducts(true)
    try {
      const results = await api.products.list({ search: q, limit: 15 })
      setProductResults(results)
    } finally {
      setSearchingProducts(false)
    }
  }, [])

  const addProduct = (p: Product, qty: number = 1) => {
    // Precio de lista, no el de la promo vigente: la etiqueta sigue en la
    // gondola mucho despues de que la oferta termino.
    const precio = precioEstandar(p)
    const tramo = p.precio_mayorista && p.precio_mayorista_min_qty ? [{ min_qty: p.precio_mayorista_min_qty, precio_unitario: Number(p.precio_mayorista) }] : []

    setItems((prev) => {
      const existing = prev.find((i) => i.product_id === p.id)
      if (existing) {
        return prev.map((i) => (i.product_id === p.id ? { ...i, cantidad: i.cantidad + qty } : i))
      }
      return [
        ...prev,
        {
          product_id: p.id,
          nombre: p.nombre,
          sku: p.sku,
          codigo_barra: p.codigo_barra,
          precio_venta: precio,
          costo_unitario: Number((p as any).costo_promedio) || undefined,
          cantidad: qty,
          categoria_nombre: (p as any).categoria?.nombre || "General",
          escalas: tramo,
        },
      ]
    })
    setProductSearch("")
    setProductResults([])
  }

  const updateCantidad = (productId: string, cantidad: number) => {
    setItems((prev) =>
      prev.map((i) => (i.product_id === productId ? { ...i, cantidad: Math.max(1, cantidad) } : i))
    )
  }

  const setFixedQuantityToAll = (qty: number) => {
    setItems((prev) => prev.map((i) => ({ ...i, cantidad: qty })))
  }

  const removeItem = (productId: string) => {
    setItems((prev) => prev.filter((i) => i.product_id !== productId))
  }

  const clearQueue = () => {
    setItems([])
    toast.info("Cola vaciada", "Se eliminaron todos los productos de la lista.")
  }

  const saveEditedScales = (productId: string, newScales: PriceScaleTier[]) => {
    setItems((prev) =>
      prev.map((i) => (i.product_id === productId ? { ...i, escalas: newScales } : i))
    )
    setEditingScalesItem(null)
    toast.success("Escalas actualizadas", "Se aplicaron los nuevos precios por cantidad para este producto.")
  }

  // Calibracion accesible desde aca y no solo enterrada en Integraciones:
  // quien imprime etiquetas es quien necesita recalibrar si cambia el rollo.
  // Diagnostico de QZ: dice que impresoras ve realmente en ESTA PC y si el
  // nombre configurado coincide. Sin esto hay que adivinar por que un trabajo
  // "se envia" pero no sale nada.
  const [diagnostico, setDiagnostico] = useState<string | null>(null)
  const handleDiagnostico = async () => {
    setDiagnostico("Consultando QZ Tray...")
    try {
      const impresoras = await listarImpresoras()
      const buscada = printerConfig?.qz_printer_name || "(sin configurar)"
      const coincide = impresoras.some((i) => i?.toLowerCase() === String(buscada).toLowerCase())
      setDiagnostico(
        `Configurada: "${buscada}" -> ${coincide ? "ENCONTRADA" : "NO ESTA EN ESTA PC"}\n\n` +
        `Impresoras que ve QZ Tray acá:\n${impresoras.map((i) => `  • ${i}`).join("\n") || "  (ninguna)"}`
      )
    } catch (e: any) {
      setDiagnostico(
        "No se pudo hablar con QZ Tray.\n\n" +
        (e?.message || String(e)) +
        "\n\nVerificá que esté instalado y abierto en esta PC (ícono junto al reloj)."
      )
    }
  }

  // ── DISEÑADOR DE GÓNDOLA (Zebra) ────────────────────────────────────────
  // La vista previa se dibuja con el MISMO canvas que después se imprime, así
  // que lo que se ve es literalmente lo que sale. Al aprobar, ese diseño queda
  // congelado y es el único que imprime la estación del gondolero.
  const [disenoGondola, setDisenoGondola] = useState<DisenoGondola>(DISENO_GONDOLA_DEFAULT)
  const [aprobando, setAprobando] = useState(false)
  const canvasPreviewRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    if (tipoImpresora !== "zebra_zpl") return
    api.labelPrinting.getTemplateAprobada("zebra_zpl")
      .then((t) => { if (t?.campos) setDisenoGondola({ ...DISENO_GONDOLA_DEFAULT, ...(t.campos as any) }) })
      .catch(() => {})
  }, [tipoImpresora])

  useEffect(() => {
    if (tipoImpresora !== "zebra_zpl" || !canvasPreviewRef.current) return
    const dx = Number(printerConfig?.dpmm_x) || 8
    const dy = Number(printerConfig?.dpmm_y) || 8
    const w = Math.min(Math.round((Number(printerConfig?.ancho_mm) || 105) * dx), 832)
    const h = Math.round((Number(printerConfig?.alto_mm) || 30) * dy)
    renderGondola(canvasPreviewRef.current, (items[0] as any) || SAMPLE_ITEM, disenoGondola, w, h)
  }, [tipoImpresora, disenoGondola, items, printerConfig])

  // Enlace de un solo uso para dejar configurada la estación del gondolero.
  const [enlaceEstacion, setEnlaceEstacion] = useState<string | null>(null)
  const [usuarioEstacion, setUsuarioEstacion] = useState<string | null>(null)
  const generarEnlaceEstacion = async () => {
    try {
      const { token, ruta, usuario } = await api.labelPrinting.tokenEstacion() as any
      setEnlaceEstacion(`${window.location.origin}${ruta}?token=${token}`)
      setUsuarioEstacion(usuario || null)
    } catch (e: any) {
      toast.error("No se pudo generar el enlace", e?.message || "Error desconocido")
    }
  }

  const aprobarDiseno = async () => {
    setAprobando(true)
    try {
      const tpl = await api.labelPrinting.createTemplate({
        tipo_impresora: "zebra_zpl",
        nombre: `Góndola ${new Date().toLocaleDateString("es-PY")} ${new Date().toLocaleTimeString("es-PY", { hour: "2-digit", minute: "2-digit" })}`,
        es_default: true,
        campos: disenoGondola,
      })
      await api.labelPrinting.aprobarTemplate(tpl.id)
      toast.success("Diseño aprobado", "La estación de góndola va a imprimir esta versión de ahora en más.")
    } catch (e: any) {
      toast.error("No se pudo aprobar", e?.message || "Error desconocido")
    } finally {
      setAprobando(false)
    }
  }

  const [calibrando, setCalibrando] = useState<string | null>(null)
  const handleCalibrar = async (
    modoOrTipo: TipoImpresora | ("regla" | "medio" | "config" | "minimo") = "regla",
    modoParam?: "regla" | "medio" | "config" | "minimo"
  ) => {
    const isTipo = modoOrTipo === "pantum_rollo" || modoOrTipo === "zebra_zpl"
    const targetTipo: TipoImpresora = isTipo ? (modoOrTipo as TipoImpresora) : tipoImpresora
    const modo: "regla" | "medio" | "config" | "minimo" = isTipo ? (modoParam || "regla") : (modoOrTipo as any)

    setCalibrando(`${targetTipo}_${modo}`)
    try {
      const { comandos, printer_name } = await api.labelPrinting.calibracion(targetTipo, modo)
      if (!printer_name) {
        toast.error("Falta el nombre de impresora", "Cargalo en la pestaña Calibración de Impresoras y guardá antes de calibrar.")
        return
      }
      await printRawViaQz(printer_name, comandos)
      toast.success(
        modo === "medio" ? "Calibración de medio enviada" : modo === "config" ? "Configuración solicitada" : "Regla enviada",
        modo === "medio" ? "La impresora va a avanzar papel mientras aprende el paso del rollo."
          : modo === "config" ? "La impresora imprime su propia hoja de configuración."
          : "Medí con una regla dónde cae la última marca y si el marco coincide con el troquel."
      )
    } catch (e: any) {
      toast.error("No se pudo imprimir la regla", e?.message?.includes("connect") || e?.message?.includes("WebSocket")
        ? "Verificá que QZ Tray esté instalado y abierto en esta PC."
        : e?.message || "Error desconocido.")
    } finally {
      setCalibrando(null)
    }
  }

  // El tamaño se lee de la configuración real de cada impresora. Antes estaba
  // escrito a mano en la pantalla y quedó desactualizado (decía 50x30 cuando la
  // Zebra ya estaba en 105x30), que es justo el tipo de dato que confunde al
  // que está calibrando.
  const medidaTexto = useMemo(() => {
    const a = Number(printerConfig?.ancho_mm) || (tipoImpresora === "pantum_rollo" ? 33 : 105)
    const h = Number(printerConfig?.alto_mm) || (tipoImpresora === "pantum_rollo" ? 22 : 30)
    const cols = Number(printerConfig?.columnas) || (tipoImpresora === "pantum_rollo" ? 3 : 1)
    return `${a}×${h} mm${cols > 1 ? ` · ${cols} col` : ""}`
  }, [printerConfig, tipoImpresora])

  const totalEtiquetas = useMemo(() => items.reduce((sum, i) => sum + i.cantidad, 0), [items])

  // ── IMPRESIÓN PANTUM (Rollo N Columnas) ──────────────────────────────────
  // Arma la grilla con el MISMO renderer que el simulador (renderLabelCellHtml),
  // así lo impreso es siempre idéntico a lo que se ve en el diseñador.
  // gapHMm/gapVMm/margenIzqMm calibran el troquelado real del rollo (la
  // separación física entre etiquetas y el margen antes de la 1ª columna) --
  // configurables en Integraciones > Hardware, no hardcodeados.
  const buildPantumGridHtml = (
    anchoMm: number,
    altoMm: number,
    columnas: number,
    gapHMm: number,
    gapVMm: number,
    margenIzqMm: number
  ) => {
    const celdas: ResolvedItem[] = []
    items.forEach((item) => {
      for (let i = 0; i < item.cantidad; i++) celdas.push(item)
    })
    const filas = Math.ceil(celdas.length / columnas)
    // El ancho físico de página nunca se achica por un margen negativo -- un
    // margen negativo solo corre el contenido hacia la izquierda DENTRO del
    // mismo ancho (compensa un offset mecánico de la impresora), un margen
    // positivo sí agranda la página para no recortar la última columna.
    const anchoContenidoMm = columnas * anchoMm + (columnas - 1) * gapHMm
    const anchoTotalMm = Math.max(0, margenIzqMm) + anchoContenidoMm
    const altoTotalMm = filas * altoMm + (filas - 1) * gapVMm
    const cellsHtml = celdas
      .map((item) => `<div style="width:${anchoMm}mm;height:${altoMm}mm;overflow:hidden;">${renderLabelCellHtml(item, campos, anchoMm, altoMm)}</div>`)
      .join("")
    const html = `<!DOCTYPE html><html><head><meta charset="utf-8" /><style>
      @page { size: ${anchoTotalMm}mm ${altoTotalMm}mm; margin: 0; }
      * { box-sizing: border-box; }
      html, body { margin: 0; padding: 0; background: #fff; }
      .page { width: ${anchoTotalMm}mm; height: ${altoTotalMm}mm; overflow: hidden; }
      .grid { display: grid; grid-template-columns: repeat(${columnas}, ${anchoMm}mm); column-gap: ${gapHMm}mm; row-gap: ${gapVMm}mm; width: ${anchoContenidoMm}mm; margin-left: ${margenIzqMm}mm; }
    </style></head><body><div class="page"><div class="grid">${cellsHtml}</div></div></body></html>`
    return { html, anchoTotalMm, altoTotalMm, count: celdas.length }
  }

  const handlePrintPantum = async () => {
    if (!items.length) {
      toast.warning("Sin productos", "Agregá al menos un producto antes de imprimir.")
      return
    }
    const anchoMm = printerConfig?.ancho_mm ? Number(printerConfig.ancho_mm) : 33
    const altoMm = printerConfig?.alto_mm ? Number(printerConfig.alto_mm) : 22
    const columnas = printerConfig?.columnas || 3
    const gapHMm = printerConfig?.gap_horizontal_mm ? Number(printerConfig.gap_horizontal_mm) : 0
    const gapVMm = printerConfig?.gap_vertical_mm ? Number(printerConfig.gap_vertical_mm) : 0
    const margenIzqMm = printerConfig?.margen_izquierdo_mm ? Number(printerConfig.margen_izquierdo_mm) : 0
    const { html, anchoTotalMm, altoTotalMm, count } = buildPantumGridHtml(anchoMm, altoMm, columnas, gapHMm, gapVMm, margenIzqMm)

    // Camino real: comandos TSPL nativos vía QZ Tray en modo raw.
    // El backend arma los comandos contra la calibración medida del rollo
    // (ver api/src/label_printing/tspl.py). No se rasteriza nada: rasterizar
    // obliga a pasar por el driver, que reescala el diseño y descalibra la
    // etiqueta -- es lo que hacía imposible ajustarla.
    if (printerConfig?.qz_printer_name) {
      setPrinting(true)
      try {
        const { tspl, etiquetas } = await api.labelPrinting.printPantum({
          items: items.map((i) => ({
            product_id: i.product_id,
            nombre: i.nombre,
            sku: i.sku,
            codigo_barra: i.codigo_barra,
            precio_venta: i.precio_venta,
            costo_unitario: i.costo_unitario,
            proveedor_nombre: i.proveedor_nombre,
            cantidad: i.cantidad,
            escalas: i.escalas,
          })),
          campos,
        })
          await printRawViaQz(printerConfig.qz_printer_name, tspl)
        toast.success("Impresión Enviada", `Se enviaron ${etiquetas} etiquetas a "${printerConfig.qz_printer_name}".`)
      } catch (e: any) {
        toast.error(
          "No se pudo imprimir",
          e?.message?.includes("connect") || e?.message?.includes("WebSocket")
            ? "Verificá que QZ Tray esté instalado y abierto en esta PC (qz.io/download)."
            : e?.message || "Error desconocido al enviar el trabajo de impresión."
        )
      } finally {
        setPrinting(false)
      }
      return
    }

    // Camino de respaldo (sin QZ Tray configurado todavía): diálogo nativo del
    // navegador. Configurá el nombre de la impresora en Integraciones > Hardware
    // para pasar a impresión silenciosa.
    const win = window.open("", "_blank", "width=800,height=600")
    if (!win) {
      toast.error("Error", "El navegador bloqueó la ventana emergente de impresión.")
      return
    }
    toast.info("Sin QZ Tray configurado", "Usando el diálogo de impresión del navegador. Configurá el nombre de la impresora en Integraciones > Hardware para imprimir sin diálogo y al tamaño exacto del rollo.")
    win.document.write(html.replace("</body>", `<script>window.onload=function(){setTimeout(function(){window.print();window.close();},250);}</script></body>`))
    win.document.close()
  }

  // ── IMPRESIÓN ZEBRA (ZPL Directo por Red) ────────────────────────────────
  const handlePrintZebra = async () => {
    if (!items.length) {
      toast.warning("Sin productos", "Agregá al menos un producto antes de imprimir.")
      return
    }
    setPrinting(true)
    try {
      const payload = {
        items: items.map((i) => ({
          product_id: i.product_id,
          nombre: i.nombre,
          sku: i.sku,
          codigo_barra: i.codigo_barra,
          precio_venta: i.precio_venta,
          costo_unitario: i.costo_unitario,
          proveedor_nombre: i.proveedor_nombre,
          cantidad: i.cantidad,
        })),
      }
      const res = await api.labelPrinting.printZebra(payload)
      if (res.enviado_por_red) {
        toast.success("Impresión Enviada", `Se enviaron ${totalEtiquetas} etiquetas ZPL a la impresora Zebra por red.`)
      } else {
        toast.info("Comando ZPL Generado", "Se generó el código ZPL (la impresora no tiene IP de red configurada).")
      }
    } catch (e: any) {
      toast.error("Error al imprimir Zebra", e?.message || "Verifique la conexión con la impresora.")
    } finally {
      setPrinting(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100 p-4 sm:p-6 lg:p-8 space-y-6 font-sans transition-colors">
      {/* ── HEADER PRINCIPAL INTEGRADO AL DISEÑO DEL ERP ───────────────────── */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 rounded-3xl p-6 shadow-sm">
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="flex items-center gap-4">
            <div className="w-13 h-13 rounded-2xl bg-amber-500/10 dark:bg-amber-500/20 text-amber-600 dark:text-amber-400 border border-amber-500/30 flex items-center justify-center font-black shadow-xs">
              <Tags className="w-6 h-6" />
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <h1 className="text-xl sm:text-2xl font-black text-slate-900 dark:text-white tracking-tight font-posDisplay">
                  Impresión de Etiquetas & Góndola
                </h1>
                <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase bg-amber-100 dark:bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-300 dark:border-amber-500/30">
                  Precios & Escalas Mayoristas
                </span>
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                Configuración visual de precios escalonados (minorista / mayorista / fardo), código de barras y formato de rollo.
              </p>
            </div>
          </div>

          {/* KPI Mini-Cards Coherentes con el ERP */}
          <div className="flex items-center gap-3 flex-wrap">
            <div className="px-4 py-2.5 rounded-2xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 flex items-center gap-3">
              <div className="w-8 h-8 rounded-xl bg-blue-50 dark:bg-blue-500/10 text-blue-600 dark:text-blue-400 flex items-center justify-center">
                <ShoppingBag className="w-4 h-4" />
              </div>
              <div>
                <div className="text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase">Productos</div>
                <div className="text-base font-black font-posMono text-slate-900 dark:text-white">{items.length}</div>
              </div>
            </div>

            <div className="px-4 py-2.5 rounded-2xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 flex items-center gap-3">
              <div className="w-8 h-8 rounded-xl bg-amber-50 dark:bg-amber-500/10 text-amber-600 dark:text-amber-400 flex items-center justify-center">
                <Barcode className="w-4 h-4" />
              </div>
              <div>
                <div className="text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase">Total Etiquetas</div>
                <div className="text-base font-black font-posMono text-amber-600 dark:text-amber-400">{totalEtiquetas}</div>
              </div>
            </div>

            <div className="px-4 py-2.5 rounded-2xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 flex items-center gap-3">
              <div className="w-8 h-8 rounded-xl bg-emerald-50 dark:bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center justify-center">
                <Printer className="w-4 h-4" />
              </div>
              <div>
                <div className="text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase">Formato</div>
                <div className="text-xs font-bold text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5">
                  {tipoImpresora === "pantum_rollo" ? "Pantum" : "Zebra Góndola"} ({medidaTexto})
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* ── NAVEGACIÓN DE PESTAÑAS PRINCIPALES ──────────────────────────────── */}
      <div className="flex items-center gap-2 p-1.5 bg-slate-100 dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl w-fit">
        <button
          type="button"
          onClick={() => setMainTab("impresion")}
          className={`flex items-center gap-2 px-5 py-2.5 rounded-xl text-xs font-bold transition-all cursor-pointer ${
            mainTab === "impresion"
              ? "bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-xs font-black"
              : "text-slate-500 hover:text-slate-900 dark:hover:text-white"
          }`}
        >
          <Tags className="w-4 h-4 text-amber-500" />
          <span>Impresión de Etiquetas</span>
        </button>
        <button
          type="button"
          onClick={() => setMainTab("calibracion")}
          className={`flex items-center gap-2 px-5 py-2.5 rounded-xl text-xs font-bold transition-all cursor-pointer ${
            mainTab === "calibracion"
              ? "bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-xs font-black"
              : "text-slate-500 hover:text-slate-900 dark:hover:text-white"
          }`}
        >
          <Sliders className="w-4 h-4 text-indigo-500" />
          <span>Impresoras & Calibración de Hardware</span>
        </button>
      </div>

      {/* ── CUERPO PRINCIPAL: 2 COLUMNAS ───────────────────────────────────── */}
      {mainTab === "impresion" && (
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* COLUMNA IZQUIERDA: ORIGEN Y CONTROL DE PRECIOS/JERARQUÍA (5 COLS) */}
        <div className="lg:col-span-5 space-y-6">
          {/* Card: Selector de Origen */}
          <div className="bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 rounded-3xl p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <LayoutGrid className="w-4 h-4 text-amber-500" />
                <h2 className="text-xs font-black text-slate-900 dark:text-white uppercase tracking-wider font-posDisplay">
                  1. Selección de Productos
                </h2>
              </div>
              <span className="text-[10px] font-bold text-slate-400">Buscar / Filtrar</span>
            </div>

            {/* Segmented Switch de Origen */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-1 p-1 bg-slate-100 dark:bg-slate-950 rounded-2xl border border-slate-200 dark:border-slate-800">
              {[
                { id: "productos", label: "Manual", icon: Search },
                { id: "recepcion", label: "Recepción", icon: FileText },
                { id: "proveedor", label: "Proveedor", icon: Truck },
                { id: "categoria", label: "Categoría", icon: Layers },
                ...(distribuidora ? [{ id: "factura", label: "Factura de compra", icon: FileText }, { id: "precios", label: "Precios cambiados", icon: Tag }] : []),
              ].map((tab) => {
                const Icon = tab.icon
                const active = origen === tab.id
                return (
                  <button
                    key={tab.id}
                    onClick={() => setOrigen(tab.id as Origen)}
                    className={`flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl text-xs font-bold transition-all cursor-pointer ${
                      active
                        ? "bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-xs font-black"
                        : "text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white"
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" />
                    <span>{tab.label}</span>
                  </button>
                )
              })}
            </div>

            {/* Búsqueda Manual */}
            {origen === "productos" && (
              <div className="space-y-3">
                <div className="relative">
                  <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
                  <input
                    type="text"
                    value={productSearch}
                    onChange={(e) => searchProducts(e.target.value)}
                    placeholder="Buscar por código de barras, SKU o nombre..."
                    className="w-full pl-10 pr-10 py-2.5 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs text-slate-900 dark:text-white placeholder-slate-400 outline-none focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 transition"
                  />
                  {searchingProducts && (
                    <Loader2 className="absolute right-3.5 top-1/2 -translate-y-1/2 w-4 h-4 animate-spin text-amber-500" />
                  )}
                </div>

                {/* Dropdown de Resultados */}
                {productResults.length > 0 && (
                  <div className="max-h-64 overflow-y-auto rounded-2xl bg-white dark:bg-slate-950 border border-slate-200 dark:border-slate-800 divide-y divide-slate-100 dark:divide-slate-800 shadow-lg">
                    {productResults.map((p) => (
                      <div
                        key={p.id}
                        className="p-3 hover:bg-slate-50 dark:hover:bg-slate-900 transition flex items-center justify-between gap-3"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="font-bold text-xs text-slate-900 dark:text-white truncate">{p.nombre}</div>
                          <div className="flex items-center gap-2 mt-0.5 text-[10px] font-mono text-slate-500">
                            <span className="bg-slate-100 dark:bg-slate-800 px-1.5 py-0.2 rounded text-slate-600 dark:text-slate-300">
                              {p.sku || "Sin SKU"}
                            </span>
                            {p.codigo_barra && <span>{p.codigo_barra}</span>}
                            <span className="font-bold text-amber-600 dark:text-amber-400 ml-auto font-posMono text-xs">
                              {formatPYG(p.precio_venta)}
                            </span>
                          </div>
                        </div>
                        <div className="flex items-center gap-1">
                          <button
                            onClick={() => addProduct(p, 1)}
                            className="px-2.5 py-1.5 rounded-lg bg-amber-50 dark:bg-amber-500/10 hover:bg-amber-500 hover:text-white text-amber-700 dark:text-amber-300 text-xs font-bold transition flex items-center gap-1 cursor-pointer"
                          >
                            <Plus className="w-3.5 h-3.5" /> 1
                          </button>
                          <button
                            onClick={() => addProduct(p, 10)}
                            className="px-2.5 py-1.5 rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-amber-500 hover:text-white text-slate-700 dark:text-slate-300 text-xs font-bold transition cursor-pointer"
                          >
                            +10
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Recepción de Mercadería */}
            {origen === "recepcion" && (
              <div className="space-y-2">
                <label className="text-[10px] font-black text-slate-500 dark:text-slate-400 uppercase block">
                  Recepción de Compra:
                </label>
                <select
                  value={selectedReceiptId}
                  onChange={(e) => setSelectedReceiptId(e.target.value)}
                  className="w-full px-3 py-2.5 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs text-slate-900 dark:text-white font-medium outline-none focus:border-amber-500 cursor-pointer"
                >
                  <option value="">Elegí una recepción reciente...</option>
                  {receipts.map((r) => (
                    <option key={r.id} value={r.id}>
                      #{r.numero} · {r.supplier?.razon_social || r.proveedor_ref || "Proveedor"} ({r.fecha ? r.fecha.slice(0, 10) : ""})
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Proveedor */}
            {origen === "proveedor" && (
              <div className="space-y-2">
                <label className="text-[10px] font-black text-slate-500 dark:text-slate-400 uppercase block">
                  Proveedor:
                </label>
                <select
                  value={selectedSupplierId}
                  onChange={(e) => setSelectedSupplierId(e.target.value)}
                  className="w-full px-3 py-2.5 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs text-slate-900 dark:text-white font-medium outline-none focus:border-amber-500 cursor-pointer"
                >
                  <option value="">Elegí un proveedor...</option>
                  {suppliers.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.razon_social} ({s.ruc || "Sin RUC"})
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Categoría */}
            {origen === "categoria" && (
              <div className="space-y-2">
                <label className="text-[10px] font-black text-slate-500 dark:text-slate-400 uppercase block">
                  Categoría:
                </label>
                <select
                  value={selectedCategoryId}
                  onChange={(e) => setSelectedCategoryId(e.target.value)}
                  className="w-full px-3 py-2.5 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs text-slate-900 dark:text-white font-medium outline-none focus:border-amber-500 cursor-pointer"
                >
                  <option value="">Elegí una categoría...</option>
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.nombre}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {origen === "factura" && (
              <div className="space-y-2">
                <input
                  type="text"
                  value={buscaFactura}
                  onChange={(e) => setBuscaFactura(e.target.value)}
                  placeholder="Número de factura o proveedor..."
                  className="w-full px-3 py-2.5 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs text-slate-900 dark:text-white outline-none focus:border-amber-500"
                />
                <div className="max-h-64 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-800 divide-y divide-slate-100 dark:divide-slate-800">
                  {facturas.map((f) => (
                    <button
                      key={f.id}
                      onClick={() => runResolve({ purchase_order_id: f.id, cantidad_default: 1 })}
                      className="w-full p-2.5 text-left text-xs hover:bg-slate-50 dark:hover:bg-slate-900 flex justify-between gap-3 cursor-pointer"
                    >
                      <span className="font-bold text-slate-900 dark:text-white truncate">{f.numero_factura || f.numero} · {f.supplier_name || f.supplier?.razon_social || "Proveedor"}</span>
                      <span className="text-slate-500 font-posMono shrink-0">{fechaCorta(f.fecha_documento || f.fecha)}</span>
                    </button>
                  ))}
                  {!facturas.length && <div className="p-3 text-xs text-slate-500">No hay facturas con esa búsqueda.</div>}
                </div>
              </div>
            )}

            {origen === "precios" && (
              <div className="grid grid-cols-2 gap-2">
                {[["Hoy", 0], ["Esta semana", 7]].map(([texto, dias]) => (
                  <button
                    key={texto}
                    onClick={() => runResolve({ precios_desde: hoyMenos(dias as number), cantidad_default: 1 })}
                    className="py-2.5 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 hover:border-amber-500 text-xs font-bold text-slate-700 dark:text-slate-200 cursor-pointer"
                  >
                    {texto}
                  </button>
                ))}
              </div>
            )}

            {loadingResolve && (
              <div className="flex items-center gap-2 text-xs text-amber-600 dark:text-amber-400 font-bold">
                <Loader2 className="w-4 h-4 animate-spin" /> Cargando productos y escalas...
              </div>
            )}
          </div>

          {/* Card: Contenido de la etiqueta (solo lo que la impresora respeta) */}
          <div className="bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 rounded-3xl p-5 shadow-xs space-y-5">
            <div className="flex items-center gap-2">
              <Sliders className="w-4 h-4 text-orange-500" />
              <h2 className="text-xs font-black text-slate-900 dark:text-white uppercase tracking-wider font-posDisplay">
                2. Contenido de la Etiqueta
              </h2>
            </div>

            {tipoImpresora === "pantum_rollo" ? (
              <>
                {/* Solo se ofrece lo que el generador TSPL realmente imprime.
                    Antes había selectores de jerarquía y sliders de fuente que
                    esta impresora ignora, y eso confundía al que diseñaba. */}
                <div className="space-y-2">
                  <label className="text-[10px] font-black text-slate-500 dark:text-slate-400 uppercase block">
                    Texto del encabezado
                  </label>
                  <input
                    type="text"
                    value={campos.texto_encabezado}
                    onChange={(e) => setCampos((prev) => ({ ...prev, texto_encabezado: e.target.value }))}
                    className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-xs text-slate-900 dark:text-white outline-none focus:border-amber-500"
                  />
                </div>

                <div className="grid grid-cols-2 gap-2 text-xs">
                  {[
                    { key: "mostrar_encabezado", label: "Encabezado" },
                    { key: "mostrar_nombre", label: "Nombre del producto" },
                    { key: "mostrar_barcode", label: "Código de barras" },
                    { key: "mostrar_precio", label: "Precio" },
                  ].map(({ key, label }) => (
                    <label
                      key={key}
                      className={`flex items-center gap-2 p-2 rounded-xl border transition cursor-pointer ${
                        (campos as any)[key]
                          ? "bg-amber-50/50 dark:bg-amber-500/10 border-amber-300 dark:border-amber-500/30 text-slate-900 dark:text-white font-bold"
                          : "bg-slate-50 dark:bg-slate-950 border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={(campos as any)[key]}
                        onChange={(e) => setCampos((prev) => ({ ...prev, [key]: e.target.checked }))}
                        className="rounded accent-amber-500 w-3.5 h-3.5"
                      />
                      <span className="text-[11px] truncate">{label}</span>
                    </label>
                  ))}
                </div>

                <p className="text-[10px] text-slate-400 leading-snug">
                  La Pantum usa sus propias fuentes y no acepta diseños libres, así que solo se puede
                  elegir qué elementos aparecen. El tamaño lo ajusta sola para que entre.
                </p>
              </>
            ) : (
              <p className="text-[11px] text-slate-500 dark:text-slate-400 leading-snug">
                El diseño de la etiqueta de góndola se ajusta en el panel de la derecha, con vista previa
                fiel a lo que sale impreso.
              </p>
            )}

            {/* Selector de Impresora */}
            <div className="pt-2 border-t border-slate-100 dark:border-slate-800">
              <label className="text-[10px] font-black text-slate-500 dark:text-slate-400 uppercase block mb-2">
                Hardware de Salida:
              </label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setTipoImpresora("pantum_rollo")}
                  className={`p-3 rounded-2xl border text-left transition cursor-pointer ${
                    tipoImpresora === "pantum_rollo"
                      ? "bg-amber-50 dark:bg-amber-500/10 border-amber-500 ring-2 ring-amber-500/20 text-slate-900 dark:text-white"
                      : "bg-slate-50 dark:bg-slate-950 border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-400"
                  }`}
                >
                  <div className="font-bold text-xs">Pantum (Rollo)</div>
                  <div className="text-[10px] text-slate-500">3 Columnas · 33×22 mm</div>
                </button>

                <button
                  type="button"
                  onClick={() => setTipoImpresora("zebra_zpl")}
                  className={`p-3 rounded-2xl border text-left transition cursor-pointer ${
                    tipoImpresora === "zebra_zpl"
                      ? "bg-amber-50 dark:bg-amber-500/10 border-amber-500 ring-2 ring-amber-500/20 text-slate-900 dark:text-white"
                      : "bg-slate-50 dark:bg-slate-950 border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-400"
                  }`}
                >
                  <div className="font-bold text-xs">Zebra Góndola</div>
                  <div className="text-[10px] text-slate-500">1 Columna · 50×30 mm (ZPL)</div>
                </button>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-1.5">
                {([
                  { modo: "minimo" as const, label: "0. Prueba mínima" },
                  { modo: "medio" as const, label: "1. Calibrar rollo" },
                  { modo: "config" as const, label: "2. Ver config" },
                  { modo: "regla" as const, label: "3. Regla" },
                ]).map(({ modo, label }) => (
                  <button
                    key={modo}
                    type="button"
                    onClick={() => handleCalibrar(modo)}
                    disabled={calibrando !== null}
                    className="py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[10px] font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-50 cursor-pointer flex items-center justify-center gap-1"
                  >
                    {calibrando === modo ? <Loader2 className="w-3 h-3 animate-spin" /> : null}
                    {label}
                  </button>
                ))}
              </div>
              <p className="text-[10px] text-slate-400 mt-1.5 leading-snug">
                Si cambian de rollo o las etiquetas salen corridas: primero calibrá el rollo (la impresora aprende el troquel),
                después la regla para medir la escala real.
              </p>

              <button
                type="button"
                onClick={handleDiagnostico}
                className="mt-2 w-full py-2 rounded-xl border border-dashed border-slate-300 dark:border-slate-700 text-[10px] font-bold text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
              >
                ¿Qué impresoras ve QZ Tray en esta PC?
              </button>
              {diagnostico && (
                <pre className="mt-2 p-2.5 rounded-xl bg-slate-900 text-slate-100 text-[10px] font-mono whitespace-pre-wrap leading-relaxed max-h-48 overflow-y-auto">
{diagnostico}
                </pre>
              )}
            </div>
          </div>
        </div>

        {/* COLUMNA DERECHA: COLA DE IMPRESIÓN Y PREVIEW INTERACTIVO (7 COLS) */}
        <div className="lg:col-span-7 space-y-6">
          {tipoImpresora === "zebra_zpl" && (
            <div className="bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 rounded-3xl p-5 shadow-xs space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-black uppercase tracking-wider font-posDisplay text-slate-900 dark:text-white">
                  Diseño de Góndola
                </h2>
                <span className="text-[10px] font-bold text-emerald-600 dark:text-emerald-400">
                  Lo que ves es lo que se imprime
                </span>
              </div>

              <div className="p-4 rounded-2xl bg-slate-100 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 overflow-x-auto">
                <canvas ref={canvasPreviewRef} className="w-full max-w-full border border-slate-300 dark:border-slate-700 bg-white" style={{ imageRendering: "pixelated" }} />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Nombre ({disenoGondola.fuente_nombre}px)</label>
                  <input type="range" min={28} max={64} value={disenoGondola.fuente_nombre}
                    onChange={(e) => setDisenoGondola((d) => ({ ...d, fuente_nombre: Number(e.target.value) }))}
                    className="w-full accent-amber-500 cursor-pointer" />
                </div>
                <div>
                  <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Precio ({disenoGondola.fuente_precio}px)</label>
                  <input type="range" min={40} max={100} value={disenoGondola.fuente_precio}
                    onChange={(e) => setDisenoGondola((d) => ({ ...d, fuente_precio: Number(e.target.value) }))}
                    className="w-full accent-amber-500 cursor-pointer" />
                </div>
                <div>
                  <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Precio unitario ({disenoGondola.fuente_precio_unitario}px)</label>
                  <input type="range" min={20} max={48} value={disenoGondola.fuente_precio_unitario}
                    onChange={(e) => setDisenoGondola((d) => ({ ...d, fuente_precio_unitario: Number(e.target.value) }))}
                    className="w-full accent-amber-500 cursor-pointer" />
                </div>
                <div className="flex items-end">
                  <label className="flex items-center gap-2 text-[11px] font-bold text-slate-600 dark:text-slate-300 cursor-pointer">
                    <input type="checkbox" checked={disenoGondola.unitario_afuera}
                      onChange={(e) => setDisenoGondola((d) => ({ ...d, unitario_afuera: e.target.checked }))}
                      className="rounded accent-amber-500 w-3.5 h-3.5" />
                    Unitario fuera del bloque negro
                  </label>
                </div>
                <div>
                  <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Fuente del texto</label>
                  <select value={disenoGondola.familia_texto}
                    onChange={(e) => setDisenoGondola((d) => ({ ...d, familia_texto: e.target.value }))}
                    className="w-full px-2 py-2 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-[11px] outline-none cursor-pointer">
                    {FUENTES_ETIQUETA.map((f) => <option key={f.id} value={f.id}>{f.label}</option>)}
                  </select>
                </div>
                <div>
                  <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Fuente del precio</label>
                  <select value={disenoGondola.familia_precio}
                    onChange={(e) => setDisenoGondola((d) => ({ ...d, familia_precio: e.target.value }))}
                    className="w-full px-2 py-2 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-[11px] outline-none cursor-pointer">
                    {FUENTES_ETIQUETA.map((f) => <option key={f.id} value={f.id}>{f.label}</option>)}
                  </select>
                </div>
                <div className="col-span-2">
                  <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Ancho del bloque de precio ({disenoGondola.ancho_precio_pct}%)</label>
                  <input type="range" min={25} max={50} value={disenoGondola.ancho_precio_pct}
                    onChange={(e) => setDisenoGondola((d) => ({ ...d, ancho_precio_pct: Number(e.target.value) }))}
                    className="w-full accent-amber-500 cursor-pointer" />
                </div>
                <div className="col-span-2">
                  <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Encabezado</label>
                  <input type="text" value={disenoGondola.texto_encabezado}
                    onChange={(e) => setDisenoGondola((d) => ({ ...d, texto_encabezado: e.target.value }))}
                    className="w-full px-3 py-2 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-xs outline-none" />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 text-xs">
                {([
                  ["mostrar_encabezado", "Encabezado"],
                  ["mostrar_nombre", "Nombre"],
                  ["mostrar_barcode", "Barras del código"],
                  ["mostrar_escalas", "Precio mayorista"],
                  ["mostrar_fecha", "Fecha de impresión"],
                  ["mostrar_marco", "Recuadro del borde"],
                ] as const).map(([k, label]) => (
                  <label key={k} className={`flex items-center gap-2 p-2 rounded-xl border cursor-pointer ${
                    (disenoGondola as any)[k] ? "bg-amber-50/50 dark:bg-amber-500/10 border-amber-300 dark:border-amber-500/30 font-bold" : "bg-slate-50 dark:bg-slate-950 border-slate-200 dark:border-slate-800 text-slate-500"}`}>
                    <input type="checkbox" checked={(disenoGondola as any)[k]}
                      onChange={(e) => setDisenoGondola((d) => ({ ...d, [k]: e.target.checked }))}
                      className="rounded accent-amber-500 w-3.5 h-3.5" />
                    <span className="text-[11px]">{label}</span>
                  </label>
                ))}
              </div>
              <p className="text-[10px] text-slate-400 leading-snug -mt-1">
                Sin las barras, el número del código y la fecha se imprimen más grandes y el nombre del producto gana una línea.
              </p>

              <button onClick={aprobarDiseno} disabled={aprobando}
                className="w-full py-3 rounded-2xl bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-black disabled:opacity-50 cursor-pointer flex items-center justify-center gap-2">
                {aprobando ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                Aprobar este diseño
              </button>
              <p className="text-[10px] text-slate-400 leading-snug">
                Al aprobarlo queda congelado: la estación de góndola imprime solo esta versión y no puede modificarla.
              </p>

              <div className="pt-3 border-t border-slate-100 dark:border-slate-800 space-y-2">
                <button onClick={generarEnlaceEstacion}
                  className="w-full py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[11px] font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer">
                  Generar enlace para la estación del gondolero
                </button>
                {enlaceEstacion && (
                  <div className="space-y-1.5">
                    <p className="text-[10px] text-slate-500 leading-snug">
                      Abrí este enlace <span className="font-bold">una sola vez</span> en la máquina de la Zebra.
                      Queda configurada para siempre y el gondolero nunca ve una pantalla de login.
                      {usuarioEstacion && <> El acceso es a nombre de <span className="font-bold">{usuarioEstacion}</span>, no del tuyo.</>}
                    </p>
                    <div className="flex gap-1.5">
                      <input readOnly value={enlaceEstacion} onFocus={(e) => e.currentTarget.select()}
                        className="flex-1 px-2 py-1.5 rounded-lg bg-slate-100 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-[10px] font-mono outline-none" />
                      <button onClick={() => { void copyToClipboard(enlaceEstacion); toast.success("Copiado", "Pegalo en el navegador de la máquina de la Zebra.") }}
                        className="px-3 rounded-lg bg-slate-800 text-white text-[10px] font-bold cursor-pointer">Copiar</button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Card: Visor de Simulación Térmica en Vivo */}
          <div className="bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 rounded-3xl p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Eye className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                <h2 className="text-xs font-black text-slate-900 dark:text-white uppercase tracking-wider font-posDisplay">
                  {tipoImpresora === "pantum_rollo" ? "Así se imprime (solo lectura)" : "Simulador en Vivo de la Etiqueta"}
                </h2>
              </div>
              <div className="flex items-center gap-1.5">
                <span className="text-[10px] font-mono text-slate-500 bg-slate-100 dark:bg-slate-950 px-2 py-1 rounded-lg border border-slate-200 dark:border-slate-800">
                  {medidaTexto}
                </span>
                <div className="flex items-center bg-slate-100 dark:bg-slate-950 rounded-lg p-0.5 border border-slate-200 dark:border-slate-800">
                  {[2.5, 3.5, 4.5].map((z) => (
                    <button
                      key={z}
                      onClick={() => setPreviewScale(z)}
                      className={`px-2 py-0.5 rounded text-[10px] font-mono font-bold cursor-pointer ${
                        previewScale === z
                          ? "bg-amber-500 text-white dark:text-slate-950"
                          : "text-slate-500 hover:text-slate-900 dark:hover:text-white"
                      }`}
                    >
                      {z}x
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {tipoImpresora === "pantum_rollo" && (
              <p className="text-[10px] text-slate-500 dark:text-slate-400 leading-snug bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl p-2.5">
                La Pantum no acepta diseños libres: solo entiende texto y códigos con sus propias fuentes,
                rechaza cualquier imagen. Por eso acá se muestra cómo queda pero no se puede rediseñar.
                El diseño libre está disponible en la Zebra de góndola.
              </p>
            )}

            {/* Vista del Mockup Térmico */}
            <div className="p-6 rounded-2xl bg-slate-100/70 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 flex items-center justify-center overflow-x-auto min-h-[190px]">
              <div className="flex items-center gap-4">
                {tipoImpresora === "pantum_rollo" ? (
                  <div className="flex items-center gap-2 p-2 bg-white/60 dark:bg-slate-900/50 rounded-xl border border-dashed border-slate-300 dark:border-slate-700">
                    <LabelPreviewCell
                      item={items[0] || SAMPLE_ITEM}
                      campos={campos}
                      anchoMm={printerConfig?.ancho_mm ? Number(printerConfig.ancho_mm) : 33}
                      altoMm={printerConfig?.alto_mm ? Number(printerConfig.alto_mm) : 22}
                      scale={previewScale}
                      showRuler
                    />
                    <LabelPreviewCell
                      item={items[1] || items[0] || SAMPLE_ITEM}
                      campos={campos}
                      anchoMm={printerConfig?.ancho_mm ? Number(printerConfig.ancho_mm) : 33}
                      altoMm={printerConfig?.alto_mm ? Number(printerConfig.alto_mm) : 22}
                      scale={previewScale}
                    />
                    <LabelPreviewCell
                      item={items[2] || items[0] || SAMPLE_ITEM}
                      campos={campos}
                      anchoMm={printerConfig?.ancho_mm ? Number(printerConfig.ancho_mm) : 33}
                      altoMm={printerConfig?.alto_mm ? Number(printerConfig.alto_mm) : 22}
                      scale={previewScale}
                    />
                  </div>
                ) : (
                  <LabelPreviewCell
                    item={items[0] || SAMPLE_ITEM}
                    campos={campos}
                    anchoMm={printerConfig?.ancho_mm ? Number(printerConfig.ancho_mm) : 50}
                    altoMm={printerConfig?.alto_mm ? Number(printerConfig.alto_mm) : 30}
                    scale={previewScale}
                    showRuler
                  />
                )}
              </div>
            </div>
          </div>

          {/* Card: Tabla de Cola de Impresión */}
          <div className="bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 rounded-3xl p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <div className="flex items-center gap-2">
                  <Barcode className="w-4 h-4 text-amber-500" />
                  <h2 className="text-xs font-black text-slate-900 dark:text-white uppercase tracking-wider font-posDisplay">
                    Cola de Impresión ({items.length} productos · {totalEtiquetas} etiquetas)
                  </h2>
                </div>
              </div>

              {items.length > 0 && (
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setFixedQuantityToAll(1)}
                    className="text-[10px] font-bold px-2 py-1 rounded-lg bg-slate-100 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 hover:bg-slate-200 text-slate-700 dark:text-slate-300 cursor-pointer"
                  >
                    Todos x1
                  </button>
                  <button
                    onClick={() => setFixedQuantityToAll(10)}
                    className="text-[10px] font-bold px-2 py-1 rounded-lg bg-slate-100 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 hover:bg-slate-200 text-slate-700 dark:text-slate-300 cursor-pointer"
                  >
                    Todos x10
                  </button>
                  <button
                    onClick={clearQueue}
                    className="text-[10px] font-bold px-2.5 py-1 rounded-lg bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/30 text-rose-600 dark:text-rose-400 hover:bg-rose-100 cursor-pointer flex items-center gap-1"
                  >
                    <Trash2 className="w-3 h-3" /> Vaciar
                  </button>
                </div>
              )}
            </div>

            {items.length === 0 ? (
              <div className="py-12 px-4 rounded-2xl bg-slate-50 dark:bg-slate-950 border border-dashed border-slate-200 dark:border-slate-800 text-center space-y-3">
                <div className="w-12 h-12 rounded-2xl bg-white dark:bg-slate-900 text-slate-400 flex items-center justify-center mx-auto border border-slate-200 dark:border-slate-800">
                  <Tags className="w-6 h-6" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-700 dark:text-slate-300">La cola de etiquetas está vacía</h3>
                  <p className="text-xs text-slate-500 max-w-sm mx-auto mt-1">
                    Buscá productos manualmente a la izquierda o seleccioná una recepción para cargar la lista de góndola.
                  </p>
                </div>
              </div>
            ) : (
              <div className="overflow-x-auto max-h-[360px] overflow-y-auto rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-50 dark:bg-slate-900 border-b border-slate-200 dark:border-slate-800 text-[10px] font-black uppercase text-slate-500 dark:text-slate-400 tracking-wider">
                    <tr>
                      <th className="p-3">Producto</th>
                      <th className="p-3 text-right">Precio Minorista</th>
                      <th className="p-3 text-center">Escalas Mayoristas</th>
                      <th className="p-3 text-center">Cant. Etiquetas</th>
                      <th className="p-3 text-right">Acción</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-medium">
                    {items.map((item) => (
                      <tr key={item.product_id} className="hover:bg-slate-50 dark:hover:bg-slate-900/50 transition">
                        <td className="p-3">
                          <div className="font-bold text-slate-900 dark:text-white line-clamp-1">{item.nombre}</div>
                          <div className="flex items-center gap-2 text-[10px] text-slate-400 font-mono">
                            <span>{item.sku || "Sin SKU"}</span>
                            {item.codigo_barra && <span>· {item.codigo_barra}</span>}
                          </div>
                        </td>

                        <td className="p-3 text-right font-posMono font-black text-slate-900 dark:text-white">
                          {formatPYG(item.precio_venta)}
                        </td>

                        <td className="p-3 text-center">
                          {item.escalas && item.escalas.length > 0 ? (
                            <div className="flex flex-col items-center gap-0.5">
                              {item.escalas.map((sc, idx) => (
                                <span
                                  key={idx}
                                  className="text-[10px] font-mono px-1.5 py-0.2 rounded bg-amber-50 dark:bg-amber-500/10 text-amber-700 dark:text-amber-300 font-bold border border-amber-200 dark:border-amber-500/20"
                                >
                                  {sc.min_qty}+ un: {formatPYG(sc.precio_unitario)}
                                </span>
                              ))}
                              <button
                                onClick={() => setEditingScalesItem(item)}
                                className="text-[9px] text-slate-400 hover:text-amber-600 underline cursor-pointer mt-0.5"
                              >
                                Modificar
                              </button>
                            </div>
                          ) : (
                            <button
                              onClick={() => setEditingScalesItem(item)}
                              className="text-[10px] font-bold px-2 py-1 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-amber-500 hover:text-white transition cursor-pointer"
                            >
                              + Agregar Escala
                            </button>
                          )}
                        </td>

                        <td className="p-3">
                          <div className="flex items-center justify-center gap-1.5">
                            <button
                              onClick={() => updateCantidad(item.product_id, item.cantidad - 1)}
                              className="w-6 h-6 rounded-lg bg-slate-100 dark:bg-slate-900 hover:bg-slate-200 dark:hover:bg-slate-800 flex items-center justify-center text-slate-700 dark:text-slate-300 font-black cursor-pointer"
                            >
                              -
                            </button>
                            <input
                              type="number"
                              min={1}
                              value={item.cantidad}
                              onChange={(e) => updateCantidad(item.product_id, parseInt(e.target.value, 10) || 1)}
                              className="w-12 py-1 text-center font-posMono font-black bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-lg text-xs text-slate-900 dark:text-white"
                            />
                            <button
                              onClick={() => updateCantidad(item.product_id, item.cantidad + 1)}
                              className="w-6 h-6 rounded-lg bg-slate-100 dark:bg-slate-900 hover:bg-slate-200 dark:hover:bg-slate-800 flex items-center justify-center text-slate-700 dark:text-slate-300 font-black cursor-pointer"
                            >
                              +
                            </button>
                          </div>
                        </td>

                        <td className="p-3 text-right">
                          <button
                            onClick={() => removeItem(item.product_id)}
                            className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-500/10 transition cursor-pointer"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* BOTÓN MAESTRO DE IMPRESIÓN */}
            <div className="pt-2">
              <button
                type="button"
                onClick={tipoImpresora === "pantum_rollo" ? handlePrintPantum : handlePrintZebra}
                disabled={printing || items.length === 0}
                className="w-full py-4 px-6 rounded-2xl font-black text-sm font-posDisplay flex items-center justify-center gap-3 transition-all cursor-pointer shadow-lg disabled:opacity-40 bg-amber-500 hover:bg-amber-600 text-slate-950 active:scale-[0.99]"
              >
                {printing ? (
                  <>
                    <Loader2 className="w-5 h-5 animate-spin" />
                    <span>Enviando comandos a la impresora...</span>
                  </>
                ) : (
                  <>
                    <Printer className="w-5 h-5" />
                    <span>
                      IMPRIMIR {totalEtiquetas > 0 ? `${totalEtiquetas} ETIQUETAS` : "LOTE"}{" "}
                      {tipoImpresora === "pantum_rollo" ? "(PANTUM ROLLO)" : "(ZEBRA ZPL)"}
                    </span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      </div>
      )}

      {/* ── SECCIÓN DE CALIBRACIÓN & HARDWARE DE IMPRESORAS ─────────────────── */}
      {mainTab === "calibracion" && (
        <div className="space-y-6">
          {/* Card: Diagnóstico de QZ Tray y Estado de Conexión Local */}
          <div className="bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 rounded-3xl p-6 shadow-sm space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-2xl bg-indigo-50 dark:bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 flex items-center justify-center font-bold">
                  <ShieldCheck className="w-5 h-5" />
                </div>
                <div>
                  <h2 className="text-sm font-black text-slate-900 dark:text-white uppercase tracking-wider font-posDisplay">
                    Diagnóstico de QZ Tray & Conectividad Local
                  </h2>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    QZ Tray permite la impresión térmica directa y silenciosa desde el navegador sin abrir el diálogo de Windows.
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleDiagnostico}
                  className="flex items-center gap-2 px-4 py-2.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-750 transition cursor-pointer"
                >
                  <RefreshCw className="w-4 h-4 text-indigo-500" />
                  <span>Probar Conexión QZ Tray</span>
                </button>
                <a
                  href="https://qz.io/download/"
                  target="_blank"
                  rel="noreferrer"
                  className="px-4 py-2.5 rounded-xl text-xs font-bold text-indigo-600 dark:text-indigo-400 bg-indigo-50 dark:bg-indigo-500/10 hover:bg-indigo-100 dark:hover:bg-indigo-500/20 transition inline-flex items-center gap-1.5"
                >
                  Descargar QZ Tray ↗
                </a>
              </div>
            </div>

            {diagnostico && (
              <div className="p-4 rounded-2xl bg-slate-950 text-slate-100 border border-slate-800 font-mono text-xs space-y-2 relative">
                <div className="flex items-center justify-between border-b border-slate-800 pb-2">
                  <span className="text-[10px] uppercase font-bold text-slate-400">Consola de Diagnóstico QZ Tray</span>
                  <button
                    type="button"
                    onClick={() => setDiagnostico(null)}
                    className="text-slate-400 hover:text-white text-xs cursor-pointer"
                  >
                    ✕ Cerrar
                  </button>
                </div>
                <pre className="whitespace-pre-wrap leading-relaxed text-[11px] text-slate-300 max-h-48 overflow-y-auto">
                  {diagnostico}
                </pre>
              </div>
            )}
          </div>

          {loadingPrinters ? (
            <div className="flex items-center justify-center py-16 text-slate-400">
              <Loader2 className="w-8 h-8 animate-spin text-amber-500" />
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              {/* ── CARD PANTUM PT-D160 ────────────────────────────────────────── */}
              <div className="bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 rounded-3xl p-6 shadow-sm space-y-5 flex flex-col justify-between">
                <div className="space-y-4">
                  <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
                    <div className="flex items-center gap-3">
                      <div className="w-10 h-10 rounded-2xl bg-blue-50 dark:bg-blue-500/10 text-blue-600 dark:text-blue-400 flex items-center justify-center">
                        <Printer className="w-5 h-5" />
                      </div>
                      <div>
                        <h3 className="text-sm font-black text-slate-900 dark:text-white font-posDisplay">
                          Pantum PT-D160
                        </h3>
                        <span className="text-[10px] font-bold text-blue-600 dark:text-blue-400 uppercase">
                          Rollo 3 Columnas · TSPL Nativo
                        </span>
                      </div>
                    </div>
                    <span className="px-2.5 py-1 rounded-full text-[10px] font-black uppercase bg-blue-50 dark:bg-blue-500/10 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-500/20">
                      33×22 mm
                    </span>
                  </div>

                  <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
                    Impresora térmica de rollo troquelado en 3 columnas para productos generales. Utilice la regla milimétrica para ajustar los gaps de avance y que la impresión no se desplace.
                  </p>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div className="sm:col-span-2">
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Nombre en Windows / QZ Tray</label>
                      <input
                        type="text"
                        value={pantumConfig.qz_printer_name}
                        onChange={(e) => setPantumConfig((p) => ({ ...p, qz_printer_name: e.target.value }))}
                        placeholder="Ej: Pantum PT-D160"
                        className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-blue-500"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Ancho etiqueta (mm)</label>
                      <input
                        type="number"
                        value={pantumConfig.ancho_mm}
                        onChange={(e) => setPantumConfig((p) => ({ ...p, ancho_mm: Number(e.target.value) }))}
                        className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-blue-500"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Alto etiqueta (mm)</label>
                      <input
                        type="number"
                        value={pantumConfig.alto_mm}
                        onChange={(e) => setPantumConfig((p) => ({ ...p, alto_mm: Number(e.target.value) }))}
                        className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-blue-500"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Columnas</label>
                      <input
                        type="number"
                        value={pantumConfig.columnas}
                        onChange={(e) => setPantumConfig((p) => ({ ...p, columnas: Number(e.target.value) }))}
                        className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-blue-500"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Gap Horizontal (mm)</label>
                      <input
                        type="number"
                        step="0.5"
                        value={pantumConfig.gap_horizontal_mm}
                        onChange={(e) => setPantumConfig((p) => ({ ...p, gap_horizontal_mm: Number(e.target.value) }))}
                        className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-blue-500"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Gap Vertical (mm)</label>
                      <input
                        type="number"
                        step="0.5"
                        value={pantumConfig.gap_vertical_mm}
                        onChange={(e) => setPantumConfig((p) => ({ ...p, gap_vertical_mm: Number(e.target.value) }))}
                        className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-blue-500"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Margen Izquierdo (mm)</label>
                      <input
                        type="number"
                        step="0.5"
                        value={pantumConfig.margen_izquierdo_mm}
                        onChange={(e) => setPantumConfig((p) => ({ ...p, margen_izquierdo_mm: Number(e.target.value) }))}
                        className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-blue-500"
                      />
                    </div>
                  </div>
                </div>

                <div className="pt-4 border-t border-slate-100 dark:border-slate-800 flex flex-col sm:flex-row items-center gap-3">
                  <button
                    type="button"
                    onClick={() => handleCalibrar("pantum_rollo", "regla")}
                    disabled={calibrando === "pantum_rollo_regla"}
                    className="w-full sm:w-auto flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-60 cursor-pointer transition"
                  >
                    {calibrando === "pantum_rollo_regla" ? <RefreshCcw className="w-4 h-4 animate-spin text-blue-500" /> : <Sliders className="w-4 h-4 text-blue-500" />}
                    <span>Imprimir Regla Milimétrica</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleSavePantum}
                    disabled={savingPantum}
                    className="w-full sm:w-auto flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold disabled:opacity-60 cursor-pointer shadow-md transition"
                  >
                    {savingPantum ? <RefreshCcw className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                    <span>Guardar Pantum</span>
                  </button>
                </div>
              </div>

              {/* ── CARD ZEBRA ZD-220 ────────────────────────────────────────── */}
              <div className="bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 rounded-3xl p-6 shadow-sm space-y-5 flex flex-col justify-between">
                <div className="space-y-4">
                  <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
                    <div className="flex items-center gap-3">
                      <div className="w-10 h-10 rounded-2xl bg-amber-50 dark:bg-amber-500/10 text-amber-600 dark:text-amber-400 flex items-center justify-center">
                        <Printer className="w-5 h-5" />
                      </div>
                      <div>
                        <h3 className="text-sm font-black text-slate-900 dark:text-white font-posDisplay">
                          Zebra ZD-220
                        </h3>
                        <span className="text-[10px] font-bold text-amber-600 dark:text-amber-400 uppercase">
                          Cartel de Góndola · ZPL Nativo
                        </span>
                      </div>
                    </div>
                    <span className="px-2.5 py-1 rounded-full text-[10px] font-black uppercase bg-amber-50 dark:bg-amber-500/10 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-500/20">
                      105×30 mm
                    </span>
                  </div>

                  <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
                    Impresora de carteles frontales de góndola con precios destacados y escalas por fardo. Soporta conexión por USB local con QZ Tray o vía red Ethernet/WiFi TCP directa.
                  </p>

                  {/* Toggle de conexión */}
                  <div className="flex gap-2 p-1 bg-slate-100 dark:bg-slate-950 rounded-xl border border-slate-200 dark:border-slate-800">
                    <button
                      type="button"
                      onClick={() => setZebraConfig((z) => ({ ...z, conexion: "qz_tray" }))}
                      className={`flex-1 flex items-center justify-center gap-1.5 py-2 rounded-lg text-xs font-bold transition cursor-pointer ${
                        zebraConfig.conexion === "qz_tray"
                          ? "bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-xs font-black"
                          : "text-slate-500 hover:text-slate-900 dark:hover:text-white"
                      }`}
                    >
                      <Usb className="w-3.5 h-3.5" />
                      <span>USB (QZ Tray)</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setZebraConfig((z) => ({ ...z, conexion: "red_tcp" }))}
                      className={`flex-1 flex items-center justify-center gap-1.5 py-2 rounded-lg text-xs font-bold transition cursor-pointer ${
                        zebraConfig.conexion === "red_tcp"
                          ? "bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-xs font-black"
                          : "text-slate-500 hover:text-slate-900 dark:hover:text-white"
                      }`}
                    >
                      <Wifi className="w-3.5 h-3.5" />
                      <span>Red TCP / Ethernet</span>
                    </button>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {zebraConfig.conexion === "qz_tray" ? (
                      <div className="sm:col-span-2">
                        <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Nombre en QZ Tray / Windows</label>
                        <input
                          type="text"
                          value={zebraConfig.qz_printer_name}
                          onChange={(e) => setZebraConfig((z) => ({ ...z, qz_printer_name: e.target.value }))}
                          placeholder="Ej: ZDesigner ZD220-203dpi ZPL"
                          className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-amber-500"
                        />
                      </div>
                    ) : (
                      <>
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">IP de Impresora</label>
                          <input
                            type="text"
                            value={zebraConfig.host}
                            onChange={(e) => setZebraConfig((z) => ({ ...z, host: e.target.value }))}
                            placeholder="192.168.0.50"
                            className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-amber-500"
                          />
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Puerto TCP</label>
                          <input
                            type="number"
                            value={zebraConfig.puerto_tcp}
                            onChange={(e) => setZebraConfig((z) => ({ ...z, puerto_tcp: Number(e.target.value) }))}
                            placeholder="9100"
                            className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-amber-500"
                          />
                        </div>
                      </>
                    )}
                    <div>
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Ancho etiqueta (mm)</label>
                      <input
                        type="number"
                        value={zebraConfig.ancho_mm}
                        onChange={(e) => setZebraConfig((z) => ({ ...z, ancho_mm: Number(e.target.value) }))}
                        className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-amber-500"
                      />
                    </div>
                    <div>
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Alto etiqueta (mm)</label>
                      <input
                        type="number"
                        value={zebraConfig.alto_mm}
                        onChange={(e) => setZebraConfig((z) => ({ ...z, alto_mm: Number(e.target.value) }))}
                        className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-amber-500"
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Offset Vertical (mm)</label>
                      <input
                        type="number"
                        step="0.5"
                        value={zebraConfig.offset_vertical_mm}
                        onChange={(e) => setZebraConfig((z) => ({ ...z, offset_vertical_mm: Number(e.target.value) }))}
                        className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-xl text-xs font-mono text-slate-900 dark:text-white outline-none focus:border-amber-500"
                      />
                    </div>
                  </div>
                </div>

                <div className="pt-4 border-t border-slate-100 dark:border-slate-800 space-y-2">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <button
                      type="button"
                      onClick={() => handleCalibrar("zebra_zpl", "regla")}
                      disabled={calibrando === "zebra_zpl_regla"}
                      className="flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[11px] font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-60 cursor-pointer transition"
                    >
                      {calibrando === "zebra_zpl_regla" ? <RefreshCcw className="w-3.5 h-3.5 animate-spin text-amber-500" /> : <Sliders className="w-3.5 h-3.5 text-amber-500" />}
                      <span>Regla ZPL</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleCalibrar("zebra_zpl", "medio")}
                      disabled={calibrando === "zebra_zpl_medio"}
                      className="flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[11px] font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-60 cursor-pointer transition"
                    >
                      {calibrando === "zebra_zpl_medio" ? <RefreshCcw className="w-3.5 h-3.5 animate-spin text-amber-500" /> : <RefreshCw className="w-3.5 h-3.5 text-amber-500" />}
                      <span>Sensor GAP</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleCalibrar("zebra_zpl", "config")}
                      disabled={calibrando === "zebra_zpl_config"}
                      className="flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-[11px] font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-60 cursor-pointer transition"
                    >
                      {calibrando === "zebra_zpl_config" ? <RefreshCcw className="w-3.5 h-3.5 animate-spin text-amber-500" /> : <FileText className="w-3.5 h-3.5 text-amber-500" />}
                      <span>Hoja Config</span>
                    </button>
                  </div>

                  <button
                    type="button"
                    onClick={handleSaveZebra}
                    disabled={savingZebra}
                    className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-amber-500 hover:bg-amber-600 text-slate-950 text-xs font-black disabled:opacity-60 cursor-pointer shadow-md transition"
                  >
                    {savingZebra ? <RefreshCcw className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                    <span>Guardar Zebra</span>
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ── MODAL PARA EDITAR ESCALAS DE PRECIO POR PRODUCTO ─────────────────── */}
      {editingScalesItem && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl max-w-md w-full p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
              <div className="flex items-center gap-2">
                <Tag className="w-5 h-5 text-amber-500" />
                <h3 className="text-sm font-black text-slate-900 dark:text-white font-posDisplay">
                  Configurar Escalas de Precio
                </h3>
              </div>
              <button
                onClick={() => setEditingScalesItem(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div>
              <div className="font-bold text-xs text-slate-900 dark:text-white">{editingScalesItem.nombre}</div>
              <div className="text-[11px] text-slate-500 font-mono mt-0.5">
                Precio Minorista (x1 un): <span className="font-bold text-slate-800 dark:text-slate-200">{formatPYG(editingScalesItem.precio_venta)}</span>
              </div>
            </div>

            {/* Formulario de Escalas */}
            <form
              onSubmit={(e) => {
                e.preventDefault()
                const form = e.target as any
                const qty1 = parseInt(form.qty1.value, 10) || 3
                const price1 = parseInt(form.price1.value.replace(/\D/g, ""), 10) || 0
                const qty2 = parseInt(form.qty2.value, 10) || 0
                const price2 = parseInt(form.price2.value.replace(/\D/g, ""), 10) || 0

                const newScales: PriceScaleTier[] = []
                if (price1 > 0) newScales.push({ min_qty: qty1, precio_unitario: price1 })
                if (price2 > 0 && qty2 > 0) newScales.push({ min_qty: qty2, precio_unitario: price2 })

                saveEditedScales(editingScalesItem.product_id, newScales)
              }}
              className="space-y-4"
            >
              <div className="p-3 rounded-2xl bg-amber-50 dark:bg-amber-500/10 border border-amber-200 dark:border-amber-500/20 space-y-3">
                <div className="text-[10px] font-black uppercase text-amber-800 dark:text-amber-300">
                  Escala Mayorista 1 (Pack / Lote)
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="text-[10px] text-slate-600 dark:text-slate-400 block mb-1">A partir de (unidades):</label>
                    <input
                      name="qty1"
                      type="number"
                      min={2}
                      defaultValue={editingScalesItem.escalas?.[0]?.min_qty || 3}
                      className="w-full px-3 py-2 bg-white dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl text-xs font-bold text-slate-900 dark:text-white text-center"
                    />
                  </div>
                  <div>
                    <label className="text-[10px] text-slate-600 dark:text-slate-400 block mb-1">Precio Unitario (Gs):</label>
                    <input
                      name="price1"
                      type="text"
                      defaultValue={gs(editingScalesItem.escalas?.[0]?.precio_unitario || 0) || ""}
                      className="w-full px-3 py-2 bg-white dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl text-xs font-bold font-posMono text-slate-900 dark:text-white text-center"
                    />
                  </div>
                </div>
              </div>

              <div className="p-3 rounded-2xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 space-y-3">
                <div className="text-[10px] font-black uppercase text-slate-600 dark:text-slate-400">
                  Escala Mayorista 2 (Fardo / Caja Completa - Opcional)
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="text-[10px] text-slate-600 dark:text-slate-400 block mb-1">A partir de (unidades):</label>
                    <input
                      name="qty2"
                      type="number"
                      min={4}
                      defaultValue={editingScalesItem.escalas?.[1]?.min_qty || 12}
                      className="w-full px-3 py-2 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl text-xs font-bold text-slate-900 dark:text-white text-center"
                    />
                  </div>
                  <div>
                    <label className="text-[10px] text-slate-600 dark:text-slate-400 block mb-1">Precio Unitario (Gs):</label>
                    <input
                      name="price2"
                      type="text"
                      defaultValue={gs(editingScalesItem.escalas?.[1]?.precio_unitario || 0) || ""}
                      placeholder="Opcional"
                      className="w-full px-3 py-2 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl text-xs font-bold font-posMono text-slate-900 dark:text-white text-center"
                    />
                  </div>
                </div>
              </div>

              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setEditingScalesItem(null)}
                  className="flex-1 py-2.5 rounded-xl border border-slate-200 dark:border-slate-800 text-xs font-bold text-slate-600 dark:text-slate-400 hover:bg-slate-100 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  className="flex-1 py-2.5 rounded-xl bg-amber-500 hover:bg-amber-600 text-slate-950 text-xs font-black shadow-md cursor-pointer"
                >
                  Guardar Escalas
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
