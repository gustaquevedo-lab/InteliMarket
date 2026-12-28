import { Fragment, useEffect, useMemo, useState } from "react"
import { Download, Loader2, Plus, Trash2 } from "lucide-react"
import { api } from "../../api"
import { Modal } from "../../components/Modal"
import { useToast } from "../../context/ToastContext"
import { formatDate, formatPYG } from "../../utils/format"

type Cuenta = { id: string; codigo: string; nombre: string; acepta_asientos?: boolean }
type Comprobante = { clave: string; numero: string; documento: string | null; origen: string; fecha: string; concepto: string; lineas: number; total_debe: number; total_haber: number; se_puede_reversar: boolean; reversado: boolean }
type Linea = { cuenta: string; nombre: string; concepto: string; documento: string | null; debe: number; haber: number }

const ORIGEN: Record<string, string> = { columbia: "Columbia", manual: "A mano", reversal: "Reverso", actividad_rendicion: "Actividades" }
const POR_PAGINA = 100
const hoy = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
const entero = (s: string) => Number(s.replace(/\D/g, "")) || 0

const DOCUMENTO: Record<string, string> = {
  venta: "Venta", devolucion: "Nota de crédito", compra: "Compra", cobro: "Cobro", pago_proveedor: "Pago a proveedor", deposito: "Depósito", cierre_caja: "Cierre de caja",
  ajuste_inventario: "Ajuste de stock", pagare: "Pagaré", cobro_pagare: "Cobro de pagaré", cheque_al_dia: "Cheque al día", cheque_rechazado: "Cheque devuelto",
}

/** Operaciones grabadas que no pudieron entrar al libro, con el motivo. No se muestra si no hay ninguna. */
export function AsientosPendientes({ version, onCambio }: { version: number; onCambio: () => void }) {
  const toast = useToast()
  const [filas, setFilas] = useState<{ doc_tipo: string; doc_id: string; motivo: string; numero: string | null; fecha: string | null }[]>([])
  const [error, setError] = useState("")
  const [ocupado, setOcupado] = useState(false)
  useEffect(() => {
    let vivo = true
    api.integratedFinance.listPendingEntries().then((f) => { if (vivo) { setFilas(f); setError("") } }).catch((e) => vivo && setError(e?.message || "No se pudo leer"))
    return () => { vivo = false }
  }, [version])
  const reintentar = async () => {
    setOcupado(true)
    try {
      const r = await api.integratedFinance.retryPendingEntries()
      toast[r.pendientes.length ? "info" : "success"](`${r.asentados} asentados`, r.pendientes.length ? `Quedan ${r.pendientes.length} sin asentar` : "No queda nada pendiente")
      onCambio()
    } catch (e: any) { toast.error("No se pudo reintentar", e?.message) } finally { setOcupado(false) }
  }
  if (error) return <p className="text-sm text-red-600">No se pudo comprobar si hay operaciones sin asiento: {error}</p>
  if (!filas.length) return null
  return (
    <div data-panel="asientos-pendientes" className="rounded-2xl border border-amber-300 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/30 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-bold text-amber-900 dark:text-amber-200">{filas.length === 1 ? "1 operación sin asiento" : `${filas.length} operaciones sin asiento`}</h3>
        <button type="button" onClick={reintentar} disabled={ocupado} className="btn-secondary text-sm disabled:opacity-50">{ocupado ? "Reintentando…" : "Reintentar"}</button>
      </div>
      <p className="mt-1 text-xs text-amber-800 dark:text-amber-300">Corregí lo que indica el motivo y reintentá. Mientras tanto no figuran en el balance.</p>
      <div className="mt-3 max-h-72 overflow-y-auto"><table className="w-full text-left text-sm"><tbody>{filas.map((f) => {
        const tipo = f.doc_tipo.replace("anulacion_", "")
        return <tr key={f.doc_tipo + f.doc_id} className="border-t border-amber-200 dark:border-amber-900/60">
          <td className="p-2 whitespace-nowrap">{f.doc_tipo === tipo ? "" : "Anulación: "}{DOCUMENTO[tipo] || tipo.replace(/_/g, " ")}{f.numero && <span className="ml-1 font-mono">{f.numero}</span>}</td>
          <td className="p-2 whitespace-nowrap">{f.fecha ? formatDate(f.fecha) : ""}</td><td className="p-2">{f.motivo}</td></tr>
      })}</tbody></table></div>
    </div>
  )
}

