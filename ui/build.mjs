// Bundle the viewer into src/printforge/web/app/. The result is committed and
// ships in the Python package, so people who use PrintForge never need Node.
import { existsSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { build, context } from "esbuild";

const options = {
  entryPoints: { app: "src/main.jsx" },
  outdir: "../src/printforge/web/app",
  bundle: true,
  minify: true,
  format: "esm",
  target: ["es2022", "chrome123", "firefox120", "safari17.5"],
  jsx: "automatic",
  define: { "process.env.NODE_ENV": '"production"' },
  external: ["/static/*"],
  legalComments: "none", // licenses() writes the full texts
  metafile: true,
  logLevel: "info",
};
if (process.argv.includes("--watch")) await (await context(options)).watch();
else licenses(await build(options));

// The full license of every package that ended up in the bundle.
function licenses({ metafile }) {
  const found = new Map();
  for (const file of Object.keys(metafile.inputs)) {
    if (!file.includes("node_modules/")) continue;
    let dir = dirname(file);
    while (!existsSync(join(dir, "package.json")) || !JSON.parse(readFileSync(join(dir, "package.json"))).version) dir = dirname(dir);
    const { name, version, license } = JSON.parse(readFileSync(join(dir, "package.json")));
    if (found.has(name)) continue;
    const text = readdirSync(dir).find((f) => /^licen[sc]e/i.test(f));
    found.set(name, `${name} ${version} (${license})\n\n${text ? readFileSync(join(dir, text), "utf8").trim() : "No license file in the package."}`);
  }
  const all = [...found].sort(([a], [b]) => (a < b ? -1 : 1)).map(([, text]) => text);
  writeFileSync(join(options.outdir, "LICENSES.txt"), `${all.join(`\n\n${"-".repeat(72)}\n\n`)}\n`);
}
