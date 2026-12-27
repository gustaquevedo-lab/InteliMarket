import { Plus, Trash2 } from "lucide-react"

export interface Tramo { min_pct: number; rebate_pct: number }
export interface IndicadorEditable {
  id: string; codigo: string; nombre: string; categoria: string; segmento_paresa?: string; peso_pct: number
  meta_uc: number; resultado_uc: number; es_foco: boolean; descripcion_skus?: string; product_ids?: string[]; tramos: Tramo[]
}

const CAMPO = "w-full px-2 py-1.5 bg-white dark:bg-slate-900 border border-gray-200 dark:border-slate-700 rounded-lg text-xs"
const CLASES = { compra: "Compra", categoria_venta: "Venta", foco: "Foco", trade_marketing: "Auditoría" } as const

/** Indicadores del mes: cada uno con su meta y los tramos que paga. El proveedor los cambia todos los meses. */
export default function IndicadoresEditor({ lista, onChange }: { lista: IndicadorEditable[]; onChange: (l: IndicadorEditable[]) => void }) {
  const poner = (n: number, cambio: Partial<IndicadorEditable>) => onChange(lista.map((x, i) => (i === n ? { ...x, ...cambio } : x)))
  const tramo = (n: number, t: number, cambio: Partial<Tramo>) => poner(n, { tramos: lista[n].tramos.map((x, i) => (i === t ? { ...x, ...cambio } : x)) })
  const maximo = lista.reduce((s, i) => s + Math.max(0, ...i.tramos.map((t) => t.rebate_pct)), 0)
  return (
    <div className="space-y-3">
      <div className="max-h-[60vh] space-y-2 overflow-y-auto">
        {lista.map((ind, n) => (
          <div key={ind.id || ind.codigo} className="grid items-start gap-3 rounded-2xl bg-gray-50 dark:bg-slate-800/60 p-3 md:grid-cols-[1.6fr_.8fr_.8fr_1.6fr_auto]">
            <label className="text-[11px] font-bold text-gray-500">Indicador<input aria-label="Indicador" className={CAMPO} value={ind.nombre} onChange={(e) => poner(n, { nombre: e.target.value })} /></label>
            <label className="text-[11px] font-bold text-gray-500">Se mide por
              <select aria-label="Se mide por" className={CAMPO} value={ind.categoria} onChange={(e) => poner(n, { categoria: e.target.value, es_foco: e.target.value === "foco" })}>
                {!(ind.categoria in CLASES) && <option value={ind.categoria}>{ind.categoria}</option>}
                {Object.entries(CLASES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select></label>
            <div className="space-y-1">
              <label className="text-[11px] font-bold text-gray-500">{ind.categoria === "trade_marketing" ? "Meta %" : "Meta en UC"}<input aria-label="Meta" type="number" className={CAMPO} value={ind.meta_uc || ""} onChange={(e) => poner(n, { meta_uc: Number(e.target.value) })} /></label>
              {ind.categoria === "trade_marketing" && <label className="block text-[11px] font-bold text-gray-500">Nota de la auditoría<input aria-label="Nota de la auditoría" type="number" className={CAMPO} value={ind.resultado_uc || ""} onChange={(e) => poner(n, { resultado_uc: Number(e.target.value) })} /></label>}
            </div>
            <div className="space-y-1">
              <span className="text-[11px] font-bold text-gray-500">{ind.categoria === "trade_marketing" ? "Tramos: desde qué nota, paga %" : "Tramos: desde % cumplido, paga %"}</span>
              {ind.tramos.map((t, k) => (
                <div key={k} className="flex items-center gap-1">
                  <input aria-label="Desde %" type="number" step="0.01" className={CAMPO} value={t.min_pct} onChange={(e) => tramo(n, k, { min_pct: Number(e.target.value) })} />
                  <input aria-label="Paga %" type="number" step="0.01" className={CAMPO} value={t.rebate_pct} onChange={(e) => tramo(n, k, { rebate_pct: Number(e.target.value) })} />
                  <button type="button" title="Quitar tramo" disabled={ind.tramos.length === 1} onClick={() => poner(n, { tramos: ind.tramos.filter((_, i) => i !== k) })} className="p-1 text-gray-400 disabled:opacity-30"><Trash2 className="h-3.5 w-3.5" /></button>
                </div>))}
              <button type="button" onClick={() => poner(n, { tramos: [...ind.tramos, { min_pct: 90, rebate_pct: 0 }] })} className="text-[11px] font-bold text-indigo-600">+ Tramo</button>
            </div>
            <button type="button" title="Quitar indicador" onClick={() => onChange(lista.filter((_, i) => i !== n))} className="mt-5 p-1.5 text-red-500"><Trash2 className="h-4 w-4" /></button>
          </div>
        ))}
      </div>
      <div className="flex items-center justify-between text-xs">
        <button type="button" onClick={() => onChange([...lista, { id: "", codigo: `ind_${Date.now()}`, nombre: "", categoria: "foco", peso_pct: 0, meta_uc: 0, resultado_uc: 0, es_foco: true, tramos: [{ min_pct: 100, rebate_pct: 0.25 }] }])} className="flex items-center gap-1 font-bold text-indigo-600"><Plus className="h-4 w-4" /> Agregar indicador</button>
        <span className="text-gray-500">Rebate máximo del mes: <b className="text-gray-900 dark:text-white">{maximo.toLocaleString("es-PY", { maximumFractionDigits: 2 })} %</b>. Los productos de cada foco se asignan en la pantalla anterior.</span>
      </div>
    </div>
  )
}
