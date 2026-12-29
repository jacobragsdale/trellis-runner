/** Build with vp build --mode runner for the AKS-backed workspace. */
const runnerMode = import.meta.env.MODE === "runner";

/** Preserve the key across transport retries of the same mutation. */
const submissionKeys = new WeakMap<object, string>();
function submissionHeaders(data: object): { headers: Record<string, string> } {
  let key = submissionKeys.get(data);
  if (key === undefined) {
    key = Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
    submissionKeys.set(data, key);
  }
  return { headers: { "Idempotency-Key": key } };
}

export { runnerMode, submissionHeaders };
