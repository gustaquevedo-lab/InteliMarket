import { useState, useEffect } from "react"
import { api } from "../../api"
import { compraDirectaApi } from "../../api/distribuidoraA"
import { useToast } from "../../context/ToastContext"
import { formatPYG, formatDate, getTodayAsuncion } from "../../utils/format"
import { gs } from "../../utils/money"

interface Linea { product_id: string; nombre: string; servicio: boolean; upc: string; cantidad: string; precio: string; total: string; iva: string }

const unidades = (l: Linea) => Number(l.cantidad || 0) * Number(l.upc || 1)
// Si la línea trae descuento o redondeo, manda el importe impreso en la factura
const subtotal = (l: Linea) => l.total !== "" ? Number(l.total) : gs(Number(l.cantidad || 0) * Number(l.precio || 0))

export default function FacturaDirectaModal({ onClose, onRegistrada }: { onClose: () => void; onRegistrada: (id: string) => void }) {
  const toast = useToast()
  const [suppliers, setSuppliers] = useState<any[]>([])
  const [warehouses, setWarehouses] = useState<any[]>([])
  const [timbrados, setTimbrados] = useState<any[]>([])
  const [f, setF] = useState({ supplier_id: "", warehouse_id: "", timbrado: "", numero_factura: "", tipo_comprobante: "factura", fecha_documento: getTodayAsuncion(), fecha_vencimiento: "", total_gravada_10: "", total_gravada_5: "", total_exenta: "" })
  const [lineas, setLineas] = useState<Linea[]>([])
  const [busqueda, setBusqueda] = useState("")
  const [resultados, setResultados] = useState<any[]>([])
  const [nuevo, setNuevo] = useState<{ timbrado: string; fecha_inicio: string; fecha_fin: string } | null>(null)
  const [aparte, setAparte] = useState(false)
  const [confirmaTimbrado, setConfirmaTimbrado] = useState(false)
  const [sinExistencia, setSinExistencia] = useState("")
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
    if (q.length < 3) return setResultados([])
    // Los gastos se cargan con servicios, y muchos figuran inactivos aunque se usen todos los días
    const [prods, servs] = await Promise.all([
      api.products.list({ search: q, tipo_producto: "producto", limit: 15 }).catch(() => []),
      api.products.list({ search: q, tipo_producto: "servicio", include_inactive: true, limit: 15 }).catch(() => []),
    ])
    setResultados([...prods, ...servs])
  }

  const agregar = (p: any) => {
    setLineas(prev => [...prev, { product_id: p.id, nombre: p.nombre, servicio: p.tipo === "servicio", upc: p.tipo === "servicio" ? "1" : String(Number(p.unidades_por_caja) || 1), cantidad: p.tipo === "servicio" ? "1" : "", precio: "", total: "", iva: String(Number(p.iva_tasa ?? 10)) }])
    setBusqueda("")
    setResultados([])
  }

  const cabecera = Number(f.total_gravada_10 || 0) + Number(f.total_gravada_5 || 0) + Number(f.total_exenta || 0)
  const detalle = lineas.reduce((a, l) => a + subtotal(l), 0)
  const tolerancia = Math.max(10, lineas.length)
  const porTasa = ([["10", "IVA 10%", f.total_gravada_10], ["5", "IVA 5%", f.total_gravada_5], ["0", "Exento", f.total_exenta]] as const)
    .map(([tasa, nombre, factura]) => ({ nombre, dif: Number(factura || 0) - lineas.filter(l => l.iva === tasa).reduce((a, l) => a + subtotal(l), 0) }))
    .filter(x => Math.abs(x.dif) > tolerancia)
  const cuadra = cabecera > 0 && porTasa.length === 0
  const timb = timbrados.find(t => t.timbrado === f.timbrado)
  const timbVencido = !!timb && (timb.fecha_fin < f.fecha_documento || (!timb.activo && timb.fecha_fin >= getTodayAsuncion()))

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
    const confirmado = sinExistencia !== ""
    if (!cuadra) return toast.error("No cuadra", `El detalle debe coincidir con los totales de la factura en cada tasa de IVA (tolerancia ${tolerancia} Gs).`)
    if (lineas.some(l => unidades(l) <= 0)) return toast.error("Cantidad vacía", "Cargue la cantidad en todas las líneas.")
    setBusy(true)
    try {
      const r = await compraDirectaApi.registrar({
        ...f, fecha_vencimiento: f.fecha_vencimiento || undefined, descuento_aparte: aparte, confirmar_timbrado: timbVencido && confirmaTimbrado, confirmar_sin_existencia: confirmado,
        total_gravada_10: Number(f.total_gravada_10 || 0), total_gravada_5: Number(f.total_gravada_5 || 0), total_exenta: Number(f.total_exenta || 0),
        items: lineas.map(l => ({ product_id: l.product_id, cantidad: Number(l.cantidad), unidades_empaque: Number(l.upc || 1), precio_unitario: Number(l.precio), total: l.total !== "" ? Number(l.total) : undefined, iva_tasa: Number(l.iva) })),
      })
      toast.success("Factura registrada", `${r.numero_factura} por ${formatPYG(r.total)}`)
      if (r.total > 0) onRegistrada(r.id)
      onClose()
    } catch (e: any) {
      if (/más que la existencia/.test(e?.message || "")) return setSinExistencia(e.message)
      toast.error("No se pudo registrar la factura", e?.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-overlay">
      <form className="modal-content max-w-5xl max-h-[92vh] overflow-y-auto" onSubmit={registrar}>
        <div className="p-6 border-b"><h3 className="text-lg font-bold text-gray-900 dark:text-white">Factura de proveedor (mercadería, gasto o nota de crédito)</h3></div>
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
            <label>Tipo de comprobante
              <select className="input-field" value={f.tipo_comprobante} onChange={e => set("tipo_comprobante", e.target.value)}>
                <option value="factura">Factura (mercadería o gasto)</option>
                <option value="nota_credito">Nota de crédito / devolución</option>
              </select>
            </label>
            <label>Vencimiento (vacío: plazo del proveedor)<input type="date" min={f.fecha_documento} className="input-field" value={f.fecha_vencimiento} onChange={e => set("fecha_vencimiento", e.target.value)} /></label>
            <label>Fecha del documento<input required type="date" className="input-field" value={f.fecha_documento} onChange={e => set("fecha_documento", e.target.value)} /></label>
            <label>Timbrado
              <select required className="input-field" value={f.timbrado} onChange={e => set("timbrado", e.target.value)}>
                <option value="">Seleccionar...</option>
                {timbrados.map(t => <option key={t.id} value={t.timbrado}>{t.timbrado} (vence {formatDate(`${t.fecha_fin}T12:00:00`)})</option>)}
              </select>
              {f.supplier_id && <button type="button" className="text-blue-600 mt-1" onClick={() => setNuevo({ timbrado: "", fecha_inicio: "", fecha_fin: "" })}>Registrar timbrado</button>}
              {timbVencido && <span className="flex items-center gap-1 text-amber-600 mt-1"><input type="checkbox" checked={confirmaTimbrado} onChange={e => setConfirmaTimbrado(e.target.checked)} aria-label="Confirmar timbrado vencido" />Figura vencido o de baja: usarlo igual</span>}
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
            <input className="input-field" placeholder="Buscar producto o gasto (3 letras o más)" value={busqueda} onChange={e => buscar(e.target.value)} />
            {resultados.map(p => <button type="button" key={p.id} className="block w-full text-left px-2 py-1 hover:bg-gray-100 dark:hover:bg-gray-800" onClick={() => agregar(p)}>{p.sku} · {p.nombre}{p.tipo === "servicio" ? " (gasto)" : ""}</button>)}
          </div>

          <table className="w-full text-left">
            <thead className="text-gray-500 uppercase text-[10px]"><tr><th className="p-1">Producto</th><th className="p-1">Cantidad</th><th className="p-1">Unid. por bulto</th><th className="p-1">Precio por bulto (IVA incl.)</th><th className="p-1">Importe si tiene descuento</th><th className="p-1">IVA</th><th className="p-1 text-right">Subtotal</th><th /></tr></thead>
            <tbody>
              {lineas.map((l, i) => {
                const cambiar = (k: keyof Linea, v: string) => setLineas(prev => prev.map((x, j) => (j === i ? { ...x, [k]: v } : x)))
                return (
                  <tr key={i} className="border-t border-gray-100 dark:border-gray-800">
                    <td className="p-1">{l.nombre}<div className="text-gray-400">{l.servicio ? "Gasto: no mueve stock" : `entran ${unidades(l)} unidades`}</div></td>
                    {(["cantidad", "upc", "precio", "total"] as const).map(k => (
                      <td key={k} className="p-1"><input type="number" min="0" step="any" required={k !== "total"} disabled={k === "upc" && l.servicio} aria-label={k} className="input-field w-24" value={l[k]} onChange={e => cambiar(k, e.target.value)} /></td>
                    ))}
                    <td className="p-1"><select className="input-field" value={l.iva} onChange={e => cambiar("iva", e.target.value)}><option value="10">10%</option><option value="5">5%</option><option value="0">Exenta</option></select></td>
                    <td className="p-1 text-right font-mono">{formatPYG(subtotal(l))}</td>
                    <td className="p-1"><button type="button" className="text-red-600" onClick={() => setLineas(prev => prev.filter((_, j) => j !== i))}>Quitar</button></td>
                  </tr>
                )
              })}
            </tbody>
          </table>

          <label className="flex items-center gap-2"><input type="checkbox" checked={aparte} onChange={e => setAparte(e.target.checked)} />El descuento es una bonificación (PARESA): no baja el costo, va a descuentos obtenidos</label>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            {([["total_gravada_10", "Total gravado 10%, IVA incluido"], ["total_gravada_5", "Total gravado 5%, IVA incluido"], ["total_exenta", "Total exento"]] as const).map(([k, label]) => (
              <label key={k}>{label}<input type="number" min="0" className="input-field font-mono" value={f[k]} onChange={e => set(k, e.target.value)} /></label>
            ))}
            <div className={cuadra ? "text-emerald-600" : "text-red-600"}>
              Detalle {formatPYG(detalle)}<br />Factura {formatPYG(cabecera)}<br /><b>{cuadra ? "Cuadra" : porTasa.map(x => `${x.nombre}: diferencia ${formatPYG(x.dif)}`).join(" · ") || "Falta el total de la factura"}</b>
            </div>
          </div>
        </div>
        {sinExistencia && <p className="px-6 pb-3 text-xs text-amber-600">{sinExistencia}. Si es mercadería que nunca llegó, vuelva a presionar para registrarla igual.</p>}
        <div className="p-4 border-t flex justify-end gap-2">
          <button type="button" className="btn-ghost text-xs" onClick={onClose}>Cancelar</button>
          <button type="submit" className="btn-primary text-xs" disabled={busy || !cuadra || lineas.length === 0 || (timbVencido && !confirmaTimbrado)}>{busy ? "Registrando..." : sinExistencia ? "Registrar igual" : "Registrar"}</button>
        </div>
      </form>
    </div>
  )
}
