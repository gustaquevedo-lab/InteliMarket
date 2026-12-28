import { Fragment, useCallback, useEffect, useState } from "react"
import { History, Loader2, Percent, Save, Undo2 } from "lucide-react"
import { api, type CambioPorcentaje, type FiltroPrecios, type ProductoPrecios } from "../../api"
import { usePermissions } from "../../context/PermissionsContext"
import { useToast } from "../../context/ToastContext"
import { formatDateTime, formatPYG } from "../../utils/format"
import { gs, ivaIncluido } from "../../utils/money"

const NIVELES = ["pl1", "pl2", "pl3", "pl4", "pl5", "pl6", "pl7", "plsug"]
const nombre = (n: string) => (n === "plsug" ? "Sugerido" : `Precio ${n.slice(2)}`)
const TRAMOS: Record<string, string> = { pl2: "pl1", pl3: "pl1", pl5: "pl4" } // por cantidad, sobre qué precio
const SOLO = { "": "Todos", bajo_costo: "Bajo costo", costo_subio: "Subió el costo (15 días)", sin_costo: "Sin costo", sin_precio: "Sin precio" } as const
const CAMPO = "rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1.5 text-sm"
const POR_HOJA = 50

/** Ganancia sobre la venta sin IVA, en %. */
const margen = (precio: number, p: ProductoPrecios) => { const neto = precio - ivaIncluido(precio, p.iva); return neto > 0 && p.costo ? ((neto - p.costo) / neto) * 100 : null }
/** "12%" = costo más 12 % más IVA; si no, el precio escrito. Vacío = sin precio. En centésimos, para no arrastrar decimales. */
const leer = (s: string, p: ProductoPrecios): number | null => {
  const m = s.trim().match(/^(-?\d+(?:[.,]\d{1,2})?)\s*%$/)
  if (m) return p.costo ? gs((Math.round(p.costo * 100) * (10000 + Math.round(Number(m[1].replace(",", ".")) * 100)) * (100 + p.iva)) / 1e8) : null
  const t = s.replace(/[.\s]/g, "")
  return /^\d*$/.test(t) ? Number(t) : null
}

/** Al cerrar una compra: precios y margen de lo que entró. No molesta si solo entraron gastos o si la persona no ve precios. */
export function PreciosDeCompra({ compra, onClose }: { compra: string; onClose: () => void }) {
  const ve = usePermissions().hasPermission("price_lists:view")
  const [hay, setHay] = useState(false)
  useEffect(() => { if (ve) api.distribuidora.planillaPrecios.ver({ compra, limit: 1 }).then((r) => setHay(r.total > 0)).catch(() => {}) }, [compra, ve])
  if (!hay) return null
  return (
    <div className="modal-overlay" role="dialog" aria-label="Precios de lo que entró">
      <div className="modal-content max-h-[90vh] w-full max-w-7xl overflow-y-auto p-5">
        <div className="mb-3 flex items-center justify-between"><h3 className="text-lg font-bold">Precios de lo que entró</h3><button type="button" onClick={onClose} className="btn-ghost text-sm">Cerrar</button></div>
        <PlanillaPrecios compra={compra} />
      </div>
    </div>
  )
}

