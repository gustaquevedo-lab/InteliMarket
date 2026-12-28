import { useEffect, useState } from "react"
import { actividadesAbmApi } from "../../api/distribuidoraA"
import { api } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG, getTodayAsuncion } from "../../utils/format"
import { gs } from "../../utils/money"

function Modal({ titulo, onClose, onSubmit, busy, children }: { titulo: string; onClose: () => void; onSubmit: () => void; busy: boolean; children: React.ReactNode }) {
  return (
    <div className="modal-overlay" onClick={onClose}>
      <form className="modal-content max-w-2xl max-h-[90vh] overflow-y-auto" onClick={e => e.stopPropagation()} onSubmit={e => { e.preventDefault(); onSubmit() }}>
        <div className="p-6 border-b"><h3 className="text-lg font-bold text-gray-900 dark:text-white">{titulo}</h3></div>
        <div className="p-6 space-y-3 text-xs">{children}</div>
        <div className="p-4 border-t flex justify-end gap-2">
          <button type="button" className="btn-ghost text-xs" onClick={onClose}>Cancelar</button>
          <button type="submit" className="btn-primary text-xs" disabled={busy}>{busy ? "Guardando..." : "Guardar"}</button>
        </div>
      </form>
    </div>
  )
}

function useGuardar(onDone: () => void) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const guardar = async (fn: () => Promise<string>) => {
    setBusy(true)
    try {
      toast.success("Listo", await fn())
      onDone()
    } catch (e: any) {
      toast.error("No se pudo guardar", e?.message)
    } finally {
      setBusy(false)
    }
  }
  return { busy, guardar }
}

const cicloActual = () => getTodayAsuncion().slice(0, 7).replace("-", "")
const cicloSiguiente = (c: string) => (c.endsWith("12") ? `${Number(c.slice(0, 4)) + 1}01` : String(Number(c) + 1))
const limitesDelCiclo = (c: string) => {
  const a = c.slice(0, 4), m = c.slice(4)
  return { vigente_desde: `${a}-${m}-01`, vigente_hasta: `${a}-${m}-${new Date(Date.UTC(Number(a), Number(m), 0)).getUTCDate()}` }
}
const lista = (titulo: string, l: string[]) => (l.length ? `. ${titulo}: ${l.slice(0, 5).join(", ")}${l.length > 5 ? ` y ${l.length - 5} más` : ""}` : "")
const avisoInactivos = (l: string[]) => lista("Inactivos y sin existencia", l)

interface Formulario {
  nombre: string; supplier_id: string; ciclo: string; vigente_desde: string; vigente_hasta: string; tipo: "escala" | "bonificacion"; alcance: string
  presupuesto: string; valoriza_bonificacion: string; participacion: string; referencia_proveedor: string; cuenta_contable: string; activa: boolean
}

const TRAMO = { desde_cantidad: "1", porcentaje: "", cada: "", bonifica: "", producto_bonificado_id: "", tope: "" }
const CAMPOS_TRAMO = {
  escala: [["desde_cantidad", "Desde cantidad"], ["porcentaje", "% descuento"]],
  bonificacion: [["desde_cantidad", "Desde cantidad"], ["cada", "Cada"], ["bonifica", "Bonifica"], ["tope", "Tope por pedido"]],
}

