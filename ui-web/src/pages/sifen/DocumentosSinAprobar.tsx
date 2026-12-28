import { useCallback, useEffect, useState } from "react"
import { Loader2 } from "lucide-react"
import { api, type DocumentoSinAprobar } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatDate, formatPYG } from "../../utils/format"

const ESTADOS: Record<string, [string, string]> = {
  rechazado: ["Rechazada", "text-red-600"],
  error_datos: ["Datos incorrectos", "text-red-600"],
  pendiente: ["SIFEN no respondió, se reintenta sola", "text-amber-600"],
  error_envio: ["Sin enviar, se reintenta sola", "text-amber-600"],
}

/** Facturas y notas electrónicas que SIFEN no aprobó, con el motivo y el reenvío. */
export default function DocumentosSinAprobar() {
  const toast = useToast()
  const [dias, setDias] = useState(30)
  const [docs, setDocs] = useState<DocumentoSinAprobar[] | null>(null)
  const [error, setError] = useState("")
  const [enviando, setEnviando] = useState("")

  const cargar = useCallback(async () => {
    setError("")
    try { setDocs(await api.intelifact.conProblemas(dias)) }
    catch (e: any) { setError(e?.message || "No se pudo leer la lista") }
  }, [dias])
  useEffect(() => { cargar() }, [cargar])

  const reenviar = async (d: DocumentoSinAprobar) => {
    setEnviando(d.id)
    try {
      const r = await api.intelifact.emitir(d)
      if (r.sifen_estado === "aprobado") toast.success("SIFEN la aprobó")
      else toast.error("Sigue sin aprobarse", r.error || undefined)
      await cargar()
    } catch (e: any) { toast.error("No se pudo reenviar", e?.message) }
    finally { setEnviando("") }
  }

  return (
    <div className="card p-5 space-y-3" data-sin-aprobar={docs?.length}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-bold text-gray-900 dark:text-white">Documentos electrónicos sin aprobar</h2>
        <select name="dias" aria-label="Período" className="input-field w-auto text-sm" value={dias} onChange={(e) => setDias(Number(e.target.value))}>
          <option value={7}>Últimos 7 días</option><option value={30}>Últimos 30 días</option><option value={90}>Últimos 90 días</option>
        </select>
      </div>
      {error ? <p className="text-sm text-red-600">{error}</p> : !docs ? <Loader2 className="h-5 w-5 animate-spin text-gray-400" />
        : !docs.length ? <p className="text-sm text-gray-500">No hay facturas ni notas de crédito sin aprobar.</p> : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead><tr className="text-xs text-gray-500"><th className="p-2">Documento</th><th className="p-2">Fecha</th><th className="p-2">Cliente</th><th className="p-2 text-right">Total</th><th className="p-2">Estado y motivo</th><th /></tr></thead>
            <tbody>{docs.map((d) => {
              const [nombre, color] = ESTADOS[d.sifen_estado] ?? [d.sifen_estado, ""]
              return (
                <tr key={d.id} className="border-t border-gray-100 align-top dark:border-gray-800">
                  <td className="p-2"><span className="font-mono">{d.factura_numero || d.numero}</span>{d.documento !== "factura" && <div className="text-xs text-gray-500">Nota de crédito</div>}</td>
                  <td className="whitespace-nowrap p-2">{formatDate(d.fecha)}</td>
                  <td className="p-2">{d.cliente || "Sin nombre"}</td>
                  <td className="whitespace-nowrap p-2 text-right font-mono">{formatPYG(Number(d.total))}</td>
                  <td className="p-2"><b className={color}>{nombre}</b>{d.error && <div className="max-w-md break-words text-gray-600 dark:text-gray-300">{d.error}</div>}</td>
                  <td className="p-2 text-right"><button type="button" className="btn-ghost text-sm" disabled={!!enviando} onClick={() => reenviar(d)}>{enviando === d.id ? "Enviando…" : "Reenviar"}</button></td>
                </tr>)
            })}</tbody>
          </table>
        </div>)}
    </div>
  )
}
