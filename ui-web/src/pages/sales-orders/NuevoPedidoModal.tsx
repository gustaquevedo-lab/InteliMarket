import { useEffect, useRef, useState } from "react"
import { FORMAS_PAGO } from "../../utils/formaPago"
import { AlertTriangle, Loader2, Plus, Search, X } from "lucide-react"
import { api, type CotizacionPedido, type Product, type Quote, type Warehouse } from "../../api"
import CustomerSearchInput, { type CustomerOption } from "../../components/CustomerSearchInput"
import { Modal } from "../../components/Modal"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"

interface Linea { product_id: string; nombre: string; cantidad: number; actividad_id: string | null }
interface Vendedor { user_id?: string | null; nombre: string; funcionario_codigo?: string | null; warehouse_id?: string | null; activo?: boolean }

const LABEL = "block text-xs font-bold text-gray-600 dark:text-gray-300 mb-1"

/** Pedido tomado en la oficina, o cotización con los mismos precios (sin plazo, actividades ni reserva). Los precios, descuentos, IVA y disponible los calcula el servidor (`cotizar`),
 *  con el mismo cálculo que después graba el pedido: acá no se hace ninguna cuenta. */
export default function NuevoPedidoModal({ open, onClose, onCreated, cotizacion = false, desde = null }: {
  open: boolean; onClose: () => void; onCreated: () => void; cotizacion?: boolean; desde?: Quote | null
}) {
  const toast = useToast()
  const [cliente, setCliente] = useState<CustomerOption | null>(null)
  const [depositos, setDepositos] = useState<Warehouse[]>([])
  const [vendedores, setVendedores] = useState<Vendedor[]>([])
  const [deposito, setDeposito] = useState("")
  const [vendedor, setVendedor] = useState("")
  const [condicion, setCondicion] = useState("contado")
  const [forma, setForma] = useState("efectivo")
  const [plazo, setPlazo] = useState("")
  const [fechaEntrega, setFechaEntrega] = useState("")
  const [observaciones, setObservaciones] = useState("")
  const [verTodas, setVerTodas] = useState(false)
  const [lineas, setLineas] = useState<Linea[]>([])
  const [cot, setCot] = useState<CotizacionPedido | null>(null)
  const [cotizando, setCotizando] = useState(false)
  const [error, setError] = useState("")
  const [grabando, setGrabando] = useState(false)
  const [busqueda, setBusqueda] = useState("")
  const [encontrados, setEncontrados] = useState<Product[]>([])
  const pedido = useRef(0)

  useEffect(() => {
    if (!open) return
    setCliente(null); setVendedor(""); setCondicion("contado"); setPlazo(""); setFechaEntrega(""); setObservaciones("")
    if (desde) setCliente({ id: desde.customer_id!, razon_social: desde.customer?.razon_social, ruc: desde.customer?.ruc })
    setLineas((desde?.items || []).map((i) => ({ product_id: i.product_id!, nombre: i.descripcion || "", cantidad: Number(i.cantidad), actividad_id: null })))
    setCot(null); setError(""); setBusqueda(""); setEncontrados([])
    api.warehouses.list().then((l) => {
      const activos = l.filter((w) => w.activo !== false)
      setDepositos(activos)
      setDeposito(activos.find((w) => w.nombre === "Central")?.id || activos[0]?.id || "")
    }).catch(() => {})
    api.salesTargets.listReps().then((l) => setVendedores((l as Vendedor[]).filter((v) => v.activo !== false && v.funcionario_codigo))).catch(() => {})
  }, [open, desde])

  useEffect(() => {
    const q = busqueda.trim()
    if (q.length < 2) { setEncontrados([]); return }
    const t = setTimeout(() => {
      api.products.list({ search: q, activo: true, limit: 20 }).then(setEncontrados).catch(() => setEncontrados([]))
    }, 250)
    return () => clearTimeout(t)
  }, [busqueda])

  useEffect(() => {
    if (!cliente || lineas.length === 0) { setCot(null); setError(""); return }
    const n = ++pedido.current
    setCotizando(true)
    const t = setTimeout(() => {
      api.salesOrders.cotizar({
        customer_id: cliente.id, warehouse_id: deposito || undefined,
        items: lineas.map(({ product_id, cantidad, actividad_id }) => ({ product_id, cantidad, actividad_id })),
      }).then((c) => { if (n === pedido.current) { setCot(c); setError("") } })
        .catch((e) => { if (n === pedido.current) { setCot(null); setError(e?.message || "No se pudo calcular el pedido") } })
        .finally(() => { if (n === pedido.current) setCotizando(false) })
    }, 300)
    return () => clearTimeout(t)
  }, [cliente, deposito, lineas])

  const agregar = (p: Product) => {
    setBusqueda("")
    if (lineas.some((l) => l.product_id === p.id)) { toast.info("Ya está en el pedido", p.nombre); return }
    setLineas((prev) => [...prev, { product_id: p.id, nombre: p.nombre, cantidad: 1, actividad_id: null }])
  }
  const cambiar = (id: string, cambio: Partial<Linea>) =>
    setLineas((prev) => prev.map((l) => (l.product_id === id ? { ...l, ...cambio } : l)))
  const elegirVendedor = (codigo: string) => {
    setVendedor(codigo)
    const v = vendedores.find((x) => x.funcionario_codigo === codigo)
    if (v?.warehouse_id && depositos.some((d) => d.id === v.warehouse_id)) setDeposito(v.warehouse_id)
  }
  const elegirActividad = (id: string, productos: string[], elegida: boolean) =>
    setLineas((prev) => prev.map((l) =>
      elegida ? (l.actividad_id === id ? { ...l, actividad_id: null } : l)
        : productos.includes(l.product_id) ? { ...l, actividad_id: id } : l))

  const cortos = (cot?.items || []).filter((i) => i.disponible !== null && !i.bonificada && i.cantidad > i.disponible)
  const sinPrecio = (cot?.items || []).filter((i) => i.precio_unitario <= 0)
  const plazoNum = plazo ? Number(plazo) : null
  const superaPlazo = condicion === "credito" && !!cot && plazoNum !== null && plazoNum > cot.plazo_cliente
  const listo = !!cliente && !!deposito && !!cot && !cotizando && !cot.aviso && (cotizacion || cortos.length === 0) && sinPrecio.length === 0

  const grabar = async () => {
    if (!cliente || !cot) return
    setGrabando(true)
    try {
      if (cotizacion) {
        const q = await api.quotes.create({
          customer_id: cliente.id, valido_hasta: fechaEntrega || undefined, observaciones: observaciones || undefined,
          items: cot.items.map((i) => ({ product_id: i.product_id, descripcion: i.nombre, cantidad: i.cantidad, precio_unitario: i.precio_unitario, iva_tasa: i.iva_tasa })),
        })
        toast.success(`Cotización ${q.numero} creada`, formatPYG(Number(q.total)))
        onCreated()
        return
      }
      const v = vendedores.find((x) => x.funcionario_codigo === vendedor)
      const o = await api.salesOrders.create({
        customer_id: cliente.id, warehouse_id: deposito, condicion, forma_pago: forma,
        plazo_dias: condicion === "credito" && plazoNum ? plazoNum : undefined,
        fecha_entrega_solicitada: fechaEntrega || undefined, observaciones: observaciones || undefined,
        vendedor_codigo: v?.funcionario_codigo || undefined, vendedor_id: v?.user_id || undefined,
        items: lineas.map((l) => ({
          product_id: l.product_id, cantidad: l.cantidad, actividad_id: l.actividad_id,
          iva_tasa: cot.items.find((i) => i.product_id === l.product_id)?.iva_tasa ?? 10,
        })),
      })
      if (o.estado === "pendiente_aprobacion") toast.info(`Pedido ${o.numero} retenido`, "Quedó en la bandeja de aprobaciones")
      else toast.success(`Pedido ${o.numero} creado`, formatPYG(Number(o.total)))
      onCreated()
    } catch (e: any) {
      toast.error(cotizacion ? "No se pudo crear la cotización" : "No se pudo crear el pedido", e?.message)
    } finally {
      setGrabando(false)
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={cotizacion ? "Nueva cotización" : "Nuevo pedido"} size="2xl" closeOnOverlay={false}>
      <div className="space-y-4 min-h-[24rem] max-h-[70vh] overflow-y-auto pr-1">
        {desde ? <p className="text-sm"><span className={LABEL}>Cliente · cotización {desde.numero} por {formatPYG(Number(desde.total))}</span><b>{desde.customer?.razon_social}</b> · {desde.customer?.ruc}</p> : <CustomerSearchInput label="Cliente" required customerId={cliente?.id} onSelectCustomer={setCliente}
          onClear={() => setCliente(null)} placeholder="Nombre, RUC o código de cliente..." />}

        <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
          {!cotizacion && <label><span className={LABEL}>Vendedor</span>
            <select name="vendedor" className="input-field" value={vendedor} onChange={(e) => elegirVendedor(e.target.value)}>
              <option value="">Oficina</option>
              {vendedores.map((v) => <option key={v.funcionario_codigo} value={v.funcionario_codigo!}>{v.nombre}</option>)}
            </select></label>}
          <label><span className={LABEL}>Depósito</span>
            <select name="deposito" className="input-field" value={deposito} onChange={(e) => setDeposito(e.target.value)}>
              {depositos.map((d) => <option key={d.id} value={d.id}>{d.nombre}</option>)}
            </select></label>
          {!cotizacion && <label><span className={LABEL}>Condición</span>
            <select name="condicion" className="input-field" value={condicion} onChange={(e) => { setCondicion(e.target.value); setForma(FORMAS_PAGO[e.target.value][0][0]) }}>
              <option value="contado">Contado</option>
              <option value="credito">Crédito</option>
            </select></label>}
          {!cotizacion && <label><span className={LABEL}>Forma de pago</span>
            <select name="forma" className="input-field" value={forma} onChange={(e) => setForma(e.target.value)}>
              {FORMAS_PAGO[condicion].map(([v, n]) => <option key={v} value={v}>{n}</option>)}
            </select></label>}
          {condicion === "credito" && (
            <label><span className={LABEL}>Plazo (días)</span>
              <input name="plazo" type="number" min={1} max={90} className="input-field" value={plazo}
                placeholder={cot ? `${cot.plazo_cliente} del cliente` : "El del cliente"} onChange={(e) => setPlazo(e.target.value)} /></label>
          )}
          <label><span className={LABEL}>{cotizacion ? "Válida hasta" : "Entrega"}</span>
            <input name="entrega" type="date" className="input-field" value={fechaEntrega} onChange={(e) => setFechaEntrega(e.target.value)} /></label>
        </div>
        {[...(superaPlazo ? [`El cliente tiene ${cot!.plazo_cliente} días de plazo y pedís ${plazoNum}`] : []), ...(cot?.a_aprobacion || [])].map((m) => (
          <p key={m} className="flex items-center gap-2 text-xs font-bold text-amber-700 dark:text-amber-300">
            <AlertTriangle className="w-4 h-4 shrink-0" /> {m}: el pedido va a aprobación.
          </p>
        ))}

        <div>
          <span className={LABEL}>Productos</span>
          <div className="relative">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input name="producto" className="input-field pl-9" placeholder="Nombre, código o código de barras..." value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && encontrados[0]) { e.preventDefault(); agregar(encontrados[0]) } }} />
          </div>
          {busqueda.trim().length >= 2 && encontrados.length > 0 && (
            <div className="mt-1 max-h-44 overflow-y-auto rounded-lg border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800">
              {encontrados.map((p) => (
                <button key={p.id} type="button" onClick={() => agregar(p)}
                  className="w-full text-left px-3 py-2 text-sm hover:bg-primary/10 transition-colors">
                  {p.nombre} <span className="text-gray-400 text-xs">({p.sku})</span>
                </button>
              ))}
            </div>
          )}
        </div>

        {!cliente && lineas.length > 0 && <p className="text-xs text-gray-500">Elegí el cliente para ver sus precios.</p>}
        {(error || cot?.aviso) && <p className="text-sm font-bold text-red-600">{error || cot?.aviso}</p>}

        {lineas.length > 0 && (
          <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-gray-600">
            <table className="w-full text-sm">
              <thead>
                <tr className="bg-gray-50 dark:bg-gray-800/50 text-xs text-gray-500">
                  <th className="text-left px-3 py-2">Producto</th><th className="text-right px-3 py-2">Disponible</th>
                  <th className="text-right px-3 py-2">Cantidad</th><th className="text-right px-3 py-2">Precio</th>
                  <th className="text-right px-3 py-2">Descuento</th><th className="text-right px-3 py-2">Total</th><th className="w-10" />
                </tr>
              </thead>
              <tbody>
                {lineas.map((l) => {
                  const c = cot?.items.find((i) => i.product_id === l.product_id && !i.bonificada)
                  const corto = c && c.disponible !== null && l.cantidad > c.disponible
                  return (
                    <tr key={l.product_id} className="border-t border-gray-100 dark:border-gray-700">
                      <td className="px-3 py-2 font-medium">{l.nombre}
                        {!!c?.unidades_por_caja && c.unidades_por_caja > 1 && <span className="text-xs text-gray-400"> · caja de {c.unidades_por_caja}</span>}</td>
                      <td className={`px-3 py-2 text-right font-mono ${corto ? "text-red-600 font-bold" : "text-gray-500"}`}>{c?.disponible ?? "—"}</td>
                      <td className="px-3 py-2 text-right">
                        <input type="number" min={1} step={1} aria-label={`Cantidad de ${l.nombre}`} className="input-field text-right w-24 text-sm inline-block"
                          value={l.cantidad} onChange={(e) => cambiar(l.product_id, { cantidad: Math.max(1, Math.trunc(Number(e.target.value)) || 1) })} />
                      </td>
                      <td className="px-3 py-2 text-right font-mono">{c ? (c.precio_unitario > 0 ? formatPYG(c.precio_unitario) : <span className="text-red-600 font-bold">Sin precio</span>) : "—"}</td>
                      <td className="px-3 py-2 text-right font-mono">{c?.descuento_unitario ? `-${formatPYG(c.descuento_unitario)}` : "—"}</td>
                      <td className="px-3 py-2 text-right font-mono font-bold">{c ? formatPYG(c.total) : "—"}</td>
                      <td className="px-1"><button type="button" aria-label={`Quitar ${l.nombre}`} className="btn-ghost text-red-400 hover:text-red-600"
                        onClick={() => setLineas((prev) => prev.filter((x) => x.product_id !== l.product_id))}><X className="w-4 h-4" /></button></td>
                    </tr>
                  )
                })}
                {cot?.items.filter((i) => i.bonificada).map((b) => (
                  <tr key={`boni-${b.product_id}`} className="border-t border-gray-100 dark:border-gray-700 text-emerald-700 dark:text-emerald-300">
                    <td className="px-3 py-2">{b.nombre} · bonificado</td><td /><td className="px-3 py-2 text-right font-mono">{b.cantidad}</td>
                    <td /><td /><td className="px-3 py-2 text-right font-mono">{formatPYG(0)}</td><td />
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {!cotizacion && !!cot?.actividades.length && (
          <div>
            <span className={LABEL}>Actividades para este pedido (las que este cliente ya usó en 60 días)</span>
            <div className="grid md:grid-cols-2 gap-x-4 max-h-44 overflow-y-auto rounded-lg border border-gray-200 dark:border-gray-600 p-2">
              {cot.actividades.filter((a) => verTodas || a.usada || lineas.some((l) => l.actividad_id === a.id)).map((a) => {
                const elegida = lineas.some((l) => l.actividad_id === a.id)
                return (
                  <label key={a.id} className="flex items-start gap-2 py-1.5 text-sm cursor-pointer">
                    <input type="checkbox" className="mt-0.5" checked={elegida} onChange={() => elegirActividad(a.id, a.product_ids, elegida)} />
                    <span className={elegida ? "font-bold" : ""}>{a.nombre}
                      {!a.alcanza && <span className="block text-xs text-amber-700 dark:text-amber-300">Faltan {a.meta - a.lleva} unidades</span>}</span>
                  </label>
                )
              })}
              <button type="button" className="text-left py-1.5 text-sm font-bold text-primary" onClick={() => setVerTodas(!verTodas)}>
                {verTodas ? "Ver solo las de este cliente" : `Ver las ${cot.actividades.length} que alcanzan a estos productos`}
              </button>
            </div>
          </div>
        )}

        <label className="block"><span className={LABEL}>Observaciones</span>
          <textarea name="observaciones" className="input-field resize-none" rows={2} value={observaciones} onChange={(e) => setObservaciones(e.target.value)} /></label>
      </div>

      <div className="flex flex-wrap items-center gap-4 pt-4 mt-4 border-t border-gray-100 dark:border-gray-700">
        <div className="flex-1 min-w-[220px]">
          <div className="text-xs text-gray-500">
            {cotizando ? "Calculando..." : cot ? `IVA incluido: 10% ${formatPYG(cot.iva_10)} · 5% ${formatPYG(cot.iva_5)}${cot.descuento ? ` · Descuento ${formatPYG(cot.descuento)}` : ""}` : ""}
          </div>
          <div className="text-xl font-black font-mono text-primary">{formatPYG(cot?.total || 0)}</div>
          {!cotizacion && cortos.length > 0 && <div className="text-xs font-bold text-red-600">No hay stock suficiente de {cortos.map((c) => c.nombre).join(", ")}</div>}
        </div>
        <button type="button" onClick={onClose} className="btn-outline" disabled={grabando}>Cancelar</button>
        <button type="button" onClick={grabar} className="btn-primary flex items-center gap-2" disabled={!listo || grabando}>
          {grabando ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />} {cotizacion ? "Crear cotización" : "Crear pedido"}
        </button>
      </div>
    </Modal>
  )
}
