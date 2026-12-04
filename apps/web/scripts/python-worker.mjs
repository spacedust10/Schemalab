// The Python worker, served as a plain ES module next to Pyodide (copy-pyodide.mjs puts it in
// public/pyodide/<version>/worker.mjs). Pyodide refuses classic workers, and the bundler would
// make one, so it is not bundled. Messages are typed in src/lib/python.ts.
//
// This worker has no network (its own CSP: connect-src 'none'), so code run here cannot call
// the site's API with the user's cookies. Pyodide fetches its files through this fetch: the
// core files come with the first run; any other file is asked of the page, which hands it
// over only if it is on its list of self-hosted files.
let files = {};
let ready = null;
const waiting = new Map(); // file name -> resolvers of fetches waiting for the page's answer
const unpacked = new Set(); // extra wheels already installed

function file(name) {
  if (files[name]) return Promise.resolve(files[name]);
  return new Promise((resolve, reject) => {
    const settle = (got) => (got ? resolve((files[name] = got)) : reject(new TypeError(`No network in this sandbox: ${name} is not available.`)));
    if (!waiting.has(name)) {
      waiting.set(name, []);
      self.postMessage({ kind: "need", name });
    }
    waiting.get(name).push(settle);
  });
}

self.fetch = async (input) => {
  // Pyodide passes strings, URL objects and Requests.
  const url = new URL(input instanceof Request ? input.url : String(input), self.location.href);
  const got = await file(url.pathname.slice(url.pathname.lastIndexOf("/") + 1));
  return new Response(got.bytes.slice(0), { headers: { "content-type": got.type } });
};

self.onmessage = ({ data }) => {
  if (data.kind === "file") {
    for (const settle of waiting.get(data.name) ?? []) settle(data.file);
    waiting.delete(data.name);
    return;
  }
  void run(data);
};

async function run({ base, files: core, extraWheels, setup, code, columns, rows, maxOutput, chartMark, maxCharts }) {
  if (core) files = { ...files, ...core };
  let output = "";
  let dropped = 0;
  const charts = [];
  let chartsDropped = 0;
  const collect = {
    batched: (line) => {
      if (line.startsWith(chartMark)) {
        if (charts.length >= maxCharts) {
          chartsDropped += 1;
        } else {
          try {
            charts.push(JSON.parse(line.slice(chartMark.length)));
          } catch {
            output += "A chart could not be read.\n";
          }
        }
        return;
      }
      // Kept to maxOutput while printing, so an endless print cannot fill the tab's memory.
      if (output.length < maxOutput) output += `${line}\n`;
      else dropped += line.length + 1;
    },
  };
  try {
    ready ??= import(`${base}pyodide.mjs`).then(({ loadPyodide }) => loadPyodide({ indexURL: base }));
    let py;
    try {
      py = await ready;
    } catch (e) {
      ready = null; // a failed start is not kept: the next run tries again
      throw e;
    }
    py.setStdout(collect);
    py.setStderr(collect);
    // Only what this run imports is fetched: Pyodide's packages from its lock file, and the
    // wheels Pyodide does not have (FLAML) unpacked from the bytes the page hands over.
    // Pyodide reports each package it loads on stdout; that is not the user's output.
    await py.loadPackagesFromImports(`${setup}\n${code}`, { messageCallback: () => {} });
    const imported = py.pyimport("pyodide.code").find_imports(code).toJs();
    for (const name of imported) {
      const wheel = extraWheels[name];
      if (wheel && !unpacked.has(wheel.file)) {
        // Unpacking a wheel installs none of its dependencies: load them from Pyodide first.
        await py.loadPackage(wheel.depends, { messageCallback: () => {} });
        py.unpackArchive((await file(wheel.file)).bytes, "wheel");
        unpacked.add(wheel.file);
      }
    }
    py.globals.set("_columns", columns);
    py.globals.set("_rows", rows);
    await py.runPythonAsync(setup);
    const value = await py.runPythonAsync(code);
    const shown = value === undefined || value === null ? null : String(value);
    value?.destroy?.();
    self.postMessage({ kind: "reply", output: note(output, dropped, chartsDropped, maxCharts), value: shown, error: null, charts });
  } catch (e) {
    let error = e?.message || String(e);
    if (error.includes("is not installed") || error.includes("No module named")) {
      // Pyodide suggests micropip, which needs the network this worker does not have.
      error += "\nHere, only the packages listed on the page can be imported.";
    }
    self.postMessage({ kind: "reply", output: note(output, dropped, chartsDropped, maxCharts), value: null, error, charts });
  }
}

function note(output, dropped, chartsDropped, maxCharts) {
  let out = dropped ? `${output}… ${dropped.toLocaleString("en-US")} more characters not shown\n` : output;
  if (chartsDropped) out += `${chartsDropped} more chart${chartsDropped === 1 ? "" : "s"} not drawn: at most ${maxCharts} per run.\n`;
  return out;
}
