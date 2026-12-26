// Configuración por defecto de la plantilla de ticket térmico.
// Extraída a un módulo independiente para que tanto SettingsPage como
// CajaRapidaPage / POSPage puedan importarla sin crear dependencias circulares.

export interface ReceiptTemplateConfig {
  // Cabecera e Identidad
  mostrar_logo: boolean
  logo_url: string
  logo_ancho_px: number
  nombre_fantasia: string
  razon_social: string
  ruc: string
  timbrado: string
  timbrado_vencimiento: string
  establecimiento: string
  punto_expedicion: string
  direccion: string
  ciudad: string
  telefono: string
  whatsapp: string
  slogan: string

  // Formato, Dimensiones & Tipografía
  ancho_papel: "80mm" | "58mm"
  ancho_imprimible_mm: number
  margen_izq_mm: number
  margen_der_mm: number
  interlineado: number
  fuente_ticket: "Courier New" | "Consolas" | "Monospace" | "Lucida Console" | "Segoe UI" | "Arial"
  tamano_fuente_px: number
  mostrar_cajero: boolean
  mostrar_caja: boolean
  mostrar_cliente: boolean
  mostrar_ruc_cliente: boolean
  mostrar_sku: boolean
  mostrar_balanza_origen: boolean
  formato_items: "dos_lineas" | "una_linea"

  // Totales & Multimoneda
  mostrar_multimoneda: boolean
  mostrar_equivalente_brl: boolean
  mostrar_equivalente_usd: boolean
  mostrar_liquidacion_iva: boolean
  mostrar_desglose_pagos: boolean
  mostrar_vuelto_extranjero: boolean

  // Fidelización Extra Club
  habilitar_extra_club: boolean
  puntos_por_mil_gs: number
  mensaje_socio_club: string
  mensaje_invitacion_club: string
  mostrar_qr_club: boolean
  qr_url_club: string

  // Campaña Solidaria Abre tu Corazón
  donacion_activa: boolean
  donacion_titulo: string
  donacion_mensaje: string
  donacion_web: string

  // Marketing & Cuponera
  habilitar_mensaje_marketing: boolean
  mensaje_marketing: string
  habilitar_cupon_descuento: boolean
  cupon_codigo: string
  cupon_descripcion: string
  cupon_validez_dias: number

  // Recuadro Dinámico de Ahorro & Precios Mayoristas (45 columnas)
  habilitar_recuadro_ahorro: boolean
  titulo_ahorro_con_descuento: string
  subtitulo_ahorro_promo: string
  subtitulo_ahorro_mayorista: string
  titulo_invitacion_ahorro: string
  linea1_invitacion_ahorro: string
  linea2_invitacion_ahorro: string
  linea3_invitacion_ahorro: string

  // Pie de Página & Corte
  mostrar_qr_sifen: boolean
  sifen_consulta_url: string
  facturacion_electronica: boolean
  usar_numero_interno_venta: boolean
  mostrar_numero_comprobante: boolean
  mensaje_despedida: string
  lineas_salto_corte: number
  mostrar_linea_corte_visual: boolean
  corte_automatico: boolean
}

export const DEFAULT_RECEIPT_CONFIG: ReceiptTemplateConfig = {
  mostrar_logo: true,
  logo_url: "",
  logo_ancho_px: 160,
  nombre_fantasia: "",
  razon_social: "",
  ruc: "",
  timbrado: "",
  timbrado_vencimiento: "",
  establecimiento: "001",
  punto_expedicion: "012",
  direccion: "",
  ciudad: "",
  telefono: "",
  whatsapp: "",
  slogan: "",

  ancho_papel: "80mm",
  ancho_imprimible_mm: 68,
  margen_izq_mm: 0,
  margen_der_mm: 0,
  interlineado: 1.22,
  fuente_ticket: "Consolas",
  tamano_fuente_px: 10.5,
  mostrar_cajero: true,
  mostrar_caja: true,
  mostrar_cliente: true,
  mostrar_ruc_cliente: true,
  mostrar_sku: true,
  mostrar_balanza_origen: true,
  formato_items: "dos_lineas",

  mostrar_multimoneda: true,
  mostrar_equivalente_brl: true,
  mostrar_equivalente_usd: true,
  mostrar_liquidacion_iva: true,
  mostrar_desglose_pagos: true,
  mostrar_vuelto_extranjero: true,

  habilitar_extra_club: true,
  puntos_por_mil_gs: 1,
  mensaje_socio_club: "⭐ SOCIO EXTRA CLUB: Acumulás 1 Punto por cada Gs. 1.000 en tus compras.",
  mensaje_invitacion_club: "",
  mostrar_qr_club: false,
  qr_url_club: "",

  donacion_activa: false,
  donacion_titulo: "",
  donacion_mensaje: "",
  donacion_web: "",

  habilitar_mensaje_marketing: false,
  mensaje_marketing: "",
  habilitar_cupon_descuento: false,
  cupon_codigo: "",
  cupon_descripcion: "",
  cupon_validez_dias: 15,

  habilitar_recuadro_ahorro: true,
  titulo_ahorro_con_descuento: "¡FELICIDADES! TU EXTRA AHORRO HOY:",
  subtitulo_ahorro_promo: "• En Promociones:",
  subtitulo_ahorro_mayorista: "• En Precios Mayoristas:",
  titulo_invitacion_ahorro: "¡SUMATE AL EXTRA AHORRO DIARIO!",
  linea1_invitacion_ahorro: "• Comprá por fardo/caja a precio [M]",
  linea2_invitacion_ahorro: "• Aprovechá las Ofertas de la Semana",
  linea3_invitacion_ahorro: "¡Los mejores precios de la región!",

  mostrar_qr_sifen: true,
  sifen_consulta_url: "https://sifen.set.gov.py/consultas",
  facturacion_electronica: false,
  usar_numero_interno_venta: true,
  mostrar_numero_comprobante: true,
  mensaje_despedida: "¡Muchas gracias por su preferencia!",
  lineas_salto_corte: 5,
  mostrar_linea_corte_visual: true,
  corte_automatico: true,
}
