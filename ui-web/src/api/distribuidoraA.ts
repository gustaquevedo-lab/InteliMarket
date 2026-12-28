import { client, downloadAuthenticated, COMPANY_ID } from "./index"

export interface RangoNumeracion { tipo: string; fecha: string; desde: string; hasta: string; cantidad: number; salto: number; exenta: number; gravada_5: number; iva_5: number; gravada_10: number; iva_10: number; total: number }

export const rg90Api = {
  ventas: (p: { fecha_desde: string; fecha_hasta: string }) =>
    client.get<{ total_registros: number; total_iva_10: number; total_iva_5: number; total_general: number; rangos?: RangoNumeracion[]; a_revisar?: { fecha_emision: string; tipo_comprobante_label: string; numero_comprobante: string; nombre_comprador: string; total: number; motivo: string }[] }>("/api/reports/fiscal/rg90/ventas", p),
  descargar: (ext: "xlsx" | "zip", p: { fecha_desde: string; fecha_hasta: string }) =>
    downloadAuthenticated(`/api/reports/export/rg90/ventas.${ext}`, p, `libro_ventas_rg90_${p.fecha_desde}_${p.fecha_hasta}.${ext}`),
}

export const libroComprasApi = {
  resumen: (p: { fecha_desde: string; fecha_hasta: string }) =>
    client.get<{ total_operaciones: number; total_5: number; total_10: number; total_exento: number; total_iva_5: number; total_iva_10: number; total_general: number; sin_desglose: number }>(
      "/api/reports/fiscal/summary", { ...p, tipo_libro: "compras" }),
  descargar: (p: { fecha_desde: string; fecha_hasta: string }) =>
    downloadAuthenticated("/api/reports/export/fiscal-book", { ...p, tipo_libro: "compras" }, `libro_compras_${p.fecha_desde}_${p.fecha_hasta}.xlsx`),
}

export interface ParesaResumen { filename: string; filas: number; ventas_filas?: number; nc_filas?: number; cajas_total?: number; monto_total?: number }

export interface ParesaAvanceLinea {
  linea: string; meta: number; ventas: number; devoluciones: number; neto: number
  logro_pct: number | null; falta: number; compras?: number; stock?: number
}
export interface ParesaAvance {
  mes: string
  vendedor: string | null
  dias: { fecha: string; dia: string; ventas: number; devoluciones: number; neto: number; compras?: number }[]
  lineas: ParesaAvanceLinea[]
  total: ParesaAvanceLinea
}

export const paresaApi = {
  resumen: (tipo: string, p: { fecha?: string; modo?: string }) =>
    client.get<ParesaResumen>(`/v1/paresa/export/${tipo}`, { ...p, fmt: "json" }),
  descargar: (tipo: string, p: { fecha?: string; modo?: string }, filename: string) =>
    downloadAuthenticated(`/v1/paresa/export/${tipo}`, { ...p, fmt: "txt" }, filename),
  lotes: () => client.get<any[]>("/v1/paresa/batches"),
  avance: (mes: string, vendedor?: string) => client.get<ParesaAvance>("/v1/paresa/avance", vendedor ? { mes, vendedor } : { mes }),
}

export const actividadesAbmApi = {
  create: (data: Record<string, unknown>) => client.post<{ id: string; inactivos_sin_stock: string[] }>("/v1/actividades", data),
  update: (id: string, data: Record<string, unknown>) => client.put<{ ok: boolean; inactivos_sin_stock: string[] }>(`/v1/actividades/${id}`, data),
  copyCycle: (data: { ciclo_origen: string; ciclo_destino: string }) =>
    client.post<{ copied: number; omitidas: string[]; sin_referencia: string[]; inactivos_sin_stock: string[] }>("/v1/actividades/copy-cycle", data),
  cobrar: (rendicionId: string, monto_cobrado: number) =>
    client.post<{ estado: string }>(`/v1/actividades/rendiciones/${rendicionId}/cobrar`, { monto_cobrado }),
}

