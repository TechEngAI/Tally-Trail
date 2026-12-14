import { p256 } from "@noble/curves/nist.js";
import { sha256 } from "@noble/hashes/sha2.js";
import vector from "./vectors/device_sig_v1.json";
import { canonicalJson } from "../canonical";
import { base64UrlDecode } from "../encoding";
import { generateKeyPair } from "../keys";
import { publicJwk, thumbprint } from "../jwk";
import { signCapture } from "../sign";

describe("frozen backend device signature vector", () => {
  test("canonical bytes equal the frozen vector message", () => {
    expect(new TextDecoder().decode(canonicalJson(vector.capture))).toBe(
      vector.message,
    );
  });

  test("RFC 7638 thumbprint matches the frozen vector", () => {
    expect(thumbprint({ ...vector.jwk, kty: "EC", crv: "P-256" })).toBe(
      vector.thumbprint,
    );
  });

  test("low-S signature and its high-S variant verify under their required policies", () => {
    const digest = sha256(new TextEncoder().encode(vector.message));
    const publicKey = new Uint8Array([
      4,
      ...base64UrlDecode(vector.jwk.x),
      ...base64UrlDecode(vector.jwk.y),
    ]);
    expect(
      p256.verify(base64UrlDecode(vector.signature), digest, publicKey, {
        lowS: true,
        prehash: false,
        format: "compact",
      }),
    ).toBe(true);
    expect(
      p256.verify(base64UrlDecode(vector.signature_high_s), digest, publicKey, {
        lowS: false,
        prehash: false,
        format: "compact",
      }),
    ).toBe(true);
  });

  test("a fresh key signs the vector capture and noble verifies it", () => {
    const pair = generateKeyPair();
    const signature = signCapture(pair.privateKey, vector.capture);
    const digest = sha256(canonicalJson(vector.capture));
    expect(publicJwk(pair.publicKey)).toEqual(pair.publicJwk);
    expect(
      p256.verify(base64UrlDecode(signature), digest, pair.publicKey, {
        lowS: true,
        prehash: false,
        format: "compact",
      }),
    ).toBe(true);
  });
});