const origen = (o: string): string => ORIGEN[o] || DOCUMENTO[o] || (o.startsWith("reemplazado_") ? `${origen(o.slice(12))} · reemplazado` : o.startsWith("anulacion_") ? `Anulación: ${origen(o.slice(10))}` : o.replace(/_/g, " "))

type Control = { clave: string; numero: string; fecha: string; concepto: string; diferencia?: number; monto?: number; repetido_en?: string[] }
type Controles = { comprobantes: number; descuadrados: Control[]; sin_cuenta: Control[]; duplicados: Control[]; sin_asiento: { doc_tipo: string; doc_id: string }[] }

/** Lo que hay que mirar antes de cerrar el mes. */
export function ControlesLibro({ desde, hasta, version }: { desde: string; hasta: string; version: number }) {
  const [datos, setDatos] = useState<Controles | null>(null)
  const [error, setError] = useState("")
  useEffect(() => {
    let vivo = true
    setDatos(null); setError("")
    api.integratedFinance.getLedgerChecks(desde, hasta).then((d) => vivo && setDatos(d)).catch((e) => vivo && setError(e?.message || "error"))
    return () => { vivo = false }
  }, [desde, hasta, version])
  if (error) return <p className="text-sm text-red-600">No se pudo revisar el libro: {error}</p>
  if (!datos) return <p className="text-sm text-slate-500">Revisando los asientos del período…</p>
  const sinAsiento = Object.entries(datos.sin_asiento.reduce<Record<string, number>>((a, d) => ({ ...a, [d.doc_tipo]: (a[d.doc_tipo] || 0) + 1 }), {}))
  const listas: [string, string, Control[]][] = [
    ["descuadrados", "Debe distinto del haber", datos.descuadrados], ["sin-cuenta", "Con una cuenta que no está en el plan", datos.sin_cuenta], ["duplicados", "Probables repetidos", datos.duplicados],
  ]
  const total = datos.sin_asiento.length + listas.reduce((a, l) => a + l[2].length, 0)
  return (
    <div data-panel="controles-libro" className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 shadow-sm p-4">
      <h3 className="text-sm font-bold text-slate-900 dark:text-white">Control del período <span className="font-normal text-slate-500">· {datos.comprobantes.toLocaleString("es-PY")} asientos revisados{!total && ", sin observaciones"}</span></h3>
      {listas.filter((l) => l[2].length).map(([id, titulo, filas]) => (
        <details key={id} data-control={id} className="mt-2 text-sm"><summary className="cursor-pointer font-semibold text-amber-800 dark:text-amber-300">{titulo}: {filas.length}</summary>
          <div className="mt-1 max-h-72 overflow-y-auto"><table className="w-full text-left"><tbody>{filas.map((f) => <tr key={f.clave} className="border-t border-slate-100 dark:border-slate-800">
            <td className="p-2 font-mono">{f.numero || "s/n"}</td><td className="p-2 whitespace-nowrap">{formatDate(f.fecha)}</td>
            <td className="p-2">{f.concepto && f.concepto !== "0" ? f.concepto : "Sin concepto"}{f.repetido_en && ` · igual a ${f.repetido_en.join(", ")}`}</td><td className="p-2 text-right font-mono">{formatPYG(f.diferencia ?? f.monto ?? 0)}</td></tr>)}</tbody></table></div></details>))}
      {sinAsiento.length > 0 && <p data-control="sin-asiento" className="mt-2 text-sm font-semibold text-amber-800 dark:text-amber-300">Documentos sin asiento: {sinAsiento.map(([t, n]) => `${DOCUMENTO[t] || t} ${n}`).join(", ")}</p>}
    </div>
  )
}

