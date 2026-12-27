// lib/jornada.ts — entrada, pausas y salida del día, también sin señal.
import { api, isNetworkError } from './api';
import { useAuth } from './auth';
import { offlineDb } from './offline/db';
import { enqueueOfflineOperation } from './offline/queue';

type Tipo = 'entrada' | 'salida' | 'almuerzo_inicio' | 'almuerzo_fin';

const ESTADO: Record<Tipo, string> = {
  entrada: 'en_jornada',
  salida: 'jornada_cerrada',
  almuerzo_inicio: 'en_pausa',
  almuerzo_fin: 'en_jornada',
};

const hoy = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Asuncion' }).format(new Date());
const repId = () => useAuth.getState().user?.sales_rep_id ?? '';

interface JornadaGuardada {
  dia: string;
  datos: { estado_jornada: string };
}

async function guardada(): Promise<JornadaGuardada['datos'] | null> {
  const g = await offlineDb.leer<JornadaGuardada>('jornada', repId());
  return g?.datos.dia === hoy() ? g.datos.datos : null;
}

/** La jornada de hoy. Sin señal, o con marcaciones que todavía no salieron, vale lo que sabe el celular. */
export async function leerJornada<T extends { estado_jornada: string }>(): Promise<T> {
  const local = await guardada();
  const sinEnviar = (await offlineDb.getPendingQueue(repId())).some((o) => o.op_type === 'punch');
  if (local && sinEnviar) return local as T;
  try {
    const datos = await api.get<T>('/attendance/today');
    await offlineDb.guardar('jornada', repId(), { dia: hoy(), datos });
    return datos;
  } catch (err) {
    if (local) return local as T;
    throw err;
  }
}

/** Devuelve el mensaje para el vendedor. */
export async function marcarJornada(
  tipo: Tipo,
  loc: { latitude: number; longitude: number; accuracy: number } | null | undefined
): Promise<string> {
  const payload = {
    tipo,
    lat: loc?.latitude ?? null,
    lng: loc?.longitude ?? null,
    accuracy: loc?.accuracy ?? null,
    offline_at: new Date().toISOString(),
    client_op_id: `jor_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`,
  };
  try {
    return (await api.post<{ mensaje: string }>('/attendance/punch', payload)).mensaje;
  } catch (err) {
    if (!isNetworkError(err)) throw err;
    await enqueueOfflineOperation('punch', payload);
    const hora = new Date().toLocaleTimeString('en-GB', { timeZone: 'America/Asuncion', hour: '2-digit', minute: '2-digit' });
    await offlineDb.guardar('jornada', repId(), {
      dia: hoy(),
      datos: {
        ...(await guardada()),
        estado_jornada: ESTADO[tipo],
        ...(tipo === 'entrada' && { hora_entrada: hora }),
        ...(tipo === 'salida' && { hora_salida: hora }),
      },
    });
    return 'Quedó guardada en el celular con la hora de ahora. Se envía sola cuando vuelva la señal.';
  }
}
