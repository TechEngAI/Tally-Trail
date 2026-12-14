import { sha256 } from "@noble/hashes/sha2.js";
import { canonicalJson } from "./canonical";
import { base64UrlEncode } from "./encoding";

export interface P256PublicJwk {
  kty: "EC";
  crv: "P-256";
  x: string;
  y: string;
}

export function publicJwk(publicKeyBytes: Uint8Array): P256PublicJwk {
  if (publicKeyBytes.length !== 65 || publicKeyBytes[0] !== 4) {
    throw new TypeError("Expected an uncompressed P-256 public key.");
  }
  return {
    kty: "EC",
    crv: "P-256",
    x: base64UrlEncode(publicKeyBytes.slice(1, 33)),
    y: base64UrlEncode(publicKeyBytes.slice(33, 65)),
  };
}

export function thumbprint(jwk: P256PublicJwk): string {
  const required = { crv: jwk.crv, kty: jwk.kty, x: jwk.x, y: jwk.y };
  return base64UrlEncode(sha256(canonicalJson(required)));
}
