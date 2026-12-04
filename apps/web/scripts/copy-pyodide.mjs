// Puts Pyodide into public/pyodide/<version>/ so the browser loads Python from this site,
// never from a CDN: the core files come from the npm package; the package wheels listed in
// pyodide-packages.json (and what they need) are downloaded once from Pyodide's own
// distribution and must match the SHA-256 in its lock file, or the build stops.
import { copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { fetchWheel, wheelsFor } from "./pyodide-wheels.mjs";

const web = join(dirname(fileURLToPath(import.meta.url)), "..");
const pkg = join(web, "node_modules/pyodide");
const { version } = JSON.parse(readFileSync(join(pkg, "package.json"), "utf8"));
const target = join(web, "public/pyodide", version);
const cache = join(web, "node_modules/.cache/pyodide", version);
mkdirSync(target, { recursive: true });
mkdirSync(cache, { recursive: true });

for (const file of ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]) {
  copyFileSync(join(pkg, file), join(target, file));
}
copyFileSync(join(web, "scripts/python-worker.mjs"), join(target, "worker.mjs"));

const lock = JSON.parse(readFileSync(join(pkg, "pyodide-lock.json"), "utf8"));
const packageNames = JSON.parse(readFileSync(join(web, "scripts/pyodide-packages.json"), "utf8"));
const onDisk = {
  get: (name) => (existsSync(join(cache, name)) ? readFileSync(join(cache, name)) : undefined),
  set: (name, bytes) => writeFileSync(join(cache, name), bytes),
};
for (const wheel of wheelsFor(lock, packageNames)) {
  const bytes = await fetchWheel(wheel, `https://cdn.jsdelivr.net/pyodide/v${version}/full/`, onDisk);
  writeFileSync(join(target, wheel.file_name), bytes);
}
// Wheels Pyodide does not distribute (FLAML), each pinned to a URL and a SHA-256.
const extra = JSON.parse(readFileSync(join(web, "scripts/pyodide-extra-wheels.json"), "utf8"));
for (const wheel of extra) {
  writeFileSync(join(target, wheel.file_name), await fetchWheel(wheel, "", onDisk));
}
console.log(`Pyodide ${version} with ${[...packageNames, ...extra.map((w) => w.import)].join(", ")} in public/pyodide/${version}`);
