import { useCallback, useEffect, useMemo, useState } from "react"
import { FileSpreadsheet, Loader2, Search } from "lucide-react"
import { api, type InformeComercial } from "../../api"
import { usePermissions } from "../../context/PermissionsContext"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"

type Cual = "descuentos" | "sin_compra" | "dias_stock" | "sin_movimiento" | "stock_kardex" | "detalle"
const INFORMES: { id: Cual; nombre: string; ayuda: string }[] = [
  { id: "descuentos", nombre: "Descuentos dados", ayuda: "Lo que se dejó de cobrar en el período elegido arriba: descuentos de actividades, mercadería gratis y notas de crédito por descuento." },
  { id: "sin_compra", nombre: "Clientes sin compra", ayuda: "Clientes activos que hace más de esos días no compran. Con proveedor elegido, mira solo sus productos." },
  { id: "dias_stock", nombre: "Días de stock", ayuda: "Para cuántos días alcanza lo que hay, a la venta de los últimos 30 días. Sin días: no se vendió." },
  { id: "sin_movimiento", nombre: "Productos muertos", ayuda: "Productos activos sin existencia en ningún depósito y sin compras hace más de esos días. Los que nunca se compraron no aparecen." },
  { id: "detalle", nombre: "Detalle de ventas", ayuda: "Cada renglón facturado con vendedor, cliente, ciudad, línea, cajas, descuento y costo, para armar tablas propias en Excel. Hasta un mes; las notas de crédito restan." },
  { id: "stock_kardex", nombre: "Existencia que no cierra", ayuda: "Compara lo que hay con lo que debería haber según la última foto de fin de mes y los movimientos posteriores. No incluye los depósitos que no salieron en esa foto. Si la lista está vacía, todo cierra." },
]
const FILAS = 300 // dibujar miles de filas traba la pantalla; el Excel las lleva todas
const campo = "rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"

const mostrar = (v: string | number | null, tipo: string) =>
  v == null || v === "" ? "—"
    : tipo === "gs" ? formatPYG(Number(v))
    : tipo === "numero" ? Number(v).toLocaleString("es-PY")
    : tipo === "fecha" ? String(v).split("-").reverse().join("/")
    : v

