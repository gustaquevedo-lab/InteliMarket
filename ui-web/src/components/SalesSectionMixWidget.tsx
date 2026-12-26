import { useState, useEffect, useMemo, useCallback } from "react"
import { createPortal } from "react-dom"
import {
  PieChart as PieChartIcon, ChevronRight, Loader2, X, ArrowLeft, Search, Eye, Edit2, Check
} from "lucide-react"
import { ResponsiveContainer, PieChart, Pie, Cell, Tooltip } from "recharts"
import { api, type ProductSection, type Category } from "../api"
import { useToast } from "../context/ToastContext"
import { formatPYG } from "../utils/format"
import Product360Modal from "../pages/products/Product360Modal"

type MixRange = "hoy" | "ayer" | "7d" | "mes" | "30d" | "custom"

const COLORS = [
  "#6366f1", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6",
  "#06b6d4", "#f97316", "#14b8a6", "#64748b", "#ef4444", "#84cc16", "#0ea5e9",
]

function getAsuncionDateStr(offsetDays = 0): string {
  const now = new Date()
  const asuncionStr = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Asuncion",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now)
  const [y, m, d] = asuncionStr.split("-").map(Number)
  const dt = new Date(Date.UTC(y, m - 1, d + offsetDays))
  return `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}-${String(dt.getUTCDate()).padStart(2, "0")}`
}

function getRangeDates(range: MixRange, customFrom?: string, customTo?: string): { fecha_desde: string; fecha_hasta: string } {
  const hoy = getAsuncionDateStr(0)
  if (range === "custom" && customFrom && customTo) {
    return { fecha_desde: customFrom, fecha_hasta: customTo }
  }
  if (range === "hoy") return { fecha_desde: hoy, fecha_hasta: hoy }
  if (range === "ayer") {
    const ayer = getAsuncionDateStr(-1)
    return { fecha_desde: ayer, fecha_hasta: ayer }
  }
  if (range === "7d") return { fecha_desde: getAsuncionDateStr(-6), fecha_hasta: hoy }
  if (range === "mes") return { fecha_desde: `${hoy.slice(0, 8)}01`, fecha_hasta: hoy }
  return { fecha_desde: getAsuncionDateStr(-29), fecha_hasta: hoy }
}

