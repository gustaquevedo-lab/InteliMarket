import { getEmpresa } from "./company"
import { formatDate, formatPYG } from "./format"

export interface ComprobantePersonal { codigo?: string | null; nombre?: string | null; tipo: string; concepto?: string | null; monto: number; fecha?: string | null; descuentaDesde?: string | null; cuotas?: number | null }

const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)

/** Comprobante con firmas del movimiento de un funcionario, como el que imprime el sistema anterior al dar un anticipo. */
export function imprimirComprobantePersonal(c: ComprobantePersonal): boolean {
  const w = window.open("", "_blank", "width=720,height=560")
  if (!w) return false
  const filas = [["Funcionario", [c.codigo, c.nombre].filter(Boolean).join(" ")], ["Concepto", c.concepto], ["Fecha", c.fecha && formatDate(c.fecha)],
    [(c.cuotas || 1) > 1 ? `Se descuenta en ${c.cuotas} cuotas desde` : "Se descuenta el", c.descuentaDesde && formatDate(c.descuentaDesde)]].filter(([, v]) => v)
  w.document.write(`<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Comprobante</title><style>
    body{font:14px Arial,sans-serif;margin:32px;color:#111}h1{font-size:18px;margin:16px 0 4px}td{padding:4px 16px 4px 0;vertical-align:top}td:first-child{color:#555}
    .monto{font-size:22px;font-weight:bold;margin:12px 0}.firmas{display:flex;gap:32px;margin-top:80px}.firmas div{flex:1;border-top:1px solid #111;padding-top:6px;text-align:center}</style></head><body>
    <strong>${esc(getEmpresa().razon)}</strong><h1>${esc(c.tipo)}</h1><div class="monto">${esc(formatPYG(c.monto))}</div>
    <table>${filas.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table>
    <div class="firmas"><div>Hecho por</div><div>Autorizado por</div><div>Recibí conforme</div></div></body></html>`)
  w.document.close()
  w.focus()
  w.print()
  return true
}
