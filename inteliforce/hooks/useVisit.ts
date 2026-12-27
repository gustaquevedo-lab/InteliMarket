// hooks/useVisit.ts
import Storage from 'expo-sqlite/kv-store';
import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';
import { useAuth } from '@/lib/auth';
import { Escala, precioEn } from '@/lib/precios';
import { ProductoCliente } from '@/hooks/useCatalogo';

export interface CartItem {
  productId: string;
  sku?: string;
  nombre: string;
  /** Precio del cliente para la cantidad actual: cambia solo al cruzar una escala. */
  precio_unitario: number;
  escala: Escala;
  cantidad: number;
  stock?: number;
  iva_tasa: number;
  /** Actividad elegida por el vendedor para esta línea. */
  actividad_id?: string | null;
}

/** `visita`: con llegada registrada. `pedido`: pedido sin visita. `simulacion`: no se envía. */
export type TipoPedido = 'visita' | 'pedido' | 'simulacion';

interface ActiveVisitState {
  tipo: TipoPedido | null;
  repId: string | null;
  visitId: string | null;
  customerId: string | null;
  customerName: string | null;
  startTime: number | null;
  cart: CartItem[];
  /** Pedidos confirmados en esta visita, enviados o guardados. */
  pedidos: number;

  // Actions
  startVisit: (visitId: string, customerId: string, customerName: string, tipo?: TipoPedido) => void;
  endVisit: () => void;

  // Cart actions
  addToCart: (product: ProductoCliente, cantidad?: number) => void;
  updateCartQty: (productId: string, cantidad: number) => void;
  removeFromCart: (productId: string) => void;
  setActividad: (productIds: string[], actividadId: string | null) => void;
  clearCart: () => void;
  pedidoConfirmado: () => void;

  // Computed total
  getCartTotal: () => number;
  getCartItemCount: () => number;
}

const lineaDe = (p: ProductoCliente, cantidad: number): CartItem => ({
  productId: p.id,
  sku: p.sku,
  nombre: p.nombre,
  precio_unitario: precioEn(p.escala, cantidad),
  escala: p.escala,
  cantidad,
  stock: p.stock,
  iva_tasa: p.iva_tasa,
});

export const useVisit = create<ActiveVisitState>()(persist((set, get) => ({
  tipo: null,
  repId: null,
  visitId: null,
  customerId: null,
  customerName: null,
  startTime: null,
  cart: [],
  pedidos: 0,

  startVisit: (visitId, customerId, customerName, tipo = 'visita') => {
    const { cart, customerId: anterior, tipo: tipoAnterior } = get();
    set({
      tipo,
      repId: useAuth.getState().user?.sales_rep_id ?? null,
      visitId,
      customerId,
      customerName,
      startTime: Date.now(),
      // Si ya venía armando el pedido de este cliente, al registrar la llegada no lo pierde.
      cart: anterior === customerId && tipoAnterior === 'pedido' ? cart : [],
      pedidos: 0,
    });
  },

  endVisit: () => {
    set({
      tipo: null,
      visitId: null,
      customerId: null,
      customerName: null,
      startTime: null,
      cart: [],
      pedidos: 0,
    });
  },

  addToCart: (product, cantidad = 1) => {
    const { cart, updateCartQty } = get();
    const actual = cart.find((i) => i.productId === product.id);
    if (actual) updateCartQty(product.id, actual.cantidad + cantidad);
    else set({ cart: [...cart, lineaDe(product, cantidad)] });
  },

  updateCartQty: (productId, cantidad) => {
    const { cart } = get();
    if (cantidad <= 0) {
      set({ cart: cart.filter((i) => i.productId !== productId) });
      return;
    }
    set({
      cart: cart.map((i) =>
        i.productId === productId ? { ...i, cantidad, precio_unitario: precioEn(i.escala, cantidad) } : i
      ),
    });
  },

  removeFromCart: (productId) => {
    set({ cart: get().cart.filter((i) => i.productId !== productId) });
  },

  setActividad: (productIds, actividadId) => {
    set({
      cart: get().cart.map((i) => (productIds.includes(i.productId) ? { ...i, actividad_id: actividadId } : i)),
    });
  },

  clearCart: () => {
    set({ cart: [] });
  },

  pedidoConfirmado: () => {
    set({ cart: [], pedidos: get().pedidos + 1 });
  },

  getCartTotal: () => {
    return get().cart.reduce((sum, item) => sum + item.precio_unitario * item.cantidad, 0);
  },

  getCartItemCount: () => {
    return get().cart.reduce((sum, item) => sum + item.cantidad, 0);
  },
}), {
  // Si el teléfono cierra la app en medio de una visita, al volver sigue abierta y con el pedido cargado.
  name: 'visita_actual',
  storage: createJSONStorage(() => Storage),
  onRehydrateStorage: () => () => soltarSiEsDeOtro(),
  merge: (guardado, actual) => {
    const g = (guardado ?? {}) as Partial<ActiveVisitState>;
    const deHoy = !!g.startTime && new Date(g.startTime).toDateString() === new Date().toDateString();
    // De otro día queda la visita, para poder cerrarla, pero no los productos: sus precios ya no valen.
    return { ...actual, ...g, cart: deHoy ? g.cart ?? [] : [] };
  },
}));

/** En un teléfono compartido, lo que dejó abierto un vendedor no pasa al siguiente. */
function soltarSiEsDeOtro() {
  const usuario = useAuth.getState().user?.sales_rep_id;
  const { repId, endVisit } = useVisit.getState();
  if (usuario && repId && usuario !== repId) endVisit();
}
useAuth.subscribe(soltarSiEsDeOtro);
