import { useEffect, useState } from "react"
import { Loader2 } from "lucide-react"
import { creditoControlesApi, type FichaCredito } from "../../api/distribuidoraA"
import { formatDate, formatPYG } from "../../utils/format"
import { useToast } from "../../context/ToastContext"

const TIPOS: [keyof FichaCredito["totales"], string][] = [["factura", "Facturas"], ["cheque", "Cheques a plazo"], ["devuelto", "Cheques devueltos"], ["pagare", "Pagarés"]]
const dias = (n: number | null) => n == null ? "Sin dato" : n > 0 ? `${n} ${n === 1 ? "día" : "días"}` : "Al día"
const TH = "py-1 pr-3 font-semibold", TD = "py-1 pr-3", NUM = "py-1 text-right font-mono whitespace-nowrap"

function Bloque({ titulo, vacio, children }: { titulo: string; vacio?: string; children: React.ReactNode }) {
  return <section><h4 className="mb-1 text-sm font-bold text-gray-900 dark:text-white">{titulo}</h4>
    {vacio ? <p className="text-sm text-gray-500">{vacio}</p> : <div className="max-h-56 overflow-auto"><table className="w-full text-left text-sm">{children}</table></div>}</section>
}

/** Lo que debe, lo que pagó y lo que compra el cliente, para decidir un crédito o un cheque. */
export function FichaCreditoCliente({ customerId, pedido = 0, yaContado = false }: { customerId: string; pedido?: number; yaContado?: boolean }) {
  const [f, setF] = useState<FichaCredito | null>(null)
  const [error, setError] = useState("")
  const toast = useToast()
  useEffect(() => {
    let vivo = true
    setF(null); setError("")
    creditoControlesApi.ficha(customerId).then((d) => vivo && setF(d)).catch((e) => vivo && setError(e?.message || "No se pudo leer la ficha del cliente"))
    return () => { vivo = false }
  }, [customerId])

  if (error) return <p className="text-sm text-red-600">{error}</p>
  if (!f) return <Loader2 className="h-5 w-5 animate-spin text-gray-400" />
  const habilitar = async () => {
    try {
      const r = await creditoControlesApi.habilitarPreventa(customerId, !f.preventa_habilitada)
      setF((x) => x && { ...x, preventa_habilitada: r.habilitada })
      toast.success(r.habilitada ? "El vendedor ya puede venderle a crédito" : "El vendedor ya no puede venderle a crédito")
    } catch (e: any) { toast.error("No se pudo cambiar", e?.message) }
  }
  const pasa = f.deuda + f.pedidos_abiertos + (yaContado ? 0 : pedido) - f.limite  // el pedido retenido ya está entre los abiertos
  return (
    <div data-ficha={f.codigo || f.customer_id} className="space-y-4 rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 p-4">
      <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1 text-sm">
        <span>Debe <b className="font-mono text-base">{formatPYG(f.deuda)}</b></span>
        {f.pedidos_abiertos > 0 && <span>Pedidos sin facturar <b className="font-mono">{formatPYG(f.pedidos_abiertos)}</b></span>}
        <span>Límite <b className="font-mono">{formatPYG(f.limite)}</b></span>
        {f.tipo_credito !== "L" && <span>Disponible <b className={`font-mono ${f.disponible < 0 ? "text-red-600" : ""}`}>{formatPYG(f.disponible)}</b></span>}
        <span>Plazo <b>{f.dias_plazo ? `${f.dias_plazo} días` : "sin cargar"}</b></span>
        <span>Mayor atraso <b className={f.atraso_maximo > 0 ? "text-red-600" : ""}>{dias(f.atraso_maximo)}</b></span>
        {pasa > 0 && f.tipo_credito !== "L" && <span className="font-semibold text-red-600">{pedido ? "Con este pedido se" : "Se"} pasa del límite por {formatPYG(pasa)}</span>}
      </div>
      {f.preventa_habilitada != null && (
        <p className="text-sm text-gray-600 dark:text-gray-300">
          {f.preventa_habilitada ? "El vendedor puede venderle a crédito." : "El vendedor no puede venderle a crédito: no está habilitado."}{" "}
          <button type="button" className="font-semibold text-blue-600 hover:underline" onClick={habilitar}>{f.preventa_habilitada ? "Quitar" : "Habilitar"}</button>
        </p>
      )}
      <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-gray-600 dark:text-gray-300">
        {TIPOS.map(([k, n]) => <span key={k}>{n}: <span className="font-mono">{formatPYG(f.totales[k])}</span></span>)}
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Bloque titulo="Documentos sin pagar" vacio={f.documentos.length ? undefined : "No debe nada."}>
          <thead><tr className="text-xs text-gray-500"><th className={TH}>Documento</th><th className={TH}>Vence</th><th className={TH}>Atraso</th><th className="text-right">Saldo</th></tr></thead>
          <tbody>{f.documentos.map((d, i) => <tr key={i} className="border-t border-gray-100 dark:border-gray-800"><td className={TD}>{d.nombre} {d.numero}</td><td className={TD}>{formatDate(d.vence)}</td><td className={`${TD} ${d.atraso ? "text-red-600" : ""}`}>{dias(d.atraso)}</td><td className={NUM}>{formatPYG(d.saldo)}</td></tr>)}</tbody>
        </Bloque>
        <Bloque titulo="Últimas facturas pagadas" vacio={f.cobrados.length ? undefined : "Nunca pagó una factura firmada."}>
          <thead><tr className="text-xs text-gray-500"><th className={TH}>Factura</th><th className={TH}>Vencía</th><th className={TH}>Pagó</th><th className={TH}>Atraso</th><th className="text-right">Monto</th></tr></thead>
          <tbody>{f.cobrados.map((d, i) => <tr key={i} className="border-t border-gray-100 dark:border-gray-800"><td className={TD}>{d.numero}</td><td className={TD}>{formatDate(d.vence)}</td><td className={TD}>{formatDate(d.pagado)}</td><td className={`${TD} ${d.atraso ? "text-red-600" : ""}`}>{dias(d.atraso)}</td><td className={NUM}>{formatPYG(d.monto)}</td></tr>)}</tbody>
        </Bloque>
        <Bloque titulo="Compras por trimestre" vacio={f.trimestres.length ? undefined : "No compró este año ni el anterior."}>
          <thead><tr className="text-xs text-gray-500"><th className={TH}>Trimestre</th><th className={TH}>Facturas</th><th className="text-right">Compró</th><th className="text-right">Devolvió</th><th className="text-right">Promedio por mes</th></tr></thead>
          <tbody>{f.trimestres.map((t) => <tr key={`${t.anho}-${t.trimestre}`} className="border-t border-gray-100 dark:border-gray-800"><td className={TD}>{t.trimestre}.º de {t.anho}</td><td className={TD}>{t.facturas}</td><td className={NUM}>{formatPYG(t.total)}</td><td className={NUM}>{formatPYG(t.devuelto)}</td><td className={NUM}>{formatPYG(t.promedio_mes)}</td></tr>)}</tbody>
        </Bloque>
        <Bloque titulo="Lo que más compró en 90 días" vacio={f.productos.length ? undefined : "Sin compras en 90 días."}>
          <thead><tr className="text-xs text-gray-500"><th className={TH}>Producto</th><th className={`${TH} text-right`}>Cantidad</th><th className="text-right">Total</th></tr></thead>
          <tbody>{f.productos.map((x) => <tr key={x.sku} className="border-t border-gray-100 dark:border-gray-800"><td className={TD}>{x.nombre}</td><td className={`${TD} text-right font-mono`}>{x.cantidad.toLocaleString("es-PY")}</td><td className={NUM}>{formatPYG(x.total)}</td></tr>)}</tbody>
        </Bloque>
      </div>
    </div>
  )
}
