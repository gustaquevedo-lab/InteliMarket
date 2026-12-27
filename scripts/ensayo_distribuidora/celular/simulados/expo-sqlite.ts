// Misma interfaz que usa la app, sobre el SQLite que trae Node.
import { DatabaseSync } from 'node:sqlite';
const db = new DatabaseSync(':memory:');
export async function openDatabaseAsync() {
  return {
    execAsync: async (s: string) => void db.exec(s),
    runAsync: async (s: string, p: any[] = []) => db.prepare(s).run(...p),
    getAllAsync: async (s: string, p: any[] = []) => db.prepare(s).all(...p),
    getFirstAsync: async (s: string, p: any[] = []) => db.prepare(s).get(...p) ?? null,
  };
}
