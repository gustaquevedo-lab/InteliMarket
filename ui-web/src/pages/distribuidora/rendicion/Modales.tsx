import { useEffect, useState } from "react"
import { Loader2 } from "lucide-react"
import { api, type DocumentoPorCobrar, type FacturaPorPagar, type Funcionario, type LineaCaja, type PlanillaCaja, type RouteSession } from "../../../api"
import CustomerSearchInput, { type CustomerOption } from "../../../components/CustomerSearchInput"
import { Modal } from "../../../components/Modal"
import { useToast } from "../../../context/ToastContext"
import { formatDate, formatInputPYG, formatPYG } from "../../../utils/format"
import { gs } from "../../../utils/money"
import { useMotivosNota } from "../../../utils/motivosNota"
import { MOVIMIENTOS } from "./tipos"

export const CAMPO = "w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
const LABEL = "block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1"
const PRIMARIO = "rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"

export function Monto({ value, onChange, name, negativo = false }: { value: number; onChange: (n: number) => void; name: string; negativo?: boolean }) {
  const [menos, setMenos] = useState(value < 0)
  return (
    <input name={name} inputMode="numeric" placeholder="0" className={`${CAMPO} text-right font-mono`}
      value={(menos || value < 0 ? "-" : "") + (value ? formatInputPYG(Math.abs(value)).formatted : "")}
      onChange={(e) => {
        const n = formatInputPYG(e.target.value).numValue, neg = negativo && e.target.value.trim().startsWith("-")
        setMenos(neg); onChange(neg ? -n : n)
      }} />
  )
}

function Pie({ texto, ocupado, disabled, onClick }: { texto: string; ocupado?: boolean; disabled?: boolean; onClick: () => void }) {
  return (
    <div className="flex justify-end">
      <button type="button" className={PRIMARIO} disabled={disabled || ocupado} onClick={onClick}>
        {ocupado ? <Loader2 className="h-4 w-4 animate-spin" /> : texto}
      </button>
    </div>
  )
}

type Base = { session: RouteSession; onClose: () => void; onDone: () => void }
type Factura = PlanillaCaja["facturas"][number]

function useGuardar(onDone: () => void, onClose: () => void) {
  const toast = useToast()
  const [ocupado, setOcupado] = useState(false)
  const guardar = async <T,>(accion: () => Promise<T>, listo: string | ((r: T) => string)) => {
    setOcupado(true)
    try {
      const r = await accion()
      toast.success(typeof listo === "string" ? listo : listo(r))
      onDone(); onClose()
    } catch (e: any) {
      toast.error("No se pudo guardar", e?.message)
    } finally {
      setOcupado(false)
    }
  }
  return { ocupado, guardar }
}