export const compraDirectaApi = {
  timbrados: (supplierId: string) => client.get<any[]>(`/v1/purchases/suppliers/${supplierId}/timbrados`),
  crearTimbrado: (supplierId: string, data: { timbrado: string; fecha_inicio?: string; fecha_fin: string }) =>
    client.post<any>(`/v1/purchases/suppliers/${supplierId}/timbrados`, data),
  registrar: (data: Record<string, unknown>) => client.post<{ id: string; numero_factura: string; total: number }>("/v1/purchases/direct-invoice", data),
}

export interface FichaCredito {
  customer_id: string; razon_social: string; ruc: string | null; codigo: string | null; tipo_credito: string; limite: number; preventa_habilitada: boolean | null; dias_plazo: number | null
  deuda: number; disponible: number; pedidos_abiertos: number; atraso_maximo: number
  totales: Record<"factura" | "cheque" | "devuelto" | "pagare", number>
  documentos: { tipo: string; nombre: string; numero: string | null; vence: string | null; saldo: number; atraso: number }[]
  cobrados: { numero: string | null; monto: number; vence: string | null; pagado: string | null; atraso: number | null }[]
  trimestres: { anho: number; trimestre: number; total: number; facturas: number; devuelto: number; promedio_mes: number }[]
  productos: { sku: string; nombre: string; cantidad: number; total: number }[]
}

export const creditoControlesApi = {
  habilitarPreventa: (customerId: string, habilitada: boolean) => client.put<{ habilitada: boolean }>(`/v1/credit-accounts/customer/${customerId}/preventa?habilitada=${habilitada}`, {}),
  ficha: (customerId: string) => client.get<FichaCredito>(`/v1/credit-accounts/customer/${customerId}/ficha`),
  niveles: () => client.get<{ encargado_max: number; gerente_max: number }>("/v1/credit-accounts/approval-tiers/config"),
  guardarNiveles: (data: { encargado_max: number; gerente_max: number }) =>
    client.put<{ encargado_max: number; gerente_max: number }>("/v1/credit-accounts/approval-tiers/config", data),
  suspenderMasivo: (motivo: string, incluir_tipos: string[]) =>
    client.post<{ afectados: number }>("/v1/credit-accounts/bulk-suspend", { motivo, incluir_tipos }),
  autorizaciones: (estado?: string) => client.get<any[]>("/v1/checks/authorizations", { estado }),
  autorizar: (data: Record<string, unknown>) => client.post<any>("/v1/checks/authorizations", { company_id: COMPANY_ID, ...data }),
  anular: (id: string) => client.delete<any>(`/v1/checks/authorizations/${id}`),
}

export type ModoCartera = "cobrador" | "vendedor" | "ruta"
export interface CarteraGrupo { id: string | null; codigo: string | null; nombre: string | null; activo: boolean; documentos: number; clientes: number; saldo: number; vencido: number }
export interface CarteraDocumento { id: string; tipo: string; nombre: string; numero: string; customer_id: string; cliente: string | null; cliente_codigo: string | null; telefono: string | null; fecha: string | null; vence: string | null; monto: number; saldo: number; atraso: number; cobrador: string | null }

const deQuien = (por: ModoCartera, quien: string | null, plazo: boolean) => ({ por, plazo, ...(quien ? { quien } : {}) })
export const carteraApi = {
  resumen: (por: ModoCartera, plazo: boolean) => client.get<CarteraGrupo[]>("/v1/accounts-receivable/cartera", { por, plazo }),
  documentos: (por: ModoCartera, quien: string | null, plazo: boolean) => client.get<CarteraDocumento[]>("/v1/accounts-receivable/cartera/documentos", deQuien(por, quien, plazo)),
  excel: (por: ModoCartera, quien: string | null, nombre: string, plazo: boolean) =>
    downloadAuthenticated("/v1/accounts-receivable/cartera/documentos.xlsx", deQuien(por, quien, plazo), `cartera_${nombre.toLowerCase().replace(/[^a-z0-9]+/g, "_")}.xlsx`),
  cobradores: () => client.get<{ id: string; codigo: string; nombre: string }[]>("/v1/accounts-receivable/cartera/cobradores"),
  cambiarCobrador: (data: { documentos: string[]; cobrador_id: string; clientes: boolean }) =>
    client.put<{ documentos: number; clientes: number }>("/v1/accounts-receivable/cartera/cobrador", data),
}
