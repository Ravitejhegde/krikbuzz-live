import type { User } from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
    public code: string,
    public body: Record<string, unknown> = {},
  ) {
    super(detail);
  }
  get retryAfter(): number {
    return Number(this.body.retryAfter ?? 0);
  }
}

// ---- sign-in state, kept in localStorage ---------------------------------------
const KEY = "krikbuzz.auth";
type Auth = { token: string; user: User } | null;
let auth: Auth = (() => {
  try {
    return JSON.parse(localStorage.getItem(KEY) || "null");
  } catch {
    return null;
  }
})();
const listeners = new Set<() => void>();

export const authStore = {
  get: () => auth,
  subscribe(fn: () => void) {
    listeners.add(fn);
    return () => listeners.delete(fn);
  },
  set(next: Auth) {
    auth = next;
    try {
      if (next) localStorage.setItem(KEY, JSON.stringify(next));
      else localStorage.removeItem(KEY);
    } catch {
      /* private mode: stay signed in for this tab only */
    }
    listeners.forEach((fn) => fn());
  },
};

// ---- fetch with JSON, auth and a timeout ----------------------------------------
export async function api<T>(path: string, init: RequestInit & { json?: unknown; timeoutMs?: number } = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init.json !== undefined) headers["Content-Type"] = "application/json";
  const token = auth?.token;
  if (token) headers.Authorization = `Bearer ${token}`;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), init.timeoutMs ?? 10000);
  try {
    const res = await fetch(path, {
      ...init,
      headers: { ...headers, ...(init.headers as Record<string, string>) },
      body: init.json !== undefined ? JSON.stringify(init.json) : init.body,
      signal: ctrl.signal,
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (res.status === 401 && token && body.code === "bad_token") authStore.set(null);
      throw new ApiError(res.status, body.detail || "Something went wrong.", body.code || "error", body);
    }
    return body as T;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    const timedOut = (e as Error).name === "AbortError";
    throw new ApiError(0, timedOut ? "The server took too long to answer." : "No connection.", timedOut ? "timeout" : "network");
  } finally {
    clearTimeout(timer);
  }
}
