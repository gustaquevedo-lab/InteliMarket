import { useState, useMemo } from "react"
import { createPortal } from "react-dom"
import {
  X, Search, Loader2, ArrowUpDown, ArrowUp, ArrowDown,
  FileSpreadsheet, FileText, Eye, Warehouse, TrendingDown,
  AlertTriangle, Package, DollarSign, Clock, ShoppingBag, ArrowRightLeft
} from "lucide-react"
import * as XLSX from "xlsx"
import jsPDF from "jspdf"
import { api, type Product360Response } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"
import Product360Modal from "../products/Product360Modal"

type TabKey = "inmovilizado" | "sin_ventas_30d" | "stock_negativo"
type SortDir = "asc" | "desc"

interface SortState {
  key: string
  dir: SortDir
}

interface Props {
  supplierCard: any
  valuationData: any
  supplierAnalysis: any | null
  loadingSupplierAnalysis: boolean
  initialSearch?: string
  onClose: () => void
}

function formatDateShort(iso?: string | null) {
  if (!iso) return "Nunca"
  return iso
}

function formatNum(n: any, decimals = 0) {
  const num = Number(n || 0)
  return num.toLocaleString("es-PY", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })
}

function compareValues(a: any, b: any, dir: SortDir, isNumeric = false): number {
  const aNull = a === null || a === undefined || a === ""
  const bNull = b === null || b === undefined || b === ""
  if (aNull && bNull) return 0
  if (aNull) return 1
  if (bNull) return -1

  let cmp = 0
  if (isNumeric) {
    cmp = Number(a) - Number(b)
  } else {
    cmp = String(a).localeCompare(String(b), "es", { sensitivity: "base", numeric: true })
  }
  return dir === "asc" ? cmp : -cmp
}

