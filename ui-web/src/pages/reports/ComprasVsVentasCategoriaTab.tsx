import React, { useState, useEffect, useMemo } from "react"
import {
  FileText,
  FileSpreadsheet,
  Search,
  Loader2,
  Package,
  ShoppingCart,
  TrendingUp,
  Layers,
  Check,
  X,
  Boxes,
  Percent,
  Sparkles,
} from "lucide-react"
import { api } from "../../api"
import { formatPYG } from "../../utils/format"
import { useToast } from "../../hooks/useToast"

interface ComprasVsVentasCategoriaTabProps {
  fechaDesde: string
  fechaHasta: string
}

interface CategoryItem {
  id: string
  nombre: string
  activo?: boolean
}

const fmtQty = (n: number) =>
  new Intl.NumberFormat("es-PY", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  }).format(n || 0)

export default function ComprasVsVentasCategoriaTab({
  fechaDesde,
  fechaHasta,
}: ComprasVsVentasCategoriaTabProps) {
  const toast = useToast()
  const [categories, setCategories] = useState<CategoryItem[]>([])
  const [selectedCatIds, setSelectedCatIds] = useState<string[]>([])
  const [includeUncategorized, setIncludeUncategorized] = useState(false)
  const [catFilterText, setCatFilterText] = useState("")
  const [productSearch, setProductSearch] = useState("")
  const [tableFilter, setTableFilter] = useState("")
  const [onlyWithMovement, setOnlyWithMovement] = useState(true)
  const [showAllRows, setShowAllRows] = useState(false)

  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(false)
  const [loadingCats, setLoadingCats] = useState(false)
  const [downloadingPdf, setDownloadingPdf] = useState(false)
  const [downloadingXlsx, setDownloadingXlsx] = useState(false)
  const [catPickerOpen, setCatPickerOpen] = useState(false)

  useEffect(() => {
    const loadCats = async () => {
      try {
        setLoadingCats(true)
        const list = await api.categories.list()
        const sorted = [...(list || [])].sort((a, b) =>
          (a.nombre || "").localeCompare(b.nombre || "", "es")
        )
        setCategories(sorted)

        // Pre-seleccionar CARNES si existe para dar una vista útil inmediata
        const defaultCarnes = sorted
          .filter((c) => {
            const up = (c.nombre || "").trim().toUpperCase()
            return up === "CARNES" || up === "POLLOS" || up === "CARNICERIA"
          })
          .map((c) => c.id)
        if (defaultCarnes.length > 0) {
          setSelectedCatIds(defaultCarnes)
        }
      } catch (err: any) {
        console.error("Error cargando categorías:", err)
        toast.error("Error", "No se pudieron cargar las categorías")
      } finally {
        setLoadingCats(false)
      }
    }
    loadCats()
  }, [])

  const buildParams = () => ({
    category_ids: selectedCatIds.length > 0 ? selectedCatIds.join(",") : undefined,
    include_uncategorized: includeUncategorized,
    search: productSearch.trim() || undefined,
    fecha_desde: fechaDesde || undefined,
    fecha_hasta: fechaHasta || undefined,
  })

  const fetchReport = async () => {
    if (selectedCatIds.length === 0 && !includeUncategorized && !productSearch.trim()) {
      setData(null)
      return
    }
    try {
      setLoading(true)
      const res = await api.reports.purchasesVsSalesByCategory(buildParams())
      setData(res)
      setShowAllRows(false)
    } catch (err: any) {
      console.error("Error cargando reporte por categoría:", err)
      toast.error("Error al cargar reporte", err?.message || "No se pudo obtener el informe")
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchReport()
  }, [fechaDesde, fechaHasta, selectedCatIds, includeUncategorized])

  const filteredCategories = useMemo(() => {
    const q = catFilterText.trim().toLowerCase()
    if (!q) return categories
    return categories.filter((c) => (c.nombre || "").toLowerCase().includes(q))
  }, [categories, catFilterText])

  const selectedCatObjects = useMemo(
    () => categories.filter((c) => selectedCatIds.includes(c.id)),
    [categories, selectedCatIds]
  )

  const toggleCategory = (id: string) => {
    setSelectedCatIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    )
  }

  const selectCarnesPreset = () => {
    const ids = categories
      .filter((c) => {
        const up = (c.nombre || "").trim().toUpperCase()
        return (
          up === "CARNES" ||
          up === "POLLOS" ||
          up === "CARNICERIA" ||
          up.includes("CARNICER")
        )
      })
      .map((c) => c.id)
    setSelectedCatIds(ids)
    setIncludeUncategorized(false)
    setCatPickerOpen(false)
  }

  const handleExportPdf = async () => {
    try {
      setDownloadingPdf(true)
      await api.reports.downloadPurchasesVsSalesByCategoryPdf(buildParams())
      toast.success("PDF Descargado", "Informe de Compras vs. Ventas por Categoría generado.")
    } catch (err: any) {
      toast.error("Error al exportar PDF", err?.message || "No se pudo generar el PDF")
    } finally {
      setDownloadingPdf(false)
    }
  }

  const handleExportXlsx = async () => {
    try {
      setDownloadingXlsx(true)
      await api.reports.downloadPurchasesVsSalesByCategoryXlsx(buildParams())
      toast.success("Excel Descargado", "Planilla de Compras vs. Ventas por Categoría generada.")
    } catch (err: any) {
      toast.error("Error al exportar Excel", err?.message || "No se pudo generar el Excel")
    } finally {
      setDownloadingXlsx(false)
    }
  }

  const displayedProducts = useMemo(() => {
    const list = data?.productos || []
    const q = tableFilter.trim().toLowerCase()
    return list.filter((p: any) => {
      if (onlyWithMovement && p.qty_comprada <= 0 && p.monto_comprado <= 0 && p.qty_vendida <= 0 && p.monto_vendido <= 0) {
        return false
      }
      if (!q) return true
      return (
        (p.nombre || "").toLowerCase().includes(q) ||
        (p.sku || "").toLowerCase().includes(q) ||
        (p.categoria || "").toLowerCase().includes(q)
      )
    })
  }, [data, tableFilter, onlyWithMovement])

  const visibleProducts = showAllRows ? displayedProducts : displayedProducts.slice(0, 100)
  const resumen = data?.resumen || {}

  return (
    <div className="space-y-5">
      {/* Panel de Filtros y Multi-Selección de Categorías */}
      <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-black text-slate-900 dark:text-white flex items-center gap-2">
              <Layers className="w-4 h-4 text-blue-600" />
              Compras vs. Ventas por Categoría / Línea
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Seleccioná una o varias categorías para consolidar líneas dispersas (ej. CARNES + POLLOS + CARNICERIA).
            </p>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={handleExportXlsx}
              disabled={downloadingXlsx || loading || !data}
              className="flex items-center gap-1.5 px-3 py-2 text-xs font-bold rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white transition disabled:opacity-50 cursor-pointer"
            >
              {downloadingXlsx ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileSpreadsheet className="w-3.5 h-3.5" />}
              Excel
            </button>
            <button
              onClick={handleExportPdf}
              disabled={downloadingPdf || loading || !data}
              className="flex items-center gap-1.5 px-3 py-2 text-xs font-bold rounded-xl bg-rose-600 hover:bg-rose-700 text-white transition disabled:opacity-50 cursor-pointer"
            >
              {downloadingPdf ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5" />}
              PDF
            </button>
          </div>
        </div>

        {/* Controles de Selección */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 items-start">
          <div className="lg:col-span-6 relative">
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Categorías incluidas ({selectedCatIds.length})
            </label>
            <button
              type="button"
              onClick={() => setCatPickerOpen((v) => !v)}
              className="w-full flex items-center justify-between px-3.5 py-2.5 text-xs font-semibold rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-800 dark:text-slate-100 hover:border-blue-500 transition cursor-pointer"
            >
              <span className="truncate">
                {loadingCats
                  ? "Cargando categorías..."
                  : selectedCatIds.length === 0
                  ? "Elegir categorías..."
                  : `${selectedCatIds.length} categoría(s) seleccionada(s)`}
              </span>
              <span className="text-[11px] font-bold text-blue-600">
                {catPickerOpen ? "Cerrar" : "Seleccionar"}
              </span>
            </button>

            {catPickerOpen && (
              <div className="absolute z-30 mt-1.5 w-full bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-2xl shadow-xl p-3 space-y-2.5">
                <div className="flex items-center gap-2">
                  <div className="relative flex-1">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={catFilterText}
                      onChange={(e) => setCatFilterText(e.target.value)}
                      placeholder="Buscar categoría (ej. carne, pollo, lacteos)..."
                      className="w-full pl-8 pr-3 py-1.5 text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedCatIds([])}
                    className="px-2.5 py-1.5 text-[11px] font-bold rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 cursor-pointer"
                  >
                    Limpiar
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    onClick={selectCarnesPreset}
                    className="inline-flex items-center gap-1 px-2.5 py-1 text-[11px] font-bold rounded-lg bg-rose-50 dark:bg-rose-950/50 text-rose-700 dark:text-rose-300 border border-rose-200 dark:border-rose-800 hover:bg-rose-100 cursor-pointer"
                  >
                    <Sparkles className="w-3 h-3" />
                    Atajo: Carnes + Pollos + Carnicería
                  </button>
                  <label className="inline-flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-semibold rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={includeUncategorized}
                      onChange={(e) => setIncludeUncategorized(e.target.checked)}
                      className="rounded border-slate-300"
                    />
                    Incluir Sin Categoría
                  </label>
                </div>

                <div className="max-h-60 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
                  {filteredCategories.map((c) => {
                    const checked = selectedCatIds.includes(c.id)
                    return (
                      <button
                        key={c.id}
                        type="button"
                        onClick={() => toggleCategory(c.id)}
                        className={`w-full flex items-center justify-between px-2.5 py-2 text-xs text-left hover:bg-slate-50 dark:hover:bg-slate-800/70 transition cursor-pointer ${
                          checked ? "font-bold text-blue-700 dark:text-blue-400" : "text-slate-700 dark:text-slate-300"
                        }`}
                      >
                        <span className="truncate">{c.nombre}</span>
                        <span
                          className={`w-4 h-4 rounded flex items-center justify-center border ${
                            checked
                              ? "bg-blue-600 border-blue-600 text-white"
                              : "border-slate-300 dark:border-slate-600"
                          }`}
                        >
                          {checked && <Check className="w-3 h-3" />}
                        </span>
                      </button>
                    )
                  })}
                </div>
              </div>
            )}
          </div>

          <div className="lg:col-span-4">
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Buscar producto / SKU en servidor (opcional)
            </label>
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={productSearch}
                  onChange={(e) => setProductSearch(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && fetchReport()}
                  placeholder="Ej: costilla, cerdo, picaña..."
                  className="w-full pl-8 pr-3 py-2.5 text-xs rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-800 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
              <button
                type="button"
                onClick={fetchReport}
                disabled={loading}
                className="px-4 py-2 text-xs font-bold rounded-xl bg-blue-600 hover:bg-blue-700 text-white transition cursor-pointer"
              >
                Consultar
              </button>
            </div>
          </div>

          <div className="lg:col-span-2 flex items-end h-full pt-5">
            <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600 dark:text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={onlyWithMovement}
                onChange={(e) => setOnlyWithMovement(e.target.checked)}
                className="rounded border-slate-300"
              />
              Solo con compras o ventas
            </label>
          </div>
        </div>

        {/* Chips de categorías activas */}
        {(selectedCatObjects.length > 0 || includeUncategorized) && (
          <div className="flex flex-wrap items-center gap-1.5 pt-1">
            {selectedCatObjects.map((c) => (
              <span
                key={c.id}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-bold bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800"
              >
                {c.nombre}
                <button
                  type="button"
                  onClick={() => toggleCategory(c.id)}
                  className="hover:text-rose-600 cursor-pointer"
                >
                  <X className="w-3 h-3" />
                </button>
              </span>
            ))}
            {includeUncategorized && (
              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-bold bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800">
                SIN CATEGORÍA
                <button
                  type="button"
                  onClick={() => setIncludeUncategorized(false)}
                  className="hover:text-rose-600 cursor-pointer"
                >
                  <X className="w-3 h-3" />
                </button>
              </span>
            )}
          </div>
        )}
      </div>

      {loading && (
        <div className="flex items-center justify-center py-12 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800">
          <Loader2 className="w-6 h-6 animate-spin text-blue-600 mr-2" />
          <span className="text-sm font-semibold text-slate-600 dark:text-slate-300">
            Calculando compras, ventas y stock...
          </span>
        </div>
      )}

      {!loading && !data && (
        <div className="text-center py-12 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 text-sm text-slate-500">
          Seleccioná al menos una categoría o escribí un término de búsqueda para ver el informe.
        </div>
      )}

      {!loading && data && (
        <>
          {/* KPIs */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4 shadow-sm">
              <div className="flex items-center justify-between text-xs font-bold text-slate-500 uppercase">
                <span>Total Comprado</span>
                <ShoppingCart className="w-4 h-4 text-blue-600" />
              </div>
              <div className="mt-2 text-xl font-black text-slate-900 dark:text-white">
                {formatPYG(resumen.total_compras || 0)}
              </div>
              <div className="mt-1 text-xs text-slate-500">
                Cantidad: <span className="font-bold text-slate-700 dark:text-slate-300">{fmtQty(resumen.total_qty_comprada)}</span>
              </div>
            </div>

            <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4 shadow-sm">
              <div className="flex items-center justify-between text-xs font-bold text-slate-500 uppercase">
                <span>Total Vendido</span>
                <TrendingUp className="w-4 h-4 text-emerald-600" />
              </div>
              <div className="mt-2 text-xl font-black text-emerald-600 dark:text-emerald-400">
                {formatPYG(resumen.total_ventas || 0)}
              </div>
              <div className="mt-1 text-xs text-slate-500">
                Cantidad: <span className="font-bold text-slate-700 dark:text-slate-300">{fmtQty(resumen.total_qty_vendida)}</span>
              </div>
            </div>

            <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4 shadow-sm">
              <div className="flex items-center justify-between text-xs font-bold text-slate-500 uppercase">
                <span>Utilidad Bruta</span>
                <Percent className="w-4 h-4 text-violet-600" />
              </div>
              <div className="mt-2 text-xl font-black text-slate-900 dark:text-white">
                {formatPYG(resumen.utilidad_bruta || 0)}
              </div>
              <div className="mt-1 text-xs text-slate-500">
                Margen: <span className="font-bold text-violet-600">{resumen.margen_pct ?? 0}%</span> · Ratio C/V:{" "}
                <span className="font-bold">{resumen.ratio_compras_ventas_pct ?? 0}%</span>
              </div>
            </div>

            <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-4 shadow-sm">
              <div className="flex items-center justify-between text-xs font-bold text-slate-500 uppercase">
                <span>Stock Actual</span>
                <Boxes className="w-4 h-4 text-amber-600" />
              </div>
              <div className="mt-2 text-xl font-black text-slate-900 dark:text-white">
                {fmtQty(resumen.stock_actual_total)}
              </div>
              <div className="mt-1 text-xs text-slate-500">
                SKUs con mov.: <span className="font-bold">{resumen.skus_con_movimiento ?? 0}</span> / {resumen.total_skus ?? 0}
              </div>
            </div>
          </div>

          {/* Resumen por categoría */}
          {(data.categorias || []).length > 0 && (
            <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 overflow-hidden shadow-sm">
              <div className="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
                <h3 className="text-sm font-black text-slate-800 dark:text-white">
                  Desglose por Categoría Incluida
                </h3>
                <span className="text-xs text-slate-500">{data.categorias.length} categoría(s)</span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-slate-50 dark:bg-slate-800/60 text-slate-500 uppercase font-bold">
                    <tr>
                      <th className="px-4 py-2.5 text-left">Categoría</th>
                      <th className="px-3 py-2.5 text-center">SKUs</th>
                      <th className="px-3 py-2.5 text-right">Cant. Comp.</th>
                      <th className="px-3 py-2.5 text-right">Monto Comprado</th>
                      <th className="px-3 py-2.5 text-right">Cant. Vend.</th>
                      <th className="px-3 py-2.5 text-right">Monto Vendido</th>
                      <th className="px-3 py-2.5 text-right">Margen %</th>
                      <th className="px-4 py-2.5 text-right">Stock Actual</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {data.categorias.map((c: any) => (
                      <tr key={c.categoria_id || "sin_cat"} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                        <td className="px-4 py-2.5 font-bold text-slate-800 dark:text-slate-100">{c.categoria}</td>
                        <td className="px-3 py-2.5 text-center text-slate-500">{c.skus}</td>
                        <td className="px-3 py-2.5 text-right font-mono">{fmtQty(c.qty_comprada)}</td>
                        <td className="px-3 py-2.5 text-right font-semibold">{formatPYG(c.monto_comprado)}</td>
                        <td className="px-3 py-2.5 text-right font-mono">{fmtQty(c.qty_vendida)}</td>
                        <td className="px-3 py-2.5 text-right font-bold text-emerald-600 dark:text-emerald-400">
                          {formatPYG(c.monto_vendido)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-bold">{c.margen_pct}%</td>
                        <td className="px-4 py-2.5 text-right font-mono">{fmtQty(c.stock_actual)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Detalle por producto */}
          <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 overflow-hidden shadow-sm">
            <div className="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Package className="w-4 h-4 text-blue-600" />
                <h3 className="text-sm font-black text-slate-800 dark:text-white">
                  Detalle por Producto ({displayedProducts.length})
                </h3>
              </div>
              <div className="relative w-full sm:w-72">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={tableFilter}
                  onChange={(e) => setTableFilter(e.target.value)}
                  placeholder="Filtrar en esta tabla..."
                  className="w-full pl-8 pr-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-800 dark:text-slate-100"
                />
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-slate-50 dark:bg-slate-800/60 text-slate-500 uppercase font-bold">
                  <tr>
                    <th className="px-4 py-2.5 text-left">SKU / Producto</th>
                    <th className="px-3 py-2.5 text-left">Categoría</th>
                    <th className="px-3 py-2.5 text-right">Cant. Comp.</th>
                    <th className="px-3 py-2.5 text-right">Monto Comprado</th>
                    <th className="px-3 py-2.5 text-right">Cant. Vend.</th>
                    <th className="px-3 py-2.5 text-right">Monto Vendido</th>
                    <th className="px-3 py-2.5 text-right">Margen %</th>
                    <th className="px-4 py-2.5 text-right">Stock Actual</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {visibleProducts.map((p: any) => (
                    <tr key={p.product_id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                      <td className="px-4 py-2.5">
                        <div className="font-bold text-slate-800 dark:text-slate-100">{p.nombre}</div>
                        <div className="text-[11px] text-slate-400 font-mono">
                          SKU {p.sku} · {p.unidad_medida}
                        </div>
                      </td>
                      <td className="px-3 py-2.5">
                        <span className="inline-block px-2 py-0.5 rounded-md text-[10px] font-bold bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                          {p.categoria}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono">{fmtQty(p.qty_comprada)}</td>
                      <td className="px-3 py-2.5 text-right font-semibold">{formatPYG(p.monto_comprado)}</td>
                      <td className="px-3 py-2.5 text-right font-mono">{fmtQty(p.qty_vendida)}</td>
                      <td className="px-3 py-2.5 text-right font-bold text-emerald-600 dark:text-emerald-400">
                        {formatPYG(p.monto_vendido)}
                      </td>
                      <td className="px-3 py-2.5 text-right font-bold">{p.margen_pct}%</td>
                      <td className="px-4 py-2.5 text-right font-mono">{fmtQty(p.stock_actual)}</td>
                    </tr>
                  ))}
                  {visibleProducts.length === 0 && (
                    <tr>
                      <td colSpan={8} className="px-4 py-8 text-center text-slate-400">
                        No hay productos que coincidan con el filtro actual.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            {displayedProducts.length > 100 && !showAllRows && (
              <div className="px-5 py-3 border-t border-slate-200 dark:border-slate-800 text-center">
                <button
                  type="button"
                  onClick={() => setShowAllRows(true)}
                  className="text-xs font-bold text-blue-600 hover:underline cursor-pointer"
                >
                  Mostrar todos los {displayedProducts.length} productos
                </button>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  )
}
