import * as SecureStore from "expo-secure-store";
import { en } from "../i18n/en";

const SESSION_KEY = "tt.auth.session";

export interface AuthSession {
  accessToken: string;
  refreshToken: string;
}

export async function readAuthSession(): Promise<AuthSession | null> {
  const stored = await SecureStore.getItemAsync(SESSION_KEY);
  if (!stored) return null;

  const parsed: unknown = JSON.parse(stored);
  if (
    typeof parsed !== "object" ||
    parsed === null ||
    !("accessToken" in parsed) ||
    typeof parsed.accessToken !== "string" ||
    !("refreshToken" in parsed) ||
    typeof parsed.refreshToken !== "string"
  ) {
    throw new TypeError(en.errors.storedSessionInvalid);
  }
  return { accessToken: parsed.accessToken, refreshToken: parsed.refreshToken };
}

export async function storeAuthSession(session: AuthSession): Promise<void> {
  await SecureStore.setItemAsync(SESSION_KEY, JSON.stringify(session), {
    keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
  });
}

export async function clearAuthSession(): Promise<void> {
  await SecureStore.deleteItemAsync(SESSION_KEY);
}
