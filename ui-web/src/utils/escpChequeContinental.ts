// ── GENERADOR BINARIO ESC/P CON COORDENADAS ABSOLUTAS — BANCO CONTINENTAL (PY) ──
// Diseñado para Epson LX-300+ / LX-300+II (9 pines) en formulario continuo.
// Medida física del cheque: 3.000" (76.2 mm = 6 perforaciones de tractor = 18 líneas exactas a 6 LPI: L00..L17).
//
// SISTEMA DE COORDENADAS = EXACTAMENTE LA REGLA IMPRESA (L00..L16 a 12 CPI):
//   Regla: "L00: ...+....1....+....2....+....3....+....4....+....5....+....6....+....7....+....8....+....9.."
//   - Índice 3 (':') = 0.0 | Índice 4 (' ') = 0.1 | Índice 13 ('1') = 1.0 | ... | Índice 93 ('9') = 9.0
//   - Horizontal ESC $ nL nH (1/60"): x60 = ((x + offsetX) * 10 + 3) * 5
//   - Vertical   ESC J n     (1/216"): yDots = (y + offsetY) * 36
//
// NOTA CRÍTICA: se envía como Uint8Array en base64 vía printRawBytesViaQz()
// para evitar que QZ Tray convierta bytes >= 0x80 a UTF-8.

export type EscpFontStyle =
  | "normal"
  | "normal_negrita"
  | "grande_negrita"
  | "extra_grande_negrita"
  | "condensed"
  | "condensed_bold"
  | "ultra_condensed"
  | "ultra_condensed_bold"

export const ESCP_FONT_STYLE_META: Record<
  EscpFontStyle,
  { label: string; cpi: number; width60PerChar: number }
> = {
  normal: { label: "Normal (12 CPI)", cpi: 12, width60PerChar: 5 },
  normal_negrita: { label: "Normal Negrita (12 CPI)", cpi: 12, width60PerChar: 5 },
  grande_negrita: { label: "Grande Negrita (10 CPI)", cpi: 10, width60PerChar: 6 },
  extra_grande_negrita: { label: "Extra Grande Negrita (8.57 CPI)", cpi: 60 / 7, width60PerChar: 7 },
  condensed: { label: "Condensed (17.14 CPI)", cpi: 120 / 7, width60PerChar: 3.5 },
  condensed_bold: { label: "Condensed Negrita (17.14 CPI)", cpi: 120 / 7, width60PerChar: 3.5 },
  ultra_condensed: { label: "Ultra Condensed (20 CPI)", cpi: 20, width60PerChar: 3 },
  ultra_condensed_bold: { label: "Ultra Condensed Negrita (20 CPI)", cpi: 20, width60PerChar: 3 },
}

export type ChequeFieldKey =
  | "montoNum"
  | "emiDia"
  | "emiMes"
  | "emiAnio"
  | "pagoDia"
  | "pagoMes"
  | "pagoAnio"
  | "orden"
  | "letrasL1"
  | "letrasL2"
  | "cruzado"
  | "talonVenc"
  | "talonFecha"
  | "talonOrden"
  | "talonConcepto"
  | "talonConceptoL2"
  | "talonMonto"

export interface CampoPosicion {
  y: number // Línea en la regla (L00..L16, admite decimales y negativos ej. -0.5, 2.5, 3.5)
  x: number // Marca en la regla (-0.5..9.6, admite decimales ej. -0.5, 0, 7.5, 9.3)
  style: EscpFontStyle
}

export interface ChequeContinentalLayout {
  offsetX: number // Ajuste global horizontal en unidades de la regla (default 0)
  offsetY: number // Ajuste global vertical en líneas L (default 0)
  talonMaxX: number // Tope derecho máximo del talón izquierdo (default 1.2, borde perforación)
  talonConceptoMaxX: number // Tope derecho máximo del campo Concepto en talón (default 1.2)
  chequeMaxX: number // Tope derecho del cuerpo del cheque (default 9.2)
  alturaChequeLineas: number // Avance exacto al siguiente cheque (default 18 = 3.000" = L00..L17 completos)
  antiWrap80Col: boolean // Evita salto automático al borde físico de 8.0" (480/60") de la LX-300+
  fields: Record<ChequeFieldKey, CampoPosicion>
}

