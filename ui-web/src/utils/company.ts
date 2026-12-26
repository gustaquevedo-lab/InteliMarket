// Datos de la empresa del usuario (tabla companies). Unica fuente para lo que se
// imprime, exporta o envia: si falta un dato queda "" y la linea se omite.
import { useSyncExternalStore } from "react"
import { api, API_ORIGIN, COMPANY_ID } from "../api"

const KEY = "pos_company_data"
// Aparte: el POS y Ajustes reescriben KEY con la fila de companies tal cual.
const KEY_TIMBRADO = "empresa_timbrado"
const listeners = new Set<() => void>()
const notify = () => listeners.forEach((l) => l())

function leer(key = KEY): any {
  try { return JSON.parse(localStorage.getItem(key) || "{}") || {} } catch { return {} }
}

export async function loadEmpresa(): Promise<void> {
  try {
    const c: any = await api.companies.get(COMPANY_ID)
    if (!c) return
    const timbrados: any[] = await api.fiscal.timbrados.list(COMPANY_ID, "factura").catch(() => [])
    const numero = c.config?.timbrado_dnit || c.timbrado_numero
    const vigente = timbrados.find((t) => t.numero === String(numero)) || (numero ? undefined : timbrados[0])
    localStorage.setItem(KEY_TIMBRADO, JSON.stringify(vigente || {}))
    localStorage.setItem(KEY, JSON.stringify(c))
    notify()
  } catch { /* sin red: queda lo ultimo guardado */ }
}

export function getEmpresa() {
  const c = leer()
  const t = leer(KEY_TIMBRADO)
  const ruc: string = c.ruc || ""
  const vence: string = t.fecha_fin
    ? String(t.fecha_fin).slice(0, 10).split("-").reverse().join("/")
    : c.config?.receipt_template?.timbrado_vencimiento || ""
  return {
    nombre: (c.nombre_fantasia || c.razon_social || "") as string,
    razon: (c.razon_social || "") as string,
    ruc,
    rucSinDv: ruc.split("-")[0],
    actividad: (c.actividad_principal || "") as string,
    direccion: (c.direccion || "") as string,
    ciudad: [c.ciudad, c.departamento].filter(Boolean).join(", "),
    telefono: (c.telefono || "") as string,
    email: (c.email || "") as string,
    logo: (String(c.logo_url || "").startsWith("/") ? API_ORIGIN + c.logo_url : c.logo_url || "") as string,
    timbrado: String(c.config?.timbrado_dnit || c.timbrado_numero || t.numero || ""),
    timbradoVence: vence,
  }
}

const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l) } }

/** Re-renderiza cuando llegan los datos de la empresa. */
export function useEmpresa() {
  useSyncExternalStore(subscribe, () => `${localStorage.getItem(KEY)}${localStorage.getItem(KEY_TIMBRADO)}`)
  return getEmpresa()
}