export function ActividadForm({ actividad, suppliers, onClose, onDone }: { actividad: any | null; suppliers: any[]; onClose: () => void; onDone: (ciclo: string) => void }) {
  const { busy, guardar } = useGuardar(() => onDone(f.ciclo))
  const [f, setF] = useState<Formulario>(() => ({
    nombre: actividad?.nombre || "",
    supplier_id: actividad?.supplier_id || "",
    ciclo: actividad?.ciclo || cicloActual(),
    ...limitesDelCiclo(cicloActual()),
    ...(actividad && { vigente_desde: actividad.vigente_desde, vigente_hasta: actividad.vigente_hasta }),
    tipo: actividad?.tipo || "escala",
    alcance: actividad?.alcance || "productos",
    presupuesto: String(actividad?.presupuesto ?? ""),
    valoriza_bonificacion: actividad?.valoriza_bonificacion || "descuento_repartido",
    participacion: String(actividad?.participacion ?? 100),
    referencia_proveedor: actividad?.referencia_proveedor || "",
    cuenta_contable: actividad?.cuenta_contable || "",
    activa: actividad?.activa ?? true,
  }))
  const [tramos, setTramos] = useState(() => actividad
    ? actividad.tramos.map((t: any) => Object.fromEntries(Object.keys(TRAMO).map(k => [k, String(t[k] ?? "")])) as typeof TRAMO)
    : [TRAMO])
  const [productos, setProductos] = useState<any[] | null>(actividad ? null : [])
  const [busqueda, setBusqueda] = useState("")
  const [resultados, setResultados] = useState<any[]>([])
  const [error, setError] = useState("")
  const set = (k: string, v: unknown) => setF(p => ({ ...p, [k]: v }))

  useEffect(() => {
    if (actividad) api.actividades.get(actividad.id).then(a => setProductos(a.productos)).catch(e => setError(e?.message || "No se pudieron leer los productos"))
  }, [actividad])

  const buscar = async (q: string) => {
    setBusqueda(q)
    setResultados(q.length < 3 ? [] : await api.products.list({ search: q, limit: 15 }).catch(() => []))
  }
  const cambiarCiclo = (c: string) => setF(p => ({ ...p, ciclo: c, ...(/^\d{4}(0[1-9]|1[0-2])$/.test(c) ? limitesDelCiclo(c) : {}) }))

  const num = (v: string) => (v === "" ? null : Number(v))

  const enviar = () => guardar(async () => {
    if (!productos) throw new Error("Todavía no se cargaron los productos")
    if (f.alcance === "productos" && productos.length === 0) throw new Error("Agregá al menos un producto")
    const datos = {
      nombre: f.nombre.trim(), tipo: f.tipo, vigente_desde: f.vigente_desde, vigente_hasta: f.vigente_hasta,
      presupuesto: gs(Number(f.presupuesto)), participacion: Number(f.participacion), referencia_proveedor: f.referencia_proveedor.trim() || null,
      cuenta_contable: f.cuenta_contable || null, activa: f.activa, alcance: f.alcance,
      ...(f.tipo === "bonificacion" && { valoriza_bonificacion: f.valoriza_bonificacion }),
      // las de división guardan ids de división, que acá no se editan
      ...(f.alcance !== "division" && { alcance_ids: f.alcance === "productos" ? productos.map(p => p.id) : [] }),
      tramos: tramos.map((t: typeof TRAMO) => ({
        desde_cantidad: Number(t.desde_cantidad || 1),
        porcentaje: f.tipo === "escala" ? num(t.porcentaje) : null,
        cada: f.tipo === "bonificacion" ? num(t.cada) : null,
        bonifica: f.tipo === "bonificacion" ? num(t.bonifica) : null,
        producto_bonificado_id: (f.tipo === "bonificacion" && t.producto_bonificado_id) || null,
        tope: num(t.tope),
      })),
    }
    const r = actividad ? await actividadesAbmApi.update(actividad.id, datos)
      : await actividadesAbmApi.create({ ...datos, supplier_id: f.supplier_id, ciclo: f.ciclo })
    return (actividad ? "Actividad actualizada" : "Actividad creada") + avisoInactivos(r.inactivos_sin_stock)
  })

  return (
    <Modal titulo={actividad ? "Editar actividad" : "Nueva actividad"} onClose={onClose} onSubmit={enviar} busy={busy}>
      <label className="block">Nombre<input required name="nombre" className="input-field" value={f.nombre} onChange={e => set("nombre", e.target.value)} /></label>
      <div className="grid grid-cols-2 gap-3">
        <label>Proveedor
          <select required name="proveedor" disabled={!!actividad} className="input-field" value={f.supplier_id} onChange={e => set("supplier_id", e.target.value)}>
            <option value="">Seleccionar...</option>
            {suppliers.map(s => <option key={s.id} value={s.id}>{s.razon_social || s.nombre}</option>)}
          </select>
        </label>
        <label>Ciclo (AAAAMM)<input required name="ciclo" disabled={!!actividad} pattern="\d{6}" className="input-field font-mono" value={f.ciclo} onChange={e => cambiarCiclo(e.target.value)} /></label>
        <label>Vigente desde<input required type="date" className="input-field" value={f.vigente_desde} onChange={e => set("vigente_desde", e.target.value)} /></label>
        <label>Vigente hasta<input required type="date" className="input-field" value={f.vigente_hasta} onChange={e => set("vigente_hasta", e.target.value)} /></label>
        <label>Tipo
          <select name="tipo" className="input-field" value={f.tipo} onChange={e => set("tipo", e.target.value)}>
            <option value="escala">Escala de descuento</option>
            <option value="bonificacion">Bonificación</option>
          </select>
        </label>
        {f.tipo === "bonificacion" && (
          <label>Cómo se da
            <select name="valoriza" className="input-field" value={f.valoriza_bonificacion} onChange={e => set("valoriza_bonificacion", e.target.value)}>
              <option value="descuento_repartido">Descuento en las unidades pagadas</option>
              <option value="lista">Unidades regaladas aparte</option>
              <option value="costo">Unidades regaladas aparte, valorizadas al costo</option>
            </select>
          </label>
        )}
        <label>Presupuesto (Gs)<input name="presupuesto" type="number" min="0" className="input-field font-mono" value={f.presupuesto} onChange={e => set("presupuesto", e.target.value)} /></label>
        <label>Referencia del proveedor<input name="referencia" maxLength={80} className="input-field font-mono" value={f.referencia_proveedor} onChange={e => set("referencia_proveedor", e.target.value)} /></label>
        <label>Participación del proveedor (%)<input required type="number" min="0" max="100" step="any" className="input-field font-mono" value={f.participacion} onChange={e => set("participacion", e.target.value)} /></label>
        <label>Cuenta contable<input className="input-field" value={f.cuenta_contable} onChange={e => set("cuenta_contable", e.target.value)} /></label>
        <label className="flex items-center gap-2 mt-4"><input type="checkbox" checked={f.activa} onChange={e => set("activa", e.target.checked)} /> Activa</label>
      </div>

      <label className="block">Alcance
        <select className="input-field" value={f.alcance} onChange={e => set("alcance", e.target.value)}>
          <option value="productos">Productos elegidos</option>
          <option value="proveedor">Todo el proveedor</option>
          {f.alcance === "division" && <option value="division">División</option>}
        </select>
      </label>
      {f.alcance === "productos" && (
        <div className="space-y-2">
          <input className="input-field" placeholder="Buscar producto (3 letras o más)" value={busqueda} onChange={e => buscar(e.target.value)} />
          {resultados.map(p => (
            <button type="button" key={p.id} className="block w-full text-left px-2 py-1 hover:bg-gray-100 dark:hover:bg-gray-800 rounded"
              onClick={() => { setProductos(prev => (prev || []).some(x => x.id === p.id) ? prev : [...(prev || []), p]); setBusqueda(""); setResultados([]) }}>
              {p.sku} · {p.nombre}
            </button>
          ))}
          {error ? <p className="text-red-600">{error}</p> : !productos && <p>Cargando productos...</p>}
          {productos?.map(p => (
            <span key={p.id} data-producto className="inline-flex gap-1 items-center mr-2 px-2 py-1 rounded bg-gray-100 dark:bg-gray-800">
              {p.nombre}<button type="button" aria-label="Quitar" onClick={() => setProductos(prev => prev!.filter(x => x.id !== p.id))}>x</button>
            </span>
          ))}
        </div>
      )}
      <div className="space-y-2">
        <p className="font-bold">Tramos</p>
        {tramos.map((t: any, i: number) => {
          const cambiar = (k: string, v: string) => setTramos((prev: any[]) => prev.map((x, j) => (j === i ? { ...x, [k]: v } : x)))
          return (
            <div key={i} data-tramo className="flex flex-wrap gap-2 items-end">
              {CAMPOS_TRAMO[f.tipo].map(([k, label]) => (
                <label key={k} className="flex-1 min-w-[90px]">{label}
                  <input required={k !== "tope"} type="number" step="any" min="0" name={k} className="input-field" value={t[k]} onChange={e => cambiar(k, e.target.value)} />
                </label>
              ))}
              {f.tipo === "bonificacion" && (
                <label className="flex-1 min-w-[160px]">Regala
                  <select className="input-field" value={t.producto_bonificado_id} onChange={e => cambiar("producto_bonificado_id", e.target.value)}>
                    <option value="">El mismo producto</option>
                    {productos?.map(p => <option key={p.id} value={p.id}>{p.nombre}</option>)}
                    {t.producto_bonificado_id && !productos?.some(p => p.id === t.producto_bonificado_id) && <option value={t.producto_bonificado_id}>Otro producto</option>}
                  </select>
                </label>
              )}
              {tramos.length > 1 && <button type="button" className="btn-ghost text-xs" onClick={() => setTramos((prev: any[]) => prev.filter((_, j) => j !== i))}>Quitar</button>}
            </div>
          )
        })}
        <button type="button" className="btn-ghost text-xs" onClick={() => setTramos((prev: any[]) => [...prev, { ...TRAMO, desde_cantidad: "" }])}>Agregar tramo</button>
      </div>
    </Modal>
  )
}