export const DEFAULT_LAYOUT_CONTINENTAL: ChequeContinentalLayout = {
  offsetX: 0,
  offsetY: 0,
  talonMaxX: 1.2,
  talonConceptoMaxX: 1.2,
  chequeMaxX: 9.2,
  alturaChequeLineas: 18,
  antiWrap80Col: true,
  fields: {
    // ── CUERPO DEL CHEQUE (calibración v5 — papel desplazado ~5 mm a la izquierda) ──
    montoNum: { y: -0.5, x: 7.5, style: "grande_negrita" },
    emiDia: { y: 2.3, x: 5.3, style: "grande_negrita" },
    emiMes: { y: 2.3, x: 5.8, style: "grande_negrita" },
    emiAnio: { y: 2.3, x: 6.7, style: "grande_negrita" },
    pagoDia: { y: 2.3, x: 7.7, style: "grande_negrita" },
    pagoMes: { y: 2.3, x: 8.3, style: "grande_negrita" },
    pagoAnio: { y: 2.3, x: 9.2, style: "condensed_bold" },
    orden: { y: 4.5, x: 2.9, style: "normal" },
    letrasL1: { y: 5.9, x: 2.9, style: "normal" },
    letrasL2: { y: 7.0, x: 1.5, style: "normal" },
    cruzado: { y: 0, x: 1.8, style: "grande_negrita" },
    // ── TALÓN IZQUIERDO (tope derecho 1.2 antes de perforación; orden y concepto en 0) ──
    talonVenc: { y: 0.6, x: 0.3, style: "condensed" },
    talonFecha: { y: 1.6, x: 0.1, style: "condensed" },
    talonOrden: { y: 3.0, x: 0, style: "condensed" },
    talonConcepto: { y: 4.5, x: 0, style: "condensed" },
    talonConceptoL2: { y: 5.5, x: -0.5, style: "condensed" },
    talonMonto: { y: 12.5, x: 0.3, style: "condensed_bold" },
  },
}

const VALID_STYLES = new Set<EscpFontStyle>(Object.keys(ESCP_FONT_STYLE_META) as EscpFontStyle[])

function toFiniteNumber(val: unknown, fallback: number): number {
  const n = typeof val === "number" ? val : Number(val)
  return Number.isFinite(n) ? n : fallback
}

export function cloneLayoutContinental(layout: ChequeContinentalLayout): ChequeContinentalLayout {
  const fields = {} as Record<ChequeFieldKey, CampoPosicion>
  for (const key of Object.keys(DEFAULT_LAYOUT_CONTINENTAL.fields) as ChequeFieldKey[]) {
    fields[key] = { ...layout.fields[key] }
  }
  return {
    offsetX: layout.offsetX,
    offsetY: layout.offsetY,
    talonMaxX: layout.talonMaxX,
    talonConceptoMaxX: layout.talonConceptoMaxX,
    chequeMaxX: layout.chequeMaxX,
    alturaChequeLineas: layout.alturaChequeLineas,
    antiWrap80Col: layout.antiWrap80Col,
    fields,
  }
}

export function mergeLayoutContinental(
  saved?: Partial<ChequeContinentalLayout> | null
): ChequeContinentalLayout {
  const base = cloneLayoutContinental(DEFAULT_LAYOUT_CONTINENTAL)
  if (!saved || typeof saved !== "object") return base

  base.offsetX = toFiniteNumber(saved.offsetX, base.offsetX)
  base.offsetY = toFiniteNumber(saved.offsetY, base.offsetY)
  base.talonMaxX = toFiniteNumber(saved.talonMaxX, base.talonMaxX)
  base.talonConceptoMaxX = toFiniteNumber(saved.talonConceptoMaxX, base.talonConceptoMaxX)
  base.chequeMaxX = toFiniteNumber(saved.chequeMaxX, base.chequeMaxX)
  base.alturaChequeLineas = Math.max(
    1,
    toFiniteNumber(saved.alturaChequeLineas, base.alturaChequeLineas)
  )
  base.antiWrap80Col =
    typeof saved.antiWrap80Col === "boolean" ? saved.antiWrap80Col : base.antiWrap80Col

  if (saved.fields && typeof saved.fields === "object") {
    for (const key of Object.keys(DEFAULT_LAYOUT_CONTINENTAL.fields) as ChequeFieldKey[]) {
      const f = saved.fields[key]
      if (f && typeof f === "object") {
        const def = DEFAULT_LAYOUT_CONTINENTAL.fields[key]
        base.fields[key] = {
          y: toFiniteNumber(f.y, def.y),
          x: toFiniteNumber(f.x, def.x),
          style: VALID_STYLES.has(f.style as EscpFontStyle) ? (f.style as EscpFontStyle) : def.style,
        }
      }
    }
  }
  return base
}

