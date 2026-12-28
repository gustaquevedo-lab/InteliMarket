import { useEffect, useState } from "react"
import { historialApi, type CambioMaestro } from "../api/distribuidoraB"
import { formatNumber } from "../utils/format"

const TIPOS: Record<string, string> = { cliente: "Clientes", producto: "Productos y precios", proveedor: "Proveedores", persona: "Personal", usuario: "Usuarios", rol: "Permisos de los roles" }
const ACCION: Record<string, [string, string]> = { alta: ["Alta", "text-emerald-600"], cambio: ["Cambio", "text-indigo-600"], baja: ["Baja", "text-red-600"] }
const CAMPOS: Record<string, string> = {
  razon_social: "Nombre o razón social", limite_credito: "Límite de crédito", credito_limite: "Límite de crédito (ficha)", dias_plazo: "Plazo en días", dias_credito: "Plazo en días", price_list_id: "Lista de precios",
  precio_politica: "Política de precio", cobrador_id: "Cobrador", cod_subramo: "Código de subramo", subramo_nombre: "Subramo", cod_ramo: "Código de ramo", ramo_nombre: "Ramo", telefono: "Teléfono", telefono2: "Segundo teléfono",
  direccion: "Dirección", canal_venta: "Canal", categoria_cliente: "Categoría", observacion: "Observación", precio: "Precio", precio_venta: "Precio de venta", precio_unitario: "Precio", min_qty: "Desde qué cantidad", iva_tasa: "IVA %",
  supplier_id: "Proveedor", category_id: "Categoría", linea_id: "Línea", unidades_por_caja: "Unidades por caja", codigo_barra: "Código de barras", comision: "Comisión", password_hash: "Clave", pos_pin_hash: "PIN de caja", mfa_secret: "Doble verificación",
  rol: "Rol", role_id: "Rol", permission_id: "Permiso", user_id: "Usuario", activo: "Activo", warehouse_id: "Depósito", bloqueado_por_mora: "Bloqueado por mora", is_superadmin: "Acceso total",
}
const POR_PAGINA = 100
const cuando = (s: string) => new Date(s).toLocaleString("es-PY", { timeZone: "America/Asuncion", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false })
const nombreDe = (c: string) => CAMPOS[c] ?? (c.charAt(0).toUpperCase() + c.slice(1)).replace(/_/g, " ")
const valor = (v: unknown) => v === null || v === undefined || v === "" ? "vacío" : v === true ? "sí" : v === false ? "no" : typeof v === "number" ? formatNumber(v) : typeof v === "object" ? JSON.stringify(v) : String(v)

function Cambios({ c }: { c: CambioMaestro }) {
  const [todos, setTodos] = useState(false)
  const lista = c.accion === "cambio" ? c.cambios : c.cambios.filter(x => { const v = c.accion === "alta" ? x.despues : x.antes; return v !== null && v !== "" && v !== false })
  return (
    <ul className="space-y-0.5">
      {(todos ? lista : lista.slice(0, 5)).map(x => (
        <li key={x.campo}>
          <span className="text-gray-500">{nombreDe(x.campo)}: </span>
          {x.antes === "***" ? "se cambió (no se muestra)" : c.accion === "alta" ? valor(x.despues) : c.accion === "baja" ? valor(x.antes) : <><span className="line-through text-gray-400">{valor(x.antes)}</span> → <strong>{valor(x.despues)}</strong></>}
        </li>
      ))}
      {lista.length > 5 && <li><button className="text-indigo-600 hover:underline" onClick={() => setTodos(!todos)}>{todos ? "Ver menos" : `Ver ${lista.length - 5} más`}</button></li>}
    </ul>
  )
}

/** Quién cambió qué en clientes, productos, precios, límites y permisos (11-14). */
export default function HistorialCambiosPage() {
  const [f, setF] = useState({ tipo: "", buscar: "", desde: "", hasta: "" })
  const [pagina, setPagina] = useState(0)
  const [datos, setDatos] = useState<{ total: number; items: CambioMaestro[] } | null>(null)
  const [error, setError] = useState("")

  useEffect(() => {
    let vigente = true
    const t = setTimeout(() => {
      const p = Object.fromEntries(Object.entries(f).filter(([, v]) => v))
      historialApi.listar({ ...p, limit: POR_PAGINA, offset: pagina * POR_PAGINA })
        .then(r => { if (vigente) { setDatos(r); setError("") } }).catch(e => { if (vigente) setError(e?.message || "No se pudo cargar el historial") })
    }, 300)
    return () => { vigente = false; clearTimeout(t) }
  }, [f, pagina])

  const filtrar = (k: keyof typeof f, v: string) => { setPagina(0); setF({ ...f, [k]: v }) }
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold">Historial de cambios</h1>
        <p className="text-sm text-gray-500">Quién cambió qué, cuándo y qué decía antes. No incluye lo que llega de Columbia.</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input className="input-field w-72" placeholder="Cliente, producto o quién lo cambió" value={f.buscar} onChange={e => filtrar("buscar", e.target.value)} />
        <select className="input-field w-56" aria-label="Qué se cambió" value={f.tipo} onChange={e => filtrar("tipo", e.target.value)}>
          <option value="">Todo</option>{Object.entries(TIPOS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <label className="text-sm">Desde <input type="date" className="input-field w-40" value={f.desde} onChange={e => filtrar("desde", e.target.value)} /></label>
        <label className="text-sm">Hasta <input type="date" className="input-field w-40" value={f.hasta} onChange={e => filtrar("hasta", e.target.value)} /></label>
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
      {!error && !datos && <p className="text-sm text-gray-400">Cargando…</p>}
      {!error && datos && !datos.items.length && <p className="text-sm text-gray-500">No hay cambios con esos filtros.</p>}
      {!error && !!datos?.items.length && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-tabla="historial">
            <thead><tr className="text-left text-xs uppercase text-gray-400">{["Fecha", "Quién", "Acción", "Ficha", "Antes y después"].map(c => <th key={c} className="py-2 pr-4">{c}</th>)}</tr></thead>
            <tbody>
              {datos.items.map(c => (
                <tr key={c.id} className="border-t border-gray-100 align-top dark:border-gray-800">
                  <td className="whitespace-nowrap py-2 pr-4">{cuando(c.created_at)}</td><td className="pr-4 py-2">{c.usuario || "—"}</td>
                  <td className={`pr-4 py-2 ${ACCION[c.accion][1]}`}>{ACCION[c.accion][0]}</td>
                  <td className="pr-4 py-2">{c.ficha || "Ficha borrada"}<div className="text-xs text-gray-400">{TIPOS[c.tipo]}{c.detalle && ` · ${c.detalle}`}</div></td>
                  <td className="py-2"><Cambios c={c} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!!datos && datos.total > POR_PAGINA && (
        <div className="flex items-center gap-3 text-sm">
          <button className="btn-outline" disabled={!pagina} onClick={() => setPagina(pagina - 1)}>Anterior</button>
          <span>{pagina * POR_PAGINA + 1} a {Math.min((pagina + 1) * POR_PAGINA, datos.total)} de {formatNumber(datos.total)}</span>
          <button className="btn-outline" disabled={(pagina + 1) * POR_PAGINA >= datos.total} onClick={() => setPagina(pagina + 1)}>Siguiente</button>
        </div>
      )}
    </div>
  )
}
