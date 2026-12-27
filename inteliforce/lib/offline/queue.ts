// lib/offline/queue.ts
import * as FileSystem from 'expo-file-system/legacy';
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
  // La cámara deja la foto en una carpeta temporal que el teléfono vacía cuando le falta espacio:
  // hasta que haya señal se guarda una copia propia.
  const ext = local_path.split('?')[0].match(/\.\w+$/)?.[0] ?? (tipo === 'video' ? '.mp4' : '.jpg');
  const copia = `${FileSystem.documentDirectory}pendiente_${Date.now()}_${Math.random().toString(36).slice(2, 8)}${ext}`;
  await FileSystem.copyAsync({ from: local_path, to: copia });
  return offlineDb.enqueueMedia(visit_id, tipo, copia);
}

export { syncOfflineQueue };
