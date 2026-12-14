import { useRef, useState } from "react";
import { useRouter } from "expo-router";
import { apiAcceptInvite, apiRequest, ApiError } from "../src/api/client";
import type { UserMe } from "../src/api/types";
import {
  ActionButton,
  Field,
  LinkButton,
  Notice,
  Page,
} from "../src/components";
import { registerNewDevice } from "../src/auth/device";
import { en } from "../src/i18n/en";

function isValidPin(pin: string): boolean {
  return (
    /^\d{6}$/.test(pin) &&
    !/^(\d)\1{5}$/.test(pin) &&
    pin !== "123456" &&
    pin !== "654321"
  );
}

function inviteError(error: unknown): string {
  if (error instanceof ApiError && error.code === "INVITE_CODE_INVALID") {
    return en.invite.invalidCode;
  }
  if (error instanceof ApiError && error.message) return error.message;
  if (error instanceof TypeError) return en.errors.network;
  return en.errors.generic;
}

export default function AcceptInviteScreen() {
  const router = useRouter();
  const [code, setCode] = useState("");
  const [pin, setPin] = useState("");
  const [confirmPin, setConfirmPin] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const registrationAttempted = useRef(false);

  async function submit(): Promise<void> {
    setError(null);
    if (!accepted) {
      if (!code.trim()) {
        setError(en.invite.invalidCode);
        return;
      }
      if (!isValidPin(pin)) {
        setError(en.invite.invalidPin);
        return;
      }
      if (pin !== confirmPin) {
        setError(en.invite.pinMismatch);
        return;
      }
    }

    setBusy(true);
    try {
      let acceptedNow = false;
      if (!accepted) {
        await apiAcceptInvite(code.trim(), pin);
        acceptedNow = true;
        setAccepted(true);
      }
      if (acceptedNow || !registrationAttempted.current) {
        registrationAttempted.current = true;
        await registerNewDevice(acceptedNow);
      } else {
        const currentUser = await apiRequest<UserMe>("/me");
        if (currentUser.active_device === null) await registerNewDevice();
      }
      await apiRequest<UserMe>("/me");
      router.replace("/home");
    } catch (caught) {
      setError(inviteError(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Page title={en.invite.title} subtitle={en.invite.explanation}>
      <Field
        label={en.invite.codeLabel}
        value={code}
        onChangeText={setCode}
        autoCapitalize="characters"
        autoCorrect={false}
        editable={!accepted && !busy}
        placeholder={en.invite.codePlaceholder}
        returnKeyType="next"
      />
      <Field
        label={en.invite.pinLabel}
        value={pin}
        onChangeText={setPin}
        keyboardType="number-pad"
        secureTextEntry
        editable={!accepted && !busy}
      />
      <Field
        label={en.invite.confirmPinLabel}
        value={confirmPin}
        onChangeText={setConfirmPin}
        keyboardType="number-pad"
        secureTextEntry
        editable={!accepted && !busy}
      />
      <Notice>{en.invite.pinRules}</Notice>
      {busy || accepted ? <Notice>{en.invite.registering}</Notice> : null}
      {error ? <Notice danger>{error}</Notice> : null}
      <ActionButton
        label={
          accepted
            ? en.invite.retryRegistration
            : busy
              ? en.invite.registering
              : en.invite.submit
        }
        onPress={() => void submit()}
        loading={busy}
      />
      <LinkButton
        label={en.welcome.signIn}
        onPress={() => router.replace("/login")}
      />
    </Page>
  );
}
