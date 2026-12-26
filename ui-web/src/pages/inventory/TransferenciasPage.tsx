import { useState, useEffect } from "react"
import { ArrowLeftRight, Search, Plus, Trash2, CheckCircle2, Printer, Sparkles, Eye, Loader2 } from "lucide-react"
import { api, type Warehouse, type Product } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"

interface WarehouseTransfer {
  id: string
  codigo: string
  origen: string
  destino: string
  fecha: string | null
  itemsCount: number
  valorTotal: number
  estado: string
  observaciones?: string
  items: Array<{ product_id: string; nombre: string; sku: string; cantidad: number; recibido?: number; precio_venta: number }>
}

export default function TransferenciasPage() {
  const [warehouses, setWarehouses] = useState<Warehouse[]>([])
  const [transfers, setTransfers] = useState<WarehouseTransfer[]>([])
  const [loading, setLoading] = useState(true)
  const [selected, setSelected] = useState<WarehouseTransfer | null>(null)
  const [showCreateModal, setShowCreateModal] = useState(false)
  const [search, setSearch] = useState("")
  const toast = useToast()

  const [origen, setOrigen] = useState("")
  const [destino, setDestino] = useState("")
  const [notas, setNotas] = useState("")
  const [newItems, setNewItems] = useState<{ product_id: string; nombre: string; sku: string; cantidad: number }[]>([])
  const [prodSearch, setProdSearch] = useState("")
  const [prodResults, setProdResults] = useState<Product[]>([])
  const [creating, setCreating] = useState(false)
  const [loadingSug, setLoadingSug] = useState(false)

  const fetchAll = async () => {
    setLoading(true)
    try {
      const [w, t] = await Promise.all([api.warehouses.list(), api.warehouses.transfers.list()])
      setWarehouses(w || [])
      setTransfers(t || [])
      if (w && w.length >= 2 && !origen) {
        setOrigen(w[0].id)
        setDestino(w[1].id)
      }
    } catch {
      toast.error("Error", "No se pudieron cargar los traslados entre depósitos")
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { fetchAll() }, [])

  useEffect(() => {
    if (!showCreateModal || !prodSearch) { setProdResults([]); return }
    const t = setTimeout(() => {
      api.products.list({ search: prodSearch, activo: true }).then(setProdResults).catch(() => setProdResults([]))
    }, 300)
    return () => clearTimeout(t)
  }, [prodSearch, showCreateModal])

  const handleAddProduct = (p: Product) => {
    if (newItems.some(i => i.product_id === p.id)) { toast.info("Ya agregado", p.nombre); return }
    setNewItems(prev => [...prev, { product_id: p.id, nombre: p.nombre, sku: p.sku, cantidad: 1 }])
  }

  const handleLoadSuggested = async () => {
    if (!origen || !destino || origen === destino) { toast.error("Error", "Elegí depósitos distintos"); return }
    setLoadingSug(true)
    try {
      const sug = await api.warehouses.transfers.suggested(origen, destino)
      if (!sug || sug.length === 0) {
        toast.info("Sin sugerencias", "No hay productos bajo mínimo en destino con disponible en origen")
      } else {
        setNewItems(sug.map((s: any) => ({
          product_id: s.product_id,
          nombre: s.nombre,
          sku: s.sku,
          cantidad: Math.max(1, Number(s.cantidad_sugerida) || 1),
        })))
        toast.success("Sugerencia cargada", `${sug.length} producto(s) bajo mínimo`)
      }
    } catch (e: any) {
      toast.error("Error", e?.message || "No se pudo calcular sugerencias")
    } finally {
      setLoadingSug(false)
    }
  }

  const handleCreate = async () => {
    if (!origen || !destino || origen === destino) { toast.error("Error", "Elegí origen y destino distintos"); return }
    if (newItems.length === 0) { toast.error("Lista vacía", "Agregá al menos un producto"); return }
    setCreating(true)
    try {
      await api.warehouses.transfers.create({
        warehouse_origen_id: origen,
        warehouse_destino_id: destino,
        observaciones: notas || undefined,
        items: newItems.map(i => ({ product_id: i.product_id, cantidad: i.cantidad })),
      })
      toast.success("Traslado creado", "Stock reservado en depósito origen")
      setShowCreateModal(false)
      setNotas("")
      setNewItems([])
      setProdSearch("")
      fetchAll()
    } catch (e: any) {
      toast.error("Error", e?.message || "No se pudo crear el traslado")
    } finally {
      setCreating(false)
    }
  }

  const handleComplete = async (tr: WarehouseTransfer) => {
    try {
      await api.warehouses.transfers.complete(tr.id)
      toast.success("Traslado completado", "Stock movido y kardex actualizado en ambos depósitos")
      setSelected(null)
      fetchAll()
    } catch (e: any) {
      toast.error("Error", e?.message || "No se pudo completar el traslado")
    }
  }

  const handlePrint = (tr: WarehouseTransfer, copyLabel = "ORIGINAL") => {
    const win = window.open("", "_blank", "width=800,height=600")
    if (!win) return
    const rows = tr.items.map(it =>
      `<tr><td style="border:1px solid #ccc;padding:6px">${it.sku}</td><td style="border:1px solid #ccc;padding:6px">${it.nombre}</td><td style="border:1px solid #ccc;padding:6px;text-align:right">${it.cantidad}</td></tr>`
    ).join("")
    win.document.write(`
      <html><head><title>Nota de Traslado ${tr.codigo}</title></head><body style="font-family:sans-serif;padding:24px">
        <h2>Nota de Traslado entre Depósitos — ${tr.codigo} (${copyLabel})</h2>
        <p><strong>Fecha:</strong> ${tr.fecha || "—"} &nbsp;|&nbsp; <strong>Estado:</strong> ${tr.estado}</p>
        <p><strong>Origen:</strong> ${tr.origen} &nbsp;→&nbsp; <strong>Destino:</strong> ${tr.destino}</p>
        ${tr.observaciones ? `<p><strong>Observaciones:</strong> ${tr.observaciones}</p>` : ""}
        <table style="width:100%;border-collapse:collapse;margin-top:12px">
          <thead><tr><th style="border:1px solid #ccc;padding:6px;text-align:left">SKU</th><th style="border:1px solid #ccc;padding:6px;text-align:left">Producto</th><th style="border:1px solid #ccc;padding:6px;text-align:right">Cantidad</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
        <div style="display:flex;justify-content:space-between;margin-top:64px">
          <div style="text-align:center;width:40%;border-top:1px solid #000;padding-top:6px">Autorizado Por</div>
          <div style="text-align:center;width:40%;border-top:1px solid #000;padding-top:6px">Recibido Conforme</div>
        </div>
      </body></html>
    `)
    win.document.close()
    win.print()
  }

  const filtered = transfers.filter(tr =>
    !search ||
    tr.codigo?.toLowerCase().includes(search.toLowerCase()) ||
    tr.origen?.toLowerCase().includes(search.toLowerCase()) ||
    tr.destino?.toLowerCase().includes(search.toLowerCase())
  )

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold flex items-center gap-2"><ArrowLeftRight size={20} className="text-blue-600" /> Transferencias entre Depósitos</h1>
          <p className="text-sm text-gray-500">Mueve stock real, reserva al crear y genera kardex en origen y destino.</p>
        </div>
        <button
          onClick={() => setShowCreateModal(true)}
          className="bg-blue-600 text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-blue-700 flex items-center gap-2"
        >
          <Plus size={16} /> Nuevo Traslado
        </button>
      </div>

      <div className="relative max-w-sm">
        <Search size={16} className="absolute left-3 top-2.5 text-gray-400" />
        <input
          value={search}
          onChange={e => setSearch(e.target.value)}
          placeholder="Buscar por código o depósito..."
          className="w-full pl-9 pr-3 py-2 border rounded-lg text-sm"
        />
      </div>

      {loading ? (
        <div className="flex justify-center py-12"><Loader2 className="animate-spin text-gray-400" /></div>
      ) : filtered.length === 0 ? (
        <div className="border rounded-xl p-8 text-center text-gray-500 text-sm">No hay traslados registrados.</div>
      ) : (
        <div className="border rounded-xl overflow-x-auto bg-white">
          <table className="w-full text-sm">
            <thead className="bg-gray-50">
              <tr>
                <th className="text-left px-4 py-2.5 text-xs text-gray-500">Código</th>
                <th className="text-left px-4 py-2.5 text-xs text-gray-500">Fecha</th>
                <th className="text-left px-4 py-2.5 text-xs text-gray-500">Origen → Destino</th>
                <th className="text-right px-4 py-2.5 text-xs text-gray-500">Ítems</th>
                <th className="text-right px-4 py-2.5 text-xs text-gray-500">Valor est.</th>
                <th className="text-center px-4 py-2.5 text-xs text-gray-500">Estado</th>
                <th className="px-4 py-2.5"></th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {filtered.map(tr => (
                <tr key={tr.id} className="hover:bg-gray-50">
                  <td className="px-4 py-2.5 font-medium">{tr.codigo}</td>
                  <td className="px-4 py-2.5">{tr.fecha || "—"}</td>
                  <td className="px-4 py-2.5">{tr.origen} → {tr.destino}</td>
                  <td className="px-4 py-2.5 text-right">{tr.itemsCount}</td>
                  <td className="px-4 py-2.5 text-right">{formatPYG(tr.valorTotal)}</td>
                  <td className="px-4 py-2.5 text-center">
                    <span className={`px-2 py-0.5 rounded text-xs font-medium ${tr.estado === "Recibido" ? "bg-green-100 text-green-700" : "bg-amber-100 text-amber-700"}`}>
                      {tr.estado}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-right space-x-2">
                    <button onClick={() => setSelected(tr)} className="text-blue-600 hover:underline inline-flex items-center gap-1 text-xs"><Eye size={14} /> Ver</button>
                    <button onClick={() => handlePrint(tr, "ORIGINAL")} className="text-gray-600 hover:underline inline-flex items-center gap-1 text-xs"><Printer size={14} /> Imprimir</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-xl w-full max-w-2xl p-5 space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex justify-between items-center">
              <h2 className="text-lg font-bold">{selected.codigo} — {selected.origen} → {selected.destino}</h2>
              <button onClick={() => setSelected(null)} className="text-gray-500 text-sm">Cerrar</button>
            </div>
            <table className="w-full text-sm border">
              <thead className="bg-gray-50">
                <tr><th className="p-2 text-left">SKU</th><th className="p-2 text-left">Producto</th><th className="p-2 text-right">Cantidad</th></tr>
              </thead>
              <tbody className="divide-y">
                {selected.items.map(it => (
                  <tr key={it.product_id}><td className="p-2">{it.sku}</td><td className="p-2">{it.nombre}</td><td className="p-2 text-right">{it.cantidad}</td></tr>
                ))}
              </tbody>
            </table>
            <div className="flex justify-end gap-2">
              <button onClick={() => handlePrint(selected, "COPIA - RE-IMPRESO")} className="border px-3 py-2 rounded-lg text-sm flex items-center gap-1"><Printer size={14} /> Reimprimir Copia</button>
              {selected.estado === "Borrador" && (
                <button onClick={() => handleComplete(selected)} className="bg-emerald-600 text-white px-4 py-2 rounded-lg text-sm font-medium flex items-center gap-1">
                  <CheckCircle2 size={14} /> Completar y Mover Stock
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {showCreateModal && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-xl w-full max-w-2xl p-5 space-y-4 max-h-[90vh] overflow-y-auto">
            <h2 className="text-lg font-bold">Nuevo Traslado entre Depósitos</h2>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-xs font-medium text-gray-600">Depósito Origen</label>
                <select value={origen} onChange={e => setOrigen(e.target.value)} className="mt-1 w-full border rounded-lg px-2 py-2 text-sm">
                  {warehouses.map(w => <option key={w.id} value={w.id}>{w.nombre}</option>)}
                </select>
              </div>
              <div>
                <label className="text-xs font-medium text-gray-600">Depósito Destino</label>
                <select value={destino} onChange={e => setDestino(e.target.value)} className="mt-1 w-full border rounded-lg px-2 py-2 text-sm">
                  {warehouses.map(w => <option key={w.id} value={w.id}>{w.nombre}</option>)}
                </select>
              </div>
            </div>
            <div className="flex gap-2">
              <input value={prodSearch} onChange={e => setProdSearch(e.target.value)} placeholder="Buscar producto..." className="flex-1 border rounded-lg px-3 py-2 text-sm" />
              <button type="button" onClick={handleLoadSuggested} disabled={loadingSug} className="border border-indigo-400 text-indigo-700 px-3 py-2 rounded-lg text-xs font-medium flex items-center gap-1">
                <Sparkles size={14} /> {loadingSug ? "..." : "Sugerir por Mín/Máx"}
              </button>
            </div>
            {prodResults.length > 0 && (
              <div className="border rounded-lg max-h-36 overflow-y-auto divide-y">
                {prodResults.slice(0, 15).map(p => (
                  <button key={p.id} type="button" onClick={() => handleAddProduct(p)} className="w-full text-left px-3 py-1.5 text-sm hover:bg-blue-50 flex justify-between">
                    <span>{p.sku} — {p.nombre}</span>
                    <span className="text-blue-600 text-xs">+ Agregar</span>
                  </button>
                ))}
              </div>
            )}
            <div className="space-y-2">
              {newItems.map(it => (
                <div key={it.product_id} className="flex items-center gap-2 border rounded p-2 bg-gray-50 text-sm">
                  <span className="flex-1">{it.sku} — {it.nombre}</span>
                  <input type="number" min={1} value={it.cantidad} onChange={e => setNewItems(prev => prev.map(x => x.product_id === it.product_id ? { ...x, cantidad: Math.max(1, Number(e.target.value) || 1) } : x))} className="w-20 border rounded px-2 py-1 text-right" />
                  <button onClick={() => setNewItems(prev => prev.filter(x => x.product_id !== it.product_id))} className="text-red-500"><Trash2 size={14} /></button>
                </div>
              ))}
            </div>
            <input value={notas} onChange={e => setNotas(e.target.value)} placeholder="Observaciones (opcional)" className="w-full border rounded-lg px-3 py-2 text-sm" />
            <div className="flex justify-end gap-2">
              <button onClick={() => setShowCreateModal(false)} className="border px-4 py-2 rounded-lg text-sm">Cancelar</button>
              <button onClick={handleCreate} disabled={creating} className="bg-blue-600 text-white px-4 py-2 rounded-lg text-sm font-medium disabled:opacity-50">
                {creating ? "Guardando..." : "Crear y Reservar"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