export default function SupplierStockAnalysisModal({
  supplierCard,
  valuationData,
  supplierAnalysis,
  loadingSupplierAnalysis,
  initialSearch = "",
  onClose,
}: Props) {
  const toast = useToast()
  const [activeTab, setActiveTab] = useState<TabKey>("inmovilizado")
  const [search, setSearch] = useState(initialSearch)
  const [onlyZeroSalesWithStock, setOnlyZeroSalesWithStock] = useState(true)

  // Ordenamiento independiente por pestaña
  const [sortByTab, setSortByTab] = useState<Record<TabKey, SortState>>({
    inmovilizado: { key: "valor_total", dir: "desc" },
    sin_ventas_30d: { key: "valor_inmovilizado", dir: "desc" },
    stock_negativo: { key: "stock", dir: "asc" },
  })

  // Modal 360° de Producto
  const [selectedProduct360Id, setSelectedProduct360Id] = useState<string | null>(null)
  const [product360Data, setProduct360Data] = useState<Product360Response | null>(null)
  const [loading360, setLoading360] = useState(false)

  const [exporting, setExporting] = useState<"pdf" | "xlsx" | null>(null)

  const supName = supplierCard?.supplier_name || "Proveedor"
  const q = search.toLowerCase().trim()

  const toggleSort = (tab: TabKey, key: string, defaultDir: SortDir = "desc") => {
    setSortByTab(prev => {
      const curr = prev[tab]
      if (curr.key === key) {
        return { ...prev, [tab]: { key, dir: curr.dir === "asc" ? "desc" : "asc" } }
      }
      return { ...prev, [tab]: { key, dir: defaultDir } }
    })
  }

  const openProduct360 = async (productId?: string | null) => {
    if (!productId) {
      toast.warning("Producto sin ID", "No se encontró el identificador del producto para abrir la Ficha 360°.")
      return
    }
    setSelectedProduct360Id(productId)
    setLoading360(true)
    try {
      const res = await api.products.get360(productId)
      setProduct360Data(res)
    } catch (e: any) {
      toast.error("Error al cargar Ficha 360°", e?.message || "No se pudo obtener el detalle del producto.")
      setSelectedProduct360Id(null)
      setProduct360Data(null)
    } finally {
      setLoading360(false)
    }
  }

  // Datos filtrados y ordenados: Pestaña 1 (Stock Inmovilizado)
  const supItems = useMemo(() => {
    const numericKeys = new Set(["stock", "costo_unitario", "precio_venta", "margen_pct", "valor_total", "valor_venta_potencial"])
    const sort = sortByTab.inmovilizado
    return (valuationData?.items || [])
      .filter((it: any) => (it.supplier_name || "") === supName)
      .filter((it: any) =>
        !q ||
        (it.producto || "").toLowerCase().includes(q) ||
        (it.sku || "").toLowerCase().includes(q) ||
        (it.warehouse_name || "").toLowerCase().includes(q) ||
        (it.categoria || "").toLowerCase().includes(q)
      )
      .sort((a: any, b: any) => compareValues(a[sort.key], b[sort.key], sort.dir, numericKeys.has(sort.key)))
  }, [valuationData, supName, q, sortByTab.inmovilizado])

  // KPIs enriquecidos para Pestaña 1
  const inmovilizadoStats = useMemo(() => {
    let totalCosto = 0
    let totalVenta = 0
    let totalUnits = 0
    const whMap = new Map<string, number>()
    const uniqueSkus = new Set<string>()
    for (const it of supItems) {
      const c = Number(it.valor_total || 0)
      const v = Number(it.valor_venta_potencial || (Number(it.stock || 0) * Number(it.precio_venta || 0)))
      totalCosto += c
      totalVenta += v
      totalUnits += Number(it.stock || 0)
      uniqueSkus.add(it.product_id || it.sku)
      const wh = it.warehouse_name || "Sin depósito"
      whMap.set(wh, (whMap.get(wh) || 0) + c)
    }
    const margenPotencialPct = totalVenta > 0 ? ((totalVenta - totalCosto) / totalVenta) * 100 : 0
    const byWh = Array.from(whMap.entries())
      .map(([name, val]) => ({ name, val, pct: totalCosto > 0 ? (val / totalCosto) * 100 : 0 }))
      .sort((a, b) => b.val - a.val)
    return { totalCosto, totalVenta, totalUnits, uniqueSkus: uniqueSkus.size, margenPotencialPct, byWh }
  }, [supItems])

  // Datos filtrados y ordenados: Pestaña 2 (0 Ventas 30d)
  const zeroSalesAll = useMemo(() => {
    const numericKeys = new Set([
      "stock_total", "costo_unitario", "precio_venta", "margen_pct",
      "valor_inmovilizado", "valor_venta_potencial", "dias_sin_venta",
      "qty_90d", "dias_desde_compra"
    ])
    const sort = sortByTab.sin_ventas_30d
    return (supplierAnalysis?.zero_sales_30d || [])
      .filter((it: any) =>
        (!onlyZeroSalesWithStock || Number(it.stock_total || 0) > 0) &&
        (!q ||
          (it.producto || "").toLowerCase().includes(q) ||
          (it.sku || "").toLowerCase().includes(q) ||
          (it.categoria || "").toLowerCase().includes(q) ||
          (it.depositos_detalle || "").toLowerCase().includes(q))
      )
      .sort((a: any, b: any) => compareValues(a[sort.key], b[sort.key], sort.dir, numericKeys.has(sort.key)))
  }, [supplierAnalysis, onlyZeroSalesWithStock, q, sortByTab.sin_ventas_30d])

  // Datos filtrados y ordenados: Pestaña 3 (Stock Negativo)
  const negStockItems = useMemo(() => {
    const numericKeys = new Set(["stock", "costo_unitario", "valor_deficit", "qty_30d", "stock_positivo_otros", "precio_venta"])
    const sort = sortByTab.stock_negativo
    return (supplierAnalysis?.negative_stock || [])
      .filter((it: any) =>
        !q ||
        (it.producto || "").toLowerCase().includes(q) ||
        (it.sku || "").toLowerCase().includes(q) ||
        (it.warehouse_name || "").toLowerCase().includes(q) ||
        (it.categoria || "").toLowerCase().includes(q)
      )
      .sort((a: any, b: any) => compareValues(a[sort.key], b[sort.key], sort.dir, numericKeys.has(sort.key)))
  }, [supplierAnalysis, q, sortByTab.stock_negativo])

  const negWithOtherStockCount = useMemo(
    () => negStockItems.filter((it: any) => Number(it.stock_positivo_otros || 0) > 0).length,
    [negStockItems]
  )

  const activeCount =
    activeTab === "inmovilizado"
      ? supItems.length
      : activeTab === "sin_ventas_30d"
        ? zeroSalesAll.length
        : negStockItems.length

  // Exportar a Excel (.xlsx)
  const handleExportExcel = () => {
    try {
      setExporting("xlsx")
      const tabLabel =
        activeTab === "inmovilizado"
          ? "Stock_Inmovilizado"
          : activeTab === "sin_ventas_30d"
            ? "0_Ventas_30d"
            : "Stock_Negativo"

      let rows: Record<string, any>[] = []
      if (activeTab === "inmovilizado") {
        rows = supItems.map((it: any) => ({
          SKU: it.sku,
          Descripción: it.producto,
          Categoría: it.categoria || "-",
          Depósito: it.warehouse_name,
          Stock: Number(it.stock || 0),
          Unidad: it.unidad_medida || "UN",
          "Costo Unit.": Math.round(Number(it.costo_unitario || 0)),
          "Precio Venta": Math.round(Number(it.precio_venta || 0)),
          "Margen %": Number(it.margen_pct || 0),
          "Total Valorizado": Math.round(Number(it.valor_total || 0)),
          "Valor Potencial Venta": Math.round(Number(it.valor_venta_potencial || 0)),
        }))
      } else if (activeTab === "sin_ventas_30d") {
        rows = zeroSalesAll.map((it: any) => ({
          SKU: it.sku,
          Descripción: it.producto,
          Categoría: it.categoria || "-",
          Depósitos: it.depositos_detalle || "-",
          "Stock Actual": Number(it.stock_total || 0),
          Unidad: it.unidad_medida || "UN",
          "Costo Unit.": Math.round(Number(it.costo_unitario || 0)),
          "Precio Venta": Math.round(Number(it.precio_venta || 0)),
          "Capital Parado": Math.round(Number(it.valor_inmovilizado || 0)),
          "Ventas 90d": Number(it.qty_90d || 0),
          "Última Compra": it.ultima_compra || "Sin registro",
          "Última Venta": it.ultima_venta || "Nunca",
          "Días sin Venta": it.dias_sin_venta ?? "Sin ventas",
        }))
      } else {
        rows = negStockItems.map((it: any) => ({
          SKU: it.sku,
          Descripción: it.producto,
          Categoría: it.categoria || "-",
          Depósito: it.warehouse_name,
          "Stock Actual": Number(it.stock || 0),
          Unidad: it.unidad_medida || "UN",
          "Stock Otros Depósitos": Number(it.stock_positivo_otros || 0),
          "Costo Unit.": Math.round(Number(it.costo_unitario || 0)),
          "Déficit Valorizado": Math.round(Number(it.valor_deficit || 0)),
          "Ventas 30d": Number(it.qty_30d || 0),
          "Última Venta": it.ultima_venta || "Nunca",
          "Último Movimiento": it.ultimo_mov_fecha ? `${it.ultimo_mov_fecha} (${it.ultimo_mov_tipo})` : "-",
        }))
      }

      const ws = XLSX.utils.json_to_sheet(rows)
      const wb = XLSX.utils.book_new()
      XLSX.utils.book_append_sheet(wb, ws, tabLabel)
      const safeSup = supName.replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 25)
      const dateStr = new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
      XLSX.writeFile(wb, `${safeSup}_${tabLabel}_${dateStr}.xlsx`)
      toast.success("Excel generado", `Se exportaron ${rows.length} registros.`)
    } catch (e: any) {
      toast.error("Error al exportar Excel", e?.message || "No se pudo generar el archivo.")
    } finally {
      setExporting(null)
    }
  }

  // Exportar a PDF (.pdf) en A4 apaisado
  const handleExportPdf = () => {
    try {
      setExporting("pdf")
      const pdf = new jsPDF({ orientation: "landscape", unit: "mm", format: "a4" })
      const pageW = pdf.internal.pageSize.getWidth()
      const pageH = pdf.internal.pageSize.getHeight()
      const margin = 12
      const nowPy = new Date().toLocaleString("es-PY", { timeZone: "America/Asuncion" })

      const tabTitle =
        activeTab === "inmovilizado"
          ? "STOCK INMOVILIZADO POR PROVEEDOR"
          : activeTab === "sin_ventas_30d"
            ? "ARTÍCULOS CON 0 VENTAS (ÚLTIMOS 30 DÍAS)"
            : "ARTÍCULOS CON STOCK NEGATIVO"

      let cols: { header: string; width: number; align?: "left" | "right" }[] = []
      let dataRows: string[][] = []
      let summaryLine = ""

      if (activeTab === "inmovilizado") {
        summaryLine = `Capital al Costo: ${formatPYG(inmovilizadoStats.totalCosto)}  |  Valor Venta Potencial: ${formatPYG(inmovilizadoStats.totalVenta)}  |  SKUs: ${inmovilizadoStats.uniqueSkus}  |  Unidades: ${formatNum(inmovilizadoStats.totalUnits, 1)}`
        cols = [
          { header: "SKU", width: 22 },
          { header: "Descripción", width: 82 },
          { header: "Depósito", width: 42 },
          { header: "Stock", width: 24, align: "right" },
          { header: "Costo Unit.", width: 28, align: "right" },
          { header: "Precio Venta", width: 28, align: "right" },
          { header: "Margen", width: 17, align: "right" },
          { header: "Total Valorizado", width: 30, align: "right" },
        ]
        dataRows = supItems.map((it: any) => [
          String(it.sku || ""),
          String(it.producto || "").slice(0, 44),
          String(it.warehouse_name || "").slice(0, 22),
          `${formatNum(it.stock, Number.isInteger(Number(it.stock)) ? 0 : 1)} ${it.unidad_medida || ""}`,
          formatPYG(it.costo_unitario),
          formatPYG(it.precio_venta || 0),
          `${Number(it.margen_pct || 0).toFixed(1)}%`,
          formatPYG(it.valor_total),
        ])
      } else if (activeTab === "sin_ventas_30d") {
        summaryLine = `Artículos: ${zeroSalesAll.length}  |  Capital Parado: ${formatPYG(supplierAnalysis?.summary?.zero_sales_capital_inmovilizado ?? 0)}  |  Ventana: ${supplierAnalysis?.start_30d || ""} a ${supplierAnalysis?.ref_date || ""}`
        cols = [
          { header: "SKU", width: 20 },
          { header: "Descripción", width: 75 },
          { header: "Depósitos", width: 42 },
          { header: "Stock", width: 22, align: "right" },
          { header: "Costo Unit.", width: 26, align: "right" },
          { header: "Capital Parado", width: 30, align: "right" },
          { header: "Vta 90d", width: 18, align: "right" },
          { header: "Últ. Venta", width: 22, align: "right" },
          { header: "Días", width: 18, align: "right" },
        ]
        dataRows = zeroSalesAll.map((it: any) => [
          String(it.sku || ""),
          String(it.producto || "").slice(0, 40),
          String(it.depositos_detalle || "-").slice(0, 22),
          `${formatNum(it.stock_total, Number.isInteger(Number(it.stock_total)) ? 0 : 1)} ${it.unidad_medida || ""}`,
          formatPYG(it.costo_unitario),
          formatPYG(it.valor_inmovilizado),
          formatNum(it.qty_90d || 0, 0),
          it.ultima_venta || "Nunca",
          it.dias_sin_venta !== null && it.dias_sin_venta !== undefined ? `${it.dias_sin_venta}d` : "S/V",
        ])
      } else {
        summaryLine = `Líneas en Negativo: ${negStockItems.length}  |  Unidades Faltantes: -${formatNum(supplierAnalysis?.summary?.negative_stock_units ?? 0)}  |  Déficit al Costo: ${formatPYG(supplierAnalysis?.summary?.negative_stock_valor_deficit ?? 0)}`
        cols = [
          { header: "SKU", width: 22 },
          { header: "Descripción", width: 76 },
          { header: "Depósito", width: 40 },
          { header: "Stock", width: 24, align: "right" },
          { header: "Otros Dep.", width: 24, align: "right" },
          { header: "Costo Unit.", width: 26, align: "right" },
          { header: "Déficit Valorizado", width: 33, align: "right" },
          { header: "Vta 30d", width: 28, align: "right" },
        ]
        dataRows = negStockItems.map((it: any) => [
          String(it.sku || ""),
          String(it.producto || "").slice(0, 42),
          String(it.warehouse_name || "").slice(0, 22),
          `${formatNum(it.stock, Number.isInteger(Number(it.stock)) ? 0 : 1)} ${it.unidad_medida || ""}`,
          Number(it.stock_positivo_otros || 0) > 0 ? `+${formatNum(it.stock_positivo_otros, 1)}` : "-",
          formatPYG(it.costo_unitario),
          formatPYG(it.valor_deficit),
          formatNum(it.qty_30d || 0, 0),
        ])
      }

      const drawHeader = (yStart: number) => {
        pdf.setFillColor(15, 23, 42)
        pdf.rect(margin, yStart, pageW - margin * 2, 16, "F")
        pdf.setTextColor(255, 255, 255)
        pdf.setFont("helvetica", "bold")
        pdf.setFontSize(11)
        pdf.text(`EXTRA SUPERMERCADO — ${tabTitle}`, margin + 4, yStart + 6.5)
        pdf.setFont("helvetica", "normal")
        pdf.setFontSize(8.5)
        pdf.text(`Proveedor: ${supName}`, margin + 4, yStart + 12.5)
        pdf.text(`Generado: ${nowPy}`, pageW - margin - 4, yStart + 6.5, { align: "right" })
        pdf.text(`Total registros: ${dataRows.length}`, pageW - margin - 4, yStart + 12.5, { align: "right" })

        pdf.setFillColor(248, 250, 252)
        pdf.rect(margin, yStart + 17, pageW - margin * 2, 7.5, "F")
        pdf.setTextColor(51, 65, 85)
        pdf.setFont("helvetica", "bold")
        pdf.setFontSize(8)
        pdf.text(summaryLine, margin + 4, yStart + 22)

        // Cabecera de tabla
        const thY = yStart + 26
        pdf.setFillColor(226, 232, 240)
        pdf.rect(margin, thY, pageW - margin * 2, 7, "F")
        pdf.setTextColor(30, 41, 59)
        pdf.setFontSize(7.5)
        let x = margin + 2
        for (const c of cols) {
          if (c.align === "right") {
            pdf.text(c.header, x + c.width - 2, thY + 4.8, { align: "right" })
          } else {
            pdf.text(c.header, x, thY + 4.8)
          }
          x += c.width
        }
        return thY + 7
      }

      let y = drawHeader(10)
      const rowH = 6.2
      pdf.setFont("helvetica", "normal")
      pdf.setFontSize(7.5)

      dataRows.forEach((row, idx) => {
        if (y + rowH > pageH - 12) {
          pdf.addPage()
          y = drawHeader(10)
          pdf.setFont("helvetica", "normal")
          pdf.setFontSize(7.5)
        }
        if (idx % 2 === 1) {
          pdf.setFillColor(248, 250, 252)
          pdf.rect(margin, y, pageW - margin * 2, rowH, "F")
        }
        pdf.setTextColor(15, 23, 42)
        let x = margin + 2
        row.forEach((cell, cIdx) => {
          const c = cols[cIdx]
          if (c.align === "right") {
            pdf.text(cell, x + c.width - 2, y + 4.3, { align: "right" })
          } else {
            pdf.text(cell, x, y + 4.3)
          }
          x += c.width
        })
        y += rowH
      })

      const totalPages = pdf.getNumberOfPages()
      for (let p = 1; p <= totalPages; p++) {
        pdf.setPage(p)
        pdf.setFontSize(7.5)
        pdf.setTextColor(100, 116, 139)
        pdf.text(`InteliMarket ERP — Análisis de Inventario por Proveedor`, margin, pageH - 5)
        pdf.text(`Página ${p} de ${totalPages}`, pageW - margin, pageH - 5, { align: "right" })
      }

      const safeSup = supName.replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 25)
      const dateStr = new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
      pdf.save(`${safeSup}_${activeTab}_${dateStr}.pdf`)
      toast.success("PDF generado", `Se exportaron ${dataRows.length} registros.`)
    } catch (e: any) {
      toast.error("Error al exportar PDF", e?.message || "No se pudo generar el PDF.")
    } finally {
      setExporting(null)
    }
  }

  // Helper para encabezado ordenable
  const SortTh = ({
    tab,
    sortKey,
    label,
    align = "left",
    defaultDir = "desc",
  }: {
    tab: TabKey
    sortKey: string
    label: string
    align?: "left" | "right"
    defaultDir?: SortDir
  }) => {
    const curr = sortByTab[tab]
    const isActive = curr.key === sortKey
    return (
      <th
        onClick={() => toggleSort(tab, sortKey, defaultDir)}
        className={`py-2.5 px-3 cursor-pointer select-none group transition hover:bg-slate-100 dark:hover:bg-slate-800 ${
          align === "right" ? "text-right" : "text-left"
        } ${isActive ? "text-indigo-600 dark:text-indigo-400" : ""}`}
        title={`Ordenar por ${label}`}
      >
        <span className={`inline-flex items-center gap-1 ${align === "right" ? "justify-end" : ""}`}>
          <span>{label}</span>
          {isActive ? (
            curr.dir === "asc" ? <ArrowUp className="w-3 h-3 shrink-0" /> : <ArrowDown className="w-3 h-3 shrink-0" />
          ) : (
            <ArrowUpDown className="w-3 h-3 shrink-0 opacity-30 group-hover:opacity-80" />
          )}
        </span>
      </th>
    )
  }

  return createPortal(
    <>
      <div className="fixed inset-0 z-[110] bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4" onClick={onClose}>
        <div
          className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 w-full max-w-6xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl"
          onClick={e => e.stopPropagation()}
        >
          {/* Cabecera fija */}
          <div className="shrink-0 px-6 py-4 border-b border-slate-100 dark:border-slate-800 space-y-3">
            <div className="flex items-start justify-between gap-4">
              <div>
                <div className="flex items-center gap-2 flex-wrap">
                  <h3 className="text-base font-black text-slate-900 dark:text-white">{supName}</h3>
                  <span className="text-[11px] font-mono font-bold text-emerald-700 bg-emerald-50 dark:bg-emerald-950 dark:text-emerald-300 px-2 py-0.5 rounded-md">
                    {supplierCard.percentage}% del stock
                  </span>
                </div>
                <p className="text-xs text-slate-400 mt-0.5">
                  Capital inmovilizado: <strong className="text-emerald-600 dark:text-emerald-400">{formatPYG(supplierCard.total_value)}</strong> · {supplierCard.total_products} SKUs · {Number(supplierCard.total_units || 0).toLocaleString("es-PY")} unidades
                </p>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={handleExportExcel}
                  disabled={exporting !== null || activeCount === 0}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border border-emerald-200 dark:bg-emerald-950/50 dark:hover:bg-emerald-900/60 dark:text-emerald-300 dark:border-emerald-800 disabled:opacity-40 transition"
                  title="Exportar lista actual a Excel"
                >
                  {exporting === "xlsx" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileSpreadsheet className="w-3.5 h-3.5" />}
                  <span>Excel</span>
                </button>
                <button
                  type="button"
                  onClick={handleExportPdf}
                  disabled={exporting !== null || activeCount === 0}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 dark:bg-rose-950/50 dark:hover:bg-rose-900/60 dark:text-rose-300 dark:border-rose-800 disabled:opacity-40 transition"
                  title="Exportar informe PDF A4"
                >
                  {exporting === "pdf" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}
                  <span>PDF</span>
                </button>
                <button type="button" onClick={onClose} className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500 ml-1">
                  <X className="w-5 h-5" />
                </button>
              </div>
            </div>

            {/* Pestañas de análisis objetivo */}
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => setActiveTab("inmovilizado")}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition flex items-center gap-1.5 ${
                  activeTab === "inmovilizado"
                    ? "bg-emerald-600 text-white border-emerald-600 shadow-xs"
                    : "bg-slate-50 dark:bg-slate-800/70 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-emerald-400"
                }`}
              >
                <span>Stock Inmovilizado</span>
                <span className={`px-1.5 py-0.5 rounded text-[10px] font-mono ${activeTab === "inmovilizado" ? "bg-white/20 text-white" : "bg-slate-200 dark:bg-slate-700"}`}>
                  {supItems.length}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("sin_ventas_30d")}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition flex items-center gap-1.5 ${
                  activeTab === "sin_ventas_30d"
                    ? "bg-amber-600 text-white border-amber-600 shadow-xs"
                    : "bg-slate-50 dark:bg-slate-800/70 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-amber-400"
                }`}
              >
                <span>0 Ventas (Últimos 30 días)</span>
                <span className={`px-1.5 py-0.5 rounded text-[10px] font-mono ${activeTab === "sin_ventas_30d" ? "bg-white/20 text-white" : "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300"}`}>
                  {loadingSupplierAnalysis ? "..." : (supplierAnalysis?.summary?.zero_sales_with_stock_count ?? 0)}
                </span>
              </button>

              <button
                type="button"
                onClick={() => setActiveTab("stock_negativo")}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition flex items-center gap-1.5 ${
                  activeTab === "stock_negativo"
                    ? "bg-rose-600 text-white border-rose-600 shadow-xs"
                    : "bg-slate-50 dark:bg-slate-800/70 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-slate-700 hover:border-rose-400"
                }`}
              >
                <span>Stock Negativo</span>
                <span className={`px-1.5 py-0.5 rounded text-[10px] font-mono ${activeTab === "stock_negativo" ? "bg-white/20 text-white" : "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300"}`}>
                  {loadingSupplierAnalysis ? "..." : (supplierAnalysis?.summary?.negative_stock_count ?? 0)}
                </span>
              </button>
            </div>
          </div>

          {/* Cuerpo scrolleable */}
          <div className="flex-1 overflow-y-auto p-6 space-y-4">
            <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center">
              <div className="relative flex-1">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
                <input
                  type="text"
                  placeholder="Buscar SKU, producto, categoría o depósito de este proveedor..."
                  className="input-field pl-9 w-full text-xs"
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                />
              </div>
              {activeTab === "sin_ventas_30d" && (
                <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600 dark:text-slate-300 cursor-pointer shrink-0">
                  <input
                    type="checkbox"
                    checked={onlyZeroSalesWithStock}
                    onChange={e => setOnlyZeroSalesWithStock(e.target.checked)}
                    className="rounded text-amber-600"
                  />
                  <span>Solo con stock &gt; 0 ({supplierAnalysis?.summary?.zero_sales_with_stock_count ?? 0} / {supplierAnalysis?.summary?.zero_sales_count ?? 0})</span>
                </label>
              )}
            </div>

            {/* KPIs enriquecidos por pestaña */}
            {activeTab === "inmovilizado" && (
              <div className="space-y-2.5">
                <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                  <div className="p-3 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900/60">
                    <span className="text-[10px] font-bold uppercase text-emerald-700 dark:text-emerald-400 flex items-center gap-1">
                      <DollarSign className="w-3 h-3" /> Capital al Costo
                    </span>
                    <span className="text-lg font-black font-mono text-emerald-800 dark:text-emerald-300 block mt-0.5">
                      {formatPYG(inmovilizadoStats.totalCosto)}
                    </span>
                  </div>
                  <div className="p-3 rounded-xl bg-indigo-50/70 dark:bg-indigo-950/30 border border-indigo-200 dark:border-indigo-900/60">
                    <span className="text-[10px] font-bold uppercase text-indigo-700 dark:text-indigo-400 flex items-center gap-1">
                      <ShoppingBag className="w-3 h-3" /> Valor Potencial Venta
                    </span>
                    <span className="text-lg font-black font-mono text-indigo-800 dark:text-indigo-300 block mt-0.5">
                      {formatPYG(inmovilizadoStats.totalVenta)}
                    </span>
                  </div>
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700">
                    <span className="text-[10px] font-bold uppercase text-slate-400 flex items-center gap-1">
                      <Package className="w-3 h-3" /> SKUs / Unidades
                    </span>
                    <span className="text-lg font-black font-mono text-slate-900 dark:text-white block mt-0.5">
                      {inmovilizadoStats.uniqueSkus} <span className="text-xs font-semibold text-slate-400">({formatNum(inmovilizadoStats.totalUnits, 1)} u.)</span>
                    </span>
                  </div>
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700">
                    <span className="text-[10px] font-bold uppercase text-slate-400 block">Margen Bruto Promedio</span>
                    <span className="text-lg font-black font-mono text-slate-900 dark:text-white block mt-0.5">
                      {inmovilizadoStats.margenPotencialPct.toFixed(1)}%
                    </span>
                  </div>
                </div>

                {inmovilizadoStats.byWh.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2 text-[11px]">
                    <span className="text-slate-400 font-bold uppercase text-[10px] flex items-center gap-1">
                      <Warehouse className="w-3 h-3" /> Por Depósito:
                    </span>
                    {inmovilizadoStats.byWh.map(w => (
                      <span
                        key={w.name}
                        className="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono"
                      >
                        <strong className="font-sans">{w.name}:</strong> {formatPYG(w.val)} ({w.pct.toFixed(1)}%)
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}

            {activeTab === "sin_ventas_30d" && supplierAnalysis && (
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                <div className="p-3 rounded-xl bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900/60">
                  <span className="text-[10px] font-bold uppercase text-amber-700 dark:text-amber-400 block">SKUs con Stock y 0 Ventas</span>
                  <span className="text-lg font-black font-mono text-amber-800 dark:text-amber-300">
                    {supplierAnalysis.summary?.zero_sales_with_stock_count ?? 0} artículos
                  </span>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700">
                  <span className="text-[10px] font-bold uppercase text-slate-400 block">Capital Parado al Costo</span>
                  <span className="text-lg font-black font-mono text-slate-900 dark:text-white">
                    {formatPYG(supplierAnalysis.summary?.zero_sales_capital_inmovilizado ?? 0)}
                  </span>
                </div>
                <div className="p-3 rounded-xl bg-indigo-50/60 dark:bg-indigo-950/20 border border-indigo-200/70 dark:border-indigo-900/50">
                  <span className="text-[10px] font-bold uppercase text-indigo-600 dark:text-indigo-400 block">Valor Potencial a Venta</span>
                  <span className="text-lg font-black font-mono text-indigo-700 dark:text-indigo-300">
                    {formatPYG(supplierAnalysis.summary?.zero_sales_valor_venta_potencial ?? 0)}
                  </span>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700">
                  <span className="text-[10px] font-bold uppercase text-slate-400 flex items-center gap-1">
                    <Clock className="w-3 h-3" /> Ventana Evaluada (Asunción)
                  </span>
                  <span className="text-xs font-mono font-bold text-slate-700 dark:text-slate-200 block mt-1">
                    {supplierAnalysis.start_30d} → {supplierAnalysis.ref_date}
                  </span>
                </div>
              </div>
            )}

            {activeTab === "stock_negativo" && supplierAnalysis && (
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
                <div className="p-3 rounded-xl bg-rose-50/70 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900/60">
                  <span className="text-[10px] font-bold uppercase text-rose-700 dark:text-rose-400 flex items-center gap-1">
                    <AlertTriangle className="w-3 h-3" /> Líneas en Negativo
                  </span>
                  <span className="text-lg font-black font-mono text-rose-700 dark:text-rose-300">
                    {supplierAnalysis.summary?.negative_stock_count ?? 0} registros
                  </span>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700">
                  <span className="text-[10px] font-bold uppercase text-slate-400 block">Unidades Faltantes</span>
                  <span className="text-lg font-black font-mono text-slate-900 dark:text-white">
                    -{Number(supplierAnalysis.summary?.negative_stock_units ?? 0).toLocaleString("es-PY")}
                  </span>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700">
                  <span className="text-[10px] font-bold uppercase text-slate-400 flex items-center gap-1">
                    <TrendingDown className="w-3 h-3" /> Déficit Valorizado al Costo
                  </span>
                  <span className="text-lg font-black font-mono text-rose-600 dark:text-rose-400">
                    {formatPYG(supplierAnalysis.summary?.negative_stock_valor_deficit ?? 0)}
                  </span>
                </div>
                <div className="p-3 rounded-xl bg-amber-50/60 dark:bg-amber-950/20 border border-amber-200/70 dark:border-amber-900/50">
                  <span className="text-[10px] font-bold uppercase text-amber-700 dark:text-amber-400 flex items-center gap-1">
                    <ArrowRightLeft className="w-3 h-3" /> Con Stock en Otro Depósito
                  </span>
                  <span className="text-lg font-black font-mono text-amber-800 dark:text-amber-300">
                    {negWithOtherStockCount} artículos
                  </span>
                </div>
              </div>
            )}

            {/* Tablas */}
            {activeTab === "inmovilizado" ? (
              <div className="overflow-x-auto border border-slate-200 dark:border-slate-800 rounded-xl">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 dark:bg-slate-800/60 text-slate-500 uppercase text-[10px] font-bold">
                    <tr>
                      <SortTh tab="inmovilizado" sortKey="sku" label="SKU" defaultDir="asc" />
                      <SortTh tab="inmovilizado" sortKey="producto" label="Descripción" defaultDir="asc" />
                      <SortTh tab="inmovilizado" sortKey="warehouse_name" label="Depósito" defaultDir="asc" />
                      <SortTh tab="inmovilizado" sortKey="stock" label="Stock" align="right" />
                      <SortTh tab="inmovilizado" sortKey="costo_unitario" label="Costo Unit." align="right" />
                      <SortTh tab="inmovilizado" sortKey="precio_venta" label="Precio Venta" align="right" />
                      <SortTh tab="inmovilizado" sortKey="margen_pct" label="Margen" align="right" />
                      <SortTh tab="inmovilizado" sortKey="valor_total" label="Total Valorizado" align="right" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {supItems.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="py-8 text-center text-slate-400">No se encontraron artículos para este filtro.</td>
                      </tr>
                    ) : supItems.map((it: any, idx: number) => (
                      <tr
                        key={`${it.product_id}-${it.warehouse_id}-${idx}`}
                        onClick={() => openProduct360(it.product_id)}
                        className="hover:bg-indigo-50/50 dark:hover:bg-indigo-950/20 cursor-pointer group transition-colors"
                        title="Clic para abrir Ficha 360° del producto"
                      >
                        <td className="py-2 px-3 font-mono font-bold text-slate-600 dark:text-slate-300 whitespace-nowrap">{it.sku}</td>
                        <td className="py-2 px-3">
                          <div className="flex items-center gap-1.5">
                            <span className="font-semibold text-slate-900 dark:text-white group-hover:text-indigo-600 dark:group-hover:text-indigo-400">
                              {it.producto}
                            </span>
                            <Eye className="w-3.5 h-3.5 text-indigo-500 opacity-0 group-hover:opacity-100 shrink-0 transition-opacity" />
                          </div>
                          {it.categoria && <span className="text-[10px] text-slate-400 block">{it.categoria}</span>}
                        </td>
                        <td className="py-2 px-3 text-slate-500 text-[11px]">{it.warehouse_name}</td>
                        <td className="py-2 px-3 text-right font-mono font-bold whitespace-nowrap">{it.stock} {it.unidad_medida}</td>
                        <td className="py-2 px-3 text-right font-mono whitespace-nowrap">{formatPYG(it.costo_unitario)}</td>
                        <td className="py-2 px-3 text-right font-mono text-slate-600 dark:text-slate-300 whitespace-nowrap">
                          {Number(it.precio_venta || 0) > 0 ? formatPYG(it.precio_venta) : "-"}
                        </td>
                        <td className="py-2 px-3 text-right font-mono whitespace-nowrap">
                          <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
                            Number(it.margen_pct || 0) >= 25
                              ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                              : Number(it.margen_pct || 0) > 0
                                ? "bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300"
                                : "bg-slate-100 text-slate-500 dark:bg-slate-800"
                          }`}>
                            {Number(it.margen_pct || 0).toFixed(1)}%
                          </span>
                        </td>
                        <td className="py-2 px-3 text-right font-mono font-black text-emerald-600 dark:text-emerald-400 whitespace-nowrap">{formatPYG(it.valor_total)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : loadingSupplierAnalysis ? (
              <div className="flex justify-center py-12">
                <Loader2 className="w-6 h-6 animate-spin text-indigo-500" />
              </div>
            ) : activeTab === "sin_ventas_30d" ? (
              <div className="overflow-x-auto border border-slate-200 dark:border-slate-800 rounded-xl">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 dark:bg-slate-800/60 text-slate-500 uppercase text-[10px] font-bold">
                    <tr>
                      <SortTh tab="sin_ventas_30d" sortKey="sku" label="SKU" defaultDir="asc" />
                      <SortTh tab="sin_ventas_30d" sortKey="producto" label="Descripción" defaultDir="asc" />
                      <SortTh tab="sin_ventas_30d" sortKey="stock_total" label="Stock Actual" align="right" />
                      <SortTh tab="sin_ventas_30d" sortKey="costo_unitario" label="Costo Unit." align="right" />
                      <SortTh tab="sin_ventas_30d" sortKey="precio_venta" label="Precio Venta" align="right" />
                      <SortTh tab="sin_ventas_30d" sortKey="valor_inmovilizado" label="Capital Parado" align="right" />
                      <SortTh tab="sin_ventas_30d" sortKey="qty_90d" label="Vta 90d" align="right" />
                      <SortTh tab="sin_ventas_30d" sortKey="ultima_compra" label="Últ. Compra" align="right" />
                      <SortTh tab="sin_ventas_30d" sortKey="ultima_venta" label="Últ. Venta" align="right" />
                      <SortTh tab="sin_ventas_30d" sortKey="dias_sin_venta" label="Días s/ Venta" align="right" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {zeroSalesAll.length === 0 ? (
                      <tr>
                        <td colSpan={10} className="py-8 text-center text-slate-400">No hay productos con 0 ventas en los últimos 30 días bajo este filtro.</td>
                      </tr>
                    ) : zeroSalesAll.map((it: any) => (
                      <tr
                        key={it.product_id}
                        onClick={() => openProduct360(it.product_id)}
                        className="hover:bg-amber-50/50 dark:hover:bg-amber-950/20 cursor-pointer group transition-colors"
                        title="Clic para abrir Ficha 360° del producto"
                      >
                        <td className="py-2 px-3 font-mono font-bold text-slate-600 dark:text-slate-300 whitespace-nowrap">{it.sku}</td>
                        <td className="py-2 px-3">
                          <div className="flex items-center gap-1.5">
                            <span className="font-semibold text-slate-900 dark:text-white group-hover:text-indigo-600 dark:group-hover:text-indigo-400">
                              {it.producto}
                            </span>
                            <Eye className="w-3.5 h-3.5 text-indigo-500 opacity-0 group-hover:opacity-100 shrink-0 transition-opacity" />
                          </div>
                          {it.depositos_detalle && (
                            <span className="text-[10px] text-slate-400 block truncate max-w-[260px]" title={it.depositos_detalle}>
                              {it.depositos_detalle}
                            </span>
                          )}
                        </td>
                        <td className="py-2 px-3 text-right font-mono font-bold whitespace-nowrap">{it.stock_total} {it.unidad_medida}</td>
                        <td className="py-2 px-3 text-right font-mono whitespace-nowrap">{formatPYG(it.costo_unitario)}</td>
                        <td className="py-2 px-3 text-right font-mono text-slate-600 dark:text-slate-300 whitespace-nowrap">
                          {Number(it.precio_venta || 0) > 0 ? formatPYG(it.precio_venta) : "-"}
                        </td>
                        <td className="py-2 px-3 text-right font-mono font-black text-amber-600 dark:text-amber-400 whitespace-nowrap">{formatPYG(it.valor_inmovilizado)}</td>
                        <td className="py-2 px-3 text-right font-mono text-slate-600 dark:text-slate-300 whitespace-nowrap">
                          {Number(it.qty_90d || 0) > 0 ? formatNum(it.qty_90d, 0) : <span className="text-slate-300 dark:text-slate-600">0</span>}
                        </td>
                        <td className="py-2 px-3 text-right font-mono text-slate-500 whitespace-nowrap">
                          {it.ultima_compra ? (
                            <span title={it.dias_desde_compra !== null ? `Comprado hace ${it.dias_desde_compra} días` : ""}>
                              {it.ultima_compra}
                            </span>
                          ) : "-"}
                        </td>
                        <td className="py-2 px-3 text-right font-mono text-slate-500 whitespace-nowrap">{formatDateShort(it.ultima_venta)}</td>
                        <td className="py-2 px-3 text-right font-mono font-bold whitespace-nowrap">
                          {it.dias_sin_venta !== null && it.dias_sin_venta !== undefined ? (
                            <span className={`px-2 py-0.5 rounded-full text-[10px] ${
                              it.dias_sin_venta > 90
                                ? "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300"
                                : "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
                            }`}>
                              {it.dias_sin_venta}d
                            </span>
                          ) : (
                            <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400 text-[10px]">
                              Sin ventas
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="overflow-x-auto border border-slate-200 dark:border-slate-800 rounded-xl">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 dark:bg-slate-800/60 text-slate-500 uppercase text-[10px] font-bold">
                    <tr>
                      <SortTh tab="stock_negativo" sortKey="sku" label="SKU" defaultDir="asc" />
                      <SortTh tab="stock_negativo" sortKey="producto" label="Descripción" defaultDir="asc" />
                      <SortTh tab="stock_negativo" sortKey="warehouse_name" label="Depósito" defaultDir="asc" />
                      <SortTh tab="stock_negativo" sortKey="stock" label="Stock Actual" align="right" defaultDir="asc" />
                      <SortTh tab="stock_negativo" sortKey="stock_positivo_otros" label="Otros Dep." align="right" />
                      <SortTh tab="stock_negativo" sortKey="costo_unitario" label="Costo Unit." align="right" />
                      <SortTh tab="stock_negativo" sortKey="valor_deficit" label="Déficit Valorizado" align="right" />
                      <SortTh tab="stock_negativo" sortKey="qty_30d" label="Vta 30d" align="right" />
                      <SortTh tab="stock_negativo" sortKey="ultimo_mov_fecha" label="Últ. Mov." align="right" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {negStockItems.length === 0 ? (
                      <tr>
                        <td colSpan={9} className="py-8 text-center text-emerald-600 dark:text-emerald-400 font-semibold">
                          ¡Excelente! Este proveedor no tiene artículos en stock negativo.
                        </td>
                      </tr>
                    ) : negStockItems.map((it: any, idx: number) => (
                      <tr
                        key={`${it.product_id}-${idx}`}
                        onClick={() => openProduct360(it.product_id)}
                        className="hover:bg-rose-50/50 dark:hover:bg-rose-950/20 cursor-pointer group transition-colors"
                        title="Clic para abrir Ficha 360° del producto"
                      >
                        <td className="py-2 px-3 font-mono font-bold text-slate-600 dark:text-slate-300 whitespace-nowrap">{it.sku}</td>
                        <td className="py-2 px-3">
                          <div className="flex items-center gap-1.5">
                            <span className="font-semibold text-slate-900 dark:text-white group-hover:text-indigo-600 dark:group-hover:text-indigo-400">
                              {it.producto}
                            </span>
                            <Eye className="w-3.5 h-3.5 text-indigo-500 opacity-0 group-hover:opacity-100 shrink-0 transition-opacity" />
                          </div>
                          {it.categoria && <span className="text-[10px] text-slate-400 block">{it.categoria}</span>}
                        </td>
                        <td className="py-2 px-3 text-slate-500 text-[11px]">{it.warehouse_name}</td>
                        <td className="py-2 px-3 text-right font-mono font-black text-rose-600 dark:text-rose-400 whitespace-nowrap">{it.stock} {it.unidad_medida}</td>
                        <td className="py-2 px-3 text-right font-mono whitespace-nowrap">
                          {Number(it.stock_positivo_otros || 0) > 0 ? (
                            <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 text-[10px] font-bold">
                              +{formatNum(it.stock_positivo_otros, 1)}
                            </span>
                          ) : (
                            <span className="text-slate-300 dark:text-slate-600">-</span>
                          )}
                        </td>
                        <td className="py-2 px-3 text-right font-mono whitespace-nowrap">{formatPYG(it.costo_unitario)}</td>
                        <td className="py-2 px-3 text-right font-mono font-black text-rose-600 dark:text-rose-400 whitespace-nowrap">{formatPYG(it.valor_deficit)}</td>
                        <td className="py-2 px-3 text-right font-mono text-slate-600 dark:text-slate-300 whitespace-nowrap">
                          {Number(it.qty_30d || 0) > 0 ? formatNum(it.qty_30d, 0) : "0"}
                        </td>
                        <td className="py-2 px-3 text-right font-mono text-slate-500 whitespace-nowrap text-[11px]">
                          {it.ultimo_mov_fecha ? (
                            <span title={it.ultimo_mov_tipo || ""}>
                              {it.ultimo_mov_fecha}
                            </span>
                          ) : "-"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Pie fijo */}
          <div className="shrink-0 px-6 py-3 border-t border-slate-100 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex items-center justify-between gap-4">
            <span className="text-xs text-slate-500">
              {activeCount} artículos mostrados · <span className="text-indigo-600 dark:text-indigo-400 font-semibold">Clic en cualquier producto para abrir Ficha 360°</span>
            </span>
            <button type="button" onClick={onClose} className="btn-outline text-xs py-1.5 px-4">Cerrar</button>
          </div>
        </div>
      </div>

      {/* Modal Ficha 360° del Producto */}
      {selectedProduct360Id && product360Data && !loading360 && (
        <Product360Modal
          data={product360Data}
          onClose={() => {
            setSelectedProduct360Id(null)
            setProduct360Data(null)
          }}
        />
      )}
      {selectedProduct360Id && loading360 && (
        <div className="fixed inset-0 z-[9999] bg-slate-950/70 backdrop-blur-sm flex items-center justify-center">
          <div className="bg-white dark:bg-slate-900 rounded-2xl p-8 flex flex-col items-center gap-3 shadow-2xl">
            <Loader2 className="w-8 h-8 text-indigo-500 animate-spin" />
            <p className="text-sm font-bold text-slate-600 dark:text-slate-300">Cargando Ficha 360°...</p>
          </div>
        </div>
      )}
    </>,
    document.body
  )
}
