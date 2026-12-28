import { useEffect, useMemo, useState, type FormEvent } from "react"
import { api, type Warehouse } from "../../api"
import { personalApi, type Persona } from "../../api/distribuidoraB"
import { Modal } from "../../components/Modal"
import { usePermissions } from "../../context/PermissionsContext"
import { useToast } from "../../context/ToastContext"

const TAREAS: Record<string, string> = { vendedor: "Vende", cobrador: "Cobra", chofer: "Maneja", ayudante: "Ayuda en reparto" }
const EDITABLES = ["nombre", "cedula", "cargo", "sucursal", "warehouse_id", "vinculo", "telefono", "fecha_ingreso", "activo"] as const
const NUEVA: Partial<Persona> = { codigo: "", nombre: "", activo: true }
const sinAcentos = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase()
const distintos = (l: Persona[], k: "cargo" | "sucursal" | "vinculo") => [...new Set(l.map(p => p[k]).filter(Boolean) as string[])].sort()
const fecha = (s: string | null) => s ? s.split("-").reverse().join("/") : "—"

function Ficha({ persona, gente, depositos, onClose, onSaved }: { persona: Persona | null; gente: Persona[]; depositos: Warehouse[]; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState<Partial<Persona>>(persona ?? NUEVA)
  const [guardando, setGuardando] = useState(false)
  const toast = useToast()
  const guardar = async (e: FormEvent) => {
    e.preventDefault()
    setGuardando(true)
    try {
      if (persona) {
        const cambio = Object.fromEntries(EDITABLES.filter(k => f[k] !== persona[k]).map(k => [k, f[k]]))
        if (Object.keys(cambio).length) await personalApi.editarPersona(persona.codigo, cambio)
      } else {
        const { activo: _, ...datos } = f
        await personalApi.altaPersona(datos)
      }
      toast.success("Guardado", f.nombre)
      onSaved()
    } catch (err: any) { toast.error("No se guardó", err?.message) } finally { setGuardando(false) }
  }
  const texto = (k: "codigo" | "nombre" | "cedula" | "telefono" | "cargo" | "sucursal" | "vinculo" | "fecha_ingreso", titulo: string, max: number, extra: Record<string, unknown> = {}) => (
    <label className="block text-sm">{titulo}
      <input className="input-field w-full" aria-label={titulo} maxLength={max} value={f[k] ?? ""} onChange={e => setF({ ...f, [k]: e.target.value || null })} {...extra} />
    </label>
  )
  return (
    <Modal open onClose={onClose} size="lg" title={persona ? `${persona.codigo} · ${persona.nombre}` : "Nueva persona"}>
      <form onSubmit={guardar} className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          {!persona && texto("codigo", "Código", 20, { required: true, pattern: "[A-Za-z0-9_]+" })}
          {texto("nombre", "Nombre y apellido", 150, { required: true, minLength: 3 })}
          {texto("cedula", "Cédula", 30)}
          {texto("cargo", "Cargo", 60, { list: "cargos" })}
          {texto("sucursal", "Sucursal", 60, { list: "sucursales" })}
          <label className="block text-sm">Depósito
            <select className="input-field w-full" value={f.warehouse_id ?? ""} onChange={e => setF({ ...f, warehouse_id: e.target.value || null })}>
              <option value="">Sin depósito</option>
              {depositos.map(d => <option key={d.id} value={d.id}>{d.nombre}</option>)}
            </select>
          </label>
          {texto("vinculo", "Tipo de vínculo", 30, { list: "vinculos" })}
          {texto("telefono", "Teléfono", 25)}
          {texto("fecha_ingreso", "Fecha de ingreso", 10, { type: "date" })}
        </div>
        <datalist id="cargos">{distintos(gente, "cargo").map(x => <option key={x} value={x} />)}</datalist>
        <datalist id="sucursales">{distintos(gente, "sucursal").map(x => <option key={x} value={x} />)}</datalist>
        <datalist id="vinculos">{distintos(gente, "vinculo").map(x => <option key={x} value={x} />)}</datalist>
        {persona && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!f.activo} onChange={e => setF({ ...f, activo: e.target.checked })} />Trabaja actualmente</label>}
        <p className="text-xs text-gray-500">Esto no crea un usuario ni manda datos a SueldOK.</p>
        <div className="flex justify-end gap-2">
          <button type="button" className="btn-outline" onClick={onClose}>Cancelar</button>
          <button className="btn-primary" disabled={guardando}>{guardando ? "Guardando…" : "Guardar"}</button>
        </div>
      </form>
    </Modal>
  )
}

