import { useState } from "react"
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

export function ActividadForm({ actividad, suppliers, onClose, onDone }: { actividad: any | null; suppliers: any[]; onClose: () => void; onDone: () => void }) {
  const { busy, guardar } = useGuardar(onDone)
  const [f, setF] = useState(() => ({
    nombre: actividad?.nombre || "",
    supplier_id: actividad?.supplier_id || "",
    ciclo: actividad?.ciclo || cicloActual(),
    vigente_desde: actividad?.vigente_desde || getTodayAsuncion(),
    vigente_hasta: actividad?.vigente_hasta || getTodayAsuncion(),
    tipo: actividad?.tipo || "escala",
    alcance: actividad?.alcance || "productos",
    presupuesto: String(actividad?.presupuesto ?? ""),
    cuenta_contable: actividad?.cuenta_contable || "",
    activa: actividad?.activa ?? true,
  }))
  const [tramos, setTramos] = useState([{ desde_cantidad: "1", porcentaje: "", cada: "", bonifica: "" }])
  const [productos, setProductos] = useState<any[]>([])
  const [busqueda, setBusqueda] = useState("")
  const [resultados, setResultados] = useState<any[]>([])
  const set = (k: string, v: unknown) => setF(p => ({ ...p, [k]: v }))

  const buscar = async (q: string) => {
    setBusqueda(q)
    setResultados(q.length < 3 ? [] : await api.products.list({ search: q, limit: 15 }).catch(() => []))
  }

  const num = (v: string) => (v === "" ? null : Number(v))

  const enviar = () => guardar(async () => {
    const comun = {
      nombre: f.nombre.trim(), tipo: f.tipo, vigente_desde: f.vigente_desde, vigente_hasta: f.vigente_hasta,
      presupuesto: gs(Number(f.presupuesto)), cuenta_contable: f.cuenta_contable || null, activa: f.activa,
    }
    if (actividad) {
      await actividadesAbmApi.update(actividad.id, comun)
      return "Actividad actualizada"
    }
    if (f.alcance === "productos" && productos.length === 0) throw new Error("Agregue al menos un producto")
    await actividadesAbmApi.create({
      ...comun, supplier_id: f.supplier_id, ciclo: f.ciclo, alcance: f.alcance,
      alcance_ids: f.alcance === "productos" ? productos.map(p => p.id) : [],
      tramos: tramos.map(t => ({
        desde_cantidad: Number(t.desde_cantidad || 1),
        porcentaje: f.tipo === "escala" ? num(t.porcentaje) : null,
        cada: f.tipo === "bonificacion" ? num(t.cada) : null,
        bonifica: f.tipo === "bonificacion" ? num(t.bonifica) : null,
      })),
    })
    return "Actividad creada"
  })

  return (
    <Modal titulo={actividad ? "Editar actividad" : "Nueva actividad"} onClose={onClose} onSubmit={enviar} busy={busy}>
      <label className="block">Nombre<input required className="input-field" value={f.nombre} onChange={e => set("nombre", e.target.value)} /></label>
      <div className="grid grid-cols-2 gap-3">
        <label>Proveedor
          <select required disabled={!!actividad} className="input-field" value={f.supplier_id} onChange={e => set("supplier_id", e.target.value)}>
            <option value="">Seleccionar...</option>
            {suppliers.map(s => <option key={s.id} value={s.id}>{s.razon_social || s.nombre}</option>)}
          </select>
        </label>
        <label>Ciclo (AAAAMM)<input required disabled={!!actividad} pattern="\d{6}" className="input-field font-mono" value={f.ciclo} onChange={e => set("ciclo", e.target.value)} /></label>
        <label>Vigente desde<input required type="date" className="input-field" value={f.vigente_desde} onChange={e => set("vigente_desde", e.target.value)} /></label>
        <label>Vigente hasta<input required type="date" className="input-field" value={f.vigente_hasta} onChange={e => set("vigente_hasta", e.target.value)} /></label>
        <label>Tipo
          <select className="input-field" value={f.tipo} onChange={e => set("tipo", e.target.value)}>
            <option value="escala">Escala de descuento</option>
            <option value="bonificacion">Bonificación</option>
          </select>
        </label>
        <label>Presupuesto (Gs)<input type="number" min="0" className="input-field font-mono" value={f.presupuesto} onChange={e => set("presupuesto", e.target.value)} /></label>
        <label>Cuenta contable<input className="input-field" value={f.cuenta_contable} onChange={e => set("cuenta_contable", e.target.value)} /></label>
        <label className="flex items-center gap-2 mt-4"><input type="checkbox" checked={f.activa} onChange={e => set("activa", e.target.checked)} /> Activa</label>
      </div>

      {!actividad && (
        <>
          <label className="block">Alcance
            <select className="input-field" value={f.alcance} onChange={e => set("alcance", e.target.value)}>
              <option value="productos">Productos elegidos</option>
              <option value="proveedor">Todo el proveedor</option>
            </select>
          </label>
          {f.alcance === "productos" && (
            <div className="space-y-2">
              <input className="input-field" placeholder="Buscar producto (3 letras o más)" value={busqueda} onChange={e => buscar(e.target.value)} />
              {resultados.map(p => (
                <button type="button" key={p.id} className="block w-full text-left px-2 py-1 hover:bg-gray-100 dark:hover:bg-gray-800 rounded"
                  onClick={() => { if (!productos.some(x => x.id === p.id)) setProductos(prev => [...prev, p]); setBusqueda(""); setResultados([]) }}>
                  {p.sku} · {p.nombre}
                </button>
              ))}
              {productos.map(p => (
                <span key={p.id} className="inline-flex gap-1 items-center mr-2 px-2 py-1 rounded bg-gray-100 dark:bg-gray-800">
                  {p.nombre}<button type="button" aria-label="Quitar" onClick={() => setProductos(prev => prev.filter(x => x.id !== p.id))}>x</button>
                </span>
              ))}
            </div>
          )}
          <div className="space-y-2">
            <p className="font-bold">Tramos</p>
            {tramos.map((t, i) => (
              <div key={i} className="grid grid-cols-3 gap-2">
                {(f.tipo === "escala" ? [["desde_cantidad", "Desde cantidad"], ["porcentaje", "% descuento"]] : [["desde_cantidad", "Desde cantidad"], ["cada", "Cada"], ["bonifica", "Bonifica"]]).map(([k, label]) => (
                  <input key={k} required type="number" step="any" min="0" placeholder={label} aria-label={label} className="input-field" value={(t as any)[k]}
                    onChange={e => setTramos(prev => prev.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} />
                ))}
              </div>
            ))}
            <button type="button" className="btn-ghost text-xs" onClick={() => setTramos(prev => [...prev, { desde_cantidad: "", porcentaje: "", cada: "", bonifica: "" }])}>Agregar tramo</button>
          </div>
        </>
      )}
    </Modal>
  )
}

export function CopiarCicloForm({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { busy, guardar } = useGuardar(onDone)
  const [f, setF] = useState({ ciclo_origen: cicloActual(), ciclo_destino: "", vigente_desde: "", vigente_hasta: "" })
  return (
    <Modal titulo="Copiar actividades de un ciclo" onClose={onClose} busy={busy}
      onSubmit={() => guardar(async () => `${(await actividadesAbmApi.copyCycle(f)).copied} actividades copiadas`)}>
      <p className="text-amber-600">Copiar dos veces al mismo destino duplica las actividades.</p>
      <div className="grid grid-cols-2 gap-3">
        {([["ciclo_origen", "Ciclo origen (AAAAMM)", "text"], ["ciclo_destino", "Ciclo destino (AAAAMM)", "text"], ["vigente_desde", "Vigente desde", "date"], ["vigente_hasta", "Vigente hasta", "date"]] as const).map(([k, label, type]) => (
          <label key={k}>{label}<input required type={type} pattern={type === "text" ? "\\d{6}" : undefined} className="input-field" value={f[k]} onChange={e => setF({ ...f, [k]: e.target.value })} /></label>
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
