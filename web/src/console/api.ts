export const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") ?? "http://localhost:8090/api/v1";

export interface ApiErrorShape {
  code: string;
  message: string;
  details?: unknown;
  request_id?: string;
}

export class ApiError extends Error {
  code: string;
  details?: unknown;

  constructor(code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.details = details;
  }
}

let accessToken: string | null = null;
let refreshHandler: (() => Promise<boolean>) | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function setRefreshHandler(handler: (() => Promise<boolean>) | null): void {
  refreshHandler = handler;
}

export function getRefreshToken(): string | null {
  return sessionStorage.getItem("tallytrail.refresh");
}

export function setRefreshToken(token: string | null): void {
  if (token) sessionStorage.setItem("tallytrail.refresh", token);
  else sessionStorage.removeItem("tallytrail.refresh");
}

export async function apiRequest<T>(path: string, init: RequestInit = {}, retried = false): Promise<T> {
  const headers = new Headers(init.headers);
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (response.status === 204) return undefined as T;

  if (response.status === 401 && !retried) {
    const code = response.headers.get("X-Mock-Error") ?? "";
    if (code !== "INVALID_CREDENTIALS" && refreshHandler) {
      const refreshed = await refreshHandler();
      if (refreshed) return apiRequest<T>(path, init, true);
    }
  }

  const contentType = response.headers.get("content-type") ?? "";
  if (!response.ok) {
    if (contentType.includes("application/json")) {
      const body = await response.json() as { error: ApiErrorShape };
      throw new ApiError(body.error.code, body.error.message, body.error.details);
    }
    throw new ApiError("INTERNAL", "An unexpected error occurred.");
  }
  if (contentType.includes("application/json")) return response.json() as Promise<T>;
  return response as unknown as T;
}
