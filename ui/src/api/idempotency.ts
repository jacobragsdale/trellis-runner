/* A fresh idempotency key per submission attempt. Uses `crypto.randomUUID` in secure contexts and falls back to
 * `crypto.getRandomValues` when served over plain HTTP (for example, a tailnet preview). */

function idempotencyKey(): string {
  if (typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-4${hex.slice(13, 16)}-a${hex.slice(17, 20)}-${hex.slice(20, 32)}`;
}

/** Preserve the key across transport retries of the same mutation. */
const submissionKeys = new WeakMap<object, string>();
function submissionHeaders(data: object): { headers: Record<string, string> } {
  let key = submissionKeys.get(data);
  if (key === undefined) {
    key = idempotencyKey();
    submissionKeys.set(data, key);
  }
  return { headers: { "Idempotency-Key": key } };
}

export { idempotencyKey, submissionHeaders };
