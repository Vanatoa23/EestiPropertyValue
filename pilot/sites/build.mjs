// Writes the two files of a private Site to dist/ and fails if they are not exactly the expected ones. It needs no network.
// Run: npm run build

import { createHash } from "node:crypto";
import { mkdirSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const FOLDER = dirname(fileURLToPath(import.meta.url));
const DIST = join(FOLDER, "dist");
const EXPECTED = {
  "dist/server/index.js": { size: 354396, sha256: "909cdbc0286d48b7631848d156f7ef2d8fee4480b7f69a88c75b925f1df96986" },
  "dist/.openai/hosting.json": { size: 58, sha256: "8aeb7068a0f24efc07fd7c95006ce71b6d9d2abc137fc41682d27faac09c4c27" },
};

/** Bundle the adapter for a Worker. Plugins are only for tests. A Node module stops the build. */
export async function bundle(plugins = []) {
  const { outputFiles: [file], metafile, warnings } = await build({
    entryPoints: [join(FOLDER, "worker.mjs")],
    bundle: true, minify: true, format: "esm", platform: "neutral", conditions: ["workerd", "worker"],
    write: false, metafile: true, logLevel: "silent", plugins,
  });
  const imports = Object.values(metafile.outputs).flatMap((output) => output.imports.map(({ path }) => path));
  if (warnings.length > 0 || imports.length > 0) throw new Error(`unusable bundle: ${JSON.stringify({ warnings, imports })}`);
  return file.contents;
}

function check(name, bytes) {
  const { size, sha256 } = EXPECTED[name];
  const actual = createHash("sha256").update(bytes).digest("hex");
  if (bytes.length !== size || actual !== sha256) {
    throw new Error(`${name}: ${bytes.length} bytes, SHA-256 ${actual}, expected ${size} bytes, SHA-256 ${sha256}`);
  }
  return `${name}: ${size} bytes, SHA-256 ${sha256}`;
}

/** Check what is really in dist/ and return one line for each file. */
function checkFolder() {
  const names = readdirSync(DIST, { recursive: true, withFileTypes: true })
    .filter((entry) => !entry.isDirectory())
    .map((entry) => relative(FOLDER, join(entry.parentPath, entry.name)).replaceAll("\\", "/"));
  if (names.sort().join() !== Object.keys(EXPECTED).sort().join()) throw new Error(`other files than expected: ${names.join(", ")}`);
  return names.map((name) => check(name, readFileSync(join(FOLDER, name))));
}

async function main() {
  rmSync(DIST, { recursive: true, force: true });
  const files = {
    "dist/server/index.js": await bundle(),
    "dist/.openai/hosting.json": readFileSync(join(FOLDER, "hosting.template.json")),
  };
  try {
    for (const [name, bytes] of Object.entries(files)) {
      mkdirSync(dirname(join(FOLDER, name)), { recursive: true });
      writeFileSync(join(FOLDER, name), bytes);
    }
    console.log(checkFolder().join("\n"));
  } catch (error) {
    rmSync(DIST, { recursive: true, force: true }); // nothing unchecked stays
    throw error;
  }
}

if (process.argv[1] !== undefined && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) await main();
