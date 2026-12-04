// The build's side of self-hosting Pyodide: which wheels, and the hash check each must pass.
import { createHash } from "node:crypto";

export { wheelsFor } from "./pyodide-deps.mjs";

/** True when the bytes are the file the lock file describes. */
export function matchesSha256(bytes, sha256) {
  return createHash("sha256").update(bytes).digest("hex") === sha256;
}

/**
 * The wheel's bytes: the cached copy if it still matches the lock file's SHA-256, else a
 * fresh download from `base` (or the wheel's own `url`), which must match too, or this throws and caches nothing.
 * `cache` is anything with get and set (a folder on disk in the build, a Map in tests).
 */
export async function fetchWheel(wheel, base, cache, fetcher = fetch) {
  const cached = cache.get(wheel.file_name);
  if (cached && matchesSha256(cached, wheel.sha256)) return cached;
  const url = wheel.url ?? `${base}${wheel.file_name}`; // a pinned wheel names its own source
  const response = await fetcher(url);
  if (!response.ok) throw new Error(`${url}: ${response.status}`);
  const bytes = Buffer.from(await response.arrayBuffer());
  if (!matchesSha256(bytes, wheel.sha256)) {
    throw new Error(`${wheel.file_name} does not match its pinned SHA-256 (Pyodide's lock file, or pyodide-extra-wheels.json)`);
  }
  cache.set(wheel.file_name, bytes);
  return bytes;
}
