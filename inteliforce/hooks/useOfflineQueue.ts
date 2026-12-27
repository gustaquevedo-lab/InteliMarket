// hooks/useOfflineQueue.ts
import { useEffect, useCallback } from 'react';
import * as Network from 'expo-network';
import { useQueryClient } from '@tanstack/react-query';
import { create } from 'zustand';
import { offlineDb, PedidoLocal } from '@/lib/offline/db';
import { enqueueOfflineOperation, syncOfflineQueue } from '@/lib/offline/queue';
import { isNetworkError } from '@/lib/api';
import { useAuth } from '@/lib/auth';

interface EstadoCola {
  isConnected: boolean;
  pendingCount: number;
  failedCount: number;
  isSyncing: boolean;
}

// Un solo estado para toda la app: el aviso de arriba y las pantallas muestran siempre lo mismo.
const useCola = create<EstadoCola>(() => ({ isConnected: true, pendingCount: 0, failedCount: 0, isSyncing: false }));

async function contar() {
  const repId = useAuth.getState().user?.sales_rep_id;
  const { pendientes, fallidos } = repId ? await offlineDb.contar(repId) : { pendientes: 0, fallidos: 0 };
  useCola.setState({ pendingCount: pendientes, failedCount: fallidos });
  return pendientes;
}

export async function refrescarCola() {
  try {
    const net = await Network.getNetworkStateAsync();
    const isConnected = Boolean(net.isConnected && (net.isInternetReachable ?? true));
    useCola.setState({ isConnected });
    if ((await contar()) > 0 && isConnected && !useCola.getState().isSyncing) {
      useCola.setState({ isSyncing: true });
      await syncOfflineQueue();
      await contar();
    }
  } catch {
    // Error transitorio al leer el estado de la red: se vuelve a mirar en el próximo ciclo
  } finally {
    useCola.setState({ isSyncing: false });
  }
}

/**
 * Guarda el pedido en el celular y enseguida lo manda. Guardarlo antes evita perderlo si la app se cierra en el medio.
 * Devuelve cómo quedó: enviado (done), a la espera de señal (pending) o rechazado por el servidor (failed).
 */
export async function enviarPedido(payload: unknown, titulo: string, total: number): Promise<PedidoLocal> {
  const id = await enqueueOfflineOperation('create_order', payload, { titulo, total });
  if (useCola.getState().isConnected) await syncOfflineQueue().catch(() => {});
  await contar();
  return (await offlineDb.getEnvio(id))!;
}

/** Se monta una sola vez, en el aviso que está en todas las pantallas. */
export function useVigilarCola() {
  const consultas = useQueryClient();
  useEffect(() => {
    // Al volver la señal o terminar de enviar, las pantallas se ponen al día solas.
    const alCambiar = useCola.subscribe((ahora, antes) => {
      const volvio = ahora.isConnected && !antes.isConnected;
      const termino = ahora.pendingCount === 0 && antes.pendingCount > 0;
      if (volvio || termino) consultas.invalidateQueries();
    });
    refrescarCola();
    // Avisa el teléfono apenas cambia la red; la revisión periódica cubre lo que ese aviso no detecta.
    const red = Network.addNetworkStateListener(() => refrescarCola());
    const interval = setInterval(refrescarCola, 10000);
    return () => {
      alCambiar();
      red.remove();
      clearInterval(interval);
    };
  }, [consultas]);
}

export function useOfflineQueue() {
  const estado = useCola();

  /** Envía ahora si hay red; si no la hay o se cae en el intento, lo guarda para después. */
  const enqueueOrExecute = useCallback(
    async <T>(
      opType: Parameters<typeof enqueueOfflineOperation>[0],
      payload: unknown,
      executeFn: () => Promise<T>
    ): Promise<{ data?: T; queued: boolean }> => {
      // Con algo pendiente se respeta el orden: el cierre de una visita no puede llegar antes que la visita.
      if (useCola.getState().isConnected && useCola.getState().pendingCount === 0) {
        try {
          return { data: await executeFn(), queued: false };
        } catch (err) {
          if (!isNetworkError(err)) throw err;
        }
      }
      await enqueueOfflineOperation(opType, payload);
      await contar();
      return { queued: true };
    },
    []
  );

  return { ...estado, triggerSync: refrescarCola, enqueueOrExecute };
}
