import { readFileSync } from "node:fs";
import { defineConfig } from "vite";

const licenseManifest = "bundled-licenses.json";

export default defineConfig({
  // The query engine resolves its WASM file relative to its original module in development.
  optimizeDeps: { exclude: ["@arqlet/query"] },
  build: {
    license: { fileName: licenseManifest },
  },
  plugins: [
    {
      name: "explorer-license-notices",
      apply: "build",
      generateBundle: {
        order: "post",
        handler(_options, bundle) {
          const licenses = JSON.parse(bundle[licenseManifest].source);
          // Vite's client manifest omits the worker and the crates compiled into its WASM module.
          const queryFile = (file) => readFileSync(new URL(file, import.meta.resolve("@arqlet/query")), "utf8").trim();
          const { name, version } = JSON.parse(queryFile("package.json"));
          licenses.push({
            name, version, identifier: "MIT",
            text: `${queryFile("LICENSE-MIT")}\n\n${queryFile("THIRD_PARTY_NOTICES.md")}`,
          });
          const sections = licenses.map(({ name, version, identifier, text }) => {
            // Some npm packages omit the upstream license from their tarballs.
            const fallback = new URL(`./licenses/${name}@${version}.txt`, import.meta.url);
            const notice = text || readFileSync(fallback, "utf8").trim();
            const heading = identifier ? `${name} ${version} (${identifier})` : `${name} ${version}`;
            return `## ${heading}\n\n${notice}`;
          });

          delete bundle[licenseManifest];
          this.emitFile({
            type: "asset",
            fileName: "assets/third-party-licenses.md",
            source: `# Explorer third-party licenses\n\n${sections.join("\n\n")}\n`,
          });
        },
      },
    },
  ],
});