/** Asientos del período, uno por comprobante; al tocarlo se ven sus líneas. */
export function LibroDiario({ desde, hasta, version, onCambio }: { desde: string; hasta: string; version: number; onCambio: () => void }) {
  const toast = useToast()
  const [buscar, setBuscar] = useState("")
  const [pagina, setPagina] = useState(0)
  const [datos, setDatos] = useState<{ total: number; items: Comprobante[] } | null>(null)
  const [error, setError] = useState("")
  const [abierto, setAbierto] = useState("")
  const [bajando, setBajando] = useState(false)
  const [rango, setRango] = useState({ desde, hasta })
  useEffect(() => setRango({ desde, hasta }), [desde, hasta])
  const [lineas, setLineas] = useState<Linea[] | null>(null)

  useEffect(() => { setPagina(0) }, [desde, hasta, buscar])
  useEffect(() => {
    let vivo = true
    setDatos(null); setError(""); setAbierto("")
    const t = setTimeout(() => {
      api.integratedFinance.listJournal({ fecha_desde: desde, fecha_hasta: hasta, search: buscar.trim(), limit: POR_PAGINA, offset: pagina * POR_PAGINA })
        .then((d) => vivo && setDatos(d)).catch((e) => vivo && setError(e?.message || "No se pudo leer el libro diario"))
    }, 250)
    return () => { vivo = false; clearTimeout(t) }
  }, [desde, hasta, buscar, pagina, version])

  const ver = (clave: string) => {
    if (abierto === clave) return setAbierto("")
    setAbierto(clave); setLineas(null)
    api.integratedFinance.getJournalEntry(clave).then(setLineas).catch((e) => { setAbierto(""); toast.error("No se pudo abrir el asiento", e?.message) })
  }
  const reversar = async (c: Comprobante) => {
    const motivo = window.prompt(`Se crea un asiento inverso con fecha de hoy. ¿Por qué se reversa ${c.numero}?`)?.trim()
    if (!motivo) return
    try {
      const r = await api.integratedFinance.reverseAccountingEntry("00000000-0000-0000-0000-000000000010", c.numero, motivo)
      toast.success(`Reversado con el asiento ${r.asiento_numero_reversa}`); onCambio()
    } catch (e: any) { toast.error("No se pudo reversar", e?.message) }
  }

  const regenerar = async (c: Comprobante) => {
    const motivo = window.prompt(`Se rehace el asiento con los datos actuales del documento. Si cambia, el anterior queda con su reverso. ¿Por qué?`)?.trim()
    if (!motivo) return
    try {
      const r = await api.integratedFinance.regenerateEntry(c.clave, motivo)
      if (r.cambio) { toast.success("Asiento rehecho", `El anterior quedó anulado con ${r.reverso}`); onCambio() }
      else toast.info("El asiento ya estaba bien", "Coincide con el documento; no se cambió nada")
    } catch (e: any) { toast.error("No se pudo rehacer el asiento", e?.message) }
  }

  const exportar = async () => {
    setBajando(true)
    try { await api.integratedFinance.downloadJournal(rango.desde, rango.hasta) }
    catch (e: any) { toast.error("No se pudo exportar el diario", e?.message) }
    finally { setBajando(false) }
  }

  const paginas = Math.ceil((datos?.total || 0) / POR_PAGINA)
  return (
    <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 shadow-sm overflow-hidden">
      <div className="p-4 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-bold text-slate-900 dark:text-white">Libro diario {datos && <span className="font-normal text-slate-500">· {datos.total.toLocaleString("es-PY")} asientos</span>}</h3>
        <div className="flex flex-wrap items-center gap-2">
        <input type="date" name="diario-desde" aria-label="Exportar desde" className="input-field text-sm w-40" value={rango.desde} onChange={(e) => setRango({ ...rango, desde: e.target.value })} />
        <input type="date" name="diario-hasta" aria-label="Exportar hasta" className="input-field text-sm w-40" value={rango.hasta} onChange={(e) => setRango({ ...rango, hasta: e.target.value })} />
        <button type="button" name="exportar-diario" disabled={bajando || !rango.desde || !rango.hasta || rango.desde > rango.hasta} className="btn-secondary text-sm inline-flex items-center gap-2 disabled:opacity-50" onClick={exportar}>
          {bajando ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />} Exportar a Excel</button>
        <input name="buscar-asiento" className="input-field text-sm w-72" placeholder="Concepto, número o cuenta" value={buscar} onChange={(e) => setBuscar(e.target.value)} />
        </div>
      </div>
      {error && <p className="p-4 text-sm text-red-600">{error}</p>}
      {!datos && !error && <Loader2 className="m-6 h-5 w-5 animate-spin text-slate-400" />}
      {datos && <div className="overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr className="text-xs text-slate-500 border-b border-slate-100 dark:border-slate-800"><th className="p-3">Asiento</th><th className="p-3">Fecha</th><th className="p-3">Concepto</th><th className="p-3">Origen</th><th className="p-3 text-right">Debe</th><th className="p-3 text-right">Haber</th></tr></thead>
        <tbody>
          {datos.items.map((c) => (
            <Fragment key={c.clave}>
              <tr data-asiento={c.numero} onClick={() => ver(c.clave)} className="cursor-pointer border-t border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/50">
                <td className="p-3 font-mono font-semibold">{c.numero || "s/n"}</td><td className="p-3 whitespace-nowrap">{formatDate(c.fecha)}</td>
                <td className="p-3 max-w-md truncate" title={c.concepto}>{c.concepto}</td><td className="p-3 text-slate-500">{origen(c.origen)}{c.reversado && " · reversado"}</td>
                <td className="p-3 text-right font-mono">{formatPYG(c.total_debe)}</td>
                <td className={`p-3 text-right font-mono ${c.total_debe !== c.total_haber ? "text-red-600 font-bold" : ""}`}>{formatPYG(c.total_haber)}</td>
              </tr>
              {abierto === c.clave && <tr><td colSpan={6} className="bg-slate-50 dark:bg-slate-800/40 p-3">
                {!lineas ? <Loader2 className="h-4 w-4 animate-spin text-slate-400" /> : <table className="w-full text-sm"><tbody>{lineas.map((l, i) => (
                  <tr key={i}><td className="p-1.5 font-mono w-20">{l.cuenta}</td><td className="p-1.5">{l.nombre}</td><td className="p-1.5 text-slate-500">{l.concepto}</td>
                    <td className="p-1.5 text-right font-mono w-36">{l.debe ? formatPYG(l.debe) : ""}</td><td className="p-1.5 text-right font-mono w-36">{l.haber ? formatPYG(l.haber) : ""}</td></tr>))}</tbody></table>}
                {c.clave.includes(":") && DOCUMENTO[c.origen] && <button type="button" name="regenerar-asiento" onClick={() => regenerar(c)} className="btn-outline mt-2 py-1.5 px-3 text-xs">Rehacer desde el documento</button>}
                {c.se_puede_reversar && <button type="button" onClick={() => reversar(c)} className="btn-outline mt-2 py-1.5 px-3 text-xs">Reversar este asiento</button>}
              </td></tr>}
            </Fragment>))}
          {!datos.items.length && <tr><td colSpan={6} className="p-8 text-center text-slate-500">{buscar ? "Ningún asiento coincide con la búsqueda." : "No hay asientos en este período."}</td></tr>}
        </tbody></table></div>}
      {paginas > 1 && <div className="flex items-center justify-end gap-3 p-3 text-sm border-t border-slate-100 dark:border-slate-800">
        <button type="button" className="btn-outline py-1 px-3 text-xs disabled:opacity-40" disabled={!pagina} onClick={() => setPagina(pagina - 1)}>Anterior</button>
        Página {pagina + 1} de {paginas}
        <button type="button" className="btn-outline py-1 px-3 text-xs disabled:opacity-40" disabled={pagina + 1 >= paginas} onClick={() => setPagina(pagina + 1)}>Siguiente</button></div>}
    </div>
  )
}

