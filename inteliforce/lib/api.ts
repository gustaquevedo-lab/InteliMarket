// lib/api.ts
import { config } from '@/constants/config';
import { getAuthToken, useAuth } from './auth';

export class ApiError extends Error {
  status: number;
  data: any;

  constructor(message: string, status: number, data?: any) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

/** El pedido no llegó a procesarse: sin red, espera agotada o servidor fuera de línea. */
export function sinConexion(err: any): boolean {
  return !!err && (err.status === 0 || err.status === 502 || err.status === 503 || err.status === 504);
}

/** Fallas en las que conviene guardar la operación y reintentar. */
export function isNetworkError(err: any): boolean {
  return sinConexion(err) || err?.status >= 500;
}

/** Texto para el vendedor: el servidor manda el detalle como texto, como lista de campos o como objeto. */
export function mensajeDe(err: any): string {
  const d = err?.data?.detail ?? err?.message;
  if (typeof d === 'string' && d) return d;
  if (Array.isArray(d)) return d.map((x) => x?.msg).filter(Boolean).join('. ') || 'Datos incompletos';
  if (d && typeof d === 'object') return d.mensaje || d.message || d.error || 'El servidor rechazó la operación';
  return 'Error desconocido';
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = await getAuthToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...((options.headers as Record<string, string>) || {}),
  };

  const url = `${config.apiBaseUrl}${path}`;

  // Con señal débil una conexión puede quedar colgada: pasado el tiempo se guarda y se reintenta.
  const corte = new AbortController();
  const reloj = setTimeout(() => corte.abort(), config.sync.timeoutMs);
  let res: Response;
  try {
    res = await fetch(url, { ...options, headers, signal: corte.signal });
  } catch {
    throw new ApiError('Sin conexión con el servidor', 0);
  } finally {
    clearTimeout(reloj);
  }

  if (!res.ok) {
    let errData: any = {};
    try {
      errData = await res.json();
    } catch {
      errData = { detail: res.statusText };
    }
    const message = mensajeDe({ data: errData, message: errData?.message || res.statusText });

    if (res.status === 401) {
      if (!path.includes('/auth/')) {
        await useAuth.getState().logout();
      }
      throw new ApiError(message || 'Credenciales inválidas o no autorizadas', 401, errData);
    }

    throw new ApiError(message, res.status, errData);
  }

  if (res.status === 204) {
    return {} as T;
  }

  return res.json();
}

export const api = {
  get: <T>(path: string, options?: RequestInit) => request<T>(path, { ...options, method: 'GET' }),

  post: <T>(path: string, body?: any, options?: RequestInit) =>
    request<T>(path, {
      ...options,
      method: 'POST',
      body: body !== undefined ? JSON.stringify(body) : undefined,
    }),

  patch: <T>(path: string, body?: any, options?: RequestInit) =>
    request<T>(path, {
      ...options,
      method: 'PATCH',
      body: body !== undefined ? JSON.stringify(body) : undefined,
    }),

  put: <T>(path: string, body?: any, options?: RequestInit) =>
    request<T>(path, {
      ...options,
      method: 'PUT',
      body: body !== undefined ? JSON.stringify(body) : undefined,
    }),

  upload: async <T>(path: string, formData: FormData): Promise<T> => {
    const token = await getAuthToken();
    const headers: Record<string, string> = {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    };

    const url = `${config.apiBaseUrl}${path}`;
    let res: Response;
    try {
      res = await fetch(url, {
        method: 'POST',
        headers,
        body: formData,
      });
    } catch (err: any) {
      throw new ApiError(err?.message || 'Network request failed on upload', 0, err);
    }

    if (res.status === 401) {
      await useAuth.getState().logout();
      throw new ApiError('Sesión expirada', 401);
    }

    if (!res.ok) {
      const errText = await res.text().catch(() => res.statusText);
      throw new ApiError(errText || 'Error al subir archivo', res.status);
    }

    return res.json();
  },
};
