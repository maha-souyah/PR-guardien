#!/usr/bin/env node
// Renders an .excalidraw file with the REAL Excalidraw library (hand-drawn strokes, Excalifont)
// in the installed Google Chrome, and writes <name>.svg and <name>.png next to it.
//
//   cd docs/diagrams && npm install   # once: installs puppeteer-core (uses your Chrome, no download)
//   node render_excalidraw.mjs architecture.excalidraw
//
// Internet access is needed (the library and its fonts come from esm.sh).
// Manual alternative: https://excalidraw.com -> Open -> Export image.
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import puppeteer from "puppeteer-core";

const CHROME = process.env.CHROME_PATH || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const LIB = "https://esm.sh/@excalidraw/excalidraw@0.18.0?bundle";
const src = resolve(process.argv[2] || "architecture.excalidraw");
const scene = JSON.parse(readFileSync(src, "utf8"));

const browser = await puppeteer.launch({ executablePath: CHROME, headless: true });
try {
  const page = await browser.newPage();
  await page.goto("about:blank");
  const svg = await page.evaluate(async (lib, scene) => {
    const { exportToSvg } = await import(lib);
    const el = await exportToSvg({
      elements: scene.elements,
      appState: { ...scene.appState, exportBackground: true, viewBackgroundColor: "#ffffff",
                  exportWithDarkMode: false, exportPadding: 30 },
      files: scene.files || {},
    });
    return el.outerHTML;
  }, LIB, scene);
  const svgPath = src.replace(/\.excalidraw$/, ".svg");
  writeFileSync(svgPath, svg);

  const [, w, h] = svg.match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/).map(Number);
  await page.setViewport({ width: Math.ceil(w), height: Math.ceil(h), deviceScaleFactor: 1 });
  await page.setContent(`<html><body style="margin:0">${svg}</body></html>`);
  await page.evaluate(() => document.fonts.ready);
  const pngPath = src.replace(/\.excalidraw$/, ".png");
  await page.screenshot({ path: pngPath, clip: { x: 0, y: 0, width: w, height: h } });
  console.log(`✓ ${svgPath.split("/").pop()} and ${pngPath.split("/").pop()} rendered by Excalidraw (${w}x${h})`);
} finally {
  await browser.close();
}
