import { useState } from "react"
import { comisionesApi, hoyPy } from "../../api/distribuidoraB"
import { useToast } from "../../context/ToastContext"
import { useConfirm } from "../../components/ConfirmDialog"
import { formatDate, formatPYG } from "../../utils/format"

const mesAnterior = () => {
  const [y, m] = hoyPy().split("-").map(Number)
  return m === 1 ? `${y - 1}-12` : `${y}-${String(m - 1).padStart(2, "0")}`
}

export default function LiquidacionMensual() {
  const toast = useToast()
  const confirm = useConfirm()
  const [periodo, setPeriodo] = useState(mesAnterior())
  const [diasMora, setDiasMora] = useState(60)
  const [res, setRes] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [aprobadas, setAprobadas] = useState<string[]>([])

  const correr = async (fn: () => Promise<any>) => {
    setBusy(true)
    setRes(null)
    try { setRes(await fn()) } catch (e: any) { toast.error("No se pudo calcular", e?.message) } finally { setBusy(false) }
  }
  const simular = (guardar: boolean) => correr(() => comisionesApi.simular(periodo, diasMora, "simulacion_reglas_agosto", guardar))

  const aprobar = async (r: any) => {
    const ok = await confirm({
      title: "Aprobar liquidación (solo el dueño)",
      message: `${r.vendedor_nombre}, ${periodo}: ${formatPYG(r.total_liquidado_gs)}. Al aprobar, confirmás que el dueño autoriza pagar con las reglas simuladas.`,
      confirmText: "Aprobar", variant: "danger",
    })
    if (!ok) return
    try {
      await comisionesApi.aprobar(r.settlement_id)
      setAprobadas((a) => [...a, r.settlement_id])
      toast.success("Liquidación aprobada")
    } catch (e: any) { toast.error("No se aprobó", e?.message) }
  }

  const simulado = res?.estado === "simulacion"

  return (
    <div className="card p-4 space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <label><span className="input-label">Mes</span><input type="month" className="input-field" value={periodo} onChange={(e) => { if (e.target.value) { setPeriodo(e.target.value); setRes(null) } }} /></label>
        <label><span className="input-label">Días de mora</span><input type="number" min={0} max={365} className="input-field w-24" value={diasMora} onChange={(e) => { setDiasMora(Number(e.target.value)); setRes(null) }} /></label>
        <button className="btn-outline" disabled={busy} onClick={() => correr(() => comisionesApi.base(periodo, diasMora))}>Calcular base</button>
        <button className="btn-outline" disabled={busy} onClick={() => comisionesApi.descargar(periodo, diasMora, false).catch((e) => toast.error("No se pudo descargar", e?.message))}>Descargar base</button>
        <button className="btn-outline" disabled={busy} onClick={() => comisionesApi.descargar(periodo, diasMora, true).catch((e) => toast.error("No se pudo descargar", e?.message))}>Por proveedor y línea</button>
        <button className="btn-outline" disabled={busy} onClick={() => simular(false)}>Simular comisión</button>
        <button className="btn-outline" disabled={busy || !simulado} onClick={() => simular(true)} title="Guarda la simulación para que el dueño pueda aprobarla">Guardar simulación</button>
      </div>
      {busy && <p className="text-sm text-gray-400">Calculando…</p>}
      {simulado && (
        <p className="rounded-lg bg-amber-100 text-amber-900 px-3 py-2 text-sm font-bold">
          SIMULACIÓN. {res.advertencia} Total simulado: {formatPYG(res.total_liquidado_simulado_gs)}. Supone cumplimiento de meta del 100 % para todos.
        </p>
      )}
      {res && (
        <div className="overflow-x-auto max-h-[60vh]">
          <table className="w-full text-sm">
            <thead><tr className="text-left text-xs uppercase text-gray-400 border-b">
              {["Vendedor", "Venta sin IVA", "Devoluciones", "Crédito no cobrado", "Reintegro", "Base", ...(simulado ? ["Comisión simulada", ""] : [])].map((c, i) => <th key={i} className="py-2 pr-3">{c}</th>)}
            </tr></thead>
            <tbody>
              {res.items.map((r: any) => (
                <tr key={r.vendedor_codigo} className="border-b border-gray-100 dark:border-gray-800">
                  <td className="py-1.5 pr-3 font-medium">{r.vendedor_codigo} {r.vendedor_nombre}</td>
                  <td>{formatPYG(r.venta_bruta_sin_iva_gs)}</td><td>{formatPYG(r.devoluciones_sin_iva_gs)}</td>
                  {(["descuento_mora", "reintegro_cobro"] as const).map((t) => {
                    const de = (r.ajustes_credito || []).filter((a: any) => a.tipo === t), total = t === "descuento_mora" ? r.descuento_credito_mora_gs : r.reintegro_credito_cobrado_gs
                    return <td key={t} className="align-top">{de.length ? <details><summary className="cursor-pointer">{formatPYG(total)}</summary>
                      <ul className="text-xs text-gray-500">{de.map((a: any) => <li key={a.receivable_id}>{a.numero} · vence {formatDate(a.vence)} · {formatPYG(a.monto_gs)}</li>)}</ul></details> : formatPYG(total)}</td>
                  })}
                  <td className="font-bold">{formatPYG(r.base_comisionable_gs)}</td>
                  {simulado && <>
                    <td>{r.sales_rep_id ? formatPYG(r.total_liquidado_gs) : "sin regla"}</td>
                    <td>{r.settlement_id && (aprobadas.includes(r.settlement_id)
                      ? <span className="text-emerald-700 font-bold">Aprobada</span>
                      : <button className="text-primary font-bold" onClick={() => aprobar(r)}>Aprobar</button>)}</td>
                  </>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
