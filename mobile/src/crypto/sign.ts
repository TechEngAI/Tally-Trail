import { p256 } from "@noble/curves/nist.js";
import { sha256 } from "@noble/hashes/sha2.js";
import { canonicalJson } from "./canonical";
import { base64UrlEncode } from "./encoding";

export function signCapture(
  privateKey: Uint8Array,
  captureObject: object,
): string {
  const digest = sha256(canonicalJson(captureObject));
  const signature = p256.sign(digest, privateKey, {
    lowS: true,
    prehash: false,
    format: "compact",
  });
  return base64UrlEncode(signature);
}
