import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";
import { fetchWheel, matchesSha256, wheelsFor } from "./pyodide-wheels.mjs";

const lock = {
  packages: {
    pandas: { file_name: "pandas.whl", sha256: "p", depends: ["numpy", "python-dateutil"] },
    numpy: { file_name: "numpy.whl", sha256: "n", depends: [] },
    "python-dateutil": { file_name: "dateutil.whl", sha256: "d", depends: ["six"] },
    six: { file_name: "six.whl", sha256: "s", depends: [] },
    scipy: { file_name: "scipy.whl", sha256: "x", depends: ["numpy"] },
  },
};

describe("which wheels to self-host", () => {
  it("takes each asked-for package and everything it needs, once, nothing else", () => {
    expect(wheelsFor(lock, ["pandas"]).map((w) => w.file_name).sort()).toEqual([
      "dateutil.whl", "numpy.whl", "pandas.whl", "six.whl",
    ]);
  });
  it("refuses a package the lock file does not have", () => {
    expect(() => wheelsFor(lock, ["nope"])).toThrow(/nope/);
  });
});

describe("the hash check", () => {
  const bytes = Buffer.from("wheel bytes");
  const sha = createHash("sha256").update(bytes).digest("hex");
  it("accepts the file the lock file describes", () => {
    expect(matchesSha256(bytes, sha)).toBe(true);
  });
  it("rejects a changed file", () => {
    expect(matchesSha256(Buffer.from("tampered"), sha)).toBe(false);
  });
});

describe("fetching a wheel", () => {
  const good = Buffer.from("the real wheel");
  const sha = createHash("sha256").update(good).digest("hex");
  const wheel = { file_name: "w.whl", sha256: sha };
  const serving = (bytes: Buffer) => async () => new Response(new Uint8Array(bytes));

  it("downloads once, then uses the cached copy", async () => {
    const cache = new Map<string, Buffer>();
    let calls = 0;
    const fetcher = async () => {
      calls += 1;
      return new Response(new Uint8Array(good));
    };
    await fetchWheel(wheel, "https://x/", cache, fetcher);
    await fetchWheel(wheel, "https://x/", cache, fetcher);
    expect(calls).toBe(1);
  });
  it("downloads again when the cached copy no longer matches", async () => {
    const cache = new Map([["w.whl", Buffer.from("corrupted")]]);
    expect(await fetchWheel(wheel, "https://x/", cache, serving(good))).toEqual(good);
  });
  it("stops when the download does not match the lock file", async () => {
    const cache = new Map<string, Buffer>();
    await expect(fetchWheel(wheel, "https://x/", cache, serving(Buffer.from("tampered")))).rejects.toThrow(/SHA-256/);
    expect(cache.has("w.whl")).toBe(false);
  });
});

describe("a wheel from outside Pyodide's distribution", () => {
  it("downloads from its own pinned URL and must still match its SHA-256", async () => {
    const bytes = Buffer.from("flaml wheel");
    const sha = createHash("sha256").update(bytes).digest("hex");
    const asked: string[] = [];
    const fetcher = async (url: string | URL | Request) => {
      asked.push(String(url));
      return new Response(new Uint8Array(bytes));
    };
    const wheel = { file_name: "flaml.whl", sha256: sha, url: "https://pypi.example/flaml.whl" };
    await fetchWheel(wheel, "https://cdn.example/", new Map(), fetcher);
    expect(asked).toEqual(["https://pypi.example/flaml.whl"]);
    const tampered = { ...wheel, sha256: "0".repeat(64) };
    await expect(fetchWheel(tampered, "https://cdn.example/", new Map(), fetcher)).rejects.toThrow(/SHA-256/);
  });
});
