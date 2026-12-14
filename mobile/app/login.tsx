import { useState } from "react";
import { useRouter } from "expo-router";
import { apiLogin, ApiError } from "../src/api/client";
import { clearAuthSession } from "../src/api/session";
import { ensureDeviceReady } from "../src/auth/device";
import {
  ActionButton,
  Field,
  LinkButton,
  Notice,
  Page,
} from "../src/components";
import { en } from "../src/i18n/en";

function loginError(error: unknown): string {
  if (error instanceof ApiError && error.code === "INVALID_CREDENTIALS") {
    return en.errors.invalidCredentials;
  }
  if (error instanceof ApiError && error.message) return error.message;
  if (error instanceof TypeError) return en.errors.network;
  return en.errors.generic;
}

export default function LoginScreen() {
  const router = useRouter();
  const [identifier, setIdentifier] = useState("");
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [deviceNotice, setDeviceNotice] = useState<string | null>(null);

  async function submit(): Promise<void> {
    setError(null);
    if (!identifier.trim()) {
      setError(en.errors.identifierRequired);
      return;
    }
    if (!/^\d{6}$/.test(pin)) {
      setError(en.errors.pinRequired);
      return;
    }

    setBusy(true);
    try {
      const session = await apiLogin(identifier.trim(), pin);
      if (session.user.role !== "OFFICER") {
        await clearAuthSession();
        setError(en.errors.accountRole);
        return;
      }
      if (session.user.active_device === null) {
        setDeviceNotice(en.invite.registering);
        await ensureDeviceReady(session.user);
      }
      router.replace("/home");
    } catch (caught) {
      setError(loginError(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Page title={en.login.title} subtitle={en.login.explanation}>
      <Field
        label={en.login.identifierLabel}
        value={identifier}
        onChangeText={setIdentifier}
        autoCapitalize="none"
        autoCorrect={false}
        keyboardType="phone-pad"
        textContentType="telephoneNumber"
        editable={!busy}
      />
      <Field
        label={en.login.pinLabel}
        value={pin}
        onChangeText={setPin}
        keyboardType="number-pad"
        secureTextEntry
        editable={!busy}
      />
      {deviceNotice ? <Notice>{deviceNotice}</Notice> : null}
      {error ? <Notice danger>{error}</Notice> : null}
      <ActionButton
        label={en.login.submit}
        onPress={() => void submit()}
        loading={busy}
      />
      <LinkButton
        label={en.welcome.acceptInvite}
        onPress={() => router.push("/accept-invite")}
      />
    </Page>
  );
}
