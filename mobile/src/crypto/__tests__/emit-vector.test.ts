import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
import vector from "./vectors/device_sig_v1.json";
import { canonicalJson } from "../canonical";
import { base64UrlEncode } from "../encoding";
import { generateKeyPair } from "../keys";
import { signCapture } from "../sign";

test("emit vector for backend verification", () => {
  const pair = generateKeyPair();
  const message = canonicalJson(vector.capture);
  const signature = signCapture(pair.privateKey, vector.capture);
  writeFileSync(
    resolve(__dirname, "../../../vector-out.json"),
    JSON.stringify(
      {
        jwk: pair.publicJwk,
        thumbprint: pair.thumbprint,
        message_b64: base64UrlEncode(message),
        signature,
      },
      null,
      2,
    ),
  );
});
