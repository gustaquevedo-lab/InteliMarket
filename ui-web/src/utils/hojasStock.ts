import type { PhysicalSession, PhysicalSessionItem } from "../api"
import { getEmpresa } from "./company"
import { formatDate } from "./format"

const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)
const num = (n: unknown) => Number(n || 0).toLocaleString("es-PY")

function imprimir(titulo: string, cuerpo: string): boolean {
  const w = window.open("", "_blank", "width=900,height=700")
  if (!w) return false
  w.document.write(`<!doctype html><html lang="es"><head><meta charset="utf-8"><title>${esc(titulo)}</title><style>
    @page{size:A4;margin:12mm}body{font:12px Arial,sans-serif;color:#111;margin:0}h1{font-size:16px;margin:4px 0}p{margin:2px 0}
    table{width:100%;border-collapse:collapse;margin-top:8px}th,td{border:1px solid #999;padding:4px 6px;text-align:left}th{background:#eee}thead{display:table-header-group}tr{break-inside:avoid}
    .n{text-align:right;white-space:nowrap}.g td{background:#f3f3f3;font-weight:bold;break-after:avoid}.v{min-width:52px}
    .firmas{display:flex;gap:40px;margin-top:70px;break-inside:avoid}.firmas div{flex:1;border-top:1px solid #111;padding-top:6px;text-align:center}.hoja+.hoja{break-before:page}</style></head><body>${cuerpo}</body></html>`)
  w.document.close()
  w.focus()
  w.print()
  return true
}

export interface TrasladoImpreso {
  codigo: string; origen: string; destino: string; fecha: string | null; estado: string; responsable?: string | null; observaciones?: string
  items: { sku: string; nombre: string; cantidad: number; codigo_barra?: string | null; linea?: string | null }[]
}

/** Listado simple para imprimir: las columnas desde `num0` van a la derecha; la última fila, si es `total`, en negrita. */
export function imprimirListado(titulo: string, detalle: string[], cabecera: string[], filas: unknown[][], num0: number, total?: unknown[], firmas: string[] = []): boolean {
  const cls = (i: number) => (i >= num0 ? ' class="n"' : "")
  const celdas = (f: unknown[]) => f.map((c, i) => `<td${cls(i)}>${esc(c)}</td>`).join("")
  return imprimir(titulo, `<strong>${esc(getEmpresa().razon)}</strong><h1>${esc(titulo)}</h1>${detalle.map((d) => `<p>${esc(d)}</p>`).join("")}
    <table><thead><tr>${cabecera.map((c, i) => `<th${cls(i)}>${esc(c)}</th>`).join("")}</tr></thead><tbody>${filas.map((f) => `<tr>${celdas(f)}</tr>`).join("")}
    ${total ? `<tr class="g">${celdas(total)}</tr>` : ""}</tbody></table>${firmas.length ? `<div class="firmas">${firmas.map((f) => `<div>${esc(f)}</div>`).join("")}</div>` : ""}`)
}

/** Nota de traslado: original y copia, o solo la copia reimpresa, con las firmas del sistema anterior. */
export function imprimirTraslado(t: TrasladoImpreso, reimpresion = false): boolean {
  const total = t.items.reduce((s, i) => s + Number(i.cantidad), 0)
  const hoja = (rotulo: string) => `<section class="hoja"><strong>${esc(getEmpresa().razon)}</strong><h1>Nota de traslado ${esc(t.codigo)} · ${rotulo}</h1>
    <p>Origen: <b>${esc(t.origen)}</b> &nbsp; Destino: <b>${esc(t.destino)}</b></p>
    <p>Fecha: ${esc(t.fecha ? formatDate(t.fecha) : "—")} &nbsp; Estado: ${esc(t.estado)}${t.responsable ? ` &nbsp; Hecho por: ${esc(t.responsable)}` : ""}</p>${t.observaciones ? `<p>Observaciones: ${esc(t.observaciones)}</p>` : ""}
    <table><thead><tr><th>Línea</th><th>Código</th><th>Producto</th><th>Barras</th><th class="n">Cantidad</th><th>Control</th></tr></thead><tbody>
    ${t.items.map((i) => `<tr><td>${esc(i.linea)}</td><td>${esc(i.sku)}</td><td>${esc(i.nombre)}</td><td>${esc(i.codigo_barra)}</td><td class="n">${num(i.cantidad)}</td><td class="v"></td></tr>`).join("")}
    <tr class="g"><td colspan="4">${t.items.length} productos</td><td class="n">${num(total)}</td><td></td></tr></tbody></table>
    <div class="firmas"><div>Autorizado por</div><div>Recibido conforme</div></div></section>`
  return imprimir(`Nota de traslado ${t.codigo}`, reimpresion ? hoja("COPIA - REIMPRESO") : hoja("ORIGINAL") + hoja("COPIA"))
}

