/** Con qué paga un pedido; la primera de cada condición es la habitual. */
export const FORMAS_PAGO: Record<string, [string, string][]> = {
  contado: [["efectivo", "Efectivo"], ["cheque_dia", "Cheque al día"]],
  credito: [["factura_firmada", "Factura firmada"], ["cheque_plazo", "Cheque a plazo"]],
}
const NOMBRES = Object.fromEntries(Object.values(FORMAS_PAGO).flat())
export const nombreFormaPago = (forma?: string | null) => (forma ? NOMBRES[forma] ?? forma : "")
