// lib/offline/db.ts
import * as SQLite from 'expo-sqlite';

export interface OfflineQueueItem {
  id: string;
  /** Vendedor que hizo la operación: nunca se envía con la sesión de otro. */
  rep_id: string;
  op_type:
    | 'checkin'
    | 'checkout'
    | 'create_order'
    | 'create_incident'
    | 'upsert_lot_expiry'
    | 'register_device'
    | 'punch'
    | 'tracking_log';
  payload: string; // JSON
  /** Lo que se le muestra al vendedor de un pedido: cliente y total calculado en el celular. */
  titulo: string | null;
  total_local: number | null;
  /** Respuesta del servidor para un pedido enviado. */
  numero: string | null;
  total_servidor: number | null;
  estado_servidor: string | null;
  created_at: number;
  attempts: number;
  last_error: string | null;
  status: 'pending' | 'syncing' | 'done' | 'failed';
}

export type PedidoLocal = OfflineQueueItem;

export interface RespuestaPedido {
  numero: string;
  total: number;
  estado: string;
  /** Por qué espera aprobación o qué quedó pendiente por falta de mercadería. */
  motivo?: string | null;
}

export interface PendingMediaItem {
  id: string;
  visit_id: string;
  tipo: 'foto' | 'video';
  local_path: string;
  status: 'pending' | 'uploading' | 'done' | 'failed';
  attempts: number;
  created_at: number;
}

/** Datos bajados del servidor que se usan sin señal, cada uno en una fila JSON. */
type ClaveCache = 'paquete' | 'ruta' | 'jornada' | 'metas';

let abriendo: Promise<SQLite.SQLiteDatabase> | null = null;

// Una sola apertura aunque varias pantallas la pidan a la vez.
export function getDb(): Promise<SQLite.SQLiteDatabase> {
  abriendo ??= SQLite.openDatabaseAsync('inteliforce_v2.db')
    .then(async (db) => {
      await initSchema(db);
      return db;
    })
    .catch((err) => {
      abriendo = null;
      throw err;
    });
  return abriendo;
}

async function initSchema(db: SQLite.SQLiteDatabase) {
  await db.execAsync(`
    PRAGMA journal_mode = WAL;

    CREATE TABLE IF NOT EXISTS offline_queue (
      id TEXT PRIMARY KEY,
      rep_id TEXT NOT NULL,
      op_type TEXT NOT NULL,
      payload TEXT NOT NULL,
      titulo TEXT,
      total_local INTEGER,
      numero TEXT,
      total_servidor INTEGER,
      estado_servidor TEXT,
      created_at INTEGER NOT NULL,
      attempts INTEGER DEFAULT 0,
      last_error TEXT,
      status TEXT DEFAULT 'pending'
    );

    CREATE TABLE IF NOT EXISTS pending_media (
      id TEXT PRIMARY KEY,
      visit_id TEXT NOT NULL,
      tipo TEXT NOT NULL,
      local_path TEXT NOT NULL,
      status TEXT DEFAULT 'pending',
      attempts INTEGER DEFAULT 0,
      created_at INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS cache (
      clave TEXT PRIMARY KEY,
      json TEXT NOT NULL,
      guardado INTEGER NOT NULL
    );
  `);
}

