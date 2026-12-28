// hooks/useCatalogo.ts — productos, precios y actividades bajados al celular (GET /paquete).
import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { offlineDb } from '@/lib/offline/db';
import { ActividadInput } from '@/lib/actividades';
import { ClientePaquete, Escala, Habitual, ProductoPaquete, escalaPara, precioEn } from '@/lib/precios';

export interface Paquete {
  generado: string;
  productos: ProductoPaquete[];
  clientes: Record<string, ClientePaquete>;
  actividades: ActividadInput[];
  motivos_no_venta: { codigo: number; concepto: string }[];
}

export interface ProductoCliente {
  id: string;
  sku: string;
  nombre: string;
  unidad_medida: string;
  linea_nombre: string | null;
  iva_tasa: number;
  stock: number;
  escala: Escala;
  precio_venta: number;
}

export type Sugerido = Habitual & { producto: ProductoCliente; actividad?: string };

/** Con señal baja lo último; sin señal usa lo guardado. Los totales salen siempre de acá, haya señal o no. */
export function usePaquete() {
  const repId = useAuth((s) => s.user?.sales_rep_id ?? '');
  return useQuery({
    queryKey: ['paquete', repId],
    enabled: !!repId,
    retry: false,
    staleTime: 5 * 60 * 1000,
    gcTime: Infinity,
    networkMode: 'always',
    queryFn: async (): Promise<Paquete> => {
      try {
        const paquete = await api.get<Paquete>('/paquete');
        await offlineDb.guardar('paquete', repId, paquete);
        return paquete;
      } catch (err) {
        const guardado = await offlineDb.leer<Paquete>('paquete', repId);
        if (guardado) return guardado.datos;
        throw err;
      }
    },
  });
}

const SIN_ACTIVIDADES: ActividadInput[] = [];

/** Catálogo con los precios del cliente. Sin `customerId` muestra la lista general. */
export function useCatalogo(customerId: string | null | undefined) {
  const { data, isLoading, error } = usePaquete();
  const cliente = customerId ? data?.clientes[customerId] : undefined;

  const productos = useMemo(() => {
    const out: ProductoCliente[] = [];
    for (const p of data?.productos ?? []) {
      const escala = escalaPara(p, cliente);
      if (escala.length) out.push({ ...p, escala, precio_venta: precioEn(escala, 1) });
    }
    // Lo que se puede vender va primero; dentro de cada grupo sigue el orden por nombre.
    return out.sort((a, b) => Number(b.stock > 0) - Number(a.stock > 0));
  }, [data, cliente]);

  const usadas = useMemo(
    () => (cliente?.actividades ?? []).flatMap((id) => data?.actividades.find((a) => a.id === id) ?? []),
    [data, cliente]
  );

  const sugeridos = useMemo(() => {
    const porId = new Map(productos.map((p) => [p.id, p]));
    return (cliente?.habituales ?? []).flatMap((r): Sugerido[] => {
      const producto = porId.get(r.product_id);
      if (!producto || producto.stock < 1) return [];
      const actividad = usadas.find((a) => a.producto_ids.includes(r.product_id))?.nombre;
      return [{ ...r, producto, actividad, cantidad: Math.min(Math.max(1, Math.round(r.cantidad)), Math.floor(producto.stock)) }];
    });
  }, [productos, cliente, usadas]);

  return {
    productos,
    sugeridos,
    /** Actividades vigentes que este cliente ya usó. */
    usadas,
    actividades: data?.actividades ?? SIN_ACTIVIDADES,
    generado: data?.generado,
    creditoHabilitado: !!cliente?.credito,
    /** Días de crédito registrados del cliente; uno mayor lo tiene que aprobar la oficina. */
    plazoCliente: cliente?.ficha?.dias_plazo || 15,
    /** El cliente no está en las rutas del vendedor: el celular no conoce su lista de precios. */
    clienteDesconocido: !!data && !!customerId && !cliente,
    isLoading,
    error,
  };
}

/** Todas las palabras tienen que estar en el nombre o el código; un código exacto sale primero. */
export function buscarProductos(productos: ProductoCliente[], texto: string, limite = 100): ProductoCliente[] {
  const palabras = texto.toLowerCase().split(/\s+/).filter(Boolean);
  if (palabras.length === 0) return productos.slice(0, limite);
  const codigo = palabras.join(' ');
  const hallados = productos.filter((p) => {
    const donde = `${p.nombre} ${p.sku}`.toLowerCase();
    return palabras.every((w) => donde.includes(w));
  });
  return hallados.sort((a, b) => Number(b.sku.toLowerCase() === codigo) - Number(a.sku.toLowerCase() === codigo)).slice(0, limite);
}
