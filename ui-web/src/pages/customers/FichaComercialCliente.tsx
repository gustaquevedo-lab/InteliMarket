import { useEffect, useState, type ReactNode } from "react"
import { api, type Customer, type CustomerCatalogos, type CustomerFicha } from "../../api"

const campo = "w-full bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded-2xl px-3.5 py-2.5 text-xs text-slate-900 dark:text-white"

export const FICHA_VACIA: CustomerFicha = {
  cod_subramo: null, cobrador_id: null, precio_politica: 0, credito_preventa_habilitado: false, canal_venta: null, categoria_cliente: null,
  barrio: null, zona: null, contribuyente: null, telefono2: null, observacion: null, latitud: null, longitud: null,
}

export const fichaDe = (c: Customer & Partial<CustomerFicha>) =>
  Object.fromEntries(Object.entries(FICHA_VACIA).map(([k, v]) => [k, c[k as keyof CustomerFicha] ?? v])) as unknown as CustomerFicha

/** Lo que cambió: guardar no debe pisar con un dato viejo lo que nadie tocó. */
export function cambios<T extends object>(antes: T, ahora: T): Partial<T> {
  return Object.fromEntries(Object.entries(ahora).filter(([k, v]) => v !== antes[k as keyof T])) as Partial<T>
}

function Campo({ titulo, children }: { titulo: string; children: ReactNode }) {
  return <label className="block"><span className="block font-black uppercase text-[10px] text-slate-400 mb-1">{titulo}</span>{children}</label>
}

/** Se pega tal como la da Google Maps: «-22.547012, -55.733215». */
function Ubicacion({ value, onChange }: { value: CustomerFicha; onChange: (v: CustomerFicha) => void }) {
  const actual = value.latitud != null && value.longitud != null ? `${value.latitud}, ${value.longitud}` : ""
  const [txt, setTxt] = useState(actual)
  const [mal, setMal] = useState(false)
  useEffect(() => { if (!mal) setTxt(actual) }, [actual]) // eslint-disable-line react-hooks/exhaustive-deps
  const salir = () => {
    const [la, lo, resto] = txt.split(",").map(x => (x.trim() ? Number(x) : NaN))
    if (!txt.trim()) { setMal(false); return onChange({ ...value, latitud: null, longitud: null }) }
    const ok = resto === undefined && Math.abs(la) <= 90 && Math.abs(lo) <= 180 && la !== 0 && lo !== 0
    setMal(!ok)
    if (ok) onChange({ ...value, latitud: la, longitud: lo })
  }
  return (
    <>
      <input className={campo} data-campo="ubicacion" placeholder="-22.547012, -55.733215" value={txt} onChange={e => setTxt(e.target.value)} onBlur={salir} />
      {mal && <span className="block text-[10px] text-rose-600 mt-1">Pegá latitud y longitud separadas por una coma. No se guarda hasta corregirla.</span>}
    </>
  )
}

/** Pestaña «Comercial» de la ficha del cliente, solo para la distribuidora (11-01). */
export default function FichaComercialCliente({ value, onChange }: { value: CustomerFicha; onChange: (v: CustomerFicha) => void }) {
  const [cat, setCat] = useState<CustomerCatalogos | null>(null)
  const [error, setError] = useState(false)
  useEffect(() => { api.customers.catalogos().then(setCat).catch(() => setError(true)) }, [])

  const poner = <K extends keyof CustomerFicha>(k: K, v: CustomerFicha[K]) => onChange({ ...value, [k]: v })
  const texto = (k: "barrio" | "zona" | "canal_venta" | "categoria_cliente" | "contribuyente" | "telefono2", max: number, opciones?: string[]) => (
    <>
      <input className={campo} maxLength={max} value={value[k] ?? ""} list={opciones ? `ficha-${k}` : undefined} data-campo={k}
        onChange={e => poner(k, e.target.value || null)} />
      {opciones && <datalist id={`ficha-${k}`}>{opciones.map(o => <option key={o} value={o} />)}</datalist>}
    </>
  )
  const ramo = cat?.subramos.find(s => s.cod_subramo === value.cod_subramo)

  if (error) return <p className="text-xs text-rose-600">No se pudieron cargar las opciones de la ficha. Cerrá y volvé a abrirla.</p>
  if (!cat) return <p className="text-xs text-slate-400">Cargando…</p>
  return (
    <div className="space-y-3.5 text-xs">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <Campo titulo="Tipo de negocio (subramo) *">
          <select className={campo} data-campo="cod_subramo" value={value.cod_subramo ?? ""} onChange={e => poner("cod_subramo", e.target.value || null)}>
            <option value="">Sin definir</option>
            {value.cod_subramo && !ramo && <option value={value.cod_subramo}>{value.cod_subramo}</option>}
            {cat.subramos.map(s => <option key={s.cod_subramo} value={s.cod_subramo}>{s.subramo_nombre}</option>)}
          </select>
          <span className="block text-[10px] text-slate-400 mt-1">Ramo: {ramo?.ramo_nombre ?? "—"}</span>
        </Campo>
        <Campo titulo="Cobrador *">
          <select className={campo} data-campo="cobrador_id" value={value.cobrador_id ?? ""} onChange={e => poner("cobrador_id", e.target.value || null)}>
            <option value="">Sin cobrador</option>
            {value.cobrador_id && !cat.cobradores.some(c => c.id === value.cobrador_id) && <option value={value.cobrador_id}>Persona que ya no está en la lista</option>}
            {cat.cobradores.map(c => <option key={c.id} value={c.id}>{c.nombre} ({c.codigo}){c.activo ? "" : " · inactivo"}</option>)}
          </select>
        </Campo>
        <Campo titulo="Lista de precios">
          <select className={campo} data-campo="precio_politica" value={value.precio_politica} onChange={e => poner("precio_politica", Number(e.target.value))}>
            {!cat.listas.some(l => l.codigo === value.precio_politica) && <option value={value.precio_politica}>Lista {value.precio_politica}</option>}
            {cat.listas.map(l => <option key={l.codigo} value={l.codigo}>{l.codigo} · {l.nombre}</option>)}
          </select>
        </Campo>
        <label className="flex items-center gap-2 self-center font-bold text-slate-700 dark:text-slate-300">
          <input type="checkbox" data-campo="credito_preventa_habilitado" checked={value.credito_preventa_habilitado}
            onChange={e => poner("credito_preventa_habilitado", e.target.checked)} />
          Puede comprar a crédito desde la preventa
        </label>
        <Campo titulo="Ubicación (latitud, longitud)"><Ubicacion value={value} onChange={onChange} /></Campo>
        <Campo titulo="Canal de venta">{texto("canal_venta", 40, cat.canales)}</Campo>
        <Campo titulo="Categoría">{texto("categoria_cliente", 10, cat.categorias)}</Campo>
        <Campo titulo="Barrio">{texto("barrio", 60, cat.barrios)}</Campo>
        <Campo titulo="Zona">{texto("zona", 60, cat.zonas)}</Campo>
        <Campo titulo="Nombre del contribuyente">{texto("contribuyente", 120)}</Campo>
        <Campo titulo="Segundo teléfono">{texto("telefono2", 25)}</Campo>
      </div>
      <Campo titulo="Observación">
        <textarea className={campo} rows={2} data-campo="observacion" value={value.observacion ?? ""} onChange={e => poner("observacion", e.target.value || null)} />
      </Campo>
    </div>
  )
}
