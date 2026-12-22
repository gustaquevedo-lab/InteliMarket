import { useState, useEffect, useMemo, useCallback } from "react"
import { createPortal } from "react-dom"
import {
  PieChart as PieChartIcon, ChevronRight, Loader2, X, ArrowLeft, Search, Eye
} from "lucide-react"
import { ResponsiveContainer, PieChart, Pie, Cell, Tooltip } from "recharts"
import { api } from "../api"
import { formatPYG } from "../utils/format"
import Product360Modal from "../pages/products/Product360Modal"

type MixRange = "hoy" | "7d" | "mes" | "30d"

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

function getRangeDates(range: MixRange): { fecha_desde: string; fecha_hasta: string } {
  const hoy = getAsuncionDateStr(0)
  if (range === "hoy") return { fecha_desde: hoy, fecha_hasta: hoy }
  if (range === "7d") return { fecha_desde: getAsuncionDateStr(-6), fecha_hasta: hoy }
  if (range === "mes") return { fecha_desde: `${hoy.slice(0, 8)}01`, fecha_hasta: hoy }
  return { fecha_desde: getAsuncionDateStr(-29), fecha_hasta: hoy }
}

export default function SalesSectionMixWidget() {
  const [range, setRange] = useState<MixRange>("hoy")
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
  const [product360Id, setProduct360Id] = useState<string | null>(null)
  const [product360Data, setProduct360Data] = useState<any>(null)
  const [loading360, setLoading360] = useState(false)

  const openProduct360 = async (productId: string) => {
    setProduct360Id(productId)
    setLoading360(true)
    try {
      const res = await api.products.get360(productId)
      setProduct360Data(res)
    } catch {
      setProduct360Id(null)
      setProduct360Data(null)
    } finally {
      setLoading360(false)
    }
  }

  const loadMix = useCallback(async (r: MixRange) => {
    setLoading(true)
    try {
      const { fecha_desde, fecha_hasta } = getRangeDates(r)
      const res = await api.reports.salesBySection({ fecha_desde, fecha_hasta })
      setRawData(Array.isArray(res) ? res : [])
    } catch {
      setRawData([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadMix(range)
  }, [range, loadMix])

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
    setModalOpen(true)
    setDrillLoading(true)
    try {
      const { fecha_desde, fecha_hasta } = getRangeDates(range)
      const res = await api.reports.salesBySectionCategories(sectionId, { fecha_desde, fecha_hasta })
      setSectionCategories(res)
    } catch {
      setSectionCategories(null)
    } finally {
      setDrillLoading(false)
    }
  }

  const openCategory = async (categoriaId: string, categoria: string) => {
    setSelectedCategory({ categoria_id: categoriaId, categoria })
    setModalLevel("products")
    setSearch("")
    setDrillLoading(true)
    try {
      const { fecha_desde, fecha_hasta } = getRangeDates(range)
      const res = await api.reports.salesByCategoryProducts(categoriaId, { fecha_desde, fecha_hasta })
      setCategoryProducts(res)
    } catch {
      setCategoryProducts(null)
    } finally {
      setDrillLoading(false)
    }
  }

  const filteredCategories = useMemo(() => {
    const items: any[] = sectionCategories?.categorias || []
    if (!search.trim()) return items
    const q = search.toLowerCase()
    return items.filter(c => String(c.categoria || c.nombre || "").toLowerCase().includes(q))
  }, [sectionCategories, search])

  const filteredProducts = useMemo(() => {
    const items: any[] = categoryProducts?.productos || []
    if (!search.trim()) return items
    const q = search.toLowerCase()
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
            Clic en una sección para ver sus categorías y productos vendidos.
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {totalMonto > 0 && (
            <span className="text-xs font-mono font-bold text-slate-700 dark:text-slate-200 bg-slate-100 dark:bg-slate-800 px-2.5 py-1 rounded-lg">
              Total: {formatPYG(totalMonto)}
            </span>
          )}
          <div className="bg-slate-100 dark:bg-slate-800 p-0.5 rounded-xl flex items-center gap-0.5 border border-slate-200 dark:border-slate-700 text-[11px] font-bold">
            {(["hoy", "7d", "mes", "30d"] as MixRange[]).map(r => (
              <button
                key={r}
                type="button"
                onClick={() => setRange(r)}
                className={`px-2.5 py-1 rounded-lg transition-colors ${
                  range === r
                    ? "bg-indigo-600 text-white"
                    : "text-slate-600 dark:text-slate-300 hover:bg-white/60 dark:hover:bg-slate-700"
                }`}
              >
                {r === "hoy" ? "Hoy" : r === "7d" ? "7 Días" : r === "mes" ? "Mes" : "30 Días"}
              </button>
            ))}
          </div>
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
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-xl">
            <div className="shrink-0 flex items-center justify-between px-5 py-4 border-b border-slate-200 dark:border-slate-800">
              <div className="flex items-center gap-2">
                {modalLevel === "products" && (
                  <button
                    type="button"
                    onClick={() => { setModalLevel("categories"); setSearch("") }}
                    className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500"
                  >
                    <ArrowLeft className="w-4 h-4" />
                  </button>
                )}
                <div>
                  <h3 className="text-sm font-black text-slate-900 dark:text-white">
                    {modalLevel === "categories"
                      ? `Sección: ${selectedSection?.name || ""}`
                      : `Categoría: ${selectedCategory?.categoria || ""}`}
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    {modalLevel === "categories" ? "Categorías de la sección" : "Productos vendidos"}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="shrink-0 px-5 py-2.5 border-b border-slate-100 dark:border-slate-800">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  placeholder="Filtrar..."
                  className="w-full pl-8 pr-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white focus:outline-none"
                />
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-1.5">
              {drillLoading ? (
                <div className="flex items-center justify-center py-12 text-slate-400">
                  <Loader2 className="w-5 h-5 animate-spin" />
                </div>
              ) : modalLevel === "categories" ? (
                filteredCategories.length > 0 ? filteredCategories.map((cat: any, idx: number) => (
                  <button
                    key={cat.categoria_id || idx}
                    type="button"
                    onClick={() => cat.categoria_id && openCategory(cat.categoria_id, cat.categoria || cat.nombre)}
                    className="w-full flex items-center justify-between p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 hover:bg-indigo-50 dark:hover:bg-indigo-950/30 text-xs transition-colors"
                  >
                    <div className="min-w-0 text-left pr-3">
                      <span className="font-bold text-slate-700 dark:text-slate-200 truncate block">{cat.categoria || cat.nombre || "Sin categoría"}</span>
                      {cat.productos_count !== undefined && (
                        <span className="text-[11px] text-slate-400">{cat.productos_count} productos</span>
                      )}
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      {cat.porcentaje !== undefined && (
                        <span className="text-[11px] font-bold text-indigo-500">{cat.porcentaje}%</span>
                      )}
                      <span className="font-mono font-bold text-slate-900 dark:text-white">{formatPYG(Number(cat.monto || cat.total || 0))}</span>
                      <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
                    </div>
                  </button>
                )) : (
                  <p className="text-xs text-slate-400 text-center py-8">Sin categorías en esta sección para el período.</p>
                )
              ) : (
                filteredProducts.length > 0 ? filteredProducts.map((p: any, idx: number) => {
                  const stk = Number(p.stock_actual ?? 0)
                  return (
                    <button
                      key={p.product_id || idx}
                      type="button"
                      onClick={() => p.product_id && openProduct360(p.product_id)}
                      className="w-full flex items-center justify-between p-2.5 rounded-xl bg-slate-50 dark:bg-slate-800/60 hover:bg-indigo-50/70 dark:hover:bg-indigo-950/30 text-xs transition-colors group"
                    >
                      <div className="min-w-0 text-left pr-3">
                        <p className="font-bold text-slate-700 dark:text-slate-200 truncate flex items-center gap-1.5 group-hover:text-indigo-600 dark:group-hover:text-indigo-400">
                          {p.nombre || p.producto}
                          <Eye className="w-3.5 h-3.5 opacity-0 group-hover:opacity-100 shrink-0 transition-opacity" />
                        </p>
                        <p className="text-[11px] text-slate-400 font-mono">
                          Cant: {Number(p.cantidad || 0).toLocaleString("es-PY")} · Stock: {stk.toLocaleString("es-PY")} {p.unidad_medida || "UN"}
                        </p>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {p.porcentaje !== undefined && (
                          <span className="text-[11px] font-bold text-indigo-500">{p.porcentaje}%</span>
                        )}
                        <span className="font-mono font-bold text-slate-900 dark:text-white">
                          {formatPYG(Number(p.monto || p.total || 0))}
                        </span>
                      </div>
                    </button>
                  )
                }) : (
                  <p className="text-xs text-slate-400 text-center py-8">Sin productos vendidos en esta categoría.</p>
                )
              )}
            </div>

            <div className="shrink-0 flex justify-end px-5 py-3 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="px-4 py-1.5 rounded-xl text-xs font-bold bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:bg-slate-300 dark:hover:bg-slate-700"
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