export interface ChequeContinentalData {
  numero: string
  monto: number
  beneficiario: string
  esDiferido: boolean
  fechaEmision: string // YYYY-MM-DD
  fechaPago?: string // YYYY-MM-DD (para diferido)
  cruzado: boolean
  noALaOrden: boolean
  concepto?: string
  plaza?: string // Defecto: "Pedro Juan Caballero"
  imprimirTalon?: boolean // Si se llena el talón izquierdo de control (default: true)
  layout?: ChequeContinentalLayout
  // Retrocompatibilidad opcional
  offsetX?: number
  offsetY?: number
}

/**
 * Calcula cuántos caracteres entran entre dos marcas X de la regla (a 12 CPI = 10/12" por unidad)
 * para un estilo de fuente ESC/P dado.
 */
export function maxCharsEntreX(
  xInicio: number,
  xFin: number,
  style: EscpFontStyle,
  offsetX = 0
): number {
  const start60 = rulerXTo60(xInicio, offsetX)
  const end60 = rulerXTo60(xFin, offsetX)
  const width60 = Math.max(0, end60 - start60)
  return Math.max(1, Math.floor(width60 / ESCP_FONT_STYLE_META[style].width60PerChar))
}

function dividirTextoEnDosLineas(
  texto: string,
  cap1: number,
  cap2: number
): { l1: string; l2: string } {
  const clean = texto.trim()
  if (clean.length <= cap1) {
    return { l1: clean, l2: "" }
  }
  const lastSpace = clean.lastIndexOf(" ", cap1)
  if (lastSpace > 0) {
    return {
      l1: clean.slice(0, lastSpace).trim(),
      l2: clean.slice(lastSpace + 1).trim().slice(0, cap2),
    }
  }
  return {
    l1: clean.slice(0, cap1),
    l2: clean.slice(cap1).trim().slice(0, cap2),
  }
}

/**
 * Convierte un importe entero en Guaraníes a su expresión en letras.
 * REGLA CANÓNICA: NO agrega la palabra "GUARANÍES" porque el formulario
 * preimpreso de Banco Continental ya dice "La suma de Guaraníes".
 */
