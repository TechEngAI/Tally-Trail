import { useState } from "react";
import { useRouter } from "expo-router";
import { apiRestoreSession, ApiError } from "../src/api/client";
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

export default function UnlockScreen() {
  const router = useRouter();
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needsLogin, setNeedsLogin] = useState(false);
  const [deviceNotice, setDeviceNotice] = useState<string | null>(null);

  async function unlock(): Promise<void> {
    setError(null);
    if (!/^\d{6}$/.test(pin)) {
      setError(en.errors.pinRequired);
      return;
    }

    setBusy(true);
    try {
      const user = await apiRestoreSession();
      if (user.active_device === null) {
        setDeviceNotice(en.home.keyMissing);
        await ensureDeviceReady(user);
      }
      router.replace("/home");
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === "REFRESH_INVALID") {
        await clearAuthSession();
        setNeedsLogin(true);
        setError(en.unlock.fullLogin);
      } else {
        setError(
          caught instanceof TypeError
            ? en.errors.network
            : caught instanceof ApiError && caught.message
              ? caught.message
              : en.errors.refreshFailed,
        );
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <Page title={en.unlock.title} subtitle={en.unlock.explanation}>
      <Field
        label={en.unlock.pinLabel}
        value={pin}
        onChangeText={setPin}
        keyboardType="number-pad"
        secureTextEntry
        editable={!busy}
      />
      {deviceNotice ? <Notice>{deviceNotice}</Notice> : null}
      {error ? <Notice danger>{error}</Notice> : null}
      {needsLogin ? (
        <ActionButton
          label={en.unlock.fullLogin}
          onPress={() => router.replace("/login")}
        />
      ) : (
        <ActionButton
          label={busy ? en.unlock.signingIn : en.unlock.submit}
          onPress={() => void unlock()}
          loading={busy}
        />
      )}
      <LinkButton
        label={en.login.submit}
        onPress={() => router.replace("/login")}
      />
    </Page>
  );
}
