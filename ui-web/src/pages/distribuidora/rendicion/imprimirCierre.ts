import type { BoletaDeposito, PlanillaCierreGlobal } from "../../../api"
import { getEmpresa } from "../../../utils/company"
import { formatDate, formatDateTime, formatPYG } from "../../../utils/format"
import { numeroALetras } from "../../../utils/letras"
import { COMPONENTES } from "./tipos"

const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)
const fila = (c: unknown[]) => `<tr>${c.map((x) => (typeof x === "number" ? `<td class="n">${x ? esc(formatPYG(x)) : "–"}</td>` : `<td>${esc(x)}</td>`)).join("")}</tr>`
const tabla = (titulo: string, cab: string[], filas: unknown[][], pie?: unknown[]) => !filas.length ? "" :
  `<h2>${esc(titulo)}</h2><table><thead><tr>${cab.map((h, i) => `<th${typeof filas[0][i] === "number" ? ' class="n"' : ""}>${esc(h)}</th>`).join("")}</tr></thead><tbody>${filas.map(fila).join("")}</tbody>${pie ? `<tfoot>${fila(pie)}</tfoot>` : ""}</table>`

const ESTILO = `<style>
    @page{size:A4;margin:12mm}body{font:12px Arial,sans-serif;color:#111;margin:16px}h1{font-size:18px;margin:8px 0 2px}h2{font-size:14px;margin:18px 0 4px}table{width:100%;border-collapse:collapse}
    td,th{padding:3px 6px;border-bottom:1px solid #ddd;text-align:left}.n{text-align:right;white-space:nowrap}tfoot td{font-weight:bold;border-top:1px solid #111}thead{display:table-header-group}tr{break-inside:avoid}
    .aviso{border:2px solid #111;padding:6px;margin:8px 0;font-weight:bold}.firmas{display:flex;gap:32px;margin-top:70px;break-inside:avoid}.firmas div{flex:1;border-top:1px solid #111;padding-top:6px;text-align:center}</style>`

/** Hoja del cierre global: resumen por concepto, lo de cada caja y sus boletas (04-17). */
export function escribirCierre(w: Window, c: PlanillaCierreGlobal) {
  const faltaSobra = (d: number) => (d < 0 ? "Falta" : d > 0 ? "Sobra" : "")
  w.document.write(`<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Cierre global ${c.grupo_numero}</title>${ESTILO}</head><body>
    <strong>${esc(getEmpresa().razon)}</strong><h1>Cierre global N° ${esc(c.grupo_numero)}</h1><div>Sucursal ${esc(c.sucursal)} · cajas del ${esc(formatDate(c.fecha))} · cerrado${c.cerrado_por ? ` por ${esc(c.cerrado_por)}` : ""} ${c.created_at ? esc(formatDateTime(c.created_at)) : ""}</div>
    ${c.estado === "revertido" ? `<div class="aviso">REVERTIDO${c.revertido_por ? ` por ${esc(c.revertido_por)}` : ""} ${c.revertido_at ? esc(formatDateTime(c.revertido_at)) : ""}: ${esc(c.revertido_motivo)}</div>` : ""}
    ${tabla("Resumen por concepto", ["Concepto", "Entra", "Sale"], [
      ...COMPONENTES.filter(([k]) => c.conceptos[k]).map(([k, n, s]) => [n, s > 0 ? c.conceptos[k] : 0, s < 0 ? c.conceptos[k] : 0]),
      ["Efectivo entregado", 0, c.efectivo], ["Cheques entregados", 0, c.cheques], ["Faltante", 0, c.faltante], ["Sobrante", c.sobrante, 0]],
      ["Total", COMPONENTES.reduce((a, [k, , s]) => a + (s > 0 ? c.conceptos[k] || 0 : 0), c.sobrante), COMPONENTES.reduce((a, [k, , s]) => a + (s < 0 ? c.conceptos[k] || 0 : 0), c.efectivo + c.cheques + c.faltante)])}
    ${tabla(`Cajas (${c.cajas.length})`, ["Caja", "Cobrador", "Tenía que entregar", "Efectivo", "Cheques", "Diferencia", ""],
      c.cajas.map((x) => [String(x.numero || x.session_id.slice(0, 8)), x.cobrador || "Sin cobrador", x.debe, x.efectivo, x.cheques, Math.abs(x.diferencia), faltaSobra(x.diferencia)]))}
    ${tabla("Depósitos", ["Boleta", "Banco", "Cuenta", "Efectivo", "Cheques"], c.depositos.map((d) => [d.referencia, d.banco, d.cuenta, d.efectivo, d.cheques]))}
    <div class="firmas"><div>Tesorería</div><div>Gerencia</div></div></body></html>`)
  w.document.close(); w.focus(); w.print()
}

/** Boleta de depósito para la ventanilla: titular, cuenta, efectivo y cada cheque, separados los del mismo banco (05-21). */
export function escribirBoleta(w: Window, d: BoletaDeposito) {
  const cheques = (titulo: string, mismo: boolean) => {
    const l = d.detalle_cheques.filter((c) => c.mismo_banco === mismo)
    return tabla(`${titulo} (${l.length})`, ["Banco", "Cheque", "Plaza", "Librador", "Importe"], l.map((c) => [c.banco || "Sin banco", c.numero, c.plaza || "", c.librador || "", c.monto]), ["Total", "", "", "", l.reduce((a, c) => a + c.monto, 0)])
  }
  w.document.write(`<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Depósito ${esc(d.referencia)}</title>${ESTILO}</head><body>
    <h1>Depósito en ${esc(d.banco)}</h1><div>${esc(formatDate(d.fecha))} · boleta N° ${esc(d.referencia)}</div>
    ${d.anulado_at ? `<div class="aviso">ANULADO: ${esc(d.anulado_motivo)}</div>` : ""}
    ${tabla("Cuenta", ["Titular", "Cuenta", "Tipo"], [[d.titular || getEmpresa().razon, d.cuenta, d.tipo === "ahorro" ? "Caja de ahorro" : "Cuenta corriente"]])}
    ${tabla("Importe", ["Concepto", "Guaraníes"], [["Efectivo", d.efectivo], ["Menudo", d.menudo], ["Cheques", d.cheques]], ["Total del depósito", d.total])}
    <p><b>Son guaraníes:</b> ${esc(numeroALetras(d.total))}</p>
    ${cheques("Cheques del mismo banco", true)}${cheques("Cheques de otros bancos", false)}
    <div class="firmas"><div>Depositante</div><div>Sello del banco</div></div></body></html>`)
  w.document.close(); w.focus(); w.print()
}
