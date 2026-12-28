import { useEmpresa } from "../../utils/company"
import { useEffect, useMemo, useState } from "react"
import { Loader2 } from "lucide-react"
import QRCode from "qrcode"
import { type Sale, type Customer } from "../../api"
import { useFeatures } from "../../context/FeatureContext"
import { formatPYG } from "../../utils/format"
import { ivaIncluido } from "../../utils/money"
import { lineaFactura, paginarFactura, renglonesPorHoja, sumaColumnas, type Columnas } from "../../utils/facturaPaginas"

export const COPIAS = ["ORIGINAL", "DUPLICADO", "TRIPLICADO"]

// Formateador oficial de fecha y hora para Paraguay (America/Asuncion)
function formatFechaFacturaPY(dateVal: string | Date | undefined): string {
  if (!dateVal) return "—"
  try {
    const d = typeof dateVal === "string" ? new Date(dateVal) : dateVal
    return new Intl.DateTimeFormat("es-PY", {
      timeZone: "America/Asuncion",
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(d)
  } catch {
    return String(dateVal)
  }
}

// Convertidor de importes a letras en español (formato legal SET Guaraníes)
function numeroALetras(monto: number): string {
  const unidades = ["", "UN", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE"]
  const diez_a_diecinueve = [
    "DIEZ", "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE",
    "DIECISÉIS", "DIECISIETE", "DIECIOCHO", "DIECINUEVE"
  ]
  const veintis = [
    "VEINTE", "VEINTIÚN", "VEINTIDÓS", "VEINTITRÉS", "VEINTICUATRO",
    "VEINTICINCO", "VEINTISÉIS", "VEINTISIETE", "VEINTIOCHO", "VEINTINUEVE"
  ]
  const decenas = [
    "", "DIEZ", "VEINTE", "TREINTA", "CUARENTA", "CINCUENTA",
    "SESENTA", "SETENTA", "OCHENTA", "NOVENTA"
  ]
  const centenas = [
    "", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS",
    "QUINIENTOS", "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS"
  ]

  function leerCentenas(n: number): string {
    if (n === 0) return ""
    if (n === 100) return "CIEN"
    let str = ""
    const c = Math.floor(n / 100)
    const d = Math.floor((n % 100) / 10)
    const u = n % 10

    if (c > 0) str += centenas[c] + " "

    const resto = n % 100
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

  const entero = Math.floor(Math.abs(monto))
  if (entero === 0) return "CERO"

  const millones = Math.floor(entero / 1000000)
  const miles = Math.floor((entero % 1000000) / 1000)
  const resto = entero % 1000

  let resultado = ""

  if (millones > 0) {
    if (millones === 1) resultado += "UN MILLÓN "
    else resultado += leerCentenas(millones) + " MILLONES "
  }

  if (miles > 0) {
    if (miles === 1) resultado += "MIL "
    else resultado += leerCentenas(miles) + " MIL "
  }

  if (resto > 0) {
    resultado += leerCentenas(resto)
  }

  return resultado.trim()
}

// 40 ítems por hoja A4 aprovechan con exactitud el formato estándar SET y permiten hasta 40 renglones por página
// En la tabla los importes van sin el símbolo: cada uno tiene que entrar en un solo renglón.
const gsTabla = (n: number) => formatPYG(n).replace("₲", "").trim()

function FilaTransporte({ texto, valores, borde }: { texto: string; valores: Columnas; borde: string }) {
  const celda = "py-0 px-1 border-r border-black text-right font-mono text-[7.5px] leading-[15.5px]"
  return (
    <tr
      style={{ backgroundColor: "#f3f4f6", color: "#000000", WebkitPrintColorAdjust: "exact", printColorAdjust: "exact" }}
      className={`h-[15.5px] font-bold ${borde} border-black text-[7.5px]`}
    >
      <td className={celda}></td>
      <td className={celda}></td>
      <td className="py-0 px-1.5 border-r border-black uppercase text-[7.5px] leading-[15.5px]">{texto}</td>
      <td className={celda}></td>
      <td className={celda}>{gsTabla(valores.exenta)}</td>
      <td className={celda}>{gsTabla(valores.iva5)}</td>
      <td className="py-0 px-1 text-right font-mono text-[7.5px] leading-[15.5px]">{gsTabla(valores.iva10)}</td>
    </tr>
  )
}

/** Las hojas A4 de una factura. Las usan el visor de una venta y la impresión de toda una carga. */
export default function HojasFactura({ sale, items, customer: activeCustomer, copia, cargando: loadingItems = false, timbrado = "", timbradoVencimiento = "" }: {
  sale: Sale
  items: any[]
  customer?: Customer | null
  copia?: string
  cargando?: boolean
  timbrado?: string
  timbradoVencimiento?: string
}) {
  // El pie con CDC y QR es de Distribuidora; Supermercado sigue con el suyo
  const conQr = useFeatures().verticalSlug === "distribuidora" && !!sale.cdc
  // Datos fiscales del emisor: tabla companies
  const emp = useEmpresa()
  const emisor = {
    razonSocial: emp.razon,
    nombreFantasia: emp.nombre,
    ruc: emp.ruc,
    actividad: emp.actividad,
    direccion: emp.direccion,
    ciudad: emp.ciudad,
    telefono: emp.telefono,
  }
  const numTimbrado = emp.timbrado || timbrado
  // Datos de cliente / receptor
  const custName = activeCustomer?.razon_social || (activeCustomer as any)?.nombre || (sale as any).customer_nombre || (sale as any).customer_name || "CONSUMIDOR FINAL"
  const custRuc = activeCustomer?.ruc || (sale as any).customer_doc || (sale as any).customer_ruc || "44444401-7"
  const custAddress = activeCustomer?.direccion || (sale as any).customer_direccion || "Pedro Juan Caballero, Amambay"
  const custPhone = activeCustomer?.telefono || (sale as any).customer_telefono || "—"

  // Condición de Venta
  const isCredito = sale.condicion === "credito" || sale.condicion === "credito_extra_club"

  // Desglose oficial de IVA y Columnas de Ventas (Exenta, 5%, 10%)
  const desglose = useMemo(() => {
    const hojas = paginarFactura(items)
    const { exenta: subtotalExenta, iva5: subtotal5, iva10: subtotal10 } = hojas[hojas.length - 1].sale

    const totalFactura = Number(sale.total || (subtotalExenta + subtotal5 + subtotal10))
    // La factura imprime el IVA guardado en la venta; el cálculo (al más próximo, DNIT) es solo respaldo.
    const iva5 = sale.iva_5 != null ? Number(sale.iva_5) : ivaIncluido(subtotal5, 5)
    const iva10 = sale.iva_10 != null ? Number(sale.iva_10) : ivaIncluido(subtotal10, 10)
    const totalIva = iva5 + iva10

    return {
      subtotalExenta,
      subtotal5,
      subtotal10,
      totalFactura,
      iva5,
      iva10,
      totalIva,
    }
  }, [items, sale.total, sale.iva_5, sale.iva_10])

  // Una sola factura en las hojas que haga falta, con transporte entre hojas
  const pagesData = useMemo(() => paginarFactura(items, renglonesPorHoja(conQr, items.length)), [items, conQr])

  // QR de la factura electrónica: el enlace que devolvió SIFEN
  const enlaceQr = (sale as any).link_qr as string | undefined
  const [qr, setQr] = useState("")
  useEffect(() => {
    if (enlaceQr) QRCode.toDataURL(enlaceQr, { margin: 0, width: 240 }).then(setQr).catch(() => setQr(""))
  }, [enlaceQr])

  return (
    <>
      {pagesData.map((page) => (
          <div
            key={`page-${page.numero}`}
            className="factura-a4-page bg-white text-black w-[210mm] min-h-[297mm] max-h-[297mm] p-[6mm_8mm] shadow-2xl border border-slate-300 font-sans text-xs flex flex-col justify-between"
            style={{
              boxSizing: "border-box",
              width: "210mm",
              height: "297mm",
              maxHeight: "297mm",
              overflow: "hidden",
            }}
          >
            <div>
              {/* ── 1. ENCABEZADO: DATOS DE LA EMPRESA & TIMBRADO SET ── */}
              <div className="grid grid-cols-12 gap-3 pb-1.5 border-b-2 border-black">
                {/* Lado Izquierdo: Emisor */}
                <div className="col-span-8 flex items-start gap-2.5">
                  <img
                    src={emp.logo || undefined}
                    alt={emp.nombre}
                    className="h-11 w-auto object-contain flex-shrink-0"
                    onError={(e) => {
                      (e.target as HTMLElement).style.display = "none"
                    }}
                  />
                  <div className="min-w-0">
                    <h1 className="font-black text-[12px] uppercase tracking-tight text-black leading-tight">
                      {emisor.razonSocial}
                    </h1>
                    <p className="font-bold text-[10.5px] text-black leading-tight">
                      {emisor.nombreFantasia}
                    </p>
                    <p className="text-[9px] text-gray-700 leading-tight mt-0.5">
                      {emisor.actividad}
                    </p>
                    <p className="text-[8.5px] text-gray-700 leading-tight">
                      {[emisor.direccion, emisor.ciudad].filter(Boolean).join(" · ")}
                    </p>
                    <p className="text-[8.5px] text-gray-700 font-mono">
                      {emisor.telefono && `Tel: ${emisor.telefono}`}
                    </p>
                  </div>
                </div>

                {/* Lado Derecho: Recuadro Oficial Timbrado SET con Foliado (sin solapamiento) */}
                <div className="col-span-4 border-2 border-black rounded p-1 text-center flex flex-col justify-center bg-gray-50">
                  {page.hojas > 1 && (
                    <div
                      style={{
                        backgroundColor: "#000000",
                        color: "#ffffff",
                        WebkitPrintColorAdjust: "exact",
                        printColorAdjust: "exact",
                      }}
                      className="font-black text-[8px] py-0.5 px-2 mb-1 rounded uppercase tracking-wider text-center"
                    >
                      HOJA {page.numero} DE {page.hojas}
                    </div>
                  )}
                  <div className="text-[8.5px] font-bold leading-tight">TIMBRADO Nº {numTimbrado}</div>
                  <div className="text-[7.5px] text-gray-600 leading-tight">
                    {timbradoVencimiento && `Válido hasta: ${timbradoVencimiento}`}
                  </div>
                  <div className="text-[9px] font-mono font-black mt-0.5 leading-tight">
                    RUC: {emisor.ruc}
                  </div>
                  <div
                    style={{
                      backgroundColor: "#000000",
                      color: "#ffffff",
                      WebkitPrintColorAdjust: "exact",
                      printColorAdjust: "exact",
                    }}
                    className="border border-black font-black text-[10px] py-0.5 my-0.5 uppercase tracking-widest text-center"
                  >
                    FACTURA
                  </div>
                  <div className="font-mono font-black text-[11px] tracking-tight">
                    Nº {sale.numero || `001-011-00${sale.id.slice(-5)}`}
                  </div>
                </div>
              </div>

              {/* ── 2. DATOS DEL CLIENTE / RECEPTOR (RECUADRO LEGAL) ── */}
              <div className="mt-1.5 border border-black rounded p-1.5 text-[9.5px] space-y-0.5 bg-white">
                <div className="grid grid-cols-12 gap-2">
                  <div className="col-span-7">
                    <span className="font-bold">Fecha de Emisión: </span>
                    <span className="font-mono">
                      {formatFechaFacturaPY(sale.fecha || sale.created_at)}
                    </span>
                    {isCredito && sale.fecha_vencimiento && (
                      <>
                        <span className="font-bold ml-3">Vencimiento: </span>
                        <span className="font-mono">{sale.fecha_vencimiento.slice(0, 10).split("-").reverse().join("/")}</span>
                      </>
                    )}
                  </div>
                  <div className="col-span-5 flex items-center justify-end gap-3">
                    <span className="font-bold">Condición:</span>
                    <label className="flex items-center gap-1 font-mono text-[9px]">
                      <span className="inline-block w-3 h-3 border border-black text-center leading-2.5 font-bold text-[8.5px]">
                        {!isCredito ? "X" : ""}
                      </span>
                      CONTADO
                    </label>
                    <label className="flex items-center gap-1 font-mono text-[9px]">
                      <span className="inline-block w-3 h-3 border border-black text-center leading-2.5 font-bold text-[8.5px]">
                        {isCredito ? "X" : ""}
                      </span>
                      CRÉDITO
                    </label>
                  </div>
                </div>

                <div className="grid grid-cols-12 gap-2 pt-0.5">
                  <div className="col-span-8">
                    <span className="font-bold">Nombre o Razón Social: </span>
                    <span className="uppercase font-semibold">{custName}</span>
                  </div>
                  <div className="col-span-4 text-right">
                    <span className="font-bold">R.U.C. / C.I. Nº: </span>
                    <span className="font-mono font-bold">{custRuc}</span>
                  </div>
                </div>

                <div className="grid grid-cols-12 gap-2 pt-0.5 text-[8.5px] text-gray-800">
                  <div className="col-span-8">
                    <span className="font-bold">Dirección: </span>
                    <span>{custAddress}</span>
                  </div>
                  <div className="col-span-4 text-right">
                    <span className="font-bold">Teléfono: </span>
                    <span>{custPhone}</span>
                  </div>
                </div>
              </div>

              {/* ── 3. TABLA OFICIAL DE ÍTEMS Y MERCADERÍAS ── */}
              <div className="mt-1.5 border border-black rounded overflow-hidden">
                <table className="w-full table-fixed text-[8.5px] border-collapse">
                  <thead>
                    <tr
                      style={{
                        backgroundColor: "#f3f4f6",
                        color: "#000000",
                        WebkitPrintColorAdjust: "exact",
                        printColorAdjust: "exact",
                      }}
                      className="border-b border-black font-bold text-center"
                    >
                      <th className="py-1 px-1 border-r border-black w-[6%]">CANT.</th>
                      <th className="py-1 px-1 border-r border-black w-[13%]">CÓDIGO</th>
                      <th className="py-1 px-1.5 border-r border-black text-left w-[37%]">
                        DESCRIPCIÓN DE MERCADERÍAS Y/O SERVICIOS
                      </th>
                      <th className="py-1 px-1 border-r border-black text-right w-[10%]">
                        PRECIO UNIT.
                      </th>
                      <th className="py-1 px-1 border-r border-black text-right w-[11%]">
                        EXENTAS
                      </th>
                      <th className="py-1 px-1 border-r border-black text-right w-[11%]">
                        5%
                      </th>
                      <th className="py-1 px-1 text-right w-[12%]">10%</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200">
                    {/* Apertura por transporte */}
                    {!page.primera && (
                      <FilaTransporte texto={`Transporte de la hoja ${page.numero - 1}`} valores={page.entra} borde="border-b" />
                    )}

                    {loadingItems ? (
                      <tr>
                        <td colSpan={7} className="py-6 text-center text-gray-500">
                          <Loader2 className="w-4 h-4 animate-spin inline mr-1" />
                          Cargando detalle de productos de la factura...
                        </td>
                      </tr>
                    ) : page.items.length === 0 ? (
                      <tr>
                        <td colSpan={7} className="py-6 text-center text-gray-500 italic">
                          Sin ítems cargados en el comprobante
                        </td>
                      </tr>
                    ) : (
                      page.items.map((item: any, idx: number) => {
                        const cant = Number(item.cantidad || 1)
                        const pu = Number(item.precio_unitario || item.precio || 0)
                        const { total: lineTotal, columna } = lineaFactura(item)
                        const exenta = columna === "exenta" ? lineTotal : 0
                        const v5 = columna === "iva5" ? lineTotal : 0
                        const v10 = columna === "iva10" ? lineTotal : 0

                        const itemCode =
                          item.codigo_barra ||
                          item.barcode ||
                          item.product_barcode ||
                          item.product_codigo_barra ||
                          item.product_sku ||
                          item.sku ||
                          (item.product_id ? String(item.product_id).slice(0, 8) : "—")

                        const itemDesc = item.descripcion || item.product_name || "Producto"

                        return (
                          <tr key={`item-${page.numero}-${idx}`} className="h-[15.5px] hover:bg-gray-50/50 text-[7.5px]">
                            <td className="py-0 px-1 border-r border-black text-center font-mono font-bold text-black text-[7.5px] leading-[15.5px]">
                              {cant}
                            </td>
                            <td className="py-0 px-1 border-r border-black font-mono text-[7.5px] text-black font-bold tracking-tighter leading-[15.5px] text-center truncate" title={itemCode}>
                              {itemCode}
                            </td>
                            <td className="py-0 px-1.5 border-r border-black uppercase font-bold text-black truncate leading-[15.5px] tracking-tight" title={itemDesc}>
                              {itemDesc}
                            </td>
                            <td className="py-0 px-1 border-r border-black text-right font-mono font-semibold text-black text-[7.5px] tabular-nums leading-[15.5px]">
                              {gsTabla(pu)}
                            </td>
                            <td className="py-0 px-1 border-r border-black text-right font-mono font-semibold text-black text-[7.5px] tabular-nums leading-[15.5px]">
                              {gsTabla(exenta)}
                            </td>
                            <td className="py-0 px-1 border-r border-black text-right font-mono font-semibold text-black text-[7.5px] tabular-nums leading-[15.5px]">
                              {gsTabla(v5)}
                            </td>
                            <td className="py-0 px-1 text-right font-mono font-bold text-black text-[7.5px] tabular-nums leading-[15.5px]">
                              {gsTabla(v10)}
                            </td>
                          </tr>
                        )
                      })
                    )}

                    {/* Renglones en blanco hasta completar la hoja */}
                    {Array.from({
                      length: page.enBlanco,
                    }).map((_, blankIdx) => (
                      <tr key={`blank-${page.numero}-${blankIdx}`} className="h-[15.5px] text-[7.5px] leading-[15.5px]">
                        <td className="py-0 px-1 border-r border-black text-center text-transparent select-none">&nbsp;</td>
                        <td className="py-0 px-1 border-r border-black text-transparent select-none">&nbsp;</td>
                        <td className="py-0 px-1.5 border-r border-black text-transparent select-none">&nbsp;</td>
                        <td className="py-0 px-1 border-r border-black text-transparent select-none">&nbsp;</td>
                        <td className="py-0 px-1 border-r border-black text-transparent select-none">&nbsp;</td>
                        <td className="py-0 px-1 border-r border-black text-transparent select-none">&nbsp;</td>
                        <td className="py-0 px-1 text-transparent select-none">&nbsp;</td>
                      </tr>
                    ))}

                    {/* Fila de arrastre al folio siguiente */}
                    {!page.ultima && (
                      <FilaTransporte texto={`Transporte a la hoja ${page.numero + 1}`} valores={page.sale} borde="border-t" />
                    )}
                  </tbody>
                  <tfoot>
                    <tr
                      style={{ backgroundColor: "#f3f4f6", WebkitPrintColorAdjust: "exact", printColorAdjust: "exact" }}
                      className="border-t border-black font-bold text-[8px]"
                    >
                      <td colSpan={4} className="py-0.5 px-1.5 border-r border-black text-right">
                        {page.ultima
                          ? "SUBTOTALES GENERALES:"
                          : `ACUMULADO HASTA LA HOJA ${page.numero} (GS. ${gsTabla(sumaColumnas(page.sale))}):`}
                      </td>
                      <td className="py-0.5 px-1 border-r border-black text-right font-mono">{gsTabla(page.sale.exenta)}</td>
                      <td className="py-0.5 px-1 border-r border-black text-right font-mono">{gsTabla(page.sale.iva5)}</td>
                      <td className="py-0.5 px-1 text-right font-mono">{gsTabla(page.sale.iva10)}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>

              {/* ── 5. TOTAL A PAGAR EN NÚMEROS Y EN LETRAS ── */}
              {page.ultima ? (
                <div className="mt-1 border-2 border-black rounded p-1 bg-white space-y-0.5">
                  <div className="flex items-center justify-between">
                    <div className="text-[9px] text-gray-700">
                      <span className="font-bold">TOTAL A PAGAR EN GUARANÍES:</span>
                    </div>
                    <div className="font-mono font-black text-sm text-black">
                      Gs. {gsTabla(desglose.totalFactura)}
                    </div>
                  </div>
                  <div className="text-[8.5px] border-t border-gray-300 pt-0.5">
                    <span className="font-bold">SON: </span>
                    <span className="font-mono uppercase font-bold text-gray-900">
                      {numeroALetras(desglose.totalFactura)} GUARANÍES
                    </span>
                  </div>
                </div>
              ) : (
                <div className="mt-1 border border-dashed border-gray-400 rounded p-1 bg-gray-50 text-center text-[8.5px] text-gray-600 font-bold">
                  PASA A LA HOJA {page.numero + 1} DE {page.hojas} · TOTALIZACIÓN Y LIQUIDACIÓN EN LA ÚLTIMA HOJA
                </div>
              )}

              {/* ── 6. LIQUIDACIÓN DEL IVA (DNIT / SET) ── */}
              {page.ultima ? (
                <div
                  style={{
                    backgroundColor: "#f9fafb",
                    color: "#000000",
                    WebkitPrintColorAdjust: "exact",
                    printColorAdjust: "exact",
                  }}
                  className="mt-1 border border-black rounded p-1 text-[8.5px] grid grid-cols-12 gap-2"
                >
                  <div className="col-span-3 font-bold">
                    LIQUIDACIÓN DEL I.V.A.:
                  </div>
                  <div className="col-span-3">
                    <span className="font-semibold">(5%): </span>
                    <span className="font-mono font-bold">Gs. {gsTabla(desglose.iva5)}</span>
                  </div>
                  <div className="col-span-3">
                    <span className="font-semibold">(10%): </span>
                    <span className="font-mono font-bold">Gs. {gsTabla(desglose.iva10)}</span>
                  </div>
                  <div className="col-span-3 text-right">
                    <span className="font-bold">TOTAL I.V.A.: </span>
                    <span className="font-mono font-black">Gs. {gsTabla(desglose.totalIva)}</span>
                  </div>
                </div>
              ) : (
                <div className="mt-1 border border-gray-300 rounded p-1 text-[8px] text-center text-gray-400 italic">
                  Liquidación del I.V.A. consolidada al cierre en la Hoja {page.hojas}
                </div>
              )}
            </div>

            {/* ── 7. PIE DE PÁGINA LEGAL & CONTROL TRIBUTARIO (SEGURO CONTRA CORTES) ── */}
            <div className="mt-1.5 pt-1 border-t border-dashed border-gray-400 text-[8px] text-gray-700">
              <div className="flex items-center justify-between">
                <div>
                  <p className="font-bold uppercase tracking-wider text-black">
                    {copia || <>ORIGINAL: Comprador &nbsp;·&nbsp; DUPLICADO: Archivo Tributario</>} &nbsp;
                    <span className="font-mono text-gray-600">
                      (Hoja {page.numero} de {page.hojas})
                    </span>
                  </p>
                  <p className="text-gray-500">
                    {conQr ? "KuDE: representación gráfica de la factura electrónica. Consultala en ekuatia.set.gov.py/consultas" : `Autorizado como Autoimpresor por Resolución SET / DNIT Nº ${numTimbrado}`}
                  </p>
                </div>
                <div className="text-right font-mono text-[8px] text-gray-400">
                  ID VENTA: {sale.id.slice(0, 12)}
                </div>
              </div>

              {/* Factura electrónica: CDC y QR */}
              {conQr && page.ultima && (
                <div data-cdc className="mt-0.5 flex items-center gap-2 rounded border border-black p-1 text-[7.5px] text-black">
                  {qr && <img src={qr} alt="QR de la factura electrónica" className="h-[25mm] w-[25mm] shrink-0" />}
                  <div><b>CDC: </b><span className="font-mono font-bold">{sale.cdc!.replace(/(.{4})(?=.)/g, "$1 ")}</span></div>
                </div>
              )}
              {sale.cdc && !conQr && page.ultima && (
                <div className="mt-0.5 p-1 bg-blue-50 border border-blue-200 rounded flex items-center justify-between text-[7.5px]">
                  <div>
                    <span className="font-bold text-blue-900">CDC SIFEN: </span>
                    <span className="font-mono text-blue-950 font-bold">{sale.cdc}</span>
                  </div>
                  <div className="text-blue-700 font-mono">e-Kuatia SET</div>
                </div>
              )}
            </div>
          </div>
      ))}
    </>
  )
}
