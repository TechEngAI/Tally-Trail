import { apiRequest } from "../api/client";
import type { DeviceResponse, UserMe } from "../api/types";
import {
  createAndStoreDeviceKey,
  loadDeviceKeyPair,
  removePrivateKey,
} from "../crypto/keys";
import { en } from "../i18n/en";

export async function registerNewDevice(forceNew = false): Promise<void> {
  let pair = forceNew ? null : await loadDeviceKeyPair();
  if (forceNew) await removePrivateKey();
  if (pair === null) pair = await createAndStoreDeviceKey();
  await apiRequest<DeviceResponse>("/devices", {
    method: "POST",
    body: JSON.stringify({ public_key_jwk: pair.publicJwk }),
  });
}

export async function ensureDeviceReady(user: UserMe): Promise<void> {
  const keyPair = await loadDeviceKeyPair();
  if (user.active_device === null) {
    await registerNewDevice(keyPair !== null);
    return;
  }
  if (keyPair === null) {
    throw new Error(en.errors.deviceKeyMissing);
  }
}
