// Which Pyodide wheels a set of packages needs. No Node imports: the page uses it too.

/** Every wheel the named packages need, from Pyodide's lock file, each once. */
export function wheelsFor(lock, names) {
  const out = new Map();
  const visit = (name) => {
    if (out.has(name)) return;
    const pkg = lock.packages[name];
    if (!pkg) throw new Error(`Pyodide's lock file has no package ${name}`);
    out.set(name, pkg);
    for (const dep of pkg.depends ?? []) visit(dep);
  };
  names.forEach(visit);
  return [...out.values()];
}