/** Reparte unidades en pallets, cajas y sueltas. Un pallet son `cajas_por_pallet` cajas de `unidades_por_caja`. */
export function repartir(unidades: number, i: Pick<PhysicalSessionItem, "unidades_por_caja" | "cajas_por_pallet">) {
  const caja = Math.trunc(Number(i.unidades_por_caja) || 0), pal = caja * Math.trunc(Number(i.cajas_por_pallet) || 0)
  const pallets = pal > 1 ? Math.floor(unidades / pal) : 0
  const resto = unidades - pallets * pal
  const cajas = caja > 1 ? Math.floor(resto / caja) : 0
  return { pallets, cajas, sueltas: resto - cajas * caja }
}

export const juntar = (p: { pallets: number; cajas: number; sueltas: number }, i: Pick<PhysicalSessionItem, "unidades_por_caja" | "cajas_por_pallet">) => {
  const caja = Math.trunc(Number(i.unidades_por_caja) || 0)
  return p.pallets * caja * Math.trunc(Number(i.cajas_por_pallet) || 0) + p.cajas * caja + p.sueltas
}

/** Planilla para contar a mano, agrupada por proveedor, sector y línea. La existencia sale solo para el supervisor: el conteo es ciego. */
export function imprimirPlanilla(s: PhysicalSession, deposito: string, conExistencia: boolean): boolean {
  const grupo = (i: PhysicalSessionItem) => [i.proveedor || "Sin proveedor", `Sector ${i.sector || "—"}`, i.linea || "Sin línea"].join(" / ")
  const items = [...(s.items || [])].sort((a, b) => grupo(a).localeCompare(grupo(b)) || String(a.product_sku).localeCompare(String(b.product_sku), "es", { numeric: true }))
  let previo = ""
  const filas = items.map((i) => {
    const g = grupo(i), titulo = g !== previo ? `<tr class="g"><td colspan="${conExistencia ? 9 : 8}">${esc(g)}</td></tr>` : ""
    previo = g
    return `${titulo}<tr><td>${esc(i.product_sku)}</td><td>${esc(i.product_codigo_barra)}</td><td>${esc(i.product_nombre)}</td><td class="n">${i.cajas_por_pallet ? num(i.cajas_por_pallet) : "—"}</td><td class="n">${i.unidades_por_caja ? num(i.unidades_por_caja) : "—"}</td>
      ${conExistencia ? `<td class="n">${num(i.cantidad_sistema)}</td>` : ""}<td class="v"></td><td class="v"></td><td class="v"></td></tr>`
  }).join("")
  return imprimir(`Planilla de conteo ${s.codigo}`, `<strong>${esc(getEmpresa().razon)}</strong><h1>Planilla de conteo ${esc(s.codigo)}</h1>
    <p>Depósito: <b>${esc(deposito)}</b> &nbsp; Fecha: ${esc(formatDate(s.fecha_inicio))} &nbsp; ${items.length} productos</p>
    <table><thead><tr><th>Código</th><th>Barras</th><th>Producto</th><th class="n">Cajas por pallet</th><th class="n">Unid. por caja</th>${conExistencia ? '<th class="n">Existencia</th>' : ""}<th>Pallets</th><th>Cajas</th><th>Unidades</th></tr></thead><tbody>${filas}</tbody></table>
    <div class="firmas"><div>Contado por</div><div>Controlado por</div></div>`)
}
