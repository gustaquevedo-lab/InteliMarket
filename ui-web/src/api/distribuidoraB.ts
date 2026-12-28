// Personal, SueldOK, metas, comisiones y visitas de Distribuidora.
import { client, COMPANY_ID, downloadAuthenticated, type Funcionario } from "./index"

const C = `/v1/companies/${COMPANY_ID}`
const EA = "/v1/employee-accounts"

export interface SaldoPersona { employee_codigo: string; employee_nombre: string; cedula: string; saldo_gs: number; filas: number; desde_ym?: string; hasta_ym?: string }
export interface Movimiento {
  id: string; employee_codigo?: string; employee_nombre?: string; tipo: string; signo: "debito" | "credito"; monto: number
  periodo_ym: string; fecha?: string; fecha_vencimiento?: string; concepto?: string; cerrado: boolean; anulado: boolean
  contramovimiento_id?: string; anulado_motivo?: string; sueldok_sync_status?: string; sueldok_error?: string
}

export interface Persona {
  codigo: string; nombre: string; cedula: string | null; activo: boolean; cargo: string | null; sucursal: string | null; warehouse_id: string | null; deposito: string | null
  vinculo: string | null; telefono: string | null; fecha_ingreso: string | null; usuario: boolean; tareas: string[]
}

export interface CambioMaestro {
  id: number; tipo: string; accion: "alta" | "cambio" | "baja"; ficha: string | null; detalle: string | null; usuario: string | null; created_at: string
  cambios: { campo: string; antes: unknown; despues: unknown }[]
}
export const historialApi = {
  listar: (p: Record<string, string | number>) => client.get<{ total: number; items: CambioMaestro[] }>("/v1/historial-cambios", p),
}

export const personalApi = {
  padron: () => client.get<Persona[]>(`${EA}/padron`),
  altaPersona: (data: Partial<Persona>) => client.post<Funcionario>(`${EA}/employees`, data),
  editarPersona: (codigo: string, data: Partial<Persona>) => client.patch<void>(`${EA}/employees/${encodeURIComponent(codigo)}`, data),
  saldos: () => client.get<{ saldo_total_gs: number; items: SaldoPersona[] }>(`${EA}/balances`),
  resumen: (periodo_ym: string, solo_pendientes: boolean) =>
    client.get<any>(`${EA}/period-summary`, { periodo_ym, solo_pendientes }),
  extracto: (p: { employee_codigo?: string; cedula?: string; periodo_ym?: string; solo_pendientes?: boolean }) =>
    client.get<any>(`${EA}/statement`, p),
  funcionarios: () => client.get<Funcionario[]>(`${EA}/employees`),
  nuevoFuncionario: (data: { codigo: string; nombre: string; cedula?: string }) => client.post<Funcionario>(`${EA}/employees`, data),
  movimientos: (periodo_ym: string) => client.get<Movimiento[]>(`${EA}/movements`, { periodo_ym, limit: 2000 }),
  alta: (data: Record<string, unknown>) => client.post<any>(`${EA}/movements`, data),
  anular: (id: string, motivo: string) => client.post<any>(`${EA}/movements/${id}/cancel`, { motivo }),
  enviarNovedades: (periodo_ym: string, dryRun: boolean) =>
    client.post<any>(`/v1/sueldok/periods/${periodo_ym}/send-novedades?dry_run=${dryRun}`, {}),
  planilla: (periodo_ym: string) => client.get<any>(`/v1/sueldok/periods/${periodo_ym}/planilla`),
  recibirCierre: (periodo_ym: string, cierre: Record<string, unknown>) =>
    client.post<any>(`/v1/sueldok/periods/${periodo_ym}/receive-closing`, cierre),
}

