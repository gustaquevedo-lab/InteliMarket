// Envío de lo que quedó guardado en el celular. Separado de sync.ts para poder probarlo sin teléfono.
import { api, mensajeDe, sinConexion } from '../api';
import { config } from '@/constants/config';
import { useAuth } from '../auth';
import { offlineDb, OfflineQueueItem, RespuestaPedido } from './db';

async function ejecutar(item: OfflineQueueItem): Promise<Partial<RespuestaPedido> | void> {
  const payload = JSON.parse(item.payload);
  switch (item.op_type) {
    case 'create_order':
      return api.post<RespuestaPedido>('/orders', payload);
    case 'checkin':
      // Ya se le mostró al vendedor como registrada: si está lejos, queda anotado en la visita en vez de perderse.
      await api.post('/visits', { ...payload, fuera_de_rango: true });
      return;
    case 'checkout': {
      const { visit_id, ...rest } = payload;
      await api.patch(`/visits/${visit_id}/checkout`, rest);
      return;
    }
    case 'create_incident': {
      const { visit_id, ...rest } = payload;
      await api.post(`/visits/${visit_id}/incidents`, rest);
      return;
    }
    case 'upsert_lot_expiry': {
      const { customer_id, visit_id, items } = payload;
      await api.put(`/customers/${customer_id}/lot-expiry?visit_id=${visit_id}`, items);
      return;
    }
    case 'punch':
      await api.post('/attendance/punch', payload);
      return;
    case 'register_device':
      await api.post('/devices/register', payload);
      return;
    case 'tracking_log':
      return;
  }
}

/** Envía en orden todo lo pendiente del vendedor que tiene la sesión abierta. */
export async function enviarPendientes(): Promise<{ processed: number; errors: number }> {
  const repId = useAuth.getState().user?.sales_rep_id;
  if (!repId) return { processed: 0, errors: 0 };
  let processed = 0;
  let errors = 0;
  await offlineDb.recuperarInterrumpidos();
  for (const item of await offlineDb.getPendingQueue(repId)) {
    await offlineDb.setQueueStatus(item.id, 'syncing');
    try {
      await offlineDb.marcarEnviado(item.id, (await ejecutar(item)) ?? undefined);
      processed++;
    } catch (err: any) {
      errors++;
      // Sin red, servidor caído o sesión vencida: nada está mal con el pedido, espera a la próxima.
      if (sinConexion(err) || err?.status === 401) {
        await offlineDb.anotarError(item.id, 'pending', mensajeDe(err), false);
        break;
      }
      // Un rechazo (4xx) no cambia por insistir; una falla del servidor (500) se reintenta algunas veces.
      const reintentar = !(err?.status >= 400 && err?.status < 500) && item.attempts < config.sync.maxRetries;
      await offlineDb.anotarError(item.id, reintentar ? 'pending' : 'failed', mensajeDe(err), true);
    }
  }
  await offlineDb.limpiarEnviados();
  return { processed, errors };
}
