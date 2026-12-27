import { useEffect, useState } from "react"
import { Loader2, Plus, Trash2 } from "lucide-react"
import { api, type PrecioEspecial } from "../../api"
import CustomerSearchInput, { type CustomerOption } from "../../components/CustomerSearchInput"
import { usePermissions } from "../../context/PermissionsContext"
import { useToast } from "../../context/ToastContext"

const ALCANCE = { proveedor: "Todo un proveedor", linea: "Una línea", producto: "Un producto" } as const
const CAMPO = "w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 py-2 text-sm"

/** Porcentaje sobre el precio de lista de un cliente. Manda la regla del producto, después la de la línea y después la del proveedor. */
export default function PreciosEspeciales() {
  const toast = useToast()
  const { hasPermission } = usePermissions()
  const edita = hasPermission("price_lists:manage")
  const [reglas, setReglas] = useState<PrecioEspecial[] | null>(null)
  const [filtro, setFiltro] = useState("")
  const [cliente, setCliente] = useState<CustomerOption | null>(null)
  const [alcance, setAlcance] = useState<PrecioEspecial["alcance"]>("proveedor")
  const [q, setQ] = useState("")
  const [opciones, setOpciones] = useState<{ id: string; nombre: string }[]>([])
  const [ref, setRef] = useState<{ id: string; nombre: string } | null>(null)
  const [signo, setSigno] = useState(1)
  const [pct, setPct] = useState("")
  const [ocupado, setOcupado] = useState(false)

  const cargar = () => api.distribuidora.preciosEspeciales.list().then(setReglas).catch((e) => { setReglas([]); toast.error("No se pudieron leer los precios especiales", e?.message) })
  useEffect(() => { cargar() }, [])

  useEffect(() => {
    if (ref || q.trim().length < 2) { setOpciones([]); return }
    let vivo = true
    const t = setTimeout(async () => {
      const s = q.trim(), b = s.toLowerCase()
      const l: { id: string; nombre: string }[] = await (alcance === "producto"
        ? api.products.list({ search: s, activo: true, limit: 20 }).then((r) => r.map((p) => ({ id: p.id, nombre: `${p.nombre} (${p.sku})` })))
        : alcance === "proveedor" ? api.suppliers.list({ search: s, activo: true }).then((r) => r.map((p: any) => ({ id: p.id, nombre: p.razon_social })))
        : api.distribuidora.preciosEspeciales.lineas().then((r) => r.filter((x) => x.nombre.toLowerCase().includes(b)))).catch(() => [])
      if (vivo) setOpciones(l.slice(0, 20))
    }, 250)
    return () => { vivo = false; clearTimeout(t) }
  }, [q, alcance, ref])

  const porcentaje = signo * Number(pct.replace(",", "."))
  const agregar = async () => {
    setOcupado(true)
    try {
      await api.distribuidora.preciosEspeciales.create({ customer_id: cliente!.id, alcance, referencia_id: ref!.id, porcentaje })
      toast.success("Precio especial guardado"); setRef(null); setQ(""); setPct(""); await cargar()
    } catch (e: any) { toast.error("No se pudo guardar", e?.message) } finally { setOcupado(false) }
  }
  const quitar = async (r: PrecioEspecial) => {
    if (!window.confirm(`¿Quitar el ${Math.abs(r.porcentaje)} % de ${r.cliente} sobre ${r.nombre}?`)) return
    try { await api.distribuidora.preciosEspeciales.remove(r.id); await cargar() } catch (e: any) { toast.error("No se pudo quitar", e?.message) }
  }

  const f = filtro.trim().toLowerCase()
  const visibles = (reglas || []).filter((r) => !f || `${r.cliente} ${r.cliente_codigo} ${r.nombre} ${r.sku || ""}`.toLowerCase().includes(f))
  return (
    <div className="space-y-4">
      {edita && (
        <div className="grid items-end gap-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-4 md:grid-cols-[1.4fr_.8fr_1.4fr_.8fr_.6fr_auto]">
          <CustomerSearchInput label="Cliente" customerId={cliente?.id} onSelectCustomer={setCliente} onClear={() => setCliente(null)} />
          <label className="text-xs font-bold">Sobre<select name="alcance" className={`${CAMPO} mt-1`} value={alcance} onChange={(e) => { setAlcance(e.target.value as PrecioEspecial["alcance"]); setRef(null); setQ("") }}>{Object.entries(ALCANCE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <div className="relative"><label className="text-xs font-bold">Cuál<input name="referencia" className={`${CAMPO} mt-1`} placeholder="Nombre o código" value={ref ? ref.nombre : q} onChange={(e) => { setRef(null); setQ(e.target.value) }} /></label>
            {opciones.length > 0 && <div className="absolute z-20 mt-1 max-h-60 w-full overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-lg">{opciones.map((o) => <button key={o.id} type="button" className="block w-full px-3 py-2 text-left text-sm hover:bg-slate-100 dark:hover:bg-slate-800" onClick={() => setRef(o)}>{o.nombre}</button>)}</div>}</div>
          <label className="text-xs font-bold">Tipo<select name="signo" className={`${CAMPO} mt-1`} value={signo} onChange={(e) => setSigno(Number(e.target.value))}><option value={1}>Recargo</option><option value={-1}>Descuento</option></select></label>
          <label className="text-xs font-bold">%<input name="porcentaje" inputMode="decimal" className={`${CAMPO} mt-1 text-right`} value={pct} onChange={(e) => setPct(e.target.value)} /></label>
          <button type="button" disabled={ocupado || !cliente || !ref || !(Math.abs(porcentaje) > 0 && Math.abs(porcentaje) < 100)} onClick={agregar} className="flex items-center gap-1 rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"><Plus className="h-4 w-4" /> Agregar</button>
        </div>
      )}
      <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900">
        <div className="p-3"><input name="filtro" className={CAMPO} placeholder="Buscar cliente, proveedor, línea o producto" value={filtro} onChange={(e) => setFiltro(e.target.value)} /></div>
        {!reglas ? <Loader2 className="mx-auto my-8 h-6 w-6 animate-spin text-slate-400" /> : visibles.length === 0 ? <p className="p-6 text-center text-sm text-slate-500">Sin precios especiales.</p> : (
          <table className="w-full text-sm">
            <thead className="text-xs text-slate-500"><tr><th className="px-4 py-2 text-left">Cliente</th><th className="px-4 py-2 text-left">Sobre</th><th className="px-4 py-2 text-right">Porcentaje</th><th className="w-12" /></tr></thead>
            <tbody>{visibles.map((r) => (
              <tr key={r.id} className="border-t border-slate-100 dark:border-slate-800">
                <td className="px-4 py-2">{r.cliente} <span className="text-xs text-slate-400">{r.cliente_codigo}</span></td>
                <td className="px-4 py-2">{r.nombre}{r.sku ? ` (${r.sku})` : ""} <span className="text-xs text-slate-400">{ALCANCE[r.alcance].toLowerCase()}</span></td>
                <td className={`px-4 py-2 text-right font-semibold ${r.porcentaje < 0 ? "text-emerald-700" : "text-amber-700"}`}>{r.porcentaje < 0 ? "Descuento" : "Recargo"} {Math.abs(r.porcentaje).toLocaleString("es-PY")} %</td>
                <td className="px-2">{edita && <button type="button" title="Quitar" onClick={() => quitar(r)} className="text-red-500"><Trash2 className="h-4 w-4" /></button>}</td>
              </tr>))}</tbody>
          </table>
        )}
      </div>
    </div>
  )
}
