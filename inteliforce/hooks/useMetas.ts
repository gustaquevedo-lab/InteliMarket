// hooks/useMetas.ts — ventas y meta del mes. Sin señal, lo último recibido con su hora; nunca un cero inventado.
import { useQuery } from '@tanstack/react-query';
import { api, isNetworkError } from '@/lib/api';
import { offlineDb } from '@/lib/offline/db';
import { useAuth } from '@/hooks/useAuth';

export type Metas<T> = { datos: T | null; guardado: number | null };

const mismoMes = (a: Date, b: Date) => a.getMonth() === b.getMonth() && a.getFullYear() === b.getFullYear();

export function useMetas<T>() {
  const rep = useAuth().user?.sales_rep_id ?? '';
  return useQuery<Metas<T>>({
    queryKey: ['vendedor-metas', rep],
    staleTime: 60 * 1000,
    retry: 1,
    queryFn: async () => {
      try {
        const datos = await api.get<T>('/me/targets');
        offlineDb.guardar('metas', rep, datos).catch(() => {});
        return { datos, guardado: null };
      } catch (e) {
        if (!isNetworkError(e)) throw e;
        const local = await offlineDb.leer<T>('metas', rep);
        // Lo de un mes anterior no sirve para este.
        return local && mismoMes(new Date(local.guardado), new Date()) ? local : { datos: null, guardado: null };
      }
    },
  });
}