const VACIA = { cuenta: "", concepto: "", debe: "", haber: "" }

/** Asiento cargado a mano: no se puede grabar si el debe no es igual al haber. */
export function AsientoManualModal({ cuentas, onClose, onDone }: { cuentas: Cuenta[]; onClose: () => void; onDone: () => void }) {
  const toast = useToast()
  const [fecha, setFecha] = useState(hoy())
  const [concepto, setConcepto] = useState("")
  const [filas, setFilas] = useState([{ ...VACIA }, { ...VACIA }])
  const [ocupado, setOcupado] = useState(false)
  const [error, setError] = useState("")
  const porCodigo = useMemo(() => new Map(cuentas.filter((c) => c.acepta_asientos !== false).map((c) => [c.codigo, c])), [cuentas])
  const cuenta = (t: string) => porCodigo.get(t.trim().split(" ")[0])
  const poner = (i: number, k: keyof typeof VACIA, v: string) => setFilas(filas.map((f, j) => {
    if (j !== i) return f
    if (k !== "debe" && k !== "haber") return { ...f, [k]: v }
    const n = entero(v)
    return { ...f, debe: "", haber: "", [k]: n ? n.toLocaleString("es-PY") : "" }   // una línea va de un solo lado
  }))
  const usadas = filas.filter((f) => f.cuenta.trim() || f.debe || f.haber)
  const debe = usadas.reduce((a, f) => a + entero(f.debe), 0), haber = usadas.reduce((a, f) => a + entero(f.haber), 0)
  const completas = usadas.length >= 2 && usadas.every((f) => cuenta(f.cuenta) && (entero(f.debe) || entero(f.haber)))
  const guardar = async () => {
    setOcupado(true); setError("")
    try {
      const r = await api.integratedFinance.createManualEntry("00000000-0000-0000-0000-000000000010", {
        fecha, concepto: concepto.trim(),
        lines: usadas.map((f) => ({ account_id: cuenta(f.cuenta)!.id, tipo: entero(f.debe) ? "debe" as const : "haber" as const, monto: entero(f.debe) || entero(f.haber), concepto: f.concepto.trim() || undefined })),
      })
      toast.success(`Asiento ${r.asiento_numero} grabado`); onDone(); onClose()
    } catch (e: any) { setError(e?.message || "No se pudo grabar el asiento") } finally { setOcupado(false) }
  }
  return (
    <Modal open onClose={onClose} size="xl" closeOnOverlay={false} title="Asiento a mano" subtitle="Entra al mismo libro que leen el balance y los resultados"
      footer={<div className="flex flex-wrap items-center justify-between gap-3">
        <span data-dato="cuadre" className={`text-sm font-semibold ${debe !== haber ? "text-red-600" : "text-slate-600 dark:text-slate-300"}`}>Debe {formatPYG(debe)} · Haber {formatPYG(haber)}{debe !== haber && ` · faltan ${formatPYG(Math.abs(debe - haber))} en el ${debe < haber ? "debe" : "haber"}`}</span>
        <button type="button" onClick={guardar} disabled={ocupado || !completas || debe !== haber || !concepto.trim() || !fecha} className="btn-primary py-2 px-4 text-sm disabled:opacity-50">{ocupado ? "Grabando…" : "Grabar asiento"}</button>
      </div>}>
      <div className="space-y-4">
        {error && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-200">{error}</p>}
        <div className="flex gap-3">
          <label className="text-xs font-semibold">Fecha<input type="date" name="fecha-asiento" className="input-field mt-1 block" value={fecha} onChange={(e) => setFecha(e.target.value)} /></label>
          <label className="flex-1 text-xs font-semibold">Concepto<input name="concepto-asiento" maxLength={300} className="input-field mt-1 block w-full" value={concepto} onChange={(e) => setConcepto(e.target.value)} /></label>
        </div>
        <datalist id="plan-cuentas">{[...porCodigo.values()].map((c) => <option key={c.id} value={`${c.codigo} ${c.nombre}`} />)}</datalist>
        <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,2fr)_8rem_8rem_2rem] gap-2 text-sm">
          <span className="text-xs font-semibold">Cuenta</span><span className="text-xs font-semibold">Detalle (opcional)</span><span className="text-xs font-semibold text-right">Debe</span><span className="text-xs font-semibold text-right">Haber</span><span />
          {filas.map((f, i) => (
            <Fragment key={i}>
              <div><input name={`cuenta-${i}`} list="plan-cuentas" className="input-field w-full" placeholder="Código o nombre" value={f.cuenta} onChange={(e) => poner(i, "cuenta", e.target.value)} />
                {f.cuenta.trim() && !cuenta(f.cuenta) && <span className="text-xs text-red-600">Elegí una cuenta de la lista</span>}</div>
              <input name={`detalle-${i}`} className="input-field w-full self-start" value={f.concepto} onChange={(e) => poner(i, "concepto", e.target.value)} />
              <input name={`debe-${i}`} inputMode="numeric" className="input-field w-full self-start text-right font-mono" value={f.debe} onChange={(e) => poner(i, "debe", e.target.value)} />
              <input name={`haber-${i}`} inputMode="numeric" className="input-field w-full self-start text-right font-mono" value={f.haber} onChange={(e) => poner(i, "haber", e.target.value)} />
              <button type="button" aria-label="Quitar línea" disabled={filas.length <= 2} onClick={() => setFilas(filas.filter((_, j) => j !== i))} className="self-start p-2 text-slate-400 disabled:opacity-30"><Trash2 className="h-4 w-4" /></button>
            </Fragment>))}
        </div>
        <button type="button" onClick={() => setFilas([...filas, { ...VACIA }])} className="btn-outline py-1.5 px-3 text-xs inline-flex items-center gap-1"><Plus className="h-4 w-4" /> Agregar línea</button>
      </div>
    </Modal>
  )
}
