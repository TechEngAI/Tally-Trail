import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "expo-router";
import { clearAuthSession } from "../src/api/session";
import { apiLogout, apiRequest, ApiError } from "../src/api/client";
import type { UserMe } from "../src/api/types";
import { registerNewDevice } from "../src/auth/device";
import { loadDeviceKeyPair } from "../src/crypto/keys";
import { ActionButton, Notice, Page } from "../src/components";
import { en } from "../src/i18n/en";

export default function HomeScreen() {
  const router = useRouter();
  const [user, setUser] = useState<UserMe | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [keyMissing, setKeyMissing] = useState(false);
  const [deviceNotice, setDeviceNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const registrationStarted = useRef(false);

  const load = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      let currentUser = await apiRequest<UserMe>("/me");
      if (currentUser.role !== "OFFICER") {
        setError(en.errors.accountRole);
        return;
      }
      if (currentUser.active_device === null) {
        setDeviceNotice(en.home.keyMissing);
        const hasLocalKey = (await loadDeviceKeyPair()) !== null;
        const forceNew = hasLocalKey && !registrationStarted.current;
        registrationStarted.current = true;
        await registerNewDevice(forceNew);
        currentUser = await apiRequest<UserMe>("/me");
      }
      const localKey = await loadDeviceKeyPair();
      setKeyMissing(currentUser.active_device !== null && localKey === null);
      setUser(currentUser);
      setDeviceNotice(null);
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === "AUTH_REQUIRED") {
        await clearAuthSession();
        router.replace("/login");
        return;
      }
      if (caught instanceof ApiError && caught.code === "DEVICE_REVOKED") {
        try {
          setDeviceNotice(en.home.keyMissing);
          await registerNewDevice(true);
          const currentUser = await apiRequest<UserMe>("/me");
          setUser(currentUser);
          setKeyMissing(false);
          setDeviceNotice(null);
          return;
        } catch (recoveryError) {
          setError(
            recoveryError instanceof ApiError
              ? recoveryError.message
              : recoveryError instanceof TypeError
                ? en.errors.network
                : en.errors.generic,
          );
          return;
        }
      }
      setError(
        caught instanceof ApiError
          ? caught.message
          : caught instanceof TypeError
            ? en.errors.network
            : en.errors.generic,
      );
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    void load();
  }, [load]);

  async function signOut(): Promise<void> {
    try {
      await apiLogout();
      router.replace("/");
    } catch (caught) {
      setError(
        caught instanceof TypeError ? en.errors.network : en.errors.generic,
      );
    }
  }

  if (loading) {
    return (
      <Page title={en.home.title} subtitle={en.home.loading}>
        {deviceNotice ? <Notice>{deviceNotice}</Notice> : null}
      </Page>
    );
  }

  return (
    <Page title={en.home.title} subtitle={user?.pseudonym}>
      {error ? <Notice danger>{error}</Notice> : null}
      {keyMissing ? <Notice danger>{en.home.keyMissing}</Notice> : null}
      {user?.assignments[0] ? (
        <>
          <Notice>{`${en.home.assigned}: ${user.assignments[0].pu_id}`}</Notice>
          <Notice>{`${en.home.electionLabel}: ${user.assignments[0].election_id}`}</Notice>
          <Notice>{`${en.home.unitLabel}: ${user.assignments[0].unit.state}, ${user.assignments[0].unit.lga}, ${user.assignments[0].unit.ward}`}</Notice>
        </>
      ) : (
        <Notice>{en.home.noAssignment}</Notice>
      )}
      {error || keyMissing ? (
        <ActionButton label={en.home.retry} onPress={() => void load()} />
      ) : null}
      <ActionButton
        label={en.home.signOut}
        onPress={() => void signOut()}
        secondary
      />
    </Page>
  );
}
