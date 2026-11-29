// The Python worker, served as a plain ES module next to Pyodide (copy-pyodide.mjs puts it in
// public/pyodide/<version>/worker.mjs). Pyodide refuses classic workers, and the bundler would
// make one, so it is not bundled. The page sends everything it needs: see src/lib/python.ts.
//
// This worker has no network (its own CSP: connect-src 'none'), so code run here cannot call
// the site's API with the user's cookies. Pyodide fetches its core files and wheels as it
// starts; this fetch serves those from the bytes the page handed over, and nothing else.
let files = {};
let ready = null;

self.fetch = async (input) => {
  // Pyodide passes strings, URL objects and Requests.
  const url = new URL(input instanceof Request ? input.url : String(input), self.location.href);
  const name = url.pathname.slice(url.pathname.lastIndexOf("/") + 1);
  const file = files[name];
  if (!file) throw new TypeError(`No network in this sandbox: ${name} is not available.`);
  return new Response(file.bytes.slice(0), { headers: { "content-type": file.type } });
};

self.onmessage = async ({ data }) => {
  const { base, packages, setup, code, columns, rows, maxOutput } = data;
  if (data.files) files = data.files;
  let output = "";
  let dropped = 0;
  const collect = {
    batched: (line) => {
      // Kept to maxOutput while printing, so an endless print cannot fill the tab's memory.
      if (output.length < maxOutput) output += `${line}\n`;
      else dropped += line.length + 1;
    },
  };
  try {
    ready ??= import(`${base}pyodide.mjs`).then(async ({ loadPyodide }) => {
      const py = await loadPyodide({ indexURL: base });
      await py.loadPackage(packages);
      return py;
    });
    let py;
    try {
      py = await ready;
    } catch (e) {
      ready = null; // a failed start is not kept: the next run tries again
      throw e;
    }
    py.setStdout(collect);
    py.setStderr(collect);
    py.globals.set("_columns", columns);
    py.globals.set("_rows", rows);
    await py.runPythonAsync(setup);
    const value = await py.runPythonAsync(code);
    const shown = value === undefined || value === null ? null : String(value);
    value?.destroy?.();
    self.postMessage({ output: note(output, dropped), value: shown, error: null });
  } catch (e) {
    let error = e?.message || String(e);
    if (error.includes("is not installed")) {
      // Pyodide suggests micropip, which needs the network this worker does not have.
      error += "\nHere, only the packages listed on the page can be imported.";
    }
    self.postMessage({ output: note(output, dropped), value: null, error });
  }
};

function note(output, dropped) {
  return dropped ? `${output}… ${dropped.toLocaleString("en-US")} more characters not shown\n` : output;
}
