// Precio de cada línea y totales del pedido, con los datos que el celular bajó del servidor (GET /paquete).
import { ivaIncluido, porcentajeDe } from './money';

/** [[desde, precio], …] ascendente: precio unitario según la cantidad. */
export type Escala = [number, number][];

export interface ProductoPaquete {
  id: string;
  sku: string;
  nombre: string;
  unidad_medida: string;
  linea_nombre: string | null;
  iva_tasa: number;
  stock: number;
  /** Por política de precios del cliente (clientes.LISTA del sistema anterior). */
  escalas: Record<string, Escala>;
}

export interface ClientePaquete {
  politica: number;
  /** Habilitado a comprar a crédito en la preventa (clientes.LIMAUT del sistema anterior). */
  credito: boolean;
  /** Porcentaje especial por producto: positivo es recargo, negativo descuento. */
  especiales: Record<string, number>;
  /** Datos del cliente y su crédito al bajar el paquete. Falta en paquetes guardados por una versión anterior. */
  ficha?: FichaCliente;
  /** Ids de las actividades vigentes que ya usó en los últimos 60 días, la más usada primero. */
  actividades?: string[];
  /** Lo que lleva casi siempre, lo más habitual primero. */
  habituales?: Habitual[];
  /** Orden de visita por día de la semana (0 = domingo). */
  visitas?: Record<string, number>;
}

export interface Habitual {
  product_id: string;
  cantidad: number;
  /** Lo llevó en `veces` de sus `compras` de los últimos 180 días. */
  veces: number;
  compras: number;
  hace_dias: number;
}

export interface FichaCliente {
  razon_social: string;
  nombre_fantasia?: string | null;
  ruc?: string | null;
  ci?: string | null;
  codigo_interno?: string | null;
  direccion?: string;
  telefono?: string;
  latitud?: number | null;
  longitud?: number | null;
  credito_limite: number;
  credito_usado: number;
  saldo_disponible: number;
  dias_plazo?: number;
  documentos_vencidos: number;
  deuda_pendiente: number;
}

export function escalaPara(producto: ProductoPaquete, cliente?: ClientePaquete): Escala {
  const escala = producto.escalas[String(cliente?.politica ?? 0)] ?? [];
  const pct = cliente?.especiales[producto.id];
  return pct ? escala.map(([desde, precio]) => [desde, porcentajeDe(precio, 100 + pct)]) : escala;
}

export function precioEn(escala: Escala, cantidad: number): number {
  let precio = escala[0]?.[1] ?? 0;
  for (const [desde, valor] of escala) if (cantidad >= desde) precio = valor;
  return precio;
}

export interface LineaTotal {
  cantidad: number;
  precio: number;
  descuento: number;
  iva_tasa: number;
}

/** Mismo cálculo que el servidor: total e IVA línea por línea. */
export function totales(lineas: LineaTotal[]) {
  const r = { bruto: 0, descuento: 0, total: 0, iva10: 0, iva5: 0, gravada10: 0, gravada5: 0, exenta: 0 };
  for (const l of lineas) {
    const bruto = Math.ceil(l.precio * l.cantidad);
    const total = Math.max(0, bruto - Math.ceil(l.descuento * l.cantidad));
    const iva = ivaIncluido(total, l.iva_tasa);
    r.bruto += bruto;
    r.descuento += bruto - total;
    r.total += total;
    if (l.iva_tasa === 10) { r.iva10 += iva; r.gravada10 += total - iva; }
    else if (l.iva_tasa === 5) { r.iva5 += iva; r.gravada5 += total - iva; }
    else r.exenta += total;
  }
  return r;
}