const nuevoId = (prefijo: string) => `${prefijo}_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;

export const offlineDb = {
  enqueue: async (
    rep_id: string,
    op_type: OfflineQueueItem['op_type'],
    payload: unknown,
    pedido?: { titulo: string; total: number }
  ): Promise<string> => {
    const db = await getDb();
    const id = nuevoId('op');
    await db.runAsync(
      `INSERT INTO offline_queue (id, rep_id, op_type, payload, titulo, total_local, created_at)
       VALUES (?, ?, ?, ?, ?, ?, ?)`,
      [id, rep_id, op_type, JSON.stringify(payload), pedido?.titulo ?? null, pedido?.total ?? null, Date.now()]
    );
    return id;
  },

  /** Lo que quedó «enviándose» cuando se cerró la app vuelve a pendiente: el servidor reconoce los reenvíos. */
  recuperarInterrumpidos: async () => {
    const db = await getDb();
    await db.runAsync(`UPDATE offline_queue SET status = 'pending' WHERE status = 'syncing'`);
    await db.runAsync(`UPDATE pending_media SET status = 'pending' WHERE status = 'uploading'`);
  },

  // rowid: dos operaciones del mismo milisegundo salen en el orden en que se hicieron.
  getPendingQueue: async (rep_id: string): Promise<OfflineQueueItem[]> => {
    const db = await getDb();
    return db.getAllAsync<OfflineQueueItem>(
      `SELECT * FROM offline_queue WHERE status = 'pending' AND rep_id = ? ORDER BY rowid`,
      [rep_id]
    );
  },

  getEnvio: async (id: string): Promise<PedidoLocal | null> => {
    const db = await getDb();
    return db.getFirstAsync<PedidoLocal>(`SELECT * FROM offline_queue WHERE id = ?`, [id]);
  },

  contar: async (rep_id: string): Promise<{ pendientes: number; fallidos: number }> => {
    const db = await getDb();
    const cola = await db.getFirstAsync<{ p: number | null; f: number | null }>(
      `SELECT SUM(status IN ('pending', 'syncing')) AS p, SUM(status = 'failed') AS f FROM offline_queue WHERE rep_id = ?`,
      [rep_id]
    );
    const fotos = await db.getFirstAsync<{ p: number }>(
      `SELECT COUNT(*) AS p FROM pending_media WHERE status IN ('pending', 'uploading')`
    );
    return { pendientes: (cola?.p ?? 0) + (fotos?.p ?? 0), fallidos: cola?.f ?? 0 };
  },

  setQueueStatus: async (id: string, status: OfflineQueueItem['status']) => {
    const db = await getDb();
    await db.runAsync(`UPDATE offline_queue SET status = ? WHERE id = ?`, [status, id]);
  },

  marcarEnviado: async (id: string, r?: Partial<RespuestaPedido>) => {
    const db = await getDb();
    await db.runAsync(
      `UPDATE offline_queue SET status = 'done', last_error = ?, numero = ?, total_servidor = ?, estado_servidor = ? WHERE id = ?`,
      [r?.motivo ?? null, r?.numero ?? null, r?.total ?? null, r?.estado ?? null, id]
    );
  },

  anotarError: async (id: string, status: 'pending' | 'failed', error: string, cuentaIntento: boolean) => {
    const db = await getDb();
    await db.runAsync(
      `UPDATE offline_queue SET status = ?, last_error = ?, attempts = attempts + ? WHERE id = ?`,
      [status, error, cuentaIntento ? 1 : 0, id]
    );
  },

  reintentarFallidos: async (rep_id: string) => {
    const db = await getDb();
    await db.runAsync(
      `UPDATE offline_queue SET status = 'pending', attempts = 0 WHERE status = 'failed' AND rep_id = ?`,
      [rep_id]
    );
  },

  descartar: async (id: string) => {
    const db = await getDb();
    await db.runAsync(`DELETE FROM offline_queue WHERE id = ? AND status = 'failed'`, [id]);
  },

  /** Pedidos de la última semana y cualquier otra operación rechazada. */
  getEnvios: async (rep_id: string): Promise<PedidoLocal[]> => {
    const db = await getDb();
    return db.getAllAsync<PedidoLocal>(
      `SELECT * FROM offline_queue WHERE rep_id = ? AND (op_type = 'create_order' OR status = 'failed') ORDER BY rowid DESC`,
      [rep_id]
    );
  },

  limpiarEnviados: async () => {
    const db = await getDb();
    await db.runAsync(
      `DELETE FROM offline_queue WHERE status = 'done' AND (op_type <> 'create_order' OR created_at < ?)`,
      [Date.now() - 7 * 24 * 3600 * 1000]
    );
  },

  // Fotos y videos
  enqueueMedia: async (visit_id: string, tipo: 'foto' | 'video', local_path: string): Promise<string> => {
    const db = await getDb();
    const id = nuevoId('med');
    await db.runAsync(
      `INSERT INTO pending_media (id, visit_id, tipo, local_path, status, attempts, created_at)
       VALUES (?, ?, ?, ?, 'pending', 0, ?)`,
      [id, visit_id, tipo, local_path, Date.now()]
    );
    return id;
  },

  getPendingMedia: async (limit = 10): Promise<PendingMediaItem[]> => {
    const db = await getDb();
    return db.getAllAsync<PendingMediaItem>(
      `SELECT * FROM pending_media WHERE status = 'pending' ORDER BY attempts ASC, created_at ASC LIMIT ?`,
      [limit]
    );
  },

  setMediaStatus: async (id: string, status: PendingMediaItem['status']) => {
    const db = await getDb();
    await db.runAsync(`UPDATE pending_media SET status = ? WHERE id = ?`, [status, id]);
  },

  incrementMediaAttempt: async (id: string) => {
    const db = await getDb();
    await db.runAsync(`UPDATE pending_media SET attempts = attempts + 1 WHERE id = ?`, [id]);
  },

  // Datos bajados
  guardar: async (clave: ClaveCache, rep_id: string, datos: unknown) => {
    const db = await getDb();
    await db.runAsync(`INSERT OR REPLACE INTO cache (clave, json, guardado) VALUES (?, ?, ?)`, [
      `${clave}:${rep_id}`,
      JSON.stringify(datos),
      Date.now(),
    ]);
  },

  leer: async <T>(clave: ClaveCache, rep_id: string): Promise<{ datos: T; guardado: number } | null> => {
    const db = await getDb();
    const row = await db.getFirstAsync<{ json: string; guardado: number }>(
      `SELECT json, guardado FROM cache WHERE clave = ?`,
      [`${clave}:${rep_id}`]
    );
    return row ? { datos: JSON.parse(row.json) as T, guardado: row.guardado } : null;
  },
};
