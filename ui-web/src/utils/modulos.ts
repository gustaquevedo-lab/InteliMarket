// Que permiso abre cada pantalla de oficina (11-10). Espejo de LECTURA en api/src/sales_orders/permisos.py: el que manda es el servidor.
// Alcanza con uno. Solo rige en empresas con control estricto; la pantalla que no figura queda como estaba.
const INFORMES = ["reports:view", "accounting:write"]
const CAJA = ["ruta_caja:operate", "ruta_caja:authorize", "ruta_caja:deposit"]
const COMPRAS = ["purchases:create", "purchases:approve"] // quien solo recibe usa /deposito
const USUARIOS = ["users:manage"]

const MODULOS: [RegExp, string[]][] = [
  [/^\/(usuarios|rbac|branches|admin|edge-agent|audit|historial-cambios)(\/|$)/, USUARIOS],
  [/^\/sueldok(\/|$)/, ["sueldok:view", "ruta_caja:deposit"]],
  [/^\/personal\/cuenta-corriente(\/|$)/, [...CAJA, "accounting:write"]],
  [/^\/personal\/padron(\/|$)/, [...CAJA, ...USUARIOS, "accounting:write"]],
  [/^\/personal\/visitas-dia(\/|$)/, ["ruta_caja:authorize"]],
  [/^\/(purchases|contratos-proveedores|portal\/proveedores|auto-replenish|imports)(\/|$)/, [...COMPRAS, ...INFORMES]],
  [/^\/(accounts-receivable|deuda-clientes|cheques|cheques-recibidos|credit-accounts|credit-scoring)(\/|$)/, [...CAJA, "credit:approve", ...INFORMES]],
  [/^\/(caja|boveda|distribuidora\/(rendiciones|liquidaciones|tesoreria))(\/|$)/, [...CAJA, ...INFORMES]],
  [/^\/distribuidora\/despacho$/, ["viajes:operate", ...INFORMES]],
  [/^\/(sales|returns)(\/|$)/, ["sales:write", "orders:manage", ...INFORMES]],
  [/^\/(sales-agent|finance-agent|asistente-virtual|commissions|payments|bancos|gastos|financiero|integrated-finance|intelicont|reports|gerencial|pyg-diario|supplier-kpis|proveedor-kpis|benchmarking|rendimiento|distribuidora\/(rendimiento-vendedores|cargos-columbia)|distribuidora$)(\/|$)/, INFORMES],
]

export function permisosDePantalla(ruta: string): string[] | undefined {
  const camino = ruta.split("?")[0]
  return MODULOS.find(([patron]) => patron.test(camino))?.[1]
}

/** Donde empieza el dia quien no mira informes: el tablero general es todo ventas, compras y finanzas. */
export function inicioSinInformes(tiene: (permiso: string) => boolean): string {
  return tiene("orders:create") ? "/sales-orders" : tiene("purchases:receive") ? "/deposito" : "/customers"
}
