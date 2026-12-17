import { readFileSync } from "node:fs";
import { defineConfig } from "vite";

const licenseManifest = "bundled-licenses.json";

export default defineConfig({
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
