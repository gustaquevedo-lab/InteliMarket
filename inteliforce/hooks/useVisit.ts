// hooks/useVisit.ts
import { create } from 'zustand';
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

interface ActiveVisitState {
  visitId: string | null;
  customerId: string | null;
  customerName: string | null;
  startTime: number | null;
  cart: CartItem[];
  /** Pedidos confirmados en esta visita, enviados o guardados. */
  pedidos: number;

  // Actions
  startVisit: (visitId: string, customerId: string, customerName: string) => void;
  endVisit: () => void;

  // Cart actions
  addToCart: (product: ProductoCliente, cantidad?: number) => void;
  updateCartQty: (productId: string, cantidad: number) => void;
  removeFromCart: (productId: string) => void;
  setActividad: (productIds: string[], actividadId: string | null) => void;
  clearCart: () => void;
  pedidoConfirmado: () => void;
  hydrateCartFromSuggestions: (products: ProductoCliente[]) => void;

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

export const useVisit = create<ActiveVisitState>((set, get) => ({
  visitId: null,
  customerId: null,
  customerName: null,
  startTime: null,
  cart: [],
  pedidos: 0,

  startVisit: (visitId, customerId, customerName) => {
    set({
      visitId,
      customerId,
      customerName,
      startTime: Date.now(),
      cart: [],
      pedidos: 0,
    });
  },

  endVisit: () => {
    set({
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

  hydrateCartFromSuggestions: (products) => {
    set({ cart: products.map((p) => lineaDe(p, 1)) });
  },

  getCartTotal: () => {
    return get().cart.reduce((sum, item) => sum + item.precio_unitario * item.cantidad, 0);
  },

  getCartItemCount: () => {
    return get().cart.reduce((sum, item) => sum + item.cantidad, 0);
  },
}));
