import * as FileSystem from 'expo-file-system/legacy';
import * as BackgroundFetch from 'expo-background-fetch';
import * as TaskManager from 'expo-task-manager';
import Constants, { ExecutionEnvironment } from 'expo-constants';
import { config } from '@/constants/config';
import { getAuthToken } from '../auth';
import { offlineDb } from './db';
import { enviarPendientes } from './envio';

const isExpoGo =
  Constants.executionEnvironment === ExecutionEnvironment.StoreClient ||
  (Constants as any)?.appOwnership === 'expo';

export const BACKGROUND_SYNC_TASK = 'INTELIFORCE_BACKGROUND_SYNC';

async function syncPendingMedia() {
  const pendingMedia = await offlineDb.getPendingMedia(5);
  const token = await getAuthToken();

  for (const media of pendingMedia) {
    try {
      await offlineDb.setMediaStatus(media.id, 'uploading');

      const fileInfo = await FileSystem.getInfoAsync(media.local_path);
      if (!fileInfo.exists) {
        // Archivo local ya no existe
        await offlineDb.setMediaStatus(media.id, 'failed');
        continue;
      }

      const uploadUrl = `${config.apiBaseUrl}/visits/${media.visit_id}/media`;

      const uploadResult = await FileSystem.uploadAsync(uploadUrl, media.local_path, {
        fieldName: 'file',
        httpMethod: 'POST',
        uploadType: FileSystem.FileSystemUploadType.MULTIPART,
        parameters: {
          tipo: media.tipo,
        },
        headers: {
          Accept: 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
      });

      if (uploadResult.status >= 200 && uploadResult.status < 300) {
        await offlineDb.setMediaStatus(media.id, 'done');
        // Solo la copia propia; un original de la galería no se toca.
        if (media.local_path.includes('/pendiente_')) await FileSystem.deleteAsync(media.local_path, { idempotent: true });
      } else {
        await offlineDb.incrementMediaAttempt(media.id);
        await offlineDb.setMediaStatus(media.id, 'pending');
      }
    } catch {
      await offlineDb.incrementMediaAttempt(media.id);
      await offlineDb.setMediaStatus(media.id, 'pending');
    }
  }
}

let turno: Promise<unknown> = Promise.resolve();

/** De a un envío por vez: el que llega mientras otro corre espera su turno y manda lo que haya quedado. */
export function syncOfflineQueue(): Promise<{ processed: number; errors: number }> {
  const correr = async () => {
    const r = await enviarPendientes();
    if (r.errors === 0) await syncPendingMedia();
    return r;
  };
  const esta = turno.then(correr, correr);
  turno = esta;
  return esta;
}

// Registrar tarea con TaskManager
TaskManager.defineTask(BACKGROUND_SYNC_TASK, async () => {
  try {
    const res = await syncOfflineQueue();
    return res.processed > 0
      ? BackgroundFetch.BackgroundFetchResult.NewData
      : BackgroundFetch.BackgroundFetchResult.NoData;
  } catch {
    return BackgroundFetch.BackgroundFetchResult.Failed;
  }
});

export async function registerBackgroundSync() {
  if (isExpoGo) {
    return;
  }
  try {
    const isRegistered = await TaskManager.isTaskRegisteredAsync(BACKGROUND_SYNC_TASK);
    if (!isRegistered) {
      await BackgroundFetch.registerTaskAsync(BACKGROUND_SYNC_TASK, {
        minimumInterval: 60, // 60 segundos
        stopOnTerminate: false,
        startOnBoot: true,
      });
    }
  } catch (err: any) {
    console.warn('No se pudo registrar background sync:', err?.message);
  }
}