export function CobroModal({ session, onClose, onDone }: Base) {
  const { ocupado, guardar } = useGuardar(onDone, onClose)
  const [cliente, setCliente] = useState<CustomerOption | null>(null)
  const [docs, setDocs] = useState<{ id: string; numero_documento: string; fecha_vencimiento: string | null; saldo_pendiente: number; dias_mora: number }[] | null>(null)
  const [pago, setPago] = useState<Record<string, number>>({})
  const [forma, setForma] = useState("efectivo")
  const [ch, setCh] = useState({ numero: "", banco: "", librador: "", vence: session.fecha })
  const [error, setError] = useState("")

  useEffect(() => {
    setDocs(null); setPago({}); setError("")
    if (!cliente) return
    api.accountsReceivable.pendingForCustomer(cliente.id).then(setDocs).catch((e) => setError(e?.message || "No se pudieron leer las cuentas del cliente"))
  }, [cliente])

  const total = Object.values(pago).reduce((a, b) => a + b, 0)
  const pasado = docs?.some((d) => (pago[d.id] || 0) > Number(d.saldo_pendiente))
  const faltaCheque = forma === "cheque" && (!ch.numero.trim() || !ch.banco.trim() || !ch.vence)

  return (
    <Modal open onClose={onClose} size="lg" closeOnOverlay={false} title="Cobro de facturas" subtitle="Se descuenta de la cuenta del cliente y entra en esta caja"
      footer={<div className="flex items-center justify-between gap-3"><span className="text-sm font-bold">Total {formatPYG(total)}</span>
        <Pie texto="Registrar cobro" ocupado={ocupado} disabled={!cliente || total <= 0 || pasado || faltaCheque} onClick={() => guardar(() => api.accountsReceivable.registerPayment({
          customer_id: cliente!.id, monto_total: total, forma_pago: forma, route_session_id: session.id, cobrador_id: session.cobrador_id,
          ...(forma === "cheque" ? { cheque_numero: ch.numero.trim(), cheque_banco: ch.banco.trim(), cheque_librador: ch.librador.trim() || cliente!.razon_social, cheque_fecha_cobro: ch.vence } : {}),
          allocations: Object.entries(pago).filter(([, m]) => m > 0).map(([accounts_receivable_id, monto]) => ({ accounts_receivable_id, monto })),
        }), "Cobro registrado")} /></div>}>
      <div className="min-h-[22rem] space-y-4">
        <CustomerSearchInput label="Cliente" customerId={cliente?.id} onSelectCustomer={setCliente} onClear={() => setCliente(null)} autoFocus />
        {error && <p className="text-sm text-red-600">{error}</p>}
        {cliente && !docs && !error && <Loader2 className="h-5 w-5 animate-spin text-slate-400" />}
        {docs?.length === 0 && <p className="text-sm text-slate-500">Este cliente no tiene facturas pendientes.</p>}
        {!!docs?.length && (
          <div className="max-h-64 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-slate-50 dark:bg-slate-800 text-xs text-slate-500"><tr><th className="p-2 text-left">Factura</th><th className="p-2 text-left">Vence</th><th className="p-2 text-right">Saldo</th><th className="w-40 p-2 text-right">Cobra</th></tr></thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id} className="border-t border-slate-100 dark:border-slate-800">
                    <td className="p-2 font-mono">{d.numero_documento}</td>
                    <td className={`p-2 ${d.dias_mora > 0 ? "text-red-600" : ""}`}>{formatDate(d.fecha_vencimiento)}</td>
                    <td className="p-2 text-right"><button type="button" className="font-mono text-blue-600 hover:underline" title="Cobrar todo el saldo" onClick={() => setPago((p) => ({ ...p, [d.id]: Number(d.saldo_pendiente) }))}>{formatPYG(d.saldo_pendiente)}</button></td>
                    <td className="p-2"><Monto name={`cobra-${d.numero_documento}`} value={pago[d.id] || 0} onChange={(n) => setPago((p) => ({ ...p, [d.id]: n }))} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {pasado && <p className="text-sm text-red-600">Hay una factura con más cobro que saldo.</p>}
        <div className="flex gap-4 text-sm">
          {[["efectivo", "Efectivo"], ["cheque", "Cheque"]].map(([v, l]) => (
            <label key={v} className="flex items-center gap-2"><input type="radio" name="forma" checked={forma === v} onChange={() => setForma(v)} /> {l}</label>
          ))}
        </div>
        {forma === "cheque" && (
          <div className="grid grid-cols-2 gap-3">
            <div><label className={LABEL}>Número</label><input name="ch-numero" className={CAMPO} value={ch.numero} onChange={(e) => setCh({ ...ch, numero: e.target.value })} /></div>
            <div><label className={LABEL}>Banco</label><input name="ch-banco" className={CAMPO} value={ch.banco} onChange={(e) => setCh({ ...ch, banco: e.target.value })} /></div>
            <div><label className={LABEL}>Librador (si no es el cliente)</label><input name="ch-librador" className={CAMPO} value={ch.librador} onChange={(e) => setCh({ ...ch, librador: e.target.value })} /></div>
            <div><label className={LABEL}>Fecha de cobro</label><input name="ch-vence" type="date" className={CAMPO} value={ch.vence} onChange={(e) => setCh({ ...ch, vence: e.target.value })} /></div>
          </div>
        )}
      </div>
    </Modal>
  )
}

export function FirmaModal({ session, factura, onClose, onDone }: Base & { factura: Factura }) {
  const { ocupado, guardar } = useGuardar(onDone, onClose)
  const queda = factura.total - factura.devuelto
  const [monto, setMonto] = useState(queda)
  const [motivo, setMotivo] = useState("")
  return (
    <Modal open onClose={onClose} title="Factura firmada" subtitle={`${factura.numero} · ${factura.cliente || ""}`}
      footer={<Pie texto="Dejar por cobrar" ocupado={ocupado} disabled={monto <= 0 || monto > queda || (!factura.puede_firmar && !motivo.trim())} onClick={() => guardar(() => api.distribuidora.rutaCaja.firmarFactura({
        sale_id: factura.sale_id, route_session_id: session.id, cobrador_id: session.cobrador_id, monto, override_motivo: motivo.trim() || undefined,
      }), "La factura quedó por cobrar")} />}>
      <div className="space-y-4">
        <p className="text-sm text-slate-600 dark:text-slate-300">El cliente firmó en lugar de pagar. Lo firmado pasa a su cuenta y no se le pide al cobrador.</p>
        <div><label className={LABEL}>Monto firmado (queda {formatPYG(queda)})</label><Monto name="firmado" value={monto} onChange={setMonto} /></div>
        {!factura.puede_firmar && (
          <div><label className={LABEL}>Este cliente no está habilitado para firmar. Motivo de la excepción (la aprueba un encargado)</label>
            <input name="motivo-firma" className={CAMPO} value={motivo} onChange={(e) => setMotivo(e.target.value)} /></div>
        )}
      </div>
    </Modal>
  )
}

type FacturaVieja = { id: string; numero: string; factura_numero?: string | null; fecha: string; total: number; condicion: string }

/** Nota de crédito de una factura que salió en otra caja: se busca por cliente y la rinde esta caja. */
export function NotaOtraFacturaModal(base: Base & { propias: Factura[] }) {
  const [cliente, setCliente] = useState<CustomerOption | null>(null)
  const [facturas, setFacturas] = useState<FacturaVieja[] | null>(null)
  const [filtro, setFiltro] = useState("")
  const [error, setError] = useState("")
  const [elegida, setElegida] = useState<FacturaVieja | null>(null)

  useEffect(() => {
    setFacturas(null); setError(""); setFiltro("")
    if (!cliente) return
    let vivo = true
    api.sales.list({ customer_id: cliente.id, tipo_comprobante: "factura", all_dates: true, limit: 200 })
      .then((l) => vivo && setFacturas((l as unknown as FacturaVieja[]).filter((f) => !base.propias.some((p) => p.sale_id === f.id))))
      .catch((e) => vivo && setError(e?.message || "No se pudieron leer las facturas del cliente"))
    return () => { vivo = false }
  }, [cliente])

  const numero = (f: FacturaVieja) => f.factura_numero || f.numero
  if (elegida) return <DevolucionModal {...base} otraCaja firmadas={base.propias.filter((f) => f.customer_id === cliente!.id && (f.condicion === "credito" || f.firmado != null))} factura={{ sale_id: elegida.id, numero: numero(elegida), customer_id: cliente!.id, cliente: cliente!.razon_social } as Factura} />
  const ver = (facturas || []).filter((f) => numero(f).includes(filtro.trim()))
  return (
    <Modal open onClose={base.onClose} size="lg" closeOnOverlay={false} title="Nota de crédito de otra factura" subtitle="Una factura entregada antes, en otra carga">
      <div className="min-h-[22rem] space-y-4">
        <CustomerSearchInput label="Cliente" customerId={cliente?.id} onSelectCustomer={setCliente} onClear={() => setCliente(null)} autoFocus />
        {error && <p className="text-sm text-red-600">{error}</p>}
        {cliente && !facturas && !error && <Loader2 className="h-5 w-5 animate-spin text-slate-400" />}
        {facturas?.length === 0 && <p className="text-sm text-slate-500">Este cliente no tiene otras facturas.</p>}
        {!!facturas?.length && <>
          <div><label className={LABEL}>Número de factura</label><input name="filtro-factura" inputMode="numeric" className={CAMPO} value={filtro} onChange={(e) => setFiltro(e.target.value)} placeholder="Los últimos números alcanzan" /></div>
          <div className="max-h-72 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700">
            <table className="w-full text-sm"><tbody>{ver.map((f) => (
              <tr key={f.id} data-vieja={numero(f)} className="border-t border-slate-100 dark:border-slate-800 first:border-0">
                <td className="p-2 font-mono text-xs">{numero(f)}</td>
                <td className="p-2">{formatDate(f.fecha)}</td>
                <td className="p-2 text-xs capitalize">{f.condicion}</td>
                <td className="p-2 text-right font-mono">{formatPYG(f.total)}</td>
                <td className="p-2 text-right"><button type="button" className="text-xs font-semibold text-blue-600 hover:underline" onClick={() => setElegida(f)}>Elegir</button></td>
              </tr>))}</tbody></table>
            {!ver.length && <p className="p-3 text-sm text-slate-500">Ninguna factura con ese número entre las últimas {facturas.length}.</p>}
          </div>
        </>}
      </div>
    </Modal>
  )
}

export function DevolucionModal({ session, factura, otraCaja, firmadas = [], onClose, onDone }: Base & { factura: Factura; otraCaja?: boolean; firmadas?: Factura[] }) {
  const toast = useToast()
  const { ocupado, guardar } = useGuardar(onDone, onClose)
  const [items, setItems] = useState<any[] | null>(null)
  const [cant, setCant] = useState<Record<string, string>>({})
  const { para: motivosPara, nombre: nombreMotivo, error: errorMotivos } = useMotivosNota()
  const [motivo, setMotivo] = useState("")
  const [descuento, setDescuento] = useState(false)
  const [destino, setDestino] = useState("")
  const [monto, setMonto] = useState(0)
  const [tasa, setTasa] = useState("10")
  useEffect(() => { api.sales.getItems(factura.sale_id).then(setItems).catch((e) => { setItems([]); toast.error("No se pudo leer la factura", e?.message) }) }, [factura.sale_id])

  const n = (id: string) => Number((cant[id] || "").replace(",", ".")) || 0
  const neto = (i: any) => (Number(i.cantidad) > 0 ? Number(i.total) / Number(i.cantidad) : 0)
  const lineas = (items || []).filter((i) => n(i.id) > 0)
  const total = descuento ? monto : lineas.reduce((a, i) => a + gs(neto(i) * n(i.id)), 0)
  const pasado = !descuento && lineas.some((i) => n(i.id) > i.cantidad_disponible)

  const crear = async () => {
    const r = await api.returns.create({
      sale_id: factura.sale_id, customer_id: factura.customer_id, motivo, route_session_id: session.id, aplicar_a_sale_id: destino || undefined,
      ...(descuento ? { es_descuento: true, tipo: "descuento", monto_descuento: monto, iva_tasa_descuento: Number(tasa), items: [] }
        : { items: lineas.map((i) => ({ sale_item_id: i.id, product_id: i.product_id, cantidad: n(i.id), precio_unitario: i.precio_unitario, iva_tasa: i.iva_tasa, condicion: "buen_estado" })) }),
    } as any)
    await api.returns.approve(r.id).catch(() => toast.warning("Devolución pendiente", "Se descuenta de la caja cuando un encargado la apruebe en Devoluciones."))
  }

  return (
    <Modal open onClose={onClose} size="lg" closeOnOverlay={false} title={otraCaja ? "Nota de crédito de otra factura" : "Devolución"} subtitle={`${factura.numero} · ${factura.cliente || ""}`}
      footer={<div className="flex items-center justify-between"><span className="text-sm font-bold">Devuelve {formatPYG(total)}</span><Pie texto="Registrar devolución" ocupado={ocupado} disabled={total <= 0 || pasado || !motivo} onClick={() => guardar(crear, "Devolución registrada")} /></div>}>
      {!items ? <Loader2 className="h-5 w-5 animate-spin text-slate-400" /> : (
        <div className="space-y-4">
          <div className="flex items-end gap-3">
            <div className="flex-1"><label className={LABEL}>Motivo</label><select name="motivo-dev" className={CAMPO} value={motivo} onChange={(e) => setMotivo(e.target.value)}><option value="">Elegí el motivo</option>{motivosPara(descuento).map((m) => <option key={m.codigo} value={m.codigo}>{nombreMotivo(m.codigo)}</option>)}</select>{errorMotivos && <p className="mt-1 text-xs text-red-600">{errorMotivos}</p>}</div>
            {!descuento && <button type="button" className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-semibold" onClick={() => setCant(Object.fromEntries(items.map((i) => [i.id, String(i.cantidad_disponible)])))}>Devuelve todo</button>}
          </div>
          {otraCaja && <>
            {firmadas.length > 0 && <div><label className={LABEL}>¿Cómo se le reconoce al cliente?</label>
              <select name="aplicar-a" className={CAMPO} value={destino} onChange={(e) => setDestino(e.target.value)}>
                <option value="">Se le devuelve en esta caja</option>
                {firmadas.map((f) => <option key={f.sale_id} value={f.sale_id}>Se descuenta de la factura {f.numero} que firma ({formatPYG(f.firmado ?? f.total)})</option>)}
              </select></div>}
            <p className="rounded-lg bg-blue-50 p-3 text-sm text-blue-900 dark:bg-blue-950 dark:text-blue-100">{destino ? "El cliente queda debiendo menos por la factura elegida. El efectivo de la caja no cambia." : <>Baja lo que hay que entregar en esta caja. Si al cliente no se le devuelve efectivo, cargá después un <b>Otro ingreso</b> por el mismo monto en la cuenta de notas a aplicar. La deuda de la factura no cambia.</>}</p>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="solo-descuento" checked={descuento} onChange={(e) => { setDescuento(e.target.checked); setMotivo("") }} /> Es un descuento: no vuelve mercadería</label>
          </>}
          {descuento ? (
            <div className="flex gap-3">
              <div className="flex-1"><label className={LABEL}>Monto con IVA</label><Monto name="monto-descuento" value={monto} onChange={setMonto} /></div>
              <div className="w-32"><label className={LABEL}>IVA</label><select name="iva-descuento" className={CAMPO} value={tasa} onChange={(e) => setTasa(e.target.value)}><option value="10">10 %</option><option value="5">5 %</option><option value="0">Exento</option></select></div>
            </div>
          ) : <table className="w-full text-sm">
            <thead className="text-xs text-slate-500"><tr><th className="p-2 text-left">Producto</th><th className="p-2 text-right">Facturado</th><th className="p-2 text-right">Precio</th><th className="w-28 p-2 text-right">Devuelve</th></tr></thead>
            <tbody>{items.map((i) => (
              <tr key={i.id} className="border-t border-slate-100 dark:border-slate-800">
                <td className="p-2">{i.descripcion}</td>
                <td className="p-2 text-right">{Number(i.cantidad_disponible).toLocaleString("es-PY")}</td>
                <td className="p-2 text-right font-mono">{formatPYG(gs(neto(i)))}</td>
                <td className="p-2"><input name={`dev-${i.product_sku || i.id}`} inputMode="decimal" className={`${CAMPO} text-right ${n(i.id) > i.cantidad_disponible ? "border-red-500" : ""}`} value={cant[i.id] || ""} onChange={(e) => setCant({ ...cant, [i.id]: e.target.value })} /></td>
              </tr>))}</tbody>
          </table>}
        </div>
      )}
    </Modal>
  )
}

function CuentaInput({ banco, value, onChange }: { banco: boolean; value: { codigo: string; nombre: string } | null; onChange: (c: { codigo: string; nombre: string } | null) => void }) {
  const [q, setQ] = useState("")
  const [op, setOp] = useState<{ codigo: string; nombre: string }[]>([])
  useEffect(() => {
    if (value || (!banco && q.trim().length < 2)) { setOp([]); return }
    let vivo = true
    const t = setTimeout(() => api.distribuidora.rutaCaja.cuentas(q.trim(), banco).then((r) => vivo && setOp(r)).catch(() => vivo && setOp([])), 200)
    return () => { vivo = false; clearTimeout(t) }
  }, [q, banco, value])
  if (value) return (
    <div className="flex items-center justify-between rounded-lg border border-slate-300 dark:border-slate-700 px-3 py-2 text-sm">
      <span><b className="font-mono">{value.codigo}</b> {value.nombre}</span>
      <button type="button" className="text-xs font-semibold text-blue-600" onClick={() => onChange(null)}>Cambiar</button>
    </div>
  )
  return (
    <div>
      <input name="cuenta" className={CAMPO} placeholder={banco ? "Banco o número de cuenta" : "Número o nombre de la cuenta: combustible, flete, 41125..."} value={q} onChange={(e) => setQ(e.target.value)} />
      {op.length > 0 && <div className="mt-1 max-h-44 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700">
        {op.map((c) => <button type="button" key={c.codigo} className="block w-full px-3 py-1.5 text-left text-sm hover:bg-blue-50 dark:hover:bg-slate-800" onClick={() => onChange(c)}><b className="font-mono">{c.codigo}</b> {c.nombre}</button>)}
      </div>}
    </div>
  )
}

function DocumentoInput({ tipo, value, onChange }: { tipo: string; value: DocumentoPorCobrar | null; onChange: (d: DocumentoPorCobrar | null) => void }) {
  const [q, setQ] = useState("")
  const [op, setOp] = useState<DocumentoPorCobrar[] | null>(null)
  useEffect(() => {
    if (value || q.trim().length < 2) { setOp(null); return }
    let vivo = true
    const t = setTimeout(() => api.distribuidora.rutaCaja.documentosPorCobrar(tipo, q.trim()).then((r) => vivo && setOp(r)).catch(() => vivo && setOp([])), 200)
    return () => { vivo = false; clearTimeout(t) }
  }, [q, tipo, value])
  if (value) return (
    <div className="flex items-center justify-between rounded-lg border border-slate-300 dark:border-slate-700 px-3 py-2 text-sm">
      <span><b className="font-mono">{value.numero}</b> {value.cliente} · saldo {formatPYG(value.saldo)}</span>
      <button type="button" className="text-xs font-semibold text-blue-600" onClick={() => onChange(null)}>Cambiar</button>
    </div>
  )
  return (
    <div>
      <input name="documento" className={CAMPO} placeholder="Cliente, código o número del documento" value={q} onChange={(e) => setQ(e.target.value)} />
      {op && <div className="mt-1 max-h-44 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700">
        {op.length === 0 && <p className="px-3 py-1.5 text-sm text-slate-500">No hay documentos por cobrar con ese dato.</p>}
        {op.map((d) => <button type="button" key={d.id} className="flex w-full justify-between gap-3 px-3 py-1.5 text-left text-sm hover:bg-blue-50 dark:hover:bg-slate-800" onClick={() => onChange(d)}>
          <span><b className="font-mono">{d.numero}</b> {d.cliente}{d.banco ? ` · ${d.banco}` : ""} · vence {formatDate(d.vencimiento)}</span><span className="font-mono">{formatPYG(d.saldo)}</span></button>)}
      </div>}
      <p className="mt-1 text-xs text-slate-500">Al autorizarse la rendición queda cobrado. Si no lo elegís, el cobro entra en la caja pero el documento sigue pendiente.</p>
    </div>
  )
}

/** Cheque recibido por facturas de contado, o cualquier otro movimiento de la caja. Queda en el borrador hasta enviar la rendición. */
function FuncionarioInput({ value, onChange }: { value: Funcionario | null; onChange: (f: Funcionario | null) => void }) {
  const [gente, setGente] = useState<Funcionario[] | null>(null)
  const [error, setError] = useState("")
  const [q, setQ] = useState("")
  useEffect(() => { api.distribuidora.rutaCaja.funcionarios().then(setGente).catch((e) => setError(e?.message || "No se pudo leer la lista de funcionarios")) }, [])
  if (value) return (
    <div className="flex items-center justify-between rounded-lg border border-slate-300 dark:border-slate-700 px-3 py-2 text-sm">
      <span><b className="font-mono">{value.codigo}</b> {value.nombre}</span>
      <button type="button" className="text-xs font-semibold text-blue-600" onClick={() => onChange(null)}>Cambiar</button>
    </div>
  )
  const b = q.trim().toLowerCase()
  const op = b ? (gente || []).filter((f) => f.codigo.startsWith(b) || f.cedula?.startsWith(b) || b.split(/\s+/).every((p) => f.nombre.toLowerCase().includes(p))).slice(0, 30) : []
  return (
    <div>
      <input name="funcionario" className={CAMPO} placeholder="Nombre, código o cédula" value={q} onChange={(e) => setQ(e.target.value)} />
      {error && <p className="mt-1 text-sm text-red-600">{error}</p>}
      {b && gente && <div className="mt-1 max-h-44 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700">
        {op.length === 0 && <p className="px-3 py-1.5 text-sm text-slate-500">No hay nadie con ese dato. Si es nuevo, cargalo en Cuenta del personal.</p>}
        {op.map((f) => <button type="button" key={f.codigo} data-funcionario={f.codigo} className="block w-full px-3 py-1.5 text-left text-sm hover:bg-blue-50 dark:hover:bg-slate-800" onClick={() => onChange(f)}><b className="font-mono">{f.codigo}</b> {f.nombre}</button>)}
      </div>}
    </div>
  )
}

export function LineaModal({ cheque, session, onClose, onAdd }: { cheque: boolean; session: RouteSession; onClose: () => void; onAdd: (l: LineaCaja) => void }) {
  const [tipo, setTipo] = useState(cheque ? "cheque" : "gasto")
  const [l, setL] = useState({ concepto: "", numero: "", banco: "", vencimiento: session.fecha, monto: 0, cuotas: 1 })
  const [persona, setPersona] = useState<Funcionario | null>(null)
  const [cliente, setCliente] = useState<CustomerOption | null>(null)
  const [cuenta, setCuenta] = useState<{ codigo: string; nombre: string } | null>(null)
  const [doc, setDoc] = useState<DocumentoPorCobrar | null>(null)
  const m = MOVIMIENTOS.find((x) => x.tipo === tipo)
  const pasado = !!doc && l.monto > doc.saldo
  const listo = l.monto > 0 && !pasado && (cheque ? cliente && l.numero.trim() && l.banco.trim() && l.vencimiento : l.concepto.trim() && (!m?.cuenta || cuenta) && (!m?.cliente || cliente) && (tipo !== "cheque_devuelto" || l.numero.trim()) && (!m?.persona || (persona && l.vencimiento && l.cuotas >= 1 && l.cuotas <= 24)))
  return (
    <Modal open onClose={onClose} closeOnOverlay={false} title={cheque ? "Cheque recibido" : "Otro movimiento de la caja"} subtitle={cheque ? "Pago de facturas de contado de esta carga" : undefined}
      footer={<Pie texto="Agregar" disabled={!listo} onClick={() => {
        onAdd({ tipo, monto: l.monto, numero: l.numero.trim() || undefined, concepto: l.concepto.trim() || (cheque ? cliente!.razon_social?.slice(0, 150) : undefined),
          ...(cheque ? { banco: l.banco.trim(), vencimiento: l.vencimiento, customer_id: cliente!.id, cliente: cliente!.razon_social } : {}),
          ...(m?.persona && persona ? { employee_codigo: persona.codigo, funcionario: persona.nombre, cuotas: l.cuotas, vencimiento: l.vencimiento } : {}),
          ...(m?.cliente && cliente ? { customer_id: cliente.id, cliente: cliente.razon_social } : {}),
          ...(doc ? { check_id: doc.id, customer_id: doc.customer_id, cliente: doc.cliente } : {}),
          ...(m?.cuenta && cuenta ? { account_code: cuenta.codigo, account_name: cuenta.nombre.slice(0, 150) } : {}) })
        onClose()
      }} />}>
      <div className="space-y-4">
        {!cheque && <div><label className={LABEL}>Qué es</label><select name="tipo" className={CAMPO} value={tipo} onChange={(e) => { setTipo(e.target.value); setCuenta(null); setDoc(null) }}>{MOVIMIENTOS.filter((x) => !x.factura).map((x) => <option key={x.tipo} value={x.tipo}>{x.label}</option>)}</select></div>}
        {(cheque || m?.cliente) && <CustomerSearchInput label="Cliente" customerId={cliente?.id} onSelectCustomer={setCliente} onClear={() => setCliente(null)} autoFocus={cheque} />}
        {m?.persona && !cheque && <div><label className={LABEL}>Funcionario</label><FuncionarioInput value={persona} onChange={setPersona} /></div>}
        {m?.documento && !cheque && <div><label className={LABEL}>Documento que se cobra</label><DocumentoInput key={tipo} tipo={tipo} value={doc} onChange={(d) => {
          setDoc(d); if (d) setL({ ...l, numero: d.numero.slice(0, 50), monto: d.saldo, concepto: [d.cliente, d.banco].filter(Boolean).join(" · ").slice(0, 255) })
        }} /></div>}
        <div><label className={LABEL}>{cheque ? "Librador (si no es el cliente)" : m?.pide}</label><input name="concepto" maxLength={cheque ? 150 : 255} className={CAMPO} value={l.concepto} onChange={(e) => setL({ ...l, concepto: e.target.value })} /></div>
        {m?.cuenta && <div><label className={LABEL}>{m.cuenta === "banco" ? "Cuenta bancaria" : "Cuenta contable"}</label><CuentaInput key={tipo} banco={m.cuenta === "banco"} value={cuenta} onChange={setCuenta} /></div>}
        <div className="grid grid-cols-2 gap-3">
          <div><label className={LABEL}>{cheque || tipo === "cheque_devuelto" ? "Número de cheque" : "Número de comprobante (opcional)"}</label><input name="numero" maxLength={50} className={CAMPO} value={l.numero} onChange={(e) => setL({ ...l, numero: e.target.value })} /></div>
          <div><label className={LABEL}>Monto</label><Monto name="monto" value={l.monto} onChange={(monto) => setL({ ...l, monto })} /></div>
          {m?.persona && !cheque && <>
            <div><label className={LABEL}>Se descuenta desde</label><input name="descuenta" type="date" className={CAMPO} value={l.vencimiento} onChange={(e) => setL({ ...l, vencimiento: e.target.value })} /></div>
            <div><label className={LABEL}>Cuotas mensuales</label><input name="cuotas" type="number" min={1} max={24} className={CAMPO} value={l.cuotas || ""} onChange={(e) => setL({ ...l, cuotas: Math.trunc(Number(e.target.value)) })} /></div>
          </>}
          {cheque && <>
            <div><label className={LABEL}>Banco</label><input name="banco" maxLength={100} className={CAMPO} value={l.banco} onChange={(e) => setL({ ...l, banco: e.target.value })} /></div>
            <div><label className={LABEL}>Fecha de cobro</label><input name="vence" type="date" className={CAMPO} value={l.vencimiento} onChange={(e) => setL({ ...l, vencimiento: e.target.value })} /></div>
          </>}
        </div>
        {pasado && <p className="text-sm text-red-600">El cobro pasa el saldo del documento.</p>}
      </div>
    </Modal>
  )
}

/** Pago a proveedores: se eligen las facturas y cada una es una línea de la caja. Las notas de crédito del proveedor restan. */
export function PagoProveedorModal({ cargadas, onClose, onAdd }: { cargadas: LineaCaja[]; onClose: () => void; onAdd: (l: LineaCaja[]) => void }) {
  const [todas, setTodas] = useState<FacturaPorPagar[] | null>(null)
  const [error, setError] = useState("")
  const [prov, setProv] = useState("")
  const [filtro, setFiltro] = useState("")
  const [paga, setPaga] = useState<Record<string, number>>({})
  const [ret, setRet] = useState<Record<string, { monto: number; numero: string }>>({})
  useEffect(() => {
    const ya = new Set(cargadas.map((l) => l.supplier_invoice_id).filter(Boolean))
    api.distribuidora.rutaCaja.facturasPorPagar().then((r) => setTodas(r.filter((f) => !ya.has(f.id)))).catch((e) => setError(e?.message || "No se pudieron leer las cuentas a pagar"))
  }, [])
  const proveedores = [...new Map((todas || []).map((f) => [f.supplier_id, f])).values()]
  const q = filtro.trim().toLowerCase()
  const hallados = q ? proveedores.filter((p) => p.proveedor.toLowerCase().includes(q) || p.ruc?.includes(q) || todas!.some((f) => f.supplier_id === p.supplier_id && f.numero.includes(q))) : proveedores
  const docs = (todas || []).filter((f) => f.supplier_id === prov)
  const signo = (f: FacturaPorPagar) => (f.saldo < 0 ? -1 : 1)
  const elegidas = docs.filter((f) => f.id in paga)
  const total = elegidas.reduce((a, f) => a + signo(f) * paga[f.id], 0)
  const pasado = elegidas.some((f) => paga[f.id] > Math.abs(f.saldo))
  const vacio = elegidas.some((f) => paga[f.id] <= 0)
  const p = proveedores.find((x) => x.supplier_id === prov)
  const retenidas = elegidas.filter((f) => f.id in ret)
  const retenido = retenidas.reduce((a, f) => a + ret[f.id].monto, 0)
  const malRetenida = retenidas.some((f) => ret[f.id].monto <= 0 || ret[f.id].monto >= paga[f.id] || !ret[f.id].numero.trim())
  return (
    <Modal open onClose={onClose} size="lg" closeOnOverlay={false} title="Pago a proveedor" subtitle={p ? p.proveedor : "Elegí a quién se le paga"}
      footer={<div className="flex items-center justify-between gap-3"><span data-dato="total-pago" className="text-sm font-bold">Total {formatPYG(total)}{retenido > 0 && <span className="font-normal"> · retenido {formatPYG(retenido)} · se entrega {formatPYG(total - retenido)}</span>}</span>
        <Pie texto="Agregar" disabled={!elegidas.length || malRetenida || pasado || vacio || !p?.cuenta} onClick={() => {
          onAdd([...elegidas.map((f) => ({ tipo: "pago_proveedor", monto: signo(f) * paga[f.id], numero: f.numero.slice(0, 50), concepto: f.proveedor.slice(0, 255), account_code: f.cuenta, supplier_invoice_id: f.id })),
            ...retenidas.map((f) => ({ tipo: "otro_ingreso", monto: ret[f.id].monto, numero: ret[f.id].numero.trim(), concepto: `Retención a ${f.proveedor} Fact. ${f.numero}`.slice(0, 255), account_code: f.retencion!.cuenta, account_name: f.retencion!.nombre }))])
          onClose()
        }} /></div>}>
      <div className="min-h-[22rem] space-y-3">
        {error && <p className="text-sm text-red-600">{error}</p>}
        {!todas && !error && <Loader2 className="h-5 w-5 animate-spin text-slate-400" />}
        {todas && !prov && <>
          <input name="proveedor" autoFocus placeholder="Nombre, RUC o número de factura" className={CAMPO} value={filtro} onChange={(e) => setFiltro(e.target.value)} />
          <div className="max-h-72 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200 dark:divide-slate-800 dark:border-slate-700">
            {hallados.map((x) => { const l = todas.filter((f) => f.supplier_id === x.supplier_id); return (
              <button key={x.supplier_id} type="button" data-proveedor={x.supplier_id} className="flex w-full justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-slate-50 dark:hover:bg-slate-800" onClick={() => { setProv(x.supplier_id); setPaga({}); setRet({}) }}>
                <span>{x.proveedor}<span className="block text-xs text-slate-500">{l.length} {l.length === 1 ? "documento" : "documentos"}</span></span><span className="whitespace-nowrap font-mono">{formatPYG(l.reduce((a, f) => a + f.saldo, 0))}</span>
              </button>) })}
            {!hallados.length && <p className="p-3 text-sm text-slate-500">No hay facturas por pagar con ese dato. Si la factura todavía no está, cargala primero en Compras.</p>}
          </div></>}
        {p && <>
          <button type="button" className="text-sm font-semibold text-blue-600 hover:underline" onClick={() => { setProv(""); setPaga({}); setRet({}) }}>Elegir otro proveedor</button>
          {!p.cuenta && <p className="text-sm text-red-600">Este proveedor no tiene cuenta contable. Asignala en Proveedores para poder pagarle.</p>}
          <div className="max-h-72 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-slate-50 dark:bg-slate-800 text-xs text-slate-500"><tr><th className="w-8 p-2" /><th className="p-2 text-left">Factura</th><th className="p-2 text-left">Vence</th><th className="p-2 text-right">Saldo</th><th className="w-40 p-2 text-right">Paga</th></tr></thead>
              <tbody>{docs.map((f) => (
                <tr key={f.id} data-pagar={f.numero} className="border-t border-slate-100 dark:border-slate-800">
                  <td className="p-2"><input type="checkbox" aria-label={`Pagar ${f.numero}`} disabled={f.bloqueada} checked={f.id in paga} onChange={() => setPaga(({ [f.id]: tenia, ...resto }) => (tenia === undefined ? { ...resto, [f.id]: Math.abs(f.saldo) } : resto))} /></td>
                  <td className="p-2">{f.numero}{f.saldo < 0 && <span className="block text-xs text-violet-700">Nota de crédito: resta</span>}{f.bloqueada && <span className="block text-xs text-red-600">Bloqueada para pago</span>}
                    {f.id in paga && f.retencion && <label className="mt-1 flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300"><input type="checkbox" aria-label={`Retener IVA ${f.numero}`} checked={f.id in ret} onChange={() => setRet(({ [f.id]: tenia, ...resto }) => (tenia ? resto : { ...resto, [f.id]: { monto: f.retencion!.monto || 0, numero: "" } }))} /> Retener IVA</label>}
                    {f.id in paga && f.id in ret && <div className="mt-1 grid gap-1">
                      <Monto name={`retiene-${f.numero}`} value={ret[f.id].monto} onChange={(monto) => setRet({ ...ret, [f.id]: { ...ret[f.id], monto } })} />
                      <input name={`comprobante-${f.numero}`} maxLength={50} placeholder="N° de comprobante de retención" className={CAMPO} value={ret[f.id].numero} onChange={(e) => setRet({ ...ret, [f.id]: { ...ret[f.id], numero: e.target.value } })} />
                      {f.iva === null && <span className="text-xs text-amber-700">Esta factura no tiene el IVA cargado: escribí el monto.</span>}
                    </div>}</td>
                  <td className="whitespace-nowrap p-2 text-xs">{formatDate(f.vencimiento)}</td>
                  <td className="whitespace-nowrap p-2 text-right font-mono">{formatPYG(f.saldo)}</td>
                  <td className="p-2">{f.id in paga && <Monto name={`paga-${f.numero}`} value={paga[f.id]} onChange={(n) => setPaga({ ...paga, [f.id]: n })} />}</td>
                </tr>))}</tbody>
            </table>
          </div>
          {pasado && <p className="text-sm text-red-600">Un pago pasa el saldo de su factura.</p>}
        </>}
      </div>
    </Modal>
  )
}

export function ServicioModal({ session, onClose, onDone }: Base) {
  const { ocupado, guardar } = useGuardar(onDone, onClose)
  const [cliente, setCliente] = useState<CustomerOption | null>(null)
  const [condicion, setCondicion] = useState("contado")
  const [s, setS] = useState({ descripcion: "", cantidad: "1", precio: 0, iva: "10" })
  return (
    <Modal open onClose={onClose} closeOnOverlay={false} title="Factura de servicio" subtitle="Texto libre, sin producto del depósito"
      footer={<Pie texto="Emitir factura" ocupado={ocupado} disabled={!cliente || !s.descripcion.trim() || s.precio <= 0} onClick={() => guardar(() => api.distribuidora.rutaCaja.createServiceInvoice(session.id, {
        customer_id: cliente!.id, condicion, items: [{ descripcion: s.descripcion.trim(), cantidad: Number(s.cantidad.replace(",", ".")) || 1, precio_unitario: s.precio, iva_tasa: Number(s.iva) }],
      }), (r) => r.estado === "pendiente_aprobacion" ? "El cliente no pasa el control de crédito: la factura espera aprobación y todavía no se emitió"
        : r.fecha_vencimiento ? `Factura ${r.numero} emitida, vence el ${formatDate(r.fecha_vencimiento)}` : `Factura ${r.numero} emitida`)} />}>
      <div className="min-h-[22rem] space-y-4">
        <CustomerSearchInput label="Cliente" customerId={cliente?.id} onSelectCustomer={setCliente} onClear={() => setCliente(null)} autoFocus />
        <div><label className={LABEL}>Descripción</label><input name="svc-desc" className={CAMPO} value={s.descripcion} onChange={(e) => setS({ ...s, descripcion: e.target.value })} /></div>
        <div className="grid grid-cols-2 gap-3">
          <div><label className={LABEL}>Cantidad</label><input inputMode="decimal" className={CAMPO} value={s.cantidad} onChange={(e) => setS({ ...s, cantidad: e.target.value })} /></div>
          <div><label className={LABEL}>Precio con IVA</label><Monto name="svc-precio" value={s.precio} onChange={(precio) => setS({ ...s, precio })} /></div>
          <div><label className={LABEL}>IVA</label><select className={CAMPO} value={s.iva} onChange={(e) => setS({ ...s, iva: e.target.value })}><option value="10">10 %</option><option value="5">5 %</option><option value="0">Exenta</option></select></div>
          <div><label className={LABEL}>Condición</label><select className={CAMPO} value={condicion} onChange={(e) => setCondicion(e.target.value)}><option value="contado">Contado</option><option value="credito">Crédito</option></select></div>
        </div>
      </div>
    </Modal>
  )
}

export function AbrirCajaModal({ fecha, onClose, onOpened }: { fecha: string; onClose: () => void; onOpened: (id: string) => void }) {
  const toast = useToast()
  const [gente, setGente] = useState<{ user_id: string; nombre: string }[]>([])
  const [quien, setQuien] = useState("")
  const [ocupado, setOcupado] = useState(false)
  useEffect(() => { api.salesTargets.listReps().then((l: any[]) => setGente(l.filter((v) => v.user_id && v.activo !== false).sort((a, b) => a.nombre.localeCompare(b.nombre)))).catch((e) => toast.error("No se pudo leer la lista de cobradores", e?.message)) }, [])
  return (
    <Modal open onClose={onClose} title="Abrir caja sin carga" subtitle={`Para cobros y gastos del ${formatDate(fecha)}. La caja de una carga se abre sola al facturarla.`}
      footer={<Pie texto="Abrir caja" ocupado={ocupado} disabled={!quien} onClick={async () => {
        setOcupado(true)
        try { const s = await api.distribuidora.rutaCaja.openSession({ company_id: "", cobrador_id: quien, fecha, fondo_inicial: 0, created_by: "" }); onOpened(s.id); onClose() }
        catch (e: any) { toast.error("No se pudo abrir", e?.message) } finally { setOcupado(false) }
      }} />}>
      <label className={LABEL}>Cobrador</label>
      <select name="cobrador" className={CAMPO} value={quien} onChange={(e) => setQuien(e.target.value)}><option value="">Elegir...</option>{gente.map((g) => <option key={g.user_id} value={g.user_id}>{g.nombre}</option>)}</select>
    </Modal>
  )
}