export function CopiarCicloForm({ onClose, onDone }: { onClose: () => void; onDone: (ciclo: string) => void }) {
  const { busy, guardar } = useGuardar(() => onDone(f.ciclo_destino))
  const [f, setF] = useState({ ciclo_origen: cicloActual(), ciclo_destino: cicloSiguiente(cicloActual()) })
  return (
    <Modal titulo="Copiar actividades de un ciclo" onClose={onClose} busy={busy}
      onSubmit={() => guardar(async () => {
        const r = await actividadesAbmApi.copyCycle(f)
        return `${r.copied} actividades copiadas`
          + (r.omitidas.length ? `, ${r.omitidas.length} ya estaban` : "")
          + lista("Sin referencia de proveedor", r.sin_referencia)
          + avisoInactivos(r.inactivos_sin_stock)
      })}>
      <p>Copia las activas con vigencia de todo el mes de destino. Las que ya estén en ese ciclo no se repiten.</p>
      <div className="grid grid-cols-2 gap-3">
        {([["ciclo_origen", "Ciclo origen (AAAAMM)"], ["ciclo_destino", "Ciclo destino (AAAAMM)"]] as const).map(([k, label]) => (
          <label key={k}>{label}<input required name={k} pattern="\d{6}" className="input-field font-mono" value={f[k]} onChange={e => setF({ ...f, [k]: e.target.value })} /></label>
        ))}
      </div>
    </Modal>
  )
}

export function CobrarRendicionForm({ rendicion, onClose, onDone }: { rendicion: any; onClose: () => void; onDone: () => void }) {
  const { busy, guardar } = useGuardar(onDone)
  const [monto, setMonto] = useState("")
  return (
    <Modal titulo="Registrar cobro de rendición" onClose={onClose} busy={busy}
      onSubmit={() => guardar(async () => {
        await actividadesAbmApi.cobrar(rendicion.id, gs(Number(monto)))
        return "Cobro registrado"
      })}>
      <p>{rendicion.supplier_nombre} · ciclo {rendicion.ciclo} · saldo pendiente <b>{formatPYG(rendicion.saldo_pendiente)}</b></p>
      <label className="block">Monto cobrado (Gs)<input required type="number" min="1" className="input-field font-mono" value={monto} onChange={e => setMonto(e.target.value)} /></label>
    </Modal>
  )
}