export function numeroALetrasContinental(monto: number): string {
  const entero = Math.round(Math.abs(monto))
  if (entero === 0) return "CERO"

  const unidades = ["", "UN", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE"]
  const diez_a_diecinueve = [
    "DIEZ", "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE",
    "DIECISEIS", "DIECISIETE", "DIECIOCHO", "DIECINUEVE",
  ]
  const veintis = [
    "VEINTE", "VEINTIUN", "VEINTIDOS", "VEINTITRES", "VEINTICUATRO",
    "VEINTICINCO", "VEINTISEIS", "VEINTISIETE", "VEINTIOCHO", "VEINTINUEVE",
  ]
  const decenas = [
    "", "DIEZ", "VEINTE", "TREINTA", "CUARENTA", "CINCUENTA",
    "SESENTA", "SETENTA", "OCHENTA", "NOVENTA",
  ]
  const centenas = [
    "", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS",
    "QUINIENTOS", "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS",
  ]

  function seccion(num: number): string {
    if (num === 0) return ""
    if (num === 100) return "CIEN"
    let str = ""
    const c = Math.floor(num / 100)
    const d = Math.floor((num % 100) / 10)
    const u = num % 10
    if (c > 0) str += centenas[c] + " "
    const resto = num % 100
    if (resto >= 10 && resto <= 19) {
      str += diez_a_diecinueve[resto - 10]
    } else if (resto >= 20 && resto <= 29) {
      str += veintis[resto - 20]
    } else if (resto >= 30) {
      str += decenas[d]
      if (u > 0) str += " Y " + unidades[u]
    } else if (u > 0) {
      str += unidades[u]
    }
    return str.trim()
  }

  function convertir(n: number): string {
    if (n === 0) return ""
    if (n < 1000) return seccion(n)
    if (n < 1000000) {
      const miles = Math.floor(n / 1000)
      const resto = n % 1000
      const milesStr = miles === 1 ? "UN MIL" : seccion(miles) + " MIL"
      return resto > 0 ? milesStr + " " + seccion(resto) : milesStr
    }
    if (n < 1000000000000) {
      const millones = Math.floor(n / 1000000)
      const resto = n % 1000000
      const millStr = millones === 1 ? "UN MILLON" : convertir(millones) + " MILLONES"
      return resto > 0 ? millStr + " " + convertir(resto) : millStr
    }
    return n.toString()
  }

  return convertir(entero).replace(/\s+/g, " ").trim()
}

/**
 * Da formato de seguridad al monto en letras con asteriscos y guiones de relleno,
 * respetando independientemente los anchos físicos de Línea 1 y Línea 2.
 */
export function formatearLetrasSeguridad(
  monto: number,
  maxCharsL1 = 61,
  maxCharsL2?: number
): { linea1: string; linea2: string } {
  const cap1 = Math.max(8, Math.floor(maxCharsL1))
  const cap2 = Math.max(8, Math.floor(maxCharsL2 ?? maxCharsL1))
  const letras = numeroALetrasContinental(monto)
  const base = `*${letras}`

  if (base.length <= cap1 - 1) {
    const rellenoLen = Math.max(0, cap1 - base.length - 1)
    return { linea1: `${base}${"-".repeat(rellenoLen)}*`, linea2: "" }
  }

  const palabras = letras.split(" ")
  let l1 = "*"
  const resto: string[] = []
  let overflow = false

  for (const pal of palabras) {
    const candidato = l1 === "*" ? `${l1}${pal}` : `${l1} ${pal}`
    if (!overflow && candidato.length <= cap1) {
      l1 = candidato
    } else {
      overflow = true
      resto.push(pal)
    }
  }

  // Si una sola palabra inicial fuera más larga que cap1
  if (l1 === "*" && resto.length > 0) {
    const first = resto.shift()!
    l1 = `*${first.slice(0, cap1 - 1)}`
    const tail = first.slice(cap1 - 1)
    if (tail) resto.unshift(tail)
  }

  let l2 = resto.join(" ")
  if (l2.length > 0) {
    if (l2.length > cap2 - 1) {
      l2 = l2.slice(0, cap2 - 1)
    }
    const relleno2 = Math.max(0, cap2 - l2.length - 1)
    l2 = `${l2}${"-".repeat(relleno2)}*`
  }

  return { linea1: l1, linea2: l2 }
}

function parsearFecha(fechaStr?: string) {
  if (!fechaStr) {
    const hoy = new Date()
    const dd = String(hoy.getDate()).padStart(2, "0")
    const mm = String(hoy.getMonth() + 1).padStart(2, "0")
    const aaaa = String(hoy.getFullYear())
    return { dd, mm, aaaa, aa: aaaa.slice(-2) }
  }
  const partes = fechaStr.split("-")
  if (partes.length === 3) {
    return {
      dd: partes[2].padStart(2, "0"),
      mm: partes[1].padStart(2, "0"),
      aaaa: partes[0],
      aa: partes[0].slice(-2),
    }
  }
  return { dd: "01", mm: "01", aaaa: "2026", aa: "26" }
}

const ACCENT_MAP: Record<string, string> = {
  Á: "A", À: "A", Ä: "A", Â: "A",
  É: "E", È: "E", Ë: "E", Ê: "E",
  Í: "I", Ì: "I", Ï: "I", Î: "I",
  Ó: "O", Ò: "O", Ö: "O", Ô: "O",
  Ú: "U", Ù: "U", Ü: "U", Û: "U",
  á: "a", à: "a", ä: "a", â: "a",
  é: "e", è: "e", ë: "e", ê: "e",
  í: "i", ì: "i", ï: "i", î: "i",
  ó: "o", ò: "o", ö: "o", ô: "o",
  ú: "u", ù: "u", ü: "u", û: "u",
}

/**
 * Sanitiza texto a bytes CP437/CP850 válidos para Epson LX-300+:
 * - Elimina tildes diacríticas
 * - Mapea Ñ / ñ -> 0xA5 (idéntico en CP437 y CP850)
 * - Conserva ASCII imprimible (0x20..0x7E)
 */
export function encodeEscpText(text: string): number[] {
  const out: number[] = []
  for (const ch of text) {
    if (ch === "Ñ" || ch === "ñ") {
      out.push(0xA5)
      continue
    }
    const mapped = ACCENT_MAP[ch] ?? ch
    const code = mapped.charCodeAt(0)
    if (code >= 0x20 && code <= 0x7E) {
      out.push(code)
    } else {
      out.push(0x20)
    }
  }
  return out
}

const ESC = 0x1B
const CR = 0x0D
const SI = 0x0F
const DC2 = 0x12

function styleBytes(style: EscpFontStyle): number[] {
  switch (style) {
    case "normal":
      // 12 CPI Elite, sin condensado, sin negrita, sin doble pasada, sin doble ancho
      return [ESC, 0x4D, DC2, ESC, 0x46, ESC, 0x48, ESC, 0x57, 0x00]
    case "normal_negrita":
      // 12 CPI Elite + Emphasized (ESC E) + Double-Strike (ESC G)
      return [ESC, 0x4D, DC2, ESC, 0x45, ESC, 0x47, ESC, 0x57, 0x00]
    case "grande_negrita":
      // 10 CPI Pica + Emphasized (ESC E) + Double-Strike (ESC G)
      return [ESC, 0x50, DC2, ESC, 0x45, ESC, 0x47, ESC, 0x57, 0x00]
    case "extra_grande_negrita":
      // 8.57 CPI (Pica + Condensed + Double-Width) + Double-Strike (ESC G)
      return [ESC, 0x50, SI, ESC, 0x57, 0x01, ESC, 0x46, ESC, 0x47]
    case "condensed":
      // 17.14 CPI (Pica + SI)
      return [ESC, 0x50, SI, ESC, 0x46, ESC, 0x48, ESC, 0x57, 0x00]
    case "condensed_bold":
      // 17.14 CPI (Pica + SI) + Double-Strike (ESC G — compatible con SI en LX-300+)
      return [ESC, 0x50, SI, ESC, 0x46, ESC, 0x47, ESC, 0x57, 0x00]
    case "ultra_condensed":
      // 20 CPI (Elite + SI)
      return [ESC, 0x4D, SI, ESC, 0x46, ESC, 0x48, ESC, 0x57, 0x00]
    case "ultra_condensed_bold":
      // 20 CPI (Elite + SI) + Double-Strike (ESC G)
      return [ESC, 0x4D, SI, ESC, 0x46, ESC, 0x47, ESC, 0x57, 0x00]
  }
}

function pushVerticalFeed(out: number[], dots216: number) {
  let remaining = Math.round(dots216)
  while (remaining > 0) {
    const chunk = Math.min(255, remaining)
    out.push(ESC, 0x4A, chunk) // ESC J n -> avanza n/216"
    remaining -= chunk
  }
}

function pushReverseVerticalFeed(out: number[], dots216: number) {
  let remaining = Math.round(dots216)
  while (remaining > 0) {
    const chunk = Math.min(255, remaining)
    out.push(ESC, 0x6A, chunk) // ESC j n -> retrocede n/216" en modo Epson ESC/P
    remaining -= chunk
  }
}

function formatMontoNum(monto: number): string {
  const entero = Math.round(Math.abs(monto))
  const conPuntos = entero.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".")
  return `*${conPuntos}*`
}