export default function PlanillaPrecios({ compra }: { compra?: string }) {
  const toast = useToast()
  const edita = usePermissions().hasPermission("price_lists:manage")
  const [proveedores, setProveedores] = useState<{ id: string; nombre: string }[]>([])
  const [lineas, setLineas] = useState<{ id: string; nombre: string }[]>([])
  const [f, setF] = useState<FiltroPrecios>({ compra })
  const [q, setQ] = useState("")
  const [hoja, setHoja] = useState(0)
  const [datos, setDatos] = useState<{ total: number; productos: ProductoPrecios[] } | null>(null)
  const [editado, setEditado] = useState<Record<string, { p: ProductoPrecios; precios: Record<string, string>; minimos: Record<string, string> }>>({})
  const [motivo, setMotivo] = useState("")
  const [ocupado, setOcupado] = useState(false)
  const [hist, setHist] = useState<{ id: string; filas: Awaited<ReturnType<typeof api.distribuidora.planillaPrecios.historial>> } | null>(null)
  const [masivo, setMasivo] = useState(false)
  const [pct, setPct] = useState("")
  const [sobre, setSobre] = useState<"precio" | "costo">("precio")
  const [niveles, setNiveles] = useState<string[]>(["pl1"])
  const [vista, setVista] = useState<CambioPorcentaje[] | null>(null)

  useEffect(() => {
    if (compra) return
    const orden = (l: { id: string; nombre: string }[]) => l.sort((a, b) => a.nombre.localeCompare(b.nombre))
    api.suppliers.list({ activo: true }).then((r) => setProveedores(orden(r.map((s: any) => ({ id: s.id, nombre: s.razon_social }))))).catch(() => {})
    api.distribuidora.preciosEspeciales.lineas().then((r) => setLineas(orden(r))).catch(() => {})
  }, [compra])
  useEffect(() => { const t = setTimeout(() => { setF((x) => ((x.q || "") === q.trim() ? x : { ...x, q: q.trim() || undefined })); setHoja(0) }, 300); return () => clearTimeout(t) }, [q])
  const cargar = useCallback(async () => {
    try { return await api.distribuidora.planillaPrecios.ver({ ...f, limit: POR_HOJA, offset: hoja * POR_HOJA }) } catch (e: any) { toast.error("No se pudieron leer los precios", e?.message); return { total: 0, productos: [] } }
  }, [f, hoja])
  useEffect(() => { let vivo = true; setDatos(null); setVista(null); cargar().then((d) => { if (vivo) setDatos(d) }); return () => { vivo = false } }, [cargar])

  const poner = (p: ProductoPrecios, que: "precios" | "minimos", n: string, v: string) =>
    setEditado((e) => { const x = e[p.id] || { p, precios: {}, minimos: {} }; return { ...e, [p.id]: { ...x, [que]: { ...x[que], [n]: v } } } })
  const elegir = (k: keyof FiltroPrecios, v: string) => { setF((x) => ({ ...x, [k]: v || undefined })); setHoja(0) }

  const cambios = Object.values(editado).map(({ p, precios, minimos }) => ({
    product_id: p.id,
    precios: Object.fromEntries(Object.entries(precios).map(([n, s]) => [n, leer(s, p)]).filter(([n, v]) => v !== (p.precios[n as string] || 0))) as Record<string, number | null>,
    minimos: Object.fromEntries(Object.entries(minimos).map(([n, s]) => [n, Number(s)]).filter(([n, v]) => v !== p.minimos[n as string])) as Record<string, number>,
  })).filter((c) => Object.keys(c.precios).length || Object.keys(c.minimos).length)
  const mal = cambios.some((c) => Object.values(c.precios).some((v) => v === null) || Object.values(c.minimos).some((v) => !Number.isInteger(v) || v < 1))

  const guardar = async (lote: { product_id: string; precios: Record<string, number>; minimos?: Record<string, number> }[], esMasivo: boolean) => {
    setOcupado(true)
    const enviar = (acepta: boolean) => api.distribuidora.planillaPrecios.guardar({ cambios: lote, motivo: motivo.trim() || undefined, masivo: esMasivo, acepta_bajo_costo: acepta })
    try {
      let r
      try { r = await enviar(false) } catch (e: any) {
        if (!/por debajo del costo/.test(e?.message || "") || !window.confirm(`${e.message}\n\n¿Guardar igual?`)) throw e
        r = await enviar(true)
      }
      toast.success(`${r.cambiados} precio(s) guardados`); setEditado({}); setVista(null); setMotivo(""); setDatos(await cargar())
    } catch (e: any) { toast.error("No se guardó", e?.message) } finally { setOcupado(false) }
  }
  const calcular = async () => {
    setOcupado(true)
    try { setVista(await api.distribuidora.planillaPrecios.porcentaje({ ...f, niveles, sobre, porcentaje: Number(pct.replace(",", ".")) })) } catch (e: any) { toast.error("No se pudo calcular", e?.message) } finally { setOcupado(false) }
  }
  const verHistorial = async (id: string) => {
    if (hist?.id === id) return setHist(null)
    try { setHist({ id, filas: await api.distribuidora.planillaPrecios.historial(id) }) } catch (e: any) { toast.error("No se pudo leer el historial", e?.message) }
  }

  const filtrado = Boolean(f.q || f.supplier_id || f.linea_id || f.solo), pctOk = /^-?\d+([.,]\d+)?$/.test(pct.trim()) && Number(pct.replace(",", ".")) !== 0
  const BOTON = "flex items-center gap-1 rounded-lg px-3 py-2 text-sm font-semibold disabled:opacity-50"
  return (
    <div className="space-y-4">
      {!compra && <div className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-4">
        <label className="text-xs font-bold">Producto<input name="buscar" className={`${CAMPO} mt-1 block w-56`} placeholder="Nombre, código o barras" value={q} onChange={(e) => setQ(e.target.value)} /></label>
        <label className="text-xs font-bold">Proveedor<select name="proveedor" className={`${CAMPO} mt-1 block w-56`} value={f.supplier_id || ""} onChange={(e) => elegir("supplier_id", e.target.value)}><option value="">Todos</option>{proveedores.map((x) => <option key={x.id} value={x.id}>{x.nombre}</option>)}</select></label>
        <label className="text-xs font-bold">Línea<select name="linea" className={`${CAMPO} mt-1 block w-44`} value={f.linea_id || ""} onChange={(e) => elegir("linea_id", e.target.value)}><option value="">Todas</option>{lineas.map((x) => <option key={x.id} value={x.id}>{x.nombre}</option>)}</select></label>
        <label className="text-xs font-bold">Mostrar<select name="solo" className={`${CAMPO} mt-1 block`} value={f.solo || ""} onChange={(e) => elegir("solo", e.target.value)}>{Object.entries(SOLO).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        {edita && <button type="button" onClick={() => { setMasivo(!masivo); setVista(null) }} className={`${BOTON} border border-slate-300 dark:border-slate-700`}><Percent className="h-4 w-4" /> Cambiar por porcentaje</button>}
      </div>}

      {masivo && (
        <div className="space-y-3 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-4">
          <div className="flex flex-wrap items-end gap-3">
            <label className="text-xs font-bold">Porcentaje<input name="pct" inputMode="decimal" className={`${CAMPO} mt-1 block w-24 text-right`} value={pct} onChange={(e) => { setPct(e.target.value); setVista(null) }} /></label>
            <label className="text-xs font-bold">Sobre<select name="sobre" className={`${CAMPO} mt-1 block`} value={sobre} onChange={(e) => { setSobre(e.target.value as any); setVista(null) }}><option value="precio">el precio actual</option><option value="costo">el costo (más IVA)</option></select></label>
            <fieldset className="flex flex-wrap gap-3 text-sm"><legend className="text-xs font-bold">Qué precios</legend>{NIVELES.map((n) => <label key={n} className="flex items-center gap-1"><input type="checkbox" checked={niveles.includes(n)} onChange={() => { setVista(null); setNiveles((x) => (x.includes(n) ? x.filter((y) => y !== n) : [...x, n])) }} />{nombre(n)}</label>)}</fieldset>
            <button type="button" disabled={ocupado || !filtrado || !pctOk || !niveles.length} onClick={calcular} className={`${BOTON} bg-slate-800 text-white`}>Ver cómo quedan</button>
          </div>
          {!filtrado && <p className="text-sm text-slate-500">Filtrá primero por producto, proveedor o línea.</p>}
          {vista && (
            <div className="space-y-2">
              <p className="text-sm">{vista.length ? <>Cambian <b>{vista.length}</b> productos{vista.some((x) => x.bajo_costo.length) && <>, <b className="text-rose-600">{vista.filter((x) => x.bajo_costo.length).length} quedan bajo costo</b></>}.</> : "Ningún precio cambia."}</p>
              {vista.length > 0 && <>
                <div className="max-h-72 overflow-auto"><table className="w-full text-sm"><tbody>{vista.slice(0, 200).map((x) => <tr key={x.product_id} className="border-t border-slate-100 dark:border-slate-800"><td className="py-1 pr-3">{x.nombre} <span className="text-slate-500">{x.sku}</span></td><td className="py-1">{Object.entries(x.precios).map(([n, v]) => <span key={n} className={`mr-4 whitespace-nowrap ${x.bajo_costo.includes(n) ? "text-rose-600" : ""}`}>{nombre(n)}: {x.antes[n] ? formatPYG(x.antes[n]!) : "sin precio"} → <b>{formatPYG(v)}</b></span>)}</td></tr>)}</tbody></table></div>
                {vista.length > 200 && <p className="text-xs text-slate-500">Se muestran 200; se guardan los {vista.length}.</p>}
                <button type="button" disabled={ocupado} onClick={() => window.confirm(`¿Cambiar los precios de ${vista.length} productos?`) && guardar(vista.map((x) => ({ product_id: x.product_id, precios: x.precios })), true)} className={`${BOTON} bg-sky-600 text-white`}><Save className="h-4 w-4" /> Aplicar a {vista.length}</button>
              </>}
            </div>
          )}
        </div>
      )}

      <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900">
        <p className="px-4 pt-3 text-sm text-slate-500">Precios finales con IVA; costo sin IVA (última compra). Debajo de cada precio, la ganancia sobre la venta sin IVA.{edita && " Escribí 12% para poner costo más 12 %."}</p>
        {!datos ? <Loader2 className="mx-auto my-8 h-6 w-6 animate-spin text-slate-400" /> : !datos.productos.length ? <p className="p-6 text-center text-sm text-slate-500">No hay productos con ese filtro.</p> : (
          <div className="overflow-x-auto p-2"><table className="w-full text-sm">
            <thead><tr className="text-xs text-slate-500"><th className="p-2 text-left">Producto</th><th className="p-2 text-right">Costo</th>{NIVELES.map((n) => <th key={n} className="p-2 text-right">{nombre(n)}{TRAMOS[n] && <div className="font-normal">por cantidad</div>}</th>)}<th /></tr></thead>
            <tbody>{datos.productos.map((p) => { const e = editado[p.id]; return (
              <Fragment key={p.id}>
                <tr data-sku={p.sku} className="border-t border-slate-100 align-top dark:border-slate-800">
                  <td className="min-w-[180px] p-2"><div className="font-medium">{p.nombre}</div><div className="text-xs text-slate-500">{p.sku} · IVA {p.iva} % · caja {p.caja}</div></td>
                  <td className="whitespace-nowrap p-2 text-right tabular-nums">{p.costo ? formatPYG(p.costo) : <span className="text-amber-600">sin costo</span>}</td>
                  {NIVELES.map((n) => {
                    const s = e?.precios[n], v = s === undefined ? p.precios[n] || 0 : leer(s, p), m = v ? margen(v, p) : null
                    return <td key={n} className="p-1 text-right tabular-nums">
                      {edita ? <input aria-label={`${nombre(n)} de ${p.sku}`} className={`${CAMPO} w-[88px] text-right ${v === null ? "border-rose-500" : s !== undefined && v !== (p.precios[n] || 0) ? "border-sky-500 bg-sky-50 dark:bg-sky-950" : ""}`}
                        value={s ?? (p.precios[n] ? p.precios[n].toLocaleString("es-PY") : "")} onChange={(x) => poner(p, "precios", n, x.target.value)} onBlur={() => s !== undefined && v !== null && poner(p, "precios", n, v ? v.toLocaleString("es-PY") : "")} />
                        : <span>{v ? formatPYG(v) : "—"}</span>}
                      <div data-margen={n} className={`text-xs ${m !== null && m < 0 && n !== "plsug" ? "font-semibold text-rose-600" : "text-slate-500"}`}>{v === null ? "no se entiende" : m === null ? " " : `${m.toLocaleString("es-PY", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} %`}</div>
                      {TRAMOS[n] && <label className="flex items-center justify-end gap-1 text-xs text-slate-500">desde{edita ? <input aria-label={`Cantidad mínima ${nombre(n)} de ${p.sku}`} inputMode="numeric" className="w-12 rounded border border-slate-300 dark:border-slate-700 bg-transparent px-1 text-right" value={e?.minimos[n] ?? String(p.minimos[n])} onChange={(x) => poner(p, "minimos", n, x.target.value)} /> : ` ${p.minimos[n]}`}</label>}
                    </td>
                  })}
                  <td className="p-2"><button type="button" title="Historial de cambios" onClick={() => verHistorial(p.id)} className="p-1 text-slate-500 hover:text-sky-600"><History className="h-4 w-4" /></button></td>
                </tr>
                {hist?.id === p.id && <tr><td colSpan={11} className="bg-slate-50 p-3 dark:bg-slate-800/40">{hist.filas.length ? hist.filas.map((h, i) => <div key={i} className="text-sm">{formatDateTime(h.fecha)} · {h.lista}: {formatPYG(h.antes)} → <b>{formatPYG(h.despues)}</b> · {h.usuario || "sin usuario"}{h.motivo ? ` · ${h.motivo}` : ""}</div>) : <span className="text-sm text-slate-500">Todavía no se cambió ningún precio desde acá.</span>}</td></tr>}
              </Fragment>) })}</tbody>
          </table></div>
        )}
        {datos && datos.total > 0 && <div className="flex items-center justify-between p-3 text-sm"><span>{hoja * POR_HOJA + 1} a {Math.min(datos.total, (hoja + 1) * POR_HOJA)} de {datos.total.toLocaleString("es-PY")}</span>
          <span className="flex gap-2"><button type="button" disabled={!hoja} onClick={() => setHoja(hoja - 1)} className={`${BOTON} border border-slate-300 dark:border-slate-700`}>Anterior</button><button type="button" disabled={(hoja + 1) * POR_HOJA >= datos.total} onClick={() => setHoja(hoja + 1)} className={`${BOTON} border border-slate-300 dark:border-slate-700`}>Siguiente</button></span></div>}
      </div>

      {cambios.length > 0 && (
        <div className="sticky bottom-3 z-10 flex flex-wrap items-center gap-3 rounded-xl border border-sky-300 bg-white p-3 shadow-lg dark:border-sky-800 dark:bg-slate-900">
          <span className="text-sm font-semibold">{cambios.length} producto(s) con cambios sin guardar</span>
          <input name="motivo" aria-label="Motivo" placeholder="Motivo (opcional)" className={`${CAMPO} min-w-[200px] flex-1`} value={motivo} onChange={(e) => setMotivo(e.target.value)} />
          <button type="button" onClick={() => setEditado({})} className={`${BOTON} border border-slate-300 dark:border-slate-700`}><Undo2 className="h-4 w-4" /> Descartar</button>
          <button type="button" disabled={ocupado || mal} onClick={() => guardar(cambios as any, false)} className={`${BOTON} bg-sky-600 text-white`}><Save className="h-4 w-4" /> Guardar</button>
        </div>
      )}
    </div>
  )
}
