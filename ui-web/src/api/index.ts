
export interface CustomerLostDemand {
  id: string
  company_id: string
  producto_nombre: string
  categoria?: string | null
  marca?: string | null
  notas?: string | null
  cliente_nombre?: string | null
  cliente_contacto?: string | null
  cajero_id?: string | null
  cajero_nombre?: string | null
  caja_id?: string | null
  estado: "PENDIENTE" | "EN_EVALUACION" | "COMPRADO" | "DESCARTADO"
  orden_compra_id?: string | null
  created_at: string
  updated_at: string
}

import { getTodayAsuncion } from "../utils/format"

const rawApiUrl = import.meta.env.VITE_API_URL || ""
const isLocalhostOrRelative = !rawApiUrl || rawApiUrl.startsWith("/") || rawApiUrl.includes("intelimarket-ia")
export const API_BASE = isLocalhostOrRelative ? "/api" : rawApiUrl
export const API_ORIGIN = API_BASE.startsWith("http") ? API_BASE.replace(/\/api\/?$/, "") : (typeof window !== "undefined" ? window.location.origin : "")
export const COMPANY_ID = "00000000-0000-0000-0000-000000000010"

/**
 * Ejecuta una promesa con un timeout estricto. Si expira y se proveyó un fallbackValue,
 * devuelve el fallback. Si no, rechaza con Error de timeout.
 */
export function withTimeout<T>(promise: Promise<T>, ms: number, fallbackValue?: T): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      if (fallbackValue !== undefined) {
        resolve(fallbackValue)
      } else {
        reject(new Error(`Timeout tras ${ms}ms sin respuesta del servidor central`))
      }
    }, ms)
    promise
      .then((val) => {
        clearTimeout(timer)
        resolve(val)
      })
      .catch((err) => {
        clearTimeout(timer)
        reject(err)
      })
  })
}

let isRefreshing = false
let refreshPromise: Promise<string | null> | null = null

function notifySessionExpired() {
  if (typeof window !== "undefined" && !localStorage.getItem("station_token")) {
    window.dispatchEvent(new CustomEvent("auth:session-expired"))
  }
}

async function request<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
  let token = localStorage.getItem("access_token") || localStorage.getItem("station_token")
  if (!localStorage.getItem("access_token") && token) {
    try { localStorage.setItem("access_token", token) } catch {}
  }
  const rawEndpoint = endpoint.startsWith("/api") ? endpoint.substring(4) : endpoint
  // Saneamiento estructural anti-redirect 307: remover trailing slash de la ruta base
  const [urlPath, ...queryParts] = rawEndpoint.split("?")
  const sanitizedPath = (urlPath.length > 1 && urlPath.endsWith("/")) ? urlPath.slice(0, -1) : urlPath
  const cleanEndpoint = queryParts.length > 0 ? `${sanitizedPath}?${queryParts.join("?")}` : sanitizedPath

  const isPublicEndpoint =
    cleanEndpoint.startsWith("/v1/auth/login") ||
    cleanEndpoint.startsWith("/v1/auth/pos-staff") ||
    cleanEndpoint.startsWith("/v1/auth/pos-supervisors") ||
    cleanEndpoint.startsWith("/v1/auth/register") ||
    cleanEndpoint.startsWith("/v1/auth/reset-password") ||
    cleanEndpoint.startsWith("/v1/kiosk/") ||
    cleanEndpoint.startsWith("/v1/supermer/butchery/tv-cuts") ||
    cleanEndpoint.startsWith("/v1/ecommerce/catalog") ||
    cleanEndpoint.startsWith("/v1/label-printing/qz-certificate") ||
    cleanEndpoint.startsWith("/health") ||
    cleanEndpoint.startsWith("/uploads/")

  // Si no hay token guardado ni es ruta pública o estación, no saturar la red con 401 garantizados
  if (!token && !isPublicEndpoint && !localStorage.getItem("station_token")) {
    throw new Error("No hay sesión activa. Por favor inicie sesión.")
  }

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string>),
  }
  if (token) headers["Authorization"] = `Bearer ${token}`
  let response: Response
  try {
    response = await fetch(`${API_BASE}${cleanEndpoint}`, { ...options, headers })
  } catch (err: any) {
    if (err?.name === "TypeError" || String(err?.message || "").toLowerCase().includes("failed to fetch")) {
      throw new Error("Error de conexión con el servidor central. Verifique su red local.")
    }
    throw err
  }

  // Manejo de expiración de sesión (401)
  if (response.status === 401 && !cleanEndpoint.includes("/auth/")) {
    const refreshToken = localStorage.getItem("refresh_token")
    if (refreshToken) {
      if (!isRefreshing) {
        isRefreshing = true
        refreshPromise = (async () => {
          try {
            // Sin timeout propio, este fetch hereda el default de nginx
            // (60s) cuando la API esta reiniciando -- y como isRefreshing/
            // refreshPromise son singleton de modulo, ESE fetch colgado
            // bloqueaba cualquier otra peticion autenticada de la caja
            // durante ese minuto entero (verify-supervisor, ventas, etc.),
            // forzando a la cajera a reiniciar la maquina. 6s alcanza de
            // sobra en la LAN local cuando el servidor esta arriba.
            const refreshRes = await withTimeout(
              fetch(`${API_BASE}/v1/auth/refresh`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ refresh_token: refreshToken }),
              }),
              6000,
            )
            if (refreshRes.ok) {
              const refreshData = await refreshRes.json()
              localStorage.setItem("access_token", refreshData.access_token)
              if (refreshData.refresh_token) localStorage.setItem("refresh_token", refreshData.refresh_token)
              return refreshData.access_token as string
            } else if (refreshRes.status === 401 || refreshRes.status === 403) {
              // Solo borrar credenciales ante 401/403 legítimo de sesión vencida
              if (!localStorage.getItem("station_token")) {
                localStorage.removeItem("access_token")
                localStorage.removeItem("refresh_token")
                localStorage.removeItem("user_email")
                notifySessionExpired()
              }
              return null
            } else {
              // 502, 503, 504 o reinicio del backend: conservar credenciales locales
              console.warn(`[API Auth] Servidor central no disponible (${refreshRes.status}). Conservando sesión local offline.`)
              return null
            }
          } catch (e) {
            // Caída de red o reinicio: conservar credenciales locales
            console.warn("[API Auth] Fallo de conexión en refresh. Conservando sesión local offline.", e)
            return null
          } finally {
            isRefreshing = false
          }
        })()
      }

      const newToken = await refreshPromise
      if (newToken) {
        headers["Authorization"] = `Bearer ${newToken}`
        response = await fetch(`${API_BASE}${cleanEndpoint}`, { ...options, headers })
      }
    } else {
      // Estacion de etiquetas: no tiene refresh_token y su credencial dura
      // anios. Borrarla ante un 401 pasajero la deja pidiendo contrasena a
      // alguien que no tiene ninguna. Se reintenta una vez con la credencial
      // guardada y, si tampoco va, se conserva: preferimos un error visible
      // a una estacion inutilizable.
      const estacion = localStorage.getItem("station_token")
      if (estacion) {
        localStorage.setItem("access_token", estacion)
        headers["Authorization"] = `Bearer ${estacion}`
        response = await fetch(`${API_BASE}${cleanEndpoint}`, { ...options, headers })
      } else if (response.status === 401 || response.status === 403) {
        localStorage.removeItem("access_token")
        localStorage.removeItem("refresh_token")
        localStorage.removeItem("user_email")
        notifySessionExpired()
      }
    }
  }

  if (!response.ok) {
    let fallbackDetail = `Error en el servidor (HTTP ${response.status})`
    if (response.status === 502 || response.status === 503 || response.status === 504) {
      fallbackDetail = `El servidor se está reiniciando o no está disponible temporalmente (HTTP ${response.status}). Por favor reintente en unos segundos.`
    }
    const error = await response.json().catch(() => ({ detail: fallbackDetail }))
    const detailMsg = Array.isArray(error.detail)
      ? error.detail
          .map((d: any) => {
            const loc = Array.isArray(d.loc) ? d.loc.filter((x: any) => x !== "body").join(".") : ""
            const msg = d.msg || d.type || "Error de validación"
            return loc ? `${loc}: ${msg}` : msg
          })
          .join(", ")
      : typeof error.detail === "string"
      ? error.detail
      : typeof error.message === "string"
      ? error.message
      : JSON.stringify(error.detail || error)
    const errObj = new Error(detailMsg || `HTTP ${response.status}`) as Error & { status?: number }
    errObj.status = response.status
    throw errObj
  }
  if (response.status === 204) return undefined as T
  return response.json()
}

// No fija Content-Type -- con body FormData, fetch tiene que poner el
// boundary del multipart solo. request() de arriba fuerza siempre
// "application/json" salvo que el caller lo pise, lo cual rompe cualquier
// subida de archivo real que pase por ahi (ver migration.preview/import,
// que tienen el mismo problema sin usar).
async function requestMultipart<T>(endpoint: string, formData: FormData): Promise<T> {
  const token = localStorage.getItem("access_token")
  const headers: Record<string, string> = {}
  if (token) headers["Authorization"] = `Bearer ${token}`
  const cleanEndpoint = endpoint.startsWith("/api") ? endpoint.substring(4) : endpoint
  const response = await fetch(`${API_BASE}${cleanEndpoint}`, { method: "POST", headers, body: formData })
  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: "Error desconocido" }))
    throw new Error(error.detail || `HTTP ${response.status}`)
  }
  return response.json()
}

export const client = {
  get: <T>(endpoint: string, params?: Record<string, string | boolean | number | undefined>) => {
    const url = params ? `${endpoint}?${new URLSearchParams(Object.entries(params).filter(([_, v]) => v !== undefined) as [string, string][])}` : endpoint
    return request<T>(url)
  },
  post: <T>(endpoint: string, data?: unknown, options?: RequestInit) =>
    request<T>(endpoint, { method: "POST", body: data !== undefined ? JSON.stringify(data) : undefined, ...options }),
  put: <T>(endpoint: string, data?: unknown) => request<T>(endpoint, { method: "PUT", body: JSON.stringify(data) }),
  patch: <T>(endpoint: string, data?: unknown) => request<T>(endpoint, { method: "PATCH", body: JSON.stringify(data) }),
  delete: <T>(endpoint: string) => request<T>(endpoint, { method: "DELETE" }),
}

export async function downloadAuthenticated(path: string, params: Record<string, any> | undefined, filename: string) {
  const token = localStorage.getItem("access_token")
  const normalizedPath = path.startsWith("/api") ? path.substring(4) : path
  const cleanPath = normalizedPath.startsWith("/") ? normalizedPath : `/${normalizedPath}`
  const qs = params ? new URLSearchParams(Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "").map(([k, v]) => [k, String(v)]))).toString() : ""
  const sep = cleanPath.includes("?") ? "&" : "?"
  const url = `${API_BASE}${cleanPath}${qs ? `${sep}${qs}` : ""}`
  let res: Response
  try {
    res = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
  } catch (err: any) {
    if (err?.name === "TypeError" || String(err?.message || "").toLowerCase().includes("failed to fetch")) {
      throw new Error("Error de conexión con el servidor central al descargar el archivo. Verifique su red local.")
    }
    throw err
  }
  if (!res.ok) throw new Error(`No se pudo descargar el archivo (${res.status})`)
  const blob = await res.blob()
  const isPdf = filename.toLowerCase().endsWith(".pdf")
  const fileBlob = new Blob([blob], { type: isPdf ? "application/pdf" : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" })
  const blobUrl = URL.createObjectURL(fileBlob)
  const a = document.createElement("a")
  a.href = blobUrl
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  setTimeout(() => URL.revokeObjectURL(blobUrl), 20000)
}

export async function downloadAuthenticatedPost(path: string, body: any, filename: string) {
  const token = localStorage.getItem("access_token")
  const normalizedPath = path.startsWith("/api") ? path.substring(4) : path
  const cleanPath = normalizedPath.startsWith("/") ? normalizedPath : `/${normalizedPath}`
  const url = `${API_BASE}${cleanPath}`
  let res: Response
  try {
    res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {})
      },
      body: JSON.stringify(body)
    })
  } catch (err: any) {
    if (err?.name === "TypeError" || String(err?.message || "").toLowerCase().includes("failed to fetch")) {
      throw new Error("Error de conexión con el servidor central al descargar el archivo. Verifique su red local.")
    }
    throw err
  }
  if (!res.ok) {
    let errorDetail = `No se pudo generar el archivo (${res.status})`
    try {
      const errJson = await res.json()
      if (errJson && errJson.detail) {
        if (typeof errJson.detail === "string") {
          errorDetail = `${errJson.detail} (${res.status})`
        } else if (Array.isArray(errJson.detail)) {
          errorDetail = errJson.detail.map((d: any) => `${d.loc?.slice(1).join(".") || ""}: ${d.msg}`).join("; ")
        }
      }
    } catch {
      // Ignorar fallo de parseo JSON
    }
    throw new Error(errorDetail)
  }
  const blob = await res.blob()
  const fileBlob = new Blob([blob], { type: "application/pdf" })
  const blobUrl = URL.createObjectURL(fileBlob)
  const a = document.createElement("a")
  a.href = blobUrl
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  setTimeout(() => URL.revokeObjectURL(blobUrl), 20000)
}

export interface Representative {
  id: string
  company_id: string
  nombre: string
  contacto?: string
  telefono?: string
  activo: boolean
  supplier_ids?: string[]
}

export interface ProductSection {
  id: string
  company_id: string
  nombre: string
  orden: number
  activo: boolean
}

export interface ProductBrand {
  id: string
  company_id: string
  nombre: string
  representative_id?: string
  activo: boolean
  representative?: Representative
}

export interface Product { id: string; sku: string; nombre: string; descripcion?: string | null; categoria_id?: string | null; supplier_id?: string | null; supplier_nombre?: string | null; proveedor_oficial_id?: string | null; proveedor_oficial_nombre?: string | null; ultimo_proveedor_id?: string | null; ultimo_proveedor_nombre?: string | null; representative_id?: string | null; brand_id?: string | null; tipo_variante?: string | null; section_id?: string | null; representative_nombre?: string; brand_nombre?: string; fecha_ultima_compra?: string; codigo_barra?: string; unidad_medida?: string; tipo?: string; tipo_producto?: "producto" | "materia_prima" | "insumo" | "servicio"; modalidad_abastecimiento?: "propio" | "consignacion"; tipo_venta?: string; iva_tasa?: number; stock_minimo?: number; stock_maximo?: number; stock_actual?: number; stock_disponible?: number; peso_kg?: number; plu_balanza?: number | null; es_pesable?: boolean; tiene_vencimiento?: boolean; tiene_lotes?: boolean; imagen_url?: string | null; precio_venta?: number; precio_regular?: number; precio_promo?: number; en_promocion?: boolean; promocion_id?: string | null; promocion_nombre?: string | null; promo_dias_semana?: number[] | null; promo_valido_hasta?: string | null; promo_horario_desde?: string | null; promo_horario_hasta?: string | null; precio_mayorista?: number | null; precio_mayorista_min_qty?: number | null; precio_promedio_real?: number | null; costo_promedio?: number; ultimo_costo?: number; costo_landed?: number; costo_unitario?: number; precio_costo?: number; activo?: boolean; created_at?: string; updated_at?: string; precio?: number; categoria?: Category; stock?: number }
export interface Category { id: string; nombre: string; codigo?: string; parent_id?: string; section_id?: string | null; company_id?: string; activo?: boolean; created_at?: string }
export interface Customer { id: string; nombre: string; email?: string; telefono?: string; ruc?: string; extra_club_numero?: string | null; empresa_vinculada_nombre?: string | null; empresa_vinculada_ruc?: string | null; razon_social?: string; nombre_fantasia?: string | null; ci?: string; direccion?: string; ciudad?: string; departamento?: string | null; condicion_iva?: string | null; pago_default?: string | null; contacto?: string | null; tipo?: string; tipo_persona?: string; activo?: boolean; es_agente_retencion?: boolean; regimen_retencion?: string; porcentaje_retencion_iva?: number; saldo_pendiente?: number; saldo_deuda?: number; limite_credito?: number; credito_limite?: number; credito_usado?: number; created_at?: string; updated_at?: string }
export interface Sale { id: string; company_id?: string; customer_id?: string; customer?: Customer; customer_nombre?: string; customer_doc?: string; customer_extra_club?: string; user_id?: string; user?: any; cajero_nombre?: string; caja_nombre?: string; items?: SaleItem[]; total?: number; subtotal?: number; total_iva?: number; estado?: string; condicion?: string; forma_pago?: string; tipo_comprobante?: string; fecha?: string; session_id?: string; caja_session_id?: string; usuario_id?: string; observaciones?: string; numero?: string; numero_interno?: string; recibo_html?: string; recibo_escpos_b64?: string; total_pagado?: number; saldo?: number; iva_10?: number; iva_5?: number; descuento_total?: number; sifen_estado?: string; cdc?: string; created_at?: string }
export interface SaleItem { id?: string; sale_id?: string; product_id?: string; producto?: Product; product?: Product; descripcion?: string; cantidad?: number; cantidad_devuelta?: number; cantidad_disponible?: number; precio_unitario?: number; subtotal?: number; iva_tasa?: number; iva_monto?: number; total?: number; descuento?: number }
export interface PaymentMethod { id: string; nombre: string; codigo?: string; tipo?: string; moneda?: string; activo?: boolean; permite_parcial?: boolean; requiere_autorizacion?: boolean; created_at?: string }
export interface Payment { id: string; sale_id?: string; metodo_pago_id?: string; payment_method_id?: string; metodo_pago?: PaymentMethod; tipo?: string; monto?: number; moneda?: string; referencia?: string; estado?: string; fecha?: string; created_at?: string }

export interface SmartReplenishmentItem {
  product_id: string
  nombre: string
  sku?: string | null
  codigo_barra?: string | null
  unidad_medida: string
  categoria_id?: string | null
  categoria_nombre?: string | null
  stock_actual: number
  stock_en_transito: number
  ventas_periodo: number
  ventas_mes_actual?: number
  ventas_mes_1?: number
  ventas_mes_2?: number
  ventas_mes_3?: number
  ventas_mes_4?: number
  costo_promedio?: number
  ultimo_costo?: number
  precio_venta?: number
  precio_mayorista?: number | null
  precio_mayorista_min_qty?: number | null
  variacion_costo_pct?: number
  pulso_tendencia?: "acelerando" | "estable" | "desacelerando"
  tiene_promocion_detectada?: boolean
  promocion_info?: string | null
  proveedor_oficial_id?: string | null
  proveedor_oficial_nombre?: string | null
  ultimo_proveedor_id?: string | null
  ultimo_proveedor_nombre?: string | null
  demanda_diaria_base: number
  multiplicador_estacional: number
  demanda_diaria_ajustada: number
  dias_stock_restantes: number
  autonomia_estado: "critico" | "bajo" | "optimo" | "sobrestock"
  stock_seguridad?: number
  punto_reorden?: number
  target_stock?: number
  cantidad_sugerida: number
  costo_unitario_estimado: number
  subtotal_estimado: number
  iva_tasa: number
  explicacion_ia: string
  generada_automaticamente?: boolean
  activo?: boolean
}

export interface SmartReplenishmentResponse {
  total_evaluados: number
  total_quiebres: number
  total_bajos: number
  total_sugeridos: number
  monto_total_estimado: number
  meses_labels?: string[]
  mes_actual_label?: string
  items: SmartReplenishmentItem[]
}

export interface Warehouse {
  id: string
  codigo?: string
  nombre: string
  usuario_registro?: string
  direccion?: string
  ciudad?: string
  tipo?: string
  responsable?: string | null
  descripcion?: string | null
  parent_id?: string | null
  parent_nombre?: string | null
  subdepositos_count?: number
  activo?: boolean
  company_id?: string
  created_at?: string
}
export interface StockItem { id?: string; product_id?: string; producto?: Product; product?: Product; nombre?: string; sku?: string; warehouse_id?: string; warehouse?: Warehouse; cantidad?: number; cantidad_reservada?: number; cantidad_disponible?: number; stock_minimo?: number; stock_maximo?: number; costo_promedio?: number; ultimo_costo?: number; costo_unitario?: number; lote?: string; fecha_vencimiento?: string; created_at?: string }
export interface Company { id: string; nombre?: string; nombre_fantasia?: string; ruc?: string; razon_social?: string; direccion?: string; ciudad?: string; departamento?: string; telefono?: string; email?: string; logo_url?: string; activo?: boolean; config?: Record<string, unknown>; iva_condition?: string; regimen_tributario?: string; created_at?: string; updated_at?: string }
export interface CashRegister { id: string; nombre: string; codigo?: string; tipo?: string; branch_id?: string; sucursal_id?: string; warehouse_id?: string; activo?: boolean; cash_drop_threshold?: number | null; diferencia_maxima_tolerada?: number | null; created_at?: string }
export interface CashHandoff { id: string; session_id: string; register_nombre: string | null; entregado_por_nombre: string | null; recibido_por_nombre?: string | null; monto_pyg: number; monto_usd: number; monto_brl: number; monto_confirmado_pyg?: number | null; monto_confirmado_usd?: number | null; monto_confirmado_brl?: number | null; discrepancia_confirmacion?: boolean; requiere_revision: boolean; estado: string; created_at: string; fecha_confirmacion?: string | null }
export interface KioskPriceTier { min_qty: number; max_qty: number | null; precio_unitario: number; moneda: string }
export interface KioskPackInfo { etiqueta: string; unidades_por_paquete: number; precio_pack: number }
export interface KioskProductLookup { id: string; nombre: string; sku?: string | null; codigo_barra?: string | null; precio_venta: number; imagen_url?: string | null; categoria_nombre?: string | null; tipo_venta?: string | null; escalas: KioskPriceTier[]; packs: KioskPackInfo[]; pack_escaneado?: KioskPackInfo | null; escaneado_como_pack?: string | null; en_promocion?: boolean; badge_promo?: string; ahorro_unitario?: number; ahorro_porcentaje?: number; precio_regular?: number; limite_por_compra?: number; mensaje_dias?: string; promocion_nombre?: string | null; valido_hasta?: string | null; es_pesable?: boolean; peso_leido_kg?: number | null; importe_etiqueta_gs?: number | null; plu_balanza?: number | null }
export interface KioskBanner { id: string; company_id: string; titulo: string; subtitulo?: string | null; etiqueta?: string | null; descuento_texto?: string | null; color?: string | null; imagen_url?: string | null; orden: number; activo: boolean; fecha_inicio?: string | null; fecha_fin?: string | null; created_at: string; updated_at?: string | null }
export interface VaultEntry { id: string; origen: string; monto_pyg: number; monto_usd: number; monto_brl: number; estado: string; bank_transaction_id?: string | null; created_at: string; fecha_deposito?: string | null }
export interface VaultDashboard { saldo_en_boveda_pyg: number; saldo_en_boveda_usd: number; saldo_en_boveda_brl: number; entradas_en_boveda: number; entregas_pendientes: number; entregas_pendientes_detalle: CashHandoff[]; retiros_pendientes: number; retiros_pendientes_detalle: any[]; movimientos_recientes: VaultEntry[] }
export interface CashierFundAssignmentItem { id: string; user_id: string; cajero_nombre: string; monto_pyg: number; monto_brl: number; monto_usd: number; estado: string; fecha_asignacion?: string | null; asignado_por?: string | null; observaciones?: string | null; created_at?: string | null }
export interface VaultPettyFundData { id: string; company_id: string; nombre: string; monto_objetivo_pyg: number; saldo_actual_pyg: number; monto_objetivo_brl: number; saldo_actual_brl: number; activo: boolean; updated_at?: string | null }
export interface VaultPettyFundAuditItem { id: string; fecha: string | null; auditado_por_nombre?: string | null; monto_esperado_pyg: number; monto_contado_pyg: number; diferencia_pyg: number; resultado: string; desglose?: any; observaciones?: string | null }
export interface CashSurpriseAuditItem { id: string; session_id: string; fecha: string | null; cajero_nombre: string; auditor_nombre: string; monto_esperado_pyg: number; monto_contado_pyg: number; diferencia_pyg: number; monto_esperado_brl: number; monto_contado_brl: number; diferencia_brl: number; resultado: string; desglose?: any; observaciones?: string | null }
export interface CashSession { id: string; caja_id?: string; caja?: CashRegister; cash_register?: CashRegister; usuario_id?: string; fecha_apertura?: string; fecha_cierre?: string; monto_apertura?: number; monto_cierre?: number; total_ventas?: number; total_retiros?: number; total_ingresos?: number; estado?: string; observaciones?: string; created_at?: string }
export interface Branch { id: string; nombre: string; codigo: string; direccion?: string; ciudad?: string; departamento?: string; telefono?: string; email?: string; ruc?: string; punto_emision?: string | number; activo?: boolean; company_id?: string; created_at?: string; updated_at?: string }
export interface CreditAccount { id: string; customer_id?: string; customer?: Customer; customer_nombre?: string; customer_ruc?: string; empresa_vinculada_nombre?: string; saldo?: number; limite_credito?: number; saldo_utilizado?: number; saldo_disponible?: number; porcentaje_uso?: number; estado?: string; activo?: boolean; dias_mora_max?: number; en_mora?: boolean; created_at?: string; updated_at?: string }
export interface CreditMovement { id: string; credit_account_id?: string; tipo?: string; fuente?: string; monto?: number; saldo_anterior?: number; saldo_nuevo?: number; referencia?: string; observaciones?: string; sale_id?: string; fecha?: string; created_at?: string; estado?: string | null; saldo_pendiente?: number | null; dias_mora?: number | null }
export interface MoraConfig { activo: boolean; porcentaje_mensual: number; dias_gracia: number }
export interface MoraPreviewItem { credit_account_id: string; customer_id: string; customer_nombre?: string; empresa_vinculada_nombre?: string; documentos_afectados: number; recargo_total: number }
export interface MoraPreviewResponse { config: MoraConfig; items: MoraPreviewItem[]; total_recargo: number }
export interface WriteoffRequest { id: string; accounts_receivable_id: string; customer_id: string; customer_nombre?: string; empresa_vinculada_nombre?: string; numero_documento?: string; monto: number; motivo: string; estado: string; aprobado_gerente_id?: string | null; aprobado_finanzas_id?: string | null; created_at: string }
export interface DunningConfig { activo: boolean; buckets_dias: number[]; mensaje_template: string }
export interface DunningPreviewItem { customer_id: string; customer_nombre?: string; empresa_vinculada_nombre?: string; telefono?: string; monto_total: number; dias_mora: number; bucket_dias: number; documentos_count: number }
export interface DunningPreviewResponse { config: DunningConfig; items: DunningPreviewItem[] }
export interface CustomerAdvance { id: string; company_id: string; customer_id: string; customer_nombre?: string | null; monto_total: number; monto_disponible: number; moneda: string; forma_pago?: string | null; referencia?: string | null; fecha: string; observaciones?: string | null; created_at: string }
export interface Delivery { id: string; company_id?: string; sale_id?: string; customer_id?: string; customer?: Customer; driver_id?: string; driver?: Driver; driver_name?: string; vehicle_id?: string; direccion_entrega?: string; coordenadas?: string; estado?: string; fecha_programada?: string; fecha_salida?: string; fecha_entrega?: string; observaciones?: string; created_at?: string }
export interface Driver { id: string; company_id?: string; nombre: string; telefono?: string; email?: string; licencia_numero?: string; estado?: string; activo?: boolean; created_at?: string }
export interface Vehicle { id: string; company_id?: string; patente?: string; marca?: string; modelo?: string; tipo?: string; capacidad_kg?: number; activo?: boolean; created_at?: string }
export interface Route { id: string; company_id?: string; nombre?: string; fecha?: string; driver_id?: string; driver_name?: string; vehicle_id?: string; estado?: string; distancia_km?: number; duracion_estimada_min?: number; total_stops?: number; completed_stops?: number; total_deliveries?: number; completed_deliveries?: number; observaciones?: string; created_at?: string; updated_at?: string }
export interface Notification { id: string; tenant_id?: string; user_id?: string; title?: string; body?: string; tipo?: string; link?: string | null; leida?: boolean; created_at?: string }
export interface NotificationTemplate { id: string; nombre?: string; tipo?: string; subject?: string; body?: string; variables?: string[]; activo?: boolean; created_at?: string }
export interface UserNotificationPreference { id: string; user_id?: string; tipo?: string; email?: boolean; push?: boolean; in_app?: boolean; activo?: boolean; created_at?: string }
export interface Lead { id: string; tenant_id?: string; company_id?: string; nombre?: string; email?: string; telefono?: string; empresa?: string; fuente?: string; origen?: string; estado?: string; valor_estimado?: number; puntaje?: number; probabilidad?: number; fecha_cierre_estimada?: string; notas?: string; asignado_a?: string; activo?: boolean; created_at?: string; updated_at?: string }
export interface Oportunidad { id: string; tenant_id?: string; company_id?: string; lead_id?: string; lead?: Lead; nombre?: string; etapa?: string; valor?: number; monto_estimado?: number; probabilidad?: number; cliente_nombre?: string; fecha_cierre?: string; fecha_cierre_estimada?: string; notas?: string; activo?: boolean; created_at?: string; updated_at?: string }
export interface Actividad { id: string; tenant_id?: string; company_id?: string; oportunidad_id?: string; lead_id?: string; oportunidad?: Oportunidad; tipo?: string; titulo?: string; descripcion?: string; fecha?: string; hora?: string; duracion_min?: number; fecha_vencimiento?: string; completada?: boolean; fecha_completada?: string; asignado_a?: string; created_at?: string; updated_at?: string }
export interface LeadStats { total?: number; nuevo?: number; nuevos?: number; contactado?: number; contactados?: number; cualificado?: number; cualificados?: number; convertido?: number; convertidos?: number; descartado?: number; descartados?: number; avg_puntaje?: number }
export interface PipelineStats { total?: number; total_valor?: number; by_etapa?: Record<string, any>; por_etapa?: Record<string, any> }
export interface ActivityStats { total?: number; completadas?: number; pendientes?: number; by_tipo?: Record<string, number>; por_tipo?: Record<string, number> }
export interface Permission { id: string; name?: string; description?: string | null; module?: string; action?: string; created_at?: string }
export interface Role { id: string; name?: string; description?: string | null; is_system?: boolean; is_default?: boolean; created_at?: string; permissions?: Permission[] }
// Shape real de GET /rbac/users/{id}/roles -- distinto de Role (no trae description/permissions,
// trae role_id/role_name porque es la fila de la tabla puente rbac_user_roles, no el rol en si)
export interface UserRoleAssignment { user_id: string; tenant_id: string; role_id: string; role_name: string; created_at: string }
export interface TenantUser { id: string; email: string; nombre: string; telefono?: string | null; rol: string; activo: boolean; is_superadmin: boolean; foto_url?: string | null; last_login?: string | null; created_at: string; tenant_rol: string; role_names: string[] }
export interface PurchaseOrder { id: string; company_id?: string; supplier_id?: string; supplier?: Supplier; numero?: string; fecha?: string; fecha_entrega?: string; estado?: string; subtotal?: number; total_iva?: number; total?: number; moneda?: string; tipo_cambio?: number; fecha_entrega_estimada?: string | null; prioridad?: string; condiciones_pago?: string; created_by_name?: string; user_id?: string; descuento_total?: number; iva_10?: number; iva_5?: number; observaciones?: string | null; items?: PurchaseOrderItem[]; aprobado_por?: string | null; fecha_aprobacion?: string | null; rechazado_motivo?: string | null; created_at?: string; updated_at?: string }

export interface MonthlyPurchaseThreshold {
  company_id: string
  mes_anterior_label: string
  mes_actual_label: string
  ventas_mes_anterior: number
  porcentaje_umbral: number
  umbral_compras: number
  compras_mes_actual: number
  disponible: number
  porcentaje_consumido: number
  excedido: boolean
}
export interface PurchaseRequisitionItem { id: string; requisition_id: string; product_id: string; variant_id?: string | null; descripcion?: string | null; cantidad_solicitada: number; cantidad_aprobada?: number | null; precio_estimado?: number | null; total_estimado?: number | null; observaciones?: string | null; created_at: string }
export interface PurchaseRequisition { id: string; company_id: string; numero: string; fecha: string; fecha_necesidad?: string | null; departamento?: string | null; solicitante_id?: string | null; solicitante_nombre?: string | null; estado: string; prioridad?: string | null; moneda?: string | null; subtotal?: number | null; total?: number | null; motivo?: string | null; observaciones?: string | null; aprobado_por?: string | null; fecha_aprobacion?: string | null; rechazado_motivo?: string | null; purchase_order_id?: string | null; user_id?: string | null; created_at: string; items?: PurchaseRequisitionItem[] }
export interface PurchaseOrderItem { id?: string; orden_id?: string; producto_id?: string; producto?: Product; sku?: string | null; codigo_barra?: string | null; unidad_medida?: string | null; cantidad?: number; precio_unitario?: number; subtotal?: number; iva_tasa?: number; recibido?: number; pendiente?: number; created_at?: string }
export interface PurchaseRfqItem { id: string; rfq_id: string; product_id: string; variant_id?: string | null; descripcion?: string | null; cantidad_solicitada: number; created_at: string }
export interface PurchaseRfqResponseItem { id: string; response_id: string; rfq_item_id: string; product_id: string; precio_unitario: number; plazo_entrega_dias?: number | null; created_at: string }
export interface PurchaseRfqResponse { id: string; rfq_id: string; supplier_id: string; estado: string; fecha_respuesta?: string | null; plazo_entrega_dias?: number | null; observaciones?: string | null; supplier?: Supplier; items: PurchaseRfqResponseItem[]; total_cotizado?: number | null; created_at: string }
export interface PurchaseRfq { id: string; company_id: string; requisition_id?: string | null; numero: string; fecha: string; fecha_limite?: string | null; estado: string; motivo?: string | null; observaciones?: string | null; ganador_supplier_id?: string | null; purchase_order_id?: string | null; created_at: string }
export interface PurchaseRfqWithDetail extends PurchaseRfq { items: PurchaseRfqItem[]; responses: PurchaseRfqResponse[] }
export interface PurchaseBudget { id: string; company_id: string; nombre: string; anio: number; mes?: number | null; tipo?: string | null; moneda?: string | null; monto_presupuestado: number; monto_ejecutado?: number | null; monto_disponible?: number | null; categoria_id?: string | null; departamento?: string | null; activo: boolean; observaciones?: string | null; user_id?: string | null; created_at?: string; updated_at?: string }
export interface PurchaseBudgetConsumption { budget_id: string; nombre: string; anio: number; mes?: number | null; monto_presupuestado: number; monto_ejecutado: number; monto_disponible: number; porcentaje_ejecutado: number }
export interface PurchaseReceipt { id: string; company_id?: string; purchase_order_id?: string | null; orden?: PurchaseOrder; supplier_id?: string; supplier?: Supplier; warehouse_id?: string; numero?: string; fecha?: string; estado?: string; proveedor_ref?: string | null; tipo_recepcion?: 'compra_directa' | 'consignacion_remision'; numero_remision?: string | null; total?: number; total_brl?: number; tipo_cambio?: number; total_factura_impreso?: number; user_id?: string | null; user_name?: string | null; observaciones?: string | null; requiere_revision?: boolean; motivo_revision?: string | null; items?: PurchaseReceiptItem[]; created_at?: string; updated_at?: string }
export interface PurchaseReceiptItem { id?: string; receipt_id?: string; product_id?: string; producto?: Product; variant_id?: string | null; cantidad_ordenada?: number | null; cantidad_recibida?: number; precio_unitario?: number; costo_unitario?: number; total?: number; batch_id?: string | null; cantidad_rechazada?: number | null; motivo_rechazo?: string | null; created_at?: string }

export interface ConsignmentSettlementItemPreview {
  product_id: string
  product_sku: string
  product_nombre: string
  stock_actual: number
  entradas_remision: number
  ventas_pos: number
  devoluciones_rtv: number
  unidades_a_liquidar: number
  costo_unitario: number
  precio_venta: number
  total_costo: number
  total_venta: number
  margen_ganancia: number
}

export interface ConsignmentSettlementPreview {
  supplier_id: string
  supplier_nombre: string
  supplier_ruc?: string | null
  fecha_desde: string
  fecha_hasta: string
  items: ConsignmentSettlementItemPreview[]
  total_unidades_recibidas: number
  total_unidades_vendidas: number
  total_unidades_devueltas: number
  total_unidades_liquidadas: number
  total_costo_liquidado: number
  total_recaudado_pos: number
  margen_ganancia: number
}

export interface ConsignmentSettlementItem {
  id: string
  settlement_id?: string
  product_id: string
  product_nombre?: string
  product_sku?: string
  stock_inicial: number
  cantidad_recibida: number
  cantidad_vendida: number
  cantidad_devuelta: number
  stock_final_teorico: number
  stock_fisico_remanente: number
  diferencia_merma: number
  unidades_a_liquidar: number
  costo_unitario: number
  precio_venta_promedio: number
  total_costo: number
  total_venta: number
  margen_ganancia: number
  created_at?: string
}

export interface ConsignmentSettlement {
  id: string
  company_id: string
  supplier_id: string
  supplier_nombre?: string
  numero: string
  fecha_desde: string
  fecha_hasta: string
  estado: string
  total_unidades_recibidas: number
  total_unidades_vendidas: number
  total_unidades_devueltas: number
  total_unidades_liquidadas: number
  total_costo_liquidado: number
  total_recaudado_pos: number
  margen_ganancia: number
  supplier_invoice_id?: string | null
  numero_factura_proveedor?: string | null
  observaciones?: string | null
  liquidado_por?: string | null
  fecha_liquidacion?: string | null
  created_at: string
  updated_at: string
  items?: ConsignmentSettlementItem[]
}


export interface SmartReplenishmentRequest {
  company_id?: string
  supplier_id?: string
  categoria_id?: string
  dias_cobertura?: number
  lead_time_dias?: number
  dias_historial_ventas?: number
  factor_fin_semana?: boolean
  factor_fin_mes?: boolean
  factor_clima?: "normal" | "calor" | "frio" | "lluvia"
  factor_evento?: "normal" | "feriado" | "semana_santa" | "fin_de_ano"
  solo_quiebre_o_bajo?: boolean
  search?: string
  limit?: number
}

export interface FinanceAgentRun { id: string; company_id: string; started_at: string; finished_at?: string; model?: string; status: string; diagnostico?: string; error_message?: string }
export interface FinanceRecommendation { id: string; company_id: string; run_id: string; tipo: string; titulo: string; descripcion: string; entidad_relacionada?: string; monto_relacionado?: string; requested_by: string; approved_by?: string; status: string; comments?: string; created_at: string; updated_at: string }
export interface SalesAgentRun { id: string; company_id: string; started_at: string; finished_at?: string; model?: string; status: string; diagnostico?: string; error_message?: string }
export interface SalesRecommendation { id: string; company_id: string; run_id: string; tipo: string; titulo: string; descripcion: string; entidad_relacionada?: string; monto_relacionado?: string; requested_by: string; approved_by?: string; status: string; comments?: string; created_at: string; updated_at: string }
export interface Supplier {
  id: string
  company_id?: string
  ruc?: string
  ci?: string
  razon_social?: string
  nombre?: string
  nombre_fantasia?: string
  tipo_persona?: string
  tipo_provision?: "bienes" | "servicios" | "mixto" | string
  total_productos?: number
  rubro?: string
  pais?: string
  limite_credito?: number
  dia_visita?: string
  frecuencia_entrega?: string
  condicion_iva?: string
  direccion?: string
  ciudad?: string
  telefono?: string
  email?: string
  contacto?: string
  contacto_nombre?: string
  contacto_telefono?: string
  contacto_email?: string
  plazo_pago_dias?: number
  plazo_credito_factura_dias?: number
  plazo_credito_cheque_dias?: number
  formas_pago_acordadas?: string[]
  acuerdo_pago_tipo?: string
  acuerdo_pago_notas?: string
  plazo_entrega_promedio?: number
  rating?: number
  tipo?: string
  tipo_proveedor?: string
  grupo?: string
  categoria_ids?: string[]
  moneda_default?: string
  banco?: string
  cuenta_bancaria?: string
  titular_cuenta_bancaria?: string
  tipo_cuenta_bancaria?: string
  identificacion_bancaria?: string
  tipo_contribuyente?: string
  retencion_irp?: boolean
  retencion_iva?: boolean
  porcentaje_retencion_iva?: number
  agente_retencion?: boolean
  notas?: string
  activo?: boolean
  created_at?: string
  updated_at?: string
}
export interface Quote { id: string; company_id?: string; customer_id?: string; customer?: Customer; numero?: string; fecha?: string; fecha_vencimiento?: string; valido_hasta?: string; estado?: string; subtotal?: number; total_iva?: number; total?: number; moneda?: string; observaciones?: string; condiciones_pago?: string; descuento_total?: number; iva_10?: number; iva_5?: number; sale_id?: string; items?: QuoteItem[]; created_at?: string; updated_at?: string }
export interface QuoteItem { id?: string; cotizacion_id?: string; producto_id?: string; producto?: Product; product?: Product; cantidad?: number; precio_unitario?: number; subtotal?: number; iva_tasa?: number; descuento?: number; total?: number; descripcion?: string; created_at?: string }
export interface Discount { id: string; company_id?: string; nombre?: string; descripcion?: string; tipo?: string; valor?: number; aplica_a?: string; monto_minimo?: number; monto_maximo?: number; cantidad_minima?: number; fecha_inicio?: string; fecha_fin?: string; producto_ids?: string[]; categoria_ids?: string[]; cliente_ids?: string[]; activo?: boolean; created_at?: string; updated_at?: string }
export interface CommissionRule { id: string; company_id?: string; nombre: string; tipo: string; porcentaje?: number; monto_fijo?: number | null; vendedor_id?: string; vendedor_nombre?: string; aplica_a?: string; producto_ids?: string[]; categoria_ids?: string[]; monto_minimo?: number; monto_maximo?: number; valido_desde?: string; valido_hasta?: string; activo?: boolean; created_at?: string; updated_at?: string }
export interface SalesCommission { id: string; company_id?: string; vendedor_id?: string; vendedor_nombre?: string; vendedor?: Customer; sale_id?: string; sale_numero?: string; venta_id?: string; venta?: Sale; regla_id?: string; rule_id?: string; rule_nombre?: string; regla?: CommissionRule; tipo_origen?: string; section_id?: string; section_nombre?: string; product_id?: string; product_nombre?: string; periodo?: string; cantidad?: number; monto_venta?: number; porcentaje?: number; comision?: number; monto_comision?: number; base_calculo?: number; estado?: string; fecha_pago?: string; notas?: string; created_at?: string; updated_at?: string }
export interface SectionScaleItem { min_cumplimiento_pct: number; porcentaje_comision: number }
export interface SectionMemberInfo { user_id: string; nombre?: string; rol_en_seccion: string; porcentaje_reparto: number; monto_estimado?: number }
export interface SectionTrackingRow { section_id: string; section_nombre: string; configurado: boolean; activo: boolean; meta_venta: number; meta_rentabilidad_pct: number; escalas: SectionScaleItem[]; venta_neta: number; costo_total: number; utilidad_bruta: number; rentabilidad_pct: number; tickets: number; cumplimiento_venta_pct: number; cumplimiento_rentabilidad: boolean; tramo_comision_pct: number; comision_total_estimada: number; members: SectionMemberInfo[]; ya_calculada: boolean; estado_liquidacion?: string | null }
export interface CashierProductSummary { vendedor_id: string | null; cajera_nombre: string; product_id: string | null; producto_nombre: string; rule_id: string | null; monto_fijo_actual: number; unidades: number; tickets: number; total_comision: number; pendiente_pago: number }
export interface Return { id: string; company_id?: string; sale_id?: string; sale?: Sale; customer_id?: string; customer?: Customer; numero?: string; sale_numero?: string; nota_credito_numero?: string; nota_credito_error?: string; fecha?: string; estado?: string; motivo?: string; motivo_detalle?: string; observaciones?: string; aprobado_por?: string; subtotal?: number; total_iva?: number; total?: number; items?: ReturnItem[]; created_at?: string; updated_at?: string }
export interface ReturnItem { id?: string; devolucion_id?: string; producto_id?: string; producto?: Product; cantidad?: number; precio_unitario?: number; subtotal?: number; iva_tasa?: number; motivo?: string; estado?: string; condicion?: string; descripcion?: string; total?: number; created_at?: string }
export interface SalesOrder {
  id: string
  company_id?: string
  customer_id?: string
  customer?: Customer
  customer_nombre?: string | null
  customer_doc?: string | null
  customer_telefono?: string | null
  numero?: string
  fecha?: string
  fecha_entrega?: string
  estado?: string
  prioridad?: string
  subtotal?: number
  total_iva?: number
  total?: number
  observaciones?: string
  condicion?: string
  moneda?: string
  iva_10?: number
  iva_5?: number
  descuento_total?: number
  fecha_entrega_solicitada?: string
  fecha_entrega_estimada?: string
  direccion_entrega?: string
  canal_origen?: string | null
  modalidad_entrega?: string | null
  costo_delivery?: number | null
  payment_status?: string | null
  payment_method?: string | null
  payment_ref?: string | null
  payment_ticket?: string | null
  billing_mode?: string | null
  billing_ruc?: string | null
  billing_razon_social?: string | null
  sale_id?: string | null
  factura_numero?: string | null
  return_id?: string | null
  nota_credito_numero?: string | null
  pickup_pin?: string | null
  pickup_token?: string | null
  entregado_at?: string | null
  entregado_por_nombre?: string | null
  items?: SalesOrderItem[]
  created_at?: string
  updated_at?: string
}
export interface SalesOrderItem { id?: string; pedido_id?: string; producto_id?: string; product_id?: string; descripcion?: string; producto?: Product; product?: Product; cantidad?: number; precio_unitario?: number; subtotal?: number; iva_tasa?: number; descuento?: number; total?: number; entregado?: number; pendiente?: number; created_at?: string }
export interface ProductVariant { id: string; product_id?: string; producto?: Product; tipo?: string; valor?: string; sku_variante?: string; codigo_barra?: string; precio_extra?: number; stock?: number; activo?: boolean; created_at?: string }
export interface PackBarcode { id: string; product_id: string; company_id: string; codigo_barra: string; etiqueta: string; unidades_por_paquete: number; activo: boolean; created_at?: string; updated_at?: string; product_nombre?: string; product_sku?: string }
export interface FractionationSummaryProduct { id: string; codigo_barra?: string | null; nombre: string; costo_promedio?: number | null; precio_promedio?: number | null; stock_actual?: number | null }
export interface FractionationInfoResponse { es_display: boolean; es_unidad_fraccionada: boolean; relacion_id?: string | null; factor_conversion?: number | null; display_parent?: FractionationSummaryProduct | null; unidad_child?: FractionationSummaryProduct | null }
export interface SupermerRecipe {
  id: string;
  area?: string;
  nombre?: string;
  descripcion?: string;
  producto_terminado_id?: string;
  producto_terminado_nombre?: string;
  producto_terminado_sku?: string;
  producto_terminado_precio_venta?: number;
  cantidad_esperada?: number;
  unidad_medida?: string;
  rendimiento_esperado?: number;
  deposito_origen_id?: string;
  deposito_destino_id?: string;
  deposito_origen_nombre?: string;
  deposito_destino_nombre?: string;
  costo_total_estimado?: number;
  costo_unitario_estimado?: number;
  margen_estimado_monto?: number;
  margen_estimado_pct?: number;
  activa?: boolean;
  items?: SupermerRecipeItem[];
  created_at?: string;
}
export interface SupermerRecipeItem {
  id?: string;
  receta_id?: string;
  producto_id?: string;
  producto_nombre?: string;
  producto_sku?: string;
  cantidad?: number;
  unidad_medida?: string;
  costo_unitario?: number;
  subtotal_costo?: number;
  stock_disponible?: number;
  es_opcional?: boolean;
}
export interface SupermerOrder {
  id: string;
  area?: string;
  receta_id?: string;
  receta_nombre?: string;
  producto_terminado_nombre?: string;
  cantidad_objetivo?: number;
  estado?: string;
  deposito_origen_id?: string;
  deposito_destino_id?: string;
  deposito_origen_nombre?: string;
  deposito_destino_nombre?: string;
  lote_codigo?: string;
  fecha_inicio?: string;
  fecha_fin?: string;
  fecha_vencimiento?: string;
  responsable_id?: string;
  responsable_nombre?: string;
  notas?: string;
  insumos_usados?: any;
  producto_obtenido?: number;
  rendimiento_real?: number;
  created_at?: string;
}
export interface SupermerBatch { id: string; producto_id?: string; producto_nombre?: string; cantidad_obtenida?: number; fecha_produccion?: string; fecha_vencimiento?: string; lote_codigo?: string; costo_unitario?: number; orden_id?: string }
export interface SupermerWaste { id: string; area?: string; warehouse_id?: string; producto_id?: string; producto_nombre?: string; cantidad?: number; costo_unitario?: number; costo_total?: number; tipo_merma?: string; motivo?: string; fecha?: string; registrado_por?: string; registrado_por_nombre?: string; estado?: "pendiente" | "aprobada" | "rechazada"; aprobado_por?: string; aprobado_por_nombre?: string; aprobado_at?: string; motivo_rechazo?: string }
export interface SupermerPerishableConfig { id: string; producto_id?: string; producto_nombre?: string; vida_util_dias?: number; requiere_markdown?: boolean; categoria_perecedera?: string }
export interface SupermerMarkdown { id: string; producto_id?: string; producto_nombre?: string; lote_id?: string; descuento_porcentaje?: number; precio_original?: number; precio_markdown?: number; fecha_inicio?: string; fecha_fin?: string; activo?: boolean; motivo?: string }
export interface SupermerForecast { id: string; producto_id?: string; producto_nombre?: string; fecha_pronosticada?: string; cantidad_pronosticada?: number; confianza?: number; fecha_generacion?: string }
export interface SupermerSuggestion { id: string; producto_id?: string; producto_nombre?: string; proveedor_id?: string; proveedor_nombre?: string; cantidad_sugerida?: number; cantidad_stock_actual?: number; cantidad_pendiente_recibir?: number; cantidad_pronosticada?: number; lead_time_dias?: number; fecha_sugerida_pedido?: string; fecha_sugerida_llegada?: string; precio_estimado?: number; costo_estimado_total?: number; estado?: string; notas?: string; created_at?: string }
export interface SupermerDashboard { ordenes_activas?: number; ordenes_hoy?: number; total_producido_hoy?: number; merma_diaria_total?: number; merma_diaria_porcentaje?: number; productos_en_markdown?: number; productos_por_vencer_30d?: number; alertas_criticas?: number; rendimiento_promedio?: number; sugerencias_pendientes?: number; forecast_actualizacion?: string }
export interface SupermerWasteByArea { area?: string; total_cantidad?: number; total_costo?: number; cantidad_ordenes?: number }
export interface SupermerProductionByArea { area?: string; total_producido?: number; ordenes_completadas?: number; rendimiento_promedio?: number; merma_cantidad?: number; merma_costo?: number }
export interface ButcheryTemplate { id: string; nombre?: string; especie?: string; peso_promedio_kg?: number; descripcion?: string; activa?: boolean; cuts?: ButcheryTemplateCut[]; created_at?: string }
export interface ButcheryTemplateCut { id?: string; producto_id?: string; producto_nombre?: string; producto_sku?: string; producto_codigo_barra?: string; plu_balanza?: number; precio_venta?: number; rendimiento_porcentual?: number; precio_ponderado?: number; orden?: number; es_subproducto?: boolean }
export interface DesposteInput { template_id: string; peso_entrada_kg: number; costo_total_gs: number; fecha_vencimiento?: string; responsable_id?: string; notas?: string; insumo_producto_id?: string; deposito_origen_id?: string; deposito_destino_id?: string; ajustes_cortes?: Record<string, number> }
export interface DesposteCorteResult { producto_id?: string; producto_nombre?: string; rendimiento_esperado?: number; peso_obtenido_kg?: number; costo_unitario_gs?: number; precio_ponderado?: number; es_subproducto?: boolean }
export interface DesposteResponse { orden_id: string; template_nombre?: string; peso_entrada_kg?: number; costo_total_gs?: number; peso_total_obtenido?: number; merma_kg?: number; merma_porcentaje?: number; cortes?: DesposteCorteResult[]; batches?: SupermerBatch[] }
export interface TvCutItem { producto_id: string; nombre: string; sku?: string; plu?: number; categoria: string; precio: number; precio_anterior?: number; precio_brl?: number; ahorro_gs?: number; en_promo: boolean; badge_promo?: string; porcentaje_descuento?: number; imagen_url?: string; visible_en_tv: boolean; orden: number; stock_kg?: number }
export interface TvCutsResponse { titulo: string; subtitulo: string; cotizacion_brl?: number; updated_at: string; cuts: TvCutItem[] }
export interface BakeryPlan { id: string; nombre?: string; dia_semana?: number; activo?: boolean; items?: BakeryPlanItem[]; created_at?: string }
export interface BakeryPlanItem { id?: string; receta_id?: string; receta_nombre?: string; cantidad_objetivo?: number; prioridad?: number }
export interface ScaleRecipeResult { receta_nombre?: string; producto_terminado?: string; cantidad_base?: number; cantidad_deseada?: number; factor_escala?: number; items?: any[]; insumos_totales?: any[] }
export interface ScaleRecipeInput { receta_id: string; cantidad_deseada: number }
export interface ExecutePlanResult { plan_nombre?: string; fecha?: string; ordenes_creadas?: number; ordenes?: SupermerOrder[] }
export interface BakeryQuickBatchInput {
  producto_pan_id: string
  kilos_producidos: number
  insumo_harina_id?: string
  kilos_harina_usada?: number
  almacen_id?: string
  notas?: string
  responsable_id?: string
}
export interface BakeryQuickBatchResponse {
  success: boolean
  order_id: string
  producto_pan_nombre: string
  kilos_producidos: number
  kilos_harina_descontada: number
  nuevo_stock_pan: number
  nuevo_stock_harina: number
  lote_codigo?: string
  detail: string
}
export interface ProduceReceiveBatch { id: string; producto_id?: string; producto_nombre?: string; proveedor_id?: string; proveedor_nombre?: string; cantidad_recibida?: number; cantidad_aceptada?: number; calidad?: string; precio_unitario?: number; fecha_recepcion?: string; fecha_vencimiento_estimada?: string; lote_proveedor?: string; lote_codigo_interno?: string; nota_calidad?: string; rechazo_motivo?: string; registrado_por?: string; registrado_por_nombre?: string; created_at?: string }
export interface ProduceFreshnessAudit { id: string; producto_id?: string; producto_nombre?: string; batch_id?: string; calidad_actual?: string; firmeza?: number; color?: number; aspecto_general?: number; notas?: string; audited_by?: string; audited_at?: string; triggered_markdown?: boolean }
export interface ProduceSupplierScorecard { id: string; proveedor_id?: string; proveedor_nombre?: string; producto_id?: string; producto_nombre?: string; total_recibido?: number; calidad_promedio?: string; merma_porcentaje?: number; rechazos?: number; entregas_puntuales?: number; total_entregas?: number; precio_promedio?: number; puntaje_general?: number; recomendacion?: string; periodo_inicio?: string; periodo_fin?: string; updated_at?: string }
export interface AutoApplyMarkdownByBatchInput { dias_verde?: number; dias_amarillo?: number; descuento_verde?: number; descuento_amarillo?: number; modo?: string }
export interface AutoApplyMarkdownResult { procesados?: number; markdowns_creados?: number; errores?: string[]; detalle?: any[] }
export interface ForecastEnhanceInput { producto_ids?: string[]; lookback_dias?: number; incluir_estacionalidad?: boolean }
export interface ProduceDashboard { total_recibido_hoy?: number; lotes_activos?: number; lotes_por_vencer?: number; auditorias_pendientes?: number; scorecards_generados?: number; proveedores_activos?: number; calidad_promedio_general?: string }
export interface ProductsStatsResponse {
  total_productos: number
  total_pesables: number
  margen_promedio_pct: number
  total_valorizado_costo: number
  total_quiebres: number
  total_bajos: number
}

export interface PaginatedProductsResponse {
  items: Product[]
  total: number
  limit: number
  offset: number
  page: number
  total_pages: number
}

export interface Product360Response {
  product: {
    id: string
    sku: string
    nombre: string
    descripcion?: string | null
    codigo_barra?: string | null
    plu_balanza?: number | null
    unidad_medida: string
    tipo: string
    tipo_venta?: string
    categoria_id?: string | null
    categoria_nombre?: string | null
    precio_venta: number
    precio_regular?: number
    costo_promedio: number
    ultimo_costo: number
    costo_landed?: number
    stock_minimo: number
    stock_maximo?: number
    iva_tasa: number
    tiene_lotes?: boolean
    tiene_vencimiento?: boolean
    peso_kg?: number
    imagen_url?: string | null
    activo: boolean
    created_at?: string | null
  }
  stock: {
    total_fisico: number
    total_reservado: number
    total_disponible: number
    valor_inventario_costo: number
    por_deposito: Array<{
      id: string
      warehouse_id: string
      warehouse_nombre: string
      warehouse_codigo: string
      cantidad: number
      cantidad_reservada: number
      costo_unitario: number
    }>
  }
  rotacion: {
    ventas_ultimos_30d_unidades: number
    ventas_ultimos_30d_gs: number
    demanda_diaria_estimada: number
    autonomia_dias: number
    estado_stock: "critico" | "bajo" | "optimo"
  }
  metricas_financieras: {
    precio_venta: number
    precio_regular?: number
    precio_venta_promedio_real?: number
    precio_venta_promedio_30d?: number
    costo_unitario: number
    costo_promedio?: number
    ultimo_costo?: number
    costo_landed?: number
    margen_bruto_monto: number
    margen_bruto_pct: number
    markup_pct: number
    margen_lista_pct?: number
    margen_lista_monto?: number
    descuento_medio_escala_pct?: number
    diferencial_margen_pct?: number
    valor_inventario?: number
  }
  margen_ponderado_analisis?: {
    precio_lista: number
    precio_promedio_real: number
    precio_promedio_30d: number
    costo_promedio_ppp: number
    ultimo_costo: number
    margen_bruto_real_pct: number
    margen_bruto_real_monto: number
    markup_real_pct: number
    margen_bruto_real_30d_pct: number
    margen_lista_nominal_pct: number
    margen_lista_nominal_monto: number
    markup_lista_pct: number
    descuento_medio_escala_pct: number
    diferencial_margen_pct: number
    unidades_totales_vendidas: number
    monto_total_vendido: number
    tickets_totales_count: number
  }
  costos_estructura?: {
    costo_promedio: number
    ultimo_costo: number
    costo_landed: number
    metodo_costeo: string
    variacion_costo_pct: number
    margen_sobre_promedio_pct: number
    margen_sobre_ultimo_pct: number
    markup_sobre_promedio_pct: number
    markup_sobre_ultimo_pct: number
    ganancia_unitaria_promedio: number
    ganancia_unitaria_ultimo: number
  }
  escalas_precio?: Array<{
    id: string
    min_qty: number
    max_qty?: number | null
    precio_unitario: number
    moneda: string
    ahorro_por_unidad: number
    descuento_pct: number
    total_minimo: number
    margen_pct: number
    markup_pct: number
  }>
  historial_ventas_mensual?: Array<{
    mes: string
    mes_label: string
    unidades: number
    monto: number
    num_ventas: number
  }>
  historial_costos_mensual?: Array<{
    mes: string
    mes_label: string
    costo_promedio_mes: number
    unidades_compradas: number
  }>
  promociones?: Array<{
    id: string
    nombre: string
    descripcion?: string
    tipo: string
    valor?: number
    precio_fijo_promocional?: number
    estado: string
    valido_desde: string
    valido_hasta: string
    dias_semana?: number[]
    origen?: string
    financiamiento?: string
    activo: boolean
    es_vigente_hoy: boolean
    ahorro_por_unidad: number
    ahorro_pct: number
    limite_por_compra?: number
    stock_limite_unidades?: number
    unidades_vendidas_promo?: number
    usuario_registro?: string
    created_at?: string
  }>
  codigos_alternativos?: Array<{
    id: string
    codigo_barra: string
    etiqueta: string
    unidades_por_paquete: number
    activo: boolean
    created_at: string
  }>
  supplier_info?: {
    id: string
    razon_social: string
    ruc?: string
    telefono?: string
    email?: string
    contacto_nombre?: string
    contacto_telefono?: string
    plazo_pago_dias?: number
    tipo_proveedor?: string
    rating?: number
    moneda_default?: string
    ciudad?: string
    plazo_entrega_promedio?: number
    grupo?: string
  } | null
  ultimas_compras: Array<{
    id: string
    numero: string
    fecha: string
    estado: string
    cantidad: number
    precio_unitario: number
    total: number
    supplier_nombre?: string
    supplier_ruc?: string
  }>
  ultimas_ventas: Array<{
    id: string
    numero: string
    fecha: string
    venta_total: number
    cantidad: number
    precio_unitario: number
    subtotal: number
    customer_nombre?: string
  }>
  kardex_reciente: Array<{
    id: string
    tipo: string
    tipo_label?: string
    color_theme?: string
    es_entrada?: boolean
    cantidad: number
    cantidad_abs?: number
    costo_unitario: number
    costo_total?: number
    motivo?: string
    referencia_type?: string
    referencia_id?: string
    comprobante_numero?: string
    usuario_nombre?: string
    usuario_email?: string
    usuario_rol?: string
    created_at: string
    warehouse_nombre?: string
  }>
  kardex?: Array<{
    id: string
    tipo: string
    tipo_label?: string
    color_theme?: string
    es_entrada?: boolean
    cantidad: number
    cantidad_abs?: number
    costo_unitario: number
    costo_total?: number
    motivo?: string
    referencia_type?: string
    referencia_id?: string
    comprobante_numero?: string
    usuario_nombre?: string
    usuario_email?: string
    usuario_rol?: string
    created_at: string
    warehouse_nombre?: string
  }>
  kardex_resumen?: {
    total_entradas: number
    total_salidas: number
    saldo_neto_periodo: number
    movimientos_count: number
    total_valorizado_salidas: number
    total_valorizado_entradas: number
  }
}

export interface InventoryStatsResponse {
  total_skus_almacenados: number
  total_unidades_fisicas: number
  total_unidades_reservadas: number
  valor_total_costo: number
  valor_total_venta_proyectada: number
  valor_deficit_costo?: number
  total_skus_deficit?: number
  total_quiebres: number
  total_bajos: number
  cant_mermas_mes: number
  monto_mermas_mes_gs: number
}

export interface InventoryMovementRecord {
  id: string
  company_id: string
  warehouse_id: string
  product_id: string
  variant_id?: string | null
  tipo: string
  cantidad: number
  costo_unitario: number
  referencia_type?: string
  referencia_id?: string
  motivo?: string
  user_id?: string
  created_at: string
  product_nombre?: string
  product_sku?: string
  warehouse_nombre?: string
  warehouse_codigo?: string
  user_nombre?: string
  saldo_acumulado?: number
}

export interface AdjustmentMotivo {
  codigo: string
  label: string
  riesgo: "bajo" | "medio" | "alto" | "severo"
  requiere_evidencia: boolean
}

export interface AdjustmentItemCreate {
  product_id: string
  variant_id?: string | null
  cantidad_sistema: number
  cantidad_fisica: number
  costo_unitario?: number
}

export interface AdjustmentCreatePayload {
  company_id?: string
  warehouse_id: string
  motivo_codigo: string
  motivo_detalle: string
  items: AdjustmentItemCreate[]
  evidencia_urls?: string[]
  observaciones?: string
}

export interface AdjustmentAuditLog {
  id: string
  accion: string
  user_nombre?: string
  rol_firmante?: string
  comentario?: string
  created_at: string
}

export interface InventoryAdjustmentItemRecord {
  id: string
  product_id: string
  product_nombre?: string
  product_sku?: string
  cantidad_sistema: number
  cantidad_fisica: number
  diferencia: number
  costo_unitario: number
  impacto_gs: number
}

export interface InventoryAdjustmentRecord {
  id: string
  codigo: string
  motivo_codigo?: string
  motivo_label?: string
  motivo_detalle?: string
  motivo: string
  riesgo: "bajo" | "medio" | "alto" | "severo"
  estado: "pendiente_gerencia" | "pendiente_administracion" | "aprobado" | "rechazado"
  impacto_financiero_gs: number
  evidencia_urls?: string[]
  observaciones?: string
  created_at: string
  aprobado_por_gerencia_nombre?: string
  fecha_aprobacion_gerencia?: string
  comentario_gerencia?: string
  aprobado_por_administracion_nombre?: string
  fecha_aprobacion_administracion?: string
  comentario_administracion?: string
  rechazado_por_nombre?: string
  motivo_rechazo?: string
  fecha_rechazo?: string
  warehouse_nombre?: string
  warehouse_codigo?: string
  total_items: number
  diferencia_unidades: number
  diferencia_valorizada_gs: number
  total_sobrantes_gs?: number
  total_faltantes_gs?: number
  items_sobrantes?: number
  items_faltantes?: number
  items?: InventoryAdjustmentItemRecord[]
  audit_logs?: AdjustmentAuditLog[]
}

export interface PhysicalSessionItem {
  id: string
  session_id: string
  product_id: string
  product_nombre?: string
  product_sku?: string
  product_codigo_barra?: string
  cantidad_sistema: number
  costo_unitario?: number
  cantidad_conteo_1?: number | null
  contado_1_at?: string | null
  cantidad_conteo_2?: number | null
  contado_2_at?: string | null
  cantidad_final?: number | null
  diferencia?: number | null
  impacto_gs?: number | null
  estado: "pendiente" | "conteo_1" | "conteo_2" | "reconciliado"
  nota_reconciliacion?: string | null
  created_at: string
}

export interface PhysicalSession {
  id: string
  company_id: string
  warehouse_id: string
  warehouse_nombre?: string
  codigo: string
  tipo: "total" | "parcial" | "ciclico" | "proveedor" | "sector"
  estado: "abierta" | "en_conteo" | "cerrada" | "cancelada"
  categoria_id?: string | null
  categoria_nombre?: string | null
  supplier_id?: string | null
  supplier_nombre?: string | null
  pasillo?: string | null
  descripcion_alcance?: string | null
  notas?: string | null
  creado_por_nombre?: string | null
  contador_1_nombre?: string | null
  contador_2_nombre?: string | null
  cerrado_por_nombre?: string | null
  total_items?: number
  items_con_diferencia?: number
  diferencia_total_unidades?: number
  diferencia_total_gs?: number
  adjustment_id?: string | null
  fecha_inicio?: string | null
  fecha_cierre?: string | null
  created_at: string
  items?: PhysicalSessionItem[]
}


export interface ScaleConfig { id: string; nombre: string; marca: string; modelo?: string; protocolo: string; conexion: string; puerto_com?: string; baudrate: number; data_bits?: number; host?: string; puerto_tcp: number; timeout_segundos: number; vendor_id?: string; product_id?: string; ruta_carga?: string; sync_automatico: boolean; etiqueta_formato: string; etiqueta_cabecera?: string; activa: boolean; created_at: string }
export interface ScaleSyncStatus { scale_id: string; nombre: string; host: string; puerto_tcp: number; activa: boolean; sync_automatico: boolean; last_ok_at: string | null; last_error: string | null; last_error_at: string | null; last_check_at: string | null; pendiente_completo: boolean; plu_cargados: number; ultimo_envio_at: string | null }
export interface ScaleSyncLogItem { plu: number; nombre: string; antes: number | null; ahora: number }
export interface ScaleSyncLogRow { id: number; scale_id: string; scale_nombre: string; created_at: string; ultimo_intento: string; origen: string; tipo: "cambios" | "completa"; estado: "ok" | "error"; total: number; repeticiones: number; detalle: ScaleSyncLogItem[] | null; error: string | null }
export interface ScaleWeightResult { scale_id: string; scale_nombre: string; protocolo: string; peso_bruto: number; peso_neto?: number; tara: number; unidad: string; estable: boolean; raw_response?: string; timestamp: string }
export interface ConnectionTestResult { scale_id: string; scale_nombre: string; conectada: boolean; protocolo_detectado?: string; mensaje: string; latencia_ms?: number; peso_actual?: number }
export interface GerencialDashboard {
  ventas_hoy: number
  ventas_semana: number
  ventas_mes: number
  margen_promedio: number
  ticket_promedio: number
  clientes_atendidos: number
  productos_vendidos: number
  top_productos: GerencialProductoRanking[]
  ventas_por_hora: GerencialVentaPorHora[]
  deptos: GerencialDeptoPyl[]
}
export interface GerencialProductoRanking {
  producto_id: string
  producto_nombre: string
  categoria?: string | null
  cantidad_vendida: number
  total_ventas: number
  margen: number
  rotacion_dias?: number | null
  participacion_porcentaje: number
}
export interface GerencialVentaPorHora {
  hora: number
  total_ventas: number
  cantidad_transacciones: number
  ticket_promedio: number
}
export interface GerencialDeptoPyl {
  depto: string
  ventas: number
  costo_ventas: number
  margen_bruto: number
  margen_porcentaje: number
  merma_total: number
  merma_porcentaje: number
  markdowns_activos: number
}
export interface GerencialAlertasNegocio {
  margen_bajo: { producto_id: string; producto_nombre: string; cantidad_vendida_30d: number; total_ventas_30d: number; margen_porcentaje: number }[]
  margen_umbral: number
  cxc_vencidas: { cantidad: number; monto: number; total_pendiente: number }
  cxp_vencidas: { cantidad: number; monto: number; total_pendiente: number }
  dias_cobro_promedio: number | null
  dias_pago_promedio: number | null
}
export interface ScalePLUSyncInput { scale_id?: string; producto_ids?: string[]; modo?: string }
export interface ScalePLUSyncResult { sync_id: string; scale_nombre: string; total_productos: number; exitosos: number; fallidos: number; archivo_generado?: string; errores?: any[] }
export interface ScaleLabelTemplate { id: string; nombre: string; ancho_mm: number; alto_mm: number; campos: any[]; incluir_barcode: boolean; incluir_precio: boolean; incluir_peso: boolean; activo: boolean; created_at: string }
export interface ProtocolDetectInput { conexion?: string; puerto_com?: string; host?: string; puerto_tcp?: number; baudrate?: number; timeout?: number }
export interface PrintLabelInput { scale_id: string; producto_id: string; peso_kg: number; precio_unitario: number; template_id?: string; fecha_vencimiento?: string; lote?: string; cantidad_copias?: number }
export interface WhatsAppConfig { id: string; company_id?: string; tenant_id?: string; numero_telefono?: string; phone_number?: string; account_sid?: string; auth_token?: string; webhook_url?: string; webhook_activo?: boolean; plantilla_bienvenida?: string; plantilla_despedida?: string; horario_atencion_inicio?: string; horario_atencion_fin?: string; dias_atencion?: string[]; fuera_horario_mensaje?: string; activo?: boolean; enabled?: boolean; auto_reply?: boolean; created_at?: string; updated_at?: string }
export interface WhatsAppConversation { id: string; tenant_id?: string; company_id?: string; customer_id?: string; contact_id?: string; customer?: Customer; telefono?: string; nombre_contacto?: string; contact_name?: string; contact_phone?: string; estado?: string; status?: string; ultimo_mensaje?: string; last_message_preview?: string; ultima_respuesta?: string; fecha_ultimo_mensaje?: string; last_message_at?: string; fecha_ultima_respuesta?: string; mensajes_no_leidos?: number; etiquetas?: string[]; asignado_a?: string; session_state?: string; session_data?: Record<string, unknown>; activo?: boolean; created_at?: string; updated_at?: string; handling_mode?: string; assigned_user_id?: string | null; assigned_user_name?: string | null; department?: string; waiting_since?: string | null; unread_agent_count?: number; is_ai_typing?: boolean; total_messages?: number }
export interface WhatsAppMessage { id: string; tenant_id?: string; message_id?: string; conversacion_id?: string; conversation_id?: string; conversacion?: WhatsAppConversation; direccion?: string; direction?: string; tipo?: string; contenido?: string; content?: string; media_url?: string; estado?: string; status?: string; error_mensaje?: string; fecha_envio?: string; fecha_entrega?: string; fecha_lectura?: string; metadata?: Record<string, unknown>; created_at?: string; sender_type?: string; sender_user_id?: string | null; sender_name?: string | null; media_type?: string | null; media_filename?: string | null; media_size_bytes?: number | null; reactions?: Record<string, string>; reply_to_message_id?: string | null; reply_to_content?: string | null }
export interface WhatsAppTemplate { id: string; tenant_id?: string; company_id?: string; nombre?: string; name?: string; tipo?: string; categoria?: string; idioma?: string; contenido?: string; content?: string; variables?: string[]; ejemplo?: string; aprobado?: boolean; estado_aprobacion?: string; activo?: boolean; active?: boolean; created_at?: string; updated_at?: string }
export interface WhatsAppStats { id?: string; company_id?: string; fecha?: string; total_conversaciones?: number; total_conversations?: number; conversaciones_activas?: number; active_today?: number; mensajes_enviados?: number; messages_today?: number; mensajes_recibidos?: number; tiempo_respuesta_promedio_min?: number; avg_response_time?: number; satisfaccion_promedio?: number; conversiones?: number; ventas_generadas?: number; created_at?: string; bot_handled?: number; human_handled?: number; avg_response_time_s?: number; total_conversations_30d?: number }

export interface UltimaVentaItem {
  fecha: string
  numero: string
  tipo_comprobante: string
  total: number
  saldo: number
}

export interface CustomerProfile {
  linked: boolean
  customer_id?: string
  razon_social?: string
  ci?: string
  ruc?: string
  ciudad?: string
  telefono?: string
  limite_credito?: number
  extra_club_numero?: string
  extra_club_puntos?: number
  extra_club_puntos_por_vencer?: number
  extra_club_is_member?: boolean
  deuda_total?: number
  ultimas_ventas?: UltimaVentaItem[]
}
export interface WhatsAppAITrainingExample { id: string; tenant_id: string; company_id?: string; categoria: string; mensaje_usuario: string; respuesta_ideal: string; directiva_asociada?: string; activo: boolean; origen: string; created_at?: string; updated_at?: string }
export interface AITrainingSimulateResponse { text: string; tools_called: string[]; tools_trace: Array<{ tool: string; input: any; output_preview: string; latency_ms?: number }>; pdf_generated: boolean; pdf_base64?: string; pdf_filename?: string; order_code?: string; latency_ms: number; persona: string; guardrails_passed: boolean }
export interface AIQAResult { passed: number; total: number; all_passed: boolean; score_percentage: number; scenarios: Array<{ id: number; title: string; prompt: string; passed: boolean; latency_ms: number; response_preview: string; tools_called: string[]; pdf_generated: boolean; guardrails_passed: boolean; keywords_matched: string[] }> }
export interface WatchdogStatus { status: string; last_check_at: string | null; last_reconnect_at: string | null; failure_count: number; last_error: string | null; instance: string; watchdog_running: boolean }
export interface SifenTimbrado { id: string; company_id?: string; numero?: string; fecha_inicio?: string; fecha_fin?: string; numero_inicio?: number; numero_fin?: number; numero_actual?: number; rango_desde?: number; rango_hasta?: number; estado?: string; activo?: boolean; tipo_comprobante?: string; created_at?: string; updated_at?: string }
export interface SifenResponse { id: string; sale_id?: string; cdc?: string; estado?: string; xml_enviado?: string; xml_sent?: string; xml_respuesta?: string; mensaje?: string; fecha_envio?: string; fecha_respuesta?: string; mensaje_error?: string; codigo_error?: string; created_at?: string }
export interface Currency { id: string; codigo?: string; nombre?: string; simbolo?: string; es_default?: boolean; es_moneda_local?: boolean; tasa_cambio?: number; activo?: boolean; activa?: boolean; created_at?: string; updated_at?: string }
export interface ExchangeRate { id: string; moneda_origen?: string; moneda_destino?: string; tasa?: number; fuente?: string; fecha?: string; created_at?: string }
export interface Tenant { id: string; nombre: string; slug: string; email?: string; plan?: string; estado?: string; config?: Record<string, unknown>; fecha_registro?: string; fecha_inicio?: string; fecha_vencimiento?: string; activo?: boolean; created_at?: string; updated_at?: string }
export interface Vertical { id?: string; slug: string; nombre: string; descripcion: string; features: string[]; config_defaults: Record<string, unknown>; payment_gateways: string[]; icon: string }
export interface CompanyVerticalConfig { vertical_id?: string; features?: string[]; config?: Record<string, unknown> }
export interface IntegrationConfig { id: string; company_id?: string; destino?: string; tipo?: string; nombre?: string; url?: string; token?: string; headers?: Record<string, string>; activo?: boolean; eventos?: string[]; created_at?: string; updated_at?: string }
export interface IntegrationDelivery { id: string; config_id?: string; evento?: string; url?: string; payload?: Record<string, unknown>; payload_size?: number; respuesta_status?: number; respuesta_body?: string; exitoso?: boolean; reintentos?: number; fecha_envio?: string; created_at?: string }
export interface PriceList { id: string; company_id?: string; nombre?: string; tipo?: string; customer_id?: string | null; grupo?: string | null; activo?: boolean; created_at?: string; updated_at?: string }
export interface PriceListItem { id: string; price_list_id?: string; product_id?: string; variant_id?: string | null; precio?: number; moneda?: string; notas?: string | null; activo?: boolean; created_at?: string; updated_at?: string }
export interface PriceVariationItem {
  id: string
  company_id: string
  product_id: string
  product_nombre?: string | null
  product_sku?: string | null
  product_barcode?: string | null
  categoria_nombre?: string | null
  tipo: "unitario" | "escala" | "ambos"
  cambio_unitario?: boolean
  cambio_escala?: boolean
  escala_min_qty?: number | null
  precio_minorista_anterior?: number
  precio_minorista_nuevo?: number
  precio_escala_anterior?: number
  precio_escala_nuevo?: number
  precio_anterior: number
  precio_nuevo: number
  diferencia_monto: number
  diferencia_pct: number
  origen?: string | null
  usuario_id?: string | null
  usuario_nombre?: string | null
  motivo?: string | null
  created_at: string
}
export interface PriceVariationsResponse {
  resumen: {
    total_modificaciones: number
    total_subidas: number
    total_bajadas: number
    promedio_variacion_pct: number
  }
  paginacion: {
    total: number
    page: number
    page_size: number
    total_pages: number
  }
  items: PriceVariationItem[]
}

export interface PosTerminalTransaction { id: string; company_id?: string; sale_id?: string | null; customer_id?: string | null; tipo_operacion: string; terminal_ip?: string | null; punto_emision?: string | null; factura_nro_provisional?: string | null; bin?: string | null; nsu?: string | null; codigo_autorizacion?: string | null; codigo_comercio?: string | null; issuer_id?: string | null; nombre_tarjeta?: string | null; pan?: string | null; mensaje_display?: string | null; nombre_cliente?: string | null; monto?: number | null; monto_vuelto?: number | null; monto_comision?: number | null; monto_extraccion?: number | null; saldo?: number | null; moneda_alt?: string | null; monto_alt?: number | null; exitosa: boolean; verificado_automaticamente: boolean; error_message?: string | null; raw_response?: any; requiere_conciliacion?: boolean; created_at?: string }
export interface PaymentIntegrationConfig { id: string; company_id: string; provider: string; environment: string; enabled: boolean; config: Record<string, any>; created_at: string; updated_at: string }
export interface Kit { id: string; company_id?: string; nombre?: string; descripcion?: string; sku?: string; precio?: number; costo?: number; margen?: number; items?: KitItem[]; activo?: boolean; created_at?: string; updated_at?: string }
export interface KitItem { id: string; kit_id?: string; producto_id?: string; producto?: Product; cantidad?: number; precio_unitario?: number; subtotal?: number; created_at?: string }
export interface Backup { id: string; company_id?: string; tenant_id?: string; tenant_slug?: string | null; schema_name?: string; nombre?: string; filename?: string; file_size?: number; status?: string; backup_type?: string; expires_at?: string; tipo?: string; ruta?: string; tamano_bytes?: number; estado?: string; fecha_inicio?: string; fecha_fin?: string; duracion_seg?: number; error_mensaje?: string; created_at?: string }
export interface BackupScheduleConfig { id?: string; company_id?: string; frequency?: "hourly" | "daily" | "weekly" | "monthly"; frecuencia?: string; enabled?: boolean; hour?: number; minute?: number; day_of_week?: string | number | null; day_of_month?: number | null; hora?: string; dia_semana?: string; dia_mes?: number; retencion_dias?: number; retention_days?: number; max_backups?: number | null; activo?: boolean; notificar_email?: boolean; email_notificacion?: string; created_at?: string; updated_at?: string }
export type ReturnType = Return
export type ReturnItemType = ReturnItem
export interface AccountsReceivable { id: string; company_id?: string; customer_id?: string; customer?: Customer; customer_name?: string; customer_ruc?: string; customer_telefono?: string; empresa_vinculada_nombre?: string; sale_id?: string; numero_documento?: string; saldo?: number; saldo_pendiente?: number; limite_credito?: number; porcentaje_uso?: number; monto_original?: number; fecha_emision?: string; fecha_vencimiento?: string; dias_mora?: number; estado?: string; activo?: boolean; notas_cobranza?: string; notas_credito?: any[]; total_nc?: number; pagos?: any[]; total_pagos?: number; created_at?: string; updated_at?: string }
export interface BancardTransaction { id: string; company_id: string; order_id: string; amount: number; currency: string; status: string; token?: string; process_id?: string; checkout_url?: string; authorization_code?: string; card_last4?: string; card_brand?: string; terminal_id?: string; payment_type: string; error_message?: string; created_at: string; updated_at: string }
export interface BancardCheckoutResponse { payment_id: string; process_id: string; checkout_url: string; status: string; amount: number; order_id: string }
export interface SpiQr { id: string; company_id?: string; monto?: number; moneda?: string; estado?: string; qr_data?: string; qr_image_url?: string; qr_image_base64?: string; referencia?: string; order_id?: string; merchant_name?: string; descripcion?: string; description?: string; customer_email?: string; customer_name?: string; bcp_transaction_id?: string; fecha_expiracion?: string; fecha_pago?: string; payment_id?: string; amount?: number; status?: string; created_at?: string; updated_at?: string }
export interface DinelcoTransaction { id: string; company_id: string; order_id: string; amount: number; currency: string; status: string; payment_id?: string; checkout_url?: string; customer_email?: string; customer_name?: string; installments: number; authorization_code?: string; card_last4?: string; card_brand?: string; error_message?: string; created_at: string; updated_at: string }
export interface DinelcoCheckoutResponse { payment_id: string; checkout_url: string; status: string; amount: number; order_id: string; installments: number }
export interface EmailConfig { id: string; company_id?: string; smtp_host?: string; smtp_port?: number; smtp_user?: string; smtp_password?: string; from_email?: string; from_name?: string; use_tls?: boolean; activo?: boolean; created_at?: string; updated_at?: string }
export interface EventStream { id: string; tipo?: string; mensaje?: string; datos?: Record<string, unknown>; timestamp?: string }
export interface ImportTemplate { id: string; company_id?: string; nombre?: string; tipo?: string; columnas?: string[]; mapeo?: Record<string, string>; activo?: boolean; created_at?: string }
export interface ImportResult { id: string; template_id?: string; estado?: string; total_registros?: number; exitosos?: number; errores?: number; detalle?: Record<string, unknown>[]; created_at?: string }
export interface LoyaltyConfig { id: string; company_id: string; puntos_por_guarani: number; guarani_por_punto: number; vencimiento_dias: number; canje_minimo_puntos: number; bienvenida_puntos: number; cumpleanos_puntos: number; crear_en_venta: boolean; activo: boolean; multiplicador_bronce?: number; multiplicador_plata?: number; multiplicador_oro?: number; multiplicador_vip?: number; promocion_activa?: boolean; promocion_nombre?: string; multiplicador_promocional?: number; created_at: string; updated_at: string }
export interface LoyaltyPoints { id: string; company_id: string; customer_id: string; tipo: string; puntos: number; referencia_tipo?: string; referencia_id?: string; descripcion?: string; vence_en?: string; created_at: string }
export interface LoyaltyReward { id: string; company_id: string; nombre: string; descripcion?: string; puntos_requeridos: number; tipo_recompensa: string; valor_recompensa?: number; stock?: number; imagen_url?: string; activo: boolean; supplier_id?: string; product_id?: string; warehouse_id?: string; patrocinador_nombre?: string; aporte_tipo?: string; unidades_pactadas?: number; costo_referencial?: number; notas?: string; warehouse_nombre?: string; product_sku?: string; created_at: string; updated_at: string }
export interface LoyaltyRedemption { id: string; company_id: string; customer_id: string; reward_id: string; warehouse_id?: string; supplier_id?: string; puntos_canjeados: number; cantidad: number; comprobante_numero?: string; entregado_por?: string; notas?: string; created_at: string }
export interface PortalCustomer { id: string; nombre?: string; email?: string; telefono?: string; saldo?: number; total_compras?: number; ultima_compra?: string; created_at?: string }
export interface SecurityApiKey { id: string; company_id?: string; nombre?: string; key_hash?: string; scopes?: string[]; ultimo_uso?: string; activo?: boolean; created_at?: string; updated_at?: string }
export interface Receipt { id: string; sale_id?: string; cdc?: string; numero?: string; fecha?: string; total?: number; moneda?: string; estado?: string; qr_url?: string; pdf_url?: string; created_at?: string }
export interface ReportFilter { fecha_desde?: string; fecha_hasta?: string; agrupar_por?: string; category_id?: string; product_id?: string; customer_id?: string; warehouse_id?: string; branch_id?: string }
export interface SalesByPeriodReport { periodo?: string; cantidad_ventas?: number; total_ventas?: number; total_iva?: number; total_costo?: number; margen?: number; cantidad_items?: number }
export interface InventoryReport { producto_id?: string; producto?: Product; warehouse_id?: string; warehouse?: Warehouse; cantidad?: number; costo_promedio?: number; valor_total?: number; stock_minimo?: number; alerta?: boolean }
export interface FifoReport { producto_id?: string; producto?: Product; lote?: string; fecha_ingreso?: string; cantidad?: number; costo_unitario?: number; valor_total?: number; dias_stock?: number }
export interface LifoReport { producto_id?: string; producto?: Product; lote?: string; fecha_ingreso?: string; cantidad?: number; costo_unitario?: number; valor_total?: number; dias_stock?: number }
export interface CostComparisonReport { producto_id?: string; producto?: Product; costo_fifo?: number; costo_lifo?: number; costo_promedio?: number; diferencia_fifo_lifo?: number; diferencia_fifo_promedio?: number; recomendacion?: string }
export interface FiscalBookReport { tipo?: string; periodo?: string; numero?: string; fecha?: string; ruc?: string; razon_social?: string; gravada_10?: number; gravada_5?: number; exenta?: number; total_iva_10?: number; total_iva_5?: number; total?: number }
export interface FinancialSummaryReport { fecha?: string; ingresos?: number; egresos?: number; utilidad?: number; ventas_contado?: number; ventas_credito?: number; cobranzas?: number; pagos?: number }
export interface CashSessionSummary { session_id?: string; caja?: CashRegister; usuario?: string; fecha_apertura?: string; fecha_cierre?: string; monto_apertura?: number; monto_cierre?: number; diferencia?: number; total_ventas?: number; total_retiros?: number; total_ingresos?: number; estado?: string }
export interface ShiftReport { session_id?: string; usuario?: string; fecha?: string; hora_inicio?: string; hora_fin?: string; total_ventas?: number; total_items?: number; ticket_promedio?: number; efectivo?: number; tarjeta?: number; transferencia?: number; credito?: number; otros?: number }
export interface CommercialAgreement { id: string; company_id?: string; supplier_id?: string; supplier?: Supplier; nombre?: string; descripcion?: string; tipo?: string; fecha_inicio?: string; fecha_fin?: string; descuento_general?: number; volumen_minimo?: number; monto_minimo?: number; plazo_pago_dias?: number; exclusividad?: boolean; estado?: string; activo?: boolean; archivo_url?: string; renovacion_automatica?: boolean; created_at?: string; updated_at?: string }
export interface AgreementItem { id: string; agreement_id?: string; producto_id?: string; producto?: Product; descuento?: number; precio_fijo?: number; margen_minimo?: number; volumen_minimo?: number; activo?: boolean; created_at?: string }
export interface AgreementRebate { id: string; agreement_id?: string; periodo?: string; tipo?: string; porcentaje?: number; monto?: number; volumen_minimo?: number; monto_minimo?: number; estado?: string; observaciones?: string; created_at?: string }
export interface AgreementVolume { id: string; agreement_id?: string; supplier_id?: string; periodo?: string; tipo?: string; volumen_objetivo?: number; volumen_alcanzado?: number; porcentaje_cumplimiento?: number; rebate_obtenido?: number; estado?: string; observaciones?: string; created_at?: string }
export interface SupplierNegotiation { id: string; agreement_id?: string; supplier_id?: string; fecha?: string; tema?: string; resultado?: string; compromisos?: string; proxima_reunion?: string; estado?: string; observaciones?: string; created_at?: string }
export interface InteliContEntry { id: string; company_id?: string; fecha?: string; tipo?: string; numero?: string; concepto?: string; monto_debe?: number; monto_haber?: number; cuenta_codigo?: string; cuenta_nombre?: string; documento_tipo?: string; documento_numero?: string; estado?: string; error_mensaje?: string; created_at?: string; updated_at?: string }
export interface InteliAuditEvent { id: string; company_id?: string; fecha?: string; tipo?: string; modulo?: string; entidad_id?: string; entidad_tipo?: string; usuario_id?: string; accion?: string; datos_anteriores?: Record<string, unknown>; datos_nuevos?: Record<string, unknown>; ip_address?: string; user_agent?: string; riesgo_score?: number; estado?: string; created_at?: string }
export interface PaymentOrderAllocation {
  id: string;
  invoice_id: string;
  numero_factura?: string;
  timbrado?: string;
  fecha_emision?: string;
  fecha_vencimiento?: string;
  monto_aplicado: number;
  monto_retencion: number;
  saldo_anterior: number;
  saldo_restante: number;
}

export interface PaymentOrderDisbursement {
  id: string;
  forma_pago: string;
  monto: number;
  moneda: string;
  tipo_cambio: number;
  monto_pyg: number;
  bank_account_id?: string | null;
  banco_nombre?: string | null;
  referencia_transferencia?: string | null;
  cheque_id?: string | null;
  numero_cheque?: string | null;
  banco_cheque?: string | null;
  fecha_cheque_emision?: string | null;
  fecha_cheque_vencimiento?: string | null;
  es_cheque_diferido?: boolean;
  titular_cheque?: string | null;
  petty_cash_fund_id?: string | null;
  fondo_nombre?: string | null;
  credit_note_id?: string | null;
  numero_nc?: string | null;
  timbrado_nc?: string | null;
  fecha_nc?: string | null;
  motivo_nc?: string | null;
  monto_total_nc?: number | null;
  factura_origen_nc?: string | null;
  comprobante_url?: string | null;
  observaciones?: string | null;
  created_at?: string;
}

export interface SupplierPaymentOrder {
  id: string;
  company_id: string;
  supplier_id?: string | null;
  subtipo?: 'proveedor' | 'nomina_salarios' | 'finiquito' | 'anticipo_sueldo' | 'otro' | string;
  beneficiario_nombre?: string | null;
  beneficiario_documento?: string | null;
  periodo_nomina?: string | null;
  sueldok_sync_id?: string | null;
  supplier_nombre?: string;
  supplier_ruc?: string;
  numero_orden: string;
  fecha_emision: string;
  fecha_pago?: string | null;
  estado: 'registrado' | 'pagado' | 'anulado' | string;
  moneda: string;
  monto_total: number;
  monto_retenido: number;
  monto_neto: number;
  diferencia_cambio?: number;
  observaciones?: string | null;
  recibo_proveedor?: string | null;
  created_at?: string;
  updated_at?: string;
  total_facturas?: number;
  formas_pago_resumen?: string;
  moneda_desembolso?: string | null;
  monto_desembolso_moneda?: number | null;
  tipo_cambio_desembolso?: number | null;
  allocations?: PaymentOrderAllocation[];
  disbursements?: PaymentOrderDisbursement[];
  credit_notes_applied?: any[];
}

export interface SueldokPayroll { id: string; company_id?: string; periodo?: string; fecha_inicio?: string; fecha_fin?: string; total_neto?: number; total_bruto?: number; total_descuentos?: number; total_aportes?: number; cantidad_empleados?: number; estado?: string; created_at?: string; updated_at?: string }
export interface Promotion {

  id: string
  company_id?: string
  numero?: number
  codigo?: string
  nombre: string
  usuario_registro?: string
  descripcion?: string
  tipo: string
  valor?: number
  precio_fijo_promocional?: number
  valor_maximo?: number
  base_calculo_pct?: string
  terminacion_psicologica?: number
  precios_por_producto?: Record<string, number>
  aplica_a: string
  producto_ids?: string[]
  categoria_ids?: string[]
  
  origen?: string
  financiamiento?: string
  supplier_id?: string
  purchases_invoices_ids?: string[]
  
  costo_unitario_referencia?: number
  vende_bajo_costo?: boolean
  estado?: string
  aprobado_por?: string
  fecha_aprobacion?: string
  
  limite_por_compra?: number
  limitar_unidades?: boolean
  stock_limite_unidades?: number
  unidades_vendidas_promo?: number
  unidades_disponibles_promo?: number
  
  monto_minimo_compra?: number
  cantidad_minima?: number
  cantidad_maxima_items?: number
  aplicaciones_por_cliente?: number
  combinable?: boolean
  valido_desde?: string
  valido_hasta?: string
  horario_desde?: string
  horario_hasta?: string
  dias_semana?: number[]
  excluir_categoria_ids?: string[]
  excluir_producto_ids?: string[]
  excluir_en_promocion?: boolean
  es_hora_loca?: boolean
  excluir_fechas?: string[]
  codigo_cupon?: string
  requiere_cupon?: boolean
  
  nc_estado?: string
  nc_numero_proveedor?: string
  nc_timbrado_proveedor?: string
  nc_monto_total?: number
  
  porcentaje_aporte_proveedor?: number
  porcentaje_aporte_tienda?: number
  monto_aporte_proveedor_pyg?: number
  monto_aporte_tienda_pyg?: number

  origen_fuente?: string
  legacy_id?: number
  
  usos_maximos?: number
  usos_actuales?: number
  activo?: boolean
  created_at?: string
  // Campos de NC y lote de vencimiento
  porcentaje_nc_costo?: number
  monto_total_nc_comprometido?: number
  fecha_vencimiento_lote?: string
  // Productos detalle (enriquecido por el backend tras fetch)
  productos_detalle?: Array<{ id: string; nombre: string; sku?: string; codigo_barra?: string; precio_venta?: number; costo_promedio?: number; precio_regular?: number }>
}
export interface HoraLocaPeriodMetrics {
  ventas_total_pyg: number
  tickets_count: number
  ticket_promedio_pyg: number
  unidades_totales: number
  items_por_ticket: number
  descuento_total_pyg: number
  costo_total_pyg: number
  margen_bruto_pyg: number
  margen_bruto_pct: number
  ventas_con_hora_loca_pyg: number
  ventas_halo_sin_descuento_pyg: number
  dias_operativos: number
}

export interface HoraLocaAnalyticsResponse {
  promotion_id: string
  nombre: string
  porcentaje_descuento: number
  horario_desde: string
  horario_hasta: string
  dias_semana: number[]
  valido_desde: string
  valido_hasta: string
  baseline_desde: string
  baseline_hasta: string
  periodo_actual: HoraLocaPeriodMetrics
  periodo_baseline: HoraLocaPeriodMetrics
  lift_ventas_pct: number
  lift_tickets_pct: number
  lift_ticket_promedio_pct: number
  productos_elegibles_count: number
  productos_excluidos_categoria_count: number
  productos_excluidos_promo_count: number
  productos_excluidos_puntual_count: number
  items_hora_loca_count: number
  items_escala_ganadora_count: number
  serie_diaria: Array<{
    fecha: string
    dia_semana: string
    en_hora_loca: boolean
    ventas_pyg: number
    tickets: number
    descuento_pyg: number
    ticket_promedio_pyg: number
  }>
  serie_horaria: Array<{
    hora: string
    ventas_actual_pyg: number
    tickets_actual: number
    ventas_baseline_pyg: number
    tickets_baseline: number
  }>
  top_productos: Array<{ id: string; nombre: string; unidades: number; ventas_pyg: number; descuento_pyg: number }>
  top_categorias: Array<{ id: string; nombre: string; unidades: number; ventas_pyg: number; descuento_pyg: number }>
}

export interface PromotionUsage { id: string; promotion_id?: string; sale_id?: string; customer_id?: string; branch_id?: string; codigo_cupon?: string; descuento_aplicado?: number; items_aplicados?: string[]; created_at?: string }
export interface MobileDashboard { recepciones_pendientes: number; inventarios_pendientes: number; sugerencias_pendientes: number; entregas_hoy: number }
export interface InventoryCountItem { product_id: string; cantidad_real: number; lote?: string; fecha_vencimiento?: string }
export interface InventoryCountInput { warehouse_id: string; items: InventoryCountItem[] }
export interface InventoryCountResult { procesados: number; discrepancias: { product_id: string; cantidad_sistema: number; cantidad_real: number; diferencia: number }[] }
export interface ReceiveRemitItem { product_id: string; cantidad_recibida: number; lote?: string; fecha_vencimiento?: string }
export interface ReceiveRemitInput { orden_id: string; items: ReceiveRemitItem[] }
export interface ReceiveRemitResult { orden_id: string; procesados: number; errores: string[] }
export interface ApproveSuggestionInput { suggestion_ids: string[] }
export interface EcommerceSyncLog { id: string; company_id?: string; tipo: string; estado: string; productos_count: number; errores_count: number; resultado?: string | null; created_at?: string }
export interface EcommerceSyncResult { sync_id: string; tipo: string; productos_procesados: number; errores: string[] }
export interface FiscalConfig { id: string; company_id: string; modo_emision: string; punto_emision: string; timbrado_id?: string; created_at?: string; updated_at?: string }
export interface TimbradoUsage { id: string; timbrado_id: string; tipo_comprobante: string; numero_utilizado: number; created_at: string }
export interface NotaCreditoDebito { id: string; company_id: string; sale_id: string; tipo: string; numero_nota: string; motivo: string; total: number; estado: string; cdc?: string; xml_enviado?: string; xml_respuesta?: string; created_at: string }
export interface ImportContainer { id: string; company_id: string; supplier_id: string; numero_contenedor: string; booking?: string; viaje?: string; puerto_origen: string; puerto_destino: string; incoterm: string; fecha_zarpe?: string; fecha_llegada?: string; fecha_estiba?: string; fecha_nacionalizacion?: string; estado: string; valor_fob_total: number; flete_total: number; seguro_total: number; arancel_total: number; costo_landed_total: number; notas?: string; created_at: string }
export interface CustomerAgreement { id: string; company_id: string; customer_id: string; numero: string; nombre: string; tipo: string; fecha_inicio: string; fecha_fin: string; descuento_general_pct: number; plazo_pago_dias: number; limite_credito: number; estado: string; created_at: string }
export interface SalesRoute { id: string; company_id: string; nombre: string; codigo?: string; user_id: string; dias_semana?: number[]; zona?: string; estado: string }
export interface RouteVisit { id: string; route_id: string; customer_id: string; user_id: string; fecha_planificada: string; fecha_visita?: string; estado: string; resultado?: string; monto_cobrado?: number; notas?: string; created_at: string }
export interface CustomerCreditLimit { id: string; company_id: string; customer_id: string; limite_credito: number; limite_disponible: number; saldo_utilizado: number; dias_credito: number; scoring?: number; bloqueado_por_mora: boolean; created_at: string }
export interface CreditAuthorization { id: string; company_id: string; customer_id: string; monto_solicitado: number; monto_autorizado?: number; motivo?: string; estado: string; created_at: string }
export interface DistribuidoraDashboard { total_clientes: number; clientes_con_credito: number; clientes_bloqueados: number; ventas_mes: number; margen_promedio: number; facturas_vencidas: number; monto_vencido: number; contenedores_en_transito: number; contenedores_en_aduanas: number; productos_bajo_stock: number; visitas_hoy: number; visitas_completadas_hoy: number }
export interface ExpenseCategory { id: string; nombre: string; descripcion?: string; presupuesto_mensual?: number; activo?: boolean; created_at?: string }
export interface CostCenter { id: string; nombre: string; tipo: "sector" | "global"; peso_prorateo: number; activo?: boolean; created_at?: string }
export interface Expense {
  id: string;
  company_id?: string;
  branch_id?: string;
  fund_id?: string;
  fund_nombre?: string | null;
  rendicion_id?: string | null;
  rendicion_numero?: string | null;
  rendicion_estado?: string | null;
  rendicion_fecha?: string | null;
  category_id?: string;
  cost_center_id?: string;
  cost_center_nombre?: string;
  monto: number;
  monto_brl?: number;
  descripcion: string;
  proveedor?: string;
  comprobante_url?: string;
  tipo_pago?: string;
  fecha_gasto?: string;
  ruc?: string;
  timbrado?: string;
  numero_factura?: string;
  tipo_comprobante?: string;
  gravado_10?: number;
  gravado_5?: number;
  exentas?: number;
  iva_10?: number;
  iva_5?: number;
  es_inversion?: boolean;
  fixed_asset_id?: string | null;
  vida_util_meses?: number;
  categoria_activo?: string;
  es_pago_proveedor?: boolean;
  supplier_id?: string | null;
  supplier_invoice_id?: string | null;
  es_anticipo_sueldo?: boolean;
  employee_id?: string | null;
  employee_nombre?: string | null;
  employee_ci?: string | null;
  periodo_nomina?: string | null;
  cuotas_anticipo?: number;
  sueldok_sync_status?: string | null;
  sueldok_sync_id?: string | null;
  auditoria_estado?: string;
  auditoria_motivo?: string;
  registrado_por?: string;
  aprobado_por?: string;
  aprobado_at?: string;
  rechazado_por?: string;
  rechazado_at?: string;
  rechazado_motivo?: string;
  anulado?: boolean;
  anulado_por?: string;
  anulado_at?: string;
  anulado_motivo?: string;
  estado?: string;
  notas?: string;
  fecha_pago?: string;
  pagado_por?: string;
  forma_pago_resumen?: string;
  // Clasificación Contable Multinaturaleza (Cierre P&L / Balances)
  naturaleza_economica?: "OPEX_GASTO_OPERATIVO" | "CMV_REVENTA" | "CMV_MATERIA_PRIMA" | "CAPEX_ACTIVO_FIJO" | "ANTICIPO_PERSONAL" | "PASIVO_PERIODO_ANTERIOR" | "GASTO_DIFERIDO_CUOTAS" | string;
  production_area?: "panaderia" | "rotiseria" | "carniceria" | "verduleria" | "flv" | "pre_pack" | "otros" | "salon_general" | string | null;
  periodo_devengado?: string | null;
  cuota_actual?: number | null;
  total_cuotas?: number | null;
  requisicion_id?: string | null;
  disbursements?: any[];
  created_at?: string;
}
export interface PettyCashFund {
  id: string;
  company_id: string;
  branch_id?: string | null;
  branch_nombre?: string | null;
  nombre: string;
  custodio_id?: string | null;
  custodio_nombre?: string | null;
  cost_center_id?: string | null;
  cost_center_nombre?: string | null;
  monto_autorizado: number;
  saldo_actual: number;
  monto_maximo_por_gasto?: number;
  activo: boolean;
  created_at?: string;
}
export interface PettyCashRendicion {
  id: string;
  company_id: string;
  fund_id: string;
  fund_nombre?: string;
  numero_rendicion: string;
  custodio_id: string;
  custodio_nombre?: string;
  presentado_por_nombre?: string;
  auditado_por_id?: string | null;
  auditado_por_nombre?: string | null;
  estado: "borrador" | "presentada" | "en_auditoria" | "en_revision" | "aprobada" | "repuesta" | "pagada" | "rechazada";
  monto_fondo_autorizado: number;
  efectivo_remanente_contado: number;
  total_comprobantes_presentados: number;
  total_comprobantes_aprobados: number;
  total_comprobantes_rechazados: number;
  total_presentado?: number;
  cantidad_comprobantes?: number;
  diferencia_arqueo: number;
  total_gravado_10: number;
  total_gravado_5: number;
  total_exentas: number;
  total_iva_10: number;
  total_iva_5: number;
  total_inversion_activos: number;
  total_gasto_operativo: number;
  monto_repuesto: number;
  medio_reposicion?: string | null;
  caja_boveda_id?: string | null;
  bank_account_id?: string | null;
  comprobante_pago_ref?: string | null;
  asiento_contable_id?: string | null;
  fecha_presentacion?: string | null;
  fecha_aprobacion?: string | null;
  fecha_pago?: string | null;
  observaciones_custodio?: string | null;
  observaciones_tesoreria?: string | null;
  created_at?: string;
}
export interface PettyCashFundMovement { id: string; fund_id: string; tipo: string; monto: number; saldo_anterior: number; saldo_nuevo: number; referencia_type?: string | null; referencia_id?: string | null; observaciones?: string | null; created_at?: string }
export interface PettyCashFundCount { id: string; fund_id: string; contado_por: string; contado_por_nombre?: string | null; saldo_esperado: number; monto_contado: number; diferencia: number; requiere_revision: boolean; estado: string; confirmado_por?: string | null; confirmado_por_nombre?: string | null; fecha_confirmacion?: string | null; ajusto_saldo: boolean; observaciones?: string | null; created_at?: string }
export interface ExpenseSummary { total_dia: number; total_semana: number; total_mes: number; por_categoria: any[]; por_sucursal: any[]; pendientes_aprobacion: number }
export interface ExpenseDashboard {
  fecha_desde: string; fecha_hasta: string
  total_periodo: number; total_periodo_anterior: number; variacion_pct: number | null
  por_categoria: { category_id: string | null; nombre: string; total: number; presupuesto_prorateado: number | null; pct_usado: number | null; sobre_presupuesto: boolean; variacion_pct: number | null }[]
  por_sector: { cost_center_id: string; nombre: string; directo: number; prorrateado: number; total: number }[]
  sin_asignar: number
  tendencia_mensual: { mes: string; total: number }[]
  top_proveedores: { proveedor: string; total: number }[]
  sugerencias: { tipo: string; titulo: string; detalle: string }[]
}
export interface SupplierInvoiceItem {
  id?: string
  invoice_id?: string
  product_id?: string | null
  sku?: string | null
  codigo_barra?: string | null
  codigo_proveedor?: string | null
  descripcion: string
  cantidad: number
  precio_unitario: number
  descuento?: number
  iva_tasa?: number
  total: number
  tipo_producto?: "producto" | "insumo" | "materia_prima" | "servicio" | string
  origen?: "direct" | "receipt" | "order" | "concepto" | string
}

export interface SupplierInvoiceWithPayments extends SupplierInvoice {
  payments?: Array<{
    id: string
    invoice_id: string
    payment_method: string
    monto: number
    moneda: string
    fecha_pago: string
    referencia?: string
    comprobante_url?: string
    estado: string
    created_at: string
  }>
  items?: SupplierInvoiceItem[]
}

export interface SupplierInvoice { id: string; company_id?: string; supplier_id?: string; supplier_nombre?: string; supplier_ruc?: string; numero_factura?: string; timbrado?: string; cdc?: string; fecha_emision?: string; fecha_recepcion?: string; fecha_vencimiento?: string; subtotal?: number; descuento?: number; iva_10?: number; iva_5?: number; total?: number; saldo_pendiente?: number; moneda?: string; tipo_cambio?: number; total_brl?: number; saldo_pendiente_brl?: number; condicion?: string; tipo_comprobante?: string; clasificacion_pasivo?: string; estado?: string; concepto?: string; notas?: string; comprobante_url?: string; xml_sifen_url?: string; created_by?: string; approved_by?: string; purchase_order_id?: string; purchase_order_numero?: string; oc_numero?: string; receipt_id?: string; created_at?: string; notas_credito?: any[]; solicitudes_nc?: any[]; bloqueada_para_pago?: boolean; motivo_bloqueo?: string; monto_retenido_nc?: number; requiere_nc?: boolean }
export interface SupplierInvoicePayment { id: string; invoice_id?: string; payment_method?: string; monto?: number; moneda?: string; fecha_pago?: string; referencia?: string; estado?: string; created_at?: string }
export interface BankAccount { id: string; company_id?: string; alias?: string | null; banco?: string; tipo?: string; numero_cuenta?: string; moneda?: string; saldo_inicial?: number; saldo_actual?: number; titular?: string; activo?: boolean; saldo_minimo_alerta?: number | null; saldo_verificado_manualmente?: boolean; saldo_verificado_at?: string | null; saldo_verificado_por?: string | null; created_at?: string }
export interface BankBalanceCorrection { id: string; company_id?: string; bank_account_id: string; origen: string; saldo_actual: number; saldo_propuesto: number; motivo?: string; estado: string; solicitado_por?: string | null; aprobado_supervisor_id?: string | null; aprobado_supervisor_at?: string | null; aprobado_gerente_id?: string | null; aprobado_gerente_at?: string | null; rechazado_por?: string | null; rechazado_motivo?: string | null; created_at?: string }
export interface BankTransaction { id: string; company_id?: string; bank_account_id?: string; fecha?: string; tipo?: string; monto?: number; moneda?: string; descripcion?: string; referencia?: string; contraparte?: string; conciliado?: boolean; categoria?: string; invoice_id?: string; created_at?: string }
export interface CashFlowProjection {
  id?: string;
  company_id?: string;
  fecha: string;
  dia_nombre?: string;
  dia_semana?: string;
  es_hoy?: boolean;
  saldo_inicial: number;
  ingreso_ventas_retail?: number;
  ingreso_cobranzas_ar?: number;
  ingresos_estimados: number;
  compromiso_facturas_mora?: number;
  compromiso_facturas_dia?: number;
  compromiso_facturas_total?: number;
  compromiso_facturas_cantidad?: number;
  compromiso_cheques_mora?: number;
  compromiso_cheques_dia?: number;
  compromiso_cheques_total?: number;
  compromiso_cheques_cantidad?: number;
  egresos_estimados: number;
  saldo_final_proyectado: number;
  capacidad_obligarse?: number;
  estado_dia?: "superavit" | "ajustado" | "deficit";
  ingresos_reales?: number;
  egresos_reales?: number;
  saldo_final_real?: number;
  fuente?: string;
  notas?: string;
  created_at?: string;
}
export interface LaborSettlement {
  id: string
  company_id?: string
  employee_id: string
  employee_nombre: string
  employee_ci?: string | null
  fecha_ingreso?: string | null
  fecha_egreso: string
  motivo_egreso: string
  dias_trabajados_mes: number
  salario_mes_monto: number
  vacaciones_causadas_monto: number
  aguinaldo_proporcional_monto: number
  preaviso_monto: number
  indemnizacion_monto: number
  descuentos_monto: number
  descuento_extra_club?: number
  descuento_anticipos?: number
  total_neto: number
  estado: string
  payment_order_id?: string | null
  payment_order_numero?: string | null
  receivable_payment_id?: string | null
  receivable_payment_numero?: string | null
  observaciones?: string | null
  created_at: string
  payment_order?: {
    id: string
    numero_orden: string
    estado: string
    monto_neto: number
  } | null
  receipt?: {
    id: string
    numero_recibo: string
    monto: number
  } | null
}
export interface Budget { id: string; company_id?: string; nombre?: string; periodo?: string; categoria?: string; monto_presupuestado?: number; monto_ejecutado?: number; monto_disponible?: number; area?: string; tipo?: string; created_at?: string }
export interface PaymentRun { id: string; company_id?: string; nombre?: string; fecha_programada?: string; total_monto?: number; estado?: string; metodo_pago?: string; bank_account_id?: string; created_by?: string; approved_by?: string; items?: PaymentRunItem[]; created_at?: string }
export interface PaymentRunItem { id: string; payment_run_id?: string; invoice_id?: string; supplier_id?: string; monto_programado?: number; monto_pagado?: number; estado?: string; created_at?: string }
export interface APDashboard { total_pendiente: number; total_vencido: number; total_por_vencer: number; facturas_pendientes: number; facturas_vencidas: number; proveedores_con_deuda: number; aging_30: number; aging_60: number; aging_90: number; aging_90_plus: number }
export interface CashFlowDashboard {
  saldo_bancario: number;
  disponibilidad_boveda?: number;
  disponibilidad_total?: number;
  compromisos_vencidos_mora?: number;
  compromisos_facturas_mora_total?: number;
  compromisos_cheques_mora_total?: number;
  promedio_diario_ventas?: number;
  capacidad_gasto_inmediato_hoy?: number;
  ingresos_hoy: number;
  egresos_hoy: number;
  saldo_proyectado_7d: number;
  saldo_proyectado_30d: number;
  dias_deficit_30d?: number;
  primer_deficit?: string | null;
  total_cheques_cartera_30d?: number;
  total_facturas_ap_30d?: number;
  proyecciones: CashFlowProjection[];
}
export interface FinancialDashboard { ap_dashboard?: APDashboard; ar_summary?: any; cash_flow?: CashFlowDashboard; budget_summary?: any[]; liquidity_ratio?: number; rotacion_cartera_dias?: number; rotacion_proveedores_dias?: number }
export interface FinancialRatios { liquidity_ratio?: number; quick_ratio?: number; rotacion_cartera_dias?: number; rotacion_proveedores_dias?: number; ciclo_efectivo_dias?: number }
export interface IntelliZappCampaign { id: string; name: string; description?: string; tipo: string; segment_filters?: any; template_id?: string; message_template?: string; scheduled_at?: string; sent_at?: string; completed_at?: string; status: string; total_recipients: number; sent_count: number; delivered_count: number; read_count: number; replied_count: number; created_at: string; updated_at: string }
export interface IntelliZappCampaignRecipient { id: string; campaign_id: string; customer_id?: string; contact_phone: string; contact_name?: string; status: string; error_message?: string; sent_at?: string; delivered_at?: string; read_at?: string; replied_at?: string; created_at: string }
export interface IntelliZappAutomationRule { id: string; name: string; trigger_event: string; conditions?: any; template_id?: string; message_template?: string; delay_minutes: number; active: boolean; created_at: string; updated_at: string }
export interface IntelliZappAnalytics { total_campaigns: number; total_sent: number; total_delivered: number; total_read: number; total_replied: number; campaigns_by_status: Record<string, number>; delivery_rate: number; read_rate: number; reply_rate: number }
export interface ChatbotTestResponse { response_text: string; buttons: Array<{ id: string; title: string }>; next_state: string; state_description: string; conversation_id: string }
export interface BranchPrice { id: string; branch_id?: string; branch_nombre?: string; product_id?: string; product_nombre?: string; precio: number; created_at?: string; updated_at?: string }
export interface BranchTransferItem { id: string; product_id?: string; product_nombre?: string; cantidad: number; costo_unitario?: number; cantidad_recibida?: number }
export interface BranchTransfer { id: string; company_id?: string; origen_branch_id?: string; origen_nombre?: string; destino_branch_id?: string; destino_nombre?: string; numero: string; estado: string; notas?: string; transportista?: string; items?: BranchTransferItem[]; created_by?: string; approved_by?: string; created_at?: string; updated_at?: string }
export interface BranchDashboardItem { branch_id: string; branch_nombre: string; total_ventas: number; cantidad_ventas: number; stock_valor: number; total_gastos: number }
export interface ConsolidatedDashboard { total_branches: number; total_ventas: number; total_stock_valor: number; transferencias_pendientes: number; branches: BranchDashboardItem[] }

export type ApiError = { detail: string; code?: string }

// ========== API CLIENT ==========

export interface Supplier360Response {
  supplier: {
    id: string
    razon_social: string
    ruc: string
    ci?: string
    telefono?: string
    email?: string
    direccion?: string
    ciudad?: string
    contacto_nombre?: string
    contacto_telefono?: string
    contacto_email?: string
    banco?: string
    cuenta_bancaria?: string
    plazo_pago_dias: number
    plazo_entrega_promedio: number
    rating: number
    tipo_proveedor: string
    moneda_default: string
    condicion_iva: string
    activo: boolean
    notas?: string
  }
  kpis: {
    deuda_total_facturas: number
    deuda_vencida: number
    deuda_al_dia: number
    facturas_pendientes_count: number
    facturas_vencidas_count: number
    total_facturas_historico: number
    cheques_diferidos_pendientes_monto: number
    cheques_diferidos_pendientes_count: number
    cheques_compensados_monto: number
    exposicion_financiera_total: number
    dpo_promedio_dias: number
    total_compras_historico: number
    total_ordenes_compra: number
    otif_rate: number
    stock_unidades_total: number
    stock_valorizado_costo: number
    stock_valorizado_venta: number
    total_productos_suministrados: number
    ventas_sellout_monto: number
    ventas_sellout_unidades: number
    ganancia_bruta_monto: number
    margen_bruto_pct: number
    reclamos_nc_pendientes_monto: number
    reclamos_nc_resueltos_monto: number
    reclamos_nc_total_monto: number
    monedero_nc_saldo_disponible?: number
    monedero_nc_total_emitido?: number
    monedero_nc_total_aplicado?: number
    obligaciones_nc_pendientes_monto?: number
    credito_total_potencial_nc?: number
    deuda_neta_efectiva?: number
  }
  aging_buckets: {
    vencido: number
    dias_1_30: number
    dias_31_60: number
    dias_mas_60: number
    al_dia?: number
    vencido_1_30?: number
    vencido_31_60?: number
    vencido_mas_60?: number
  }
  facturas: Array<{
    id: string
    numero_factura: string
    timbrado?: string
    fecha_emision: string
    fecha_vencimiento: string
    subtotal: number
    total: number
    saldo_pendiente: number
    moneda: string
    estado: string
    condicion: string
    dias_vencido: number
    es_vencida: boolean
    bloqueada_para_pago: boolean
    monto_retenido_nc: number
    requiere_nc: boolean
    tiene_nc_vinculada?: boolean
    ncs_vinculadas?: Array<{
      id: string
      credit_note_id: string
      invoice_id: string
      numero_nc: string
      timbrado_nc?: string
      motivo_nc?: string
      motivo_categoria?: string
      monto_aplicado: number
      fecha: string
      observaciones?: string
    }>
    sncs_vinculadas?: Array<{
      id: string
      numero_solicitud: string
      monto_reclamado: number
      tipo_motivo: string
      estado: string
      nc_recibida_numero?: string
      observaciones?: string
    }>
    monto_nc_aplicado?: number
    monto_snc_reclamado?: number
    saldo_neto_real?: number
    fase_pago?: string
    fase_pago_label?: string
    fase_pago_color?: string
    lote_pago?: {
      nombre: string
      fecha?: string
      estado?: string
      monto?: number
    }
  }>
  cheques: Array<{
    id: string
    numero: string
    banco_emisor: string
    beneficiario: string
    monto: number
    moneda: string
    fecha_emision: string
    fecha_pago: string
    diferido: boolean
    estado: string
    dias_restantes: number
    concepto?: string
  }>
  pagos_historial: Array<{
    id: string
    invoice_id: string
    invoice_numero: string
    fecha_pago: string
    monto: number
    moneda: string
    payment_method: string
    referencia?: string
    estado: string
  }>
  ordenes_compra: Array<{
    id: string
    numero: string
    fecha: string
    fecha_entrega_estimada?: string
    estado: string
    total: number
    moneda: string
    condiciones_pago?: string
    observaciones?: string
  }>
  recepciones: Array<{
    id: string
    numero: string
    fecha: string
    total: number
    estado: string
    proveedor_ref?: string
    requiere_revision: boolean
    motivo_revision?: string
    observaciones?: string
  }>
  monedero_nc?: {
    saldo_disponible: number
    total_emitido: number
    total_aplicado: number
    cantidad_ncs: number
    cantidad_con_saldo: number
    obligaciones_pendientes_emision: number
    credito_total_potencial: number
    items: Array<{
      id: string
      numero: string
      timbrado?: string
      fecha: string
      numero_factura_origen?: string
      motivo?: string
      motivo_categoria?: string
      origen_clave: string
      origen_label: string
      origen_icono: string
      monto_original: number
      monto_aplicado: number
      saldo_disponible: number
      estado_monedero: "disponible_total" | "disponible_parcial" | "agotada"
      etapa_codigo: string
      etapa_label: string
      aplicaciones: Array<{
        id: string
        invoice_id: string
        monto_aplicado: number
        fecha: string
        observaciones?: string
      }>
    }>
    aplicaciones_historial: Array<{
      id: string
      credit_note_id: string
      invoice_id: string
      numero_nc: string
      timbrado_nc?: string
      motivo_nc?: string
      motivo_categoria?: string
      monto_aplicado: number
      fecha: string
      observaciones?: string
    }>
    devoluciones_fisicas: Array<{
      id: string
      codigo: string
      tipo: string
      fecha: string
      valor_estimado: number
      saldo_pendiente?: number
      tiene_nc: boolean
      nota_credito_numero?: string
      nota_credito_monto?: number
      monto_perdida?: number
      estado: string
      etapa_codigo: string
      etapa_label: string
      origen_clave: string
      origen_label: string
      observaciones?: string
    }>
    reclamos: Array<{
      id: string
      numero_solicitud: string
      invoice_id?: string
      invoice_numero?: string
      receipt_id?: string
      tipo_motivo: string
      origen_clave: string
      origen_label: string
      origen_icono: string
      monto_reclamado: number
      estado: string
      etapa_codigo: string
      etapa_label: string
      nc_recibida_numero?: string
      nc_recibida_timbrado?: string
      nc_recibida_monto?: number
      nc_recibida_fecha?: string
      observaciones?: string
      created_at: string
    }>
  }
  reclamos_nc: Array<{
    id: string
    numero_solicitud: string
    invoice_id?: string
    invoice_numero?: string
    receipt_id?: string
    tipo_motivo: string
    origen_clave?: string
    origen_label?: string
    origen_icono?: string
    monto_reclamado: number
    estado: string
    etapa_codigo?: string
    etapa_label?: string
    nc_recibida_numero?: string
    nc_recibida_timbrado?: string
    nc_recibida_monto: number
    nc_recibida_fecha?: string
    observaciones?: string
    created_at?: string
  }>
  productos: Array<{
    id: string
    nombre: string
    sku: string
    codigo_barra: string
    costo_promedio: number
    ultimo_costo: number
    precio_venta: number
    stock_actual: number
    stock_minimo: number
    estado_stock: "quiebre" | "bajo" | "optimo"
    valor_stock_costo: number
    valor_stock_venta: number
    margen_unitario_pct: number
    unidades_vendidas: number
    ventas_gs: number
    ganancia_bruta_gs: number
  }>
  top_vendidos: Array<any>
  evolucion_mensual: Array<{
    mes: string
    label: string
    compras: number
    pagos: number
  }>
  informe_gerencial: {
    resumen_ejecutivo: string
    salud_deuda: string
    diagnostico_deuda: string
    evaluacion_operativa: string
    diagnostico_operativo: string
    evaluacion_rentabilidad: string
    diagnostico_rentabilidad: string
    recomendaciones: string[]
    fecha_auditoria: string
  }
}

export interface SupplierStatementMovement {
  id: string
  entidad_id: string
  fecha: string
  fecha_str: string
  fecha_vencimiento_str?: string
  tipo: "FACTURA" | "NOTA_CREDITO" | "PAGO" | "SOLICITUD_NC"
  tipo_badge: "FAC" | "NC" | "PAGO" | "SNC"
  tipo_label: string
  comprobante: string
  timbrado?: string
  concepto: string
  debito: number
  credito: number
  saldo_progresivo: number
  saldo_documento: number
  estado: string
  factura_relacionada?: string
  punteado?: boolean
}

export interface SupplierAccountStatementResponse {
  supplier: {
    id: string
    razon_social: string
    ruc: string
    ci?: string
    telefono?: string
    email?: string
    direccion?: string
    banco?: string
    cuenta_bancaria?: string
    plazo_pago_dias: number
    moneda_default: string
  }
  periodo: {
    fecha_desde: string
    fecha_hasta: string
    solo_pendientes: boolean
    fecha_emision_reporte: string
  }
  saldo_anterior: number
  movimientos: SupplierStatementMovement[]
  totales: {
    total_facturas_debito: number
    total_nc_credito: number
    total_pagos_credito: number
    total_creditos: number
    saldo_deudor_final: number
    cheques_diferidos_transito_monto: number
    cheques_diferidos_count: number
    saldo_neto_con_cheques: number
    compromiso_total_con_cheques?: number
  }
  cheques_diferidos: Array<{
    id: string
    numero: string
    banco_emisor: string
    monto: number
    moneda: string
    fecha_emision: string
    fecha_pago: string
    dias_restantes: number
    concepto: string
    estado: string
  }>
  resumen_items: {
    total_movimientos: number
    total_facturas: number
    total_ncs: number
    total_pagos: number
  }
}

export interface SupplierPriceComparisonItem {
  supplier_id: string
  razon_social: string
  nombre_fantasia?: string
  ruc?: string
  telefono?: string
  es_habitual: boolean
  ultimo_precio: number
  mejor_precio: number
  moneda: string
  fecha_ultima_compra?: string
  origen: string
  referencia_doc?: string
  es_mas_barato: boolean
  ahorro_vs_habitual: number
  ahorro_pct: number
}

export interface ProductSupplierComparisonResponse {
  product_id: string
  nombre: string
  sku?: string
  codigo_barra?: string
  costo_unitario_actual: number
  ultimo_costo: number
  habitual_supplier_id?: string
  habitual_supplier_nombre?: string
  mejor_precio?: number
  mejor_supplier_id?: string
  mejor_supplier_nombre?: string
  ahorro_maximo_gs: number
  ahorro_maximo_pct: number
  proveedores: SupplierPriceComparisonItem[]
}

export type RevisionCobrosTipo = "no_cuadran" | "huerfanos" | "multi_proveedor"
export interface RevisionNoCuadran { id: string; numero: string; fecha: string; total: number; pagos_revision: string | null; pagos_diferencia: number | null }
export interface RevisionHuerfano { id: string; fecha: string; tipo_operacion: string | null; monto: number; punto_emision: string | null; exitosa: boolean; requiere_conciliacion: boolean; nombre_tarjeta: string | null; codigo_autorizacion: string | null }
export interface RevisionMultiProveedor { id: string; numero: string; fecha: string; total: number; proveedores: string[] }
export interface RevisionCobrosItems { no_cuadran: RevisionNoCuadran; huerfanos: RevisionHuerfano; multi_proveedor: RevisionMultiProveedor }

export async function getRepresentatives(supplierId?: string): Promise<Representative[]> {
  return client.get<Representative[]>("/v1/representatives", supplierId ? { supplier_id: supplierId } : undefined)
}

export async function createRepresentative(data: { nombre: string; contacto?: string; telefono?: string; supplier_ids?: string[] }): Promise<Representative> {
  return client.post<Representative>("/v1/representatives", { ...data, company_id: COMPANY_ID })
}

export async function getSupplierRepresentatives(supplierId: string): Promise<Representative[]> {
  return client.get<Representative[]>(`/v1/suppliers/${supplierId}/representatives`)
}

export async function assignSupplierRepresentatives(supplierId: string, representativeIds: string[]): Promise<Representative[]> {
  return client.post<Representative[]>(`/v1/suppliers/${supplierId}/representatives`, { representative_ids: representativeIds })
}

export async function getProductSections(): Promise<ProductSection[]> {
  return client.get<ProductSection[]>("/v1/product-sections")
}

export async function createProductSection(data: { nombre: string; orden?: number }): Promise<ProductSection> {
  return client.post<ProductSection>("/v1/product-sections", { ...data, company_id: COMPANY_ID })
}

export async function getProductBrands(representativeId?: string): Promise<ProductBrand[]> {
  return client.get<ProductBrand[]>("/v1/product-brands", representativeId ? { representative_id: representativeId } : undefined)
}

export async function createProductBrand(data: { nombre: string; representative_id?: string }): Promise<ProductBrand> {
  return client.post<ProductBrand>("/v1/product-brands", { ...data, company_id: COMPANY_ID })
}

export async function getCategoryProductCount(categoryId: string): Promise<{ category_id: string; product_count: number }> {
  return client.get<{ category_id: string; product_count: number }>(`/v1/categories/${categoryId}/product-count`)
}

export async function safeDeleteCategory(categoryId: string, reassignToId?: string): Promise<any> {
  const url = reassignToId ? `/v1/categories/${categoryId}?reassign_to_id=${encodeURIComponent(reassignToId)}` : `/v1/categories/${categoryId}`
  return client.delete<any>(url)
}

export const api = {
  getRepresentatives,
  createRepresentative,
  getSupplierRepresentatives,
  assignSupplierRepresentatives,
  getProductSections,
  createProductSection,
  getProductBrands,
  createProductBrand,
  getCategoryProductCount,
  safeDeleteCategory,

  representatives: {
    list: (supplierId?: string) => getRepresentatives(supplierId),
    create: (data: { nombre: string; contacto?: string; telefono?: string; supplier_ids?: string[] }) => createRepresentative(data),
    getSupplierRepresentatives: (supplierId: string) => getSupplierRepresentatives(supplierId),
    assignSupplierRepresentatives: (supplierId: string, representativeIds: string[]) => assignSupplierRepresentatives(supplierId, representativeIds),
    update: (id: string, data: Partial<Representative>) => client.patch<Representative>(`/v1/representatives/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/representatives/${id}`),
  },
  sections: {
    list: () => getProductSections(),
    create: (data: { nombre: string; orden?: number }) => createProductSection(data),
    update: (id: string, data: Partial<ProductSection>) => client.patch<ProductSection>(`/v1/product-sections/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/product-sections/${id}`),
  },
  brands: {
    list: (representativeId?: string) => getProductBrands(representativeId),
    create: (data: { nombre: string; representative_id?: string }) => createProductBrand(data),
    update: (id: string, data: Partial<ProductBrand>) => client.patch<ProductBrand>(`/v1/product-brands/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/product-brands/${id}`),
  },
  auth: {
    login: (data: { email: string; password: string }) => client.post<{ access_token: string; refresh_token: string }>("/v1/auth/login", data),
    register: (data: { email: string; password: string; nombre: string; tenant_nombre: string }) => client.post<{ access_token: string; refresh_token: string }>("/v1/auth/register", data),
    me: () => client.get<{ id: string; email: string; nombre: string; rol: string; activo: boolean; tenant_id?: string; tenant_slug?: string }>("/v1/auth/me"),
    myTenants: () => client.get<Array<{ tenant_id: string; tenant_nombre: string; tenant_slug: string; plan: string; rol: string }>>("/v1/auth/me/tenants"),
    changePassword: (data: { current_password: string; new_password: string }) => client.post<{ message: string }>("/v1/auth/change-password", data),
    verifySupervisor: (data: { email: string; password: string }) => client.post<{ valid: boolean; id?: string; nombre?: string; rol?: string }>("/v1/auth/verify-supervisor", data),
    setPosPin: (data: { pin: string }) => client.post<{ ok: boolean }>("/v1/auth/set-pos-pin", data),
    posSupervisorPins: () => client.get<{ supervisors: { id: string; nombre: string; rol: string; pin_hash: string }[] }>("/v1/auth/pos-supervisor-pins"),
    users: {
      list: () => client.get<TenantUser[]>("/v1/auth/users"),
      create: (data: { email: string; password?: string; nombre: string; telefono?: string; rol?: string; role_id?: string }) =>
        client.post<{ id: string; email: string; nombre: string; rol: string; temporary_password?: string }>("/v1/auth/users", data),
      update: (id: string, data: { nombre?: string; telefono?: string; rol?: string; activo?: boolean; foto_url?: string }) =>
        client.patch<TenantUser>(`/v1/auth/users/${id}`, data),
      delete: (id: string) => client.delete<{ success: boolean; message: string }>(`/v1/auth/users/${id}`),
      resetPassword: (id: string, newPassword?: string) =>
        client.post<{ temporary_password?: string; message: string }>(`/v1/auth/users/${id}/reset-password`, { new_password: newPassword }),
      uploadPhoto: async (id: string, file: File) => {
        const formData = new FormData()
        formData.append("file", file)
        const token = localStorage.getItem("access_token")
        const res = await fetch(`${API_BASE}/v1/auth/users/${id}/photo`, {
          method: "POST",
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          body: formData,
        })
        if (!res.ok) {
          const err = await res.json().catch(() => ({ detail: "Error al subir la foto" }))
          throw new Error(err.detail || "Error al subir la foto")
        }
        return res.json() as Promise<{ foto_url: string; message: string }>
      },
    },
    posStaff: () => client.get<any>("/v1/auth/pos-staff"),
    posSupervisors: () => client.get<any>("/v1/auth/pos-supervisors"),
    startPosShift: (data?: any) => client.post<any>("/v1/auth/pos-shift/start", data),
    posAuthorizers: () => client.get<any>("/v1/auth/pos-authorizers"),
    activeSupervisor: () => client.get<any>("/v1/auth/pos-active-supervisor"),
    endPosShift: () => client.post<any>("/v1/auth/pos-shift/end", undefined, { keepalive: true }),
  },
  admin: {
    tenants: (params?: { estado?: string; plan?: string; search?: string }) => client.get<Tenant[]>("/v1/admin/tenants", params),
    tenantStats: () => client.get<{ total_tenants: number; by_plan: Record<string, number>; by_estado: Record<string, number>; mrr_usd: number }>("/v1/admin/tenants/stats"),
    plans: () => client.get<Array<{ slug: string; nombre: string; precio_mensual_usd: number; features: string[]; limits: Record<string, unknown> }>>("/v1/admin/plans"),
    updateTenantPlan: (tenantId: string, plan: string) => client.patch<any>(`/v1/admin/tenants/${tenantId}/plan`, { plan }),
    updateTenantEstado: (tenantId: string, estado: string) => client.patch<any>(`/v1/admin/tenants/${tenantId}/estado`, { estado }),
    getTenantConfig: (tenantId: string) => client.get<any>(`/v1/admin/tenants/${tenantId}/config`),
    getMyTenantConfig: () => client.get<any>(`/v1/admin/tenants/me/config`),
    updateTenantConfig: (tenantId: string, data: unknown) => client.put<any>(`/v1/admin/tenants/${tenantId}/config`, data),
    resetTenantConfig: (tenantId: string) => client.post<any>(`/v1/admin/tenants/${tenantId}/config/reset`, {}),
    verticals: () => client.get<Vertical[]>("/v1/admin/verticals"),
    features: () => client.get<Array<{ key: string; label: string }>>("/v1/admin/features"),
  },
  companies: {
    list: () => client.get<Company[]>("/v1/companies"),
    get: (id: string) => client.get<Company>(`/v1/companies/${id}`),
    create: (data: Partial<Company>) => client.post<Company>("/v1/companies", data),
    update: (id: string, data: Partial<Company>) => client.patch<Company>(`/v1/companies/${id}`, data),
    uploadLogo: (id: string, file: File) => {
      const formData = new FormData()
      formData.append("file", file)
      return requestMultipart<Company>(`/v1/companies/${id}/logo`, formData)
    },
    delete: (id: string) => client.delete<void>(`/v1/companies/${id}`),
  },
  categories: {
    list: () => client.get<Category[]>(`/v1/companies/${COMPANY_ID}/categories`),
    create: (data: { nombre: string; codigo?: string; parent_id?: string; section_id?: string }) => client.post<Category>("/v1/categories", { ...data, company_id: COMPANY_ID }),
    update: (id: string, data: Partial<Category>) => client.patch<Category>(`/v1/categories/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/categories/${id}`),
    productCount: (categoryId: string) => getCategoryProductCount(categoryId),
    deleteSafe: (categoryId: string, reassignToId?: string) => safeDeleteCategory(categoryId, reassignToId),
  },
  products: {
    list: (params?: { search?: string; categoria_id?: string; supplier_id?: string; activo?: boolean; tipo_producto?: string; include_inactive?: boolean; updated_since?: string; solo_promociones?: boolean; limit?: number; offset?: number }) => client.get<Product[]>(`/v1/companies/${COMPANY_ID}/products`, { search: params?.search, categoria_id: params?.categoria_id, supplier_id: params?.supplier_id, activo: params?.activo !== undefined ? params?.activo.toString() : undefined, tipo_producto: params?.tipo_producto, include_inactive: params?.include_inactive ? "true" : undefined, updated_since: params?.updated_since, solo_promociones: params?.solo_promociones ? "true" : undefined, limit: params?.limit, offset: params?.offset }),
    listPaginated: (params?: { search?: string; categoria_id?: string; supplier_id?: string; activo?: boolean; tipo_producto?: string; include_inactive?: boolean; updated_since?: string; solo_promociones?: boolean; limit?: number; offset?: number }) => client.get<PaginatedProductsResponse>(`/v1/companies/${COMPANY_ID}/products/paginated`, { search: params?.search, categoria_id: params?.categoria_id, supplier_id: params?.supplier_id, activo: params?.activo !== undefined ? params?.activo.toString() : undefined, tipo_producto: params?.tipo_producto, include_inactive: params?.include_inactive ? "true" : undefined, updated_since: params?.updated_since, solo_promociones: params?.solo_promociones ? "true" : undefined, limit: params?.limit, offset: params?.offset }),
    get: (id: string) => client.get<Product>(`/v1/products/${id}`),
    getStats: () => client.get<ProductsStatsResponse>(`/v1/companies/${COMPANY_ID}/products/stats`),
    get360: (id: string) => client.get<Product360Response>(`/v1/products/${id}/360`),
    getNextSku: () => client.get<{ next_sku: string }>("/v1/products/next-sku", { company_id: COMPANY_ID }),
    checkBarcode: (barcode: string, excludeProductId?: string) =>
      client.get<{ exists: boolean; product?: { id: string; sku: string; nombre: string; activo: boolean } }>("/v1/products/check-barcode", {
        barcode,
        exclude_product_id: excludeProductId,
        company_id: COMPANY_ID,
      }),
    create: (data: Partial<Product> & { sku?: string; nombre: string }) => client.post<Product>("/v1/products", { ...data, company_id: COMPANY_ID }),
    update: (id: string, data: Partial<Product>) => client.patch<Product>(`/v1/products/${id}`, data),
    uploadImage: (file: File, productId?: string, sku?: string) => {
      const formData = new FormData()
      formData.append("file", file)
      if (productId) formData.append("product_id", productId)
      if (sku) formData.append("sku", sku)
      return requestMultipart<{ url: string; filename: string }>("/v1/products/upload-image", formData)
    },
    delete: (id: string) => client.delete<void>(`/v1/products/${id}`),
    variants: {
      list: (productId?: string) => client.get<ProductVariant[]>(`/v1/companies/${COMPANY_ID}/variants`, { product_id: productId } as any),
      create: (productId: string, data: { tipo: string; valor: string; sku_variante?: string; codigo_barra?: string; precio_extra?: number; stock?: number }) =>
        client.post<ProductVariant>(`/v1/products/${productId}/variants`, { ...data, company_id: COMPANY_ID }),
      delete: (variantId: string) => client.delete<void>(`/v1/variants/${variantId}`),
    },
    packBarcodes: {
      list: (productId?: string) => client.get<PackBarcode[]>(`/v1/companies/${COMPANY_ID}/pack-barcodes`, { product_id: productId } as any),
      create: (productId: string, data: { codigo_barra: string; etiqueta: string; unidades_por_paquete: number }) =>
        client.post<PackBarcode>(`/v1/products/${productId}/pack-barcodes`, data),
      update: (productId: string, packId: string, data: Partial<{ codigo_barra: string; etiqueta: string; unidades_por_paquete: number; activo: boolean }>) =>
        client.patch<PackBarcode>(`/v1/products/${productId}/pack-barcodes/${packId}`, data),
      delete: (productId: string, packId: string) => client.delete<void>(`/v1/products/${productId}/pack-barcodes/${packId}`),
    },
    fractionation: {
      get: (productId: string) =>
        client.get<FractionationInfoResponse>(`/v1/products/${productId}/fractionation`),
      link: (productId: string, data: { child_product_id: string; factor_conversion: number }) =>
        client.post<{ success: boolean; message: string; fractionation_id: string; factor_conversion: number }>(
          `/v1/products/${productId}/fractionation/link`,
          data
        ),
      quickCreate: (
        productId: string,
        data: { nombre: string; codigo_barra: string; factor_conversion: number; precio_unitario?: number }
      ) =>
        client.post<{
          relacion_id: string;
          factor_conversion: number;
          child_product: {
            id: string;
            sku: string;
            nombre: string;
            codigo_barra: string;
            costo_promedio: number;
            precio_venta: number;
          };
        }>(`/v1/products/${productId}/fractionation/quick-create`, data),
      executeStock: (
        productId: string,
        data: { cantidad_displays: number; sucursal_id?: string; motivo?: string }
      ) =>
        client.post<{
          success: boolean;
          displays_fraccionados: number;
          unidades_ingresadas: number;
          factor_conversion: number;
          deposito: string;
          nuevo_stock_display: number;
          nuevo_stock_unidad: number;
        }>(`/v1/products/${productId}/fractionation/execute-stock`, data),
      unlink: (fractionationId: string) =>
        client.delete<{ message: string }>(`/v1/fractionations/${fractionationId}`),
    },
  },
  inventory: {
    getStockMap: () => client.get<Record<string, number>>(`/v1/companies/${COMPANY_ID}/stock-map`),
    getProductStock: (productId: string) => client.get<any>(`/v1/companies/${COMPANY_ID}/products/${productId}/stock`),
    getStats: () => client.get<InventoryStatsResponse>(`/v1/companies/${COMPANY_ID}/inventory/stats`),
    getLotsExpiries: (params?: { warehouse_id?: string; estado?: string; limit?: number; offset?: number }) =>
      client.get<any>(`/v1/companies/${COMPANY_ID}/inventory/lots/expiries`, params),
    getProductLots: (productId: string) =>
      client.get<any[]>(`/v1/companies/${COMPANY_ID}/inventory/products/${productId}/lots`),
    createProductLot: (productId: string, data: { warehouse_id?: string; referencia?: string; fecha_vencimiento?: string; cantidad?: number; observaciones?: string }) =>
      client.post<any>(`/v1/companies/${COMPANY_ID}/inventory/products/${productId}/lots`, data),
    listMovements: (params?: { product_id?: string; product_ids?: string; warehouse_id?: string; tipo?: string; search?: string; fecha_desde?: string; fecha_hasta?: string; limit?: number; offset?: number }) =>
      client.get<InventoryMovementRecord[]>(`/v1/inventory/movements`, { company_id: COMPANY_ID, ...params } as any),
    getKardexSummary: (params?: { product_id?: string; product_ids?: string; warehouse_id?: string; tipo?: string; search?: string; fecha_desde?: string; fecha_hasta?: string; all_history?: boolean }) =>
      client.get<any>(`/v1/companies/${COMPANY_ID}/inventory/movements/summary`, params as any),
    downloadKardexExcel: (params?: { fecha_desde?: string; fecha_hasta?: string; tipo?: string; product_id?: string; product_ids?: string; warehouse_id?: string; search?: string; all_history?: boolean }, filename = "kardex.xlsx") =>
      downloadAuthenticated(`/v1/companies/${COMPANY_ID}/inventory/movements/export.xlsx`, params, filename),
    downloadKardexPdf: (params?: { fecha_desde?: string; fecha_hasta?: string; tipo?: string; product_id?: string; product_ids?: string; warehouse_id?: string; search?: string; all_history?: boolean }, filename = "kardex.pdf") =>
      downloadAuthenticated(`/v1/companies/${COMPANY_ID}/inventory/movements/export.pdf`, params, filename),
    getAdjustmentMotivos: () => client.get<AdjustmentMotivo[]>("/v1/inventory/adjustment-motivos"),
    listAdjustments: (params?: { warehouse_id?: string; estado?: string; riesgo?: string; limit?: number; offset?: number }) =>
      client.get<InventoryAdjustmentRecord[]>(`/v1/companies/${COMPANY_ID}/adjustments`, params as any),
    getAdjustmentDetail: (id: string) => client.get<InventoryAdjustmentRecord>(`/v1/inventory/adjustments/${id}`),
    updateAdjustmentItem: (adjId: string, itemId: string, data: { cantidad_fisica: number; motivo_modificacion?: string }) =>
      client.patch<InventoryAdjustmentRecord>(`/v1/inventory/adjustments/${adjId}/items/${itemId}`, data),
    createAdjustment: (data: AdjustmentCreatePayload) => client.post<any>(`/v1/inventory/adjustments`, { ...data, company_id: COMPANY_ID }),
    approveAdjustmentGerencia: (id: string, body?: { comentario?: string }) =>
      client.post<{ ok: boolean; estado: string; mensaje: string }>(`/v1/inventory/adjustments/${id}/approve-gerencia`, body || {}),
    approveAdjustmentAdministracion: (id: string, body?: { comentario?: string }) =>
      client.post<{ ok: boolean; estado: string; mensaje: string }>(`/v1/inventory/adjustments/${id}/approve-administracion`, body || {}),
    rejectAdjustment: (id: string, body: { motivo_rechazo: string }) =>
      client.post<{ ok: boolean; estado: string; mensaje: string }>(`/v1/inventory/adjustments/${id}/reject`, body),
    transfers: {
      list: (params?: { warehouse_id?: string; limit?: number; offset?: number }) =>
        client.get<any[]>("/v1/inventory/transfers", { company_id: COMPANY_ID, ...params } as any),
      create: (data: { warehouse_origen_id: string; warehouse_destino_id: string; items: { product_id: string; cantidad: number }[]; observaciones?: string }) =>
        client.post<any>("/v1/inventory/transfers", { ...data, company_id: COMPANY_ID }),
      complete: (transferId: string) =>
        client.post<any>(`/v1/inventory/transfers/${transferId}/complete`),
      quickReplenish: (data: { warehouse_origen_id: string; warehouse_destino_id: string; items: { product_id: string; cantidad: number }[]; observaciones?: string }) =>
        client.post<{ ok: boolean; transfer_id: string; codigo: string; total_unidades: number; productos: any[] }>("/v1/inventory/transfers/quick-replenish", { ...data, company_id: COMPANY_ID }),
    },
    physicalSessions: {
      list: (params?: { warehouse_id?: string; estado?: string; supplier_id?: string; categoria_id?: string; limit?: number; offset?: number }) =>
        client.get<PhysicalSession[]>(`/v1/companies/${COMPANY_ID}/inventory/physical-sessions`, params as any),
      get: (id: string) => client.get<PhysicalSession>(`/v1/inventory/physical-sessions/${id}`),
      getSupplierCategories: (supplierId: string) =>
        client.get<{ id: string; nombre: string; codigo?: string | null; total_productos: number }[]>(
          `/v1/inventory/suppliers/${supplierId}/categories`
        ),
      create: (data: {
        warehouse_id: string;
        tipo: string;
        categoria_id?: string;
        categoria_ids?: string[];
        categoria_nombre?: string;
        product_ids?: string[];
        supplier_id?: string;
        supplier_nombre?: string;
        pasillo?: string;
        descripcion_alcance?: string;
        notas?: string;
        contador_1_nombre?: string;
        contador_2_nombre?: string;
      }) =>
        client.post<any>(`/v1/inventory/physical-sessions`, { ...data, company_id: COMPANY_ID }),
      registerCount: (sessionId: string, itemId: string, data: { cantidad: number; numero_conteo: 1 | 2 }) =>
        client.put<PhysicalSessionItem>(`/v1/inventory/physical-sessions/${sessionId}/items/${itemId}/count`, data),
      reconcileItem: (sessionId: string, itemId: string, data: { cantidad_final: number; nota_reconciliacion?: string }) =>
        client.put<PhysicalSessionItem>(`/v1/inventory/physical-sessions/${sessionId}/items/${itemId}/reconcile`, data),
      close: (sessionId: string) =>
        client.post<{ ok: boolean; mensaje: string; adjustment_id?: string; items_con_diferencia: number; diferencia_total_gs: number }>(`/v1/inventory/physical-sessions/${sessionId}/close`),
      delete: (sessionId: string) =>
        client.delete<{ ok: boolean; mensaje: string }>(`/v1/inventory/physical-sessions/${sessionId}`),
    },
    recordMerma: (data: { warehouse_id: string; product_id: string; cantidad: number; motivo: string; observaciones?: string; lot_id?: string }) =>
      client.post<any>(`/v1/inventory/mermas`, { ...data, company_id: COMPANY_ID }),
    approveAdjustment: (id: string) => client.post<any>(`/v1/inventory/adjustments/${id}/approve`),
    sessions: {
      list: (params?: { area?: string; estado?: string }) => client.get<any[]>("/v1/supermer/inventory/sessions", params),
      get: (id: string) => client.get<any>(`/v1/supermer/inventory/sessions/${id}`),
      create: (data: any) => client.post<any>("/v1/supermer/inventory/sessions", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/inventory/sessions/${id}`, data),
      complete: (id: string) => client.post<any>(`/v1/supermer/inventory/sessions/${id}/complete`),
      items: {
        list: (sessionId: string, params?: { requiere_ajuste?: boolean }) => client.get<any[]>(`/v1/supermer/inventory/sessions/${sessionId}/items`, params),
        create: (sessionId: string, data: any) => client.post<any>(`/v1/supermer/inventory/sessions/${sessionId}/items`, data),
        batchCreate: (sessionId: string, data: any[]) => client.post<any[]>(`/v1/supermer/inventory/sessions/${sessionId}/items/batch`, data),
      },
      adjustments: {
        list: (sessionId: string, params?: { estado?: string }) => client.get<any[]>(`/v1/supermer/inventory/sessions/${sessionId}/adjustments`, params),
        create: (sessionId: string, data: any) => client.post<any>(`/v1/supermer/inventory/sessions/${sessionId}/adjustments`, data),
      },
    },
    items: {
      update: (itemId: string, data: any) => client.put<any>(`/v1/supermer/inventory/items/${itemId}`, data),
    },
    uploadEvidenciaConteo: (file: File) => {
      const fd = new FormData()
      fd.append("file", file)
      return requestMultipart<{ url: string; filename: string }>("/v1/supermer/inventory/upload-evidencia", fd)
    },
    adjustments: {
      approve: (adjId: string) => client.post<any>(`/v1/supermer/inventory/adjustments/${adjId}/approve`),
      reject: (adjId: string) => client.post<any>(`/v1/supermer/inventory/adjustments/${adjId}/reject`),
    },
    dashboard: () => client.get<any>("/v1/supermer/inventory/dashboard"),
  },
  customers: {
    list: (params?: {
      search?: string
      tipo?: string
      activo?: boolean
      exclude_proveedores?: boolean
      updated_since?: string
      country?: string
      extra_club_only?: boolean
      has_offers_only?: boolean
      without_active_offers?: boolean
      exclude_recent_offer_days?: number
      whatsapp_only?: boolean
      sin_whatsapp?: boolean
      inactivos_dias?: number
      archetype?: string
      sort_by?: string
      limit?: number
      offset?: number
    }) => client.get<Customer[]>(`/v1/companies/${COMPANY_ID}/customers`, params),
    get: (id: string) => client.get<Customer>(`/v1/customers/${id}`),
    get360: (id: string) => client.get<any>(`/v1/customer360/profile/${id}`),
    lookupRuc: (doc: string) => client.get<{ ruc: string; ci: string; dv: string; nombre: string; razon_social: string; telefono?: string; email?: string; encontrado_en_db: boolean; fuente: string }>(`/v1/customers/lookup-ruc/${doc}`),
    create: (data: Partial<Customer>) => client.post<Customer>("/v1/customers", { ...data, company_id: COMPANY_ID }),
    update: (id: string, data: Partial<Customer>) => client.patch<Customer>(`/v1/customers/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/customers/${id}`),
  },
  sales: {
    list: (params?: {
      fecha_desde?: string
      fecha_hasta?: string
      desde?: string
      hasta?: string
      estado?: string
      search?: string
      punto_emision?: string
      condicion?: string
      tipo_comprobante?: string
      all_dates?: boolean
      limit?: number
      offset?: number
    }) => client.get<Sale[]>(`/v1/companies/${COMPANY_ID}/sales`, params as any),
    get: (id: string) => client.get<Sale>(`/v1/sales/${id}`),
    create: (data: Partial<Sale> & { items: SaleItem[]; payments?: { forma_pago: string; monto: number; moneda?: string; proveedor?: "bancard" | "dinelco" | "plugpay"; terminal_transaction_id?: string; referencia?: string; cuotas?: number; monto_pyg?: number }[]; admin_override_credito?: boolean }) => client.post<Sale>("/v1/sales", data),
    cancel: (id: string) => client.post<void>(`/v1/sales/${id}/cancel`),
    items: (id: string) => client.get<SaleItem[]>(`/v1/sales/${id}/items`),
    getItems: (id: string) => client.get<SaleItem[]>(`/v1/sales/${id}/items`),
    getCustomerOffers: (customerId: string) => client.get<any[]>(`/v1/sales/customer-offers/${customerId}`),
    getCustomerOffersByQr: (token: string) => client.get<{ customer: any; offers: any[] }>(`/v1/sales/customer-offers/by-qr?token=${encodeURIComponent(token)}`),
    addPayment: (id: string, data: { monto: number; metodo_pago_id?: string; payment_method_id?: string; referencia?: string }) => client.post<any>(`/v1/sales/${id}/payments`, data),
    linkQuote: (id: string, quoteId: string) => client.post<any>(`/v1/sales/${id}/link-quote`, { quote_id: quoteId }),
    linkOrder: (id: string, orderId: string) => client.post<any>(`/v1/sales/${id}/link-order`, { order_id: orderId }),
    attachTicket: (id: string, ticketB64: string) => client.patch<any>(`/v1/sales/${id}/ticket`, { recibo_escpos_b64: ticketB64 }),
    reopenCustomer: (id: string, data: { customer_id?: string | null; autorizado_por_id: string; autorizado_por_nombre: string }) => client.patch<Sale>(`/v1/sales/${id}/customer`, data),
    reopenPayment: (id: string, data: { forma_pago: string; motivo: string; autorizado_por_id: string; autorizado_por_nombre: string; customer_id?: string; voucher?: string; lote?: string; tarjeta_marca?: string; terminal_ip?: string; moneda?: string; monto_moneda?: number; payments?: Array<{ forma_pago: string; monto: number; moneda?: string; voucher?: string; lote?: string; tarjeta_marca?: string }> }) => client.patch<Sale>(`/v1/sales/${id}/payment-method`, data),
  },
  payments: {
    methods: () => client.get<PaymentMethod[]>(`/v1/companies/${COMPANY_ID}/payment-methods`),
    list: () => client.get<Payment[]>(`/v1/companies/${COMPANY_ID}/payments`),
    create: (data: Partial<Payment>) => client.post<Payment>("/v1/payments", data),
  },
  paymentMethods: {
    list: () => client.get<PaymentMethod[]>(`/v1/companies/${COMPANY_ID}/payment-methods`),
    create: (data: Partial<PaymentMethod>) => client.post<PaymentMethod>("/v1/payment-methods", data),
  },
  warehouses: {
    list: () => client.get<Warehouse[]>(`/v1/companies/${COMPANY_ID}/warehouses`),
    create: (data: Partial<Warehouse>) => client.post<Warehouse>("/v1/warehouses", { company_id: COMPANY_ID, ...data }),
    update: (id: string, data: Partial<Warehouse>) => client.put<Warehouse>(`/v1/warehouses/${id}`, data),
    delete: (id: string) => client.delete<{ ok: boolean; message: string }>(`/v1/warehouses/${id}`),
  },
  stock: {
    lowStock: () => client.get<StockItem[]>(`/v1/companies/${COMPANY_ID}/low-stock`),
    listByWarehouse: (warehouseId: string) => client.get<StockItem[]>(`/v1/warehouses/${warehouseId}/stock`),
  },
  caja: {
    revisionCobros: {
      list: <K extends RevisionCobrosTipo>(tipo: K, params?: { desde?: string; hasta?: string }) =>
        client.get<RevisionCobrosItems[K][]>("/v1/caja/revision-cobros", { tipo, ...params }),
      revisar: (tipo: string, id: string) =>
        client.post<{ ok: boolean }>(`/v1/caja/revision-cobros/${tipo}/${id}/revisar`, {}),
    },
    registers: {
      list: () => client.get<CashRegister[]>("/v1/cash-registers"),
      create: (data: Partial<CashRegister>) => client.post<CashRegister>("/v1/cash-registers", data),
      update: (id: string, data: { nombre?: string; codigo?: string; activo?: boolean; cash_drop_threshold?: number; diferencia_maxima_tolerada?: number }) => client.put<CashRegister>(`/v1/cash-registers/${id}`, data),
    },
    sessions: {
      list: (params?: { estado?: string; limit?: number; offset?: number }) => client.get<CashSession[]>("/v1/cash-sessions", { company_id: COMPANY_ID, ...params }),
      create: (data: { cash_register_id?: string; caja_id?: string; user_id?: string; cajero_nombre?: string; monto_apertura: number; monto_apertura_usd?: number; monto_apertura_brl?: number }) => client.post<CashSession>("/v1/cash-sessions", data),
      activeUser: () => client.get<{ id: string; register_id: string; register_nombre: string; register_codigo: string; user_id: string; cajero_nombre: string; monto_apertura: number; monto_apertura_usd: number; monto_apertura_brl: number; fecha_apertura: string; estado: string; total_ventas: number; total_cobrado: number } | null>("/v1/cash-sessions/active-user"),
      pause: (id: string, data?: { motivo?: string }) => client.post<{ success: boolean; id: string; estado: string }>(`/v1/cash-sessions/${id}/pause`, data || {}),
      resume: (id: string, data?: { cash_register_id?: string; punto_emision?: string }) => client.post<{ success: boolean; id: string; estado: string; register_id: string }>(`/v1/cash-sessions/${id}/resume`, data || {}),
      close: (id: string, data: { monto_cierre_real: number; monto_cierre_usd?: number; monto_cierre_brl?: number; observaciones?: string }) => client.post<{ session: CashSession; monto_cierre_esperado: number; diferencia: number; diferencia_usd: number; diferencia_brl: number; requiere_revision: boolean; total_cobrado: number; desglose_formas_pago: { forma_pago: string; moneda: string; monto: number }[]; reconciliation?: any; ticket_text?: string; ticket_escpos_b64?: string; handoff_id?: string }>(`/v1/cash-sessions/${id}/close`, data),
      preCloseSummary: (sessionId: string) => client.get<{ session_id: string; cajero_nombre: string | null; fecha_apertura: string; monto_apertura: number; total_ventas_count: number; total_cobrado_pyg: number; total_donaciones_pyg: number; efectivo_pyg_esperado: number; efectivo_usd_esperado: number; efectivo_brl_esperado: number; monto_cierre_esperado_pyg: number; efectivo_en_gaveta_esperado_pyg: number; efectivo_en_gaveta_esperado_usd: number; efectivo_en_gaveta_esperado_brl: number; desglose_formas_pago: { forma_pago: string; moneda: string; cantidad: number; monto: number }[]; cash_drops: any[]; total_drops_confirmados_pyg: number; total_drops_confirmados_usd: number; total_drops_confirmados_brl: number; reconciliation?: any; ticket_text?: string; ticket_escpos_b64?: string }>(`/v1/cash-sessions/${sessionId}/pre-close-summary`),
      ticketEscpos: (sessionId: string) => client.get<{ session_id: string; ticket_text: string; ticket_escpos_b64: string; reconciliation: any }>(`/v1/cash-sessions/${sessionId}/ticket-escpos`),
      updateFondo: (id: string, data: { monto_apertura: number; monto_apertura_brl?: number; monto_apertura_usd?: number; motivo?: string }) => client.patch<CashSession>(`/v1/cash-sessions/${id}/fondo-inicial`, data),
      surpriseAudit: (sessionId: string, data: { monto_contado_pyg: number; monto_contado_brl?: number; monto_contado_usd?: number; desglose?: any; observaciones?: string }) => client.post<any>(`/v1/cash-sessions/${sessionId}/surprise-audit`, data),
      listSurpriseAudits: (sessionId: string) => client.get<CashSurpriseAuditItem[]>(`/v1/cash-sessions/${sessionId}/surprise-audits`),
    },
    cashierFunds: {
      list: () => client.get<CashierFundAssignmentItem[]>("/v1/caja/cashier-funds"),
      assign: (data: { user_id: string; monto_pyg: number; monto_brl: number; monto_usd?: number; debitar_de_boveda?: boolean; observaciones?: string }) => client.post<any>("/v1/caja/cashier-funds", data),
      return: (assignmentId: string, data: { monto_pyg?: number; monto_brl?: number; monto_usd?: number; desactivar_asignacion?: boolean; ingresar_a_boveda?: boolean; observaciones?: string }) => client.post<any>(`/v1/caja/cashier-funds/${assignmentId}/return`, data),
    },
    sessionsSummary: (params?: { estado?: string; register_id?: string; limit?: number; offset?: number; fecha_desde?: string; fecha_hasta?: string; cajero_nombre?: string; user_id?: string; search?: string }) =>
      client.get<{ id: string; register_id: string; user_id: string; cajero_nombre: string | null; fecha_apertura: string; fecha_cierre: string | null; monto_apertura: number; monto_apertura_brl?: number; monto_apertura_usd?: number; monto_cierre: number | null; monto_cierre_esperado: number | null; diferencia: number | null; diferencia_usd: number | null; diferencia_brl: number | null; monto_cobrado: number; estado: string; cash_drop_alert: boolean; cash_drop_warning: boolean; cash_drop_threshold: number | null; efectivo_acumulado: number; efectivo_usd_acumulado: number; efectivo_brl_acumulado: number; ultimo_cash_drop_at: string | null }[]>(
        "/v1/cash-sessions-summary", { company_id: COMPANY_ID, ...params } as any
      ),
    sessionSales: (sessionId: string) =>
      client.get<{
        session: {
          id: string
          register_id: string
          register_nombre: string
          register_codigo: string
          cajero_nombre: string
          user_id: string | null
          fecha_apertura: string | null
          fecha_cierre: string | null
          fecha_apertura_local: string
          fecha_cierre_local: string
          estado: string
          observaciones?: string | null
        }
        totales: {
          total_ventas_gs: number
          cantidad_ventas: number
          ticket_promedio_gs: number
          total_descuentos_gs: number
          total_donaciones_gs: number
          total_iva_10_gs: number
          total_iva_5_gs: number
          total_exenta_gs: number
          cantidad_anuladas: number
          total_anuladas_gs: number
          fondo_apertura_gs: number
          fondo_apertura_brl: number
          fondo_apertura_usd: number
          ventas_efectivo_gs: number
          ventas_no_efectivo_gs: number
          total_drops_gs: number
          esperado_gaveta_gs: number
          declarado_gaveta_gs: number
          diferencia_gs: number
          tasa_brl: number
          tasa_usd: number
        }
        desglose_medios: { clave: string; label: string; monto_formateado: string; monto_gs: number }[]
        reconciliation?: any
        sales: {
          id: string
          numero: string
          numero_interno?: string
          fecha: string | null
          fecha_local: string
          hora_local: string
          tipo_comprobante: string
          condicion: string
          estado: string
          cliente_nombre: string
          cliente_ruc: string
          subtotal: number
          descuento: number
          total: number
          monto_donacion: number
          iva_10: number
          iva_5: number
          base_exenta: number
          items_count: number
          pagos: { forma_pago: string; moneda: string; monto: number }[]
          forma_pago_resumen: string
        }[]
      }>(`/v1/cash-sessions/${sessionId}/sales`),
    paymentBreakdown: (sessionId: string) => client.get<{ pyg: { forma_pago: string; cantidad: number; monto: number; porcentaje: number }[]; otras_monedas: { forma_pago: string; moneda: string; cantidad: number; monto: number }[] }>(`/v1/cash-sessions/${sessionId}/payment-breakdown`),
    cashAdvances: {
      create: (sessionId: string, data: {
        monto: number; opcion: 1 | 2; origen: "terminal" | "manual"; codigo_autorizacion: string
        nro_referencia?: string; issuer_id?: string; nombre_tarjeta?: string; pan_ultimos4?: string
        terminal?: string; terminal_ip?: string; punto_emision?: string; sale_id?: string
        supervisor_id?: string; cargo_cliente_gs?: number; observaciones?: string; raw_response?: Record<string, unknown>
      }) => client.post<{ id: string; monto: number; codigo_autorizacion?: string; comision_gs: number; comision_activa: boolean; cargo_cliente_gs: number; supervisor_nombre?: string; created_at?: string }>(`/v1/cash-sessions/${sessionId}/cash-advances`, data),
      list: (sessionId: string) => client.get<any[]>(`/v1/cash-sessions/${sessionId}/cash-advances`),
    },
    cashDrop: (sessionId: string, data: { monto: number; monto_usd?: number; monto_brl?: number; observaciones?: string }) => client.post<any>(`/v1/cash-sessions/${sessionId}/cash-drop`, data),
    cashDropRequests: {
      list: (estado?: string) => client.get<any[]>("/v1/cash-drop-requests", { company_id: COMPANY_ID, estado } as any),
      confirm: (id: string, data: { confirmado_por: string; confirmado_por_nombre: string; monto_confirmado_pyg?: number; monto_confirmado_usd?: number; monto_confirmado_brl?: number }) => client.post<any>(`/v1/cash-drop-requests/${id}/confirm`, data),
      reject: (id: string, motivo: string) => client.post<any>(`/v1/cash-drop-requests/${id}/reject`, { motivo }),
    },
    openSession: (data: { caja_id: string; monto_apertura: number }) => client.post<CashSession>("/v1/cash-sessions/open", data),
    closeSession: (id: string, data: { monto_cierre: number; observaciones?: string }) => client.post<CashSession>(`/v1/cash-sessions/${id}/close`, data),
    registerMovements: (params?: { tipo?: string }) => client.get<{ id: string; register_id: string; tipo: string; monto: number; moneda: string; fecha: string; usuario: string; observaciones: string }[]>("/v1/cash-register-movements", { company_id: COMPANY_ID, ...params } as any),
    handoffs: {
      list: (params?: { estado?: string }) => client.get<CashHandoff[]>("/v1/cash-handoffs", params as any),
      confirm: (id: string, data: { recibido_por: string; recibido_por_nombre: string; monto_confirmado_pyg?: number; monto_confirmado_usd?: number; monto_confirmado_brl?: number }) => client.post<CashHandoff>(`/v1/cash-handoffs/${id}/confirm`, data),
    },
    cajeros: {
      performance: () => client.get<{ cajero_nombre: string; total_cierres: number; monto_total_manejado: number; diferencia_acumulada: number; diferencia_promedio: number; cierres_con_revision: number; pct_con_revision: number; ultimo_cierre: string | null }[]>("/v1/caja/cajeros/performance"),
    },
    treasuryRemittances: {
      pendingSobres: () => client.get<{ id: string; tipo_sobre: string; referencia_id: string; caja_codigo?: string; caja_nombre?: string; cajero_nombre?: string; monto_pyg: number; monto_usd: number; monto_brl: number; ticket_numero?: string; fecha: string }[]>("/v1/caja/supervisor/pending-sobres"),
      create: (data: { item_ids: string[]; observaciones?: string }) => client.post<any>("/v1/caja/treasury-remittances", data),
      list: (estado?: string) => client.get<any[]>("/v1/caja/treasury-remittances", estado ? { estado } : undefined),
      get: (id: string) => client.get<any>(`/v1/caja/treasury-remittances/${id}`),
      receive: (id: string, data?: { observaciones?: string }) => client.post<any>(`/v1/caja/treasury-remittances/${id}/receive`, data || {}),
    },
    downloadArqueoConsolidadoPdf: (fecha_desde: string, fecha_hasta: string) =>
      downloadAuthenticated("/v1/caja/export/arqueo.pdf", { fecha_desde, fecha_hasta }, `acta_arqueo_consolidado_${fecha_desde}_${fecha_hasta}.pdf`),
    downloadCierrePdf: (sessionId: string) =>
      downloadAuthenticated(`/v1/cash-sessions/${sessionId}/export/cierre.pdf`, undefined, `cierre_caja_${sessionId.slice(0, 8)}.pdf`),
    downloadSessionSalesPdf: (sessionId: string, filename?: string) =>
      downloadAuthenticated(`/v1/cash-sessions/${sessionId}/sales/export.pdf`, undefined, filename || `ventas_${sessionId.slice(0, 8)}.pdf`),
    sessionPunteo: (sessionId: string) => client.get<any>(`/v1/cash-sessions/${sessionId}/punteo`),
    savePunteoAudit: (sessionId: string, data: { items: any[]; observaciones_dictamen?: string; diferencia_vouchers_gs?: number; monto_recibido_pyg?: number; monto_recibido_brl?: number; monto_recibido_usd?: number; observaciones_efectivo?: string }) =>
      client.post<any>(`/v1/cash-sessions/${sessionId}/punteo/asentar`, data),
    confirmSessionCash: (sessionId: string, data: { monto_recibido_pyg: number; monto_recibido_brl?: number; monto_recibido_usd?: number; observaciones?: string; ajustar_declarado?: boolean }) =>
      client.post<any>(`/v1/cash-sessions/${sessionId}/confirm-cash-reception`, data),
    updateSessionRendicion: (sessionId: string, data: { monto_cierre_real: number; monto_cierre_brl?: number; monto_cierre_usd?: number; motivo?: string }) =>
      client.patch<any>(`/v1/cash-sessions/${sessionId}/rendicion`, data),
    downloadSessionPunteoPdf: (sessionId: string) =>
      downloadAuthenticated(`/v1/cash-sessions/${sessionId}/export/punteo.pdf`, undefined, `planilla_punteo_${sessionId.slice(0, 8)}.pdf`),
    downloadActaVerificacionPdf: (sessionId: string, filename?: string) =>
      downloadAuthenticated(`/v1/cash-sessions/${sessionId}/export/acta-verificacion.pdf`, undefined, filename || `acta_verificacion_${sessionId.slice(0, 8)}.pdf`),
    paymentAdjustments: {
      create: (sessionId: string, data: {
        origen_forma_pago?: string
        destino_canal_key: string
        monto_gs: number
        nro_comprobante?: string
        banco_entidad?: string
        titular?: string
        codigo_autorizacion?: string
        ticket_numero?: string
        sale_id?: string
        motivo?: string
        voucher_id?: string
      }) => client.post<any>(`/v1/cash-sessions/${sessionId}/punteo/ajustes`, data),
      list: (sessionId: string) => client.get<any[]>(`/v1/cash-sessions/${sessionId}/punteo/ajustes`),
      delete: (sessionId: string, adjustmentId: string) => client.delete<any>(`/v1/cash-sessions/${sessionId}/punteo/ajustes/${adjustmentId}`),
      listNotasCredito: (params?: { search?: string; session_id?: string; limit?: number }) =>
        client.get<any[]>(`/v1/cash-sessions/notas-credito-emitidas`, params as any),
      listValesConvenio: (params?: { search?: string; convenio?: string; limit?: number }) =>
        client.get<any[]>(`/v1/cash-sessions/vales-convenio-disponibles`, params as any),
    },

    bankMappings: {
      list: () => client.get<{
        id: string
        canal_key: string
        canal_label: string
        bank_account_id?: string | null
        banco_nombre?: string | null
        numero_cuenta?: string | null
        moneda?: string | null
        comision_porcentaje?: number
        comision_fija_gs?: number
        plazo_acreditacion_dias?: number
        tipo_plazo?: string
        comision_activa?: boolean
        cargo_cliente_porcentaje?: number
        cargo_cliente_minimo_gs?: number
        activo: boolean
      }[]>("/v1/caja/config/bank-mappings"),
      update: (canalKey: string, data: {
        bank_account_id?: string | null
        comision_porcentaje?: number
        comision_fija_gs?: number
        plazo_acreditacion_dias?: number
        tipo_plazo?: string
        comision_activa?: boolean
        cargo_cliente_porcentaje?: number
        cargo_cliente_minimo_gs?: number
        activo?: boolean
      }) => client.put<any>(`/v1/caja/config/bank-mappings/${canalKey}`, data),
      audit: (params?: { desde?: string; hasta?: string }) =>
        client.get<{
          desde: string
          hasta: string
          total_bruto_pos: number
          total_comision_teorica: number
          total_neto_esperado: number
          total_acreditado_real: number
          total_desvio_gs: number
          canales: Array<{
            canal_key: string
            canal_label: string
            banco_nombre?: string | null
            numero_cuenta?: string | null
            tasa_configurada_pct: number
            comision_fija_gs: number
            total_bruto_pos: number
            comision_teorica: number
            neto_esperado: number
            total_acreditado_real: number
            comision_real_retenida: number
            tasa_real_efectiva_pct: number
            desvio_monto_gs: number
            desvio_pct: number
            transacciones_count: number
            conciliadas_count: number
            estado: "CONFORME" | "DESVIO_LEVE" | "SOBRECOBRO" | "FAVORABLE" | "PENDIENTE_EXTRACTO" | "SIN_MOVIMIENTOS"
          }>
        }>("/v1/caja/config/bank-mappings/audit", params as any),
    },
    shortageConfig: {
      get: () => client.get<{ umbral_aprobacion_gs: number; requerir_aprobacion_siempre: boolean; permitir_cuotas: boolean; max_cuotas: number }>("/v1/caja/config/shortages"),
      update: (data: { umbral_aprobacion_gs?: number; requerir_aprobacion_siempre?: boolean; permitir_cuotas?: boolean; max_cuotas?: number }) =>
        client.put<any>("/v1/caja/config/shortages", data),
    },
    incorporateVaultAndBanks: (sessionId: string, data?: { observaciones?: string }) =>
      client.post<any>(`/v1/cash-sessions/${sessionId}/incorporar-boveda-bancos`, data || {}),
    shortages: {
      list: (estado?: string) => client.get<any[]>("/v1/caja/shortages", estado ? { estado } : undefined),
      resolve: (requestId: string, data: { accion: string; cuotas?: number; periodo_nomina?: string; observaciones?: string }) =>
        client.post<any>(`/v1/caja/shortages/${requestId}/resolver`, data),
    },
    reports: {
      salesByCashier: (params: { fecha_desde: string; fecha_hasta: string; cajero_nombre?: string }) =>
        client.get<{
          fecha_desde: string
          fecha_hasta: string
          cajero_filtro?: string
          totales: {
            total_ventas: number
            total_tickets: number
            total_descuentos: number
            ticket_promedio_general: number
            total_cajeros_activos: number
          }
          cajeros: {
            cajero_nombre: string
            cantidad_tickets: number
            total_ventas: number
            total_descuentos: number
            ticket_promedio: number
            cantidad_turnos: number
            primera_venta: string | null
            ultima_venta: string | null
          }[]
        }>("/v1/caja/reports/sales-by-cashier", params as any),
      downloadSalesByCashierPdf: (fecha_desde: string, fecha_hasta: string, cajero_nombre?: string) =>
        downloadAuthenticated("/v1/caja/reports/sales-by-cashier/export.pdf", { fecha_desde, fecha_hasta, ...(cajero_nombre ? { cajero_nombre } : {}) }, `ventas_por_cajero_${fecha_desde}_${fecha_hasta}.pdf`),
      salesByPaymentMethod: (params: { fecha_desde: string; fecha_hasta: string }) =>
        client.get<{
          fecha_desde: string
          fecha_hasta: string
          total_recaudado_pyg: number
          total_operaciones: number
          efectivo_brl_recaudado: number
          efectivo_usd_recaudado: number
          medios_pago: {
            key: string
            label: string
            moneda: string
            monto: number
            operaciones: number
            porcentaje: number
          }[]
        }>("/v1/caja/reports/sales-by-payment-method", params as any),
      downloadSalesByPaymentMethodPdf: (fecha_desde: string, fecha_hasta: string) =>
        downloadAuthenticated("/v1/caja/reports/sales-by-payment-method/export.pdf", { fecha_desde, fecha_hasta }, `ventas_por_medio_pago_${fecha_desde}_${fecha_hasta}.pdf`),
    },
  },
  vault: {
    dashboard: (params?: { fecha_corte?: string }) => client.get<VaultDashboard>("/v1/vault/dashboard", params as any),
    entries: (params?: { estado?: string }) => client.get<VaultEntry[]>("/v1/vault/entries", params as any),
    kardex: (params?: { moneda?: string; fecha_desde?: string; fecha_hasta?: string }) =>
      client.get<{
        moneda: string
        saldo_actual: number
        total_ingresos: number
        total_egresos: number
        cantidad_movimientos: number
        movimientos: {
          id: string
          fecha: string
          fecha_str: string
          tipo: "ingreso" | "egreso"
          concepto: string
          origen: string
          referencia: string
          monto_ingreso: number
          monto_egreso: number
          saldo_acumulado: number
          estado: string
          usuario?: string
          observaciones?: string
          detalles?: any
        }[]
      }>("/v1/vault/kardex", params as any),
    deposit: (data: { entry_ids: string[]; bank_transaction_id?: string }) => client.post<{ deposited?: boolean; depositadas?: number; pending_approval?: boolean; request_id?: string; monto_total_pyg?: number }>("/v1/vault/deposit", data),
    depositToBank: (data: { entry_ids: string[]; bank_account_id: string; numero_boleta: string; transportadora?: string; fecha_deposito?: string; observaciones?: string }) => client.post<any>("/v1/vault/deposit-to-bank", data),
    depositAmountToBank: (data: { monto_pyg: number; bank_account_id: string; numero_boleta: string; transportadora?: string; fecha_deposito?: string; observaciones?: string }) => client.post<any>("/v1/vault/deposit-amount-to-bank", data),
    exchange: (data: {
      moneda_origen: string
      monto_origen: number
      moneda_destino: string
      cotizacion: number
      monto_destino?: number
      entidad_motivo?: string
      observaciones?: string
    }) => client.post<{
      success: boolean
      message: string
      canje: {
        moneda_origen: string
        monto_origen: number
        moneda_destino: string
        monto_destino: number
        cotizacion: number
        entidad_motivo?: string
        fecha: string
        usuario: string
      }
      saldos_actualizados: {
        pyg: number
        brl: number
        usd: number
      }
    }>("/v1/vault/exchange", data),
    depositApprovals: {
      list: (estado?: string) => client.get<{ id: string; entry_ids: string[]; monto_total_pyg: number; estado: string; aprobado_supervisor_id: string | null; aprobado_gerente_id: string | null; created_at: string }[]>("/v1/vault/deposit-approvals", estado ? { estado } : undefined),
      approve: (id: string) => client.post<{ success: boolean; completo: boolean }>(`/v1/vault/deposit-approvals/${id}/approve`, {}),
      reject: (id: string, motivo: string) => client.post<{ success: boolean }>(`/v1/vault/deposit-approvals/${id}/reject`, { motivo }),
    },
    pettyFund: {
      get: () => client.get<VaultPettyFundData>("/v1/vault/petty-fund"),
      adjust: (data: { monto_ajuste_pyg: number; tipo: "aumento" | "disminucion"; afectar_boveda_recaudacion?: boolean; motivo: string }) => client.post<any>("/v1/vault/petty-fund/adjust", data),
      audit: (data: { monto_contado_pyg: number; desglose?: any; observaciones?: string; ajustar_saldo?: boolean }) => client.post<any>("/v1/vault/petty-fund/audit", data),
      listAudits: () => client.get<VaultPettyFundAuditItem[]>("/v1/vault/petty-fund/audits"),
    },
  },
  branches: {
    list: () => client.get<Branch[]>("/v1/branches"),
    get: (id: string) => client.get<Branch>(`/v1/branches/${id}`),
    create: (data: Partial<Branch>) => client.post<Branch>("/v1/branches", data),
    update: (id: string, data: Partial<Branch>) => client.patch<Branch>(`/v1/branches/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/branches/${id}`),
    prices: {
      list: (branchId?: string) => branchId
        ? client.get<BranchPrice[]>(`/v1/branches/${branchId}/prices`)
        : client.get<BranchPrice[]>("/v1/branches/prices"),
      upsert: (data: { branch_id: string; product_id: string; precio: number }) => client.post<BranchPrice>("/v1/branches/prices", data),
      delete: (id: string) => client.delete<void>(`/v1/branches/prices/${id}`),
    },
    transfers: {
      list: (params?: { estado?: string }) => client.get<BranchTransfer[]>("/v1/branches/transfers", params),
      get: (id: string) => client.get<BranchTransfer>(`/v1/branches/transfers/${id}`),
      create: (data: { origen_branch_id: string; destino_branch_id: string; notas?: string; transportista?: string; items: { product_id: string; cantidad: number; costo_unitario?: number }[] }) => client.post<BranchTransfer>("/v1/branches/transfers", data),
      send: (id: string) => client.post<BranchTransfer>(`/v1/branches/transfers/${id}/send`),
      receive: (id: string, data: { items: { item_id: string; cantidad_recibida: number }[] }) => client.post<BranchTransfer>(`/v1/branches/transfers/${id}/receive`, data),
    },
    dashboard: () => client.get<ConsolidatedDashboard>("/v1/branches/dashboard"),
  },
  creditAccounts: {
    list: (params?: { activo?: boolean }) => client.get<CreditAccount[]>("/v1/credit-accounts", params),
    get: (id: string) => client.get<CreditAccount>(`/v1/credit-accounts/${id}`),
    create: (data: Partial<CreditAccount>) => client.post<CreditAccount>("/v1/credit-accounts", data),
    update: (id: string, data: { limite_credito?: number; activo?: boolean }) => client.patch<CreditAccount>(`/v1/credit-accounts/${id}`, data),
    getByCustomer: (customerId: string) => client.get<CreditAccount>(`/v1/credit-accounts/customer/${customerId}`),
    movements: (id: string) => client.get<CreditMovement[]>(`/v1/credit-accounts/${id}/movements`),
    payment: (id: string, data: { monto: number; metodo_pago_id?: string; observaciones?: string }) => client.post<CreditAccount>(`/v1/credit-accounts/${id}/payment`, data),
    getMoraConfig: () => client.get<MoraConfig>("/v1/credit-accounts/mora/config"),
    updateMoraConfig: (data: MoraConfig) => client.patch<MoraConfig>("/v1/credit-accounts/mora/config", data),
    previewMora: () => client.get<MoraPreviewResponse>("/v1/credit-accounts/mora/preview"),
    applyMora: () => client.post<{ aplicados: number; total: number }>("/v1/credit-accounts/mora/aplicar"),
    getDunningConfig: () => client.get<DunningConfig>("/v1/credit-accounts/dunning/config"),
    updateDunningConfig: (data: DunningConfig) => client.patch<DunningConfig>("/v1/credit-accounts/dunning/config", data),
    previewDunning: () => client.get<DunningPreviewResponse>("/v1/credit-accounts/dunning/preview"),
    runDunning: () => client.post<{ enviados: number; omitidos: number }>("/v1/credit-accounts/dunning/run"),
  },
  customerAdvances: {
    list: (params?: { customer_id?: string }) => client.get<CustomerAdvance[]>("/v1/customer-advances", params),
    create: (data: { customer_id: string; monto: number; forma_pago?: string; referencia?: string; observaciones?: string }) => client.post<CustomerAdvance>("/v1/customer-advances", data),
    getBalance: (customerId: string) => client.get<{ customer_id: string; monto_disponible: number }>(`/v1/customer-advances/customer/${customerId}/balance`),
    apply: (advanceId: string, data: { accounts_receivable_id: string; monto: number }) => client.post<{ success: boolean; monto_disponible_restante: number; saldo_pendiente_documento: number; estado_documento: string }>(`/v1/customer-advances/${advanceId}/apply`, data),
  },
  creditApprovalRequests: {
    list: (params?: { estado?: string }) => client.get<any[]>("/v1/credit-approval-requests", params),
    approve: (id: string) => client.post<{ success: boolean; completo: boolean }>(`/v1/credit-approval-requests/${id}/approve`),
    reject: (id: string, motivo: string) => client.post<{ success: boolean }>(`/v1/credit-approval-requests/${id}/reject`, { motivo }),
  },
  writeoffRequests: {
    list: (params?: { estado?: string }) => client.get<WriteoffRequest[]>("/v1/receivable-writeoff-requests", params),
    create: (data: { accounts_receivable_id: string; motivo: string }) => client.post<{ success: boolean }>("/v1/receivable-writeoff-requests", data),
    approve: (id: string) => client.post<{ success: boolean; completo: boolean }>(`/v1/receivable-writeoff-requests/${id}/approve`),
    reject: (id: string, motivo: string) => client.post<{ success: boolean }>(`/v1/receivable-writeoff-requests/${id}/reject`, { motivo }),
  },
  logistics: {
    deliveries: {
      list: () => client.get<Delivery[]>("/v1/logistics/deliveries"),
      create: (data: Partial<Delivery>) => client.post<Delivery>("/v1/logistics/deliveries", data),
    },
    routes: {
      list: () => client.get<Route[]>("/v1/logistics/routes"),
      create: (data: Partial<Route>) => client.post<Route>("/v1/logistics/routes", data),
    },
  },
  notifications: {
    listTemplates: () => client.get<NotificationTemplate[]>("/v1/notifications/templates"),
    createTemplate: (data: Partial<NotificationTemplate>) => client.post<NotificationTemplate>("/v1/notifications/templates", data),
    updateTemplate: (id: string, data: Partial<NotificationTemplate>) => client.put<NotificationTemplate>(`/v1/notifications/templates/${id}`, data),
    deleteTemplate: (id: string) => client.delete<void>(`/v1/notifications/templates/${id}`),
    getPreferences: () => client.get<UserNotificationPreference[]>("/v1/notifications/preferences"),
    savePreference: (data: Partial<UserNotificationPreference>) => client.put<UserNotificationPreference>("/v1/notifications/preferences", data),
    listNotifications: (params?: { unread_only?: boolean; limit?: number; offset?: number }) => client.get<{ notifications: Notification[]; total: number; unread_count: number }>("/v1/notifications/notifications", { unread_only: params?.unread_only?.toString(), limit: params?.limit?.toString(), offset: params?.offset?.toString() }),
    getUnreadCount: () => client.get<{ count: number }>("/v1/notifications/notifications/unread-count"),
    markAsRead: (ids: string[]) => client.post<void>("/v1/notifications/notifications/mark-read", { notification_ids: ids }),
    markAllAsRead: () => client.post<void>("/v1/notifications/notifications/mark-all-read"),
    deleteNotification: (id: string) => client.delete<void>(`/v1/notifications/notifications/${id}`),
  },
  whatsapp: {
    getStatus: () => client.get<{ success: boolean; state: string; connected: boolean; instance: string; gateway_url: string }>("/v1/whatsapp/status"),
    connect: () => client.post<{ qrcode?: string; pairing_code?: string; state: string; connected: boolean }>("/v1/whatsapp/connect"),
    disconnect: () => client.post<{ success: boolean }>("/v1/whatsapp/disconnect"),
    sendTestMessage: (data: { phone: string; message: string; media_url?: string; provider?: string; template_name?: string; template_language?: string; template_params?: string[] }) => client.post<{ success: boolean; message_id?: string }>("/v1/whatsapp/test", data),
    getMetaStatus: () => client.get<any>("/v1/whatsapp/meta/status"),
    saveMetaConfig: (data: {
      phone_number_id?: string
      waba_id?: string
      verify_token?: string
      access_token?: string
      app_secret?: string
      api_version?: string
      order_alert_phones?: string
      delivery_charge_enabled?: boolean
      delivery_fee_pyg?: number
      delivery_free_min_pyg?: number
    }) => client.post<any>("/v1/whatsapp/meta/config", data),
    getDeliverySettings: () =>
      client.get<{
        delivery_charge_enabled: boolean
        delivery_fee_pyg: number
        delivery_free_min_pyg: number
      }>("/v1/whatsapp/delivery-settings"),
    updateDeliverySettings: (data: {
      delivery_charge_enabled?: boolean
      delivery_fee_pyg?: number
      delivery_free_min_pyg?: number
    }) =>
      client.put<{
        success: boolean
        delivery_charge_enabled: boolean
        delivery_fee_pyg: number
        delivery_free_min_pyg: number
      }>("/v1/whatsapp/delivery-settings", data),
    getMetaTemplates: () => client.get<{ configured: boolean; items: any[]; error?: string }>("/v1/whatsapp/meta/templates"),
    createMetaTemplate: (data: { name: string; category: string; language: string; body_text: string; examples?: string[] }) => client.post<any>("/v1/whatsapp/meta/templates", data),
    sendMetaTest: (data: { phone: string; message?: string; template_name?: string; template_language?: string; template_params?: string[] }) => client.post<any>("/v1/whatsapp/meta/test", data),
    sendMetaTeExtranamos: (data: {
      customer_id?: string
      customer_ids?: string[]
      dias_validez?: number
      language?: string
      offer_summary?: string
      template_name?: string
      auto_activate_offers?: boolean
      auto_products_count?: number
      auto_discount_pct?: number
      selected_offers?: Array<{
        product_id: string
        tipo: "descuento_porcentaje" | "precio_fijo"
        valor: number
      }>
      dry_run?: boolean
    }) =>
      client.post<{ sent: number; failed: number; deduplicated_phones?: number; dry_run?: boolean; items: any[]; errors: any[] }>("/v1/whatsapp/meta/te-extranamos", data),
    getMetaCampaignsAnalytics: (days: number = 30) =>
      client.get<{
        kpis: {
          total_sent: number
          delivered: number
          read: number
          failed: number
          clicked: number
          click_rate_pct: number
          redeemed_customers: number
          conversion_rate_pct: number
          clicks_by_button: Record<string, number>
        }
        items: Array<{
          id: string
          sent_at_py: string
          customer_id: string | null
          customer_name: string
          phone: string
          extra_club: boolean
          template: string
          status: string
          clicked: boolean
          clicked_button: string | null
          clicked_at_py: string | null
          active_offers: number
          redeemed_offers: number
          pending_cart_numero?: string | null
          confirmed_cart_numero?: string | null
          summary: string
        }>
      }>(`/v1/whatsapp/meta/campaigns-analytics?days=${days}`),
    remindAbandonedCarts: (minMinutes: number = 35) =>
      client.post<{ reminded_count: number; items: Array<{ phone: string; order_numero: string; total: number }> }>(
        `/v1/whatsapp/meta/remind-abandoned-carts?min_minutes=${minMinutes}`,
        {}
      ),
    updateOrderItemQuantities: (orderId: string, items: Array<{ id: string; cantidad: number }>) =>
      client.patch<{ success: boolean; order_id: string; total: number }>(
        `/v1/whatsapp/meta/order-items/${orderId}`,
        { items }
      ),
    sendOrderPaymentQr: (orderId: string, method: "bancard_qr" | "plugpay_pix") =>
      client.post<{ success: boolean; order_numero: string; total: number; phone: string; method: string }>(
        "/v1/whatsapp/meta/send-order-payment-qr",
        { order_id: orderId, method }
      ),
    sendMetaVirtualCard: (data: { customer_id?: string; phone?: string; documento?: string; nombre?: string; ciudad?: string; language?: string }) =>
      client.post<{ success: boolean; customer_id: string; razon_social: string; extra_club_numero: string; tsje_verified: boolean; message_id?: string }>("/v1/whatsapp/meta/send-virtual-card", data),
    getConfig: () => client.get<WhatsAppConfig>("/v1/whatsapp/config"),
    saveConfig: (data: Partial<WhatsAppConfig>) => client.put<WhatsAppConfig>("/v1/whatsapp/config", data),
    testMessage: (data: { to: string; message: string }) => client.post<{ message: string }>("/v1/whatsapp/config/test", data),
    listConversations: (params?: { inbox?: string; department?: string; assigned_user_id?: string; sender_user_id?: string; fecha_desde?: string; fecha_hasta?: string; search?: string; status?: string; limit?: number; offset?: number }) =>
      client.get<WhatsAppConversation[]>("/v1/whatsapp/conversations", params),
    getConversation: (id: string) => client.get<WhatsAppConversation>(`/v1/whatsapp/conversations/${id}`),
    getCustomerProfile: (convId: string) => client.get<CustomerProfile>(`/v1/whatsapp/conversations/${convId}/customer-profile`),
    getMessages: (convId: string) => client.get<WhatsAppMessage[]>(`/v1/whatsapp/conversations/${convId}/messages`),
    uploadMedia: (file: File) => {
      const formData = new FormData()
      formData.append("file", file)
      return requestMultipart<{ url: string; filename: string; media_type: string; size: number }>("/v1/whatsapp/upload-media", formData)
    },
    sendMessage: (convId: string, data: { content?: string; media_url?: string }) => client.post<WhatsAppMessage>(`/v1/whatsapp/conversations/${convId}/messages`, data),
    takeConversation: (convId: string) => client.post<{ status: string; handling_mode: string; assigned_to: string }>(`/v1/whatsapp/conversations/${convId}/take`),
    assignConversation: (convId: string, data: { assigned_user_id?: string | null; department?: string | null; internal_note?: string }) =>
      client.post<{ status: string; assigned_user_name?: string; department?: string }>(`/v1/whatsapp/conversations/${convId}/assign`, data),
    releaseToBot: (convId: string) => client.post<{ status: string; handling_mode: string }>(`/v1/whatsapp/conversations/${convId}/release-to-bot`),
    resolveConversation: (convId: string) => client.post<{ status: string; handling_mode: string }>(`/v1/whatsapp/conversations/${convId}/resolve`),
    addInternalNote: (convId: string, content: string) => client.post<WhatsAppMessage>(`/v1/whatsapp/conversations/${convId}/internal-note`, { content }),
    listAgents: () => client.get<{ id: string; nombre: string; email: string; rol: string; foto_url?: string }[]>("/v1/whatsapp/agents"),
    archiveConversation: (id: string) => client.put<void>(`/v1/whatsapp/conversations/${id}/archive`),
    deleteConversation: (id: string) => client.delete<{ status: string; deleted: number }>(`/v1/whatsapp/conversations/${id}`),
    cleanupTests: () => client.delete<{ status: string; deleted_count: number }>("/v1/whatsapp/conversations/cleanup/tests"),
    listTemplates: () => client.get<WhatsAppTemplate[]>("/v1/whatsapp/templates"),
    seedTemplates: () => client.post<WhatsAppTemplate[]>("/v1/whatsapp/templates/seed"),
    createTemplate: (data: Partial<WhatsAppTemplate>) => client.post<WhatsAppTemplate>("/v1/whatsapp/templates", data),
    updateTemplate: (id: string, data: Partial<WhatsAppTemplate>) => client.put<WhatsAppTemplate>(`/v1/whatsapp/templates/${id}`, data),
    deleteTemplate: (id: string) => client.delete<void>(`/v1/whatsapp/templates/${id}`),
    craftTemplateWithAi: (data: {
      tipo: string
      current_content?: string
      prompt_instruction?: string
      available_variables?: string[]
    }) => client.post<{ status: string; crafted_content: string; model_used: string }>("/v1/whatsapp/templates/craft-ai", data),
    getStats: () => client.get<WhatsAppStats>("/v1/whatsapp/stats"),
    getChatbotConfig: () => client.get<{
      bot_name: string
      auto_reply: boolean
      welcome_message: string
      out_of_hours_message: string
      business_hours_start: string
      business_hours_end: string
      business_days: string[]
      modules_enabled: {
        catalog_search: boolean
        extraclub_points: boolean
        order_tracking: boolean
        supermarket_info: boolean
        human_handoff: boolean
      }
    }>("/v1/whatsapp/chatbot-config"),
    saveChatbotConfig: (data: any) => client.put<{ status: string; config: any }>("/v1/whatsapp/chatbot-config", data),
    toggleAutoReply: (active: boolean) => client.post<{ status: string; auto_reply: boolean }>("/v1/whatsapp/toggle-auto-reply", { active }),
    getBotFlow: () => client.get<{ status: string; flow: any }>("/v1/whatsapp/flow"),
    saveBotFlow: (flow: any) => client.put<{ status: string; flow: any }>("/v1/whatsapp/flow", { flow }),
    resetBotFlow: () => client.post<{ status: string; flow: any }>("/v1/whatsapp/flow/reset"),
    getAiAgentStatus: () => client.get<{ online: boolean; host: string; latency_ms?: number; models?: string[]; active_model?: string; error?: string }>("/v1/whatsapp/ai-agent/status"),
    listTrainingExamples: (params?: { category?: string; active_only?: boolean }) =>
      client.get<WhatsAppAITrainingExample[]>("/v1/whatsapp/ai-training/examples", params),
    createTrainingExample: (data: Partial<WhatsAppAITrainingExample>) =>
      client.post<WhatsAppAITrainingExample>("/v1/whatsapp/ai-training/examples", data),
    updateTrainingExample: (id: string, data: Partial<WhatsAppAITrainingExample>) =>
      client.put<WhatsAppAITrainingExample>(`/v1/whatsapp/ai-training/examples/${id}`, data),
    deleteTrainingExample: (id: string) =>
      client.delete<{ status: string; deleted: boolean }>(`/v1/whatsapp/ai-training/examples/${id}`),
    simulateAI: (data: {
      message: string
      persona?: string
      custom_instructions?: string
      emphasis_promotions?: string
    }) => client.post<AITrainingSimulateResponse>("/v1/whatsapp/ai-training/simulate", data),
    runQATests: () => client.post<AIQAResult>("/v1/whatsapp/ai-training/run-tests"),
    getWatchdogStatus: () => client.get<WatchdogStatus>("/v1/whatsapp/watchdog/status"),
    triggerWatchdog: () => client.post<WatchdogStatus>("/v1/whatsapp/watchdog/trigger"),
    hardenGatewaySettings: () => client.post<{ status: string; settings: any; webhook: any }>("/v1/whatsapp/gateway/harden-settings"),
  },
  crm: {
    listLeads: () => client.get<Lead[]>("/v1/crm/leads"),
    getLead: (id: string) => client.get<Lead>(`/v1/crm/leads/${id}`),
    createLead: (data: Partial<Lead>) => client.post<Lead>("/v1/crm/leads", data),
    updateLead: (id: string, data: Partial<Lead>) => client.put<Lead>(`/v1/crm/leads/${id}`, data),
    deleteLead: (id: string) => client.delete<void>(`/v1/crm/leads/${id}`),
    listOportunidades: () => client.get<Oportunidad[]>("/v1/crm/oportunidades"),
    getOportunidad: (id: string) => client.get<Oportunidad>(`/v1/crm/oportunidades/${id}`),
    createOportunidad: (data: Partial<Oportunidad>) => client.post<Oportunidad>("/v1/crm/oportunidades", data),
    updateOportunidad: (id: string, data: Partial<Oportunidad>) => client.put<Oportunidad>(`/v1/crm/oportunidades/${id}`, data),
    deleteOportunidad: (id: string) => client.delete<void>(`/v1/crm/oportunidades/${id}`),
    moveOportunidadEtapa: (id: string, etapa: string) => client.put<Oportunidad>(`/v1/crm/oportunidades/${id}/etapa`, { etapa }),
    listActividades: () => client.get<Actividad[]>("/v1/crm/actividades"),
    getActividad: (id: string) => client.get<Actividad>(`/v1/crm/actividades/${id}`),
    createActividad: (data: Partial<Actividad>) => client.post<Actividad>("/v1/crm/actividades", data),
    updateActividad: (id: string, data: Partial<Actividad>) => client.put<Actividad>(`/v1/crm/actividades/${id}`, data),
    completeActividad: (id: string, notas?: string) => client.post<Actividad>(`/v1/crm/actividades/${id}/complete`, { notas: notas ?? null }),
    deleteActividad: (id: string) => client.delete<void>(`/v1/crm/actividades/${id}`),
    getLeadStats: () => client.get<LeadStats>("/v1/crm/stats/leads"),
    getPipelineStats: () => client.get<PipelineStats>("/v1/crm/stats/pipeline"),
    getActivityStats: () => client.get<ActivityStats>("/v1/crm/stats/activities"),
  },
  rbac: {
    permissions: () => client.get<Permission[]>("/v1/rbac/permissions"),
    listPermissions: () => client.get<Permission[]>("/v1/rbac/permissions"),
    createPermission: (data: Partial<Permission>) => client.post<Permission>("/v1/rbac/permissions", data),
    roles: () => client.get<Role[]>("/v1/rbac/roles"),
    listRoles: () => client.get<Role[]>("/v1/rbac/roles"),
    createRole: (data: Partial<Role> & { name: string }) => client.post<Role>("/v1/rbac/roles", data),
    updateRole: (id: string, data: Partial<Role>) => client.put<Role>(`/v1/rbac/roles/${id}`, data),
    deleteRole: (id: string) => client.delete<void>(`/v1/rbac/roles/${id}`),
    assignRole: (userId: string, roleId: string) => client.post<void>(`/v1/rbac/users/${userId}/roles`, { role_id: roleId }),
    removeRole: (userId: string, roleId: string) => client.delete<void>(`/v1/rbac/users/${userId}/roles/${roleId}`),
    userRoles: (userId: string) => client.get<UserRoleAssignment[]>(`/v1/rbac/users/${userId}/roles`),
    setRolePermissions: (roleId: string, permissionIds: string[]) => client.post<void>(`/v1/rbac/roles/${roleId}/permissions`, { permission_ids: permissionIds }),
    updateRolePermissions: (roleId: string, permissionIds: string[]) => client.post<void>(`/v1/rbac/roles/${roleId}/permissions`, { permission_ids: permissionIds }),
    seedRoles: () => client.post<void>("/v1/rbac/seed"),
    myPermissions: () => client.get<{ is_administrador: boolean; permissions: string[] }>("/v1/rbac/me/permissions"),
    seed: () => client.post<void>("/v1/rbac/seed"),
  },
  purchases: {
    lostDemand: {
      list: (params?: { estado?: string; company_id?: string }) =>
        client.get<CustomerLostDemand[]>("/v1/purchases/lost-demand", { company_id: COMPANY_ID, ...params } as any),
      create: (data: { producto_nombre: string; categoria?: string; marca?: string; notas?: string; cliente_nombre?: string; cliente_contacto?: string; customer_id?: string; urgencia?: string; cajero_id?: string; cajero_nombre?: string; caja_id?: string }) =>
        client.post<CustomerLostDemand>("/v1/purchases/lost-demand", { company_id: COMPANY_ID, ...data }),
      update: (id: string, data: { estado?: string; notas?: string; orden_compra_id?: string }) =>
        client.patch<CustomerLostDemand>("/v1/purchases/lost-demand/" + id, data),
    },

    orders: (params?: { supplier_id?: string; estado?: string; estados?: string }) =>
      client.get<PurchaseOrder[]>(`/v1/companies/${COMPANY_ID}/purchase-orders`, params),
    listPOs: (params?: { supplier_id?: string; estado?: string; estados?: string }) =>
      client.get<PurchaseOrder[]>(`/v1/companies/${COMPANY_ID}/purchase-orders`, params),
    getMonthlyThreshold: () => client.get<MonthlyPurchaseThreshold>(`/v1/companies/${COMPANY_ID}/monthly-threshold`),
    getOrder: (id: string) => client.get<PurchaseOrder>(`/v1/purchase-orders/${id}`),
    getOrderItems: (id: string) => client.get<PurchaseOrderItem[]>(`/v1/purchase-orders/${id}/items`),
    getOrderHistory: (id: string) => client.get<any[]>(`/v1/purchase-orders/${id}/history`),
    closePO: (id: string, motivo?: string) => client.post<PurchaseOrder>(`/v1/purchase-orders/${id}/close`, { motivo }),
    createOrder: (data: Partial<PurchaseOrder>) => client.post<PurchaseOrder>("/v1/purchase-orders", { ...data, company_id: COMPANY_ID }),
    createPO: (data: Partial<PurchaseOrder>) => client.post<PurchaseOrder>("/v1/purchase-orders", { ...data, company_id: COMPANY_ID }),
    updateOrder: (id: string, data: Partial<PurchaseOrder>, force: boolean = false) => client.put<PurchaseOrder>(`/v1/purchase-orders/${id}${force ? '?force=true' : ''}`, data),
    confirmOrder: (id: string) => client.post<PurchaseOrder>(`/v1/purchase-orders/${id}/confirm`),
    confirmPO: (id: string) => client.post<PurchaseOrder>(`/v1/purchase-orders/${id}/confirm`),
    requestPOAuthorization: (id: string, motivo?: string) => client.post<PurchaseOrder>(`/v1/purchase-orders/${id}/request-authorization${motivo ? `?motivo=${encodeURIComponent(motivo)}` : ''}`),
    sendPO: (id: string) => client.post<PurchaseOrder>(`/v1/purchase-orders/${id}/send`),
    cancelPO: (id: string) => client.post<PurchaseOrder>(`/v1/purchase-orders/${id}/cancel`),
    deletePO: (id: string, force: boolean = false) => client.delete<{ ok: boolean; message: string; numero: string }>(`/v1/purchase-orders/${id}${force ? '?force=true' : ''}`),
    receipts: () => client.get<PurchaseReceipt[]>(`/v1/companies/${COMPANY_ID}/purchase-receipts`),
    listReceipts: () => client.get<PurchaseReceipt[]>(`/v1/companies/${COMPANY_ID}/purchase-receipts`),
    getReceipt: (id: string) => client.get<PurchaseReceipt>(`/v1/purchase-receipts/${id}`),
    cancelReceipt: (id: string) => client.post<PurchaseReceipt>(`/v1/purchase-receipts/${id}/cancel`),
    createReceipt: (data: Partial<PurchaseReceipt>) => client.post<PurchaseReceipt>("/v1/purchase-receipts", { ...data, company_id: COMPANY_ID }),
    consignments: {
      previewSettlement: (params: { supplier_id: string; fecha_desde: string; fecha_hasta: string }) =>
        client.get<ConsignmentSettlementPreview>("/v1/purchases/consignments/preview", { ...params, company_id: COMPANY_ID }),
      settle: (data: { supplier_id: string; fecha_desde: string; fecha_hasta: string; numero_factura_proveedor?: string; timbrado_factura?: string; fecha_vencimiento_factura?: string; observaciones?: string; items?: any[] }) =>
        client.post<ConsignmentSettlement>("/v1/purchases/consignments/settle", { ...data, company_id: COMPANY_ID }),
      listSettlements: (supplier_id?: string) =>
        client.get<ConsignmentSettlement[]>(`/v1/companies/${COMPANY_ID}/consignments/settlements`, supplier_id ? { supplier_id } : undefined),
      getSettlement: (id: string) =>
        client.get<ConsignmentSettlement>(`/v1/purchases/consignments/settlements/${id}`),
    },
    suppliers: (search?: string, solo_mercaderia?: boolean) => client.get<Supplier[]>(`/v1/companies/${COMPANY_ID}/suppliers`, { search, solo_mercaderia }),
    listSuppliers: (params?: { search?: string; solo_mercaderia?: boolean; con_productos?: boolean }) => client.get<Supplier[]>(`/v1/companies/${COMPANY_ID}/suppliers`, params),
    getSupplier: (id: string) => client.get<Supplier>(`/v1/suppliers/${id}`),
    createSupplier: (data: Partial<Supplier>) => client.post<Supplier>("/v1/suppliers", { ...data, company_id: COMPANY_ID }),
    updateSupplier: (id: string, data: Partial<Supplier>) => client.patch<Supplier>(`/v1/suppliers/${id}`, data),
    deleteSupplier: (id: string) => client.delete<void>(`/v1/suppliers/${id}`),
    evaluateSupplier: (id: string, data: { company_id: string; puntaje_calidad?: number; puntaje_entrega?: number; puntaje_precio?: number; puntaje_atencion?: number; comentarios?: string }) =>
      client.post<any>(`/v1/suppliers/${id}/evaluate`, data),
    getSupplierEvaluations: (id: string) => client.get<any[]>(`/v1/suppliers/${id}/evaluations`),
    getSupplier360: (supplierId: string) =>
      client.get<Supplier360Response>(`/v1/purchases/suppliers/${supplierId}/360`, { company_id: COMPANY_ID }),
    downloadSupplier360Pdf: (supplierId: string, razonSocial?: string, tab?: string) => {
      const clean = (razonSocial || "proveedor").replace(/\s+/g, "_")
      const tabParam = tab ? `&tab=${encodeURIComponent(tab)}` : ""
      const tabSuffix = tab ? `_${tab}` : ""
      return downloadAuthenticated(`/v1/purchases/suppliers/${supplierId}/360/pdf?company_id=${COMPANY_ID}${tabParam}`, {}, `Informe_360_${clean}${tabSuffix}.pdf`)
    },
    getSupplierAccountStatement: (supplierId: string, params?: { fecha_desde?: string; fecha_hasta?: string; solo_pendientes?: boolean; ordenar_por?: string }) => {
      const q = new URLSearchParams({ company_id: COMPANY_ID })
      if (params?.fecha_desde) q.set("fecha_desde", params.fecha_desde)
      if (params?.fecha_hasta) q.set("fecha_hasta", params.fecha_hasta)
      if (params?.solo_pendientes) q.set("solo_pendientes", "true")
      if (params?.ordenar_por) q.set("ordenar_por", params.ordenar_por)
      return client.get<SupplierAccountStatementResponse>(`/v1/purchases/suppliers/${supplierId}/account-statement?${q.toString()}`)
    },
    downloadSupplierAccountStatementPdf: (supplierId: string, razonSocial?: string, params?: { fecha_desde?: string; fecha_hasta?: string; solo_pendientes?: boolean; ordenar_por?: string }) => {
      const clean = (razonSocial || "proveedor").replace(/\s+/g, "_").replace(/\//g, "_")
      const q = new URLSearchParams({ company_id: COMPANY_ID })
      if (params?.fecha_desde) q.set("fecha_desde", params.fecha_desde)
      if (params?.fecha_hasta) q.set("fecha_hasta", params.fecha_hasta)
      if (params?.solo_pendientes) q.set("solo_pendientes", "true")
      if (params?.ordenar_por) q.set("ordenar_por", params.ordenar_por)
      const pSuffix = (params?.fecha_desde && params?.fecha_hasta) ? `_${params.fecha_desde}_${params.fecha_hasta}` : ""
      return downloadAuthenticated(`/v1/purchases/suppliers/${supplierId}/account-statement/pdf?${q.toString()}`, {}, `Extracto_Punteo_${clean}${pSuffix}.pdf`)
    },
    downloadSupplierAccountStatementExcel: (supplierId: string, razonSocial?: string, params?: { fecha_desde?: string; fecha_hasta?: string; solo_pendientes?: boolean; ordenar_por?: string }) => {
      const clean = (razonSocial || "proveedor").replace(/\s+/g, "_").replace(/\//g, "_")
      const q = new URLSearchParams({ company_id: COMPANY_ID })
      if (params?.fecha_desde) q.set("fecha_desde", params.fecha_desde)
      if (params?.fecha_hasta) q.set("fecha_hasta", params.fecha_hasta)
      if (params?.solo_pendientes) q.set("solo_pendientes", "true")
      if (params?.ordenar_por) q.set("ordenar_por", params.ordenar_por)
      const pSuffix = (params?.fecha_desde && params?.fecha_hasta) ? `_${params.fecha_desde}_${params.fecha_hasta}` : ""
      return downloadAuthenticated(`/v1/purchases/suppliers/${supplierId}/account-statement/excel?${q.toString()}`, {}, `Extracto_Punteo_${clean}${pSuffix}.xlsx`)
    },
    getSupplierPerformance: (id: string) => client.get<{ supplier_id: string; razon_social: string; total_orders: number; total_spent: number; on_time_rate: number | null; avg_quality_score: number | null; avg_delivery_score: number | null; avg_price_score: number | null; avg_attention_score: number | null; overall_rating: number | null; last_evaluation_date: string | null }>(`/v1/suppliers/${id}/performance`),
    getSupplierPriceHistory: (id: string) => client.get<{ product_id: string; product_nombre: string; sku: string; purchase_order_id: string; fecha_orden: string; precio_unitario: number; cantidad: number }[]>(`/v1/suppliers/${id}/price-history`),
    getProductSupplierComparison: (productId: string) =>
      client.get<ProductSupplierComparisonResponse>(`/v1/purchases/products/${productId}/supplier-comparison`),
    requisitions: {
      list: (estado?: string) => client.get<PurchaseRequisition[]>(`/v1/companies/${COMPANY_ID}/purchase-requisitions`, estado ? { estado } : undefined),
      get: (id: string) => client.get<PurchaseRequisition & { items: PurchaseRequisitionItem[] }>(`/v1/purchase-requisitions/${id}`),
      create: (data: { fecha_necesidad?: string; departamento?: string; solicitante_id?: string; solicitante_nombre?: string; prioridad?: string; moneda?: string; items: { product_id: string; variant_id?: string; descripcion?: string; cantidad_solicitada: number; precio_estimado?: number; observaciones?: string }[]; motivo?: string; observaciones?: string; user_id?: string }) =>
        client.post<PurchaseRequisition>("/v1/purchase-requisitions", { ...data, company_id: COMPANY_ID }),
      approve: (id: string, aprobadoPor?: string) => client.post<PurchaseRequisition>(`/v1/purchase-requisitions/${id}/approve${aprobadoPor ? `?aprobado_por=${aprobadoPor}` : ""}`),
      reject: (id: string, motivo?: string) => client.post<PurchaseRequisition>(`/v1/purchase-requisitions/${id}/reject${motivo ? `?motivo=${encodeURIComponent(motivo)}` : ""}`),
      convertToPO: (id: string, supplierId: string, userId?: string, userName?: string) => {
        const params = new URLSearchParams({ supplier_id: supplierId })
        if (userId) params.set("user_id", userId)
        if (userName) params.set("user_name", userName)
        return client.post<PurchaseOrder>(`/v1/purchase-requisitions/${id}/convert?${params.toString()}`)
      },
    },
    rfqs: {
      list: (estado?: string) => client.get<PurchaseRfq[]>(`/v1/companies/${COMPANY_ID}/purchase-rfqs`, estado ? { estado } : undefined),
      get: (id: string) => client.get<PurchaseRfqWithDetail>(`/v1/purchase-rfqs/${id}`),
      create: (data: { requisition_id?: string; fecha_limite?: string; motivo?: string; observaciones?: string; items?: { product_id: string; variant_id?: string; descripcion?: string; cantidad_solicitada: number }[]; supplier_ids: string[]; user_id?: string }) =>
        client.post<PurchaseRfqWithDetail>("/v1/purchase-rfqs", { ...data, company_id: COMPANY_ID }),
      submitResponse: (rfqId: string, supplierId: string, data: { plazo_entrega_dias?: number; observaciones?: string; items: { product_id: string; precio_unitario: number; plazo_entrega_dias?: number }[] }) =>
        client.post<PurchaseRfqWithDetail>(`/v1/purchase-rfqs/${rfqId}/responses/${supplierId}`, data),
      award: (rfqId: string, supplierId: string, userId?: string, userName?: string) =>
        client.post<PurchaseOrder>(`/v1/purchase-rfqs/${rfqId}/award`, { supplier_id: supplierId, user_id: userId, user_name: userName }),
    },
    budgets: {
      list: (anio?: number) => client.get<PurchaseBudget[]>(`/v1/companies/${COMPANY_ID}/purchase-budgets`, anio ? { anio } : undefined),
      get: (id: string) => client.get<PurchaseBudget>(`/v1/purchase-budgets/${id}`),
      create: (data: { nombre: string; anio: number; mes?: number; tipo?: string; moneda?: string; monto_presupuestado: number; categoria_id?: string; departamento?: string; observaciones?: string; user_id?: string }) =>
        client.post<PurchaseBudget>("/v1/purchase-budgets", { ...data, company_id: COMPANY_ID }),
      update: (id: string, data: { nombre?: string; monto_presupuestado?: number; activo?: boolean; observaciones?: string }) =>
        client.put<PurchaseBudget>(`/v1/purchase-budgets/${id}`, data),
      delete: (id: string) => client.delete<void>(`/v1/purchase-budgets/${id}`),
      consumption: (anio?: number) => client.get<PurchaseBudgetConsumption[]>(`/v1/companies/${COMPANY_ID}/purchase-budgets/consumption`, anio ? { anio } : undefined),
    },
    reports: {
      kpis: () => client.get<{ total_pos: number; total_gastado: number; total_iva: number; prom_pedido: number; proveedores_activos: number; ordenes_pendientes: number; ordenes_atrasadas: number; ahorro_estimado: number; cumplimiento_rate: number | null }>(`/v1/companies/${COMPANY_ID}/purchase-reports/kpis`),
      spendBySupplier: () => client.get<{ supplier_id: string; razon_social: string; cantidad_ordenes: number; total_gastado: number; moneda: string }[]>(`/v1/companies/${COMPANY_ID}/purchase-reports/spend-by-supplier`),
      spendByCategory: () => client.get<{ category_id: string | null; categoria_nombre: string; cantidad_productos: number; total_gastado: number }[]>(`/v1/companies/${COMPANY_ID}/purchase-reports/spend-by-category`),
      priceVariance: () => client.get<{ product_id: string; nombre: string; average_price: number; min_price: number; max_price: number; variance_pct: number; last_purchase_date: string | null; last_supplier: string | null }[]>(`/v1/companies/${COMPANY_ID}/purchase-reports/price-variance`),
      downloadSpendBySupplierPdf: () => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/purchase-reports/export/spend-by-supplier.pdf`, undefined, "gasto_por_proveedor.pdf"),
      downloadPriceVariancePdf: () => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/purchase-reports/export/price-variance.pdf`, undefined, "varianza_de_precios.pdf"),
    },
    downloadOrderPdf: (orderId: string, orderNumber?: string) =>
      downloadAuthenticated(`/v1/purchases/orders/${orderId}/pdf`, undefined, `OC_${orderNumber || orderId.slice(0, 8)}.pdf`),
    download3WayReceiptPdf: (orderId: string, orderNumber?: string) =>
      downloadAuthenticated(`/v1/purchase-orders/${orderId}/3way-receipt-pdf`, undefined, `Acta_Recepcion_3Way_${orderNumber || orderId.slice(0, 8)}.pdf`),
    downloadInvoice3WayReceiptPdf: (invoiceId: string, invoiceNumber?: string) =>
      downloadAuthenticated(`/v1/purchases/invoices/${invoiceId}/3way-receipt-pdf`, undefined, `Acta_Recepcion_3Way_${invoiceNumber || invoiceId.slice(0, 8)}.pdf`),
    smartReplenishmentPreview: (data: SmartReplenishmentRequest) =>
      client.post<SmartReplenishmentResponse>("/v1/purchases/smart-replenishment-preview", { ...data, company_id: COMPANY_ID }),
    generatePOFromReplenishment: (data: {
      supplier_id: string
      fecha_entrega_estimada?: string
      moneda?: string
      prioridad?: string
      condiciones_pago?: string
      observaciones?: string
      user_id?: string
      user_name?: string
      items: {
        product_id: string
        variant_id?: string
        descripcion?: string
        cantidad: number
        precio_unitario: number
        descuento_pct?: number
        iva_tasa?: number
      }[]
    }) => client.post<PurchaseOrder>("/v1/purchases/generate-po-from-replenishment", { ...data, company_id: COMPANY_ID }),
    generateMultiPOFromReplenishment: (data: {
      user_id?: string
      user_name?: string
      orders: {
        supplier_id: string
        fecha_entrega_estimada?: string
        moneda?: string
        prioridad?: string
        condiciones_pago?: string
        observaciones?: string
        items: {
          product_id: string
          variant_id?: string
          descripcion?: string
          cantidad: number
          precio_unitario: number
          descuento_pct?: number
          iva_tasa?: number
        }[]
      }[]
    }) => client.post<{ total_created: number; orders: PurchaseOrder[] }>("/v1/purchases/generate-multi-po-from-replenishment", { ...data, company_id: COMPANY_ID }),
    getInboxConfig: (companyId?: string) =>
      client.get<any>(`/v1/companies/${companyId || COMPANY_ID}/purchase-inbox-config`),
    saveInboxConfig: (data: any, companyId?: string) =>
      client.post<any>(`/v1/companies/${companyId || COMPANY_ID}/purchase-inbox-config`, { ...data, company_id: companyId || COMPANY_ID }),
    syncInbox: (params?: { max_emails?: number; only_unseen?: boolean }, companyId?: string) =>
      client.post<any>(`/v1/companies/${companyId || COMPANY_ID}/purchase-inbox/sync?max_emails=${params?.max_emails || 30}&only_unseen=${params?.only_unseen ?? false}`),
    uploadInvoiceXml: (file: File, userId?: string, companyId?: string, purchaseOrderId?: string) => {
      const formData = new FormData()
      formData.append("file", file)
      if (userId) formData.append("user_id", userId)
      if (purchaseOrderId) formData.append("purchase_order_id", purchaseOrderId)
      return requestMultipart<any>(`/v1/companies/${companyId || COMPANY_ID}/purchase-inbox/upload-xml`, formData)
    },
    associateInvoiceToPO: (invoiceId: string, purchaseOrderId: string, userId?: string) =>
      client.post<any>(`/v1/purchases/invoices/${invoiceId}/associate-po`, { purchase_order_id: purchaseOrderId, user_id: userId }),
    receiveInvoiceForOrder: (
      orderId: string,
      data: {
        file?: File;
        scanned_file?: File;
        scanned_files?: File[];
        invoice_id?: string;
        user_id?: string;
        total_factura_impreso?: number;
        numero_factura?: string;
        timbrado?: string;
        fecha_emision?: string;
        items_override?: Array<{
          product_id: string;
          cantidad?: number;
          precio_unitario?: number;
          precio_venta?: number;
          precio_mayorista?: number;
        }>;
        propagate_costs?: boolean;
      },
      companyId?: string
    ) => {
      const formData = new FormData()
      if (data.file) formData.append("file", data.file)
      if (data.scanned_files && data.scanned_files.length > 0) {
        data.scanned_files.forEach((f) => formData.append("scanned_files", f))
      } else if (data.scanned_file) {
        formData.append("scanned_file", data.scanned_file)
      }
      if (data.invoice_id) formData.append("invoice_id", data.invoice_id)
      if (data.user_id) formData.append("user_id", data.user_id)
      if (data.total_factura_impreso !== undefined && data.total_factura_impreso !== null) {
        formData.append("total_factura_impreso", String(data.total_factura_impreso))
      }
      if (data.numero_factura) formData.append("numero_factura", data.numero_factura)
      if (data.timbrado) formData.append("timbrado", data.timbrado)
      if (data.fecha_emision) formData.append("fecha_emision", data.fecha_emision)
      if (data.items_override && data.items_override.length > 0) {
        formData.append("items_override_json", JSON.stringify(data.items_override))
      }
      if (data.propagate_costs !== undefined) {
        formData.append("propagate_costs", data.propagate_costs ? "true" : "false")
      }
      return requestMultipart<any>(`/v1/companies/${companyId || COMPANY_ID}/purchase-orders/${orderId}/receive-invoice`, formData)
    },
    attachScannedFileToInvoice: (invoiceId: string, fileOrFiles: File | File[]) => {
      const formData = new FormData()
      if (Array.isArray(fileOrFiles)) {
        fileOrFiles.forEach((f) => formData.append("files", f))
      } else {
        formData.append("file", fileOrFiles)
      }
      return requestMultipart<any>(`/v1/purchases/invoices/${invoiceId}/attach-scanned-file`, formData)
    },
    reconcile3WayMatch: (invoiceId: string, userId?: string) =>
      client.post<any>("/v1/purchases/matching/reconcile", { invoice_id: invoiceId, user_id: userId }),
    associateInvoiceToReceipt: (invoiceId: string, receiptId: string, userId?: string) =>
      client.post<any>(`/v1/purchases/invoices/${invoiceId}/associate-receipt`, { receipt_id: receiptId, user_id: userId }),
    approveInvoiceMatching: (invoiceId: string, motivo: string, userId?: string) =>
      client.post<any>(`/v1/purchases/invoices/${invoiceId}/approve-matching`, { motivo_aprobacion: motivo, user_id: userId }),
    adjustInvoiceTotal: (invoiceId: string, data: { total_factura_impreso: number; motivo?: string; user_id?: string }) =>
      client.post<any>(`/v1/purchases/invoices/${invoiceId}/adjust-total`, data),
    autoLinkReceipts: (companyId?: string) =>
      client.post<any>(`/v1/companies/${companyId || COMPANY_ID}/purchase-invoices/auto-link-receipts`, {}),
    getInvoice3WayMatch: (invoiceId: string) =>
      client.get<any>(`/v1/purchases/invoices/${invoiceId}/3way-match`),
    listSupplierNcRequests: (params?: { estado?: string; supplier_id?: string }, companyId?: string) =>
      client.get<any[]>(`/v1/companies/${companyId || COMPANY_ID}/supplier-nc-requests`, params),
    resolveSupplierNcRequest: (requestId: string, data: any) =>
      client.post<any>(`/v1/purchases/supplier-nc-requests/${requestId}/resolve`, data),
    dismissSupplierNcRequest: (requestId: string) =>
      client.post<any>(`/v1/purchases/supplier-nc-requests/${requestId}/dismiss`, {}),
    supplierProducts: (supplierId: string) =>
      client.get<{ id: string; nombre: string; sku?: string; codigo_barra?: string; costo_promedio: number; unidad_medida: string }[]>(
        `/v1/purchases/suppliers/${supplierId}/products`
      ),
    productInvoices: (supplierId: string, productId: string) =>
      client.get<{
        invoice_id: string
        numero_factura: string
        timbrado?: string
        fecha_emision?: string
        cantidad_comprada: number
        precio_unitario: number
        item_total: number
        saldo_pendiente_factura: number
      }[]>(`/v1/purchases/suppliers/${supplierId}/products/${productId}/invoices`),
    returns: {
      list: (params?: { estado?: string; supplier_id?: string; limit?: number; offset?: number }) =>
        client.get<any[]>("/v1/purchases/returns", params as any),
      create: (data: {
        proveedor_id: string
        warehouse_id?: string
        tipo?: string
        fecha_estimada_retiro?: string
        observaciones?: string
        items: {
          producto_id: string
          factura_id?: string
          factura_numero?: string
          cantidad: number
          valor_unitario: number
          motivo: string
          lote?: string
          fecha_vencimiento?: string
          detalle?: string
        }[]
      }) => client.post<any>("/v1/purchases/returns", data),
      update: (returnId: string, data: {
        proveedor_id?: string
        warehouse_id?: string
        tipo?: string
        fecha_estimada_retiro?: string
        observaciones?: string
        items: {
          producto_id: string
          factura_id?: string
          factura_numero?: string
          cantidad: number
          valor_unitario: number
          motivo: string
          lote?: string
          fecha_vencimiento?: string
          detalle?: string
        }[]
      }) => client.put<any>(`/v1/purchases/returns/${returnId}`, data),
      approve: (returnId: string) =>
        client.post<any>(`/v1/purchases/returns/${returnId}/approve`),
      reject: (returnId: string, motivo_rechazo: string) =>
        client.post<any>(`/v1/purchases/returns/${returnId}/reject`, { motivo_rechazo }),
      complete: (returnId: string, nota_credito_numero?: string, notas_credito?: any[], options?: { enviar_a_perdida?: boolean; monto_perdida?: number; motivo_perdida?: string }) =>
        client.post<any>(`/v1/purchases/returns/${returnId}/complete`, { nota_credito_numero, notas_credito, ...options }),
      addCreditNotes: (returnId: string, notas_credito: any[], options?: { enviar_a_perdida?: boolean; monto_perdida?: number; motivo_perdida?: string }) =>
        client.post<any>(`/v1/purchases/returns/${returnId}/credit-notes`, { notas_credito, ...options }),
      get: (returnId: string) =>
        client.get<any>(`/v1/purchases/returns/${returnId}`),
      downloadPdf: (returnId: string, codigo?: string) => {
        const clean = (codigo || "DEV").replace(/\s+/g, "_")
        return downloadAuthenticated(`/v1/purchases/returns/${returnId}/pdf?company_id=${COMPANY_ID}`, {}, `Remito_${clean}.pdf`)
      },
      getPdfBlobUrl: async (returnId: string): Promise<string> => {
        const token = localStorage.getItem("access_token")
        const url = `${API_BASE}/v1/purchases/returns/${returnId}/pdf?company_id=${COMPANY_ID}`
        const res = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
        if (!res.ok) throw new Error(`Error ${res.status} al generar el PDF del Remito`)
        const blob = await res.blob()
        const fileBlob = new Blob([blob], { type: "application/pdf" })
        return URL.createObjectURL(fileBlob)
      },
      openPdf: async (returnId: string) => {
        const newWin = typeof window !== "undefined" ? window.open("about:blank", "_blank") : null
        try {
          const token = localStorage.getItem("access_token")
          const url = `${API_BASE}/v1/purchases/returns/${returnId}/pdf?company_id=${COMPANY_ID}`
          const res = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
          if (!res.ok) throw new Error(`Error ${res.status} al generar el PDF del Remito`)
          const blob = await res.blob()
          const fileBlob = new Blob([blob], { type: "application/pdf" })
          const blobUrl = URL.createObjectURL(fileBlob)
          if (newWin && !newWin.closed) {
            newWin.location.href = blobUrl
          } else {
            window.open(blobUrl, "_blank")
          }
          setTimeout(() => URL.revokeObjectURL(blobUrl), 120000)
          return blobUrl
        } catch (err) {
          if (newWin && !newWin.closed) newWin.close()
          throw err
        }
      },
    },
  },
  sifen: {
    timbrados: {
      list: () => client.get<SifenTimbrado[]>("/api/v1/sifen/timbrados"),
      create: (data: Partial<SifenTimbrado>) => client.post<SifenTimbrado>("/api/v1/sifen/timbrados", data),
    },
    createTimbrado: (data: Partial<SifenTimbrado>) => client.post<SifenTimbrado>("/api/v1/sifen/timbrados", data),
    responses: {
      list: (params?: { estado?: string; company_id?: string; limit?: number }) =>
        client.get<SifenResponse[]>("/api/v1/sifen/responses", params as any),
      get: (id: string) => client.get<SifenResponse>(`/api/v1/sifen/responses/${id}`),
    },
    getResponse: (id: string) => client.get<SifenResponse>(`/api/v1/sifen/responses/${id}`),
    send: (saleId: string) => client.post<any>("/api/v1/sifen/send", { sale_id: saleId }),
    retry: (saleId: string) => client.post<any>(`/api/v1/sifen/retry/${saleId}`),
    check: (cdc: string) => client.get<any>(`/api/v1/sifen/cdc/${cdc}`),
    qr: (cdc: string) => client.get<{ png?: string; base64: string; qr_data_url?: string }>(`/api/v1/sifen/qr/${cdc}`),
  },
  sifenAvanzado: {
    getDashboard: (companyId: string) => client.get<any>("/v1/sifen-avanzado/dashboard", { company_id: companyId }),
    sendDistribuidoraInvoice: (data: any) => client.post<any>("/v1/sifen-avanzado/invoices/distribuidora", data),
    getIvaBook: (tipo: string, companyId: string, periodo: string) => client.get<any>(`/v1/sifen-avanzado/iva-books/${tipo}`, { company_id: companyId, periodo }),
    getRetentionBook: (companyId: string, periodo: string) => client.get<any>("/v1/sifen-avanzado/retention-books", { company_id: companyId, periodo }),
    listDgrVehicles: (companyId: string) => client.get<any[]>("/v1/sifen-avanzado/dgr/vehicles", { company_id: companyId }),
    createDgrVehicle: (data: any) => client.post<any>("/v1/sifen-avanzado/dgr/vehicles", data),
    listDgrReports: (companyId: string) => client.get<any[]>("/v1/sifen-avanzado/dgr/reports", { company_id: companyId }),
    generateDgrReport: (companyId: string, periodo: string) => client.post<any>("/v1/sifen-avanzado/dgr/reports", { company_id: companyId, periodo }),
    listEkuatiaDocuments: (companyId: string) => client.get<any[]>("/v1/sifen-avanzado/ekuatia/documents", { company_id: companyId }),
    verifyEkuatiaDocument: (docId: string) => client.post<any>(`/v1/sifen-avanzado/ekuatia/documents/${docId}/verify`),
    validateCdc: (companyId: string, saleId: string, cdc: string) => client.post<any>("/v1/sifen-avanzado/cdc/validate", { company_id: companyId, sale_id: saleId, cdc }),
  },
  reports: {
    salesSummary: (params?: { fecha_desde?: string; fecha_hasta?: string }) => client.get<any>("/api/reports/sales/summary", params),
    salesByPeriod: (params?: { fecha_desde?: string; fecha_hasta?: string; agrupar_por?: string }) => client.get<any>("/api/reports/sales/by-period", params),
    salesChartComparison: (params?: { fecha_desde?: string; fecha_hasta?: string; agrupar_por?: string }) => client.get<{ series: any[]; totales: any }>("/api/reports/sales/chart-comparison", params),
    salesByCategory: (params?: { fecha_desde?: string; fecha_hasta?: string }) => client.get<any>("/api/reports/sales/by-category", params),
    salesByProduct: (params?: { fecha_desde?: string; fecha_hasta?: string; limit?: number }) => client.get<{ producto: string; sku: string; unidad_medida: string; cantidad: number; monto: number; costo: number; margen: number }[]>("/api/reports/sales/by-product", params),
    salesBySupplier: (params?: { fecha_desde?: string; fecha_hasta?: string; limit?: number; supplier_id?: string }) =>
      client.get<{
        supplier_id: string;
        proveedor: string;
        ruc: string;
        skus_vendidos: number;
        unidades_vendidas: number;
        total_ventas: number;
        costo_total: number;
        utilidad_bruta: number;
        margen_pct: number;
        participacion_pct: number;
      }[]>("/api/reports/sales/by-supplier", params),
    salesBySupplierProducts: (params: { supplier_id: string; fecha_desde?: string; fecha_hasta?: string; limit?: number }) =>
      client.get<{
        product_id: string;
        producto: string;
        sku: string;
        codigo_barra: string;
        costo_unitario?: number;
        precio_minorista?: number;
        margen_minorista_pct?: number;
        precio_mayorista?: number | null;
        mayorista_min_qty?: number | null;
        margen_mayorista_pct?: number | null;
        unidades_vendidas: number;
        total_ventas: number;
        costo_total: number;
        utilidad_bruta: number;
        margen_pct: number;
        participacion_pct: number;
      }[]>("/api/reports/sales/by-supplier/products", params),
    downloadSalesBySupplierPdf: (params?: { fecha_desde?: string; fecha_hasta?: string; supplier_id?: string }) =>
      downloadAuthenticated("/api/reports/export/sales-by-supplier.pdf", params, `ventas_proveedor_${params?.supplier_id || "general"}_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.pdf`),
    downloadSalesBySupplierXlsx: (params?: { fecha_desde?: string; fecha_hasta?: string; supplier_id?: string }) =>
      downloadAuthenticated("/api/reports/export/sales-by-supplier.xlsx", params, `ventas_proveedor_${params?.supplier_id || "general"}_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.xlsx`),
    salesDetailedDay: (params: { fecha: string; categoria_id?: string; search?: string; branch_id?: string }) =>
      client.get<{
        fecha: string;
        resumen: {
          fecha: string;
          total_tickets: number;
          total_skus: number;
          total_unidades: number;
          total_venta: number;
          total_costo: number;
          total_descuento: number;
          margen_bruto_gs: number;
          margen_bruto_pct: number;
          ticket_promedio: number;
          ppp_global: number;
        };
        items: Array<{
          product_id: string;
          sku: string;
          codigo_barra: string;
          producto: string;
          categoria: string;
          unidad_medida: string;
          cantidad: number;
          pvp: number;
          ppp: number;
          ultimo_costo: number;
          costo_promedio: number;
          total_venta: number;
          total_costo: number;
          total_descuento: number;
          margen_gs: number;
          margen_pvp_pct: number;
          margen_ppp_pct: number;
          participacion_pct: number;
        }>;
      }>("/api/reports/sales/detailed-day", params),
    salesDailyConsolidation: (params?: { fecha_desde?: string; fecha_hasta?: string; branch_id?: string }) =>
      client.get<{
        periodo: { fecha_desde: string | null; fecha_hasta: string | null; total_dias: number };
        resumen: {
          total_dias: number;
          total_tickets: number;
          total_unidades: number;
          total_venta: number;
          total_costo: number;
          total_descuento: number;
          margen_bruto_gs: number;
          margen_bruto_pct: number;
          ticket_promedio: number;
          ppp_global: number;
          promedio_venta_diaria: number;
        };
        dias: Array<{
          dia: string;
          dia_nombre: string;
          tickets: number;
          total_skus: number;
          unidades_vendidas: number;
          total_venta: number;
          total_costo: number;
          total_descuento: number;
          margen_bruto_gs: number;
          margen_bruto_pct: number;
          ticket_promedio: number;
          ppp_promedio: number;
        }>;
      }>("/api/reports/sales/daily-consolidation", params),
    downloadSalesDetailedDayXlsx: (params: { fecha: string; categoria_id?: string; search?: string; branch_id?: string }) =>
      downloadAuthenticated("/api/reports/export/sales-detailed-day.xlsx", params, `ventas_detalladas_${params.fecha}.xlsx`),
    downloadSalesDetailedDayPdf: (params: { fecha: string; categoria_id?: string; search?: string; branch_id?: string }) =>
      downloadAuthenticated("/api/reports/export/sales-detailed-day.pdf", params, `ventas_detalladas_${params.fecha}.pdf`),
    downloadSalesDailyConsolidationXlsx: (params?: { fecha_desde?: string; fecha_hasta?: string; branch_id?: string }) =>
      downloadAuthenticated("/api/reports/export/sales-daily-consolidation.xlsx", params, `consolidado_diario_ventas_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.xlsx`),
    downloadSalesDailyConsolidationPdf: (params?: { fecha_desde?: string; fecha_hasta?: string; branch_id?: string }) =>
      downloadAuthenticated("/api/reports/export/sales-daily-consolidation.pdf", params, `consolidado_diario_ventas_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.pdf`),
    salesByCardIssuer: (params?: { fecha_desde?: string; fecha_hasta?: string; modalidad?: string; branch_id?: string }) =>
      client.get<{
        fecha_desde: string | null;
        fecha_hasta: string | null;
        modalidad: string;
        resumen: {
          total_monto: number;
          total_operaciones: number;
          ticket_promedio: number;
          total_credito: number;
          total_debito: number;
          total_qr: number;
          total_bancos_identificados: number;
          total_sin_banco: number;
          cantidad_emisores: number;
        };
        emisores: Array<{
          banco_emisor: string;
          operaciones: number;
          total: number;
          monto_credito: number;
          monto_debito: number;
          monto_qr: number;
          ticket_promedio: number;
          participacion_pct: number;
          productos: Array<{
            nombre_tarjeta: string;
            modalidad: string;
            proveedor: string;
            operaciones: number;
            total: number;
            participacion_pct: number;
          }>;
        }>;
      }>("/api/reports/sales/by-card-issuer", params),
    downloadSalesByCardIssuerXlsx: (params?: { fecha_desde?: string; fecha_hasta?: string; modalidad?: string; branch_id?: string }) =>
      downloadAuthenticated("/api/reports/export/sales-by-card-issuer.xlsx", params, `ventas_tarjetas_por_emisor_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.xlsx`),
    downloadSalesByCardIssuerPdf: (params?: { fecha_desde?: string; fecha_hasta?: string; modalidad?: string; branch_id?: string }) =>
      downloadAuthenticated("/api/reports/export/sales-by-card-issuer.pdf", params, `ventas_tarjetas_por_emisor_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.pdf`),
    salesBySupplierPaymentsSummary: (params: { supplier_id: string }) =>
      client.get<{ supplier_id: string; monto_pagado_mes: number; monto_pagado_historico: number }>("/api/reports/sales/by-supplier/payments-summary", params),
    purchasesVsSales: (params?: { fecha_desde?: string; fecha_hasta?: string; target_ratio_pct?: number; tipo_provision?: string }) =>
      client.get<{
        fecha_desde: string | null;
        fecha_hasta: string | null;
        target_ratio_pct: number;
        tipo_provision: string;
        resumen: {
          total_ventas: number;
          total_compras: number;
          total_tickets_ventas: number;
          total_facturas_compras: number;
          ratio_real_pct: number;
          presupuesto_maximo_compras: number;
          saldo_otb_disponible: number;
          porcentaje_presupuesto_consumido: number;
          esta_sobrecomprado: boolean;
        };
        proveedores: Array<{
          supplier_id: string;
          proveedor: string;
          ruc: string;
          ventas: number;
          compras: number;
          facturas: number;
          ratio_pct: number;
          estado: string;
        }>;
      }>("/api/reports/purchases-vs-sales", params),
    downloadPurchasesVsSalesPdf: (params?: { fecha_desde?: string; fecha_hasta?: string; target_ratio_pct?: number; tipo_provision?: string }) =>
      downloadAuthenticated("/api/reports/export/purchases-vs-sales.pdf", params, `compras_vs_ventas_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.pdf`),
    downloadPurchasesVsSalesXlsx: (params?: { fecha_desde?: string; fecha_hasta?: string; target_ratio_pct?: number; tipo_provision?: string }) =>
      downloadAuthenticated("/api/reports/export/purchases-vs-sales.xlsx", params, `compras_vs_ventas_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.xlsx`),
    purchasesVsSalesByCategory: (params?: {
      category_ids?: string
      include_uncategorized?: boolean
      search?: string
      fecha_desde?: string
      fecha_hasta?: string
    }) =>
      client.get<{
        fecha_desde: string | null
        fecha_hasta: string | null
        category_ids: string[]
        include_uncategorized: boolean
        search: string | null
        resumen: {
          total_skus: number
          skus_con_movimiento: number
          total_qty_comprada: number
          total_compras: number
          total_qty_vendida: number
          total_ventas: number
          costo_ventas: number
          utilidad_bruta: number
          margen_pct: number
          ratio_compras_ventas_pct: number
          stock_actual_total: number
          stock_valorizado: number
        }
        categorias: Array<{
          categoria_id: string | null
          categoria: string
          skus: number
          skus_con_movimiento: number
          qty_comprada: number
          monto_comprado: number
          qty_vendida: number
          monto_vendido: number
          costo_ventas: number
          utilidad_bruta: number
          margen_pct: number
          ratio_cv_pct: number
          stock_actual: number
        }>
        productos: Array<{
          product_id: string
          sku: string
          codigo_barra: string
          nombre: string
          categoria_id: string | null
          categoria: string
          unidad_medida: string
          tipo_venta: string
          costo_unitario: number
          precio_venta: number
          qty_comprada: number
          monto_comprado: number
          qty_vendida: number
          monto_vendido: number
          costo_ventas: number
          utilidad_bruta: number
          margen_pct: number
          stock_actual: number
        }>
      }>("/api/reports/purchases-vs-sales/by-category", params),
    downloadPurchasesVsSalesByCategoryPdf: (params?: {
      category_ids?: string
      include_uncategorized?: boolean
      search?: string
      fecha_desde?: string
      fecha_hasta?: string
    }) =>
      downloadAuthenticated("/api/reports/export/purchases-vs-sales-by-category.pdf", params, `compras_vs_ventas_categoria_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.pdf`),
    downloadPurchasesVsSalesByCategoryXlsx: (params?: {
      category_ids?: string
      include_uncategorized?: boolean
      search?: string
      fecha_desde?: string
      fecha_hasta?: string
    }) =>
      downloadAuthenticated("/api/reports/export/purchases-vs-sales-by-category.xlsx", params, `compras_vs_ventas_categoria_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.xlsx`),
    salesByPaymentMethod: (params?: { fecha_desde?: string; fecha_hasta?: string }) => client.get<{ forma_pago: string; cantidad: number; monto: number; porcentaje: number }[]>("/api/reports/sales/by-payment-method", params),
    salesBySection: (params?: { fecha_desde?: string; fecha_hasta?: string }) =>
      client.get<{ section_id: string; seccion: string; cantidad: number; monto: number; porcentaje: number }[]>("/api/reports/sales/by-section", params),
    salesBySectionCategories: (sectionKey: string, params?: { fecha_desde?: string; fecha_hasta?: string }) =>
      client.get<{ section_id: string; seccion: string; monto_total: number; categorias: { categoria_id: string; categoria: string; cantidad: number; monto: number; porcentaje: number }[] }>(`/api/reports/sales/by-section/${encodeURIComponent(sectionKey)}/categories`, params),
    salesByCategoryProducts: (categoryKey: string, params?: { fecha_desde?: string; fecha_hasta?: string }) =>
      client.get<{
        categoria_id: string
        categoria: string
        monto_total: number
        productos: {
          product_id: string
          sku: string
          codigo_barra: string
          nombre: string
          unidad_medida?: string
          categoria_id?: string | null
          categoria_nombre?: string
          section_id?: string | null
          section_nombre?: string
          stock_actual?: number
          cantidad: number
          monto: number
          porcentaje: number
        }[]
      }>(`/api/reports/sales/by-category-detail/${encodeURIComponent(categoryKey)}/products`, params),
    expensesByCategory: (params?: { fecha_desde?: string; fecha_hasta?: string }) => client.get<{ categoria: string; cantidad: number; monto: number; porcentaje: number }[]>("/api/reports/expenses/by-category", params),
    getDashboardAllKPIs: async (params?: { fecha_desde?: string; fecha_hasta?: string }) => {
      const [summary, byCat, byProd, period] = await Promise.allSettled([
        api.reports.salesSummary(params),
        api.reports.salesByCategory(params),
        api.reports.salesByProduct(params),
        api.reports.salesByPeriod(params),
      ])
      return {
        summary: summary.status === "fulfilled" ? summary.value : null,
        byCat: byCat.status === "fulfilled" ? byCat.value : [],
        byProd: byProd.status === "fulfilled" ? byProd.value : [],
        period: period.status === "fulfilled" ? period.value : [],
      }
    },
    inventory: () => client.get<any>("/api/reports/inventory/summary"),
    inventorySummary: () => client.get<any>("/api/reports/inventory/summary"),
    inventoryDetail: () => client.get<any[]>("/api/reports/inventory/detail"),
    inventoryRotation: () => client.get<any[]>("/api/reports/inventory/rotation"),
    fifo: () => client.get<FifoReport[]>("/api/reports/inventory/fifo"),
    lifo: () => client.get<LifoReport[]>("/api/reports/inventory/lifo"),
    fifoCosting: () => client.get<FifoReport[]>("/api/reports/inventory/fifo"),
    lifoCosting: () => client.get<LifoReport[]>("/api/reports/inventory/lifo"),
    costComparison: () => client.get<CostComparisonReport[]>("/api/reports/inventory/cost-comparison"),
    fiscalBook: (params?: { tipo_libro?: string; fecha_desde?: string; fecha_hasta?: string }) => client.get<any>("/api/reports/fiscal/book", params),
    fiscalRg90Ventas: (params?: { fecha_desde?: string; fecha_hasta?: string; punto_emision?: string; exclude_affected_br?: boolean }) =>
      client.get<{
        company: { razon_social: string; ruc: string; timbrado: string };
        periodo: { fecha_desde: string | null; fecha_hasta: string | null; punto_emision: string };
        totales: {
          cantidad_facturas: number;
          cantidad_nc: number;
          total_gravada_10: number;
          total_iva_10: number;
          total_gravada_5: number;
          total_iva_5: number;
          total_exenta: number;
          total_general: number;
        };
        registros: Array<{
          tipo_registro: number;
          tipo_identificacion: number;
          numero_identificacion: string;
          nombre_comprador: string;
          tipo_comprobante: number;
          tipo_comprobante_label: string;
          fecha_emision: string;
          fecha_asuncion: string;
          timbrado: string;
          numero_comprobante: string;
          monto_gravado_10: number;
          monto_gravado_5: number;
          monto_exento: number;
          monto_total: number;
          gravada_10: number;
          iva_10: number;
          gravada_5: number;
          iva_5: number;
          exenta: number;
          total: number;
          condicion: number;
          condicion_label: string;
          moneda_extranjera: string;
          imputa_iva: string;
          imputa_ire: string;
          imputa_irp: string;
          comprobante_asociado_timbrado: string;
          comprobante_asociado_numero: string;
        }>;
      }>("/api/reports/fiscal/rg90/ventas", params),
    downloadRg90VentasXlsx: (params?: { fecha_desde?: string; fecha_hasta?: string; punto_emision?: string; exclude_affected_br?: boolean }, filename?: string) =>
      downloadAuthenticated("/api/reports/export/rg90/ventas.xlsx", params, filename || `libro_ventas_rg90_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}${params?.exclude_affected_br ? '_depurado' : ''}.xlsx`),
    downloadRg90VentasZip: (params?: { fecha_desde?: string; fecha_hasta?: string; punto_emision?: string; exclude_affected_br?: boolean }, filename?: string) =>
      downloadAuthenticated("/api/reports/export/rg90/ventas.zip", params, filename || (params?.exclude_affected_br ? "RG90_MARANGATU_DEPURADO.zip" : "RG90_MARANGATU_VENTAS.zip")),
    financialSummary: (params?: { fecha_desde?: string; fecha_hasta?: string }) => client.get<any>("/api/reports/financial/summary", params),
    salesExecutiveProfitability: (params?: { fecha_desde?: string; fecha_hasta?: string; branch_id?: string }) =>
      client.get<{
        periodo: { fecha_desde: string | null; fecha_hasta: string | null };
        resumen: {
          total_vendido: number;
          cmv: number;
          utilidad_bruta: number;
          margen_bruto_pct: number;
          descuentos_pos: number;
          devoluciones_nc: number;
          resultado_neto: number;
          resultado_neto_pct: number;
          total_tickets: number;
          ticket_promedio: number;
          total_returns: number;
        };
        lineas_ejecutivas: Array<{
          orden: number;
          clave: string;
          concepto: string;
          monto: number;
          tipo: string;
          descripcion: string;
        }>;
        medios_pago: Array<{
          forma_pago_raw: string;
          moneda: string;
          etiqueta: string;
          cantidad: number;
          monto: number;
          porcentaje: number;
        }>;
        cajeras: Array<{
          cajera: string;
          turnos: number;
          tickets: number;
          total_ventas: number;
          descuentos: number;
          ticket_promedio: number;
          porcentaje_ventas: number;
        }>;
      }>("/api/reports/sales/executive-profitability", params),
    downloadSalesExecutivePdf: (params?: { fecha_desde?: string; fecha_hasta?: string; branch_id?: string }) =>
      downloadAuthenticated("/api/reports/export/sales-executive.pdf", params, `informe_ventas_utilidad_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.pdf`),
    downloadSalesExecutiveXlsx: (params?: { fecha_desde?: string; fecha_hasta?: string; branch_id?: string }) =>
      downloadAuthenticated("/api/reports/export/sales-executive.xlsx", params, `informe_ventas_utilidad_${params?.fecha_desde || "inicio"}_${params?.fecha_hasta || "hoy"}.xlsx`),
    inventoryValuation: (params?: { warehouse_id?: string; supplier_id?: string; fecha_corte?: string; section_id?: string; category_id?: string }) =>
      client.get<{
        fecha_corte: string | null;
        total_value: number;
        total_products: number;
        total_units: number;
        by_warehouse: Array<{
          warehouse_id: string;
          warehouse_name: string;
          total_products: number;
          total_units: number;
          total_value: number;
          percentage: number;
        }>;
        by_supplier: Array<{
          supplier_id: string | null;
          supplier_name: string;
          total_products: number;
          total_units: number;
          total_value: number;
          percentage: number;
        }>;
        by_section: Array<{
          section_id: string;
          section_name: string;
          total_products: number;
          total_units: number;
          total_value: number;
          percentage: number;
        }>;
        items: Array<{
          product_id: string;
          sku: string;
          producto: string;
          unidad_medida: string;
          category_id: string;
          categoria: string;
          section_id: string;
          section_name: string;
          supplier_id: string | null;
          supplier_name: string;
          warehouse_id: string;
          warehouse_name: string;
          costo_unitario: number;
          stock: number;
          valor_total: number;
        }>;
      }>("/api/reports/inventory/valuation", params),
    downloadInventoryValuationPdf: (params?: { warehouse_id?: string; supplier_id?: string; fecha_corte?: string; section_id?: string; category_id?: string }) =>
      downloadAuthenticated("/api/reports/export/inventory-valuation.pdf", params, `stock_valorizado_${params?.fecha_corte || "actual"}.pdf`),
    downloadInventoryValuationXlsx: (params?: { warehouse_id?: string; supplier_id?: string; fecha_corte?: string; section_id?: string; category_id?: string }) =>
      downloadAuthenticated("/api/reports/export/inventory-valuation.xlsx", params, `stock_valorizado_${params?.fecha_corte || "actual"}.xlsx`),
    inventoryRotationFiltered: (params?: { supplier_id?: string }) =>
      client.get<any[]>("/api/reports/inventory/rotation", params),
    inventorySupplierAnalysis: (params?: { supplier_id?: string; warehouse_id?: string; fecha_corte?: string }) =>
      client.get<{
        supplier_id: string | null;
        ref_date: string;
        start_30d: string;
        zero_sales_30d: Array<{
          product_id: string;
          sku: string;
          producto: string;
          unidad_medida: string;
          stock_total: number;
          costo_unitario: number;
          valor_inmovilizado: number;
          ultima_venta: string | null;
          dias_sin_venta: number | null;
        }>;
        negative_stock: Array<{
          product_id: string;
          sku: string;
          producto: string;
          unidad_medida: string;
          warehouse_id: string;
          warehouse_name: string;
          stock: number;
          costo_unitario: number;
          valor_deficit: number;
        }>;
        summary: {
          zero_sales_count: number;
          zero_sales_with_stock_count: number;
          zero_sales_capital_inmovilizado: number;
          negative_stock_count: number;
          negative_stock_units: number;
          negative_stock_valor_deficit: number;
        };
      }>("/api/reports/inventory/supplier-analysis", params),
    exportSalesByPeriod: (params?: { fecha_desde?: string; fecha_hasta?: string; agrupar_por?: string }) => client.get<Blob>("/api/reports/export/sales-by-period", params),
    exportInventory: () => client.get<Blob>("/api/reports/export/inventory"),
    exportFifo: () => client.get<Blob>("/api/reports/export/fifo"),
    exportLifo: () => client.get<Blob>("/api/reports/export/lifo"),
    exportCostComparison: () => client.get<Blob>("/api/reports/export/cost-comparison"),
    exportFiscalBook: (params?: { tipo_libro?: string; fecha_desde?: string; fecha_hasta?: string }) => client.get<Blob>("/api/reports/export/fiscal-book", params),
    exportFinancialSummary: (params?: { fecha_desde?: string; fecha_hasta?: string }) => client.get<Blob>("/api/reports/export/financial", params),
  },
  pagopar: {
    checkout: (data: { sale_id?: string; monto?: number; amount?: number; descripcion?: string; order_id?: string; customer_email?: string; customer_name?: string; customer_phone?: string; customer_ci?: string }) => client.post<any>("/v1/pagopar/checkout", data),
    webhook: (data: unknown) => client.post<any>("/v1/pagopar/webhook", data),
    transactions: () => client.get<any[]>("/v1/pagopar/transactions"),
    getTransaction: (id: string) => client.get<any>(`/v1/pagopar/transactions/${id}`),
  },
  kuapay: {
    checkout: (data: { sale_id?: string; monto?: number; amount?: number; description?: string; order_id?: string; customer_email?: string; customer_name?: string; customer_phone?: string; customer_ci?: string; payment_method?: string }) => client.post<any>("/v1/kuapay/checkout", data),
    transactions: () => client.get<any[]>("/v1/kuapay/transactions"),
    getTransaction: (id: string) => client.get<any>(`/v1/kuapay/transactions/${id}`),
  },
  settings: {
    companies: () => client.get<Company[]>("/v1/companies"),
  exchangeRates: {
    list: () => client.get<ExchangeRate[]>("/v1/currency/rates"),
  },
    verticals: () => client.get<Vertical[]>("/v1/admin/verticals"),
  },
  commissions: {
    rules: {
      list: (activo?: boolean) => client.get<CommissionRule[]>(`/v1/companies/${COMPANY_ID}/commission-rules${activo !== undefined ? `?activo=${activo}` : ""}`),
      get: (id: string) => client.get<CommissionRule>(`/v1/commission-rules/${id}`),
      create: (data: Partial<CommissionRule>) => client.post<CommissionRule>("/v1/commission-rules", { ...data, company_id: COMPANY_ID }),
      update: (id: string, data: Partial<CommissionRule>) => client.put<CommissionRule>(`/v1/commission-rules/${id}`, data),
      delete: (id: string) => client.delete<void>(`/v1/commission-rules/${id}`),
    },
    list: (params?: { vendedor_id?: string; estado?: string; sector?: string; tipo_origen?: string; periodo?: string }) => client.get<SalesCommission[]>(`/v1/companies/${COMPANY_ID}/commissions`, params),
    pay: (id: string) => client.post<SalesCommission>(`/v1/commissions/${id}/pay`),
    payBatch: (data: { sector?: string; vendedor_id?: string; commission_ids?: string[]; fecha_pago?: string }) =>
      client.post<{ pagadas: number; monto_total: number; sector?: string }>(`/v1/companies/${COMPANY_ID}/commissions/pay-batch`, data),
    summary: () => client.get<any>(`/v1/companies/${COMPANY_ID}/commissions/summary`),
    calculateBatch: () => client.post<any>(`/v1/companies/${COMPANY_ID}/commissions/calculate-batch`),
    sections: {
      tracking: (periodo?: string) =>
        client.get<{ periodo: string; sections: SectionTrackingRow[] }>(
          `/v1/companies/${COMPANY_ID}/commissions/sections/tracking${periodo ? `?periodo=${encodeURIComponent(periodo)}` : ""}`
        ),
      upsertConfig: (
        sectionId: string,
        data: { meta_venta: number; meta_rentabilidad_pct: number; escalas: SectionScaleItem[]; activo: boolean; members: SectionMemberInfo[] }
      ) => client.put<any>(`/v1/companies/${COMPANY_ID}/commissions/sections/${sectionId}/config`, data),
      calculate: (periodo: string, sectionId?: string) =>
        client.post<{ periodo: string; calculadas: number; monto_total_comisiones: number }>(
          `/v1/companies/${COMPANY_ID}/commissions/sections/calculate`,
          { periodo, ...(sectionId ? { section_id: sectionId } : {}) }
        ),
    },
    cashierProductsSummary: (periodo?: string) =>
      client.get<CashierProductSummary[]>(
        `/v1/companies/${COMPANY_ID}/commissions/cashier-products/summary${periodo ? `?periodo=${encodeURIComponent(periodo)}` : ""}`
      ),
    exportSueldok: (periodo: string, commissionIds?: string[]) =>
      client.post<{ periodo: string; exportadas: number; monto_total: number; detalle_empleados: any[] }>(
        `/v1/companies/${COMPANY_ID}/commissions/export-sueldok`,
        { periodo, ...(commissionIds ? { commission_ids: commissionIds } : {}) }
      ),
  },
  discounts: {
    list: () => client.get<Discount[]>("/v1/discounts"),
    get: (id: string) => client.get<Discount>(`/v1/discounts/${id}`),
    create: (data: Partial<Discount>) => client.post<Discount>("/v1/discounts", data),
    update: (id: string, data: Partial<Discount>) => client.patch<Discount>(`/v1/discounts/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/discounts/${id}`),
  },
  quotes: {
    list: (params?: { estado?: string }) => client.get<Quote[]>(`/v1/companies/${COMPANY_ID}/quotes`, params as any),
    get: (id: string) => client.get<Quote>(`/v1/quotes/${id}`),
    create: (data: Partial<Quote>) => client.post<Quote>("/v1/quotes", data),
    update: (id: string, data: Partial<Quote>) => client.put<Quote>(`/v1/quotes/${id}`, data),
    convertToSale: (id: string, data?: { branch_id?: string; condicion?: string; tipo_comprobante?: string }) => client.post<{ sale: Sale; quote: Quote }>(`/v1/quotes/${id}/convert`, data),
    changeStatus: (id: string, estado: string) => client.post<Quote>(`/v1/quotes/${id}/status?estado=${encodeURIComponent(estado)}`),
    expire: () => client.post<{expiradas: number}>("/v1/quotes/expire"),
  },
  returns: {
    list: (params?: { estado?: string; q?: string; limit?: number; offset?: number }) => client.get<Return[]>(`/v1/companies/${COMPANY_ID}/returns`, params as any),
    get: (id: string) => client.get<Return>(`/v1/returns/${id}`),
    create: (data: Partial<Return>) => client.post<Return>("/v1/returns", data),
    update: (id: string, data: Partial<Return>) => client.patch<Return>(`/v1/returns/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/returns/${id}`),
    motivos: () => client.get<string[]>("/v1/returns/motivos"),
    approve: (id: string, aprobado_por?: string) => client.post<Return>(`/v1/returns/${id}/approve`, { aprobado_por }),
    reject: (id: string, motivo?: string) => client.post<Return>(`/v1/returns/${id}/reject`, { motivo }),
    downloadPdf: (returnId: string, numero?: string) => {
      const clean = (numero || "DEV").replace(/\s+/g, "_")
      return downloadAuthenticated(`/v1/returns/${returnId}/pdf`, {}, `Reporte_Devolucion_${clean}.pdf`)
    },
    getPdfBlobUrl: async (returnId: string): Promise<string> => {
      const token = localStorage.getItem("access_token")
      const url = `${API_BASE}/v1/returns/${returnId}/pdf`
      const res = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      if (!res.ok) throw new Error(`Error ${res.status} al generar el Reporte PDF de Devolución`)
      const blob = await res.blob()
      const fileBlob = new Blob([blob], { type: "application/pdf" })
      return URL.createObjectURL(fileBlob)
    },
    openPdf: async (returnId: string) => {
      const newWin = typeof window !== "undefined" ? window.open("about:blank", "_blank") : null
      try {
        const token = localStorage.getItem("access_token")
        const url = `${API_BASE}/v1/returns/${returnId}/pdf`
        const res = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
        if (!res.ok) throw new Error(`Error ${res.status} al generar el Reporte PDF de Devolución`)
        const blob = await res.blob()
        const fileBlob = new Blob([blob], { type: "application/pdf" })
        const blobUrl = URL.createObjectURL(fileBlob)
        if (newWin && !newWin.closed) {
          newWin.location.href = blobUrl
        } else {
          window.open(blobUrl, "_blank")
        }
        setTimeout(() => URL.revokeObjectURL(blobUrl), 120000)
        return blobUrl
      } catch (err) {
        if (newWin && !newWin.closed) newWin.close()
        throw err
      }
    },
    downloadNotaCreditoPdf: (returnId: string, numero?: string, copy: string = "ORIGINAL: CLIENTE") => {
      const clean = (numero || "NC").replace(/\s+/g, "_")
      return downloadAuthenticated(`/v1/returns/${returnId}/nota-credito/pdf?copy=${encodeURIComponent(copy)}`, {}, `Nota_Credito_${clean}.pdf`)
    },
    getNotaCreditoPdfBlobUrl: async (returnId: string, copy: string = "ORIGINAL: CLIENTE"): Promise<string> => {
      const token = localStorage.getItem("access_token")
      const url = `${API_BASE}/v1/returns/${returnId}/nota-credito/pdf?copy=${encodeURIComponent(copy)}`
      const res = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      if (!res.ok) throw new Error(`Error ${res.status} al generar el PDF Oficial de la Nota de Crédito`)
      const blob = await res.blob()
      const fileBlob = new Blob([blob], { type: "application/pdf" })
      return URL.createObjectURL(fileBlob)
    },
    openNotaCreditoPdf: async (returnId: string, copy: string = "ORIGINAL: CLIENTE") => {
      const newWin = typeof window !== "undefined" ? window.open("about:blank", "_blank") : null
      try {
        const token = localStorage.getItem("access_token")
        const url = `${API_BASE}/v1/returns/${returnId}/nota-credito/pdf?copy=${encodeURIComponent(copy)}`
        const res = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
        if (!res.ok) throw new Error(`Error ${res.status} al generar el PDF Oficial de la Nota de Crédito`)
        const blob = await res.blob()
        const fileBlob = new Blob([blob], { type: "application/pdf" })
        const blobUrl = URL.createObjectURL(fileBlob)
        if (newWin && !newWin.closed) {
          newWin.location.href = blobUrl
        } else {
          window.open(blobUrl, "_blank")
        }
        setTimeout(() => URL.revokeObjectURL(blobUrl), 120000)
        return blobUrl
      } catch (err) {
        if (newWin && !newWin.closed) newWin.close()
        throw err
      }
    },
  },
  salesOrders: {
    list: (params?: { estado?: string; canal?: string; include_items?: boolean; limit?: number }) =>
      client.get<SalesOrder[]>(`/v1/companies/${COMPANY_ID}/sales-orders`, params as any),
    get: (id: string) => client.get<SalesOrder>(`/v1/sales-orders/${id}`),
    create: (data: Partial<SalesOrder>) => client.post<SalesOrder>("/v1/sales-orders", data),
    update: (id: string, data: Partial<SalesOrder>) => client.put<SalesOrder>(`/v1/sales-orders/${id}`, data),
    changeStatus: (id: string, estado: string, motivo?: string) => client.post<SalesOrder>(`/v1/sales-orders/${id}/status?estado=${encodeURIComponent(estado)}${motivo ? `&motivo=${encodeURIComponent(motivo)}` : ""}`),
    approve: (id: string, aprobado_por: string) => client.post<SalesOrder>(`/v1/sales-orders/${id}/approve?aprobado_por=${encodeURIComponent(aprobado_por)}`),
    askBilling: (id: string) => client.post<SalesOrder>(`/v1/sales-orders/${id}/ask-billing`, {}),
    invoiceAndReady: (
      id: string,
      data?: {
        billing_mode?: "sin_nombre" | "con_ruc"
        billing_ruc?: string
        billing_razon_social?: string
      }
    ) => client.post<SalesOrder>(`/v1/sales-orders/${id}/invoice-and-ready`, data || {}),
    prepareUnpaid: (id: string) => client.post<SalesOrder>(`/v1/sales-orders/${id}/prepare-unpaid`, {}),
    verifyPickup: (code: string) =>
      client.post<{
        valid: boolean
        not_found?: boolean
        already_delivered?: boolean
        detail: string
        order: SalesOrder | null
      }>("/v1/sales-orders/verify-pickup", { code, company_id: COMPANY_ID }),
    confirmPickup: (id: string) => client.post<SalesOrder>(`/v1/sales-orders/${id}/confirm-pickup`, {}),
    deleteUnpaid: (id: string, opts?: { notify_customer?: boolean; motivo?: string }) => {
      const qs = new URLSearchParams()
      if (opts?.notify_customer) qs.set("notify_customer", "true")
      if (opts?.motivo) qs.set("motivo", opts.motivo)
      const suffix = qs.toString() ? `?${qs.toString()}` : ""
      return client.delete<{ deleted: boolean; numero: string }>(`/v1/sales-orders/${id}${suffix}`)
    },
    getRefundableItems: (id: string) =>
      client.get<{
        order_id: string
        numero: string
        requires_auto_invoice: boolean
        factura_numero: string | null
        nota_credito_existente: string | null
        lines: Array<{
          key: string
          sale_item_id: string | null
          product_id: string | null
          descripcion: string
          cantidad_original: number
          cantidad_ya_devuelta: number
          cantidad_disponible: number
          precio_unitario: number
          iva_tasa: number
        }>
      }>(`/v1/sales-orders/${id}/refundable-items`),
    returnWithCreditNote: (
      id: string,
      data: {
        motivo: string
        motivo_detalle?: string
        send_whatsapp_nc?: boolean
        items?: Array<{
          sale_item_id?: string | null
          product_id?: string | null
          descripcion?: string
          cantidad: number
          condicion?: string
        }>
      }
    ) =>
      client.post<{
        order: SalesOrder
        return_id: string
        return_numero: string
        factura_numero: string
        nota_credito_numero: string | null
        auto_invoiced: boolean
        total_acreditado: number
      }>(`/v1/sales-orders/${id}/return-credit-note`, data),
  },
  verticals: {
    list: () => client.get<Vertical[]>("/v1/admin/verticals"),
  },
  financeAgent: {
    run: () => client.post<FinanceAgentRun>("/v1/finance-agent/run", { company_id: COMPANY_ID }),
    getControlTower: (companyId?: string) => client.get<any>("/v1/finance-agent/control-tower", { company_id: companyId || COMPANY_ID }),
    cardDetail: (cardType: string, companyId?: string) =>
      client.get<any>("/v1/finance-agent/card-detail", { card_type: cardType, company_id: companyId || COMPANY_ID }),
    getInterAgentSync: (companyId?: string) => client.get<any>("/v1/finance-agent/inter-agent/sync", { company_id: companyId || COMPANY_ID }),
    getCashFlowForecast: (companyId?: string) => client.get<any>("/v1/finance-agent/cash-flow-forecast", { company_id: companyId || COMPANY_ID }),
    chat: (data: { message: string; conversation_history?: any[]; company_id?: string; attachment_name?: string; attachment_type?: string; attachment_data?: string }) =>
      client.post<{ response: string; suggestions: string[]; action_proposal?: any }>("/v1/finance-agent/chat", { company_id: data.company_id || COMPANY_ID, ...data }),
    getBusinessRules: (companyId?: string) => client.get<any[]>("/v1/finance-agent/business-rules", { company_id: companyId || COMPANY_ID }),
    createBusinessRule: (data: { regla: string; categoria?: string; company_id?: string }) => client.post<any>("/v1/finance-agent/business-rules", { company_id: data.company_id || COMPANY_ID, ...data }),
    recommendations: (status?: string, tipo?: string, limit?: number, offset?: number) =>
      client.get<FinanceRecommendation[]>("/v1/finance-agent/recommendations", { company_id: COMPANY_ID, status, tipo, limit, offset }),
    countByTipo: (status?: string) => client.get<{ tipo: string; cantidad: number }[]>("/v1/finance-agent/recommendations/count-by-tipo", { company_id: COMPANY_ID, status }),
    approve: (id: string, approved_by: string, comments?: string) => client.post<{ updated: number }>("/v1/finance-agent/recommendations/bulk-decide?approve=true", { ids: [id], approved_by, comments }),
    reject: (id: string, approved_by: string, comments?: string) => client.post<{ updated: number }>("/v1/finance-agent/recommendations/bulk-decide?approve=false", { ids: [id], approved_by, comments }),
    bulkDecide: (approve: boolean, ids: string[], approved_by: string, comments?: string) =>
      client.post<{ updated: number }>(`/v1/finance-agent/recommendations/bulk-decide?approve=${approve}`, { ids, approved_by, comments }),
  },
  marketingAgent: {
    dashboard: (companyId?: string) =>
      client.get<any>("/v1/marketing-agent/dashboard", { company_id: companyId || COMPANY_ID }),
    chat: (data: {
      message: string
      conversation_history?: any[]
      company_id?: string
      attachment_name?: string
      attachment_type?: string
      attachment_data?: string
    }) =>
      client.post<{ reply: string; action_outcome?: any; suggested_prompts?: string[] }>("/v1/marketing-agent/chat", { company_id: data.company_id || COMPANY_ID, ...data }),
    approveDirective: (data: { directive_id: string; accion: "aprobar_y_ejecutar" | "rechazar"; comentarios?: string; company_id?: string }) =>
      client.post<any>(`/v1/marketing-agent/approve-directive?company_id=${data.company_id || COMPANY_ID}`, {
        directive_id: data.directive_id,
        accion: data.accion,
        comentarios: data.comentarios
      }),
    customersRfm: (params?: { companyId?: string; limit?: number; solo_inactivos?: boolean; min_dias_inactivo?: number; segmento?: string; search?: string }) =>
      client.get<any[]>("/v1/marketing-agent/customers-rfm", {
        company_id: params?.companyId || COMPANY_ID,
        limit: params?.limit || 24,
        solo_inactivos: params?.solo_inactivos || false,
        min_dias_inactivo: params?.min_dias_inactivo,
        segmento: params?.segmento,
        search: params?.search
      }),
    suggestedProductsByTicket: (params: { companyId?: string; ticket_promedio_gs: number; customer_id?: string; limit?: number }) =>
      client.get<any[]>("/v1/marketing-agent/suggested-products-by-ticket", {
        company_id: params.companyId || COMPANY_ID,
        ticket_promedio_gs: params.ticket_promedio_gs,
        customer_id: params.customer_id,
        limit: params.limit || 5,
      }),
    promotionsPulse: (companyId?: string) =>
      client.get<any[]>("/v1/marketing-agent/promotions-pulse", { company_id: companyId || COMPANY_ID }),
    tripartiteSync: (companyId?: string) =>
      client.get<any>("/v1/marketing-agent/tripartite-sync", { company_id: companyId || COMPANY_ID }),
    learnedRules: (companyId?: string) =>
      client.get<any[]>("/v1/marketing-agent/learned-rules", { company_id: companyId || COMPANY_ID }),
    recordRule: (regla: string, companyId?: string) =>
      client.post<any>(`/v1/marketing-agent/record-rule?company_id=${companyId || COMPANY_ID}&regla=${encodeURIComponent(regla)}`, {}),
    reprofileCustomers: (companyId?: string) =>
      client.post<any>(`/v1/marketing-agent/reprofile-customers?company_id=${companyId || COMPANY_ID}`, {}),
    audienceTags: (companyId?: string) =>
      client.get<any[]>("/v1/marketing-agent/audience-tags", { company_id: companyId || COMPANY_ID }),
    createAudienceTag: (params: { tag_name: string; producto_keyword?: string; barrio?: string; min_gasto?: number; companyId?: string }) => {
      const q = new URLSearchParams()
      q.set("company_id", params.companyId || COMPANY_ID)
      q.set("tag_name", params.tag_name)
      if (params.producto_keyword) q.set("producto_keyword", params.producto_keyword)
      if (params.barrio) q.set("barrio", params.barrio)
      if (params.min_gasto) q.set("min_gasto", String(params.min_gasto))
      return client.post<any>(`/v1/marketing-agent/create-audience-tag?${q.toString()}`, {})
    },
    sendCoupon: (data: {
      company_id?: string
      phone?: string
      message: string
      customer_name?: string
      cupon?: string
      descuento_pct?: number
      producto_ids?: string[]
      dias_vigencia?: number
      enviar_whatsapp?: boolean
    }) =>
      client.post<any>("/v1/marketing-agent/send-coupon", { company_id: data.company_id || COMPANY_ID, ...data }),
    overstockDetail: (companyId?: string) =>
      client.get<any>("/v1/marketing-agent/overstock-detail", { company_id: companyId || COMPANY_ID }),
    launchCampaign: (data: {
      company_id?: string
      campaign_id: string
      segmento: string
      message?: string
      crear_en_pos?: boolean
      tipo_accion?: string
      descuento_pct?: number
      descuento_gs?: number
      valor_maximo?: number
      monto_minimo_compra?: number
      excluir_categoria_ids?: string[]
      codigo_cupon?: string
      producto_ids?: string[]
      dias_vigencia?: number
    }) =>
      client.post<any>("/v1/marketing-agent/launch-campaign", { company_id: data.company_id || COMPANY_ID, ...data }),
  },
  riskAgent: {
    dashboard: (dias?: number, companyId?: string) =>
      client.get<any>("/v1/risk-agent/dashboard", { company_id: companyId || COMPANY_ID, dias: dias || 30 }),
    events: (params?: { dias?: number; nivel?: string; categoria?: string; cajero?: string; usuario?: string; accion?: string; solo_descuentos?: boolean; limit?: number; offset?: number; companyId?: string }) =>
      client.get<any[]>("/v1/risk-agent/events", { company_id: params?.companyId || COMPANY_ID, ...params }),
    priceChanges: (params?: { dias?: number; usuario?: string; solo_alertas?: boolean; search?: string; limit?: number; offset?: number; companyId?: string }) =>
      client.get<any>("/v1/risk-agent/price-changes", { company_id: params?.companyId || COMPANY_ID, ...params }),
    promotions: (params?: { dias?: number; solo_alertas?: boolean; search?: string; companyId?: string }) =>
      client.get<any[]>("/v1/risk-agent/promotions", { company_id: params?.companyId || COMPANY_ID, ...params }),
    stockAndVoids: (params?: { dias?: number; usuario?: string; search?: string; limit?: number; companyId?: string }) =>
      client.get<any[]>("/v1/risk-agent/stock-and-voids", { company_id: params?.companyId || COMPANY_ID, ...params }),
    chat: (data: { message: string; conversation_history?: any[]; company_id?: string }) =>
      client.post<{ reply: string; suggested_prompts?: string[] }>("/v1/risk-agent/chat", { company_id: data.company_id || COMPANY_ID, ...data }),
  },
  salesAgent: {
    run: (companyId?: string) => client.post<SalesAgentRun>("/v1/sales-agent/run", { company_id: companyId || COMPANY_ID }),
    getAnalysis: (companyId?: string, params?: { periodo_tipo?: string; fecha_desde?: string; fecha_hasta?: string }) => client.get<any>("/v1/sales-agent/analysis", { company_id: companyId || COMPANY_ID, ...params }),
    getPareto: (params?: { company_id?: string; periodo_tipo?: string; metric_type?: string; search?: string; categoria_id?: string; clase?: string; page?: number; page_size?: number }) => client.get<any>("/v1/sales-agent/pareto", { company_id: params?.company_id || COMPANY_ID, ...params }),
    simulateMargin: (data: { company_id?: string; periodo_tipo?: string; fecha_desde?: string; fecha_hasta?: string; ajustes_categoria?: any[]; ajustes_sku?: any[]; usar_elasticidad?: boolean; target_margen_pct?: number }) => client.post<any>("/v1/sales-agent/simulate-margin", { company_id: data.company_id || COMPANY_ID, ...data }),
    previewSimulation: (data: { company_id?: string; periodo_tipo?: string; fecha_desde?: string; fecha_hasta?: string; ajustes_categoria?: any[]; ajustes_sku?: any[] }) => client.post<any>("/v1/sales-agent/simulate/preview", { company_id: data.company_id || COMPANY_ID, ...data }),
    applyPriceBatch: (data: { company_id?: string; items: { product_id: string; nuevo_precio: number; motivo?: string }[]; motivo_general?: string }) => client.post<any>("/v1/sales-agent/prices/apply-batch", { company_id: data.company_id || COMPANY_ID, ...data }),
    downloadPreviewReport: (data: any, format: "pdf" | "xlsx") => downloadAuthenticatedPost("/v1/sales-agent/reports/simulation-preview", { company_id: data.company_id || COMPANY_ID, format, ...data }, `borrador_remarcacion.${format}`),
    downloadAppliedReport: (data: any, format: "pdf" | "xlsx") => downloadAuthenticatedPost("/v1/sales-agent/reports/batch-applied", { company_id: data.company_id || COMPANY_ID, format, ...data }, `remarcacion_lote_${data.batch_id || "aplicada"}.${format}`),
    chat: (data: { message: string; conversation_history?: any[]; context_tab?: string; company_id?: string }) => client.post<{ reply: string; action_outcome?: any; suggested_prompts?: string[] }>("/v1/sales-agent/chat", { company_id: data.company_id || COMPANY_ID, ...data }),
    applyPrice: (data: { product_id: string; nuevo_precio: number; motivo?: string; escalas?: any[]; company_id?: string }) => client.post<{ success: boolean; mensaje: string; product_name?: string }>("/v1/sales-agent/apply-price", { company_id: data.company_id || COMPANY_ID, ...data }),
    toggleKvi: (data: { product_id: string; es_gancho: boolean; motivo?: string; margen_techo_pct?: number; company_id?: string }) => client.post<any>("/v1/sales-agent/kvi-toggle", { company_id: data.company_id || COMPANY_ID, ...data }),
    getSettings: (companyId?: string) => client.get<any>("/v1/sales-agent/settings", { company_id: companyId || COMPANY_ID }),
    updateSettings: (data: { target_margen_minimo_pct: number; target_margen_ideal_pct: number; metas_por_categoria?: any; whatsapp_por_seccion?: Record<string, string>; company_id?: string }) => client.post<any>("/v1/sales-agent/settings", { company_id: data.company_id || COMPANY_ID, ...data }),
    getBusinessRules: (companyId?: string) => client.get<any[]>("/v1/sales-agent/business-rules", { company_id: companyId || COMPANY_ID }),
    createBusinessRule: (data: { regla: string; categoria?: string; company_id?: string }) => client.post<any>("/v1/sales-agent/business-rules", { company_id: data.company_id || COMPANY_ID, ...data }),
    updateTaskStatus: (data: { task_id: string; estado: string; motivo_descarte?: string; company_id?: string }) => client.post<any>("/v1/sales-agent/action-tasks/status", { company_id: data.company_id || COMPANY_ID, ...data }),
    executeTaskAction: (data: { task_id: string; tipo_accion: string; telefono_whatsapp?: string; product_id?: string; precio_sugerido?: number; company_id?: string }) => client.post<any>("/v1/sales-agent/action-tasks/execute", { company_id: data.company_id || COMPANY_ID, ...data }),
    recommendations: (status?: string, companyId?: string) => client.get<SalesRecommendation[]>("/v1/sales-agent/recommendations", { company_id: companyId || COMPANY_ID, status }),
    approve: (id: string, approved_by: string, comments?: string) => client.post<any>("/v1/sales-agent/recommendations/" + id + "/approve", { approved_by, comments }),
    reject: (id: string, approved_by: string, comments?: string) => client.post<any>("/v1/sales-agent/recommendations/" + id + "/reject", { approved_by, comments }),
  },
  generalAgent: {
    chat: (message: string, history: { role: "user" | "assistant"; content: string }[]) =>
      client.post<{ reply: string }>("/v1/general-agent/chat", { company_id: COMPANY_ID, message, history }),
  },
  accountsReceivable: {
    list: (params?: { estado?: string; customer_id?: string; search?: string; limit?: number; offset?: number; fecha_desde?: string; fecha_hasta?: string }) => client.get<AccountsReceivable[]>(`/v1/companies/${COMPANY_ID}/accounts-receivable`, params),
    count: (params?: { estado?: string }) => client.get<{ total: number }>(`/v1/companies/${COMPANY_ID}/accounts-receivable/count`, params),
    get: (id: string) => client.get<AccountsReceivable>(`/v1/accounts-receivable/${id}`),
    create: (data: Partial<AccountsReceivable>) => client.post<AccountsReceivable>("/v1/accounts-receivable", data),
    update: (id: string, data: Partial<AccountsReceivable>) => client.patch<AccountsReceivable>(`/v1/accounts-receivable/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/accounts-receivable/${id}`),
    aging: (params?: { fecha_corte?: string }) => client.get<any>(`/v1/companies/${COMPANY_ID}/accounts-receivable/aging`, params),
    summary: (params?: { fecha_corte?: string }) => client.get<any>(`/v1/companies/${COMPANY_ID}/accounts-receivable/summary`, params),
    downloadStatementPdf: (customerId: string) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/customers/${customerId}/statement.pdf`, undefined, `estado_cuenta_cliente_${customerId.slice(0, 8)}.pdf`),
    searchEmpresasVinculadas: (search: string) => client.get<string[]>(`/v1/companies/${COMPANY_ID}/accounts-receivable/empresas-vinculadas`, { search }),
    downloadAgingExcel: (params?: { fecha_desde?: string; fecha_hasta?: string; customer_id?: string; empresa_vinculada?: string }) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/export/aging.xlsx`, params, "aging_cuentas_por_cobrar.xlsx"),
    downloadAgingPdf: (params?: { fecha_desde?: string; fecha_hasta?: string; customer_id?: string; empresa_vinculada?: string }) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/export/aging.pdf`, params, "aging_cuentas_por_cobrar.pdf"),
    downloadDeudaDetalladaPdf: (params?: { customer_id?: string; empresa_vinculada?: string; solo_con_saldo?: boolean; fecha_corte?: string }) =>
      downloadAuthenticated(
        `/v1/companies/${COMPANY_ID}/accounts-receivable/export/deuda-detallada.pdf`,
        params ? {
          customer_id: params.customer_id,
          empresa_vinculada: params.empresa_vinculada,
          solo_con_saldo: params.solo_con_saldo !== undefined ? String(params.solo_con_saldo) : undefined,
          fecha_corte: params.fecha_corte,
        } : undefined,
        "deuda_detallada_cuentas_por_cobrar.pdf"
      ),

    downloadCobranzasExcel: (params?: { fecha_desde?: string; fecha_hasta?: string }) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/export/cobranzas.xlsx`, params, "cobranzas.xlsx"),
    downloadCobranzasPdf: (params?: { fecha_desde?: string; fecha_hasta?: string }) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/export/cobranzas.pdf`, params, "cobranzas.pdf"),
    downloadReceiptA5Pdf: (paymentId: string) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/payments/${paymentId}/receipt.pdf`, undefined, `recibo_${paymentId.slice(0, 8)}.pdf`),
    downloadReceiptA6Pdf: (paymentId: string) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/payments/${paymentId}/receipt.pdf`, undefined, `recibo_${paymentId.slice(0, 8)}.pdf`),
    listPayments: (params?: { search?: string; tipo_cliente?: string; fecha_desde?: string; fecha_hasta?: string; limit?: number }) =>
      client.get<any[]>(`/v1/companies/${COMPANY_ID}/accounts-receivable/payments`, params),
    rectifyPayment: (paymentId: string, data: { forma_pago: string; bank_account_id?: string; referencia?: string; fecha_transferencia?: string; motivo: string }) =>
      client.patch<{ status: string; message: string; payment_id: string }>(`/v1/companies/${COMPANY_ID}/accounts-receivable/payments/${paymentId}/rectify`, data),
    pendingForCustomer: (customerId: string) => client.get<{ id: string; numero_documento: string; fecha_emision: string; fecha_vencimiento: string | null; moneda: string; monto_original: number; saldo_pendiente: number; dias_mora: number }[]>(`/v1/companies/${COMPANY_ID}/accounts-receivable/customers/${customerId}/pending`),
    registerPayment: (data: { customer_id: string; monto_total: number; moneda?: string; forma_pago?: string; referencia?: string; fecha?: string; observaciones?: string; aplica_retencion?: boolean; monto_retencion?: number; retencion_numero_comprobante?: string; retencion_fecha?: string; retencion_porcentaje?: number; monto_efectivo_recibido?: number; monto_pyg?: number; monto_brl?: number; monto_usd?: number; monto_transferencia?: number; fecha_transferencia?: string; referencia_transferencia?: string; monto_cheque?: number; tasa_brl?: number; tasa_usd?: number; monto_facturas_canceladas?: number; diferencia_monto?: number; tipo_diferencia?: string; allocations: { accounts_receivable_id: string; monto: number }[] }) =>
      client.post<{ id: string; monto_total: number; allocations: { accounts_receivable_id: string; monto: number; nuevo_saldo: number; nuevo_estado: string }[] }>(`/v1/companies/${COMPANY_ID}/accounts-receivable/payments`, data),
    applyGlobalPayment: (data: {
      customer_id: string;
      monto_total: number;
      moneda?: string;
      forma_pago?: string;
      referencia?: string;
      fecha?: string;
      observaciones?: string;
      accounts_receivable_ids?: string[];
      bank_account_id?: string;
      destino_fondos?: string;
      caja_session_id?: string;
      cheque_numero?: string;
      cheque_banco?: string;
      cheque_librador?: string;
      cheque_ruc?: string;
      cheque_fecha_emision?: string;
      cheque_fecha_cobro?: string;
      aplica_retencion?: boolean;
      monto_retencion?: number;
      retencion_numero_comprobante?: string;
      retencion_fecha?: string;
      retencion_porcentaje?: number;
      monto_efectivo_recibido?: number;
      monto_pyg?: number;
      monto_brl?: number;
      monto_usd?: number;
      monto_transferencia?: number;
      fecha_transferencia?: string;
      referencia_transferencia?: string;
      monto_deposito?: number;
      referencia_deposito?: string;
      monto_tarjeta_debito?: number;
      voucher_tarjeta_debito?: string;
      monto_tarjeta_credito?: number;
      voucher_tarjeta_credito?: string;
      monto_qr?: number;
      referencia_qr?: string;
      monto_pix?: number;
      referencia_pix?: string;
      monto_cheque?: number;
      cheques?: Array<{ numero?: string; banco?: string; librador?: string; ruc?: string; monto: number; fecha_emision?: string; fecha_cobro?: string; moneda?: string }>;
      tasa_brl?: number;
      tasa_usd?: number;
      monto_facturas_canceladas?: number;
      diferencia_monto?: number;
      tipo_diferencia?: string;
      retener_excedente_cheque?: boolean;
      usar_saldo_favor_monto?: number;
      category_id?: string;
      cost_center_id?: string;
      requisicion_id?: string;
      production_area?: string;
    }) =>
      client.post<{ id: string; payment_id: string; numero_recibo: string; monto_total: number; documentos_afectados: number; allocations: any[]; treasury?: any; saldo_a_favor_generado?: number; saldo_a_favor_estado?: string | null }>(`/v1/companies/${COMPANY_ID}/accounts-receivable/payments/apply-global`, data),
    customerCreditBalance: (customerId: string) =>
      client.get<{ customer_id: string; disponible: number; retenido_por_cheque: number; items: any[] }>(`/v1/accounts-receivable/customers/${customerId}/credit-balance`, { company_id: COMPANY_ID }),
    creditBalances: (params?: { estado?: string; search?: string }) =>
      client.get<{ total_disponible: number; total_retenido: number; clientes_con_saldo: number; items: any[] }>(`/v1/companies/${COMPANY_ID}/accounts-receivable/credit-balances`, params as any),
    voidPayment: (paymentId: string, motivo: string) =>
      client.post<{ success: boolean; payment_id: string; numero_recibo: string; documentos_reabiertos: number; monto_restaurado: number; cheques_anulados: number }>(
        `/v1/companies/${COMPANY_ID}/accounts-receivable/payments/${paymentId}/void`,
        { motivo }
      ),
    compensateInternalConsumption: (data: { customer_id: string; accounts_receivable_ids: string[]; category_id: string; cost_center_id?: string; fecha?: string; observaciones?: string }) =>
      client.post<{ success: boolean; payment_id: string; numero_recibo: string; monto_total: number; facturas_canceladas: number; gastos_registrados: number }>(`/v1/companies/${COMPANY_ID}/accounts-receivable/compensate-internal-consumption`, data),
    verifyReceipt: (paymentId: string) => client.get<any>(`/v1/accounts-receivable/receipts/${paymentId}/verify`),
    documentPayments: (id: string) => client.get<{ id: string; fecha: string; forma_pago: string | null; referencia: string | null; observaciones: string | null; monto: number; created_at: string }[]>(`/v1/accounts-receivable/${id}/payments`),
    customerPayments: (customerId: string) => client.get<{ id: string; fecha: string; monto_total: number; forma_pago: string | null; referencia: string | null; observaciones: string | null; created_at: string; allocations: { accounts_receivable_id: string; numero_documento: string; monto: number }[] }[]>(`/v1/companies/${COMPANY_ID}/accounts-receivable/customers/${customerId}/payments`),
    corporateAgreementsSummary: () => client.get<any[]>(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-agreements/summary`),
    corporateAgreementPendingDocs: (empresa: string, fecha_corte?: string, tipo_destino?: string) =>
      client.get<any>(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-agreements/${encodeURIComponent(empresa)}/pending-docs`, {
        ...(fecha_corte ? { fecha_corte } : {}),
        ...(tipo_destino ? { tipo_destino } : {}),
      }),
    downloadExtractosEmpresaPdf: (empresa: string, periodo: string, fecha_corte?: string, doc_ids?: string[]) =>
      downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-agreements/${encodeURIComponent(empresa)}/extractos.pdf`, {
        periodo,
        ...(fecha_corte ? { fecha_corte } : {}),
        ...(doc_ids && doc_ids.length > 0 ? { doc_ids: doc_ids.join(",") } : {}),
      }, `extractos_${empresa.replace(/\s+/g, '_')}_${periodo}.pdf`),
    downloadConsolidadoEmpresaPdf: (empresa: string, periodo: string, fecha_corte?: string, doc_ids?: string[]) =>
      downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-agreements/${encodeURIComponent(empresa)}/consolidado.pdf`, {
        periodo,
        ...(fecha_corte ? { fecha_corte } : {}),
        ...(doc_ids && doc_ids.length > 0 ? { doc_ids: doc_ids.join(",") } : {}),
      }, `consolidado_${empresa.replace(/\s+/g, '_')}_${periodo}.pdf`),
    createCorporateRemission: (data: { empresa_vinculada_nombre: string; periodo_mes: string; fecha_corte?: string; tipo_destino?: string; accounts_receivable_ids?: string[]; notas?: string }) => client.post<any>(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-agreements/remit`, data),
    listCorporateRemissions: (empresa?: string) => client.get<any[]>(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions`, empresa ? { empresa_nombre: empresa } : undefined),
    getCorporateRemissionDetail: (id: string) => client.get<any>(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions/${id}`),
    updateCorporateRemission: (id: string, data: { periodo_mes?: string; fecha_corte?: string; notas?: string; accounts_receivable_ids?: string[] }) =>
      client.put<any>(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions/${id}`, data),
    downloadRemisionPdf: (id: string, numero?: string) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions/${id}/pdf`, undefined, `remision_${numero || id.slice(0, 8)}.pdf`),
    downloadRemisionExtractosPdf: (id: string, numero?: string) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions/${id}/extractos.pdf`, undefined, `extractos_remision_${numero || id.slice(0, 8)}.pdf`),
    downloadRemisionReciboPdf: (id: string, numero?: string) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions/${id}/receipt.pdf`, undefined, `recibo_${numero || id.slice(0, 8)}.pdf`),
    downloadRemisionRecibosIndividualesPdf: (id: string, numero?: string) => downloadAuthenticated(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions/${id}/individual-receipts.pdf`, undefined, `recibos_individuales_${numero || id.slice(0, 8)}.pdf`),
    listRemisionRecibosIndividuales: (id: string) => client.get<any[]>(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions/${id}/individual-receipts`),
    payCorporateRemission: (id: string, data: {
      monto?: number;
      forma_pago?: string;
      bank_account_id?: string;
      destino_fondos?: string;
      referencia?: string;
      fecha_pago?: string;
      notas?: string;
      numero_cheque?: string;
      banco_cheque?: string;
      es_cheque_diferido?: boolean;
      fecha_cheque_emision?: string;
      fecha_cheque_cobro?: string;
      titular_cheque?: string;
      monto_pyg?: number;
      monto_brl?: number;
      monto_usd?: number;
      tasa_brl?: number;
      tasa_usd?: number;
      monto_transferencia?: number;
      fecha_transferencia?: string;
      referencia_transferencia?: string;
      monto_deposito?: number;
      referencia_deposito?: string;
      monto_cheque?: number;
      cheques?: Array<{ numero?: string; banco?: string; librador?: string; ruc?: string; monto: number; fecha_emision?: string; fecha_cobro?: string; moneda?: string }>;
      monto_tarjeta_debito?: number;
      voucher_tarjeta_debito?: string;
      monto_tarjeta_credito?: number;
      voucher_tarjeta_credito?: string;
      monto_qr?: number;
      referencia_qr?: string;
      monto_pix?: number;
      referencia_pix?: string;
      aplica_retencion?: boolean;
      monto_retencion?: number;
      retencion_numero_comprobante?: string;
      retencion_fecha?: string;
      retencion_porcentaje?: number;
    }) => client.post<any>(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions/${id}/pay`, data),
    revertCorporateRemissionPayment: (id: string, data?: { motivo?: string }) =>
      client.post<any>(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions/${id}/revert-payment`, data || {}),
    cancelCorporateRemission: (id: string, data?: { motivo?: string }) =>
      client.post<any>(`/v1/companies/${COMPANY_ID}/accounts-receivable/corporate-remissions/${id}/cancel`, data || {}),
    listBanks: () => client.get<any[]>("/v1/financial/banks", { company_id: COMPANY_ID } as any),
    getCreditBlockingPolicy: () => client.get<{ bloqueo_mora_activo: boolean; dias_mora_limite: number }>(`/v1/companies/${COMPANY_ID}/accounts-receivable/credit-policy`),
    updateCreditBlockingPolicy: (data: { bloqueo_mora_activo: boolean; dias_mora_limite: number }) => client.put<{ bloqueo_mora_activo: boolean; dias_mora_limite: number }>(`/v1/companies/${COMPANY_ID}/accounts-receivable/credit-policy`, data),
  },

  backups: {
    list: () => client.get<Backup[]>("/v1/backups"),
    create: (schema_name?: string, tenant_id?: string, tenant_slug?: string) => {
      const params = new URLSearchParams()
      if (schema_name) params.append("schema_name", schema_name)
      if (tenant_id) params.append("tenant_id", tenant_id)
      if (tenant_slug) params.append("tenant_slug", tenant_slug)
      const qs = params.toString()
      return client.post<Backup>(`/v1/backups${qs ? "?" + qs : ""}`)
    },
    get: (id: string) => client.get<Backup>(`/v1/backups/${id}`),
    download: (id: string) => client.get<Blob>(`/v1/backups/${id}/download`),
    downloadUrl: (id: string) => `${API_BASE}/v1/backups/${id}/download`,
    delete: (id: string) => client.delete<void>(`/v1/backups/${id}`),
    cleanup: () => client.post<{ deleted: number }>("/v1/backups/cleanup"),
    getSchedule: () => client.get<BackupScheduleConfig>("/v1/backups/schedule"),
    updateSchedule: (config: Partial<BackupScheduleConfig>) => client.put<BackupScheduleConfig>("/v1/backups/schedule", config),
  },
  variants: {
    list: (productId?: string) => client.get<any[]>("/v1/variants", { product_id: productId } as any),
    get: (id: string) => client.get<any>(`/v1/variants/${id}`),
    create: (data: any) => client.post<any>("/v1/variants", { ...data, company_id: COMPANY_ID }),
    update: (id: string, data: any) => client.patch<any>(`/v1/variants/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/variants/${id}`),
  },
  priceLists: {
    list: () => client.get<PriceList[]>("/v1/price-lists"),
    get: (id: string) => client.get<PriceList>(`/v1/price-lists/${id}`),
    create: (data: Partial<PriceList>) => client.post<PriceList>("/v1/price-lists", data),
    update: (id: string, data: Partial<PriceList>) => client.patch<PriceList>(`/v1/price-lists/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/price-lists/${id}`),
    items: (listId: string) => client.get<PriceListItem[]>(`/v1/price-lists/${listId}/items`),
    addItem: (listId: string, data: Partial<PriceListItem>) => client.post<PriceListItem>(`/v1/price-lists/${listId}/items`, data),
    updateItem: (itemId: string, data: Partial<PriceListItem>) => client.patch<PriceListItem>(`/v1/price-lists/items/${itemId}`, data),
    removeItem: (itemId: string) => client.delete<void>(`/v1/price-lists/items/${itemId}`),
    getAuditModifiedProducts: () => client.get<any[]>("/v1/price-lists/audit-modified-products"),
    resolvePrice: (customerId: string, productId: string, quantity = 1) => client.get<{ precio: number; price_list_id: string; source: string } | null>("/v1/price-lists/lookup", { customer_id: customerId, product_id: productId, quantity }),
    tiersSummary: () => client.get<{ total_lists: number; active_lists: number; total_tiers: number; total_products_with_tiers: number; breakdown: { min_qty: number; count: number }[] }>("/v1/price-lists/tiers-summary"),
    productsWithTiers: (params?: { search?: string; min_qty?: number; limit?: number; offset?: number }) => client.get<{ total: number; items: any[]; limit: number; offset: number }>("/v1/price-lists/products-with-tiers", params as any),
    variations: (params?: {
      fecha_desde?: string
      fecha_hasta?: string
      tipo?: string
      search?: string
      order_by?: string
      page?: number
      page_size?: number
    }) => client.get<PriceVariationsResponse>("/v1/price-lists/variations", params as any),
    exportVariationsCsv: (params?: {
      fecha_desde?: string
      fecha_hasta?: string
      tipo?: string
      search?: string
      order_by?: string
    }) => {
      const q = new URLSearchParams()
      if (params?.fecha_desde) q.set("fecha_desde", params.fecha_desde)
      if (params?.fecha_hasta) q.set("fecha_hasta", params.fecha_hasta)
      if (params?.tipo) q.set("tipo", params.tipo)
      if (params?.search) q.set("search", params.search)
      if (params?.order_by) q.set("order_by", params.order_by)
      const qs = q.toString() ? `?${q.toString()}` : ""
      return downloadAuthenticated(`/v1/price-lists/variations/export/csv${qs}`, {}, `variaciones_precios_${getTodayAsuncion()}.csv`)
    },
    exportVariationsPdf: (params?: {
      fecha_desde?: string
      fecha_hasta?: string
      tipo?: string
      search?: string
      order_by?: string
    }) => {
      const q = new URLSearchParams()
      if (params?.fecha_desde) q.set("fecha_desde", params.fecha_desde)
      if (params?.fecha_hasta) q.set("fecha_hasta", params.fecha_hasta)
      if (params?.tipo) q.set("tipo", params.tipo)
      if (params?.search) q.set("search", params.search)
      if (params?.order_by) q.set("order_by", params.order_by)
      const qs = q.toString() ? `?${q.toString()}` : ""
      return downloadAuthenticated(`/v1/price-lists/variations/export/pdf${qs}`, {}, `reporte_variaciones_precios_${getTodayAsuncion()}.pdf`)
    },
  },

  posTerminalTransactions: {
    create: (data: Partial<PosTerminalTransaction>) => client.post<PosTerminalTransaction>("/v1/pos-terminal-transactions", data),
    update: (id: string, data: Partial<PosTerminalTransaction>) => client.patch<PosTerminalTransaction>(`/v1/pos-terminal-transactions/${id}`, data),
  },
  paymentIntegrations: {
    get: (provider: "bancard" | "plugpay" | "dinelco" | "bancard_qr") => client.get<PaymentIntegrationConfig | null>(`/v1/payment-integrations/${provider}`),
    update: (provider: "bancard" | "plugpay" | "dinelco" | "bancard_qr", data: { environment?: string; enabled?: boolean; config?: Record<string, any> }) =>
      client.put<PaymentIntegrationConfig>(`/v1/payment-integrations/${provider}`, data),
  },
  bancardQr: {
    generate: (data: { amount: number; description?: string; punto_emision?: string }) =>
      client.post<{ hook_alias: string; amount: number; description?: string; qr_url?: string; qr_data?: string; status: string; created_at: string }>("/v1/bancard-qr/generate", data),
    status: (hookAlias: string) =>
      client.get<{
        hook_alias: string; status: string; amount: number
        response_code?: string; response_description?: string
        ticket_number?: string; authorization_code?: string
        account_type?: string; card_last_numbers?: string
        payer_name?: string; payer_lastname?: string; confirmed_at?: string
      }>(`/v1/bancard-qr/status/${hookAlias}`),
    revert: (hookAlias: string) =>
      client.put<{ hook_alias: string; status: string; response_code?: string; response_description?: string }>(`/v1/bancard-qr/revert/${hookAlias}`, {}),
  },
  labelPrinting: {
    getPrinterConfig: (tipo: "pantum_rollo" | "zebra_zpl" | "zc300_tarjeta") => client.get<any | null>(`/v1/label-printing/printer-config/${tipo}`),
    updatePrinterConfig: (tipo: "pantum_rollo" | "zebra_zpl" | "zc300_tarjeta", data: Record<string, any>) => client.put<any>(`/v1/label-printing/printer-config/${tipo}`, data),
    listTemplates: (tipoImpresora?: string) => client.get<any[]>("/v1/label-printing/templates", tipoImpresora ? { tipo_impresora: tipoImpresora } : undefined),
    createTemplate: (data: Record<string, any>) => client.post<any>("/v1/label-printing/templates", data),
    aprobarTemplate: (id: string) => client.post<any>(`/v1/label-printing/templates/${id}/aprobar`, {}),
    getTemplateAprobada: (tipo: "pantum_rollo" | "zebra_zpl") =>
      client.get<any | null>(`/v1/label-printing/templates/aprobada/${tipo}`),
    tokenEstacion: () => client.post<{ token: string; ruta: string }>("/v1/label-printing/station-token", {}),
    deleteTemplate: (id: string) => client.delete<void>(`/v1/label-printing/templates/${id}`),
    resolve: (filtro: Record<string, any>) => client.post<any[]>("/v1/label-printing/resolve", filtro),
    printZebra: (data: { items: any[]; template_id?: string }) => client.post<{ zpl: string; enviado_por_red: boolean }>("/v1/label-printing/print/zebra", data),
    getQzCertificate: () => client.get<{ certificate: string }>("/v1/label-printing/qz-certificate"),
    signQzRequest: (request: string) => client.post<{ signature: string }>("/v1/label-printing/qz-sign", { request }),
    printPantum: (data: { items: any[]; campos: Record<string, any> }) =>
      client.post<{ tspl: string; etiquetas: number }>("/v1/label-printing/print/pantum", data),
    calibracion: (tipo: "pantum_rollo" | "zebra_zpl", modo: "regla" | "medio" | "config" | "minimo" = "regla") =>
      client.post<{ comandos: string; printer_name: string | null }>(`/v1/label-printing/calibracion/${tipo}?modo=${modo}`, {}),
  },
  intelifact: {
    getConfig: () => client.get<any | null>("/v1/intelifact/config"),
    updateConfig: (data: Record<string, any>) => client.put<any>("/v1/intelifact/config", data),
    previewInvoice: (data: Record<string, any>) => client.post<any>("/v1/intelifact/invoices/preview", data),
    telemetryStatus: () => client.get<{ disponible: boolean; detalle?: any; error?: string }>("/v1/intelifact/telemetry/status"),
  },
  plugpay: {
    compliance: (cpf: string) => client.get<{ ok: boolean; data?: any; error_message?: string }>(`/v1/plugpay/compliance/${cpf}`),
    createPix: (data: { monto: number; moneda?: string; customer_cpf?: string; customer_cpf_cnpj?: string; sale_id?: string; customer_id?: string }) =>
      client.post<{ ok: boolean; data?: any; error_message?: string; transaction_log_id?: string }>("/v1/plugpay/pix/create", data),
    pixStatus: (referenciaInterna: string) =>
      client.get<{ ok: boolean; data?: any; error_message?: string }>(`/v1/plugpay/pix/status/${referenciaInterna}`),
    getLastPendingPix: () =>
      client.get<{
        ok: boolean;
        transaction_log_id?: string;
        referencia_interna?: string;
        id_transacao?: string;
        monto?: number;
        value_brl?: number;
        created_at?: string;
        live_status?: any;
        is_approved?: boolean;
        status_code?: number;
        error_message?: string;
      }>("/v1/plugpay/pix/last-pending"),
    pixQrcode: (referenciaInterna: string) =>
      client.get<{ ok: boolean; data?: any; error_message?: string }>(`/v1/plugpay/pix/qrcode/${referenciaInterna}`),
    quotePix: (data: { monto: number; moneda?: string }) =>
      client.post<{ ok: boolean; data?: any; error_message?: string }>("/v1/plugpay/pix/quote", data),
    calcularParcelado: (data: { monto: number; moneda?: string; cuotas: number }) =>
      client.post<{ ok: boolean; data?: any; error_message?: string }>("/v1/plugpay/credito-parcelado/calcular", data),
    startParcelado: (data: { monto: number; moneda?: string; cuotas: number; customer_cpf: string; customer_phone: string; sale_id?: string; customer_id?: string }) =>
      client.post<{ ok: boolean; data?: any; error_message?: string; transaction_log_id?: string }>("/v1/plugpay/credito-parcelado/start", data),
    parceladoStatus: (referenciaInterna: string) =>
      client.get<{ ok: boolean; data?: any; error_message?: string }>(`/v1/plugpay/credito-parcelado/${referenciaInterna}`),
    cancelParcelado: (referenciaInterna: string) =>
      client.post<{ ok: boolean; data?: any; error_message?: string }>(`/v1/plugpay/credito-parcelado/cancel/${referenciaInterna}`, {}),
    linkSale: (txnId: string, saleId: string) => client.patch<{ message: string }>(`/v1/plugpay/transactions/${txnId}/link-sale/${saleId}`, {}),
    getTransactions: (params?: { fecha_desde?: string; fecha_hasta?: string; tipo_operacion?: string; exitosa?: boolean; limit?: number; offset?: number }) =>
      client.get<{ ok: boolean; items: any[]; total: number; limit: number; offset: number }>("/v1/plugpay/transactions", params),
    getSummary: (params?: { fecha_desde?: string; fecha_hasta?: string }) =>
      client.get<{
        ok: boolean;
        total_transacciones: number;
        total_exitosas: number;
        total_fallidas: number;
        tasa_exito_pct: number;
        volumen_pix_brl: number;
        volumen_pix_pyg: number;
        volumen_parcelado_brl: number;
        volumen_parcelado_pyg: number;
        total_volumen_brl: number;
        total_volumen_pyg: number;
        transacciones_con_venta: number;
      }>("/v1/plugpay/summary", params),
    // === BEGIN E-PIX EXPERIMENT (REMOVER BLOQUE COMPLETO) ===
    epixAccessCheck: () =>
      client.get<{ ok: boolean; email?: string; nombre?: string }>("/v1/plugpay/epix/access-check"),
    epixPending: () =>
      client.get<{
        ok: boolean;
        pending: Array<{
          id: string;
          id_transacao: string;
          referencia_interna: string;
          cpf: string;
          monto_pyg: number;
          value_brl: number;
          value_brl_str: string;
          cajero: string;
          created_at: string | null;
          created_at_asu: string;
          decided_at_asu: string | null;
          decided_by: string | null;
          status: number;
          status_label: string;
          sale_id: string | null;
          exitosa: boolean;
        }>;
        recent: Array<{
          id: string;
          id_transacao: string;
          referencia_interna: string;
          cpf: string;
          monto_pyg: number;
          value_brl: number;
          value_brl_str: string;
          cajero: string;
          created_at: string | null;
          created_at_asu: string;
          decided_at_asu: string | null;
          decided_by: string | null;
          status: number;
          status_label: string;
          sale_id: string | null;
          exitosa: boolean;
        }>;
        server_time_asu: string;
      }>("/v1/plugpay/epix/pending"),
    epixInspect: (payload: string) =>
      client.post<{
        ok: boolean;
        error_message?: string;
        item?: {
          id: string;
          id_transacao: string;
          referencia_interna: string;
          cpf: string;
          monto_pyg: number;
          value_brl: number;
          value_brl_str: string;
          cajero: string;
          created_at: string | null;
          created_at_asu: string;
          decided_at_asu: string | null;
          decided_by: string | null;
          status: number;
          status_label: string;
          sale_id: string | null;
          exitosa: boolean;
        };
      }>("/v1/plugpay/epix/inspect", { payload }),
    epixDecide: (referencia_interna: string, decision: "approve" | "reject") =>
      client.post<{
        ok: boolean;
        error_message?: string;
        item?: {
          id: string;
          id_transacao: string;
          referencia_interna: string;
          cpf: string;
          monto_pyg: number;
          value_brl: number;
          value_brl_str: string;
          cajero: string;
          created_at: string | null;
          created_at_asu: string;
          decided_at_asu: string | null;
          decided_by: string | null;
          status: number;
          status_label: string;
          sale_id: string | null;
          exitosa: boolean;
        };
      }>("/v1/plugpay/epix/decide", { referencia_interna, decision }),
    // === END E-PIX EXPERIMENT ===
  },
  integrations: {
    configs: () => client.get<IntegrationConfig[]>("/api/integrations/configs"),
    getConfig: (id: string) => client.get<IntegrationConfig>(`/api/integrations/configs/${id}`),
    createConfig: (data: Partial<IntegrationConfig>) => client.post<IntegrationConfig>("/api/integrations/configs", data),
    updateConfig: (id: string, data: Partial<IntegrationConfig>) => client.patch<IntegrationConfig>(`/api/integrations/configs/${id}`, data),
    deleteConfig: (id: string) => client.delete<void>(`/api/integrations/configs/${id}`),
    testConfig: (id: string) => client.post<any>(`/api/integrations/configs/${id}/test`),
    deliveries: () => client.get<IntegrationDelivery[]>("/api/integrations/deliveries"),
    getDelivery: (id: string) => client.get<IntegrationDelivery>(`/api/integrations/deliveries/${id}`),
    retryDelivery: (id: string) => client.post<IntegrationDelivery>(`/api/integrations/deliveries/${id}/retry`),
    posKpis: () => client.get<any>("/v1/integrations/pos/kpis"),
    posTransactions: (params?: { limit?: number; procesador?: string }) => client.get<any[]>("/v1/integrations/pos/transactions", params),
    posMatch: (data: any) => client.post<any[]>("/v1/integrations/pos/match", data),
    posClaim: (data: any) => client.post<any>("/v1/integrations/pos/claim", data),
  },
  intelicont: {
    syncConfig: () => client.get<any>("/v1/intelicont/sync-config"),
    updateSyncConfig: (data: unknown) => client.put<any>("/v1/intelicont/sync-config", data),
    entries: () => client.get<InteliContEntry[]>("/v1/intelicont/entries"),
    generate: () => client.post<any>("/v1/intelicont/generate"),
    sync: () => client.post<any>("/v1/intelicont/sync"),
    pending: () => client.get<any[]>("/v1/intelicont/entries?limit=200").then(rows => rows.filter(e => e.sync_status === "pendiente")),
    bulkSync: () => client.post<any>("/v1/intelicont/sync-all"),
  },
  inteliaudit: {
    syncConfig: () => client.get<any>("/v1/inteliaudit/sync-config"),
    createSyncConfig: (data: unknown) => client.post<any>("/v1/inteliaudit/sync-config", data),
    updateSyncConfig: (data: unknown) => client.put<any>("/v1/inteliaudit/sync-config", data),
    logs: (params?: { accion?: string; entidad?: string; limit?: number; offset?: number }) => client.get<InteliAuditEvent[]>("/v1/inteliaudit/logs", { ...params }),
    events: () => client.get<string[]>("/v1/inteliaudit/events"),
    recordEvent: (data: Partial<InteliAuditEvent>) => client.post<InteliAuditEvent>("/v1/inteliaudit/audit-event", data),
    syncAll: () => client.post<any>("/v1/inteliaudit/sync-all"),
    pushAnomalies: () => client.post<any>("/v1/inteliaudit/push-anomalies"),
  },
  sueldok: {
    getSSOUrl: (redirect?: string, companyId?: string) => client.get<any>("/v1/sueldok/sso-url", { redirect, company_id: companyId }),
    getSummary: (companyId?: string) => client.get<any>("/v1/sueldok/summary", { company_id: companyId }),
    getShifts: (companyId?: string) => client.get<any>("/v1/sueldok/shifts", { company_id: companyId }),
    syncShifts: (data: any) => client.post<any>("/v1/sueldok/sync-shifts", data),
    getProductivityBonuses: (companyId?: string) => client.get<any[]>("/v1/sueldok/productivity-bonuses", { company_id: companyId }),
    exportBonuses: (data: any) => client.post<any>("/v1/sueldok/export-bonuses", data),
    syncConfig: () => client.get<any>("/v1/sueldok/sync-config"),
    createSyncConfig: (data: unknown) => client.post<any>("/v1/sueldok/sync-config", data),
    updateSyncConfig: (data: unknown) => client.put<any>("/v1/sueldok/sync-config", data),
    syncPayroll: (data: unknown) => client.post<any>("/v1/sueldok/sync/payroll", data),
    syncCommissions: (companyId: string, periodo: string) => client.post<any>("/v1/sueldok/sync/sales-commissions", { company_id: companyId, periodo }),
    events: () => client.get<string[]>("/v1/sueldok/events"),
    createSettlement: (data: any) => {
      const salario = Number(data.salario_base ?? data.salario_mes_monto ?? 0)
      const vacaciones = Number(data.vacaciones_monto ?? data.vacaciones_causadas_monto ?? 0)
      const aguinaldo = Number(data.aguinaldo_proporcional ?? data.aguinaldo_proporcional_monto ?? 0)
      const preaviso = Number(data.preaviso ?? data.preaviso_monto ?? 0)
      const indemnizacion = Number(data.indemnizacion_legal ?? data.indemnizacion_monto ?? 0)
      const extraClub = Number(data.descuento_extra_club ?? 0)
      const anticipos = Number(data.descuento_anticipos ?? 0)
      const totalDesc = Number(data.descuentos_monto ?? 0)
      const descuentosVarios = data.descuentos_varios !== undefined
        ? Number(data.descuentos_varios)
        : Math.max(0, totalDesc - (extraClub + anticipos))

      const calculatedNeto = Math.max(0, salario + vacaciones + aguinaldo + preaviso + indemnizacion - (descuentosVarios + extraClub + anticipos))

      return client.post<LaborSettlement>(`/v1/sueldok/settlements?company_id=${COMPANY_ID}`, {
        ...data,
        fecha_salida: data.fecha_salida || data.fecha_egreso,
        motivo: data.motivo || data.motivo_egreso || "despido_sin_causa",
        salario_base: salario,
        monto_dias_trabajados: data.monto_dias_trabajados ?? salario,
        dias_trabajados_mes: data.dias_trabajados_mes ?? 0,
        vacaciones_monto: vacaciones,
        aguinaldo_proporcional: aguinaldo,
        preaviso: preaviso,
        indemnizacion_legal: indemnizacion,
        descuentos_varios: descuentosVarios,
        total_liquidacion_neta: data.total_liquidacion_neta ?? data.total_neto ?? calculatedNeto,
        generar_op: data.generar_op !== undefined ? data.generar_op : (data.generar_orden_pago !== undefined ? data.generar_orden_pago : (calculatedNeto > 0)),
        liquidar_inmediato: data.liquidar_inmediato !== undefined ? data.liquidar_inmediato : (data.desembolso_inmediato ?? false),
        forma_pago: data.forma_pago ?? data.metodo_pago ?? "transferencia",
        referencia_transferencia: data.referencia_transferencia ?? data.referencia,
      })
    },
    listSettlements: () => client.get<LaborSettlement[]>(`/v1/sueldok/settlements`, { company_id: COMPANY_ID }),
    annulSettlement: (settlementId: string, params?: { employee_ci?: string; employee_id?: string }) => {
      const q = new URLSearchParams({ company_id: COMPANY_ID })
      if (params?.employee_ci) q.set("employee_ci", params.employee_ci)
      if (params?.employee_id) q.set("employee_id", params.employee_id)
      return client.post<any>(`/v1/sueldok/settlements/${settlementId}/annul?${q.toString()}`)
    },
    updateSettlement: (settlementId: string, data: any) => {
      const q = new URLSearchParams({ company_id: COMPANY_ID })
      return client.put<any>(`/v1/sueldok/settlements/${settlementId}?${q.toString()}`, data)
    },
    downloadSettlementReceiptPdf: (settlementId: string, filename?: string) =>
      downloadAuthenticated(`/v1/sueldok/settlements/${settlementId}/receipt-pdf?company_id=${COMPANY_ID}`, {}, filename || `recibo_finiquito_${settlementId.slice(0, 8)}.pdf`),
    createDossier: (data: any) => client.post<any>(`/v1/sueldok/dossiers?company_id=${COMPANY_ID}`, data),
    syncFromSueldok: (periodo?: string, apiKey?: string, force: boolean = false) => {
      const q = new URLSearchParams({ company_id: COMPANY_ID, force: String(force) })
      if (periodo) q.set("periodo", periodo)
      if (apiKey) q.set("api_key", apiKey)
      return client.post<any>(`/v1/sueldok/dossiers/sync-from-sueldok?${q.toString()}`)
    },
    listDossiers: () => client.get<any[]>(`/v1/sueldok/dossiers`, { company_id: COMPANY_ID }),
    getDossier: (id: string) => client.get<any>(`/v1/sueldok/dossiers/${id}`, { company_id: COMPANY_ID }),
    executeCompensations: (dossierId: string) => client.post<any>(`/v1/sueldok/dossiers/${dossierId}/execute-compensations?company_id=${COMPANY_ID}`),
    downloadCompensationsPdf: (dossierId: string, tipo?: string, filename?: string) => {
      const q = new URLSearchParams({ company_id: COMPANY_ID })
      if (tipo) q.set("tipo", tipo)
      const defaultFilename = tipo === "uniformes"
        ? "recibo_neteo_uniformes.pdf"
        : (tipo === "extra_club" ? "comprobante_neteo_extraclub.pdf" : "comprobante_compensaciones_nomina.pdf")
      return downloadAuthenticated(`/v1/sueldok/dossiers/${dossierId}/compensations-pdf?${q.toString()}`, {}, filename || defaultFilename)
    },
    executeNetPhase: (dossierId: string, phaseId: string, banco?: string, referencia?: string) => {
      const q = new URLSearchParams({ company_id: COMPANY_ID })
      if (banco) q.set("banco", banco)
      if (referencia) q.set("referencia", referencia)
      return client.post<any>(`/v1/sueldok/dossiers/${dossierId}/phases/${phaseId}/execute-net?${q.toString()}`)
    },
    executeThirdPartyPhase: (dossierId: string, phaseId: string, chequeNumero?: string, bancoNombre?: string) => {
      const q = new URLSearchParams({ company_id: COMPANY_ID })
      if (chequeNumero) q.set("cheque_numero", chequeNumero)
      if (bancoNombre) q.set("banco_nombre", bancoNombre)
      return client.post<any>(`/v1/sueldok/dossiers/${dossierId}/phases/${phaseId}/execute-third-party?${q.toString()}`)
    },
    adjustIpsPhase: (dossierId: string, phaseId: string, data: { monto_ajustado: number; motivo_ajuste?: string }) =>
      client.post<any>(`/v1/sueldok/dossiers/${dossierId}/phases/${phaseId}/adjust-ips?company_id=${COMPANY_ID}`, data),
    executeIpsPhase: (dossierId: string, phaseId: string, data?: { monto_ajustado?: number; motivo_ajuste?: string }) =>
      client.post<any>(`/v1/sueldok/dossiers/${dossierId}/phases/${phaseId}/execute-ips?company_id=${COMPANY_ID}`, data || {}),
    revertPhase: (dossierId: string, phaseId: string) =>
      client.post<any>(`/v1/sueldok/dossiers/${dossierId}/phases/${phaseId}/revert?company_id=${COMPANY_ID}`),
    getThirdPartyPunteo: (dossierId: string, phaseId: string) =>
      client.get<any>(`/v1/sueldok/dossiers/${dossierId}/phases/${phaseId}/punteo?company_id=${COMPANY_ID}`),
    downloadAnnexPdf: async (dossierId: string, phaseId: string, filename?: string) => {
      const token = localStorage.getItem("access_token") || localStorage.getItem("token") || ""
      const res = await fetch(`${API_BASE}/v1/sueldok/dossiers/${dossierId}/phases/${phaseId}/annex-pdf?company_id=${COMPANY_ID}`, {
        headers: {
          Authorization: `Bearer ${token}`
        }
      })
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}))
        throw new Error(errJson.detail || "Error al descargar la Planilla Anexa PDF")
      }
      const blob = await res.blob()
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement("a")
      a.href = url
      a.download = filename || `Planilla_Anexa_${phaseId}.pdf`
      document.body.appendChild(a)
      a.click()
      a.remove()
      window.URL.revokeObjectURL(url)
    },
  },
  security: {
    apiKeys: () => client.get<SecurityApiKey[]>("/v1/security/api-keys"),
    createApiKey: (data: { nombre: string; scopes?: string[] }) => client.post<SecurityApiKey>("/v1/security/api-keys", data),
    revokeApiKey: (id: string) => client.delete<void>(`/v1/security/api-keys/${id}`),
  },
  email: {
    config: () => client.get<EmailConfig>("/v1/email/config"),
    updateConfig: (data: Partial<EmailConfig>) => client.put<EmailConfig>("/v1/email/config", data),
    test: (data: { to: string; subject: string; body: string }) => client.post<any>("/v1/email/test", data),
  },
  events: {
    stream: (companyId?: string, token?: string) => {
      const cid = companyId || COMPANY_ID
      const tok = token || localStorage.getItem("access_token") || localStorage.getItem("token") || ""
      return new EventSource(`${API_BASE}/v1/events/stream?company_id=${cid}&token=${encodeURIComponent(tok)}`)
    },
  },
  bancard: {
    payments: (companyId: string) => client.get<BancardTransaction[]>("/v1/bancard/payments", { company_id: companyId }),
    getPayment: (paymentId: string) => client.get<BancardTransaction>(`/v1/bancard/payments/${paymentId}`),
    checkout: (amount: number, description: string, order_id: string) => client.post<BancardCheckoutResponse>("/v1/bancard/checkout", { amount, description, order_id }),
    verify: (processId: string) => client.get<{ status: string; process_id: string; authorization_code: string; card_last4: string; card_brand: string }>(`/v1/bancard/verify/${processId}`),
  },
  spi: {
    checkout: (data: { amount: number; order_id: string; description?: string; customer_email?: string; customer_name?: string }) => client.post<SpiQr>("/v1/spi/checkout", data),
    generateQr: (amount: number, order_id: string, description?: string) => client.post<SpiQr>("/v1/spi/checkout", { amount, order_id, description }),
    verify: (orderId: string) => client.post<SpiQr>(`/v1/spi/verify/${orderId}`),
    transactions: () => client.get<SpiQr[]>("/v1/spi/transactions"),
    getTransaction: (id: string) => client.get<SpiQr>(`/v1/spi/transactions/${id}`),
    config: () => client.get<{ configured: boolean }>("/v1/spi/config"),
    qr: (amount: number, order_id: string, description?: string) => client.get<SpiQr>(`/v1/spi/qr?amount=${amount}&order_id=${order_id}&description=${description ?? ""}`),
  },
  dinelco: {
    payments: (companyId: string) => client.get<DinelcoTransaction[]>("/v1/dinelco/payments", { company_id: companyId }),
    getPayment: (paymentId: string) => client.get<DinelcoTransaction>(`/v1/dinelco/payments/${paymentId}`),
    checkout: (amount: number, description: string, order_id: string, customer_email?: string, customer_name?: string) => client.post<DinelcoCheckoutResponse>("/v1/dinelco/checkout", { amount, description, order_id, customer_email: customer_email || "", customer_name: customer_name || "" }),
    verify: (paymentId: string) => client.get<{ payment_id: string; status: string; card_brand: string; card_last4: string; installments: number; authorization_code: string }>(`/v1/dinelco/verify/${paymentId}`),
  },
  portal: {
    customerSales: (customerId: string) => client.get<Sale[]>(`/api/public/portal/customers/${customerId}/sales`),
    customerBalance: (customerId: string) => client.get<{ saldo: number; limite_credito: number }>(`/api/public/portal/customers/${customerId}/balance`),
    customerInfo: (customerId: string) => client.get<PortalCustomer>(`/api/public/portal/customers/${customerId}`),
  },
  commercialAgreements: {
    list: (companyId: string, params?: { supplier_id?: string; estado?: string; vigentes?: boolean; limit?: number; offset?: number }) => client.get<CommercialAgreement[]>(`/v1/companies/${companyId}/commercial-agreements`, params as any),
    get: (id: string) => client.get<CommercialAgreement>(`/v1/commercial-agreements/${id}`),
    create: (data: any) => client.post<CommercialAgreement>("/v1/commercial-agreements", data),
    update: (id: string, data: any) => client.put<CommercialAgreement>(`/v1/commercial-agreements/${id}`, data),
    approve: (id: string, aprobado_por: string) => client.post<any>(`/v1/commercial-agreements/${id}/approve?aprobado_por=${aprobado_por}`),
    activate: (id: string) => client.post<any>(`/v1/commercial-agreements/${id}/activate`),
    renew: (id: string) => client.post<any>(`/v1/commercial-agreements/${id}/renew`),
    cancel: (id: string, motivo?: string) => client.post<any>(`/v1/commercial-agreements/${id}/cancel${motivo ? `?motivo=${motivo}` : ""}`),
    expiring: (companyId: string, dias?: number) => client.get<CommercialAgreement[]>(`/v1/companies/${companyId}/commercial-agreements/expiring${dias ? `?dias=${dias}` : ""}`),
    summary: (id: string) => client.get<any>(`/v1/commercial-agreements/${id}/summary`),
    items: {
      add: (agreementId: string, data: any) => client.post<any>(`/v1/commercial-agreements/${agreementId}/items`, data),
      remove: (itemId: string) => client.delete<any>(`/v1/commercial-agreements/items/${itemId}`),
    },
    rebates: {
      pending: (companyId: string) => client.get<any[]>(`/v1/companies/${companyId}/rebates/pending`),
      liquidate: (rebateId: string, aprobado_por: string) => client.post<any>(`/v1/rebates/${rebateId}/liquidate?aprobado_por=${aprobado_por}`),
    },
    negotiations: {
      list: (companyId: string, params?: { supplier_id?: string; estado?: string }) => client.get<any[]>(`/v1/companies/${companyId}/supplier-negotiations`, params as any),
      create: (data: any) => client.post<any>("/v1/supplier-negotiations", data),
      close: (id: string, estado: string, precio_final?: number) => client.post<any>(`/v1/supplier-negotiations/${id}/close?estado=${estado}${precio_final !== undefined ? `&precio_final=${precio_final}` : ""}`),
    },
    bySupplier: (companyId: string) => client.get<any>(`/v1/companies/${companyId}/agreements/by-supplier`),
  },
  kits: {
    list: () => client.get<any[]>("/v1/kits"),
    get: (id: string) => client.get<any>(`/v1/kits/${id}`),
    create: (data: any) => client.post<any>("/v1/kits", { ...data, company_id: COMPANY_ID }),
    update: (id: string, data: any) => client.put<any>(`/v1/kits/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/kits/${id}`),
    calculatePrice: (id: string) => client.get<any>(`/v1/kits/${id}/price`),
    getByBarcode: (barcode: string) => client.get<any>(`/v1/kits/by-barcode/${encodeURIComponent(barcode)}`),
  },
  // Salud del servidor, reportada por el vigia (solo superadmin)
  sistema: {
    salud: () => client.get<any>("/v1/sistema/salud"),
  },
  loyalty: {
    getConfig: (companyId: string) => client.get<LoyaltyConfig>(`/v1/loyalty/config/${companyId}`),
    updateConfig: (companyId: string, data: Partial<LoyaltyConfig>) => client.put<LoyaltyConfig>(`/v1/loyalty/config/${companyId}`, data),
    addPoints: (data: { company_id: string; customer_id: string; tipo: string; puntos: number; referencia_tipo?: string; referencia_id?: string; descripcion?: string }) => client.post<LoyaltyPoints>("/v1/loyalty/points", data),
    balance: (customerId: string, companyId: string) => client.get<{ customer_id: string; total_puntos: number; puntos_por_vencer: number }>(`/v1/loyalty/balance/${customerId}`, { company_id: companyId }),
    getBalancesMap: (companyId: string) => client.get<Record<string, number>>("/v1/loyalty/balances-map", { company_id: companyId }),
    history: (customerId: string, companyId: string, limit?: number) => client.get<LoyaltyPoints[]>(`/v1/loyalty/history/${customerId}`, { company_id: companyId, limit: limit || 50 }),
    rewards: (companyId: string, activo?: boolean) => client.get<LoyaltyReward[]>("/v1/loyalty/rewards", { company_id: companyId, ...(activo !== undefined ? { activo: String(activo) } : {}) }),
    createReward: (data: Partial<LoyaltyReward>) => client.post<LoyaltyReward>("/v1/loyalty/rewards", data),
    updateReward: (rewardId: string, data: Partial<LoyaltyReward>) => client.put<LoyaltyReward>(`/v1/loyalty/rewards/${rewardId}`, data),
    deleteReward: (rewardId: string) => client.delete<void>(`/v1/loyalty/rewards/${rewardId}`),
    getPremiosWarehouse: (companyId: string) => client.get<{ id: string; codigo: string; nombre: string; tipo: string; responsable: string; descripcion: string }>("/v1/loyalty/deposito-premios", { company_id: companyId }),
    addRewardStock: (rewardId: string, data: { cantidad: number; remision_proveedor?: string; costo_unitario?: number; notas?: string }) => client.post<LoyaltyReward>(`/v1/loyalty/rewards/${rewardId}/stock`, data),
    redeemReward: (rewardId: string, data: { customer_id: string; company_id: string; cantidad?: number; notas?: string }) => client.post<LoyaltyRedemption>(`/v1/loyalty/rewards/${rewardId}/canjear`, data),
    getRedemptions: (companyId: string, limit?: number) => client.get<LoyaltyRedemption[]>("/v1/loyalty/redemptions", { company_id: companyId, limit: limit || 50 }),
    solicitudesTarjetas: () => client.get<{ cola: any[] }>("/v1/loyalty/solicitudes-tarjetas"),
    marcarImpresa: (colaId: number) => client.post<any>(`/v1/loyalty/solicitudes-tarjetas/${colaId}/imprimir`),
    // Tarjetas Extra Club (Zebra ZC300)
    tarjetasSocios: (params: { q?: string; solo_con_numero?: boolean; limit?: number }) =>
      client.get<any[]>("/v1/loyalty/tarjetas/socios", {
        ...(params.q ? { q: params.q } : {}),
        solo_con_numero: String(!!params.solo_con_numero),
        limit: String(params.limit ?? 50),
      }),
    asignarNumeroSocio: (customerId: string) =>
      client.post<{ extra_club_numero: string; asignado_ahora: boolean }>(`/v1/loyalty/tarjetas/socios/${customerId}/numero`),
    convenios: (params?: { empresa?: string; search?: string }) =>
      client.get<{ empresas: string[]; items: any[] }>("/v1/loyalty/convenios", {
        ...(params?.empresa ? { empresa: params.empresa } : {}),
        ...(params?.search ? { search: params.search } : {}),
      }),
    convenioDetail: (customerId: string, opts?: { include_ai?: boolean; force_ai?: boolean }) =>
      client.get<any>(`/v1/loyalty/convenios/${customerId}/detail`, {
        include_ai: String(opts?.include_ai ?? true),
        force_ai: String(opts?.force_ai ?? false),
      }),
    estadoImpresoraTarjetas: () => client.get<any>("/v1/loyalty/tarjetas/impresora/estado"),
    audit: (dryRun: boolean = true) => client.post<any>(`/v1/loyalty/audit?dry_run=${dryRun}`),
  },
  imports: {
    preview: (data: unknown) => client.post<any>("/v1/imports/preview", data),
  },
  supermer: {
    dashboard: () => client.get<SupermerDashboard>("/v1/supermer/dashboard"),
    productionByArea: (params?: { desde?: string; hasta?: string }) => client.get<SupermerProductionByArea[]>("/v1/supermer/production-by-area", params as any),
    recipes: {
      list: (params?: { area?: string; activa?: boolean }) => client.get<SupermerRecipe[]>("/v1/supermer/recipes", params as any),
      get: (id: string) => client.get<SupermerRecipe>(`/v1/supermer/recipes/${id}`),
      create: (data: any) => client.post<SupermerRecipe>("/v1/supermer/recipes", data),
      update: (id: string, data: any) => client.put<SupermerRecipe>(`/v1/supermer/recipes/${id}`, data),
      delete: (id: string) => client.delete<void>(`/v1/supermer/recipes/${id}`),
    },
    orders: {
      list: (params?: { area?: string; estado?: string; desde?: string; hasta?: string }) => client.get<SupermerOrder[]>("/v1/supermer/orders", params as any),
      get: (id: string) => client.get<SupermerOrder>(`/v1/supermer/orders/${id}`),
      create: (data: any) => client.post<SupermerOrder>("/v1/supermer/orders", data),
      update: (id: string, data: any) => client.put<SupermerOrder>(`/v1/supermer/orders/${id}`, data),
      complete: (id: string, data: { producto_obtenido: number; costo_unitario?: number; fecha_vencimiento?: string; lote_codigo?: string }) => client.post<SupermerOrder>(`/v1/supermer/orders/${id}/complete`, data),
      produceDirect: (data: { receta_id: string; cantidad_producir: number; deposito_origen_id?: string; deposito_destino_id?: string; fecha_vencimiento?: string; lote_codigo?: string; notas?: string }) => client.post<SupermerOrder>("/v1/supermer/orders/produce-direct", data),
    },
    batches: {
      list: (params?: { producto_id?: string; vencimiento_antes?: string }) => client.get<SupermerBatch[]>("/v1/supermer/batches", params as any),
    },
    waste: {
      list: (params?: { area?: string; tipo_merma?: string; estado?: string; desde?: string; hasta?: string; limit?: number }) => client.get<SupermerWaste[]>("/v1/supermer/waste", params as any),
      byArea: (params?: { desde?: string; hasta?: string; estado?: string }) => client.get<SupermerWasteByArea[]>("/v1/supermer/waste/by-area", params as any),
      create: (data: any) => client.post<SupermerWaste>("/v1/supermer/waste", data),
      update: (id: string, data: any) => client.put<SupermerWaste>(`/v1/supermer/waste/${id}`, data),
      approve: (id: string) => client.post<SupermerWaste>(`/v1/supermer/waste/${id}/approve`),
      reject: (id: string, motivo_rechazo: string) => client.post<SupermerWaste>(`/v1/supermer/waste/${id}/reject`, { motivo_rechazo }),
    },
    perishableConfigs: {
      list: (params?: { categoria?: string }) => client.get<SupermerPerishableConfig[]>("/v1/supermer/perishable-configs", params as any),
      upsert: (data: any) => client.put<SupermerPerishableConfig>("/v1/supermer/perishable-configs", data),
    },
    requisitions: {
      list: (params?: { estado?: string; area_destino?: string; branch_id?: string; limit?: number; offset?: number }) => client.get<any[]>("/v1/supermer/requisitions", params as any),
      get: (id: string) => client.get<any>(`/v1/supermer/requisitions/${id}`),
      create: (data: any) => client.post<any>("/v1/supermer/requisitions", data),
      approve: (id: string, approver_name?: string) => client.put<{ success: boolean; requisition: any; ticket_text: string }>(`/v1/supermer/requisitions/${id}/approve`, { approver_name }),
      getTicket: (id: string) => client.get<{ numero_requisicion: string; ticket_text: string }>(`/v1/supermer/requisitions/${id}/ticket`),
      linkSale: (id: string, data: { sale_id: string; numero_factura: string }) => client.put<any>(`/v1/supermer/requisitions/${id}/link-sale`, data),
    },
    markdowns: {
      list: () => client.get<SupermerMarkdown[]>("/v1/supermer/markdowns"),
      create: (data: any) => client.post<SupermerMarkdown>("/v1/supermer/markdowns", data),
      deactivate: (id: string) => client.post<{ detail: string }>(`/v1/supermer/markdowns/${id}/deactivate`),
      autoApply: () => client.post<{ detail: string }>("/v1/supermer/auto-markdowns"),
    },
    forecasts: {
      list: (params?: { producto_id?: string; desde?: string; hasta?: string }) => client.get<SupermerForecast[]>("/v1/supermer/forecasts", params as any),
      generate: (lookbackDays?: number) => client.post<{ detail: string }>("/v1/supermer/forecasts/generate", { lookback_days: lookbackDays || 90 }),
    },
    suggestions: {
      list: (params?: { estado?: string }) => client.get<SupermerSuggestion[]>("/v1/supermer/suggestions", params as any),
      generate: () => client.post<{ detail: string }>("/v1/supermer/suggestions/generate"),
      update: (id: string, data: any) => client.put<SupermerSuggestion>(`/v1/supermer/suggestions/${id}`, data),
    },
    butchery: {
      templates: {
        list: (params?: { activa?: boolean }) => client.get<ButcheryTemplate[]>("/v1/supermer/butchery/templates", params as any),
        get: (id: string) => client.get<ButcheryTemplate>(`/v1/supermer/butchery/templates/${id}`),
        create: (data: any) => client.post<ButcheryTemplate>("/v1/supermer/butchery/templates", data),
        update: (id: string, data: any) => client.put<ButcheryTemplate>(`/v1/supermer/butchery/templates/${id}`, data),
        delete: (id: string) => client.delete<void>(`/v1/supermer/butchery/templates/${id}`),
      },
      desposte: (data: DesposteInput) => client.post<DesposteResponse>("/v1/supermer/butchery/desposte", data),
      orders: (params?: { limit?: number; offset?: number }) => client.get<SupermerOrder[]>("/v1/supermer/butchery/orders", params as any),
      yieldReport: (params?: { desde?: string; hasta?: string }) => client.get<any[]>("/v1/supermer/butchery/yield-report", params as any),
      tvCuts: (company_id?: string) => client.get<TvCutsResponse>("/v1/supermer/butchery/tv-cuts", { company_id } as any),
      updateTvVisibility: (data: { visible_product_ids: string[]; order_ids?: string[] }) => client.put<TvCutsResponse>("/v1/supermer/butchery/tv-cuts/visibility", data),
    },
    bakery: {
      plans: (params?: { dia_semana?: number }) => client.get<BakeryPlan[]>("/v1/supermer/bakery/plans", params as any),
      getPlan: (id: string) => client.get<BakeryPlan>(`/v1/supermer/bakery/plans/${id}`),
      createPlan: (data: any) => client.post<BakeryPlan>("/v1/supermer/bakery/plans", data),
      deletePlan: (id: string) => client.delete(`/v1/supermer/bakery/plans/${id}`),
      scaleRecipe: (data: ScaleRecipeInput) => client.post<ScaleRecipeResult>("/v1/supermer/bakery/scale-recipe", data),
      executePlan: (data: any) => client.post<ExecutePlanResult>("/v1/supermer/bakery/execute-plan", data),
      quickBatch: (data: BakeryQuickBatchInput) => client.post<BakeryQuickBatchResponse>("/v1/supermer/bakery/quick-batch", data),
    },
    produce: {
      receiveBatches: {
        list: (params?: { producto_id?: string; proveedor_id?: string; limit?: number; offset?: number }) => client.get<ProduceReceiveBatch[]>("/v1/supermer/produce/receive", params as any),
        get: (id: string) => client.get<ProduceReceiveBatch>(`/v1/supermer/produce/receive/${id}`),
        create: (data: any) => client.post<ProduceReceiveBatch>("/v1/supermer/produce/receive", data),
      },
      freshness: {
        list: (params?: { producto_id?: string; limit?: number; offset?: number }) => client.get<ProduceFreshnessAudit[]>("/v1/supermer/produce/freshness", params as any),
        create: (data: any) => client.post<ProduceFreshnessAudit>("/v1/supermer/produce/freshness", data),
      },
      scorecards: {
        list: (params?: { proveedor_id?: string; limit?: number; offset?: number }) => client.get<ProduceSupplierScorecard[]>("/v1/supermer/produce/scorecards", params as any),
        generate: () => client.post<{ detail: string }>("/v1/supermer/produce/scorecards/generate"),
      },
      markdownByBatch: (data?: AutoApplyMarkdownByBatchInput) => client.post<AutoApplyMarkdownResult>("/v1/supermer/produce/markdown-by-batch", data || {}),
      enhancedForecast: (data?: ForecastEnhanceInput) => client.post<ProduceReceiveBatch[]>("/v1/supermer/produce/enhanced-forecast", data || {}),
      dashboard: () => client.get<ProduceDashboard>("/v1/supermer/produce/dashboard"),
    },
  },
  promotions: {
    list: (params?: { activo?: boolean; tipo?: string; estado?: string; origen_fuente?: string; limit?: number; offset?: number }) => client.get<Promotion[]>("/v1/promotions", params as any),
    get: (id: string) => client.get<Promotion>(`/v1/promotions/${id}`),
    create: (data: any) => client.post<Promotion>("/v1/promotions", data),
    update: (id: string, data: any) => client.put<Promotion>(`/v1/promotions/${id}`, data),
    delete: (id: string) => client.delete(`/v1/promotions/${id}`),
    toggle: (id: string) => client.post<Promotion>(`/v1/promotions/${id}/toggle`),
    reactivate: (id: string, data: any) => client.post<Promotion>(`/v1/promotions/${id}/reactivate`, data),
    approveLoss: (id: string, data?: any) => client.post<Promotion>(`/v1/promotions/${id}/approve-loss`, data || {}),
    sellOutClaim: (id: string) => client.get<any>(`/v1/promotions/${id}/sell-out-claim`),
    recordVendorCreditNote: (id: string, data: any) => client.post<Promotion>(`/v1/promotions/${id}/vendor-credit-note`, data),
    syncNemuha: () => client.post<any>("/v1/promotions/sync-nemuha"),
    expiringAlerts: () => client.get<any[]>("/v1/promotions/expiring-alerts"),
    resolveProduct: (productId: string, precio: number, cantidad?: number) => client.get<any>(`/v1/promotions/resolve-product/${productId}`, { precio, cantidad: cantidad || 1 }),
    authorizeFlashGrace: (data: any) => client.post<any>("/v1/promotions/authorize-flash-grace", data),
    calculate: (data: any) => client.post<any>("/v1/promotions/calculate", data),
    usage: (id: string, params?: { limit?: number; offset?: number }) => client.get<PromotionUsage[]>(`/v1/promotions/${id}/usage`, params as any),
    analytics360: (id: string) => client.get<any>(`/v1/promotions/${id}/analytics-360`),
    horaLocaAnalytics: (id: string, baselineDays = 28) => client.get<HoraLocaAnalyticsResponse>(`/v1/promotions/${id}/hora-loca-analytics`, { baseline_days: baselineDays }),
    downloadReportPdf: (id: string, nombre?: string) => {
      const cleanName = (nombre || "promocion").toLowerCase().replace(/[^a-z0-9]/gi, "_");
      return downloadAuthenticated(`/v1/promotions/${id}/report-pdf`, {}, `informe_promocion_${cleanName}.pdf`);
    },
    getReportPdfBlob: async (id: string) => {
      const token = localStorage.getItem("token") || "";
      const res = await fetch(`/api/v1/promotions/${id}/report-pdf`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      if (!res.ok) throw new Error("Error al obtener PDF");
      return await res.blob();
    },
    downloadProductsReportPdf: (id: string, nombre?: string) => {
      const cleanName = (nombre || "promocion").toLowerCase().replace(/[^a-z0-9]/gi, "_");
      return downloadAuthenticated(`/v1/promotions/${id}/products-report-pdf`, {}, `lista_productos_${cleanName}.pdf`);
    },
    getProductsReportPdfBlob: async (id: string) => {
      const token = localStorage.getItem("token") || "";
      const res = await fetch(`/api/v1/promotions/${id}/products-report-pdf`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      if (!res.ok) throw new Error("Error al obtener PDF de productos");
      return await res.blob();
    },
    whatsappAudience: (id: string) =>
      client.get<{
        promo_id: string;
        promo_nombre: string;
        is_corto_vencimiento: boolean;
        expires_at_asuncion: string;
        expiration_time_ms: number;
        summary_es: string;
        summary_pt: string;
        segments: Array<{
          key: string;
          label: string;
          description: string;
          total: number;
          py_count: number;
          br_count: number;
          estimated_cost_usd: number;
        }>;
      }>(`/v1/promotions/${id}/whatsapp-audience`),
    whatsappBroadcast: (id: string, data: { segment: string; max_recipients: number }) =>
      client.post<{ sent: number; failed: number; expires_at_asuncion: string; first_error?: string }>(
        `/v1/promotions/${id}/whatsapp-broadcast`,
        data
      ),
  },
  nemuhaConnector: {
    sync: (data: { company_id: string; since?: string; modules?: string[] }) =>
      client.post<any>("/v1/nemuha-connector/sync", data),
    syncFinance: (data: { company_id: string; since?: string }) =>
      client.post<any>("/v1/nemuha-connector/sync/finance", data),
    runs: (company_id: string, limit?: number) =>
      client.get<any[]>("/v1/nemuha-connector/runs", { company_id, limit: limit || 20 }),
  },
  expenses: {
    categories: {
      list: () => client.get<ExpenseCategory[]>("/v1/expenses/categories"),
      create: (data: any) => client.post<ExpenseCategory>("/v1/expenses/categories", data),
    },
    costCenters: {
      list: () => client.get<CostCenter[]>("/v1/expenses/cost-centers"),
      create: (data: any) => client.post<CostCenter>("/v1/expenses/cost-centers", data),
    },
    staffCandidates: (search?: string) => client.get<{ id: string; nombre: string; email?: string; rol?: string; ci?: string; cargo?: string; depto?: string; salario?: number }[]>("/v1/expenses/staff-candidates", { search }),
    sueldokAdvances: (search?: string) => client.get<{ id: string; employeeId: string; nombre: string; ci: string; cargo: string; depto: string; monto: number; motivo: string; fecha: string; estado: string; ya_desembolsado: boolean; expense_id?: string; expense_estado?: string }[]>("/v1/expenses/sueldok-advances", { search }),
    list: (params?: { branch_id?: string; fund_id?: string; rendicion_id?: string; sin_rendicion?: boolean; category_id?: string; estado?: string; desde?: string; hasta?: string; search?: string; monto?: number; monto_min?: number; monto_max?: number; limit?: number; offset?: number }) => client.get<Expense[]>("/v1/expenses", params as any),
    rendiciones: {
      list: (params?: { fund_id?: string; estado?: string }) => client.get<PettyCashRendicion[]>("/v1/petty-cash-funds/rendiciones", params as any),
      get: (id: string) => client.get<{ rendicion: PettyCashRendicion; expenses: Expense[]; fund: PettyCashFund }>(`/v1/petty-cash-funds/rendiciones/${id}`),
      create: (data: { fund_id: string; expense_ids: string[]; efectivo_remanente_contado: number; observaciones?: string }) => client.post<{ success: boolean; rendicion_id: string; numero_rendicion: string; total_presentado: number; diferencia_arqueo: number }>("/v1/petty-cash-funds/rendiciones", data),
      audit: (id: string, data: { items: { expense_id: string; estado: string; motivo?: string }[]; observaciones?: string }) => client.post<{ success: boolean; rendicion_id: string; total_aprobado: number; total_rechazado: number; estado: string }>(`/v1/petty-cash-funds/rendiciones/${id}/audit`, data),
      replenish: (id: string, data: { medio_reposicion: string; caja_boveda_id?: string; bank_account_id?: string; comprobante_pago_ref?: string; observaciones?: string }) => client.post<{ success: boolean; rendicion_id: string; monto_repuesto: number; medio_reposicion: string; estado: string }>(`/v1/petty-cash-funds/rendiciones/${id}/replenish`, data),
      unlinkExpense: (rendicionId: string, expenseId: string) => client.post<{ success: boolean; rendicion_id: string; expense_id: string; message: string }>(`/v1/petty-cash-funds/rendiciones/${rendicionId}/expenses/${expenseId}/unlink`),
      downloadPdf: (id: string, nro?: string) => downloadAuthenticated(`/v1/petty-cash-funds/rendiciones/${id}/export.pdf`, {}, `expediente_${nro || id.slice(0, 8)}.pdf`),
    },
    get: (id: string) => client.get<Expense>(`/v1/expenses/${id}`),
    create: (data: any) => client.post<Expense>("/v1/expenses", data),
    update: (id: string, data: any) => client.put<Expense>(`/v1/expenses/${id}`, data),
    delete: (id: string) => client.delete(`/v1/expenses/${id}`),
    approve: (id: string) => client.post<Expense>(`/v1/expenses/${id}/approve`),
    reject: (id: string, motivo: string) => client.post<Expense>(`/v1/expenses/${id}/reject`, { motivo }),
    void: (id: string, motivo: string) => client.post<Expense>(`/v1/expenses/${id}/void`, { motivo }),
    revertPayment: (id: string, data?: { fund_id?: string; nuevo_estado?: string; motivo?: string }) => client.post<Expense>(`/v1/expenses/${id}/revert-payment`, data || {}),
    batchRevertPayments: (data: { expense_ids: string[]; fund_id?: string; nuevo_estado?: string; motivo?: string }) => client.post<{ success: boolean; reverted_count: number; reverted_ids: string[]; errors: any[] }>("/v1/expenses/batch-revert-payments", data),
    batchAssignInvoice: (data: { expense_ids: string[]; supplier_invoice_id: string; notas?: string }) =>
      client.post<{ success: boolean; assigned_count: number; assigned_ids: string[]; total_aplicado: number; invoice_saldo_remanente: number; invoice_estado: string }>(
        "/v1/expenses/batch-assign-invoice",
        data
      ),
    batchDisburse: (data: { expense_ids: string[]; medio_pago: string; bank_account_id?: string; petty_cash_fund_id?: string; numero_comprobante?: string; fecha_pago?: string; notas?: string }) =>
      client.post<{ success: boolean; paid_count: number; total_disbursed: number; medio_pago: string; paid_ids: string[] }>(
        "/v1/expenses/batch-disburse",
        data
      ),
    batchReassign: (data: {
      expense_ids: string[]
      apply_cost_center?: boolean
      cost_center_id?: string | null
      apply_category?: boolean
      category_id?: string | null
      apply_fund?: boolean
      fund_id?: string | null
      apply_naturaleza?: boolean
      naturaleza_economica?: string
    }) =>
      client.post<{ success: boolean; updated_count: number; updated_ids: string[]; errors: { id: string; error: string }[] }>(
        "/v1/expenses/batch-reassign",
        data
      ),
    disburse: (id: string, data: { fecha_pago?: string; disbursements: any[]; notas?: string }) => client.post<Expense>(`/v1/expenses/${id}/disburse`, data),
    getDisbursements: (id: string) => client.get<any[]>(`/v1/expenses/${id}/disbursements`),
    downloadPdf: (id: string) => downloadAuthenticated(`/v1/expenses/${id}/pdf`, {}, `recibo_gasto_${id.slice(0, 8)}.pdf`),
    downloadReportPdf: (params?: { desde?: string; hasta?: string; estado?: string; fund_id?: string; category_id?: string; branch_id?: string }) =>
      downloadAuthenticated("/v1/expenses/export/report.pdf", params, `reporte_gastos_${getTodayAsuncion()}.pdf`),
    uploadComprobante: (file: File) => {
      const fd = new FormData()
      fd.append("file", file)
      return requestMultipart<{ url: string; filename: string }>("/v1/expenses/upload-comprobante", fd)
    },
    summary: () => client.get<ExpenseSummary>("/v1/expenses/summary"),
    dashboard: (params?: { fecha_desde?: string; fecha_hasta?: string }) => client.get<ExpenseDashboard>("/v1/expenses/dashboard", params as any),
    approvalConfig: {
      get: () => client.get<{ umbral_aprobacion: number; tolerancia_arqueo: number }>("/v1/expenses/config/approval"),
      update: (data: { umbral_aprobacion: number; tolerancia_arqueo: number }) => client.patch<{ umbral_aprobacion: number; tolerancia_arqueo: number }>("/v1/expenses/config/approval", data),
    },
    funds: {
      list: (params?: { activo?: boolean }) => client.get<PettyCashFund[]>("/v1/petty-cash-funds", params as any),
      create: (data: { branch_id?: string; nombre: string; custodio_id?: string; monto_autorizado: number; cost_center_id?: string; monto_maximo_por_gasto?: number; dotacion_inicial?: boolean; medio_dotacion?: string; caja_boveda_id?: string; bank_account_id?: string }) => client.post<PettyCashFund>("/v1/petty-cash-funds", data),
      update: (id: string, data: { nombre?: string; custodio_id?: string; cost_center_id?: string; monto_autorizado?: number; monto_maximo_por_gasto?: number; activo?: boolean }) => client.patch<PettyCashFund>(`/v1/petty-cash-funds/${id}`, data),
      delete: (id: string) => client.delete<void>(`/v1/petty-cash-funds/${id}`),
      movements: (id: string, limit?: number) => client.get<PettyCashFundMovement[]>(`/v1/petty-cash-funds/${id}/movements`, limit ? { limit } : undefined),
      replenish: (id: string, data: { monto: number; bank_account_id?: string; referencia?: string; observaciones?: string }) => client.post<PettyCashFund>(`/v1/petty-cash-funds/${id}/replenish`, data),
      counts: {
        pendingAll: () => client.get<PettyCashFundCount[]>("/v1/petty-cash-funds/counts/pending"),
        create: (fundId: string, data: { monto_contado: number; observaciones?: string }) => client.post<PettyCashFundCount>(`/v1/petty-cash-funds/${fundId}/counts`, data),
        list: (fundId: string, limit?: number) => client.get<PettyCashFundCount[]>(`/v1/petty-cash-funds/${fundId}/counts`, limit ? { limit } : undefined),
        confirm: (countId: string, data: { ajustar: boolean; observaciones?: string }) => client.post<PettyCashFundCount>(`/v1/petty-cash-funds/counts/${countId}/confirm`, data),
      },
    },
    reports: {
      bySector: (params: { fecha_desde: string; fecha_hasta: string }) =>
        client.get<any>("/v1/expenses/reports/by-sector", params as any),
      downloadBySectorPdf: (params: { fecha_desde: string; fecha_hasta: string }) =>
        downloadAuthenticated("/v1/expenses/reports/by-sector.pdf", params, `gastos_por_sector_${params.fecha_desde}_${params.fecha_hasta}.pdf`),
      fiscalPurchases: (params: { fecha_desde: string; fecha_hasta: string; fund_id?: string }) =>
        client.get<any>("/v1/expenses/reports/fiscal-purchases", params as any),
      downloadFiscalPurchasesPdf: (params: { fecha_desde: string; fecha_hasta: string; fund_id?: string }) =>
        downloadAuthenticated("/v1/expenses/reports/fiscal-purchases.pdf", params, `libro_compras_fiscal_${params.fecha_desde}_${params.fecha_hasta}.pdf`),
      downloadPhysicalAuditSheetPdf: (params: { fecha_desde: string; fecha_hasta: string }) =>
        downloadAuthenticated("/v1/expenses/reports/physical-audit-sheet.pdf", params, `hoja_punteo_fisico_${params.fecha_desde}_${params.fecha_hasta}.pdf`),
      downloadPhysicalAuditSheetXlsx: (params: { fecha_desde: string; fecha_hasta: string }) =>
        downloadAuthenticated("/v1/expenses/reports/physical-audit-sheet.xlsx", params, `hoja_punteo_fisico_${params.fecha_desde}_${params.fecha_hasta}.xlsx`),
      fundsStatus: () =>
        client.get<any[]>("/v1/petty-cash-funds/reports/funds-status"),
      downloadFundsStatusPdf: () =>
        downloadAuthenticated("/v1/petty-cash-funds/reports/funds-status.pdf", {}, `estado_fondos_fijos.pdf`),
      downloadRendicionPdf: (fundId: string) =>
        downloadAuthenticated(`/v1/petty-cash-funds/${fundId}/export/rendicion.pdf`, {}, `acta_rendicion_fondo_${fundId.slice(0, 8)}.pdf`),
    },
  },
  financial: {
    closing: {
      getSummary: (month: number = 11, year: number = 2026, companyId: string = "80150377-9") =>
        client.get<any>(`/v1/financial/closing/summary?month=${month}&year=${year}&company_id=${companyId}`),
      getExcelComparison: (companyId: string = COMPANY_ID) =>
        client.get<any>(`/v1/financial/closing/excel-comparison?company_id=${companyId}`),
      getMagnitudeDetails: (magnitude: string, month: number = 11, year: number = 2026, companyId: string = "80150377-9") =>
        client.get<{ magnitude: string; month: number; year: number; count: number; items: any[] }>(
          `/v1/financial/closing/details/${magnitude}?month=${month}&year=${year}&company_id=${companyId}`
        ),
      getClassificationCatalogs: (companyId: string = "80150377-9") =>
        client.get<{
          naturalezas: Array<{ id: string; label: string }>
          cost_centers: Array<{ id: string; nombre: string; tipo: string }>
          expense_categories: Array<{ id: string; nombre: string }>
          production_areas: Array<{ id: string; nombre: string }>
        }>(`/v1/financial/closing/classification-catalogs?company_id=${companyId}`),
      reclassifyExpense: (expenseId: string, payload: any) =>
        client.post<{ status: string; message: string; expense_id: string; is_split: boolean }>(
          `/v1/financial/closing/expenses/${expenseId}/reclassify`,
          payload
        ),
      downloadExcel: (month: number = 11, year: number = 2026, companyId: string = "80150377-9") =>
        downloadAuthenticated(`/v1/financial/closing/export/excel`, { month, year, company_id: companyId }, `Cierre_Resultados_Mes_${month}_${year}.xlsx`),
      downloadPdf: (month: number = 11, year: number = 2026, companyId: string = "80150377-9") =>
        downloadAuthenticated(`/v1/financial/closing/export/pdf`, { month, year, company_id: companyId }, `Informe_Ejecutivo_Mes_${month}_${year}.pdf`),
    },
    invoices: {
      list: (params?: { estado?: string; supplier_id?: string; vencidas?: boolean; desde?: string; hasta?: string; fecha_corte?: string; limit?: number; offset?: number; order_by?: string }) => client.get<SupplierInvoice[]>("/v1/financial/invoices", { company_id: COMPANY_ID, ...params } as any),
      get: (id: string) => client.get<SupplierInvoiceWithPayments>(`/v1/financial/invoices/${id}`),
      updateClassification: (id: string, payload: {
        tipo_comprobante?: string
        cascade_to_products?: boolean
        items?: Array<{ product_id: string; tipo_producto: string }>
      }) => client.patch<SupplierInvoiceWithPayments>(`/v1/financial/invoices/${id}/classification`, payload),
      reclassifyPasivo: (id: string, payload: { clasificacion_pasivo: string; notas?: string }) =>
        client.patch<SupplierInvoiceWithPayments>(`/v1/financial/invoices/${id}/reclassify`, payload),
      updateItemClassification: (invoiceId: string, productId: string, tipo_producto: string) =>
        client.patch<{ success: boolean; product_id: string; nombre: string; tipo_producto: string }>(
          `/v1/financial/invoices/${invoiceId}/items/${productId}/classification`,
          { tipo_producto }
        ),
      create: (data: any) => client.post<SupplierInvoice>("/v1/financial/invoices", { company_id: COMPANY_ID, ...data }),
      approve: (id: string) => client.post<{ detail: string }>(`/v1/financial/invoices/${id}/approve`),
      pay: (id: string, data: any) => client.post<{ pending_approval: boolean; request_id?: string; id?: string; monto: number; estado?: string }>(`/v1/financial/invoices/${id}/pay`, data),
      revertPayment: (id: string, motivo?: string) => {
        const query = new URLSearchParams({ company_id: COMPANY_ID, ...(motivo ? { motivo } : {}) }).toString()
        return client.post<SupplierInvoice>(`/v1/financial/invoices/${id}/revert-payment?${query}`)
      },
      batchRevertPayments: (data: { invoice_ids: string[]; motivo?: string }) =>
        client.post<{ success: boolean; reverted_count: number; reverted_ids: string[]; errors: any[] }>(
          `/v1/financial/invoices/batch-revert-payments?company_id=${COMPANY_ID}`,
          data
        ),
      void: (id: string, motivo?: string) => {
        const query = new URLSearchParams({ company_id: COMPANY_ID, ...(motivo ? { motivo } : {}) }).toString()
        return client.delete<{ success: boolean; message: string; invoice_id: string }>(`/v1/financial/invoices/${id}?${query}`)
      },
      batchVoid: (data: { invoice_ids: string[]; motivo?: string }) =>
        client.post<{ success: boolean; voided_count: number; voided_ids: string[]; errors: any[] }>(
          `/v1/financial/invoices/batch-void?company_id=${COMPANY_ID}`,
          data
        ),
      listPaid: (params?: { supplier_id?: string; search?: string; desde?: string; hasta?: string; limit?: number; offset?: number }) =>
        client.get<{
          items: Array<SupplierInvoice & { supplier_nombre?: string; supplier_ruc?: string; ultimo_pago_fecha?: string; ultimo_pago_metodo?: string; pagos_count?: number }>
          total: number
          total_monto_pyg: number
          total_monto_brl: number
          limit: number
          offset: number
        }>("/v1/financial/invoices/paid", { company_id: COMPANY_ID, ...params } as any),
      byReceipt: (receiptId: string) => client.get<{ found: boolean; id?: string; numero_factura?: string; total?: number; estado?: string }>(`/v1/financial/invoices/by-receipt/${receiptId}`),
      downloadStatementPdf: (supplierId: string) => downloadAuthenticated(`/v1/financial/suppliers/${supplierId}/statement.pdf`, { company_id: COMPANY_ID }, `estado_cuenta_proveedor_${supplierId.slice(0, 8)}.pdf`),
    },
    paymentOrders: {
      list: (params?: { supplier_id?: string; subtipo?: string; estado?: string; forma_pago?: string; fecha_desde?: string; fecha_hasta?: string; limit?: number; offset?: number }) =>
        client.get<{ items: SupplierPaymentOrder[]; total: number }>("/v1/financial/payment-orders", { company_id: COMPANY_ID, ...params } as any),
      get: (orderId: string) =>
        client.get<SupplierPaymentOrder>(`/v1/financial/payment-orders/${orderId}`, { company_id: COMPANY_ID } as any),
      create: (data: { supplier_id?: string | null; subtipo?: string; beneficiario_nombre?: string; beneficiario_documento?: string; periodo_nomina?: string; sueldok_sync_id?: string; monto_neto?: number; fecha_emision?: string; observaciones?: string; recibo_proveedor?: string; estado?: string; allocations?: any[]; disbursements?: any[]; legal_invoices?: any[]; diferencia_redondeo?: number }) =>
        client.post<SupplierPaymentOrder>(`/v1/financial/payment-orders?company_id=${COMPANY_ID}`, data),
      disburse: (orderId: string, data: { fecha_pago?: string; recibo_proveedor?: string; observaciones?: string; disbursements: any[]; legal_invoices?: any[]; diferencia_redondeo?: number; allocations?: any[] }) =>
        client.post<SupplierPaymentOrder>(`/v1/financial/payment-orders/${orderId}/disburse?company_id=${COMPANY_ID}`, data),
      update: (orderId: string, data: { recibo_proveedor?: string; observaciones?: string; fecha_emision?: string; fecha_pago?: string }) =>
        client.patch<SupplierPaymentOrder>(`/v1/financial/payment-orders/${orderId}?company_id=${COMPANY_ID}`, data),
      delete: (orderId: string) =>
        client.delete<{ success: boolean; message: string }>(`/v1/financial/payment-orders/${orderId}?company_id=${COMPANY_ID}`),
      downloadPdf: (orderId: string, numOrden: string) =>
        downloadAuthenticated(`/v1/financial/payment-orders/${orderId}/pdf`, { company_id: COMPANY_ID }, `recibo_orden_pago_${numOrden}.pdf`),
      exportReportPdf: (params?: { supplier_id?: string; estado?: string; forma_pago?: string; fecha_desde?: string; fecha_hasta?: string }) =>
        downloadAuthenticated("/v1/financial/payment-orders/export/report.pdf", { company_id: COMPANY_ID, ...params }, `reporte_pagos_proveedores_${getTodayAsuncion()}.pdf`),
      getChequesDisponibles: () =>
        client.get<any[]>("/v1/financial/payment-orders/cheques-disponibles", { company_id: COMPANY_ID } as any),
      createMultiSupplierBatch: (data: any) =>
        client.post<any>(`/v1/financial/payment-orders/batch-multi-supplier?company_id=${COMPANY_ID}`, data),
      downloadBatchReportPdf: (params: { order_ids?: string[]; cheque_id?: string }, filename?: string) => {
        const queryParams: Record<string, any> = { company_id: COMPANY_ID }
        if (params.order_ids && params.order_ids.length > 0) {
          queryParams.order_ids = params.order_ids.join(",")
        }
        if (params.cheque_id) {
          queryParams.cheque_id = params.cheque_id
        }
        const defaultFilename = filename || `reporte_lote_pago_${getTodayAsuncion()}.pdf`
        return downloadAuthenticated("/v1/financial/payment-orders/batch/report.pdf", queryParams, defaultFilename)
      },
      downloadProformaPdf: (data: any, filename?: string) =>
        downloadAuthenticatedPost(`/v1/financial/payment-orders/proforma/pdf?company_id=${COMPANY_ID}`, data, filename || `proforma_pago_${getTodayAsuncion()}.pdf`),
    },
    receptions: {
      unbilled: (params?: { supplier_id?: string }) =>
        client.get<any[]>("/v1/financial/receptions/unbilled", { company_id: COMPANY_ID, ...params } as any),
      settleAndPay: (data: any) =>
        client.post<any>(`/v1/financial/receptions/settle-and-pay?company_id=${COMPANY_ID}`, data),
    },
    aging: (params?: { fecha_corte?: string }) => client.get<any[]>("/v1/financial/aging", { company_id: COMPANY_ID, ...params } as any),
    apDashboard: (params?: { fecha_corte?: string }) => client.get<APDashboard>("/v1/financial/dashboard", { company_id: COMPANY_ID, ...params } as any),
    paymentQueue: () => client.get<any>("/v1/financial/ap/payment-queue", { company_id: COMPANY_ID } as any),
    apApprovals: {
      list: (estado: string = "pendiente") => client.get<any[]>("/v1/financial/ap/approvals", { company_id: COMPANY_ID, estado } as any),
      approve: (id: string) => client.post<{ success: boolean; completo: boolean }>(`/v1/financial/ap/approvals/${id}/approve`),
      reject: (id: string, motivo?: string) => client.post<{ success: boolean }>(`/v1/financial/ap/approvals/${id}/reject`, { motivo }),
    },
    creditNotes: Object.assign(
      (params?: { supplier_id?: string; solo_pendientes?: boolean; limit?: number }) => client.get<any[]>("/v1/financial/supplier-credit-notes", { company_id: COMPANY_ID, ...params } as any),
      {
        list: (params?: { supplier_id?: string; solo_pendientes?: boolean; limit?: number }) => client.get<any[]>("/v1/financial/supplier-credit-notes", { company_id: COMPANY_ID, ...params } as any),
        create: (data: {
          supplier_id: string;
          numero: string;
          numero_factura_origen?: string;
          timbrado?: string;
          fecha: string;
          fecha_recepcion?: string;
          motivo: string;
          motivo_categoria?: string;
          impacto_contable?: string;
          archivo_adjunto_path?: string;
          monto: number;
          moneda?: string;
          observaciones?: string;
        }) => client.post<any>(`/v1/financial/supplier-credit-notes?company_id=${COMPANY_ID}`, data),
        uploadAttachment: (file: File) => {
          const fd = new FormData();
          fd.append("file", file);
          return requestMultipart<{ url: string; filename: string }>("/v1/financial/supplier-credit-notes/upload-attachment", fd);
        },
        apply: (creditNoteId: string, data: { invoice_id: string; monto: number; observaciones?: string }) =>
          client.post<any>(`/v1/financial/supplier-credit-notes/${creditNoteId}/apply?company_id=${COMPANY_ID}`, data),
        archiveBatch: (creditNoteIds: string[], motivo?: string) =>
          client.post<{ success: boolean; archivadas: number; monto_total: number; mensaje: string }>(
            `/v1/financial/supplier-credit-notes/archive-batch?company_id=${COMPANY_ID}`,
            { credit_note_ids: creditNoteIds, motivo }
          ),
        applications: (creditNoteId?: string) =>
          client.get<any[]>(creditNoteId ? `/v1/financial/supplier-credit-notes/${creditNoteId}/applications` : "/v1/financial/credit-note-applications", { company_id: COMPANY_ID } as any),
      }
    ),
    supplierReturns: (params?: { supplier_id?: string }) => client.get<{ id: string; supplier_id: string; supplier_nombre: string; numero_factura_origen: string; numero_nota_credito: string; fecha: string; monto: number; moneda: string; observaciones: string }[]>("/v1/financial/supplier-returns", { company_id: COMPANY_ID, ...params } as any),
    payrollByConcepto: (params?: { fecha_desde?: string; fecha_hasta?: string }) => client.get<{ concepto: string; es_credito: boolean; cantidad: number; monto: number; porcentaje: number | null }[]>("/v1/financial/payroll/by-concepto", { company_id: COMPANY_ID, ...params } as any),
    payrollMovements: (params?: { empleado_nombre?: string }) => client.get<{ id: string; empleado_nombre: string; concepto: string; es_credito: boolean; monto: number; fecha: string; cerrado: boolean; observaciones: string }[]>("/v1/financial/payroll-movements", { company_id: COMPANY_ID, ...params } as any),
    banks: {
      list: (params?: { fecha_corte?: string }) => client.get<BankAccount[]>("/v1/financial/banks", { company_id: COMPANY_ID, ...params } as any),
      create: (data: any) => client.post<BankAccount>("/v1/financial/banks", { company_id: COMPANY_ID, ...data }),
      update: (id: string, data: any) => client.put<BankAccount>(`/v1/financial/banks/${id}`, data),
      delete: (id: string) => client.delete(`/v1/financial/banks/${id}`),
      transactions: (id: string, params?: { conciliado?: boolean; desde?: string; hasta?: string; categoria?: string; limit?: number }) => client.get<BankTransaction[]>(`/v1/financial/banks/${id}/transactions`, { company_id: COMPANY_ID, ...params } as any),
      allTransactions: (params?: { conciliado?: boolean; desde?: string; hasta?: string; categoria?: string; limit?: number }) => client.get<BankTransaction[]>("/v1/financial/banks/transactions", { company_id: COMPANY_ID, ...params } as any),
      import: (id: string, data: any) => client.post<{ detail: string }>(`/v1/financial/banks/${id}/import?company_id=${COMPANY_ID}`, data),
      verifyBalance: (id: string) => client.post<BankAccount>(`/v1/financial/banks/${id}/verify-balance`),
      requestCorrection: (id: string, data: { saldo_propuesto: number; motivo: string }) => client.post<{ success: boolean; request_id: string }>(`/v1/financial/banks/${id}/request-correction`, data),
      previewImportFile: (id: string, file: File, mes: number, anio: number) => {
        const fd = new FormData()
        fd.append("file", file); fd.append("mes", String(mes)); fd.append("anio", String(anio))
        return requestMultipart<{ sheet_matched: string; saldo_anterior: number | null; closing_from_totals: number | null; total_detectadas: number; nuevas: number; duplicadas: number; listas_auto_conciliar?: number; transacciones: any[] }>(`/v1/financial/banks/${id}/import-file/preview`, fd)
      },
      importFile: (id: string, file: File, mes: number, anio: number) => {
        const fd = new FormData()
        fd.append("file", file); fd.append("mes", String(mes)); fd.append("anio", String(anio)); fd.append("company_id", COMPANY_ID)
        return requestMultipart<{ sheet_matched: string; total_detectadas: number; nuevas: number; duplicadas: number; auto_conciliadas: number; pendientes: number; saldo_actual: number }>(`/v1/financial/banks/${id}/import-file`, fd)
      },
      createTransaction: (bankId: string, data: any) =>
        client.post<BankTransaction>(`/v1/financial/banks/${bankId}/transactions?company_id=${COMPANY_ID}`, { company_id: COMPANY_ID, ...data }),
      createTransfer: (data: any) =>
        client.post<{ success: boolean; origen_tx_id: string; destino_tx_id: string; comision_tx_id?: string; origen_saldo_nuevo: number; destino_saldo_nuevo: number; mensaje: string }>(`/v1/financial/banks/transfer?company_id=${COMPANY_ID}`, { company_id: COMPANY_ID, ...data }),
      deleteTransaction: (id: string) =>
        client.delete<{ success: boolean; mensaje: string }>(`/v1/financial/banks/transactions/${id}?company_id=${COMPANY_ID}`),
    },
    balanceCorrections: {
      list: (estado: string = "pendiente") => client.get<BankBalanceCorrection[]>("/v1/financial/banks/balance-corrections", { company_id: COMPANY_ID, estado } as any),
      approve: (id: string) => client.post<{ success: boolean; completo: boolean }>(`/v1/financial/banks/balance-corrections/${id}/approve`),
      reject: (id: string, motivo?: string) => client.post<{ success: boolean }>(`/v1/financial/banks/balance-corrections/${id}/reject`, { motivo }),
    },
    reconcile: (id: string, data: { matched_type: string; matched_id?: string }) => client.post<any>(`/v1/financial/transactions/${id}/reconcile`, data),
    unreconcile: (id: string) => client.post<any>(`/v1/financial/transactions/${id}/unreconcile`),
    bulkReconcile: (matches: { transaction_id: string; matched_type: string; matched_id?: string }[]) => client.post<{ conciliadas: number; fallidas: string[] }>("/v1/financial/transactions/bulk-reconcile", { matches }),
    suggestions: (id: string) => client.get<any[]>(`/v1/financial/transactions/${id}/suggestions`, { company_id: COMPANY_ID }),
    banksDashboard: () => client.get<any>("/v1/financial/banks/dashboard", { company_id: COMPANY_ID } as any),
    cashPosition: () => client.get<any>("/v1/financial/banks/cash-position", { company_id: COMPANY_ID } as any),
    outstandingItems: () => client.get<any>("/v1/financial/banks/outstanding-items", { company_id: COMPANY_ID } as any),
    downloadCashPositionPdf: () => downloadAuthenticated("/v1/financial/banks/export/cash-position.pdf", { company_id: COMPANY_ID }, "posicion_de_caja.pdf"),
    downloadReconciliationPdf: (accountId: string, params?: { desde?: string; hasta?: string; formato?: "landscape" | "portrait" }) => {
      const formato = params?.formato || "landscape"
      const suffix = formato === "landscape" ? "detallada" : "resumen"
      return downloadAuthenticated(
        `/v1/financial/banks/${accountId}/export/reconciliation.pdf`,
        { company_id: COMPANY_ID, ...params, formato },
        `conciliacion_${suffix}_${accountId.slice(0, 8)}.pdf`
      )
    },
    downloadApAgingPdf: () => downloadAuthenticated("/v1/financial/ap/export/aging.pdf", { company_id: COMPANY_ID }, "antiguedad_saldos_ap.pdf"),
    downloadTopSuppliersPdf: (params?: { desde?: string; hasta?: string }) =>
      downloadAuthenticated("/v1/financial/ap/export/top-suppliers.pdf", { company_id: COMPANY_ID, ...params }, "top_proveedores_dpo.pdf"),
    cashFlow: {
      list: (params?: { desde?: string; hasta?: string }) => client.get<CashFlowProjection[]>("/v1/financial/cash-flow", { company_id: COMPANY_ID, ...params } as any),
      generate: () => client.post<CashFlowProjection[]>(`/v1/financial/cash-flow/generate?company_id=${COMPANY_ID}`),
      update: (id: string, data: any) => client.post<CashFlowProjection>(`/v1/financial/cash-flow/${id}`, data),
      dashboard: () => client.get<CashFlowDashboard>("/v1/financial/cash-flow/dashboard", { company_id: COMPANY_ID } as any),
      custom: (params?: { dias?: number; colchon?: number }) => client.get<any>("/v1/financial/cash-flow/custom", { company_id: COMPANY_ID, ...params } as any),
      alertConfig: {
        get: () => client.get<{ activo: boolean; dias_horizonte: number; telefono: string | null }>("/v1/financial/cash-flow/alert-config", { company_id: COMPANY_ID } as any),
        update: (data: { activo: boolean; dias_horizonte: number; telefono?: string | null }) =>
          client.put<{ activo: boolean; dias_horizonte: number; telefono: string | null }>(`/v1/financial/cash-flow/alert-config?company_id=${COMPANY_ID}`, data),
      },
    },
    budgets: {
      list: (params?: { periodo?: string; area?: string }) => client.get<Budget[]>("/v1/financial/budgets", { company_id: COMPANY_ID, ...params } as any),
      create: (data: any) => client.post<Budget>("/v1/financial/budgets", { company_id: COMPANY_ID, ...data }),
      update: (id: string, data: any) => client.put<Budget>(`/v1/financial/budgets/${id}`, data),
      delete: (id: string) => client.delete(`/v1/financial/budgets/${id}`),
      vsActual: (params?: { periodo?: string }) => client.get<Budget[]>("/v1/financial/budgets/vs-actual", { company_id: COMPANY_ID, ...params } as any),
    },
    paymentRuns: {
      list: () => client.get<PaymentRun[]>("/v1/financial/payment-runs", { company_id: COMPANY_ID } as any),
      get: (id: string) => client.get<any>(`/v1/financial/payment-runs/${id}`),
      create: (data: any) => client.post<PaymentRun>("/v1/financial/payment-runs", { company_id: COMPANY_ID, ...data }),
      execute: (id: string) => client.post<{ pending_approval: boolean; request_id?: string; id?: string; estado?: string; monto: number }>(`/v1/financial/payment-runs/${id}/execute`),
    },
    payableInvoices: (params?: { supplier_id?: string; hasta?: string }) =>
      client.get<any[]>("/v1/financial/ap/payable-invoices", { company_id: COMPANY_ID, ...params } as any),
    updateSupplierPaymentAgreement: (supplierId: string, data: {
      plazo_credito_factura_dias?: number
      plazo_credito_cheque_dias?: number
      formas_pago_acordadas?: string[]
      acuerdo_pago_tipo?: string
      acuerdo_pago_notas?: string
    }) => client.patch<any>(`/v1/financial/suppliers/${supplierId}/acuerdos-pago`, data),
    dashboard: () => client.get<FinancialDashboard>("/v1/financial/financial-dashboard", { company_id: COMPANY_ID } as any),
    ratios: () => client.get<FinancialRatios>("/v1/financial/ratios", { company_id: COMPANY_ID } as any),
  },
  cheques: {
    list: (params?: { estado?: string; supplier_id?: string; vencidos?: boolean; fecha_desde?: string; fecha_hasta?: string; limit?: number }) => client.get<any[]>("/v1/cheques", params as any),
    dashboard: () => client.get<any>("/v1/cheques/dashboard"),
    create: (data: any) => client.post<any>("/v1/cheques", data),
    update: (id: string, data: any) => client.put<any>(`/v1/cheques/${id}`, data),
    updateEstado: (id: string, data: { estado: string; notas?: string; motivo_rechazo?: string; costo_rechazo?: number; bank_account_id?: string; numero_boleta?: string; fecha_deposito?: string }) => client.patch<any>(`/v1/cheques/${id}/estado`, data),
    marcarTodosEntregados: (ids?: string[]) => client.post<any>("/v1/cheques/marcar-entregados", { ids }),
    historial: (id: string) => client.get<any[]>(`/v1/cheques/${id}/historial`),
    downloadExcel: (params?: { estado?: string; fecha_desde?: string; fecha_hasta?: string }) => downloadAuthenticated("/v1/cheques/export/excel", params as any, "cheques.xlsx"),
    downloadPdf: (params?: { estado?: string; fecha_desde?: string; fecha_hasta?: string }) => downloadAuthenticated("/v1/cheques/export/pdf", params as any, "cheques.pdf"),
  },
  gerencial: {
    dashboard: (params?: { desde?: string; hasta?: string }) => client.get<GerencialDashboard>("/v1/gerencial/dashboard", params as any),
    deptos: (params?: { desde?: string; hasta?: string }) => client.get<GerencialDeptoPyl[]>("/v1/gerencial/deptos", params as any),
    ranking: (params?: { desde?: string; hasta?: string; limit?: number }) => client.get<GerencialProductoRanking[]>("/v1/gerencial/ranking", params as any),
    alertasNegocio: (margenUmbral?: number) => client.get<GerencialAlertasNegocio>("/v1/gerencial/alertas-negocio", margenUmbral ? { margen_umbral: margenUmbral } : undefined),
    exportExcel: async (reportType: string, params?: { desde?: string; hasta?: string }) => {
      await downloadAuthenticated(`/v1/gerencial/export/${reportType}`, params as any, `${reportType}.xlsx`)
    },
    exportPnlPdf: async (params?: { desde?: string; hasta?: string }) => {
      await downloadAuthenticated("/v1/gerencial/export/pnl.pdf", params as any, "estado_resultados.pdf")
    },
  },
  scales: {
    configs: {
      list: () => client.get<ScaleConfig[]>("/v1/scales/configs"),
      get: (id: string) => client.get<ScaleConfig>(`/v1/scales/configs/${id}`),
      create: (data: any) => client.post<ScaleConfig>("/v1/scales/configs", data),
      update: (id: string, data: any) => client.put<ScaleConfig>(`/v1/scales/configs/${id}`, data),
      delete: (id: string) => client.delete<void>(`/v1/scales/configs/${id}`),
    },
    readWeight: (id: string) => client.post<ScaleWeightResult>(`/v1/scales/${id}/weight`),
    tare: (id: string) => client.post<any>(`/v1/scales/${id}/tare`),
    zero: (id: string) => client.post<any>(`/v1/scales/${id}/zero`),
    test: (id: string) => client.post<ConnectionTestResult>(`/v1/scales/${id}/test`),
    detectProtocol: (data: ProtocolDetectInput) => client.post<any>("/v1/scales/detect-protocol", data),
    syncPLU: (id: string, data: ScalePLUSyncInput) => client.post<ScalePLUSyncResult>(`/v1/scales/${id}/plu-sync`, data),
    pluSyncs: (id: string, params?: { limit?: number; offset?: number }) => client.get<any[]>(`/v1/scales/${id}/plu-syncs`, params as any),
    weightLogs: (params?: { scale_id?: string; limit?: number; offset?: number }) => client.get<any[]>("/v1/scales/-/weight-logs", { ...params }),
    syncStatus: () => client.get<ScaleSyncStatus[]>("/v1/scales/sync-status"),
    syncLog: (params?: { scale_id?: string; estado?: "ok" | "error"; limit?: number; offset?: number }) => client.get<ScaleSyncLogRow[]>("/v1/scales/sync-log", { ...params }),
    printLabel: (data: PrintLabelInput) => client.post<any>("/v1/scales/print-label", data),
    weighProduct: (scaleId: string, data: { producto_id: string; precio_unitario?: number }) =>
      client.post<{ escala_id: string; escala_nombre: string; peso_kg: number; unidad: string; estable: boolean; producto_id: string; producto_nombre: string; precio_unitario: number; subtotal: number }>(`/v1/scales/${scaleId}/weigh-product`, data),
    labelTemplates: {
      list: () => client.get<ScaleLabelTemplate[]>("/v1/scales/label-templates"),
      create: (data: any) => client.post<ScaleLabelTemplate>("/v1/scales/label-templates", data),
      delete: (id: string) => client.delete<void>(`/v1/scales/label-templates/${id}`),
    },
  },
  mobile: {
    dashboard: () => client.get<MobileDashboard>("/v1/mobile/dashboard"),
    inventoryCount: (data: InventoryCountInput) => client.post<InventoryCountResult>("/v1/mobile/inventory-count", data),
    receiveRemit: (data: ReceiveRemitInput) => client.post<ReceiveRemitResult>("/v1/mobile/receive-remit", data),
    approveSuggestions: (data: ApproveSuggestionInput) => client.post<{ aprobadas: number; total: number }>("/v1/mobile/approve-suggestions", data),
  },
  ecommerce: {
    catalog: () => client.get<{ generated_at: string; company_id: string; categories: any[]; products: any[] }>("/v1/ecommerce/catalog"),
  },
  fiscal: {
    config: {
      get: (companyId: string) => client.get<FiscalConfig | null>(`/v1/fiscal/config/${companyId}`),
      upsert: (companyId: string, data: any) => client.put<FiscalConfig>(`/v1/fiscal/config/${companyId}`, data),
    },
    status: (companyId: string) => client.get<{
      modo_emision: string
      punto_emision_default: string | null
      puntos_emision: { punto_emision: string; establecimiento: string; tipo_documento: string; numero_actual: number; numero_final: number; disponibles: number; timbrado_numero: string; timbrado_fecha_fin: string; timbrado_vencido: boolean }[]
    }>(`/v1/fiscal/status/${companyId}`),
    timbrados: {
      list: (companyId: string, tipo_comprobante?: string) => client.get<any[]>(`/v1/fiscal/timbrados/${companyId}`, { tipo_comprobante } as any),
      create: (data: any) => client.post<any>("/v1/fiscal/timbrados", data),
      usage: (timbradoId: string) => client.get<TimbradoUsage[]>(`/v1/fiscal/timbrados/${timbradoId}/usage`),
    },
    notas: {
      list: (companyId: string, params?: { tipo?: string; sale_id?: string; limit?: number; offset?: number }) => client.get<NotaCreditoDebito[]>(`/v1/fiscal/notas/${companyId}`, params as any),
      create: (data: { sale_id: string; tipo: string; motivo: string; total?: number }) => client.post<NotaCreditoDebito>("/v1/fiscal/notas", data),
      emitir: (notaId: string) => client.post<NotaCreditoDebito>(`/v1/fiscal/notas/${notaId}/emitir`),
    },
    secuencias: {
      list: (companyId?: string) => client.get<any[]>(`/v1/fiscal/secuencias`, { company_id: companyId || COMPANY_ID }),
      create: (data: any) => client.post<any>("/v1/fiscal/secuencias", { company_id: COMPANY_ID, ...data }),
      update: (id: string, data: any) => client.put<any>(`/v1/fiscal/secuencias/${id}`, data),
      delete: (id: string) => client.delete<void>(`/v1/fiscal/secuencias/${id}`),
    },
  },
  distribuidora: {
    dashboard: (companyId: string) => client.get<DistribuidoraDashboard>(`/v1/distribuidora/dashboard/${companyId}`),
    containers: {
      list: (companyId: string, estado?: string) => client.get<ImportContainer[]>(`/v1/distribuidora/containers/${companyId}`, { estado } as any),
      get: (id: string) => client.get<ImportContainer>(`/v1/distribuidora/containers/detail/${id}`),
      create: (companyId: string, data: any) => client.post<ImportContainer>(`/v1/distribuidora/containers/${companyId}`, data),
      update: (id: string, data: any) => client.put<ImportContainer>(`/v1/distribuidora/containers/${id}`, data),
      calculateLanded: (id: string) => client.post<any[]>(`/v1/distribuidora/containers/${id}/calculate-landed`),
      addItem: (containerId: string, data: any) => client.post<any>(`/v1/distribuidora/containers/${containerId}/items`, data),
      removeItem: (itemId: string) => client.delete(`/v1/distribuidora/containers/items/${itemId}`),
    },
    customerAgreements: {
      list: (companyId: string, params?: { customer_id?: string; estado?: string }) => client.get<CustomerAgreement[]>(`/v1/distribuidora/customer-agreements/${companyId}`, params as any),
      get: (id: string) => client.get<CustomerAgreement>(`/v1/distribuidora/customer-agreements/detail/${id}`),
      create: (companyId: string, data: any) => client.post<CustomerAgreement>(`/v1/distribuidora/customer-agreements/${companyId}`, data),
      update: (id: string, data: any) => client.put<CustomerAgreement>(`/v1/distribuidora/customer-agreements/${id}`, data),
    },
    routes: {
      list: (companyId: string, user_id?: string) => client.get<SalesRoute[]>(`/v1/distribuidora/routes/${companyId}`, { user_id } as any),
      get: (id: string) => client.get<SalesRoute>(`/v1/distribuidora/routes/detail/${id}`),
      create: (companyId: string, data: any) => client.post<SalesRoute>(`/v1/distribuidora/routes/${companyId}`, data),
      customers: {
        list: (routeId: string) => client.get<any[]>(`/v1/distribuidora/routes/${routeId}/customers`),
        add: (routeId: string, data: any) => client.post<any>(`/v1/distribuidora/routes/${routeId}/customers`, data),
        remove: (rcId: string) => client.delete(`/v1/distribuidora/routes/customers/${rcId}`),
      },
    },
    visits: {
      list: (companyId: string, params?: { route_id?: string; fecha?: string }) => client.get<RouteVisit[]>(`/v1/distribuidora/visits/${companyId}`, params as any),
      create: (routeId: string, data: any) => client.post<RouteVisit>(`/v1/distribuidora/routes/${routeId}/visits`, data),
      complete: (visitId: string, data: any) => client.post<RouteVisit>(`/v1/distribuidora/visits/${visitId}/complete`, data),
    },
    credit: {
      get: (companyId: string, customerId: string) => client.get<CustomerCreditLimit>(`/v1/distribuidora/credit/${companyId}/${customerId}`),
      update: (companyId: string, customerId: string, data: any) => client.put<CustomerCreditLimit>(`/v1/distribuidora/credit/${companyId}/${customerId}`, data),
      authorizations: {
        list: (companyId: string, customer_id?: string) => client.get<CreditAuthorization[]>(`/v1/distribuidora/credit-authorizations/${companyId}`, { customer_id } as any),
        create: (companyId: string, data: any) => client.post<CreditAuthorization>(`/v1/distribuidora/credit-authorizations/${companyId}`, data),
        approve: (authId: string, monto: number, userId: string) => client.post<CreditAuthorization>(`/v1/distribuidora/credit-authorizations/${authId}/approve?monto=${monto}&user_id=${userId}`),
        reject: (authId: string) => client.post<CreditAuthorization>(`/v1/distribuidora/credit-authorizations/${authId}/reject`),
      },
    },
    tracking: {
      sellers: {
        list: (companyId: string) => client.get<any[]>(`/v1/distribuidora/sellers/${companyId}`),
        get: (id: string) => client.get<any>(`/v1/distribuidora/sellers/detail/${id}`),
        create: (companyId: string, data: any) => client.post<any>(`/v1/distribuidora/sellers/${companyId}`, data),
        update: (id: string, data: any) => client.put<any>(`/v1/distribuidora/sellers/${id}`, data),
      },
      tracking: {
        ping: (sellerId: string, data: any) => client.post<any>(`/v1/distribuidora/tracking/${sellerId}/ping`, data),
        trail: (sellerId: string, limit?: number) => client.get<any[]>(`/v1/distribuidora/tracking/${sellerId}/trail`, { limit } as any),
      },
      routeInstances: {
        list: (companyId: string, params?: { seller_id?: string; fecha?: string }) => client.get<any[]>(`/v1/distribuidora/route-instances/${companyId}`, params as any),
        get: (id: string) => client.get<any>(`/v1/distribuidora/route-instances/detail/${id}`),
        create: (companyId: string, data: any) => client.post<any>(`/v1/distribuidora/route-instances/${companyId}`, data),
        start: (id: string) => client.post<any>(`/v1/distribuidora/route-instances/${id}/start`),
        end: (id: string) => client.post<any>(`/v1/distribuidora/route-instances/${id}/end`),
        stops: {
          list: (instanceId: string) => client.get<any[]>(`/v1/distribuidora/route-stops/${instanceId}`),
          create: (instanceId: string, data: any) => client.post<any>(`/v1/distribuidora/route-stops/${instanceId}`, data),
          complete: (stopId: string, data: any) => client.post<any>(`/v1/distribuidora/route-stops/${stopId}/complete`, data),
        },
      },
      geofence: {
        zones: {
          list: (companyId: string) => client.get<any[]>(`/v1/distribuidora/geofence-zones/${companyId}`),
          get: (id: string) => client.get<any>(`/v1/distribuidora/geofence-zones/detail/${id}`),
          create: (companyId: string, data: any) => client.post<any>(`/v1/distribuidora/geofence-zones/${companyId}`, data),
          update: (id: string, data: any) => client.put<any>(`/v1/distribuidora/geofence-zones/${id}`, data),
          delete: (id: string) => client.delete(`/v1/distribuidora/geofence-zones/${id}`),
        },
        alerts: {
          list: (companyId: string, status?: string) => client.get<any[]>(`/v1/distribuidora/geofence-alerts/${companyId}`, { status } as any),
          acknowledge: (alertId: string, data: any) => client.post<any>(`/v1/distribuidora/geofence-alerts/${alertId}/acknowledge`, data),
          resolve: (alertId: string) => client.post<any>(`/v1/distribuidora/geofence-alerts/${alertId}/resolve`),
        },
      },
      performance: {
        calculate: (sellerId: string, periodType?: string) => client.post<any>(`/v1/distribuidora/performance/${sellerId}/calculate?period_type=${periodType || 'monthly'}`),
        history: (sellerId: string, periodType?: string, limit?: number) => client.get<any[]>(`/v1/distribuidora/performance/${sellerId}/history`, { period_type: periodType, limit } as any),
        ranking: (companyId: string, periodType?: string) => client.get<any[]>(`/v1/distribuidora/performance/ranking/${companyId}`, { period_type: periodType } as any),
      },
      liveMap: (companyId: string) => client.get<any>(`/v1/distribuidora/live-map/${companyId}`),
    },
  },
  intellizapp: {
    listCampaigns: (params?: { status?: string }) => client.get<IntelliZappCampaign[]>("/v1/intellizapp/campaigns", params),
    createCampaign: (data: Partial<IntelliZappCampaign>) => client.post<IntelliZappCampaign>("/v1/intellizapp/campaigns", data),
    getCampaign: (id: string) => client.get<IntelliZappCampaign>(`/v1/intellizapp/campaigns/${id}`),
    updateCampaign: (id: string, data: Partial<IntelliZappCampaign>) => client.put<IntelliZappCampaign>(`/v1/intellizapp/campaigns/${id}`, data),
    deleteCampaign: (id: string) => client.delete<void>(`/v1/intellizapp/campaigns/${id}`),
    launchCampaign: (id: string) => client.post<{ recipients_created: number }>(`/v1/intellizapp/campaigns/${id}/launch`),
    sendBatch: (id: string, batchSize?: number) => {
      let url = `/v1/intellizapp/campaigns/${id}/send-batch`
      if (batchSize) url += `?batch_size=${batchSize}`
      return client.post<{ sent: number; errors: number; remaining: number }>(url)
    },
    listRecipients: (id: string, params?: { status?: string; limit?: number }) => client.get<IntelliZappCampaignRecipient[]>(`/v1/intellizapp/campaigns/${id}/recipients`, params),
    listRules: (activeOnly?: boolean) => client.get<IntelliZappAutomationRule[]>("/v1/intellizapp/automation-rules", { active_only: activeOnly?.toString() }),
    createRule: (data: Partial<IntelliZappAutomationRule>) => client.post<IntelliZappAutomationRule>("/v1/intellizapp/automation-rules", data),
    getRule: (id: string) => client.get<IntelliZappAutomationRule>(`/v1/intellizapp/automation-rules/${id}`),
    updateRule: (id: string, data: Partial<IntelliZappAutomationRule>) => client.put<IntelliZappAutomationRule>(`/v1/intellizapp/automation-rules/${id}`, data),
    deleteRule: (id: string) => client.delete<void>(`/v1/intellizapp/automation-rules/${id}`),
    getAnalytics: () => client.get<IntelliZappAnalytics>("/v1/intellizapp/analytics"),
    triggerAutomation: (data: { event: string; customer_id: string; customer_phone: string; customer_name?: string; context?: any }) => client.post<{ triggered_rules: number; messages_sent: number }>("/v1/intellizapp/trigger", data),
    chatbotTest: (data: { message: string; conversation_id?: string; reset?: boolean }) => client.post<ChatbotTestResponse>("/v1/intellizapp/chatbot/test", data),
  },
  fixedAssets: {
    list: (estado?: string) => client.get<{ id: string; nombre: string; categoria: string | null; fecha_adquisicion: string; valor_adquisicion: number; valor_residual: number; vida_util_meses: number; meses_depreciados: number; depreciacion_acumulada: number; valor_libros: number; estado: string; fecha_baja: string | null; motivo_baja: string | null; created_at: string }[]>("/v1/fixed-assets", estado ? { estado } : undefined),
    create: (data: { nombre: string; categoria?: string; fecha_adquisicion: string; valor_adquisicion: number; valor_residual?: number; vida_util_meses: number }) =>
      client.post<any>("/v1/fixed-assets", data),
    retire: (id: string, motivo: string, fecha_baja?: string) => client.post<any>(`/v1/fixed-assets/${id}/retire`, { motivo, fecha_baja }),
    postDepreciation: (periodo: string) => client.post<{ periodo: string; posteados: number; omitidos: number; total_activos: number }>(`/v1/fixed-assets/post-depreciation?periodo=${periodo}`),
  },
  integratedFinance: {
    getDashboard: (companyId: string) => client.get<any>(`/v1/integrated-finance/dashboard`, { company_id: companyId }),
    // Withholding
    listWithholdingConfigs: (companyId: string, tipo?: string) => client.get<any[]>("/v1/integrated-finance/withholding/configs", { company_id: companyId, tipo }),
    createWithholdingConfig: (data: any) => client.post<any>("/v1/integrated-finance/withholding/configs", data),
    updateWithholdingConfig: (id: string, data: any) => client.put<any>(`/v1/integrated-finance/withholding/configs/${id}`, data),
    getWithholdingDashboard: (companyId: string) => client.get<any>("/v1/integrated-finance/withholding/dashboard", { company_id: companyId }),
    listWithholdingDocuments: (companyId: string, params?: any) => client.get<any[]>("/v1/integrated-finance/withholding/documents", { company_id: companyId, ...params }),
    createWithholdingDocument: (data: any) => client.post<any>("/v1/integrated-finance/withholding/documents", data),
    approveWithholdingDocument: (id: string) => client.post<any>(`/v1/integrated-finance/withholding/documents/${id}/approve`),
    // Accounting
    listAccountPlan: (companyId: string) => client.get<any[]>("/v1/integrated-finance/account-plan", { company_id: companyId }),
    createAccountPlan: (data: any) => client.post<any>("/v1/integrated-finance/account-plan", data),
    listAccountingPeriods: (companyId: string) => client.get<any[]>("/v1/integrated-finance/accounting/periods", { company_id: companyId }),
    openAccountingPeriod: (data: any) => client.post<any>("/v1/integrated-finance/accounting/periods", data),
    closeAccountingPeriod: (id: string) => client.post<any>(`/v1/integrated-finance/accounting/periods/${id}/close`),
    reopenAccountingPeriod: (id: string, motivo: string) => client.post<any>(`/v1/integrated-finance/accounting/periods/${id}/reopen`, { motivo }),
    listAccountingEntries: (companyId: string, periodId: string) => client.get<any[]>("/v1/integrated-finance/accounting/entries", { company_id: companyId, period_id: periodId }),
    postAccountingEntry: (data: any) => client.post<any>("/v1/integrated-finance/accounting/entries", data),
    createManualEntry: (companyId: string, data: { fecha: string; concepto: string; lines: { account_id: string; tipo: string; monto: number; concepto?: string }[] }) =>
      client.post<{ asiento_numero: string; fecha: string; concepto: string; total_debe: number; total_haber: number; lines: any[] }>(`/v1/integrated-finance/accounting/entries/manual?company_id=${companyId}`, data),
    reverseAccountingEntry: (companyId: string, asientoNumero: string, motivo: string) =>
      client.post<{ asiento_numero_original: string; asiento_numero_reversa: string; fecha: string; motivo: string; lines: any[] }>(`/v1/integrated-finance/accounting/entries/${asientoNumero}/reverse?company_id=${companyId}`, { motivo }),
    getTrialBalance: (companyId: string, periodId: string) => client.get<any>("/v1/integrated-finance/accounting/trial-balance", { company_id: companyId, period_id: periodId }),
    getPnl: (companyId: string, periodId: string) => client.get<any>("/v1/integrated-finance/accounting/pnl", { company_id: companyId, period_id: periodId }),
    // Collections
    listCollectionActions: (companyId: string, customerId?: string) => client.get<any[]>("/v1/integrated-finance/collection", { company_id: companyId, customer_id: customerId }),
    createCollectionAction: (data: any) => client.post<any>("/v1/integrated-finance/collection", data),
    getCollectionDashboard: (companyId: string) => client.get<any>("/v1/integrated-finance/collection/dashboard", { company_id: companyId }),
    // Scoring
    listCustomerScores: (companyId: string, minScore?: number) => client.get<any[]>("/v1/integrated-finance/scoring", { company_id: companyId, min_score: minScore }),
    getCustomerScore: (companyId: string, customerId: string) => client.get<any>("/v1/integrated-finance/scoring", { company_id: companyId, customer_id: customerId }),
    recalculateScore: (companyId: string, customerId: string) => client.post<any>(`/v1/integrated-finance/scoring/${customerId}/recalculate?company_id=${companyId}`),
    recalculateAllScores: (companyId: string) => client.post<{ clientes_recalculados: number }>(`/v1/integrated-finance/scoring/recalculate-all?company_id=${companyId}`),
    // EBITDA
    getEbitda: (companyId: string, periodo?: string) => client.get<any>("/v1/integrated-finance/ebitda", { company_id: companyId, periodo }),
    // Auto Reconciliation
    autoReconcile: (companyId: string, bankAccountId: string) => client.post<any>("/v1/integrated-finance/reconciliation/auto", { company_id: companyId, bank_account_id: bankAccountId }),
    getCashReconciliation: (companyId: string) => client.get<any>("/v1/integrated-finance/reconciliation/cash", { company_id: companyId }),
    getPnlReconciliation: (companyId: string, periodId: string) => client.get<any>("/v1/integrated-finance/reconciliation/pnl", { company_id: companyId, period_id: periodId }),
  },

  // ===== Smart Pricing =====
  smartPricing: {
    getDashboard: (companyId: string) => client.get<any>("/v1/smart-pricing/dashboard", { company_id: companyId }),

    listAssignments: (companyId: string, priceListId?: string) => client.get<any[]>("/v1/smart-pricing/assignments", { company_id: companyId, price_list_id: priceListId }),
    createAssignment: (data: any) => client.post<any>("/v1/smart-pricing/assignments", data),
    deleteAssignment: (id: string) => client.delete<any>(`/v1/smart-pricing/assignments/${id}`),

    listTieredPrices: (companyId: string, productId?: string, priceListId?: string) => client.get<any[]>("/v1/smart-pricing/tiered-prices", { company_id: companyId, product_id: productId, price_list_id: priceListId }),
    createTieredPrice: (data: any) => client.post<any>("/v1/smart-pricing/tiered-prices", data),
    updateTieredPrice: (id: string, data: any) => client.patch<any>(`/v1/smart-pricing/tiered-prices/${id}`, data),
    deleteTieredPrice: (id: string) => client.delete<any>(`/v1/smart-pricing/tiered-prices/${id}`),
    calculateTieredPrice: (productId: string, quantity: number, priceListId?: string) => client.get<any>("/v1/smart-pricing/tiered-prices/calculate", { product_id: productId, quantity, price_list_id: priceListId }),

    listPromotions: (companyId: string, activo?: boolean) => client.get<any[]>("/v1/smart-pricing/promotions", { company_id: companyId, activo }),
    createPromotion: (data: any) => client.post<any>("/v1/smart-pricing/promotions", data),
    getPromotion: (id: string) => client.get<any>(`/v1/smart-pricing/promotions/${id}`),
    updatePromotion: (id: string, data: any) => client.patch<any>(`/v1/smart-pricing/promotions/${id}`, data),
    deletePromotion: (id: string) => client.delete<any>(`/v1/smart-pricing/promotions/${id}`),

    listSuggestions: (companyId: string, estado?: string) => client.get<any[]>("/v1/smart-pricing/suggestions", { company_id: companyId, estado }),
    createSuggestion: (data: any) => client.post<any>("/v1/smart-pricing/suggestions", data),
    reviewSuggestion: (id: string, data: any) => client.patch<any>(`/v1/smart-pricing/suggestions/${id}`, data),
    generateDynamicPrice: (data: any) => client.post<any>("/v1/smart-pricing/suggestions/dynamic-price", data),

    listChangeRequests: (companyId: string, status?: string) => client.get<any[]>("/v1/smart-pricing/change-requests", { company_id: companyId, status }),
    createChangeRequest: (data: any) => client.post<any>("/v1/smart-pricing/change-requests", data),
    reviewChangeRequest: (id: string, data: any) => client.post<any>(`/v1/smart-pricing/change-requests/${id}/review`, data),

    listPriceHistory: (companyId: string, productId?: string, limit?: number) => client.get<any[]>("/v1/smart-pricing/history", { company_id: companyId, product_id: productId, limit }),
  },

  // ===== Demand Forecast =====
  demandForecast: {
    getDashboard: (companyId: string) => client.get<any>("/v1/demand-forecast/dashboard", { company_id: companyId }),

    getPredictionsSummary: (companyId: string) => client.get<any>("/v1/demand-forecast/predictions/summary", { company_id: companyId }),

    generateForecast: (data: any) => client.post<any>("/v1/demand-forecast/generate", data),
    listPredictions: (companyId: string, params?: any) => client.get<any[]>("/v1/demand-forecast/predictions", { company_id: companyId, ...params }),

    createOverride: (data: any) => client.post<any>("/v1/demand-forecast/overrides", data),
    listOverrides: (companyId: string, productId?: string) => client.get<any[]>("/v1/demand-forecast/overrides", { company_id: companyId, product_id: productId }),

    detectAnomalies: (companyId: string) => client.post<any>("/v1/demand-forecast/anomalies/detect", { company_id: companyId }),
    listAnomalies: (companyId: string, severity?: string, tipo?: string) => client.get<any[]>("/v1/demand-forecast/anomalies", { company_id: companyId, severity, tipo }),
    reviewAnomaly: (id: string, data: any) => client.patch<any>(`/v1/demand-forecast/anomalies/${id}`, data),

    generatePurchaseSuggestions: (companyId: string) => client.post<any>("/v1/demand-forecast/purchase-suggestions/generate", { company_id: companyId }),
    listPurchaseSuggestions: (companyId: string, status?: string, limit?: number) => client.get<any[]>("/v1/demand-forecast/purchase-suggestions", { company_id: companyId, status, limit }),
    updatePurchaseSuggestion: (id: string, data: any) => client.patch<any>(`/v1/demand-forecast/purchase-suggestions/${id}`, data),

    recordAccuracy: (companyId: string) => client.post<any>("/v1/demand-forecast/accuracy/record", { company_id: companyId }),
    getAccuracySummary: (companyId: string) => client.get<any>("/v1/demand-forecast/accuracy/summary", { company_id: companyId }),
  },

  // ===== Intelligent Routing =====
  intelligentRouting: {
    getDashboard: (companyId: string) => client.get<any>("/v1/intelligent-routing/efficiency", { company_id: companyId }),

    optimizeTsp: (data: any) => client.post<any>("/v1/intelligent-routing/tsp/optimize", data),

    getLoadConfig: (companyId: string, vehicleId: string) => client.get<any>(`/v1/intelligent-routing/load/config/${vehicleId}`, { company_id: companyId }),
    optimizeLoad: (data: any) => client.post<any>("/v1/intelligent-routing/load/optimize", data),

    reroute: (data: any) => client.post<any>("/v1/intelligent-routing/reroute", data),

    predictEta: (data: any) => client.post<any>("/v1/intelligent-routing/eta/predict", data),
  },

  // ===== Credit Scoring =====
  creditScoring: {
    listScores: (companyId: string, riskLevel?: string, status?: string) => client.get<any[]>("/v1/credit-scoring/scores", { company_id: companyId, risk_level: riskLevel, status }),
  },
  // ===== Oportunidades Comerciales =====
  oportunidades: {
    getDashboard: (companyId: string) => client.get<any>("/v1/comerciales/dashboard", { company_id: companyId }),

    detectAll: (companyId: string) => client.post<any>("/v1/comerciales/detect-all", { company_id: companyId }),
    detect: (companyId: string, type: string) => client.post<any>(`/v1/comerciales/detect-${type}`, { company_id: companyId }),

    list: (companyId: string, opportunityType?: string, status?: string) => client.get<any[]>("/v1/comerciales/opportunities", { company_id: companyId, opportunity_type: opportunityType, status }),
    update: (companyId: string, oppId: string, status: string) => client.patch<any>(`/v1/comerciales/opportunities/${oppId}`, { company_id: companyId, status }),

    getAffinity: (companyId: string, productId: string) => client.get<any[]>("/v1/comerciales/affinity", { company_id: companyId, product_id: productId }),
    computeAffinity: (companyId: string) => client.post<any>("/v1/comerciales/affinity/compute", { company_id: companyId }),
  },

  // ===== IoT Cold Chain =====
  coldChain: {
    getDashboard: (companyId: string) => client.get<any>("/v1/cold-chain/dashboard", { company_id: companyId }),

    listSensors: (companyId: string) => client.get<any[]>("/v1/cold-chain/sensors", { company_id: companyId }),
    createSensor: (companyId: string, data: any) => client.post<any>("/v1/cold-chain/sensors", { company_id: companyId, ...data }),
    updateSensor: (companyId: string, sensorId: string, data: any) => client.patch<any>(`/v1/cold-chain/sensors/${sensorId}`, { company_id: companyId, ...data }),

    getReadings: (companyId: string, sensorId: string, hoursBack?: number) => client.get<any[]>(`/v1/cold-chain/readings/${sensorId}`, { company_id: companyId, hours_back: hoursBack }),

    listAlerts: (companyId: string) => client.get<any[]>("/v1/cold-chain/alerts", { company_id: companyId }),
    resolveAlert: (companyId: string, alertId: string) => client.post<any>(`/v1/cold-chain/alerts/${alertId}/resolve`, { company_id: companyId }),
    notifyWhatsApp: (companyId: string, alertId: string) => client.post<any>(`/v1/cold-chain/alerts/${alertId}/notify-whatsapp`, { company_id: companyId }),

    listCompliance: (companyId: string) => client.get<any[]>("/v1/cold-chain/compliance", { company_id: companyId }),
    startCompliance: (companyId: string, data: any) => client.post<any>("/v1/cold-chain/compliance/start", { company_id: companyId, ...data }),
    closeCompliance: (companyId: string, logId: string) => client.post<any>(`/v1/cold-chain/compliance/${logId}/close`, { company_id: companyId }),
  },

  // ===== Asistente Virtual IA =====
  asistenteVirtual: {
    sendMessage: (companyId: string, data: any) => client.post<any>("/v1/asistente-virtual/message", { company_id: companyId, ...data }),

    listConversations: (companyId: string) => client.get<any[]>("/v1/asistente-virtual/conversations", { company_id: companyId }),
    getMessages: (companyId: string, convId: string) => client.get<any[]>(`/v1/asistente-virtual/conversations/${convId}`, { company_id: companyId }),
    endConversation: (companyId: string, convId: string, resolved: boolean) => client.post<any>(`/v1/asistente-virtual/conversations/${convId}/end`, { company_id: companyId, resolved }),

    listTickets: (companyId: string) => client.get<any[]>("/v1/asistente-virtual/tickets", { company_id: companyId }),
    updateTicket: (companyId: string, ticketId: string, status: string) => client.patch<any>(`/v1/asistente-virtual/tickets/${ticketId}`, { company_id: companyId, status }),

    getTemplates: (companyId: string) => client.get<any[]>("/v1/asistente-virtual/templates", { company_id: companyId }),
    seedTemplates: (companyId: string) => client.post<any>("/v1/asistente-virtual/templates/seed", { company_id: companyId }),

    getDashboard: (companyId: string) => client.get<any>("/v1/asistente-virtual/dashboard", { company_id: companyId }),
  },

  // ===== Clientes — Fidelización & Segmentación =====
  clientes: {
    getDashboard: (companyId: string) => client.get<any>("/v1/clientes/dashboard", { company_id: companyId }),

    evaluateRfm: (companyId: string, customerId: string) => client.post<any>(`/v1/clientes/rfm/evaluate/${customerId}`, { company_id: companyId }),
    bulkEvaluateRfm: (companyId: string) => client.post<any>("/v1/clientes/rfm/evaluate-bulk", { company_id: companyId }),
    listRfmScores: (companyId: string, segment?: string, rfmMin?: number) => client.get<any[]>("/v1/clientes/rfm/scores", { company_id: companyId, segment, rfm_min: rfmMin }),
    getRfmSummary: (companyId: string) => client.get<any>("/v1/clientes/rfm/summary", { company_id: companyId }),

    listSegments: (companyId: string) => client.get<any[]>("/v1/clientes/segments", { company_id: companyId }),
    createSegment: (companyId: string, data: any) => client.post<any>("/v1/clientes/segments", { company_id: companyId, ...data }),
    updateSegment: (companyId: string, segId: string, data: any) => client.put<any>(`/v1/clientes/segments/${segId}`, { company_id: companyId, ...data }),

    getLoyaltyProgram: (companyId: string) => client.get<any>("/v1/clientes/loyalty/program", { company_id: companyId }),
    updateLoyaltyProgram: (companyId: string, data: any) => client.put<any>("/v1/clientes/loyalty/program", { company_id: companyId, ...data }),
    listLoyaltyTransactions: (companyId: string, customerId?: string, tipo?: string) => client.get<any[]>("/v1/clientes/loyalty/transactions", { company_id: companyId, customer_id: customerId, tipo }),
    createLoyaltyTransaction: (companyId: string, data: any) => client.post<any>("/v1/clientes/loyalty/transactions", { company_id: companyId, ...data }),
    getLoyaltySummary: (companyId: string, customerId: string) => client.get<any>(`/v1/clientes/loyalty/summary/${customerId}`, { company_id: companyId }),

    listOffers: (companyId: string, offerType?: string, targetType?: string, activo?: boolean) => client.get<any[]>("/v1/clientes/offers", { company_id: companyId, offer_type: offerType, target_type: targetType, activo }),
    createOffer: (companyId: string, data: any) => client.post<any>("/v1/clientes/offers", { company_id: companyId, ...data }),
    updateOffer: (companyId: string, offerId: string, data: any) => client.put<any>(`/v1/clientes/offers/${offerId}`, { company_id: companyId, ...data }),

    generateCoupons: (companyId: string, data: any) => client.post<any>("/v1/clientes/coupons/generate", { company_id: companyId, ...data }),
    listCoupons: (companyId: string, isActive?: boolean, customerId?: string) => client.get<any[]>("/v1/clientes/coupons", { company_id: companyId, is_active: isActive, customer_id: customerId }),
    validateCoupon: (companyId: string, data: any) => client.post<any>("/v1/clientes/coupons/validate", { company_id: companyId, ...data }),
    redeemCoupon: (companyId: string, code: string) => client.post<any>(`/v1/clientes/coupons/${code}/redeem`, { company_id: companyId }),
  },

  // ===== FASE 1 SUPERMER — Rotisería =====
  rotiseria: {
    recipes: {
      list: (params?: { activa?: boolean }) => client.get<any[]>("/v1/supermer/rotiseria/recipes", params),
      get: (id: string) => client.get<any>(`/v1/supermer/rotiseria/recipes/${id}`),
      create: (data: any) => client.post<any>("/v1/supermer/rotiseria/recipes", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/rotiseria/recipes/${id}`, data),
      delete: (id: string) => client.delete(`/v1/supermer/rotiseria/recipes/${id}`),
    },
    plans: {
      list: (params?: { fecha?: string; estado?: string }) => client.get<any[]>("/v1/supermer/rotiseria/plans", params),
      get: (id: string) => client.get<any>(`/v1/supermer/rotiseria/plans/${id}`),
      create: (data: any) => client.post<any>("/v1/supermer/rotiseria/plans", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/rotiseria/plans/${id}`, data),
      complete: (id: string, data: any) => client.post<any>(`/v1/supermer/rotiseria/plans/${id}/complete`, data),
      tempLogs: {
        list: (planId: string) => client.get<any[]>(`/v1/supermer/rotiseria/plans/${planId}/temp-logs`),
        create: (planId: string, data: any) => client.post<any>(`/v1/supermer/rotiseria/plans/${planId}/temp-log`, data),
      },
      labels: {
        list: (planId: string) => client.get<any[]>(`/v1/supermer/rotiseria/plans/${planId}/labels`),
        generate: (planId: string, data: any[]) => client.post<any[]>(`/v1/supermer/rotiseria/plans/${planId}/labels`, data),
      },
    },
    autoMarkdown: (data?: any) => client.post<any[]>("/v1/supermer/rotiseria/auto-markdown", data || {}),
    dashboard: () => client.get<any>("/v1/supermer/rotiseria/dashboard"),
  },

  // ===== FASE 1 SUPERMER — HACCP =====
  haccp: {
    plans: {
      list: (params?: { activo?: boolean }) => client.get<any[]>("/v1/supermer/haccp/plans", params),
      get: (id: string) => client.get<any>(`/v1/supermer/haccp/plans/${id}`),
      create: (data: any) => client.post<any>("/v1/supermer/haccp/plans", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/haccp/plans/${id}`, data),
    },
    criticalPoints: {
      list: (planId: string) => client.get<any[]>(`/v1/supermer/haccp/plans/${planId}/critical-points`),
      create: (planId: string, data: any) => client.post<any>(`/v1/supermer/haccp/plans/${planId}/critical-points`, data),
      update: (cpId: string, data: any) => client.put<any>(`/v1/supermer/haccp/critical-points/${cpId}`, data),
      delete: (cpId: string) => client.delete(`/v1/supermer/haccp/critical-points/${cpId}`),
    },
    monitoringLogs: {
      list: (cpId: string) => client.get<any[]>(`/v1/supermer/haccp/critical-points/${cpId}/logs`),
      create: (cpId: string, data: any) => client.post<any>(`/v1/supermer/haccp/critical-points/${cpId}/logs`, data),
    },
    correctiveActions: {
      list: (params?: { resuelto?: boolean }) => client.get<any[]>("/v1/supermer/haccp/corrective-actions", params),
      create: (data: any) => client.post<any>("/v1/supermer/haccp/corrective-actions", data),
      resolve: (caId: string) => client.post<any>(`/v1/supermer/haccp/corrective-actions/${caId}/resolve`),
    },
    complianceReport: (periodo?: string) => client.get<any>("/v1/supermer/haccp/compliance-report", { periodo }),
    dashboard: () => client.get<any>("/v1/supermer/haccp/dashboard"),
  },

  // ===== FASE 1 SUPERMER — Auditorías =====
  audits: {
    templates: {
      list: (params?: { area?: string; activo?: boolean }) => client.get<any[]>("/v1/supermer/audit/templates", params),
      get: (id: string) => client.get<any>(`/v1/supermer/audit/templates/${id}`),
      create: (data: any) => client.post<any>("/v1/supermer/audit/templates", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/audit/templates/${id}`, data),
      delete: (id: string) => client.delete(`/v1/supermer/audit/templates/${id}`),
      items: {
        add: (templateId: string, data: any) => client.post<any>(`/v1/supermer/audit/templates/${templateId}/items`, data),
        update: (itemId: string, data: any) => client.put<any>(`/v1/supermer/audit/templates/items/${itemId}`, data),
        delete: (itemId: string) => client.delete(`/v1/supermer/audit/templates/items/${itemId}`),
      },
    },
    executions: {
      list: (params?: { area?: string; fecha?: string; estado?: string }) => client.get<any[]>("/v1/supermer/audit/executions", params),
      get: (id: string) => client.get<any>(`/v1/supermer/audit/executions/${id}`),
      start: (data: any) => client.post<any>("/v1/supermer/audit/executions", data),
      submitAnswers: (executionId: string, data: any[]) => client.post<any>(`/v1/supermer/audit/executions/${executionId}/answers`, data),
      complete: (executionId: string) => client.post<any>(`/v1/supermer/audit/executions/${executionId}/complete`),
    },
    dashboard: () => client.get<any>("/v1/supermer/audit/dashboard"),
  },

  // ===== FASE 1 SUPERMER — Mantenimiento de Equipos =====
  equipment: {
    list: (params?: { categoria?: string; activo?: boolean }) => client.get<any[]>("/v1/supermer/equipment", params),
    get: (id: string) => client.get<any>(`/v1/supermer/equipment/${id}`),
    create: (data: any) => client.post<any>("/v1/supermer/equipment", data),
    update: (id: string, data: any) => client.put<any>(`/v1/supermer/equipment/${id}`, data),
    delete: (id: string) => client.delete(`/v1/supermer/equipment/${id}`),
    schedules: {
      list: (params?: { equipo_id?: string }) => client.get<any[]>("/v1/supermer/equipment/schedules", params),
      create: (data: any) => client.post<any>("/v1/supermer/equipment/schedules", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/equipment/schedules/${id}`, data),
      delete: (id: string) => client.delete(`/v1/supermer/equipment/schedules/${id}`),
    },
    workOrders: {
      list: (params?: { estado?: string; equipo_id?: string }) => client.get<any[]>("/v1/supermer/equipment/work-orders", params),
      get: (id: string) => client.get<any>(`/v1/supermer/equipment/work-orders/${id}`),
      create: (data: any) => client.post<any>("/v1/supermer/equipment/work-orders", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/equipment/work-orders/${id}`, data),
      start: (id: string) => client.post<any>(`/v1/supermer/equipment/work-orders/${id}/start`),
      complete: (id: string, data: any) => client.post<any>(`/v1/supermer/equipment/work-orders/${id}/complete`, data),
    },
    alerts: {
      list: (params?: { resuelta?: boolean }) => client.get<any[]>("/v1/supermer/equipment/alerts", params),
      resolve: (alertId: string) => client.post<any>(`/v1/supermer/equipment/alerts/${alertId}/resolve`),
    },
    checkAlerts: () => client.post<any[]>("/v1/supermer/equipment/check-alerts"),
    dashboard: () => client.get<any>("/v1/supermer/equipment/dashboard"),
  },

  // ===== FASE 2 SUPERMER — DSD Receiving =====
  dsd: {
    schedules: {
      list: (params?: { fecha?: string; proveedor_id?: string }) => client.get<any[]>("/v1/supermer/dsd/schedules", params),
      get: (id: string) => client.get<any>(`/v1/supermer/dsd/schedules/${id}`),
      create: (data: any) => client.post<any>("/v1/supermer/dsd/schedules", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/dsd/schedules/${id}`, data),
    },
    receivings: {
      list: (params?: { fecha?: string; estado?: string }) => client.get<any[]>("/v1/supermer/dsd/receivings", params),
      get: (id: string) => client.get<any>(`/v1/supermer/dsd/receivings/${id}`),
      create: (data: any) => client.post<any>("/v1/supermer/dsd/receivings", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/dsd/receivings/${id}`, data),
      items: {
        list: (receivingId: string) => client.get<any[]>(`/v1/supermer/dsd/receivings/${receivingId}/items`),
        create: (receivingId: string, data: any) => client.post<any>(`/v1/supermer/dsd/receivings/${receivingId}/items`, data),
        batchCreate: (receivingId: string, data: any[]) => client.post<any[]>(`/v1/supermer/dsd/receivings/${receivingId}/items/batch`, data),
      },
      rejections: {
        list: (receivingId: string) => client.get<any[]>(`/v1/supermer/dsd/receivings/${receivingId}/rejections`),
        create: (receivingId: string, data: any) => client.post<any>(`/v1/supermer/dsd/receivings/${receivingId}/rejections`, data),
      },
    },
    dashboard: () => client.get<any>("/v1/supermer/dsd/dashboard"),
  },

  // ===== PORTAL DE PROVEEDORES (ADMIN & AUTOSERVICIO) =====
  supplierPortal: {
    admin: {
      users: {
        list: () => client.get<any[]>("/v1/supplier-portal/admin/users"),
        create: (data: any) => client.post<any>("/v1/supplier-portal/admin/users", data),
        toggle: (userId: string) => client.put<any>(`/v1/supplier-portal/admin/users/${userId}/toggle`, {}),
      },
      documents: {
        list: (params?: { tipo?: string }) => client.get<any[]>("/v1/supplier-portal/admin/documents", params),
      },
    },
  },

  // ===== FASE 2 SUPERMER — Auto Replenishment =====
  replenishment: {
    rules: {
      list: (params?: { activa?: boolean; producto_id?: string }) => client.get<any[]>("/v1/supermer/replenishment/rules", params),
      get: (id: string) => client.get<any>(`/v1/supermer/replenishment/rules/${id}`),
      create: (data: any) => client.post<any>("/v1/supermer/replenishment/rules", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/replenishment/rules/${id}`, data),
    },
    suggestions: {
      list: (params?: { estado?: string }) => client.get<any[]>("/v1/supermer/replenishment/suggestions", params),
      review: (id: string, data: any) => client.post<any>(`/v1/supermer/replenishment/suggestions/${id}/review`, data),
    },
    generate: (data?: any) => client.post<any[]>("/v1/supermer/replenishment/generate", data || {}),
    crossdock: {
      list: (params?: { fecha?: string; estado?: string }) => client.get<any[]>("/v1/supermer/crossdock/orders", params),
      create: (data: any) => client.post<any>("/v1/supermer/crossdock/orders", data),
      complete: (id: string) => client.post<any>(`/v1/supermer/crossdock/orders/${id}/complete`),
    },
    dashboard: () => client.get<any>("/v1/supermer/replenishment/dashboard"),
  },

  // ===== FASE 2 SUPERMER — Supplier Returns =====
  supplierReturns: {
    list: (params?: { estado?: string; proveedor_id?: string }) => client.get<any[]>("/v1/supermer/returns", params),
    get: (id: string) => client.get<any>(`/v1/supermer/returns/${id}`),
    create: (data: any) => client.post<any>("/v1/supermer/returns", data),
    update: (id: string, data: any) => client.put<any>(`/v1/supermer/returns/${id}`, data),
    authorize: (id: string) => client.post<any>(`/v1/supermer/returns/${id}/authorize`),
    complete: (id: string) => client.post<any>(`/v1/supermer/returns/${id}/complete`),
    cancel: (id: string) => client.post<any>(`/v1/supermer/returns/${id}/cancel`),
    archive: (id: string) => client.post<any>(`/v1/supermer/returns/${id}/archive`),
    addCreditNote: (returnId: string, data: { numero: string; timbrado: string; monto: number; fecha?: string; cdc?: string; motivo?: string; observaciones?: string; monto_perdida?: number }) =>
      client.post<any>(`/v1/supermer/returns/${returnId}/credit-note`, data),
    items: {
      create: (returnId: string, data: any) => client.post<any>(`/v1/supermer/returns/${returnId}/items`, data),
    },
    authorizations: {
      list: (returnId: string) => client.get<any[]>(`/v1/supermer/returns/${returnId}/authorizations`),
      create: (returnId: string, data: any) => client.post<any>(`/v1/supermer/returns/${returnId}/authorizations`, data),
    },
    dashboard: () => client.get<any>("/v1/supermer/returns/dashboard"),
  },

  // ===== FASE 2 SUPERMER — Backhaul =====
  backhaul: {
    list: (params?: { estado?: string }) => client.get<any[]>("/v1/supermer/backhauls", params),
    get: (id: string) => client.get<any>(`/v1/supermer/backhauls/${id}`),
    create: (data: any) => client.post<any>("/v1/supermer/backhauls", data),
    update: (id: string, data: any) => client.put<any>(`/v1/supermer/backhauls/${id}`, data),
  },

  // ===== FASE 3 SUPERMER — Pricing Multicanal =====
  pricing: {
    zones: {
      list: (params?: { activa?: boolean }) => client.get<any[]>("/v1/supermer/price-zones", params),
      create: (data: any) => client.post<any>("/v1/supermer/price-zones", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/price-zones/${id}`, data),
    },
    competitorPrices: {
      list: (params?: { producto_id?: string; competidor?: string }) => client.get<any[]>("/v1/supermer/competitor-prices", params),
      create: (data: any) => client.post<any>("/v1/supermer/competitor-prices", data),
      latest: (productoId: string) => client.get<any[]>(`/v1/supermer/competitor-prices/${productoId}/latest`),
    },
    auditLogs: {
      list: (params?: { producto_id?: string; estado?: string }) => client.get<any[]>("/v1/supermer/price-audit-logs", params),
      create: (data: any) => client.post<any>("/v1/supermer/price-audit-logs", data),
      approve: (logId: string) => client.post<any>(`/v1/supermer/price-audit-logs/${logId}/approve`),
    },
    psychologicalRules: {
      list: (params?: { activa?: boolean }) => client.get<any[]>("/v1/supermer/psychological-rules", params),
      create: (data: any) => client.post<any>("/v1/supermer/psychological-rules", data),
      applyToProduct: (productoId: string, ruleId: string) => client.post<any>(`/v1/supermer/psychological-rules/apply/${productoId}?rule_id=${ruleId}`),
    },
    dashboard: () => client.get<any>("/v1/supermer/pricing/dashboard"),
  },

  // ===== FASE 3 SUPERMER — ESL =====
  esl: {
    zones: {
      list: () => client.get<any[]>("/v1/supermer/esl/zones"),
      create: (data: any) => client.post<any>("/v1/supermer/esl/zones", data),
    },
    devices: {
      list: (params?: { zona_id?: string; estado?: string }) => client.get<any[]>("/v1/supermer/esl/devices", params),
      create: (data: any) => client.post<any>("/v1/supermer/esl/devices", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/esl/devices/${id}`, data),
    },
    syncs: {
      create: (data: any) => client.post<any>("/v1/supermer/esl/sync", data),
      confirm: (syncId: string) => client.post<any>(`/v1/supermer/esl/sync/${syncId}/confirm`),
      list: (params?: { estado?: string }) => client.get<any[]>("/v1/supermer/esl/syncs", params),
    },
    dashboard: () => client.get<any>("/v1/supermer/esl/dashboard"),
  },

  // ===== FASE 3 SUPERMER — Promociones =====
  promos: {
    list: (params?: { tipo?: string; estado?: string; desde?: string; hasta?: string }) => client.get<any[]>("/v1/supermer/promos", params),
    create: (data: any) => client.post<any>("/v1/supermer/promos", data),
    update: (id: string, data: any) => client.put<any>(`/v1/supermer/promos/${id}`, data),
    budgets: {
      list: (promoId: string) => client.get<any[]>(`/v1/supermer/promos/${promoId}/budgets`),
      create: (data: any) => client.post<any>("/v1/supermer/promos/budgets", data),
    },
    effectiveness: {
      list: (params?: { promo_id?: string }) => client.get<any[]>("/v1/supermer/promos/effectiveness", params),
      create: (data: any) => client.post<any>("/v1/supermer/promos/effectiveness", data),
    },
    dashboard: () => client.get<any>("/v1/supermer/promos/dashboard"),
  },

  // ===== Customer 360 Analytics =====
  customer360: {
    getDashboard: (companyId: string) => client.get<any>("/v1/customer360/dashboard", { company_id: companyId }),
    getProfile: (customerId: string) => client.get<any>(`/v1/customer360/profile/${customerId}`),
    computeBasket: (companyId: string, customerId: string) => client.post<any>(`/v1/customer360/basket/compute/${customerId}`, { company_id: companyId }),
    getBasket: (companyId: string, customerId: string) => client.get<any>(`/v1/customer360/basket/${customerId}`, { company_id: companyId }),
    computePenetration: (companyId: string, customerId: string) => client.post<any>(`/v1/customer360/penetration/compute/${customerId}`, { company_id: companyId }),
    getPenetration: (companyId: string, customerId: string) => client.get<any[]>(`/v1/customer360/penetration/${customerId}`, { company_id: companyId }),
    predictChurn: (companyId: string, customerId: string) => client.post<any>(`/v1/customer360/churn/predict/${customerId}`, { company_id: companyId }),
    getChurn: (companyId: string, customerId: string) => client.get<any>(`/v1/customer360/churn/${customerId}`, { company_id: companyId }),
    listHighRiskChurn: (companyId: string, minScore?: number, limit?: number) => client.get<any[]>("/v1/customer360/churn/high-risk", { company_id: companyId, min_score: minScore, limit }),
    computeLifecycle: (companyId: string, customerId: string) => client.post<any>(`/v1/customer360/lifecycle/compute/${customerId}`, { company_id: companyId }),
    getLifecycle: (companyId: string, customerId: string) => client.get<any>(`/v1/customer360/lifecycle/${customerId}`, { company_id: companyId }),
    listRecovery: (companyId: string, status?: string, limit?: number) => client.get<any[]>("/v1/customer360/recovery", { company_id: companyId, status, limit }),
    notifyRecovery: (companyId: string, campaignId: string) => client.post<any>(`/v1/customer360/recovery/${campaignId}/notify`, { company_id: companyId }),
    redeemRecovery: (companyId: string, campaignId: string, data: any) => client.post<any>(`/v1/customer360/recovery/${campaignId}/redeem`, { ...data, company_id: companyId }),
    bulkCompute: (companyId: string) => client.post<any>("/v1/customer360/bulk-compute", { company_id: companyId }),
    verifyWhatsApp: (limit = 150, offset = 0) => client.post<{ verificados: number; activos: number; inactivos_descartados: number; lote_consultado: number }>(`/v1/customer360/verify-whatsapp?limit=${limit}&offset=${offset}`, {}),
    getArchetypes: () => client.get<{ archetypes: string[] }>("/v1/customer360/archetypes"),
    createArchetype: (nombre: string) => client.post<{ nombre: string; archetypes: string[] }>("/v1/customer360/archetypes", { nombre }),
    reanalyzeBatch: (limit = 20, onlyUndefined = true) => client.post<{ processed: number; errors: number; requested: number }>("/v1/customer360/reanalyze-batch", { limit, only_undefined: onlyUndefined }),
    reanalyzeProfile: (customerId: string) => client.post<any>(`/v1/customer360/profile/${customerId}/reanalyze`),
    updateTags: (customerId: string, tags: string[]) => client.patch<any>(`/v1/customer360/customers/${customerId}/tags`, { tags }),
    updateArchetype: (customerId: string, arquetipo: string) => client.patch<any>(`/v1/customer360/customers/${customerId}/archetype`, { arquetipo }),
    createOffer: (data: any) => client.post<any>("/v1/customer360/offers/create", data),
    checkProductPromo: (productId: string, proposedPrice?: number) =>
      client.get<any>(`/v1/customer360/products/${productId}/promo-check`, proposedPrice != null ? { proposed_price: proposedPrice } : undefined),
    getOffersAudit: (params?: { estado?: string; search?: string; limit?: number }) =>
      client.get<{ summary: { total: number; vigentes: number; canjeadas: number; vencidas: number }; items: any[] }>("/v1/customer360/offers/audit", params),
    getCustomerOffers: (customerId: string) => client.get<any[]>(`/v1/customer360/customers/${customerId}/offers`),
  },

  // ===== Scan&Go =====
  scanandgo: {
    getDashboard: (companyId: string) => client.get<any>("/v1/scanandgo/dashboard", { company_id: companyId }),
    createSession: (data?: any) => client.post<any>("/v1/scanandgo/sessions", data || {}),
    getActiveSession: () => client.get<any>("/v1/scanandgo/sessions/active"),
    getSession: (id: string) => client.get<any>(`/v1/scanandgo/sessions/${id}`),
    listSessions: (params?: { status?: string; limit?: number; offset?: number }) => client.get<any[]>("/v1/scanandgo/sessions", params as any),
    addItem: (data: any) => client.post<any>("/v1/scanandgo/items", data),
    removeItem: (sessionId: string, itemId: string) => client.delete<any>(`/v1/scanandgo/items/${sessionId}/${itemId}`),
    processPayment: (data: any) => client.post<any>("/v1/scanandgo/payments", data),
    listPendingAudits: (limit?: number) => client.get<any[]>("/v1/scanandgo/audits/pending", { limit }),
    getAudit: (id: string) => client.get<any>(`/v1/scanandgo/audits/${id}`),
    checkAudit: (data: any) => client.post<any>("/v1/scanandgo/audits/check", data),
    resolveAudit: (data: any) => client.post<any>("/v1/scanandgo/audits/resolve", data),
    lookupProduct: (barcode: string) => client.get<any>(`/v1/scanandgo/products/lookup/${encodeURIComponent(barcode)}`),
    sendDigitalTicket: (data: any) => client.post<any>("/v1/scanandgo/digital-ticket", data),
  },

  // ===== FASE 3 SUPERMER — Dynamic Markdown =====
  dynamicMarkdown: {
    rules: {
      list: (params?: { activa?: boolean }) => client.get<any[]>("/v1/supermer/dynamic-markdown/rules", params),
      create: (data: any) => client.post<any>("/v1/supermer/dynamic-markdown/rules", data),
      update: (id: string, data: any) => client.put<any>(`/v1/supermer/dynamic-markdown/rules/${id}`, data),
    },
    recommendations: {
      list: (params?: { aplicada?: boolean; solo_urgentes?: boolean }) => client.get<any[]>("/v1/supermer/dynamic-markdown/recommendations", params),
    },
    generate: (data?: any) => client.post<any[]>("/v1/supermer/dynamic-markdown/generate", data || {}),
    apply: (data: any) => client.post<any[]>("/v1/supermer/dynamic-markdown/apply", data),
    dashboard: () => client.get<any>("/v1/supermer/dynamic-markdown/dashboard"),
  },

  // ===== Gestión de Turnos =====
  schedule: {
    listTemplates: (companyId: string, params?: { area?: string; activo?: boolean }) =>
      client.get<any[]>("/v1/schedule/templates", { company_id: companyId, ...params }),
    createTemplate: (data: any) => client.post<any>("/v1/schedule/templates", data),
    updateTemplate: (id: string, data: any) => client.put<any>(`/v1/schedule/templates/${id}`, data),
    listPlans: (companyId: string, params?: { area?: string; fecha?: string; employee_id?: string; status?: string; limit?: number; offset?: number }) =>
      client.get<any[]>("/v1/schedule/plans", { company_id: companyId, ...params }),
    createPlan: (data: any) => client.post<any>("/v1/schedule/plans", data),
    updatePlanStatus: (id: string, status: string) => client.patch<any>(`/v1/schedule/plans/${id}/status`, { status }),
    generateWeekly: (data: any) => client.post<any>("/v1/schedule/plans/generate-weekly", data),
    clockInOut: (data: any) => client.post<any>("/v1/schedule/clock", data),
    getTodayEntries: (companyId: string, employeeId: string) =>
      client.get<any[]>(`/v1/schedule/clock/today/${employeeId}`, { company_id: companyId }),
    listSwaps: (companyId: string, params?: { status?: string; limit?: number }) =>
      client.get<any[]>("/v1/schedule/swaps", { company_id: companyId, ...params }),
    requestSwap: (data: any) => client.post<any>("/v1/schedule/swaps", data),
    approveSwap: (id: string, data: any) => client.post<any>(`/v1/schedule/swaps/${id}/approve`, data),
    getCostConfigs: (companyId: string) => client.get<any[]>("/v1/schedule/cost-configs", { company_id: companyId }),
    updateCostConfig: (id: string, data: any) => client.put<any>(`/v1/schedule/cost-configs/${id}`, data),
    getDashboard: (companyId: string, fecha_desde: string, fecha_hasta: string) =>
      client.get<any>("/v1/schedule/dashboard", { company_id: companyId, fecha_desde, fecha_hasta }),
    getHoursSummary: (companyId: string, fecha_desde: string, fecha_hasta: string) =>
      client.get<any>("/v1/schedule/hours-summary", { company_id: companyId, fecha_desde, fecha_hasta }),
  },

  // ===== Productividad Laboral por Área =====
  productividad: {
    createRecord: (data: any) => client.post<any>("/v1/productividad/records", data),
    listRecords: (companyId: string, params?: { area?: string; employee_id?: string; fecha_desde?: string; fecha_hasta?: string; limit?: number; offset?: number }) =>
      client.get<any[]>("/v1/productividad/records", { company_id: companyId, ...params }),
    setTarget: (data: any) => client.post<any>("/v1/productividad/targets", data),
    listTargets: (companyId: string, params?: { area?: string }) =>
      client.get<any[]>("/v1/productividad/targets", { company_id: companyId, ...params }),
    computeEfficiency: (data: any) => client.post<any>("/v1/productividad/efficiency/compute", data),
    computeAllEfficiencies: (data: any) => client.post<any[]>("/v1/productividad/efficiency/compute-all", data),
    getRanking: (companyId: string, params?: { area?: string; limit?: number; order_by?: string }) =>
      client.get<any[]>("/v1/productividad/efficiency/ranking", { company_id: companyId, ...params }),
    getAreaMetrics: (companyId: string, fecha_desde: string, fecha_hasta: string) =>
      client.get<any[]>("/v1/productividad/area-metrics", { company_id: companyId, fecha_desde, fecha_hasta }),
    getWeeklyTrends: (companyId: string, weeks?: number) =>
      client.get<any[]>("/v1/productividad/weekly-trends", { company_id: companyId, weeks }),
    getDashboard: (companyId: string, fecha_desde: string, fecha_hasta: string) =>
      client.get<any>("/v1/productividad/dashboard", { company_id: companyId, fecha_desde, fecha_hasta }),
  },

  // ===== Capacitación & Onboarding Digital =====
  capacitacion: {
    ensurePreloaded: () => client.post<any>("/v1/capacitacion/ensure-preloaded"),
    listCourses: (companyId: string, params?: { category?: string; area?: string; position?: string; include_preloaded?: boolean; limit?: number }) =>
      client.get<any[]>("/v1/capacitacion/courses", { company_id: companyId, ...params }),
    getCourse: (companyId: string, courseId: string) =>
      client.get<any>(`/v1/capacitacion/courses/${courseId}`, { company_id: companyId }),
    createCourse: (data: any) => client.post<any>("/v1/capacitacion/courses", data),
    addModule: (courseId: string, data: any) => client.post<any>(`/v1/capacitacion/courses/${courseId}/modules`, data),
    assignCourse: (data: any) => client.post<any>("/v1/capacitacion/assign", data),
    bulkAssign: (data: any) => client.post<any[]>("/v1/capacitacion/bulk-assign", data),
    listAssignments: (companyId: string, params?: { employee_id?: string; course_id?: string; status?: string; limit?: number; offset?: number }) =>
      client.get<any[]>("/v1/capacitacion/assignments", { company_id: companyId, ...params }),
    getProgress: (companyId: string, assignmentId: string) =>
      client.get<any>(`/v1/capacitacion/assignments/${assignmentId}/progress`, { company_id: companyId }),
    updateModuleProgress: (assignmentId: string, moduleId: string, data: any) =>
      client.patch<any>(`/v1/capacitacion/assignments/${assignmentId}/modules/${moduleId}`, data),
    listCertificates: (companyId: string, params?: { employee_id?: string; is_valid?: boolean; limit?: number }) =>
      client.get<any[]>("/v1/capacitacion/certificates", { company_id: companyId, ...params }),
    recertify: (companyId: string, certificateId: string) =>
      client.post<any>(`/v1/capacitacion/certificates/${certificateId}/recertify`, { company_id: companyId }),
    getDashboard: (companyId: string) =>
      client.get<any>("/v1/capacitacion/dashboard", { company_id: companyId }),
  },

  // ===== PyG Diario por Departamento =====
  pygDiario: {
    compute: (data: any) => client.post<any[]>("/v1/pyg-diario/compute", data),
    listEntries: (companyId: string, fecha_desde: string, fecha_hasta: string, department?: string) =>
      client.get<any[]>("/v1/pyg-diario/entries", { company_id: companyId, fecha_desde, fecha_hasta, department }),
    createEntry: (data: any) => client.post<any>("/v1/pyg-diario/entries", data),
    addAdjustment: (data: any) => client.post<any>("/v1/pyg-diario/adjustments", data),
    listAdjustments: (companyId: string, pnl_id?: string) =>
      client.get<any[]>("/v1/pyg-diario/adjustments", { company_id: companyId, pnl_id }),
    setBudget: (data: any) => client.post<any>("/v1/pyg-diario/budgets", data),
    listBudgets: (companyId: string, department?: string) =>
      client.get<any[]>("/v1/pyg-diario/budgets", { company_id: companyId, department }),
    getDashboard: (companyId: string, fecha: string) =>
      client.get<any>("/v1/pyg-diario/dashboard", { company_id: companyId, fecha }),
  },

  // ===== Shrinkage Analysis =====
  shrinkage: {
    listRecords: (companyId: string, fecha_desde: string, fecha_hasta: string, category?: string) =>
      client.get<any[]>("/v1/shrinkage/records", { company_id: companyId, fecha_desde, fecha_hasta, category }),
    listAlerts: (companyId: string, params?: { category?: string; is_resolved?: boolean; min_severity?: string }) =>
      client.get<any[]>("/v1/shrinkage/alerts", { company_id: companyId, ...params }),
    resolveAlert: (companyId: string, alertId: string) =>
      client.post<any>(`/v1/shrinkage/alerts/${alertId}/resolve`, { resolved_by: companyId }),
    listRecommendations: (companyId: string, params?: { category?: string; is_applied?: boolean }) =>
      client.get<any[]>("/v1/shrinkage/recommendations", { company_id: companyId, ...params }),
    applyRecommendation: (companyId: string, recId: string) =>
      client.post<any>(`/v1/shrinkage/recommendations/${recId}/apply`),
    getDashboard: (companyId: string, fecha: string) =>
      client.get<any>("/v1/shrinkage/dashboard", { company_id: companyId, fecha }),
  },

  // ===== Forecasting Avanzado =====
  forecastAvanzado: {
    calibrate: (data: any) => client.post<any>("/v1/forecast-avanzado/calibrate", data),
    generateForecast: (data: any) => client.post<any>("/v1/forecast-avanzado/forecast", data),
    listHolidays: (companyId: string, params?: { year?: number; category?: string }) =>
      client.get<any[]>("/v1/forecast-avanzado/holidays", { company_id: companyId, ...params }),
    createHoliday: (data: any) => client.post<any>("/v1/forecast-avanzado/holidays", data),
    listFactors: (companyId: string, params?: { factor_type?: string; fecha_desde?: string; fecha_hasta?: string }) =>
      client.get<any[]>("/v1/forecast-avanzado/factors", { company_id: companyId, ...params }),
    createFactor: (data: any) => client.post<any>("/v1/forecast-avanzado/factors", data),
    listConfigs: (companyId: string) => client.get<any[]>("/v1/forecast-avanzado/configs", { company_id: companyId }),
    getDashboard: (companyId: string) => client.get<any>("/v1/forecast-avanzado/dashboard", { company_id: companyId }),
  },

  // ===== Store Benchmarking =====
  benchmarking: {
    listConfigs: (companyId: string) =>
      client.get<any[]>("/v1/benchmarking/configs", { company_id: companyId }),
    upsertConfig: (data: any) => client.post<any>("/v1/benchmarking/configs", data),
    deleteConfig: (configId: string) => client.delete<any>(`/v1/benchmarking/configs/${configId}`),
    listRegions: (companyId: string) =>
      client.get<any[]>("/v1/benchmarking/regions", { company_id: companyId }),
    createRegion: (data: any) => client.post<any>("/v1/benchmarking/regions", data),
    updateRegion: (regionId: string, data: any) => client.put<any>(`/v1/benchmarking/regions/${regionId}`, data),
    deleteRegion: (regionId: string) => client.delete<any>(`/v1/benchmarking/regions/${regionId}`),
    listRecords: (companyId: string, params?: { branch_id?: string; period_type?: string; limit?: number; offset?: number }) =>
      client.get<any[]>("/v1/benchmarking/records", { company_id: companyId, ...params }),
    createRecord: (data: any) => client.post<any>("/v1/benchmarking/records", data),
    updateRecord: (recordId: string, data: any) => client.put<any>(`/v1/benchmarking/records/${recordId}`, data),
    deleteRecord: (recordId: string) => client.delete<any>(`/v1/benchmarking/records/${recordId}`),
    getRankings: (companyId: string, params?: { period_start?: string; period_type?: string }) =>
      client.get<any>("/v1/benchmarking/rankings", { company_id: companyId, ...params }),
    getScores: (companyId: string, params?: { period_start?: string; period_type?: string }) =>
      client.get<any>("/v1/benchmarking/scores", { company_id: companyId, ...params }),
    getDashboard: (companyId: string, period_type?: string) =>
      client.get<any>("/v1/benchmarking/dashboard", { company_id: companyId, period_type }),
    getComparison: (companyId: string, params?: { period_start?: string; period_type?: string }) =>
      client.get<any[]>("/v1/benchmarking/comparison", { company_id: companyId, ...params }),
    getScoresHistory: (companyId: string, branchId: string, period_type?: string, limit?: number) =>
      client.get<any[]>(`/v1/benchmarking/scores/${branchId}/history`, { company_id: companyId, period_type, limit }),
  },
  // ===== E-commerce Supermercado =====
  ecommerceSm: {
    catalog: {
      list: (companyId: string, params?: { branch_id?: string; category?: string; search?: string; limit?: number; offset?: number }) =>
        client.get<any[]>("/v1/ecommerce-sm/catalog", { company_id: companyId, ...params }),
      upsert: (data: any) => client.post<any>("/v1/ecommerce-sm/catalog", data),
      update: (productId: string, data: any) => client.put<any>(`/v1/ecommerce-sm/catalog/${productId}`, data),
    },
    orders: {
      create: (data: any) => client.post<any>("/v1/ecommerce-sm/orders", data),
      list: (companyId: string, params?: { status?: string; order_type?: string; branch_id?: string; limit?: number; offset?: number }) =>
        client.get<any[]>("/v1/ecommerce-sm/orders", { company_id: companyId, ...params }),
      get: (orderId: string) => client.get<any>(`/v1/ecommerce-sm/orders/${orderId}`),
      updateStatus: (orderId: string, data: any) => client.patch<any>(`/v1/ecommerce-sm/orders/${orderId}/status`, data),
    },
    pickupSlots: {
      list: (companyId: string, params?: { branch_id?: string; slot_date?: string }) =>
        client.get<any[]>("/v1/ecommerce-sm/pickup-slots", { company_id: companyId, ...params }),
      create: (data: any) => client.post<any>("/v1/ecommerce-sm/pickup-slots", data),
    },
    deliveryZones: {
      list: (companyId: string) => client.get<any[]>("/v1/ecommerce-sm/delivery-zones", { company_id: companyId }),
      create: (data: any) => client.post<any>("/v1/ecommerce-sm/delivery-zones", data),
      calculateShipping: (data: any) => client.post<any>("/v1/ecommerce-sm/delivery-zones/calculate-shipping", data),
    },
    deliverySlots: {
      list: (companyId: string, params?: { zone_id?: string; slot_date?: string }) =>
        client.get<any[]>("/v1/ecommerce-sm/delivery-slots", { company_id: companyId, ...params }),
      create: (data: any) => client.post<any>("/v1/ecommerce-sm/delivery-slots", data),
    },
    slots: {
      bulkGenerate: (data: any) => client.post<any>("/v1/ecommerce-sm/slots/bulk-generate", data),
    },
    picking: {
      generate: (orderId: string) => client.post<any>(`/v1/ecommerce-sm/picking/generate/${orderId}`),
      list: (companyId: string, params?: { status?: string; branch_id?: string; limit?: number; offset?: number }) =>
        client.get<any[]>("/v1/ecommerce-sm/picking", { company_id: companyId, ...params }),
      get: (pickingListId: string) => client.get<any>(`/v1/ecommerce-sm/picking/${pickingListId}`),
      assign: (pickingListId: string, data: any) => client.post<any>(`/v1/ecommerce-sm/picking/${pickingListId}/assign`, data),
      scan: (data: any) => client.post<any>("/v1/ecommerce-sm/picking/scan", data),
    },
    payments: {
      record: (data: any) => client.post<any>("/v1/ecommerce-sm/payments", data),
    },
    getDashboard: (companyId: string) => client.get<any>("/v1/ecommerce-sm/dashboard", { company_id: companyId }),
  },
  // ===== Delivery App Integrations =====
  deliveryIntegrations: {
    getDashboard: (companyId?: string) => client.get<any>("/v1/delivery-integrations/dashboard", { company_id: companyId }),
    config: {
      list: (companyId?: string) => client.get<any[]>("/v1/delivery-integrations/config", { company_id: companyId }),
      get: (platform: string) => client.get<any>(`/v1/delivery-integrations/config/${platform}`),
      upsert: (platform: string, data: any) => client.put<any>(`/v1/delivery-integrations/config/${platform}`, data),
      update: (platform: string, data: any) => client.patch<any>(`/v1/delivery-integrations/config/${platform}`, data),
    },
    orders: {
      list: (companyId?: string, params?: { platform?: string; status?: string; limit?: number; offset?: number }) =>
        client.get<any[]>("/v1/delivery-integrations/orders", { company_id: companyId, ...params }),
      get: (orderId: string) => client.get<any>(`/v1/delivery-integrations/orders/${orderId}`),
      updateStatus: (orderId: string, data: any) => client.patch<any>(`/v1/delivery-integrations/orders/${orderId}/status`, data),
    },
    sync: {
      trigger: (platform: string, syncType?: string) => client.post<any>(`/v1/delivery-integrations/sync-menu/${platform}?sync_type=${syncType || "full"}`),
      list: (companyId?: string, params?: { platform?: string; limit?: number }) =>
        client.get<any[]>("/v1/delivery-integrations/menu-syncs", { company_id: companyId, ...params }),
    },
    logs: {
      list: (companyId?: string, params?: { platform?: string; event_type?: string; limit?: number; offset?: number }) =>
        client.get<any[]>("/v1/delivery-integrations/logs", { company_id: companyId, ...params }),
    },
    webhook: {
      send: (platform: string, data: any) => client.post<any>(`/v1/delivery-integrations/webhook/${platform}`, data),
    },
  },
  // ===== Suscripciones & Órdenes Recurrentes =====
  suscripciones: {
    getDashboard: (companyId?: string) => client.get<any>("/v1/suscripciones/dashboard", { company_id: companyId }),
    plans: {
      list: (companyId?: string, params?: { status?: string; customer_id?: string; limit?: number; offset?: number }) =>
        client.get<any[]>("/v1/suscripciones/plans", { company_id: companyId, ...params }),
      create: (data: any) => client.post<any>("/v1/suscripciones/plans", data),
      get: (planId: string) => client.get<any>(`/v1/suscripciones/plans/${planId}`),
      update: (planId: string, data: any) => client.put<any>(`/v1/suscripciones/plans/${planId}`, data),
      delete: (planId: string) => client.delete<any>(`/v1/suscripciones/plans/${planId}`),
      skip: (planId: string) => client.post<any>(`/v1/suscripciones/plans/${planId}/skip`),
      pause: (planId: string, reason?: string) => client.post<any>(`/v1/suscripciones/plans/${planId}/pause${reason ? `?reason=${reason}` : ""}`),
      resume: (planId: string) => client.post<any>(`/v1/suscripciones/plans/${planId}/resume`),
      generateOrder: (planId: string) => client.post<any>(`/v1/suscripciones/plans/${planId}/generate-order`),
    },
    generatedOrders: {
      list: (companyId?: string, params?: { plan_id?: string; status?: string; limit?: number; offset?: number }) =>
        client.get<any[]>("/v1/suscripciones/generated-orders", { company_id: companyId, ...params }),
    },
    generateDue: (companyId?: string) => client.post<any>("/v1/suscripciones/generate-due", { company_id: companyId }),
    availableProducts: (companyId?: string) => client.get<any[]>("/v1/suscripciones/available-products", { company_id: companyId }),
  },
  retail: {
    getDashboard: (branchId?: string) => client.get<any>("/v1/retail/dashboard", branchId ? { branch_id: branchId } : undefined),
    getKpi: (periodo: "dia" | "semana" | "mes", branchId?: string) => client.get<any>(`/v1/retail/kpi/${periodo}`, branchId ? { branch_id: branchId } : undefined),
    getHeatmap: (branchId?: string, dias = 7) => client.get<any>("/v1/retail/heatmap", { branch_id: branchId, dias }),
    storeConfig: {
      get: (branchId: string) => client.get<any>(`/v1/retail/store-config/${branchId}`),
      upsert: (data: any) => client.post<any>("/v1/retail/store-config", data),
    },
    coupons: {
      list: (estado?: string) => client.get<any[]>("/v1/retail/coupons", estado ? { estado } : undefined),
      create: (data: any) => client.post<any>("/v1/retail/coupons", data),
      get: (couponId: string) => client.get<any>(`/v1/retail/coupons/${couponId}`),
      update: (couponId: string, data: any) => client.patch<any>(`/v1/retail/coupons/${couponId}`, data),
      delete: (couponId: string) => client.delete<any>(`/v1/retail/coupons/${couponId}`),
      validate: (data: any) => client.post<any>("/v1/retail/coupons/validate", data),
      redeem: (couponId: string, data: any) => client.post<any>(`/v1/retail/coupons/${couponId}/redeem`, data),
      stats: () => client.get<any>("/v1/retail/coupons-stats"),
    },
    calendar: {
      seedPy: () => client.post<any>("/v1/retail/calendar/seed-py", {}),
      events: {
        list: (year?: number) => client.get<any[]>("/v1/retail/calendar/events", year ? { year } : undefined),
        create: (data: any) => client.post<any>("/v1/retail/calendar/events", data),
        update: (eventId: string, data: any) => client.patch<any>(`/v1/retail/calendar/events/${eventId}`, data),
        suggest: (eventId: string) => client.get<any>(`/v1/retail/calendar/events/${eventId}/suggest`),
      },
      promos: {
        list: (eventId?: string, estado?: string) =>
          client.get<any[]>("/v1/retail/calendar/promos", { event_id: eventId, estado }),
        create: (data: any) => client.post<any>("/v1/retail/calendar/promos", data),
        update: (promoId: string, data: any) => client.patch<any>(`/v1/retail/calendar/promos/${promoId}`, data),
      },
    },
    pos: {
      openSession: (data: any) => client.post<any>("/v1/retail/pos/sessions/open", data),
      closeSession: (sessionId: string, data: any) => client.post<any>(`/v1/retail/pos/sessions/${sessionId}/close`, data),
      getActive: (branchId?: string) => client.get<any>("/v1/retail/pos/sessions/active", { branch_id: branchId }),
    },
    quickCustomer: {
      lookup: (data: any) => client.post<any>("/v1/retail/quick-customer/lookup", data),
    },
    storefront: {
      get: (branchId: string) => client.get<any>(`/v1/retail/storefront/${branchId}`),
      upsert: (data: any) => client.post<any>("/v1/retail/storefront", data),
      update: (storefrontId: string, data: any) => client.patch<any>(`/v1/retail/storefront/${storefrontId}`, data),
      publicBySlug: (slug: string) => client.get<any>(`/v1/retail/public/storefront/${slug}`),
    },
  },
  supplierKpis: {
    listPeriods: (supplierId: string) => client.get<any[]>(`/v1/supplier-kpis/periods?supplier_id=${supplierId}`),
    getSummary: (periodId: string, branchId?: string) => client.get<any>(`/v1/supplier-kpis/periods/${periodId}/summary`, { branch_id: branchId }),
    bulkUpdateIndicators: (periodId: string, data: any) => client.put<any>(`/v1/supplier-kpis/periods/${periodId}/indicators/bulk`, data),
  },
  supplierRebates: {
    getDashboard: (mes?: string, branchId?: string) => client.get<any>("/v1/supplier-kpis/dashboard", { mes, branch_id: branchId }),
  },
  cupones: {
    registrar: (data: any) => client.post<any>("/v1/cupones/registrar", data),
    registrarMultiple: (data: any) => client.post<any>("/v1/cupones/registrar-multiple", data),
    evaluarCarrito: (data: any) => client.post<any>("/v1/cupones/evaluar-carrito", data),
    listCampanas: (params?: any) => client.get<any[]>("/v1/cupones/campanas", params),
    getCampana: (id: string) => client.get<any>(`/v1/cupones/campanas/${id}`),
    createCampana: (data: any) => client.post<any>("/v1/cupones/campanas", data),
    updateCampana: (id: string, data: any) => client.put<any>(`/v1/cupones/campanas/${id}`, data),
    deleteCampana: (id: string) => client.delete<any>(`/v1/cupones/campanas/${id}`),
    tickets: (params?: any) => client.get<any[]>("/v1/cupones/tickets", params),
    listarTickets: (params?: any) => client.get<any[]>("/v1/cupones/tickets", params),
    clientes: (params?: any) => client.get<any[]>("/v1/cupones/clientes", params),
    listarClientes: (params?: any) => client.get<any[]>("/v1/cupones/clientes", params),
    lookupCliente: (doc: string) => client.get<any>(`/v1/cupones/clientes/${encodeURIComponent(doc)}`),
    buscarDocumento: (doc: string) => client.get<{ encontrado: boolean; origen?: string; documento: string; nombre?: string; telefono?: string; direccion?: string; barrio?: string; ciudad?: string }>(`/v1/cupones/buscar-documento/${encodeURIComponent(doc)}`),
    stats: (params?: any) => client.get<any>("/v1/cupones/stats", params),
    getConfig: () => client.get<any>("/v1/cupones/config"),
    updateConfig: (data: any) => client.put<any>("/v1/cupones/config", data),
    syncTicket: (id: string) => client.post<any>(`/v1/cupones/sync/${id}`),
    syncBatch: (data?: any) => client.post<any>("/v1/cupones/sync-batch", data || {}),
    getSyncBatchProgress: () => client.get<any>("/v1/cupones/sync-batch/progress"),
    analizarIA: (data: any) => client.post<any>("/v1/cupones/analisis-ia", data),
    generarCampana: (data: any) => client.post<any>("/v1/cupones/generar-campana", data),
  },
  posTerminals: {
    list: () => client.get<any[]>(`/v1/pos-terminals`, { company_id: COMPANY_ID }),
    getByHostname: (hostname: string) => client.get<any>(`/v1/pos-terminals/by-hostname/${encodeURIComponent(hostname)}`, { company_id: COMPANY_ID }),
    getByIp: (ip: string) => client.get<any>(`/v1/pos-terminals/by-ip/${encodeURIComponent(ip)}`, { company_id: COMPANY_ID }),
    detect: (params?: { hostname?: string; ip?: string }) => client.get<any>(`/v1/pos-terminals/detect`, { company_id: COMPANY_ID, ...params }),
    create: (data: any) => client.post<any>("/v1/pos-terminals", { company_id: COMPANY_ID, ...data }),
    update: (id: string, data: any) => client.put<any>(`/v1/pos-terminals/${id}`, data),
    delete: (id: string) => client.delete<void>(`/v1/pos-terminals/${id}`),
  },
  supervisorRequests: {
    list: (params?: any) => client.get<any[]>("/v1/supervisor-requests", { company_id: COMPANY_ID, ...params }),
    get: (id: string) => client.get<any>(`/v1/supervisor-requests/${id}`),
    create: (data: any) => client.post<any>("/v1/supervisor-requests", { company_id: COMPANY_ID, ...data }),
    resolve: (id: string, data?: any) => client.post<any>(`/v1/supervisor-requests/${id}/resolve`, data),
  },
  kiosk: {
    lookup: (code: string) => client.get<KioskProductLookup>("/v1/kiosk/lookup", { code, company_id: COMPANY_ID }),
    branding: () => client.get<{ nombre: string | null; logo_url: string | null; currencies: Record<string, any> }>("/v1/kiosk/branding", { company_id: COMPANY_ID }),
    banners: {
      active: () => client.get<KioskBanner[]>("/v1/kiosk/banners/active", { company_id: COMPANY_ID }),
      list: () => client.get<KioskBanner[]>("/v1/kiosk/banners"),
      create: (data: Partial<KioskBanner>) => client.post<KioskBanner>("/v1/kiosk/banners", data),
      update: (id: string, data: Partial<KioskBanner>) => client.patch<KioskBanner>(`/v1/kiosk/banners/${id}`, data),
      delete: (id: string) => client.delete<void>(`/v1/kiosk/banners/${id}`),
      uploadImage: (id: string, file: File) => {
        const fd = new FormData()
        fd.append("file", file)
        return requestMultipart<KioskBanner>(`/v1/kiosk/banners/${id}/image`, fd)
      },
    },
  },
  donaciones: {
    getCampanaActiva: (companyId?: string) => client.get<DonationCampaign>("/v1/donaciones/campana-activa", { company_id: companyId || COMPANY_ID }),
    updateCampana: (id: string, data: any) => client.put<DonationCampaign>(`/v1/donaciones/campana/${id}`, data),
    registrar: (data: any) => client.post<DonationRecord>("/v1/donaciones/registrar", data),
    getStats: (params?: any) => client.get<DonationStats>("/v1/donaciones/stats", { company_id: COMPANY_ID, ...params }),
    getRankingCajeros: (params?: any) => client.get<CajeroSolidarioRankingItem[]>("/v1/donaciones/ranking-cajeros", { company_id: COMPANY_ID, ...params }),
    getHistorial: (params?: any) => client.get<DonationRecord[]>("/v1/donaciones/historial", { company_id: COMPANY_ID, ...params }),
    getLiquidaciones: (companyId?: string) => client.get<DonationLiquidation[]>("/v1/donaciones/liquidaciones", { company_id: companyId || COMPANY_ID }),
    liquidar: (data: any) => client.post<DonationLiquidation>("/v1/donaciones/liquidar", data),
  },
  vouchers: {
    check: (barcodeOrNumber: string) => client.get<any>(`/vouchers/check/${encodeURIComponent(barcodeOrNumber)}`),
    redeem: (data: {
      codigo_barras: string
      sale_id?: string
      caja_session_id?: string
      caja_numero?: string
      usuario_id?: string
      beneficiario_nombre?: string
    }) => client.post<any>("/vouchers/redeem", data),
    seedUP: (data?: { total_vales?: number; monto_por_vale?: number; fecha_vencimiento?: string }) =>
      client.post<any>("/vouchers/seed-up", data || { total_vales: 75, monto_por_vale: 100000, fecha_vencimiento: "2026-12-31" }),
    listConvenios: () => client.get<any[]>("/vouchers/convenios"),
    summary: (convenio = "Universidad del Pacífico") =>
      client.get<any>(`/vouchers/summary?convenio=${encodeURIComponent(convenio)}`),
    linkInvoice: (data: { convenio_nombre: string; factura_numero: string }) =>
      client.post<any>("/vouchers/link-invoice", data),
    createBatch: (data: {
      convenio_nombre: string
      total_vales: number
      monto_por_vale: number
      fecha_vencimiento: string
      cliente_ruc?: string
      cliente_razon_social?: string
      factura_numero?: string
      prefijo_codigo?: string
    }) => client.post<any>("/vouchers/batch", data),
  },
}

export interface DonationCampaign {
  id: string
  company_id: string
  nombre: string
  ong_nombre: string
  ong_ruc?: string | null
  ong_web: string
  slogan?: string | null
  mensaje_ticket: string
  meta_recaudacion_pyg: number
  fecha_inicio: string
  fecha_fin?: string | null
  activa: boolean
  created_at: string
  updated_at?: string | null
}

export interface DonationRecord {
  id: string
  company_id: string
  branch_id?: string | null
  sale_id?: string | null
  session_id?: string | null
  user_id?: string | null
  cajero_nombre?: string | null
  campana_id: string
  monto_pyg: number
  monto_total_venta_pyg: number
  numero_comprobante?: string | null
  tipo_origen: string
  estado: string
  created_at: string
}

export interface DonationLiquidation {
  id: string
  company_id: string
  campana_id: string
  monto_total_pyg: number
  cantidad_donaciones: number
  fecha_desde: string
  fecha_hasta: string
  numero_acta: string
  entregado_por_nombre?: string | null
  recibido_por_nombre?: string | null
  recibido_por_ci?: string | null
  comprobante_transferencia?: string | null
  observaciones?: string | null
  estado: string
  created_at: string
}

export interface DonationStats {
  total_recaudado_pyg: number
  total_mes_pyg: number
  total_hoy_pyg: number
  total_liquidado_pyg: number
  total_pendiente_pyg: number
  cantidad_donaciones: number
  ticket_promedio_donacion: number
  meta_pyg: number
  progreso_meta_pct: number
  campana_activa?: DonationCampaign | null
}

export interface CajeroSolidarioRankingItem {
  user_id?: string | null
  cajero_nombre: string
  total_recaudado_pyg: number
  cantidad_donaciones: number
  total_ventas_atendidas: number
  tasa_adhesion_pct: number
}

export type CuponTicket = any
export type CuponCliente = any
export type CuponStats = any
export type SupplierKpiPeriod = any
export type SupplierKpiSummary = any
export type SupplierKpiIndicator = any

