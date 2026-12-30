// Renders the PWA icons from web/icon/*.svg: `npm run icons`.
import { readFileSync, writeFileSync } from "node:fs";
import { Resvg } from "@resvg/resvg-js";

const here = new URL("..", import.meta.url);
const jobs = [
  ["icon/icon.svg", "public/icon-192.png", 192],
  ["icon/icon.svg", "public/icon-512.png", 512],
  ["icon/icon-maskable.svg", "public/icon-maskable-512.png", 512],
];
for (const [src, out, size] of jobs) {
  const svg = readFileSync(new URL(src, here), "utf8");
  const png = new Resvg(svg, { fitTo: { mode: "width", value: size } }).render().asPng();
  writeFileSync(new URL(out, here), png);
  console.log(`${out} ${size}x${size} ${png.length} bytes`);
}
