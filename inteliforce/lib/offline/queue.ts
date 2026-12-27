// lib/offline/queue.ts
import { offlineDb, OfflineQueueItem } from './db';
import { syncOfflineQueue } from './sync';
import { useAuth } from '../auth';

export async function enqueueOfflineOperation(
  op_type: OfflineQueueItem['op_type'],
  payload: unknown,
  pedido?: { titulo: string; total: number }
): Promise<string> {
  const repId = useAuth.getState().user?.sales_rep_id;
  if (!repId) throw new Error('Volvé a ingresar para guardar esta operación');
  return offlineDb.enqueue(repId, op_type, payload, pedido);
}

export async function enqueueOfflineMedia(
  visit_id: string,
  tipo: 'foto' | 'video',
  local_path: string
): Promise<string> {
  return offlineDb.enqueueMedia(visit_id, tipo, local_path);
}

export { syncOfflineQueue };
