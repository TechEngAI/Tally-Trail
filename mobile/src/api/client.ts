import Constants from "expo-constants";
import { clearAuthSession, readAuthSession, storeAuthSession } from "./session";
import type { ApiErrorBody, TokenResponse, UserMe } from "./types";
import { en } from "../i18n/en";

const API_BASE_URL =
  Constants.expoConfig?.extra?.apiBaseUrl ??
  process.env.EXPO_PUBLIC_API_BASE_URL ??
  "http://10.0.2.2:8090/api/v1";

export class ApiError extends Error {
  constructor(
    public readonly code: string,
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function apiUrl(path: string): string {
  return `${API_BASE_URL.replace(/\/$/, "")}${path}`;
}

async function decodeResponse<T>(response: Response): Promise<T> {
  const payload: unknown = await response.json();
  if (!response.ok) {
    const error = (payload as ApiErrorBody).error;
    throw new ApiError(
      error?.code ?? "INTERNAL",
      response.status,
      error?.message ?? en.errors.requestFailed,
    );
  }
  return payload as T;
}

async function refreshAuthSession(): Promise<string> {
  const session = await readAuthSession();
  if (!session) throw new ApiError("AUTH_REQUIRED", 401, en.errors.signInAgain);

  try {
    const response = await fetch(apiUrl("/auth/refresh"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: session.refreshToken }),
    });
    const tokens = await decodeResponse<TokenResponse>(response);
    await storeAuthSession({
      accessToken: tokens.access_token,
      refreshToken: tokens.refresh_token,
    });
    return tokens.access_token;
  } catch (error) {
    if (error instanceof ApiError && error.code === "REFRESH_INVALID") {
      await clearAuthSession();
    }
    throw error;
  }
}

async function send<T>(
  path: string,
  init: RequestInit,
  accessToken: string | null,
  mayRefresh: boolean,
): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);

  const response = await fetch(apiUrl(path), { ...init, headers });
  if (response.status === 401 && mayRefresh) {
    const payload: unknown = await response.json();
    const error = (payload as ApiErrorBody).error;
    if (error?.code === "AUTH_REQUIRED") {
      const newAccessToken = await refreshAuthSession();
      return send<T>(path, init, newAccessToken, false);
    }
    throw new ApiError(
      error?.code ?? "INTERNAL",
      response.status,
      error?.message ?? en.errors.requestFailed,
    );
  }
  return decodeResponse<T>(response);
}

export async function apiRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const session = await readAuthSession();
  return send(path, init, session?.accessToken ?? null, true);
}

export async function apiLogin(
  identifier: string,
  secret: string,
): Promise<TokenResponse> {
  const response = await fetch(apiUrl("/auth/login"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ identifier, secret }),
  });
  const tokens = await decodeResponse<TokenResponse>(response);
  await storeAuthSession({
    accessToken: tokens.access_token,
    refreshToken: tokens.refresh_token,
  });
  return tokens;
}

export async function apiAcceptInvite(
  code: string,
  pin: string,
): Promise<TokenResponse> {
  const response = await fetch(apiUrl("/invites/accept"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code, secret: pin }),
  });
  const tokens = await decodeResponse<TokenResponse>(response);
  await storeAuthSession({
    accessToken: tokens.access_token,
    refreshToken: tokens.refresh_token,
  });
  return tokens;
}

export async function apiRestoreSession(): Promise<UserMe> {
  await refreshAuthSession();
  return apiRequest<UserMe>("/me");
}

export async function apiLogout(): Promise<void> {
  const session = await readAuthSession();
  if (session) {
    const response = await fetch(apiUrl("/auth/logout"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: session.refreshToken }),
    });
    if (response.status !== 204) await decodeResponse<never>(response);
  }
  await clearAuthSession();
}
