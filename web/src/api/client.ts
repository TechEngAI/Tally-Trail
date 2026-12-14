export const PUBLIC_API_BASE =
  (import.meta.env.VITE_PUBLIC_API_BASE_URL as string | undefined)?.replace(/\/$/, "") ??
  "http://localhost:8090/api/v1";

export interface PublicErrorShape {
  code: string;
  message: string;
  details?: unknown;
  request_id?: string;
}

export class PublicApiError extends Error {
  code: string;
  status: number;
  details?: unknown;

  constructor(code: string, message: string, status: number, details?: unknown) {
    super(message);
    this.name = "PublicApiError";
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

export async function publicRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${PUBLIC_API_BASE}${path}`, init);
  if (response.status === 204) return undefined as T;

  const contentType = response.headers.get("content-type") ?? "";
  if (!response.ok) {
    if (contentType.includes("application/json")) {
      const body = (await response.json()) as { error: PublicErrorShape };
      throw new PublicApiError(
        body.error.code,
        body.error.message,
        response.status,
        body.error.details,
      );
    }
    throw new PublicApiError("INTERNAL", "An unexpected error occurred.", response.status);
  }
  return (await response.json()) as T;
}