/** Padrón del personal: quién es cada uno, su cargo y dónde trabaja (11-07). */
export default function PadronPage() {
  const [gente, setGente] = useState<Persona[] | null>(null)
  const [depositos, setDepositos] = useState<Warehouse[]>([])
  const [error, setError] = useState("")
  const [buscar, setBuscar] = useState("")
  const [cargo, setCargo] = useState("")
  const [sucursal, setSucursal] = useState("")
  const [tarea, setTarea] = useState("")
  const [inactivos, setInactivos] = useState(false)
  const [abierta, setAbierta] = useState<Persona | "nueva" | null>(null)
  const puedeEditar = usePermissions().hasPermission("users:manage")

  const cargar = () => personalApi.padron().then(setGente).catch(e => setError(e?.message || "No se pudo cargar el padrón"))
  useEffect(() => { cargar(); api.warehouses.list().then(setDepositos).catch(() => {}) }, [])

  const filas = useMemo(() => {
    const palabras = sinAcentos(buscar).split(/\s+/).filter(Boolean)
    return (gente ?? []).filter(p => (inactivos || p.activo) && (!cargo || p.cargo === cargo) && (!sucursal || p.sucursal === sucursal) && (!tarea || p.tareas.includes(tarea))
      && palabras.every(x => sinAcentos(`${p.codigo} ${p.nombre} ${p.cedula ?? ""}`).includes(x)))
  }, [gente, buscar, cargo, sucursal, tarea, inactivos])

  if (error) return <p className="text-sm text-red-600">{error}</p>
  if (!gente) return <p className="text-sm text-gray-400">Cargando…</p>
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold">Padrón del Personal</h1>
          <p className="text-sm text-gray-500">{filas.length} personas. Lo que hace cada una sale de sus ventas, cobros y viajes de los últimos 90 días.</p>
        </div>
        {puedeEditar && <button className="btn-primary" onClick={() => setAbierta("nueva")}>Agregar persona</button>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input className="input-field w-64" placeholder="Código, nombre o cédula" value={buscar} onChange={e => setBuscar(e.target.value)} />
        <select className="input-field w-56" aria-label="Cargo" value={cargo} onChange={e => setCargo(e.target.value)}>
          <option value="">Todos los cargos</option>{distintos(gente, "cargo").map(x => <option key={x}>{x}</option>)}
        </select>
        <select className="input-field w-44" aria-label="Sucursal" value={sucursal} onChange={e => setSucursal(e.target.value)}>
          <option value="">Todas las sucursales</option>{distintos(gente, "sucursal").map(x => <option key={x}>{x}</option>)}
        </select>
        <select className="input-field w-44" aria-label="Tarea" value={tarea} onChange={e => setTarea(e.target.value)}>
          <option value="">Todas las tareas</option>{Object.entries(TAREAS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={inactivos} onChange={e => setInactivos(e.target.checked)} />Mostrar a quienes ya no trabajan</label>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm" data-tabla="padron">
          <thead><tr className="text-left text-xs uppercase text-gray-400">{["Código", "Nombre", "Cédula", "Cargo", "Sucursal", "Depósito", "Tareas", "Ingreso", "Usuario", ""].map((c, i) => <th key={i} className="py-2 pr-3">{c}</th>)}</tr></thead>
          <tbody>
            {filas.map(p => (
              <tr key={p.codigo} className={`border-t border-gray-100 dark:border-gray-800 ${p.activo ? "" : "text-gray-400"}`}>
                <td className="py-1.5 pr-3 font-mono">{p.codigo}</td><td className="pr-3">{p.nombre}{!p.activo && " (no trabaja)"}</td><td className="pr-3">{p.cedula || "—"}</td>
                <td className="pr-3">{p.cargo || "—"}</td><td className="pr-3">{p.sucursal || "—"}</td><td className="pr-3">{p.deposito || "—"}</td>
                <td className="pr-3">{p.tareas.map(t => TAREAS[t]).join(", ") || "—"}</td><td className="pr-3">{fecha(p.fecha_ingreso)}</td><td className="pr-3">{p.usuario ? "Sí" : "No"}</td>
                <td>{puedeEditar && <button className="text-indigo-600 hover:underline" onClick={() => setAbierta(p)}>Editar</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {abierta && <Ficha persona={abierta === "nueva" ? null : abierta} gente={gente} depositos={depositos} onClose={() => setAbierta(null)} onSaved={() => { setAbierta(null); cargar() }} />}
    </div>
  )
}
