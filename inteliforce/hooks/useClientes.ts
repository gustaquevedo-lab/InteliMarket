// hooks/useClientes.ts — cartera, ruta del día y ficha del cliente, con lo guardado cuando no hay señal.
import { useMemo } from 'react';
import { QueryClient, useQuery } from '@tanstack/react-query';
import { api, isNetworkError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { FichaCliente } from '@/lib/precios';
import { offlineDb } from '@/lib/offline/db';
import { RouteStop } from '@/components/visita/VisitCard';
import { Paquete, usePaquete } from './useCatalogo';

export type ClienteCartera = FichaCliente & { customer_id: string };
type EstadoVisita = NonNullable<RouteStop['estado']>;

const CLAVE_RUTA = ['vendedor-routes-today'];
const repActual = () => useAuth.getState().user?.sales_rep_id ?? '';
const esDeHoy = (ms: number) => new Date(ms).toDateString() === new Date().toDateString();

/** Todos los clientes de las rutas del vendedor, no solo los de hoy. */
export function useCartera() {
  const { data, isLoading, error } = usePaquete();
  const clientes = useMemo(() => {
    const out: ClienteCartera[] = [];
    for (const [customer_id, c] of Object.entries(data?.clientes ?? {})) {
      if (c.ficha) out.push({ customer_id, ...c.ficha });
    }
    return out.sort((a, b) => a.razon_social.localeCompare(b.razon_social, 'es'));
  }, [data]);
  return { clientes, isLoading, error };
}

/** Todas las palabras tienen que estar en el nombre, la dirección, el código, el RUC o la cédula. */
export function buscarClientes<T extends Partial<FichaCliente>>(clientes: T[], texto: string): T[] {
  const palabras = texto.toLowerCase().split(/\s+/).filter(Boolean);
  if (palabras.length === 0) return clientes;
  return clientes.filter((c) => {
    const donde = [c.razon_social, c.nombre_fantasia, c.direccion, c.codigo_interno, c.ruc, c.ci].join(' ').toLowerCase();
    return palabras.every((w) => donde.includes(w));
  });
}

async function rutaGuardada(repId: string): Promise<RouteStop[]> {
  const ruta = await offlineDb.leer<RouteStop[]>('ruta', repId);
  if (ruta && esDeHoy(ruta.guardado)) return ruta.datos;
  // Empezó el día sin señal: la ruta de hoy sale de los días de visita que trae el paquete.
  const paquete = (await offlineDb.leer<Paquete>('paquete', repId))?.datos;
  const dia = String(new Date().getDay());
  return Object.entries(paquete?.clientes ?? {})
    .flatMap(([customer_id, c]) =>
      c.ficha && c.visitas?.[dia]
        ? [{ customer_id, ...c.ficha, orden_visita: c.visitas[dia], estado: 'pendiente' as const }]
        : []
    )
    .sort((a, b) => a.orden_visita - b.orden_visita);
}

export function useRutaHoy() {
  return useQuery<RouteStop[]>({
    queryKey: CLAVE_RUTA,
    staleTime: 60 * 1000,
    retry: 1,
    networkMode: 'always',
    queryFn: async () => {
      const repId = repActual();
      const previa = await rutaGuardada(repId);
      try {
        const [paradas, visitas] = await Promise.all([
          api.get<RouteStop[]>('/me/routes/today'),
          api.get<{ customer_id: string; estado: EstadoVisita }[]>('/visits/today').catch(() => []),
        ]);
        // Vienen de la más nueva a la más vieja: al revés, queda la última. Lo que todavía no se envió vale por lo guardado acá.
        const estados = new Map(previa.map((p) => [p.customer_id, p.estado]));
        [...visitas].reverse().forEach((v) => estados.set(v.customer_id, v.estado));
        const ruta = paradas.map((p) => ({ ...p, estado: estados.get(p.customer_id) ?? ('pendiente' as const) }));
        await offlineDb.guardar('ruta', repId, ruta);
        return ruta;
      } catch (e) {
        if (!isNetworkError(e)) throw e;
        return previa;
      }
    },
  });
}

/** Muestra enseguida en la ruta cómo quedó la visita, sin esperar a que se envíe. */
export async function marcarVisita(cola: QueryClient, customerId: string, estado: EstadoVisita) {
  const repId = repActual();
  const ruta = (cola.getQueryData<RouteStop[]>(CLAVE_RUTA) ?? (await rutaGuardada(repId))).map((p) =>
    p.customer_id === customerId ? { ...p, estado } : p
  );
  cola.setQueryData(CLAVE_RUTA, ruta);
  await offlineDb.guardar('ruta', repId, ruta);
}

/** Ficha completa con señal. Sin señal, `parcial`: los datos y el crédito del paquete, con la hora en que se bajó. */
export function useCliente360<T extends object>(customerId: string | undefined) {
  return useQuery<T & { parcial?: string }>({
    queryKey: ['customer-360', customerId],
    enabled: Boolean(customerId),
    networkMode: 'always',
    retry: 1,
    queryFn: async () => {
      try {
        return await api.get<T>(`/customers/${customerId}/360`);
      } catch (e) {
        const paquete = isNetworkError(e) ? (await offlineDb.leer<Paquete>('paquete', repActual()))?.datos : undefined;
        const ficha = paquete?.clientes[customerId!]?.ficha;
        if (!ficha) throw e;
        return { ...ficha, customer_id: customerId, parcial: paquete!.generado } as unknown as T & { parcial: string };
      }
    },
  });
}