export function rulerXTo60(x: number, offsetX: number): number {
  return Math.max(0, Math.round(((x + offsetX) * 10 + 3) * 5))
}

function rulerYTo216(y: number, offsetY: number): number {
  return Math.max(-144, Math.round((y + offsetY) * 36))
}

interface PrintItem {
  yDots: number
  x60: number
  style: EscpFontStyle
  bytes: number[]
}

/**
 * Genera el stream binario ESC/P exacto (Uint8Array) para cheques Banco Continental
 * usando posicionamiento absoluto horizontal (ESC $) y vertical (ESC J).
 */
export function generarEscpChequeContinentalBytes(data: ChequeContinentalData): Uint8Array {
  const layout = mergeLayoutContinental(
    data.layout
      ? data.layout
      : {
          offsetX: data.offsetX ?? 0,
          offsetY: data.offsetY ?? 0,
        }
  )
  const imprimirTalon = data.imprimirTalon ?? true
  const fEmi = parsearFecha(data.fechaEmision)
  const fPago = parsearFecha(data.fechaPago || data.fechaEmision)
  const montoNumStr = formatMontoNum(data.monto)
  const beneUpper = (data.beneficiario || "").toUpperCase().trim()
  const conceptoUpper = (data.concepto || "").toUpperCase().trim()

  const items: PrintItem[] = []

  const addItem = (key: ChequeFieldKey, text: string, maxX?: number) => {
    if (!text) return
    const field = layout.fields[key]
    let cleanText = text
    if (typeof maxX === "number") {
      const cap = maxCharsEntreX(field.x, maxX, field.style, layout.offsetX)
      if (cleanText.length > cap) {
        cleanText = cleanText.slice(0, cap)
      }
    }
    const bytes = encodeEscpText(cleanText)
    if (bytes.length === 0) return

    let x60 = rulerXTo60(field.x, layout.offsetX)
    if (layout.antiWrap80Col) {
      const w60 = ESCP_FONT_STYLE_META[field.style].width60PerChar
      const maxStart = Math.floor(480 - bytes.length * w60)
      x60 = Math.max(0, Math.min(x60, maxStart))
    }

    items.push({
      yDots: rulerYTo216(field.y, layout.offsetY),
      x60,
      style: field.style,
      bytes,
    })
  }

  // ── 1. CUERPO DEL CHEQUE ──
  addItem("montoNum", montoNumStr)

  if (data.cruzado) {
    addItem("cruzado", "//")
  }

  // Fecha de emisión (DD / MM / AA separados por casillero)
  addItem("emiDia", fEmi.dd)
  addItem("emiMes", fEmi.mm)
  addItem("emiAnio", fEmi.aa)

  // Fecha de pago (solo en diferido)
  if (data.esDiferido) {
    addItem("pagoDia", fPago.dd)
    addItem("pagoMes", fPago.mm)
    addItem("pagoAnio", fPago.aa)
  }

  // Beneficiario ("Páguese a la orden de")
  let beneText = beneUpper
  if (data.noALaOrden && beneText) {
    beneText += "   *** NO A LA ORDEN ***"
  }
  addItem("orden", beneText, layout.chequeMaxX)

  // Monto en letras (sin redundar "GUARANIES")
  const maxLetrasL1 = maxCharsEntreX(
    layout.fields.letrasL1.x,
    layout.chequeMaxX,
    layout.fields.letrasL1.style,
    layout.offsetX
  )
  const maxLetrasL2 = maxCharsEntreX(
    layout.fields.letrasL2.x,
    layout.chequeMaxX,
    layout.fields.letrasL2.style,
    layout.offsetX
  )
  const { linea1: letrasL1, linea2: letrasL2 } = formatearLetrasSeguridad(
    data.monto,
    maxLetrasL1,
    maxLetrasL2
  )
  addItem("letrasL1", letrasL1)
  if (letrasL2) {
    addItem("letrasL2", letrasL2)
  }

  // ── 2. TALÓN IZQUIERDO DE CONTROL (solo valores, truncados estrictamente a talonMaxX / talonConceptoMaxX) ──
  if (imprimirTalon) {
    if (data.esDiferido) {
      addItem("talonVenc", `${fPago.dd}/${fPago.mm}/${fPago.aaaa}`, layout.talonMaxX)
    } else {
      addItem("talonVenc", "AL DIA", layout.talonMaxX)
    }
    addItem("talonFecha", `${fEmi.dd}/${fEmi.mm}/${fEmi.aaaa}`, layout.talonMaxX)
    if (beneUpper) {
      addItem("talonOrden", beneUpper, layout.talonMaxX)
    }
    if (conceptoUpper) {
      const capC1 = maxCharsEntreX(
        layout.fields.talonConcepto.x,
        layout.talonConceptoMaxX,
        layout.fields.talonConcepto.style,
        layout.offsetX
      )
      const capC2 = maxCharsEntreX(
        layout.fields.talonConceptoL2.x,
        layout.talonConceptoMaxX,
        layout.fields.talonConceptoL2.style,
        layout.offsetX
      )
      const { l1: cL1, l2: cL2 } = dividirTextoEnDosLineas(conceptoUpper, capC1, capC2)
      addItem("talonConcepto", cL1, layout.talonConceptoMaxX)
      if (cL2) {
        addItem("talonConceptoL2", cL2, layout.talonConceptoMaxX)
      }
    }
    addItem("talonMonto", montoNumStr, layout.talonMaxX)
  }

  // ── 3. ORDENAMIENTO Y EMISIÓN BINARIA ESC/P ──
  items.sort((a, b) => (a.yDots !== b.yDots ? a.yDots - b.yDots : a.x60 - b.x60))

  const out: number[] = []
  // Inicializar impresora
  out.push(ESC, 0x40)

  let currentYDots = 0
  let idx = 0
  while (idx < items.length) {
    const rowY = items[idx].yDots
    if (rowY > currentYDots) {
      out.push(CR)
      pushVerticalFeed(out, rowY - currentYDots)
      currentYDots = rowY
    } else if (rowY < currentYDots) {
      out.push(CR)
      pushReverseVerticalFeed(out, currentYDots - rowY)
      currentYDots = rowY
    }

    while (idx < items.length && items[idx].yDots === rowY) {
      const item = items[idx]
      const xL = item.x60 & 0xFF
      const xH = (item.x60 >> 8) & 0xFF
      // ESC $ nL nH — posición horizontal absoluta en unidades de 1/60"
      out.push(ESC, 0x24, xL, xH)
      out.push(...styleBytes(item.style))
      out.push(...item.bytes)
      idx++
    }
  }

  // Resetear estilo y avanzar exactamente al inicio del siguiente cheque (sin deriva de FF)
  out.push(...styleBytes("normal"), CR)
  const totalDots = Math.round(layout.alturaChequeLineas * 36)
  if (totalDots > currentYDots) {
    pushVerticalFeed(out, totalDots - currentYDots)
  }

  return new Uint8Array(out)
}

