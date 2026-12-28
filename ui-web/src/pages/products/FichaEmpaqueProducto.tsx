import type { ProductFicha } from "../../api"

export const FICHA_PRODUCTO_VACIA: ProductFicha = {
  unidades_por_caja: 1, caja_unitaria_factor: null, cajas_por_piso: null, cajas_por_pallet: null, peso_bruto_kg: null, comision: null,
  codisap: null, referencia_proveedor: null, presentacion: null, envase_retornable: false,
}

const NUMEROS = ["unidades_por_caja", "caja_unitaria_factor", "cajas_por_piso", "cajas_por_pallet", "peso_bruto_kg", "comision"] as const

export function fichaDeProducto(p: Partial<ProductFicha>): ProductFicha {
  const f: ProductFicha = { ...FICHA_PRODUCTO_VACIA, unidades_por_caja: null }
  for (const k of Object.keys(f) as (keyof ProductFicha)[]) (f as any)[k] = p[k] ?? f[k]
  // el servidor manda los decimales como texto
  for (const k of NUMEROS) f[k] = f[k] == null ? null : Number(f[k])
  return f
}

/** Empaque y códigos del proveedor en la ficha del producto, solo para la distribuidora (11-05). */
export default function FichaEmpaqueProducto({ value, onChange }: { value: ProductFicha; onChange: (v: ProductFicha) => void }) {
  const numero = (k: typeof NUMEROS[number], titulo: string, paso: string, ayuda?: string) => (
    <label className="block">
      <span className="text-[11px] font-bold text-slate-500 dark:text-slate-400 block mb-1">{titulo}</span>
      <input type="number" min={0} step={paso} data-campo={k} className="input-field w-full text-xs font-mono" value={value[k] ?? ""}
        onChange={e => onChange({ ...value, [k]: e.target.value === "" ? null : Number(e.target.value) })} />
      {ayuda && <span className="block text-[10px] text-slate-400 mt-1">{ayuda}</span>}
    </label>
  )
  const texto = (k: "codisap" | "referencia_proveedor" | "presentacion", titulo: string, max: number) => (
    <label className="block">
      <span className="text-[11px] font-bold text-slate-500 dark:text-slate-400 block mb-1">{titulo}</span>
      <input type="text" maxLength={max} data-campo={k} className="input-field w-full text-xs" value={value[k] ?? ""}
        onChange={e => onChange({ ...value, [k]: e.target.value || null })} />
    </label>
  )
  const porPallet = (value.unidades_por_caja ?? 0) * (value.cajas_por_pallet ?? 0)
  return (
    <div className="rounded-2xl p-4 border border-slate-200/80 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-800/40 space-y-3">
      <div className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">Empaque y proveedor</div>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        {numero("unidades_por_caja", "Unidades por caja *", "1")}
        {numero("cajas_por_piso", "Cajas por piso", "1")}
        {numero("cajas_por_pallet", "Cajas por pallet", "1", porPallet ? `Un pallet son ${porPallet.toLocaleString("es-PY")} unidades` : undefined)}
        {numero("caja_unitaria_factor", "Cajas unitarias por unidad", "0.000001", "Con esto se mide PARESA; en 0 no cuenta")}
        {numero("peso_bruto_kg", "Peso bruto (kg)", "0.001", "Con envase. El neto está en Stock")}
        {numero("comision", "Comisión de la ficha (%)", "0.01")}
        {texto("codisap", "Código en el sistema del proveedor", 40)}
        {texto("referencia_proveedor", "Referencia del proveedor", 255)}
        {texto("presentacion", "Presentación", 100)}
      </div>
      <label className="flex items-center gap-2 text-xs font-bold text-slate-700 dark:text-slate-300">
        <input type="checkbox" data-campo="envase_retornable" checked={value.envase_retornable}
          onChange={e => onChange({ ...value, envase_retornable: e.target.checked })} />
        Es un envase retornable
      </label>
    </div>
  )
}
