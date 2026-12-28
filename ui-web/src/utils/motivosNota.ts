import { useEffect, useState } from "react"
import { api } from "../api"

/** Motivo de una nota de crédito. `es_descuento` null: la empresa usa la lista general y el motivo sirve para ambos casos. */
export type MotivoNota = { codigo: string; nombre: string | null; es_descuento: boolean | null }

const NOMBRES: Record<string, string> = {
  no_es_su_pedido: "No es su pedido",
  faltante: "Faltante en depósito",
  corto_vencimiento: "Corto vencimiento o averiado",
  sin_dinero: "Sin dinero",
  pvd_cerrado: "PVD cerrado",
  acuerdo_comercial: "Acuerdo comercial",
  promocion_2x1: "Acciones 2x1",
  diferencia_precio: "Descuento por diferencia de precio",
  averia_transporte: "Avería en transporte",
  vencido: "Vencidos o por vencer",
  devolucion_parcial: "Devolución parcial",
  devolucion_total: "Devolución total",
  producto_defectuoso: "Producto Defectuoso",
  producto_equivocado: "Producto Equivocado",
  vencimiento: "Vencimiento / Caducidad",
  dano_transporte: "Daño en Transporte",
  cliente_insatisfecho: "Cliente Insatisfecho",
  error_venta: "Error en Facturación",
  devolucion_voluntaria: "Devolución Voluntaria",
  garantia: "Garantía de Calidad",
  otro: "Otro Motivo",
}

export function useMotivosNota() {
  const [motivos, setMotivos] = useState<MotivoNota[]>([])
  const [error, setError] = useState("")
  useEffect(() => { api.returns.catalogoMotivos().then(setMotivos).catch((e) => setError(e?.message || "No se pudieron leer los motivos")) }, [])
  return {
    error,
    para: (descuento: boolean) => motivos.filter((m) => m.es_descuento === null || m.es_descuento === descuento),
    nombre: (codigo: string) => motivos.find((m) => m.codigo === codigo)?.nombre || NOMBRES[codigo] || codigo.replace(/_/g, " "),
  }
}
