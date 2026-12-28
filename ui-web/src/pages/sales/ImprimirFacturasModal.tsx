import { useEffect, useRef, useState } from "react"
import { AlertTriangle, Loader2, Printer } from "lucide-react"
import { api, type FacturasParaImprimir } from "../../api"
import { Modal } from "../../components/Modal"
import { useToast } from "../../context/ToastContext"
import { useConfirm } from "../../components/ConfirmDialog"
import { formatDateTime, formatPYG } from "../../utils/format"
import HojasFactura, { COPIAS } from "./HojasFactura"
import { imprimirHojas } from "./imprimirHojas"

const nro = (n: number) => String(n).padStart(7, "0")

/** Todas las facturas de una carga o de una caja, en orden de reparto, con original y copias (03-11). */
export default function ImprimirFacturasModal({ de, titulo, onClose }: { de: { trip_id?: string; session_id?: string }; titulo: string; onClose: () => void }) {
  const toast = useToast(), confirmar = useConfirm(), hojas = useRef<HTMLDivElement>(null)
  const [d, setD] = useState<FacturasParaImprimir | null>(null)
  const [elegidas, setElegidas] = useState<Set<string>>(new Set())
  const [copias, setCopias] = useState(() => Math.min(3, Math.max(1, Number(localStorage.getItem("factura_copias")) || 2)))
  const [fase, setFase] = useState<"elegir" | "imprimiendo" | "revisar">("elegir")

  const cargar = async (): Promise<void> => {
    const r = await api.distribuidora.viajes.facturasParaImprimir(de)
    setD(r)
    setElegidas(new Set(r.facturas.filter((f) => !f.impresiones).map((f) => f.id)))
  }
  useEffect(() => { cargar().catch((e) => { toast.error("No se pudieron leer las facturas", e?.message); onClose() }) }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const lista = d?.facturas.filter((f) => elegidas.has(f.id)) || []
  const repetidas = lista.filter((f) => f.impresiones).length

  // Las hojas se dibujan recién al imprimir: una carga son decenas de páginas
  useEffect(() => {
    if (fase !== "imprimiendo") return
    const t = setTimeout(async () => {
      try { await imprimirHojas(hojas.current!, titulo); setFase("revisar") }
      catch (e: any) { toast.error("No se pudo imprimir", e?.message); setFase("elegir") }
    }, 500)
    return () => clearTimeout(t)
  }, [fase]) // eslint-disable-line react-hooks/exhaustive-deps

  const imprimir = async () => {
    if (repetidas && !(await confirmar({
      title: "Hay facturas ya impresas", message: `${repetidas} de las ${lista.length} elegidas ya se imprimieron. ¿Imprimirlas de nuevo?`, confirmText: "Imprimir de nuevo", variant: "warning",
    }))) return
    localStorage.setItem("factura_copias", String(copias))
    setFase("imprimiendo")
  }
  const salieron = async () => {
    try {
      await api.distribuidora.viajes.registrarImpresion(lista.map((f) => f.id), copias)
      toast.success(`${lista.length} facturas marcadas como impresas`)
      await cargar(); setFase("elegir")
    } catch (e: any) { toast.error("No se pudo registrar la impresión", e?.message) }
  }

  const marcar = (id: string) => setElegidas((s) => { const n = new Set(s); if (!n.delete(id)) n.add(id); return n })
  const BOTON = "inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
  return (
    <Modal open onClose={onClose} closeOnOverlay={false} size="xl" title="Imprimir facturas" subtitle={titulo}
      footer={fase === "revisar" ? (
        <div className="flex flex-wrap items-center justify-end gap-2">
          <span className="mr-auto text-sm font-semibold">¿Salieron bien las {lista.length} facturas?</span>
          <button type="button" className={`${BOTON} border border-slate-300 dark:border-slate-700`} onClick={() => setFase("elegir")}>No, volver</button>
          <button type="button" className={`${BOTON} bg-blue-600 text-white hover:bg-blue-700`} onClick={salieron}>Sí, marcar como impresas</button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-end gap-3">
          <label className="mr-auto flex items-center gap-2 text-sm">Hojas por factura
            <select name="copias" value={copias} onChange={(e) => setCopias(Number(e.target.value))} className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900">
              <option value={1}>Original</option><option value={2}>Original y duplicado</option><option value={3}>Original, duplicado y triplicado</option>
            </select>
          </label>
          <button type="button" className={`${BOTON} bg-blue-600 text-white hover:bg-blue-700`} disabled={!lista.length || fase === "imprimiendo"} onClick={imprimir}>
            {fase === "imprimiendo" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Printer className="h-4 w-4" />} Imprimir {lista.length} {lista.length === 1 ? "factura" : "facturas"}
          </button>
        </div>
      )}>
      {!d ? <div className="flex h-40 items-center justify-center"><Loader2 className="h-6 w-6 animate-spin text-slate-400" /></div> : (
        <div className="space-y-3">
          {d.saltos.map((s) => (
            <div key={`${s.punto}-${s.desde}`} data-salto className="flex gap-2 rounded-lg border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>Salto en la numeración {s.punto}: {s.cantidad === 1 ? `falta el ${nro(s.desde)}` : `faltan ${s.cantidad}, del ${nro(s.desde)} al ${nro(s.hasta)}`}.
                {s.usados === s.cantidad ? " Existen en otra carga o caja." : s.usados != null && ` ${s.cantidad - s.usados} no ${s.cantidad - s.usados === 1 ? "existe" : "existen"} en el sistema: revisalo antes de repartir.`}</span>
            </div>
          ))}
          {d.anuladas > 0 && <p className="text-sm text-slate-500">{d.anuladas === 1 ? "Hay 1 factura anulada, no se imprime." : `Hay ${d.anuladas} facturas anuladas, no se imprimen.`}</p>}
          {!d.facturas.length ? <p className="py-8 text-center text-sm text-slate-500">No hay facturas para imprimir.</p> : (
            <table className="w-full text-sm">
              <thead className="text-xs text-slate-500"><tr>
                <th className="w-8 py-2"><input type="checkbox" aria-label="Elegir todas" checked={lista.length === d.facturas.length} onChange={(e) => setElegidas(new Set(e.target.checked ? d.facturas.map((f) => f.id) : []))} /></th>
                <th className="py-2 text-left">Orden</th><th className="py-2 text-left">Factura</th><th className="py-2 text-left">Cliente</th><th className="py-2 text-right">Total</th><th className="py-2 pl-3 text-left">Impresa</th>
              </tr></thead>
              <tbody>{d.facturas.map((f, i) => (
                <tr key={f.id} data-factura={f.numero} className="border-t border-slate-100 dark:border-slate-800">
                  <td className="py-1.5 text-center"><input type="checkbox" aria-label={`Elegir ${f.numero}`} checked={elegidas.has(f.id)} onChange={() => marcar(f.id)} /></td>
                  <td className="py-1.5">{f.orden ?? i + 1}</td>
                  <td className="whitespace-nowrap py-1.5 font-mono text-xs">{f.numero}</td>
                  <td className="py-1.5">{f.razon_social || "Consumidor final"}</td>
                  <td className="whitespace-nowrap py-1.5 text-right font-mono">{formatPYG(f.total)}</td>
                  <td className="whitespace-nowrap py-1.5 pl-3 text-xs text-slate-500">{f.impresiones ? `${formatDateTime(f.ultima_impresion!)}${f.impresiones > 1 ? ` (${f.impresiones} veces)` : ""}` : "No"}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </div>
      )}
      {fase === "imprimiendo" && (
        <div ref={hojas} aria-hidden style={{ position: "fixed", left: "-10000px", top: 0 }}>
          {lista.flatMap((f) => COPIAS.slice(0, copias).map((copia) => <HojasFactura key={`${f.id}-${copia}`} sale={f} items={f.items} customer={f.customer_id ? (f as any) : null} copia={copia} />))}
        </div>
      )}
    </Modal>
  )
}
