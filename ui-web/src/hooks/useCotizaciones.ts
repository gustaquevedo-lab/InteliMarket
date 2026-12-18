import { useEffect, useState } from "react"
import { api, COMPANY_ID } from "../api"

/** Cotización venta cargada en Configuración (la misma de las cajas). 0 = sin cargar. */
export function useCotizaciones() {
  const [cot, setCot] = useState({ BRL: 0, USD: 0 })
  useEffect(() => {
    api.companies.get(COMPANY_ID).then(comp => {
      const c = (comp.config as any)?.currencies
      const venta = (v: any) => Number(typeof v === "object" && v ? v.venta : v) || 0
      setCot({ BRL: venta(c?.BRL), USD: venta(c?.USD) })
    }).catch(() => {})
  }, [])
  return cot
}
