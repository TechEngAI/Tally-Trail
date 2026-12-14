import "react-native-get-random-values";
import { p256 } from "@noble/curves/nist.js";
import * as SecureStore from "expo-secure-store";
import { bytesToHex, hexToBytes } from "./encoding";
import { publicJwk, thumbprint, type P256PublicJwk } from "./jwk";

export const PRIVATE_KEY_STORE_KEY = "tt.device.privkey";

export interface DeviceKeyPair {
  privateKey: Uint8Array;
  publicKey: Uint8Array;
  publicJwk: P256PublicJwk;
  thumbprint: string;
}

export function generateKeyPair(): DeviceKeyPair {
  const privateKey = p256.utils.randomSecretKey();
  return keyPairFromPrivateKey(privateKey);
}

export function keyPairFromPrivateKey(privateKey: Uint8Array): DeviceKeyPair {
  const publicKey = p256.getPublicKey(privateKey, false);
  const jwk = publicJwk(publicKey);
  return {
    privateKey,
    publicKey,
    publicJwk: jwk,
    thumbprint: thumbprint(jwk),
  };
}

export async function createAndStoreDeviceKey(): Promise<DeviceKeyPair> {
  const pair = generateKeyPair();
  await SecureStore.setItemAsync(
    PRIVATE_KEY_STORE_KEY,
    bytesToHex(pair.privateKey),
    {
      keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
    },
  );
  return pair;
}

export async function loadPrivateKey(): Promise<Uint8Array | null> {
  const privateKey = await SecureStore.getItemAsync(PRIVATE_KEY_STORE_KEY);
  return privateKey ? hexToBytes(privateKey) : null;
}

export async function loadDeviceKeyPair(): Promise<DeviceKeyPair | null> {
  const privateKey = await loadPrivateKey();
  return privateKey ? keyPairFromPrivateKey(privateKey) : null;
}

export async function removePrivateKey(): Promise<void> {
  await SecureStore.deleteItemAsync(PRIVATE_KEY_STORE_KEY);
}
