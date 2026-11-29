// Put the rendered page into the HTML file, so that it reads without JavaScript.
import { copyFileSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const at = (path) => fileURLToPath(new URL(path, import.meta.url));
const { render } = await import(at("../dist-ssr/server.js"));
const page = at("../dist-site/index.html");
writeFileSync(page, readFileSync(page, "utf8").replace("<!--app-->", render()));
for (const name of ["og.png", "logo.svg", "logo-dark.svg"]) copyFileSync(at(`../../brand/${name}`), at(`../dist-site/${name}`));
rmSync(at("../dist-ssr"), { recursive: true });