export default function SalesSectionMixWidget() {
  const toast = useToast()
  const [range, setRange] = useState<MixRange>("hoy")
  const [customFrom, setCustomFrom] = useState<string>(() => getAsuncionDateStr(-6))
  const [customTo, setCustomTo] = useState<string>(() => getAsuncionDateStr(0))
  const [loading, setLoading] = useState(true)
  const [rawData, setRawData] = useState<any[]>([])

  // Drill-down modal state
  const [modalOpen, setModalOpen] = useState(false)
  const [modalLevel, setModalLevel] = useState<"categories" | "products">("categories")
  const [drillLoading, setDrillLoading] = useState(false)
  const [search, setSearch] = useState("")
  const [selectedSection, setSelectedSection] = useState<{ section_id: string; name: string } | null>(null)
  const [sectionCategories, setSectionCategories] = useState<any>(null)
  const [selectedCategory, setSelectedCategory] = useState<{ categoria_id: string; categoria: string } | null>(null)
  const [categoryProducts, setCategoryProducts] = useState<any>(null)

  // Catálogos para reasignar Sección / Categoría igual que Admin
  const [mixSections, setMixSections] = useState<ProductSection[]>([])
  const [mixCategories, setMixCategories] = useState<Category[]>([])
  const [editingCatId, setEditingCatId] = useState<string | null>(null)
  const [editingCatSectionId, setEditingCatSectionId] = useState<string>("")
  const [savingCatSection, setSavingCatSection] = useState(false)
  const [editingProdId, setEditingProdId] = useState<string | null>(null)
  const [editProdSectionId, setEditProdSectionId] = useState<string>("")
  const [editProdCategoryId, setEditProdCategoryId] = useState<string>("")
  const [savingProdCat, setSavingProdCat] = useState(false)

  // Ficha 360°
  const [product360Id, setProduct360Id] = useState<string | null>(null)
  const [product360Data, setProduct360Data] = useState<any>(null)
  const [loading360, setLoading360] = useState(false)

  const ensureMixCatalogs = useCallback(async () => {
    if (mixSections.length > 0 && mixCategories.length > 0) return
    try {
      const [cats, secs] = await Promise.all([api.categories.list(), api.sections.list()])
      setMixCategories(cats || [])
      setMixSections(secs || [])
    } catch (e) {
      console.error("Error cargando catálogos del mix:", e)
    }
  }, [mixSections.length, mixCategories.length])

  const loadMix = useCallback(async (r: MixRange, cf?: string, ct?: string) => {
    setLoading(true)
    try {
      const { fecha_desde, fecha_hasta } = getRangeDates(r, cf, ct)
      const res = await api.reports.salesBySection({ fecha_desde, fecha_hasta })
      setRawData(Array.isArray(res) ? res : [])
    } catch {
      setRawData([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadMix(range, customFrom, customTo)
  }, [range, customFrom, customTo, loadMix])

  const mixData = useMemo(() => {
    if (!rawData.length) return []
    const total = rawData.reduce((acc, c) => acc + Number(c.monto || c.total || 0), 0) || 1
    return rawData.map((c, i) => {
      const val = Number(c.monto || c.total || 0)
      return {
        section_id: c.section_id || "sin-seccion",
        name: c.seccion || c.categoria || c.name || "Sección",
        value: val,
        percentage: ((val / total) * 100).toFixed(1),
        color: COLORS[i % COLORS.length],
      }
    })
  }, [rawData])

  const totalMonto = useMemo(
    () => mixData.reduce((acc, c) => acc + c.value, 0),
    [mixData]
  )

  const openSection = async (sectionId: string, name: string) => {
    setSelectedSection({ section_id: sectionId, name })
    setSelectedCategory(null)
    setModalLevel("categories")
    setSearch("")
    setEditingCatId(null)
    setEditingProdId(null)
    setModalOpen(true)
    setDrillLoading(true)
    ensureMixCatalogs()
    try {
      const { fecha_desde, fecha_hasta } = getRangeDates(range, customFrom, customTo)
      const res = await api.reports.salesBySectionCategories(sectionId, { fecha_desde, fecha_hasta })
      setSectionCategories(res)
    } catch (e: any) {
      toast.error("Error al cargar categorías", e?.message || "No se pudo consultar el detalle")
      setSectionCategories(null)
    } finally {
      setDrillLoading(false)
    }
  }

  const openCategory = async (categoriaId: string, categoria: string) => {
    setSelectedCategory({ categoria_id: categoriaId, categoria })
    setModalLevel("products")
    setSearch("")
    setEditingProdId(null)
    setDrillLoading(true)
    ensureMixCatalogs()
    try {
      const { fecha_desde, fecha_hasta } = getRangeDates(range, customFrom, customTo)
      const res = await api.reports.salesByCategoryProducts(categoriaId, { fecha_desde, fecha_hasta })
      setCategoryProducts(res)
    } catch (e: any) {
      toast.error("Error al cargar productos", e?.message || "No se pudo consultar el detalle")
      setCategoryProducts(null)
    } finally {
      setDrillLoading(false)
    }
  }

  const openProduct360 = async (productId: string) => {
    setProduct360Id(productId)
    setLoading360(true)
    try {
      const res = await api.products.get360(productId)
      setProduct360Data(res)
    } catch (e: any) {
      toast.error("Error al cargar Ficha 360°", e?.message || "No se pudo obtener el detalle del producto")
      setProduct360Id(null)
      setProduct360Data(null)
    } finally {
      setLoading360(false)
    }
  }

  const handleSaveCategorySection = async (categoryId: string) => {
    setSavingCatSection(true)
    try {
      await api.categories.update(categoryId, { section_id: editingCatSectionId || null } as any)
      toast.success("Sección actualizada", "La categoría fue reasignada correctamente.")
      setEditingCatId(null)
      const [cats, secs] = await Promise.all([api.categories.list(), api.sections.list()])
      setMixCategories(cats || [])
      setMixSections(secs || [])
      loadMix(range, customFrom, customTo)
      if (selectedSection) {
        const { fecha_desde, fecha_hasta } = getRangeDates(range, customFrom, customTo)
        const res = await api.reports.salesBySectionCategories(selectedSection.section_id, { fecha_desde, fecha_hasta })
        setSectionCategories(res)
      }
    } catch (e: any) {
      toast.error("Error al mover categoría", e?.message || "No se pudo actualizar la sección")
    } finally {
      setSavingCatSection(false)
    }
  }

  const handleSaveProductCategory = async (productId: string) => {
    if (!editProdCategoryId) {
      toast.warning("Seleccioná una categoría", "Elegí la categoría destino para el producto.")
      return
    }
    setSavingProdCat(true)
    try {
      await api.products.update(productId, { categoria_id: editProdCategoryId })
      toast.success("Producto reclasificado", "Se actualizaron la sección y categoría del producto.")
      setEditingProdId(null)
      loadMix(range, customFrom, customTo)
      const { fecha_desde, fecha_hasta } = getRangeDates(range, customFrom, customTo)
      if (selectedCategory) {
        const resProd = await api.reports.salesByCategoryProducts(selectedCategory.categoria_id, { fecha_desde, fecha_hasta })
        setCategoryProducts(resProd)
      }
      if (selectedSection) {
        const resSec = await api.reports.salesBySectionCategories(selectedSection.section_id, { fecha_desde, fecha_hasta })
        setSectionCategories(resSec)
      }
    } catch (e: any) {
      toast.error("Error al reclasificar producto", e?.message || "No se pudo actualizar el producto")
    } finally {
      setSavingProdCat(false)
    }
  }

  const filteredCategories = useMemo(() => {
    const items: any[] = sectionCategories?.categorias || []
    if (!search.trim()) return items
    const q = search.trim().toLowerCase()
    return items.filter(c => String(c.categoria || "").toLowerCase().includes(q))
  }, [sectionCategories, search])

  const filteredProducts = useMemo(() => {
    const items: any[] = categoryProducts?.productos || []
    if (!search.trim()) return items
    const q = search.trim().toLowerCase()
    return items.filter(p =>
      String(p.nombre || "").toLowerCase().includes(q) ||
      String(p.codigo_barra || p.sku || "").toLowerCase().includes(q)
    )
  }, [categoryProducts, search])

  return (
    <div className="p-5 rounded-2xl bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 shadow-sm space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 dark:border-slate-800 pb-3">
        <div>
          <h2 className="text-sm font-black text-slate-900 dark:text-white flex items-center gap-2">
            <PieChartIcon className="w-4 h-4 text-indigo-500" />
            Mix de Ventas por Sección
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Clic en una sección para ver categorías, productos, stock y reclasificar.
          </p>
        </div>

        <div className="w-full sm:w-auto flex flex-col sm:flex-row sm:items-center gap-2 flex-wrap min-w-0">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-end gap-2 w-full sm:w-auto min-w-0">
            {totalMonto > 0 && (
              <span className="self-start sm:self-auto text-xs font-mono font-bold text-slate-700 dark:text-slate-200 bg-slate-100 dark:bg-slate-800 px-2.5 py-1 rounded-lg whitespace-nowrap shrink-0">
                Total: {formatPYG(totalMonto)}
              </span>
            )}
            <div className="w-full sm:w-auto bg-slate-100 dark:bg-slate-800 p-1 rounded-xl grid grid-cols-3 sm:flex items-center gap-1 border border-slate-200 dark:border-slate-700 text-[11px] font-bold">
              {(["hoy", "ayer", "7d", "mes", "30d", "custom"] as MixRange[]).map(r => (
                <button
                  key={r}
                  type="button"
                  onClick={() => setRange(r)}
                  className={`px-2 sm:px-2.5 py-1 rounded-lg transition-colors whitespace-nowrap text-center ${
                    range === r
                      ? "bg-indigo-600 text-white"
                      : "text-slate-600 dark:text-slate-300 hover:bg-white/60 dark:hover:bg-slate-700"
                  }`}
                >
                  {r === "hoy" ? "Hoy" : r === "ayer" ? "Ayer" : r === "7d" ? "7 Días" : r === "mes" ? "Mes" : r === "30d" ? "30 Días" : "Rango"}
                </button>
              ))}
            </div>
          </div>
          {range === "custom" && (
            <div className="grid grid-cols-1 sm:flex items-center gap-1.5 text-xs w-full sm:w-auto">
              <div className="flex items-center gap-2 w-full sm:w-auto">
                <span className="text-[11px] font-bold text-slate-500 w-12 sm:hidden shrink-0">Desde</span>
                <input
                  type="date"
                  aria-label="Fecha desde"
                  value={customFrom}
                  onChange={(e) => setCustomFrom(e.target.value)}
                  className="w-full sm:w-auto min-w-0 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-white text-[11px]"
                />
              </div>
              <span className="hidden sm:inline text-slate-400 text-center">a</span>
              <div className="flex items-center gap-2 w-full sm:w-auto">
                <span className="text-[11px] font-bold text-slate-500 w-12 sm:hidden shrink-0">Hasta</span>
                <input
                  type="date"
                  aria-label="Fecha hasta"
                  value={customTo}
                  onChange={(e) => setCustomTo(e.target.value)}
                  className="w-full sm:w-auto min-w-0 px-2.5 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-900 dark:text-white text-[11px]"
                />
              </div>
            </div>
          )}
        </div>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-12 text-slate-400">
          <Loader2 className="w-5 h-5 animate-spin" />
        </div>
      ) : mixData.length > 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5 items-center">
          <div className="h-48 w-full flex items-center justify-center relative">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={mixData.slice(0, 7)}
                  cx="50%"
                  cy="50%"
                  innerRadius={52}
                  outerRadius={76}
                  paddingAngle={3}
                  dataKey="value"
                  className="cursor-pointer"
                  onClick={(entry: any) => {
                    if (entry?.section_id) openSection(entry.section_id, entry.name)
                  }}
                >
                  {mixData.slice(0, 7).map((entry, idx) => (
                    <Cell key={`mix-cell-${idx}`} fill={entry.color} stroke="#1e293b" strokeWidth={1.5} className="cursor-pointer" />
                  ))}
                </Pie>
                <Tooltip
                  formatter={(val: any) => [formatPYG(Number(val)), "Facturación"]}
                  contentStyle={{ backgroundColor: "#1e293b", borderColor: "#334155", borderRadius: "12px", color: "#fff", fontSize: "12px" }}
                />
              </PieChart>
            </ResponsiveContainer>
            <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
              <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider leading-none">Líder</span>
              <span className="text-sm font-black text-indigo-600 dark:text-indigo-400 mt-0.5">
                {mixData[0]?.percentage}%
              </span>
            </div>
          </div>

          <div className="md:col-span-2 space-y-1.5 max-h-60 overflow-y-auto pr-1">
            {mixData.map((c, i) => (
              <button
                key={c.section_id || i}
                type="button"
                onClick={() => openSection(c.section_id, c.name)}
                className="w-full text-left p-2 rounded-xl hover:bg-slate-50 dark:hover:bg-slate-800/70 transition-colors cursor-pointer group"
              >
                <div className="flex items-center justify-between text-xs">
                  <div className="flex items-center gap-2 truncate">
                    <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: c.color }} />
                    <span className="text-slate-700 dark:text-slate-200 font-semibold truncate group-hover:text-indigo-600 dark:group-hover:text-indigo-300">
                      {c.name}
                    </span>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="text-[11px] font-bold text-slate-400">{c.percentage}%</span>
                    <span className="font-mono font-bold text-slate-900 dark:text-white whitespace-nowrap">
                      {formatPYG(c.value)}
                    </span>
                    <ChevronRight className="w-3.5 h-3.5 text-slate-400 group-hover:text-indigo-500 transition-colors" />
                  </div>
                </div>
                <div className="mt-1.5 h-1.5 w-full rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                  <div className="h-full rounded-full" style={{ width: `${c.percentage}%`, backgroundColor: c.color }} />
                </div>
              </button>
            ))}
          </div>
        </div>
      ) : (
        <p className="text-xs text-slate-400 py-6 text-center">Sin ventas registradas en este período.</p>
      )}

      {modalOpen && createPortal(
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4" onClick={() => setModalOpen(false)}>
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-4xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-2xl"
          >
            {/* Cabecera fija */}
            <div className="shrink-0 flex items-center justify-between gap-3 px-6 py-4 border-b border-slate-200 dark:border-slate-800">
              <div className="flex items-center gap-2.5 min-w-0">
                {modalLevel === "products" && (
                  <button
                    type="button"
                    onClick={() => { setModalLevel("categories"); setSearch(""); setEditingProdId(null) }}
                    className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500"
                    title="Volver a Categorías"
                  >
                    <ArrowLeft className="w-4 h-4" />
                  </button>
                )}
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 text-[11px] font-bold text-indigo-600 dark:text-indigo-400 uppercase tracking-wider">
                    <span>Mix de Ventas</span>
                    <ChevronRight className="w-3 h-3" />
                    <span className="truncate">{selectedSection?.name}</span>
                    {modalLevel === "products" && selectedCategory && (
                      <>
                        <ChevronRight className="w-3 h-3" />
                        <span className="truncate">{selectedCategory.categoria}</span>
                      </>
                    )}
                  </div>
                  <h3 className="text-base font-black text-slate-900 dark:text-white truncate">
                    {modalLevel === "categories"
                      ? `Categorías en ${selectedSection?.name || ""}`
                      : `Productos en ${selectedCategory?.categoria || ""}`}
                  </h3>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="p-2 rounded-xl text-slate-400 hover:text-slate-700 dark:hover:text-white hover:bg-slate-100 dark:hover:bg-slate-800 transition"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Buscador + Total */}
            <div className="shrink-0 px-6 py-3 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between gap-3">
              <div className="relative flex-1 max-w-sm">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  placeholder={modalLevel === "categories" ? "Buscar categoría..." : "Buscar producto, código o SKU..."}
                  className="w-full pl-8 pr-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white focus:outline-none"
                />
              </div>
              <div className="text-xs text-slate-500 font-mono">
                Total:{" "}
                <strong className="text-slate-900 dark:text-white whitespace-nowrap">
                  {formatPYG(
                    modalLevel === "categories"
                      ? Number(sectionCategories?.monto_total || 0)
                      : Number(categoryProducts?.monto_total || 0)
                  )}
                </strong>
              </div>
            </div>

            {/* Cuerpo central scrolleable */}
            <div className="flex-1 overflow-y-auto p-6">
              {drillLoading ? (
                <div className="py-12 flex items-center justify-center">
                  <Loader2 className="w-6 h-6 animate-spin text-indigo-600" />
                </div>
              ) : modalLevel === "categories" ? (
                <div className="divide-y divide-slate-100 dark:divide-slate-800 border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden">
                  {filteredCategories.map((c: any) => {
                    const isEditingCat = editingCatId === c.categoria_id
                    return (
                      <div
                        key={c.categoria_id}
                        onClick={() => { if (!isEditingCat) openCategory(c.categoria_id, c.categoria) }}
                        className="w-full text-left px-4 py-3 hover:bg-indigo-50/50 dark:hover:bg-slate-800/60 transition flex flex-col gap-2 cursor-pointer group"
                      >
                        <div className="flex items-center justify-between gap-4">
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2">
                              <span className="font-bold text-xs text-slate-900 dark:text-white truncate group-hover:text-indigo-600 dark:group-hover:text-indigo-300">
                                {c.categoria}
                              </span>
                              <span className="text-[10px] font-mono text-slate-400">
                                {Number(c.cantidad || 0).toLocaleString("es-PY")} un.
                              </span>
                            </div>
                            <div className="w-full max-w-md bg-slate-100 dark:bg-slate-800 h-1.5 rounded-full overflow-hidden mt-1.5">
                              <div
                                className="h-full bg-indigo-500 rounded-full"
                                style={{ width: `${Math.min(100, Math.max(2, Number(c.porcentaje || 0)))}%` }}
                              />
                            </div>
                          </div>
                          <div className="flex items-center gap-2.5 shrink-0">
                            {c.categoria_id !== "sin-categoria" && (
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation()
                                  if (isEditingCat) {
                                    setEditingCatId(null)
                                  } else {
                                    const catObj = mixCategories.find(mc => mc.id === c.categoria_id)
                                    setEditingCatId(c.categoria_id)
                                    setEditingCatSectionId(catObj?.section_id || (selectedSection?.section_id !== "sin-seccion" ? selectedSection?.section_id || "" : ""))
                                  }
                                }}
                                className="px-2 py-1 rounded-lg text-[10px] font-bold bg-slate-100 hover:bg-indigo-100 text-slate-600 hover:text-indigo-700 dark:bg-slate-800 dark:hover:bg-indigo-950/60 dark:text-slate-300 transition flex items-center gap-1"
                                title="Cambiar sección de esta categoría"
                              >
                                <Edit2 className="w-3 h-3" />
                                <span className="hidden sm:inline">Sección</span>
                              </button>
                            )}
                            <span className="text-xs font-mono font-bold text-slate-500">{c.porcentaje}%</span>
                            <span className="text-xs font-mono font-extrabold text-slate-900 dark:text-white whitespace-nowrap">
                              {formatPYG(Number(c.monto || 0))}
                            </span>
                            <ChevronRight className="w-4 h-4 text-slate-400 group-hover:text-indigo-500" />
                          </div>
                        </div>

                        {isEditingCat && (
                          <div
                            onClick={(e) => e.stopPropagation()}
                            className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100 dark:border-slate-800"
                          >
                            <span className="text-[11px] font-bold text-slate-500">Mover categoría a sección:</span>
                            <select
                              value={editingCatSectionId}
                              onChange={(e) => setEditingCatSectionId(e.target.value)}
                              className="text-xs rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 py-1 text-slate-900 dark:text-white"
                            >
                              <option value="">Sin Sección</option>
                              {mixSections.map(s => (
                                <option key={s.id} value={s.id}>{s.nombre}</option>
                              ))}
                            </select>
                            <button
                              type="button"
                              disabled={savingCatSection}
                              onClick={() => handleSaveCategorySection(c.categoria_id)}
                              className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-indigo-600 hover:bg-indigo-700 text-white flex items-center gap-1 disabled:opacity-50"
                            >
                              {savingCatSection ? <Loader2 className="w-3 h-3 animate-spin" /> : <Check className="w-3 h-3" />}
                              Guardar
                            </button>
                            <button
                              type="button"
                              onClick={() => setEditingCatId(null)}
                              className="px-2 py-1 rounded-lg text-[11px] font-bold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
                            >
                              Cancelar
                            </button>
                          </div>
                        )}
                      </div>
                    )
                  })}
                  {filteredCategories.length === 0 && (
                    <div className="py-10 text-center text-xs text-slate-400">No hay categorías con ventas en este período.</div>
                  )}
                </div>
              ) : (
                <div className="overflow-x-auto border border-slate-200 dark:border-slate-800 rounded-xl">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 dark:bg-slate-800/80 text-slate-500 uppercase text-[10px]">
                      <tr>
                        <th className="py-2.5 px-3">Producto</th>
                        <th className="py-2.5 px-3 text-right">Cant.</th>
                        <th className="py-2.5 px-3 text-right">Monto</th>
                        <th className="py-2.5 px-3 text-right">Stock</th>
                        <th className="py-2.5 px-3 text-right">Part. %</th>
                        <th className="py-2.5 px-3 text-right">Sección / Categoría</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800 font-mono">
                      {filteredProducts.map((p: any) => {
                        const isEditingProd = editingProdId === p.product_id
                        const stk = Number(p.stock_actual ?? 0)
                        const filteredCats = editProdSectionId
                          ? mixCategories.filter(mc => (mc.section_id || "") === editProdSectionId)
                          : mixCategories
                        return (
                          <tr
                            key={p.product_id}
                            onClick={() => { if (!isEditingProd) openProduct360(p.product_id) }}
                            className="hover:bg-indigo-50/50 dark:hover:bg-indigo-950/20 cursor-pointer group transition-colors"
                            title="Clic para abrir Ficha 360° del producto"
                          >
                            <td className="py-2.5 px-3 font-sans">
                              <div className="flex items-center gap-1.5">
                                <span className="font-bold text-slate-900 dark:text-white group-hover:text-indigo-600 dark:group-hover:text-indigo-400">
                                  {p.nombre}
                                </span>
                                <Eye className="w-3.5 h-3.5 text-indigo-500 opacity-0 group-hover:opacity-100 shrink-0 transition-opacity" />
                              </div>
                              {(p.codigo_barra || p.sku) && (
                                <div className="text-[10px] font-mono text-slate-400">{p.codigo_barra || p.sku}</div>
                              )}
                            </td>
                            <td className="py-2.5 px-3 text-right text-slate-700 dark:text-slate-300 whitespace-nowrap">
                              {Number(p.cantidad || 0).toLocaleString("es-PY")}
                            </td>
                            <td className="py-2.5 px-3 text-right font-bold text-slate-900 dark:text-white whitespace-nowrap">
                              {formatPYG(Number(p.monto || 0))}
                            </td>
                            <td className="py-2.5 px-3 text-right whitespace-nowrap">
                              <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                stk <= 0
                                  ? "bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                                  : stk <= 5
                                    ? "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
                                    : "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                              }`}>
                                {stk.toLocaleString("es-PY")} {p.unidad_medida || "UN"}
                              </span>
                            </td>
                            <td className="py-2.5 px-3 text-right text-indigo-600 dark:text-indigo-400 font-bold whitespace-nowrap">
                              {p.porcentaje}%
                            </td>
                            <td
                              className="py-2.5 px-3 text-right font-sans"
                              onClick={(e) => e.stopPropagation()}
                            >
                              {isEditingProd ? (
                                <div className="flex flex-col items-end gap-1.5 min-w-[210px]">
                                  <select
                                    value={editProdSectionId}
                                    onChange={(e) => {
                                      const secId = e.target.value
                                      setEditProdSectionId(secId)
                                      const firstCat = mixCategories.find(mc => !secId || (mc.section_id || "") === secId)
                                      setEditProdCategoryId(firstCat ? firstCat.id : "")
                                    }}
                                    className="w-full text-[11px] rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-slate-900 dark:text-white"
                                  >
                                    <option value="">Todas las secciones</option>
                                    {mixSections.map(s => (
                                      <option key={s.id} value={s.id}>{s.nombre}</option>
                                    ))}
                                  </select>
                                  <select
                                    value={editProdCategoryId}
                                    onChange={(e) => setEditProdCategoryId(e.target.value)}
                                    className="w-full text-[11px] rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-slate-900 dark:text-white"
                                  >
                                    <option value="">Seleccionar categoría...</option>
                                    {filteredCats.map(cat => (
                                      <option key={cat.id} value={cat.id}>{cat.nombre}</option>
                                    ))}
                                  </select>
                                  <div className="flex items-center gap-1">
                                    <button
                                      type="button"
                                      disabled={savingProdCat}
                                      onClick={() => handleSaveProductCategory(p.product_id)}
                                      className="px-2 py-0.5 rounded-md text-[10px] font-bold bg-indigo-600 hover:bg-indigo-700 text-white flex items-center gap-1 disabled:opacity-50"
                                    >
                                      {savingProdCat ? <Loader2 className="w-3 h-3 animate-spin" /> : <Check className="w-3 h-3" />}
                                      Guardar
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setEditingProdId(null)}
                                      className="px-2 py-0.5 rounded-md text-[10px] font-bold text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
                                    >
                                      Cancelar
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditingProdId(p.product_id)
                                    setEditProdSectionId(p.section_id || "")
                                    setEditProdCategoryId(p.categoria_id || "")
                                  }}
                                  className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[10px] font-bold bg-slate-100 hover:bg-indigo-100 text-slate-600 hover:text-indigo-700 dark:bg-slate-800 dark:hover:bg-indigo-950/60 dark:text-slate-300 transition whitespace-nowrap"
                                  title="Modificar sección y categoría de este producto"
                                >
                                  <Edit2 className="w-3 h-3" />
                                  <span>{p.section_nombre || "Sin Sección"} / {p.categoria_nombre || "Sin Cat."}</span>
                                </button>
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                  {filteredProducts.length === 0 && (
                    <div className="py-10 text-center text-xs text-slate-400">No hay productos con ventas en este período.</div>
                  )}
                </div>
              )}
            </div>

            {/* Pie fijo */}
            <div className="shrink-0 flex items-center justify-between gap-3 px-6 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
              {modalLevel === "products" ? (
                <button
                  type="button"
                  onClick={() => {
                    setModalLevel("categories")
                    setSearch("")
                    setEditingProdId(null)
                  }}
                  className="px-3.5 py-2 rounded-xl text-xs font-bold bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-700 flex items-center gap-1.5"
                >
                  <ArrowLeft className="w-3.5 h-3.5" /> Volver a Categorías
                </button>
              ) : (
                <span className="text-[11px] text-slate-500">Clic en una categoría para ver sus productos</span>
              )}
              {modalLevel === "products" && (
                <span className="text-[11px] text-indigo-600 dark:text-indigo-400 font-semibold hidden sm:inline">
                  Clic en un producto para abrir Ficha 360°
                </span>
              )}
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="px-4 py-2 rounded-xl text-xs font-bold bg-indigo-600 hover:bg-indigo-700 text-white transition"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>,
        document.body
      )}

      {product360Id && product360Data && !loading360 && (
        <Product360Modal
          data={product360Data}
          onClose={() => { setProduct360Id(null); setProduct360Data(null) }}
        />
      )}
    </div>
  )
}
