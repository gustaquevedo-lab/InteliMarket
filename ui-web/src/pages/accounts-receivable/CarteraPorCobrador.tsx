import { useCallback, useEffect, useMemo, useState } from "react"
import { Download, Loader2 } from "lucide-react"
import { carteraApi, type CarteraDocumento, type CarteraGrupo, type ModoCartera } from "../../api/distribuidoraA"
import { useToast } from "../../context/ToastContext"
import { formatDate, formatPYG } from "../../utils/format"

const MODOS: [ModoCartera, string][] = [["cobrador", "Por cobrador"], ["vendedor", "Por vendedor"], ["ruta", "Por ruta"]]
const NUM = "p-2 text-right font-mono whitespace-nowrap"
const suma = (docs: { saldo: number }[]) => docs.reduce((t, d) => t + d.saldo, 0)
const titulo = (g: CarteraGrupo, por: ModoCartera) => g.nombre || (g.id ? "Sin nombre" : por === "ruta" ? "Sin ruta" : "Sin asignar")

/** Lo pendiente de cada cobrador, vendedor o ruta, y el pase de documentos a otro cobrador. */
export default function CarteraPorCobrador() {
  const toast = useToast()
  const [por, setPor] = useState<ModoCartera>("cobrador")
  const [plazo, setPlazo] = useState(false)
  const [grupos, setGrupos] = useState<CarteraGrupo[] | null>(null)
  const [elegido, setElegido] = useState<CarteraGrupo | null>(null)
  const [docs, setDocs] = useState<CarteraDocumento[] | null>(null)
  const [marcados, setMarcados] = useState<Set<string>>(new Set())
  const [cobradores, setCobradores] = useState<{ id: string; codigo: string; nombre: string }[]>([])
  const [destino, setDestino] = useState("")
  const [clientes, setClientes] = useState(false)
  const [guardando, setGuardando] = useState(false)
  const [error, setError] = useState("")

  const cargar = useCallback(async () => {
    setError("")
    try {
      const g = await carteraApi.resumen(por, plazo)
      setGrupos(g)
      setElegido((e) => e && (g.find((x) => x.id === e.id) ?? null))
    } catch (e: any) { setError(e?.message || "No se pudo leer la cartera") }
  }, [por, plazo])
  useEffect(() => { setGrupos(null); setElegido(null); cargar() }, [cargar])
  useEffect(() => { carteraApi.cobradores().then(setCobradores).catch(() => setCobradores([])) }, [])
  useEffect(() => {
    let vivo = true
    setDocs(null); setMarcados(new Set())
    if (elegido) carteraApi.documentos(por, elegido.id, plazo).then((d) => vivo && setDocs(d)).catch((e) => vivo && setError(e?.message || "No se pudieron leer los documentos"))
    return () => { vivo = false }
  }, [elegido, por, plazo])

  const seleccion = useMemo(() => (docs ?? []).filter((d) => marcados.has(d.id)), [docs, marcados])
  const marcar = (ids: string[], si: boolean) => setMarcados((m) => { const n = new Set(m); ids.forEach((i) => (si ? n.add(i) : n.delete(i))); return n })

  const pasar = async () => {
    setGuardando(true)
    try {
      const r = await carteraApi.cambiarCobrador({ documentos: seleccion.map((d) => d.id), cobrador_id: destino, clientes })
      toast.success("Cobrador cambiado", `${r.documentos} documentos${r.clientes ? ` y ${r.clientes} clientes` : ""}`)
      setDestino(""); setClientes(false)
      await cargar()
    } catch (e: any) { toast.error("No se pudo cambiar el cobrador", e?.message) }
    finally { setGuardando(false) }
  }

  return (
    <div className="space-y-4" data-cartera={por}>
      <div className="card flex flex-wrap items-center gap-2 p-3">
        {MODOS.map(([k, n]) => (
          <button key={k} type="button" aria-pressed={por === k} onClick={() => setPor(k)} className={por === k ? "btn-primary text-sm" : "btn-ghost text-sm"}>{n}</button>))}
        <label className="ml-2 flex items-center gap-2 text-sm"><input name="plazo" type="checkbox" checked={plazo} onChange={(e) => setPlazo(e.target.checked)} />Sumar los cheques a plazo</label>
        {grupos && <span className="ml-auto text-sm text-gray-600 dark:text-gray-300">{por === "ruta" ? "Un cliente de varias rutas figura en cada una" : <>{plazo ? "Con cheques a plazo" : "Facturas, cheques devueltos y pagarés"}: <b className="font-mono">{formatPYG(suma(grupos))}</b></>}</span>}
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
      {!grupos ? !error && <Loader2 className="h-5 w-5 animate-spin text-gray-400" /> : (
        <div className="grid items-start gap-4 xl:grid-cols-[26rem_1fr]">
          <div className="card max-h-[70vh] overflow-auto">
            <table className="w-full text-left text-sm">
              <thead className="sticky top-0 bg-white dark:bg-gray-900"><tr className="text-xs text-gray-500"><th className="p-2">{por === "ruta" ? "Ruta" : "Persona"}</th><th className="p-2 text-right">Doc.</th><th className="p-2 text-right">Saldo</th></tr></thead>
              <tbody>{grupos.map((g) => (
                <tr key={g.id ?? "sin"} data-grupo={g.codigo ?? g.id ?? "sin"} className={`border-t border-gray-100 dark:border-gray-800 ${elegido?.id === g.id && elegido ? "bg-blue-50 dark:bg-blue-950/40" : ""}`}>
                  <td className="p-2"><button type="button" className="text-left font-semibold text-blue-700 hover:underline dark:text-blue-400" onClick={() => setElegido(g)}>{titulo(g, por)}</button>
                    <div className="text-xs text-gray-500">{g.codigo && `Cód. ${g.codigo} · `}{g.clientes} {g.clientes === 1 ? "cliente" : "clientes"}{!g.activo && <span className="text-red-600"> · ya no trabaja</span>}</div></td>
                  <td className={NUM}>{g.documentos}</td>
                  <td className={NUM}>{formatPYG(g.saldo)}{g.vencido > 0 && <div className="text-xs text-red-600">vencido {formatPYG(g.vencido)}</div>}</td>
                </tr>))}
                {!grupos.length && <tr><td colSpan={3} className="p-4 text-gray-500">No hay documentos pendientes.</td></tr>}</tbody>
            </table>
          </div>
          <div className="card space-y-3 p-4">
            {!elegido ? <p className="text-sm text-gray-500">Elegí {por === "ruta" ? "una ruta" : "una persona"} para ver sus documentos.</p> : !docs ? <Loader2 className="h-5 w-5 animate-spin text-gray-400" /> : (<>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h3 className="text-base font-bold text-gray-900 dark:text-white">{titulo(elegido, por)}: {docs.length} documentos, <span className="font-mono">{formatPYG(suma(docs))}</span></h3>
                <button type="button" className="btn-ghost flex items-center gap-1.5 text-sm" onClick={() => carteraApi.excel(por, elegido.id, titulo(elegido, por), plazo).catch((e) => toast.error("No se pudo descargar", e?.message))}><Download className="h-4 w-4" />Excel</button>
              </div>
              {seleccion.length > 0 && (
                <div className="flex flex-wrap items-center gap-3 rounded-xl bg-gray-50 p-3 text-sm dark:bg-gray-800/60">
                  <span>{seleccion.length} {seleccion.length === 1 ? "elegido" : "elegidos"}, <b className="font-mono">{formatPYG(suma(seleccion))}</b></span>
                  <select name="destino" aria-label="Pasar al cobrador" className="input-field w-auto text-sm" value={destino} onChange={(e) => setDestino(e.target.value)}>
                    <option value="">Pasar a…</option>{cobradores.map((c) => <option key={c.id} value={c.id}>{c.nombre} ({c.codigo})</option>)}
                  </select>
                  <label className="flex items-center gap-2"><input name="clientes" type="checkbox" checked={clientes} onChange={(e) => setClientes(e.target.checked)} />También las próximas facturas de estos clientes</label>
                  <button type="button" className="btn-primary text-sm" disabled={!destino || guardando} onClick={pasar}>{guardando ? "Cambiando…" : "Cambiar cobrador"}</button>
                </div>)}
              <div className="max-h-[60vh] overflow-auto">
                <table className="w-full text-left text-sm">
                  <thead className="sticky top-0 bg-white dark:bg-gray-900"><tr className="text-xs text-gray-500">
                    <th className="p-2"><input type="checkbox" aria-label="Elegir todos" checked={docs.length > 0 && seleccion.length === docs.length} onChange={(e) => marcar(docs.map((d) => d.id), e.target.checked)} /></th>
                    <th className="p-2">Cliente</th><th className="p-2">Documento</th><th className="p-2">Vence</th><th className="p-2 text-right">Saldo</th>{por !== "cobrador" && <th className="p-2">Cobrador</th>}</tr></thead>
                  <tbody>{docs.map((d) => (
                    <tr key={d.id} className="border-t border-gray-100 dark:border-gray-800">
                      <td className="p-2"><input type="checkbox" aria-label={`Elegir ${d.numero}`} checked={marcados.has(d.id)} onChange={(e) => marcar([d.id], e.target.checked)} /></td>
                      <td className="p-2">{d.cliente || "Sin nombre"}<div className="text-xs text-gray-500">{d.cliente_codigo && `Cód. ${d.cliente_codigo}`}{d.telefono && ` · ${d.telefono}`}</div></td>
                      <td className="p-2"><span className="font-mono">{d.numero}</span><div className="text-xs text-gray-500">{d.nombre}</div></td>
                      <td className="whitespace-nowrap p-2">{d.vence ? formatDate(d.vence) : "Sin fecha"}{d.atraso > 0 && <div className="text-xs text-red-600">{d.atraso} {d.atraso === 1 ? "día" : "días"} de atraso</div>}</td>
                      <td className={NUM}>{formatPYG(d.saldo)}{d.saldo !== d.monto && <div className="text-xs text-gray-500">de {formatPYG(d.monto)}</div>}</td>
                      {por !== "cobrador" && <td className="p-2">{d.cobrador || "Sin asignar"}</td>}
                    </tr>))}</tbody>
                </table>
              </div></>)}
          </div>
        </div>)}
    </div>
  )
}