export default function InformesComercialesTab({ desde, hasta }: { desde: string; hasta: string }) {
  const toast = useToast()
  const [cual, setCual] = useState<Cual>("descuentos")
  const [por, setPor] = useState("vendedor")
  const [dias, setDias] = useState(30)
  const [proveedor, setProveedor] = useState("")
  const [deposito, setDeposito] = useState("")
  const [proveedores, setProveedores] = useState<{ id: string; razon_social: string }[]>([])
  const [depositos, setDepositos] = useState<{ id: string; nombre: string }[]>([])
  const [datos, setDatos] = useState<InformeComercial | null>(null)
  const [cargando, setCargando] = useState(false)
  const [diasMuerto, setDiasMuerto] = useState(300)
  const [confirmar, setConfirmar] = useState(false)
  const [inactivando, setInactivando] = useState(false)
  const { hasPermission } = usePermissions()
  const [bajando, setBajando] = useState(false)
  const [busca, setBusca] = useState("")

  useEffect(() => {
    api.suppliers.list().then((r: any) => setProveedores(Array.isArray(r) ? r : r?.items || [])).catch(() => setProveedores([]))
    api.warehouses.list().then((r: any) => setDepositos(Array.isArray(r) ? r : r?.items || [])).catch(() => setDepositos([]))
  }, [])

  const params = useMemo(() => cual === "descuentos" ? { por, fecha_desde: desde, fecha_hasta: hasta }
    : cual === "sin_compra" ? { dias, supplier_id: proveedor || undefined }
    : cual === "sin_movimiento" ? { dias: diasMuerto, supplier_id: proveedor || undefined }
    : cual === "detalle" ? { fecha_desde: desde, fecha_hasta: hasta, supplier_id: proveedor || undefined }
    : cual === "stock_kardex" ? { warehouse_id: deposito || undefined }
    : { supplier_id: proveedor || undefined, warehouse_id: deposito || undefined }, [cual, por, desde, hasta, dias, diasMuerto, proveedor, deposito])

  const cargar = useCallback(async () => {
    setCargando(true)
    try {
      setDatos(await api.reports.comercial(cual, params))
    } catch (e: any) {
      setDatos(null)
      toast.error("No se pudo cargar el informe", e.message)
    } finally {
      setCargando(false)
    }
  }, [cual, params])
  useEffect(() => { void cargar() }, [cargar])

  const filas = useMemo(() => {
    const t = busca.trim().toLowerCase()
    return (datos?.filas || []).filter((f) => !t || Object.values(f).some((v) => String(v ?? "").toLowerCase().includes(t)))
  }, [datos, busca])

  const bajar = async () => {
    setBajando(true)
    try { await api.reports.downloadComercial(cual, params) } catch (e: any) { toast.error("No se pudo bajar el Excel", e.message) } finally { setBajando(false) }
  }
  const inactivar = async () => {
    setInactivando(true)
    try {
      const r = await api.reports.inactivarSinMovimiento(filas.map((f) => String(f.id)), diasMuerto)
      toast.success("Productos inactivados", `${r.inactivados} de ${r.pedidos}. Se pueden volver a activar desde la ficha del producto.`)
      setConfirmar(false)
      await cargar()
    } catch (e: any) { toast.error("No se pudieron inactivar", e.message) } finally { setInactivando(false) }
  }
  const numerica = (t: string) => t === "gs" || t === "numero"

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {INFORMES.map((i) => (
          <button key={i.id} onClick={() => { setDatos(null); setCual(i.id) }}
            className={`cursor-pointer rounded-xl px-4 py-2 text-xs font-bold ${cual === i.id ? "bg-emerald-600 text-white" : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300"}`}>
            {i.nombre}
          </button>
        ))}
      </div>
      <p className="text-sm text-slate-500">{INFORMES.find((i) => i.id === cual)?.ayuda}</p>
      <div className="flex flex-wrap items-center gap-2">
        {cual === "descuentos" && (
          <select aria-label="Agrupar por" value={por} onChange={(e) => setPor(e.target.value)} className={campo}>
            <option value="vendedor">Por vendedor</option>
            <option value="cliente">Por cliente</option>
            <option value="actividad">Por actividad</option>
            <option value="nota">Notas de crédito, una por una</option>
          </select>
        )}
        {cual === "sin_compra" && (
          <select aria-label="Días sin comprar" value={dias} onChange={(e) => setDias(Number(e.target.value))} className={campo}>
            {[30, 60, 90, 120].map((d) => <option key={d} value={d}>Más de {d} días</option>)}
          </select>
        )}
        {cual === "sin_movimiento" && (
          <select aria-label="Días sin compras" value={diasMuerto} onChange={(e) => { setConfirmar(false); setDiasMuerto(Number(e.target.value)) }} className={campo}>
            {[180, 300, 365, 730].map((d) => <option key={d} value={d}>Más de {d} días</option>)}
          </select>
        )}
        {cual !== "descuentos" && cual !== "stock_kardex" && (
          <select aria-label="Proveedor" value={proveedor} onChange={(e) => setProveedor(e.target.value)} className={`${campo} max-w-xs`}>
            <option value="">Todos los proveedores</option>
            {proveedores.map((p) => <option key={p.id} value={p.id}>{p.razon_social}</option>)}
          </select>
        )}
        {(cual === "dias_stock" || cual === "stock_kardex") && (
          <select aria-label="Depósito" value={deposito} onChange={(e) => setDeposito(e.target.value)} className={campo}>
            <option value="">Todos los depósitos</option>
            {depositos.map((d) => <option key={d.id} value={d.id}>{d.nombre}</option>)}
          </select>
        )}
        <div className="relative">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar en el informe" className={`${campo} pl-9`} />
        </div>
        {cual === "sin_movimiento" && filas.length > 0 && hasPermission("products:write") && (
          confirmar ? (
            <span className="flex items-center gap-2 text-sm">
              ¿Inactivar {filas.length.toLocaleString("es-PY")} productos?
              <button onClick={inactivar} disabled={inactivando} className="cursor-pointer rounded-xl bg-red-600 px-4 py-2 text-xs font-bold text-white disabled:opacity-50">Sí, inactivar</button>
              <button onClick={() => setConfirmar(false)} className="cursor-pointer rounded-xl bg-slate-100 px-4 py-2 text-xs font-bold text-slate-600 dark:bg-slate-800 dark:text-slate-300">No</button>
            </span>
          ) : (
            <button onClick={() => setConfirmar(true)} className="cursor-pointer rounded-xl border border-red-200 px-4 py-2 text-xs font-bold text-red-600 dark:border-red-900">Inactivar los de la lista</button>
          )
        )}
        <button onClick={bajar} disabled={bajando || !datos?.filas.length}
          className="ml-auto flex cursor-pointer items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white disabled:opacity-50">
          {bajando ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileSpreadsheet className="h-4 w-4" />} Excel
        </button>
      </div>

      {cargando ? (
        <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-slate-400" /></div>
      ) : !datos || !filas.length ? (
        <p className="py-16 text-center text-sm text-slate-500">{datos ? (cual === "stock_kardex" && !busca ? "Todo cierra: no hay diferencias." : "No hay nada para mostrar con estos filtros.") : "Sin datos."}</p>
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs text-slate-500 dark:bg-slate-800/60">
              <tr>{datos.columnas.map((c) => <th key={c.clave} className={`px-4 py-3 ${numerica(c.tipo) ? "text-right" : ""}`}>{c.titulo}</th>)}</tr>
            </thead>
            <tbody>
              {!busca && (
                <tr data-total className="border-t border-slate-200 bg-slate-50 font-bold dark:border-slate-700 dark:bg-slate-800/40">
                  {datos.columnas.map((c, i) => (
                    <td key={c.clave} className={`whitespace-nowrap px-4 py-2 ${numerica(c.tipo) ? "text-right" : ""}`}>
                      {i === 0 ? `Total (${(datos.cantidad ?? datos.filas.length).toLocaleString("es-PY")})` : c.clave in datos.totales ? mostrar(datos.totales[c.clave], c.tipo) : ""}
                    </td>
                  ))}
                </tr>
              )}
              {filas.slice(0, FILAS).map((f, i) => (
                <tr key={i} data-fila className="border-t border-slate-100 dark:border-slate-800">
                  {datos.columnas.map((c) => (
                    <td key={c.clave} className={`px-4 py-2 ${numerica(c.tipo) ? "whitespace-nowrap text-right tabular-nums" : ""}`}>{mostrar(f[c.clave], c.tipo)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {datos.cantidad != null && datos.cantidad > datos.filas.length && <p className="border-t border-slate-100 px-4 py-3 text-xs text-slate-500 dark:border-slate-800">Se muestran las primeras {datos.filas.length} de {datos.cantidad.toLocaleString("es-PY")}; los totales son de todas y el Excel las lleva todas.</p>}
          {filas.length > FILAS && <p className="border-t border-slate-100 px-4 py-3 text-xs text-slate-500 dark:border-slate-800">Se muestran {FILAS} de {filas.length.toLocaleString("es-PY")}. El Excel las lleva todas.</p>}
        </div>
      )}
    </div>
  )
}