/**
 * Genera la regla física L00..L17 (96 chars = 8.00" exactos a 12 CPI, sin wrap)
 * y avanza el remanente exacto hasta alturaChequeLineas * 36/216" (L00 del cheque siguiente).
 */
export function generarEscpReglaCalibracionBytes(alturaChequeLineas = 18): Uint8Array {
  const out: number[] = []
  out.push(ESC, 0x40) // ESC @
  out.push(ESC, 0x4D) // ESC M (12 CPI Elite -> 96 cols en 8.00")

  const totalDots = Math.round(Math.max(1, alturaChequeLineas) * 36)
  const numLineas = Math.min(20, Math.floor(totalDots / 36))
  // Exactamente 96 caracteres (índice 3=':', 4=' ', 13='1', ..., 93='9', 94='.', 95='.')
  const reglaBody =
    ": ...+....1....+....2....+....3....+....4....+....5....+....6....+....7....+....8....+....9.."

  let currentYDots = 0
  for (let i = 0; i < numLineas; i++) {
    const label = `L${String(i).padStart(2, "0")}${reglaBody}` // 3 + 93 = 96 chars exactos
    out.push(...encodeEscpText(label), CR)
    if (i < numLineas - 1) {
      pushVerticalFeed(out, 36)
      currentYDots += 36
    }
  }

  if (totalDots > currentYDots) {
    pushVerticalFeed(out, totalDots - currentYDots)
  }

  return new Uint8Array(out)
}

