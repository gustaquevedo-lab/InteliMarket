// hooks/usePedidoActual.ts — el pedido en curso con sus actividades, totales e IVA, igual en todas las pantallas.
import { useMemo } from 'react';
import { evaluar } from '@/lib/actividades';
import { totales } from '@/lib/precios';
import { useCatalogo } from './useCatalogo';
import { useVisit } from './useVisit';

export function usePedidoActual() {
  const cart = useVisit((s) => s.cart);
  const customerId = useVisit((s) => s.customerId);
  const catalogo = useCatalogo(customerId);
  const { actividades, productos } = catalogo;

  const calculo = useMemo(() => {
    const evaluadas = evaluar(
      cart.map((i) => ({
        product_id: i.productId,
        cantidad: i.cantidad,
        precio: i.precio_unitario,
        actividad_elegida: i.actividad_id ?? null,
      })),
      actividades
    );
    // `evaluar` devuelve primero las líneas del pedido, en el mismo orden, y después las bonificadas.
    const lineas = cart.map((item, i) => ({ ...item, resultado: evaluadas[i] }));
    const bonificadas = evaluadas.slice(cart.length).map((b) => ({
      product_id: b.product_id,
      actividad_id: b.actividad_id,
      cantidad: b.cantidad ?? 0,
      nombre: productos.find((p) => p.id === b.product_id)?.nombre ?? 'Producto bonificado',
      actividad: b.nombre_actividad ?? 'Bonificación',
    }));
    return {
      lineas,
      bonificadas,
      totales: totales(
        lineas.map((l) => ({
          cantidad: l.cantidad,
          precio: l.precio_unitario,
          descuento: l.resultado.descuento_unitario,
          iva_tasa: l.iva_tasa,
        }))
      ),
    };
  }, [cart, actividades, productos]);

  return { ...catalogo, ...calculo, cart, customerId };
}
