import { useState, useEffect } from "react"
import { api } from "../../api"
import { compraDirectaApi } from "../../api/distribuidoraA"
import { useToast } from "../../context/ToastContext"
import { formatPYG, formatDate, getTodayAsuncion } from "../../utils/format"
import { gs } from "../../utils/money"

interface Linea { product_id: string; nombre: string; upc: number; cajas: string; unidades: string; precio: string; descuento: string; iva: string }

const cantidad = (l: Linea) => Number(l.cajas || 0) * l.upc + Number(l.unidades || 0)
const subtotal = (l: Linea) => gs(cantidad(l) * Number(l.precio || 0) * (1 - Number(l.descuento || 0) / 100))

export default function FacturaDirectaModal({ onClose }: { onClose: () => void }) {
  const toast = useToast()
  const [suppliers, setSuppliers] = useState<any[]>([])
  const [warehouses, setWarehouses] = useState<any[]>([])
  const [timbrados, setTimbrados] = useState<any[]>([])
  const [f, setF] = useState({ supplier_id: "", warehouse_id: "", timbrado: "", numero_factura: "", fecha_documento: getTodayAsuncion(), total_gravada_10: "", total_gravada_5: "", total_exenta: "" })
  const [lineas, setLineas] = useState<Linea[]>([])
  const [busqueda, setBusqueda] = useState("")
  const [resultados, setResultados] = useState<any[]>([])
  const [nuevo, setNuevo] = useState<{ timbrado: string; fecha_inicio: string; fecha_fin: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof f, v: string) => setF(p => ({ ...p, [k]: v }))

  useEffect(() => {
    Promise.all([api.suppliers.list(), api.warehouses.list()])
      .then(([s, w]) => { setSuppliers(s as any[]); setWarehouses(w as any[]) })
      .catch((e: any) => toast.error("No se pudieron cargar los datos", e?.message))
  }, [toast])

  useEffect(() => {
    setTimbrados([])
    if (f.supplier_id) compraDirectaApi.timbrados(f.supplier_id).then(setTimbrados).catch((e: any) => toast.error("Timbrados", e?.message))
  }, [f.supplier_id, toast])

  const buscar = async (q: string) => {
    setBusqueda(q)
    setResultados(q.length < 3 ? [] : await api.products.list({ search: q, limit: 15 }).catch(() => []))
  }

  const agregar = (p: any) => {
    setLineas(prev => [...prev, { product_id: p.id, nombre: p.nombre, upc: Number(p.unidades_por_caja) || 1, cajas: "", unidades: "", precio: "", descuento: "", iva: String(p.iva_tasa ?? 10) }])
    setBusqueda("")
    setResultados([])
  }

  const cabecera = Number(f.total_gravada_10 || 0) + Number(f.total_gravada_5 || 0) + Number(f.total_exenta || 0)
  const detalle = lineas.reduce((a, l) => a + subtotal(l), 0)
  const cuadra = cabecera > 0 && Math.abs(cabecera - detalle) <= 10

  const guardarTimbrado = async () => {
    if (!nuevo) return
    try {
      await compraDirectaApi.crearTimbrado(f.supplier_id, { ...nuevo, fecha_inicio: nuevo.fecha_inicio || undefined })
      setTimbrados(await compraDirectaApi.timbrados(f.supplier_id))
      set("timbrado", nuevo.timbrado.trim())
      setNuevo(null)
    } catch (e: any) {
      toast.error("No se pudo guardar el timbrado", e?.message)
    }
  }

  const registrar = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!cuadra) return toast.error("No cuadra", "El total del detalle debe coincidir con los totales de la factura (tolerancia 10 Gs).")
    if (lineas.some(l => cantidad(l) <= 0)) return toast.error("Cantidad vacía", "Cargue cajas o unidades en todas las líneas.")
    setBusy(true)
    try {
      const r = await compraDirectaApi.registrar({
        ...f,
        total_gravada_10: Number(f.total_gravada_10 || 0), total_gravada_5: Number(f.total_gravada_5 || 0), total_exenta: Number(f.total_exenta || 0),
        items: lineas.map(l => ({ product_id: l.product_id, cantidad: cantidad(l), precio_unitario: Number(l.precio), descuento_pct: Number(l.descuento || 0), iva_tasa: Number(l.iva) })),
      })
      toast.success("Factura registrada", `${r.numero_factura} por ${formatPYG(r.total)}`)
      onClose()
    } catch (e: any) {
      toast.error("No se pudo registrar la factura", e?.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-overlay">
      <form className="modal-content max-w-5xl max-h-[92vh] overflow-y-auto" onSubmit={registrar}>
        <div className="p-6 border-b"><h3 className="text-lg font-bold text-gray-900 dark:text-white">Factura directa de proveedor</h3></div>
        <div className="p-6 space-y-4 text-xs">
          <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
            <label>Proveedor
              <select required className="input-field" value={f.supplier_id} onChange={e => { set("supplier_id", e.target.value); set("timbrado", "") }}>
                <option value="">Seleccionar...</option>
                {suppliers.map(s => <option key={s.id} value={s.id}>{s.razon_social || s.nombre}</option>)}
              </select>
            </label>
            <label>Depósito
              <select required className="input-field" value={f.warehouse_id} onChange={e => set("warehouse_id", e.target.value)}>
                <option value="">Seleccionar...</option>
                {warehouses.map(w => <option key={w.id} value={w.id}>{w.nombre}</option>)}
              </select>
            </label>
            <label>Fecha del documento<input required type="date" className="input-field" value={f.fecha_documento} onChange={e => set("fecha_documento", e.target.value)} /></label>
            <label>Timbrado
              <select required className="input-field" value={f.timbrado} onChange={e => set("timbrado", e.target.value)}>
                <option value="">Seleccionar...</option>
                {timbrados.map(t => <option key={t.id} value={t.timbrado}>{t.timbrado} (vence {formatDate(`${t.fecha_fin}T12:00:00`)})</option>)}
              </select>
              {f.supplier_id && <button type="button" className="text-blue-600 mt-1" onClick={() => setNuevo({ timbrado: "", fecha_inicio: "", fecha_fin: "" })}>Registrar timbrado</button>}
            </label>
            <label>Número de factura<input required className="input-field font-mono" value={f.numero_factura} onChange={e => set("numero_factura", e.target.value)} /></label>
          </div>

          {nuevo && (
            <div className="flex gap-2 items-end flex-wrap p-3 rounded-xl border">
              <label>Timbrado<input className="input-field" value={nuevo.timbrado} onChange={e => setNuevo({ ...nuevo, timbrado: e.target.value })} /></label>
              <label>Inicio<input type="date" className="input-field" value={nuevo.fecha_inicio} onChange={e => setNuevo({ ...nuevo, fecha_inicio: e.target.value })} /></label>
              <label>Vencimiento<input type="date" className="input-field" value={nuevo.fecha_fin} onChange={e => setNuevo({ ...nuevo, fecha_fin: e.target.value })} /></label>
              <button type="button" className="btn-primary text-xs" onClick={guardarTimbrado}>Guardar timbrado</button>
              <button type="button" className="btn-ghost text-xs" onClick={() => setNuevo(null)}>Cancelar</button>
            </div>
          )}

          <div>
            <input className="input-field" placeholder="Buscar producto (3 letras o más)" value={busqueda} onChange={e => buscar(e.target.value)} />
            {resultados.map(p => <button type="button" key={p.id} className="block w-full text-left px-2 py-1 hover:bg-gray-100 dark:hover:bg-gray-800" onClick={() => agregar(p)}>{p.sku} · {p.nombre}</button>)}
          </div>

          <table className="w-full text-left">
            <thead className="text-gray-500 uppercase text-[10px]"><tr><th className="p-1">Producto</th><th className="p-1">Cajas</th><th className="p-1">Unidades</th><th className="p-1">Precio por unidad (IVA incl.)</th><th className="p-1">Desc. %</th><th className="p-1">IVA</th><th className="p-1 text-right">Subtotal</th><th /></tr></thead>
            <tbody>
              {lineas.map((l, i) => {
                const cambiar = (k: keyof Linea, v: string) => setLineas(prev => prev.map((x, j) => (j === i ? { ...x, [k]: v } : x)))
                return (
                  <tr key={i} className="border-t border-gray-100 dark:border-gray-800">
                    <td className="p-1">{l.nombre}<div className="text-gray-400">{l.upc} u/caja · total {cantidad(l)} u</div></td>
                    {(["cajas", "unidades", "precio", "descuento"] as const).map(k => (
                      <td key={k} className="p-1"><input type="number" min="0" step={k === "cajas" || k === "unidades" ? "1" : "any"} required={k === "precio"} aria-label={k} className="input-field w-24" value={l[k]} onChange={e => cambiar(k, e.target.value)} /></td>
                    ))}
                    <td className="p-1"><select className="input-field" value={l.iva} onChange={e => cambiar("iva", e.target.value)}><option value="10">10%</option><option value="5">5%</option><option value="0">Exenta</option></select></td>
                    <td className="p-1 text-right font-mono">{formatPYG(subtotal(l))}</td>
                    <td className="p-1"><button type="button" className="text-red-600" onClick={() => setLineas(prev => prev.filter((_, j) => j !== i))}>Quitar</button></td>
                  </tr>
                )
              })}
            </tbody>
          </table>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {([["total_gravada_10", "Gravada 10% (factura)"], ["total_gravada_5", "Gravada 5% (factura)"], ["total_exenta", "Exenta (factura)"]] as const).map(([k, label]) => (
              <label key={k}>{label}<input type="number" min="0" className="input-field font-mono" value={f[k]} onChange={e => set(k, e.target.value)} /></label>
            ))}
            <div className={cuadra ? "text-emerald-600" : "text-red-600"}>
              Detalle {formatPYG(detalle)}<br />Factura {formatPYG(cabecera)}<br /><b>Diferencia {formatPYG(cabecera - detalle)}</b>
            </div>
          </div>
        </div>
        <div className="p-4 border-t flex justify-end gap-2">
          <button type="button" className="btn-ghost text-xs" onClick={onClose}>Cancelar</button>
          <button type="submit" className="btn-primary text-xs" disabled={busy || !cuadra || lineas.length === 0}>{busy ? "Registrando..." : "Registrar factura"}</button>
        </div>
      </form>
    </div>
  )
}
