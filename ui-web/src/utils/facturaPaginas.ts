/** Reparte una sola factura en hojas A4: cada hoja cierra con "transporte" y solo la última lleva el total. */

/** Renglones que entran en una hoja A4, contando los de transporte. */
export const RENGLONES_POR_HOJA = 40
/** Con factura electrónica el pie lleva el QR: entran dos renglones menos, y cuatro si son varias hojas (lleva además «Hoja 1 de 2»). */
export const renglonesPorHoja = (conQr: boolean, items: number) => RENGLONES_POR_HOJA - (!conQr ? 0 : items <= RENGLONES_POR_HOJA - 2 ? 2 : 4)

export interface Columnas { exenta: number; iva5: number; iva10: number }

export interface HojaFactura<T> {
  numero: number
  hojas: number
  items: T[]
  /** Acumulado de las hojas anteriores ("transporte de la hoja anterior"). */
  entra: Columnas
  /** Acumulado al terminar esta hoja ("transporte a la hoja siguiente"). */
  sale: Columnas
  enBlanco: number
  primera: boolean
  ultima: boolean
}

export const sumaColumnas = (c: Columnas) => c.exenta + c.iva5 + c.iva10

export function lineaFactura(item: any): { total: number; columna: keyof Columnas } {
  const cant = Number(item.cantidad || 1)
  const pu = Number(item.precio_unitario || item.precio || 0)
  const total = Number(item.total !== undefined ? item.total : cant * pu - Number(item.descuento_monto || 0))
  const tasa = Number(item.iva_tasa ?? 10)
  return { total, columna: tasa === 0 ? "exenta" : tasa === 5 ? "iva5" : "iva10" }
}

export function paginarFactura<T>(items: T[], renglones = RENGLONES_POR_HOJA): HojaFactura<T>[] {
  const grupos: T[][] = []
  let resto = items
  do {
    const lugar = renglones - (grupos.length ? 1 : 0) // el transporte que entra ocupa un renglón
    const n = resto.length <= lugar ? resto.length : lugar - 1 // y el que sale, otro
    grupos.push(resto.slice(0, n))
    resto = resto.slice(n)
  } while (resto.length)

  let acumulado: Columnas = { exenta: 0, iva5: 0, iva10: 0 }
  return grupos.map((g, i) => {
    const entra = acumulado
    acumulado = { ...entra }
    for (const it of g) {
      const { total, columna } = lineaFactura(it)
      acumulado[columna] += total
    }
    const primera = i === 0
    const ultima = i === grupos.length - 1
    return {
      numero: i + 1, hojas: grupos.length, items: g, entra, sale: acumulado, primera, ultima,
      enBlanco: renglones - g.length - (primera ? 0 : 1) - (ultima ? 0 : 1),
    }
  })
}