/**
 * Emite un bip sonoro físico (\x07) y una línea de verificación corta en la Epson LX-300+
 * sin expulsar la página.
 */
export function generarEscpTestRapidoBytes(): Uint8Array {
  return new Uint8Array([
    ESC,
    0x40,
    0x07,
    ...encodeEscpText("=== INTELIMARKET: EPSON LX-300+ CONECTADA Y RESPONDIENDO ==="),
    CR,
    0x0A,
  ])
}

/**
 * Genera cheque de prueba en borrador usando el LAYOUT ACTUAL del usuario
 * para validar cada ajuste al instante.
 */
export function generarEscpPruebaAlineacionBytes(
  layout?: ChequeContinentalLayout,
  imprimirTalon = true,
  cruzado = false
): Uint8Array {
  return generarEscpChequeContinentalBytes({
    numero: "935451",
    monto: 12345678,
    beneficiario: "EMPRESA DE PRUEBA S.A.",
    esDiferido: true,
    fechaEmision: "2026-11-03",
    fechaPago: "2026-11-25",
    cruzado,
    noALaOrden: true,
    concepto: "OP 1042 FAC 1520 PROVEEDOR",
    plaza: "Pedro Juan Caballero",
    imprimirTalon,
    layout: mergeLayoutContinental(layout),
  })
}
