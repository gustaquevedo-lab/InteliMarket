import type { LineaCaja } from "../../../api"
import { gs } from "../../../utils/money"

/** Lo que se carga a mano en la rendición. `signo` es cómo mueve lo que hay que entregar; `monto` es la clave que pide autorización previa. */
export const MOVIMIENTOS: { tipo: string; label: string; signo: 1 | -1; cuenta?: "plan" | "banco"; documento?: true; cliente?: true; factura?: true; persona?: true; aut?: string; pide: string }[] = [
  { tipo: "gasto", label: "Gasto / otro egreso", signo: -1, cuenta: "plan", aut: "gastos", pide: "En qué se gastó" },
  { tipo: "otro_ingreso", label: "Otro ingreso", signo: 1, cuenta: "plan", aut: "otros_ingresos", pide: "De qué es el ingreso" },
  { tipo: "deposito", label: "Depósito o transferencia de cliente", signo: -1, cuenta: "banco", pide: "Quién depositó" },
  { tipo: "anticipo", label: "Anticipo a personal", signo: -1, persona: true, aut: "anticipos", pide: "Por qué (salario, cantina, mercadería...)" },
  { tipo: "pago_proveedor", label: "Pago a proveedor", signo: -1, factura: true, aut: "pagos_proveedores", pide: "Proveedor y factura" },
  { tipo: "pagare_entregado", label: "Pagaré recibido del cliente", signo: -1, cliente: true, aut: "pagares", pide: "Por qué" },
  { tipo: "cheque_devuelto", label: "Cheque devuelto", signo: -1, cliente: true, pide: "Banco y motivo" },
  { tipo: "cobro_cheque_plazo", label: "Cobro de cheque a plazo", signo: 1, documento: true, pide: "Cliente y banco" },
  { tipo: "cobro_cheque_devuelto", label: "Cobro de cheque devuelto", signo: 1, documento: true, pide: "Cliente y banco" },
  { tipo: "cobro_pagare", label: "Cobro de pagaré", signo: 1, documento: true, pide: "Cliente" },
]

export const TIPOS_LINEA: Record<string, string> = {
  ...Object.fromEntries(MOVIMIENTOS.map((m) => [m.tipo, m.label])),
  cheque: "Cheque recibido", cobro: "Cobro de factura", devolucion: "Devolución", credito: "Factura firmada", pagare: "Pagaré",
}

export const COMPONENTES: [string, string, 1 | -1][] = [
  ["facturas", "Facturas de la carga", 1],
  ["cobros", "Cobros de facturas", 1],
  ["cobros_cheques_plazo", "Cobros de cheques a plazo", 1],
  ["cobros_cheques_devueltos", "Cobros de cheques devueltos", 1],
  ["cobros_pagares", "Cobros de pagarés", 1],
  ["otros_ingresos", "Otros ingresos", 1],
  ["credito", "Facturas firmadas y a crédito", -1],
  ["devoluciones", "Devoluciones", -1],
  ["depositos", "Depósitos y transferencias", -1],
  ["gastos", "Gastos y otros egresos", -1],
  ["pagares", "Pagarés recibidos", -1],
  ["cheques_devueltos", "Cheques devueltos", -1],
  ["pagos_proveedores", "Pagos a proveedores", -1],
  ["anticipos", "Anticipos a personal", -1],
]

export const suma = (l: LineaCaja[], tipo?: string) => l.filter((x) => !tipo || x.tipo === tipo).reduce((a, x) => a + gs(x.monto), 0)

/** Mismos montos y nombres que compara el servidor al cerrar: si cambian después de autorizar, hay que pedirla de nuevo. */
export const montosAutorizables = (l: LineaCaja[], efectivo: number, descuentos = 0): Record<string, number> => ({
  ...Object.fromEntries(MOVIMIENTOS.filter((m) => m.aut).map((m) => [m.aut!, Math.abs(suma(l, m.tipo))])),
  descuentos,
  efectivo_negativo: efectivo < 0 ? -efectivo : 0,
})
