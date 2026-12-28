import { Fragment, useEffect, useState } from "react"
import { Download, Loader2 } from "lucide-react"
import { api } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatDate, formatPYG } from "../../utils/format"

type Mov = { id: string; fecha: string; grupo_comprobante: number | null; numero_documento: string | null; concepto: string | null; debe: number; haber: number; saldo: number }
type Libro = { account_code: string; nombre?: string; saldo_anterior: number; saldo_final: number; movimientos: Mov[] }
type Fila = { cuenta: string; descripcion: string; saldo_contable: number; saldo_auxiliar: number; diferencia: number }
type Conciliacion = { fechas: string[]; sin_foto: boolean; items: Fila[]; proveedores: Fila[] }

const hoy = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
const TARJETA = "rounded-2xl border border-slate-200/80 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
const VISIBLES = 500

/** Movimientos de una cuenta con saldo, y las cuentas de control contra los documentos pendientes (09-18, 09-20). */
export function Mayor({ cuentas }: { cuentas: { codigo: string; nombre: string }[] }) {
  const toast = useToast()
  const [conc, setConc] = useState<Conciliacion | null>(null)
  const [corte, setCorte] = useState(hoy())
  const [errorConc, setErrorConc] = useState("")
  const [texto, setTexto] = useState("")
  const [cuenta, setCuenta] = useState("")
  const [desde, setDesde] = useState(hoy().slice(0, 8) + "01")
  const [hasta, setHasta] = useState(hoy())
  const [libro, setLibro] = useState<Libro | null>(null)
  const [error, setError] = useState("")
  const [cargando, setCargando] = useState(false)

  useEffect(() => {
    let vivo = true
    api.integratedFinance.getControlReconciliation(corte).then((r) => { if (vivo) { setConc(r); setErrorConc("") } }).catch((e) => vivo && setErrorConc(e?.message || "No se pudo leer"))
    return () => { vivo = false }
  }, [corte])

  useEffect(() => {
    if (!cuenta || !desde || !hasta || desde > hasta) { setLibro(null); return }
    let vivo = true
    setCargando(true)
    api.integratedFinance.getAccountLedger(cuenta, desde, hasta).then((r) => { if (vivo) { setLibro(r); setError("") } })
      .catch((e) => { if (vivo) { setLibro(null); setError(e?.message || "No se pudo leer") } }).finally(() => vivo && setCargando(false))
    return () => { vivo = false }
  }, [cuenta, desde, hasta])

  const escribir = (v: string) => { setTexto(v); const c = v.trim().split(" ")[0]; setCuenta(cuentas.some((x) => x.codigo === c) ? c : "") }
  const abrir = (c: string) => escribir(`${c} ${cuentas.find((x) => x.codigo === c)?.nombre || ""}`.trim())

  return (
    <div className="space-y-6">
      <section data-panel="conciliacion" className={TARJETA}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-sm font-bold">Contabilidad contra documentos pendientes</h3>
          <label className="text-xs font-semibold">Al cierre de{" "}
            <select name="corte" className="input-field ml-1 w-auto" value={corte} onChange={(e) => setCorte(e.target.value)}>
              <option value={hoy()}>ahora</option>
              {conc?.fechas.map((f) => <option key={f} value={f}>{formatDate(f)}</option>)}
            </select></label>
        </div>
        {errorConc ? <p className="mt-3 text-sm text-red-600">{errorConc}</p> : (
          <div className="mt-3 overflow-x-auto"><table className="w-full text-left text-sm">
            <thead><tr className="text-xs text-slate-500"><th className="p-2">Cuenta</th><th className="p-2 text-right">Contabilidad</th><th className="p-2 text-right">Documentos</th><th className="p-2 text-right">Diferencia</th></tr></thead>
            <tbody>{[...(conc?.items ?? []), ...(conc?.proveedores ?? [])].map((f, i) => (<Fragment key={f.cuenta}>
              {i === conc?.items.length && <tr className="border-t border-slate-200 dark:border-slate-700"><td colSpan={4} className="p-2 pt-4 text-xs font-bold">Lo que se debe a proveedores: {formatPYG(conc.proveedores.reduce((t, x) => t + x.saldo_auxiliar, 0))}</td></tr>}
              <tr key={f.cuenta} data-cuenta={f.cuenta} className="border-t border-slate-100 dark:border-slate-800">
                <td className="p-2"><button type="button" onClick={() => abrir(f.cuenta)} className="text-left hover:underline"><span className="font-mono">{f.cuenta}</span> {f.descripcion}</button></td>
                <td className="p-2 text-right font-mono">{formatPYG(f.saldo_contable)}</td><td className="p-2 text-right font-mono">{formatPYG(f.saldo_auxiliar)}</td>
                <td className={`p-2 text-right font-mono ${f.diferencia ? "font-bold text-amber-700 dark:text-amber-300" : ""}`}>{formatPYG(f.diferencia)}</td>
              </tr></Fragment>))}</tbody></table></div>)}
        <p className="mt-2 text-xs text-slate-500">Se guarda cada noche. Las cajas de Columbia sin cerrar ya tienen sus documentos pero todavía no su asiento, y aparecen como diferencia.</p>
      </section>

      <section data-panel="mayor" className={TARJETA}>
        <div className="flex flex-wrap items-end gap-3">
          <label className="min-w-64 flex-1 text-xs font-semibold">Cuenta<input name="cuenta-mayor" list="cuentas-mayor" className="input-field mt-1 block w-full" placeholder="Código o nombre" value={texto} onChange={(e) => escribir(e.target.value)} /></label>
          <datalist id="cuentas-mayor">{cuentas.map((c) => <option key={c.codigo} value={`${c.codigo} ${c.nombre}`} />)}</datalist>
          <label className="text-xs font-semibold">Desde<input type="date" name="mayor-desde" className="input-field mt-1 block" value={desde} onChange={(e) => setDesde(e.target.value)} /></label>
          <label className="text-xs font-semibold">Hasta<input type="date" name="mayor-hasta" className="input-field mt-1 block" value={hasta} onChange={(e) => setHasta(e.target.value)} /></label>
          <button type="button" disabled={!libro} onClick={() => api.integratedFinance.exportAccountLedger(cuenta, desde, hasta).catch((e: any) => toast.error("No se pudo exportar", e?.message))} className="btn-secondary inline-flex items-center gap-2 text-sm disabled:opacity-50"><Download className="h-4 w-4" /> Excel</button>
        </div>
        {error && <p className="mt-3 text-sm text-red-600">{error}</p>}
        {!cuenta && <p className="mt-4 text-sm text-slate-500">Elegí una cuenta para ver sus movimientos.</p>}
        {cargando && <Loader2 className="mt-4 h-5 w-5 animate-spin text-slate-400" />}
        {libro && !cargando && (
          <div className="mt-4 max-h-[36rem] overflow-auto"><table className="w-full text-left text-sm">
            <thead className="sticky top-0 bg-white text-xs text-slate-500 dark:bg-slate-900"><tr><th className="p-2">Fecha</th><th className="p-2">Asiento</th><th className="p-2">Documento</th><th className="p-2">Concepto</th><th className="p-2 text-right">Debe</th><th className="p-2 text-right">Haber</th><th className="p-2 text-right">Saldo</th></tr></thead>
            <tbody>
              <tr className="font-semibold"><td colSpan={6} className="p-2">Saldo anterior</td><td data-dato="anterior" className="p-2 text-right font-mono">{formatPYG(libro.saldo_anterior)}</td></tr>
              {libro.movimientos.slice(0, VISIBLES).map((m) => (
                <tr key={m.id} className="border-t border-slate-100 dark:border-slate-800"><td className="p-2 whitespace-nowrap">{formatDate(m.fecha)}</td><td className="p-2 font-mono">{m.grupo_comprobante ?? ""}</td><td className="p-2 font-mono">{m.numero_documento}</td><td className="p-2">{m.concepto}</td>
                  <td className="p-2 text-right font-mono">{m.debe ? formatPYG(m.debe) : ""}</td><td className="p-2 text-right font-mono">{m.haber ? formatPYG(m.haber) : ""}</td><td className="p-2 text-right font-mono">{formatPYG(m.saldo)}</td></tr>))}
              {libro.movimientos.length > VISIBLES && <tr><td colSpan={7} className="p-2 text-xs text-slate-500">Se muestran {VISIBLES} de {libro.movimientos.length.toLocaleString("es-PY")} movimientos. El Excel los trae todos.</td></tr>}
              <tr className="border-t-2 border-slate-300 font-bold dark:border-slate-600"><td colSpan={6} className="p-2">Saldo final · {libro.movimientos.length.toLocaleString("es-PY")} movimientos</td><td data-dato="final" className="p-2 text-right font-mono">{formatPYG(libro.saldo_final)}</td></tr>
            </tbody></table></div>)}
      </section>
    </div>
  )
}