export interface OrdenPagoPersonal {
  id: string; numero: string; tipo: string; clave: string; medio: string; concepto: string; monto: number; personas: unknown[]
  estado: "registrada" | "pagada" | "anulada"; fecha_pago?: string | null; referencia?: string | null; banco?: string | null
  sueldok_estado: string; sueldok_error?: string | null; motivo_anulacion?: string | null
}
export interface PagosPersonal {
  por_pagar: { tipo: string; clave: string; concepto: string; monto: number }[]; ordenes: OrdenPagoPersonal[]
  ips: { periodo_ym: string; monto: number; vence: string }[]; aviso?: string | null
}
const PP = "/v1/sueldok/pagos"
export const pagosPersonalApi = {
  listar: () => client.get<PagosPersonal>(PP),
  bancos: () => client.get<any[]>("/v1/financial/banks", { company_id: COMPANY_ID }),
  preparar: (tipo: string, clave: string) => client.post<any>(PP, { tipo, clave }),
  pagar: (id: string, data: { bank_account_id?: string; fecha: string; referencia: string }) => client.post<any>(`${PP}/${id}/pagar`, data),
  avisar: (id: string) => client.post<any>(`${PP}/${id}/avisar`, {}),
  anular: (id: string, motivo: string) => client.post<any>(`${PP}/${id}/anular`, { motivo }),
  excel: (o: OrdenPagoPersonal) => downloadAuthenticated(`${PP}/${o.id}/excel`, undefined, `${o.numero}.xlsx`),
}

// Los Decimal llegan como texto desde la API.
const num = (p: any) => {
  for (const k of ["venta_gs", "unidades", "meta_gs", "meta_unidades", "pct_gs", "pct_unidades", "umbral_pct", "pct_equipo_cumplio", "monto_gs", "cantidad_unidades"]) {
    if (p?.[k] != null) p[k] = Number(p[k])
  }
  p?.equipo?.forEach(num)
  return p
}

export const metasApi = {
  listReps: () => client.get<any[]>(`${C}/sales-reps`),
  createRep: (data: unknown) => client.post<any>(`${C}/sales-reps`, data),
  updateRep: (id: string, data: unknown) => client.put<any>(`/v1/sales-reps/${id}`, data),
  getRepProgress: (id: string, periodo_inicio: string, periodo_fin: string) =>
    client.get<any>(`/v1/sales-reps/${id}/progress`, { periodo_inicio, periodo_fin }).then(num),
  getCascadeStatus: (id: string, periodo_inicio: string, periodo_fin: string) =>
    client.get<any>(`/v1/sales-reps/${id}/cascade`, { periodo_inicio, periodo_fin }).then(num),
  suggestTargets: (data: unknown) => client.post<any[]>(`${C}/sales-targets/suggest`, data).then((l) => l.map(num)),
  publishTargets: (data: unknown) => client.post<{ metas_publicadas: number }>(`${C}/sales-targets/publish`, data),
}

export const comisionesApi = {
  base: (periodo_ym: string, dias_mora: number) => client.get<any>("/v1/commissions/monthly-base", { periodo_ym, dias_mora }),
  descargar: (periodo_ym: string, dias_mora: number, porLinea: boolean) =>
    downloadAuthenticated("/v1/commissions/monthly-base", { periodo_ym, dias_mora, fmt: "csv", include_breakdown: porLinea }, `${porLinea ? "ventas_vendedor_linea" : "base_comisiones"}_${periodo_ym}.csv`),
  simular: (periodo_ym: string, dias_mora: number, modo: string, persist: boolean) =>
    client.post<any>(`/v1/commissions/simulate-monthly?${new URLSearchParams({ periodo_ym, dias_mora: String(dias_mora), modo, persist: String(persist) })}`, {}),
  aprobar: (id: string) => client.post<any>(`/v1/commissions/monthly-settlements/${id}/approve`, { aprobacion_dueno_confirmada: true }),
}

export const visitasApi = {
  reporteDiario: (fecha: string) => client.get<any[]>("/v1/inteliforce/reports/daily", { fecha }),
  clientesDelDia: (repId: string, fecha: string) => client.get<any[]>(`/v1/inteliforce/reports/daily/${repId}`, { fecha }),
}

/** Fecha de hoy (yyyy-mm-dd) en America/Asuncion. */
export const hoyPy = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
