// Renders each HTML file of this folder to png/<name>-1920.png and png/<name>-1366.png.
// Command (no argument, Node with the package "playwright" is necessary):
//   node software/docs/ui-redesign/mockups/render.js
// The PNG files in the repository have 256 colours (smaller files). This script writes full colours.
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');
const { chromium } = require('playwright');

const SIZES = [[1920, 1080], [1366, 768]];

(async () => {
  const out = path.join(__dirname, 'png');
  fs.mkdirSync(out, { recursive: true });
  // index.html shows the PNG files of the other pages: it is the last one.
  const names = fs.readdirSync(__dirname).filter((n) => n.endsWith('.html')).sort()
    .sort((a, b) => (a === 'index.html') - (b === 'index.html'));
  const browser = await chromium.launch();
  let faults = 0;
  for (const [width, height] of SIZES) {
    const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
    for (const name of names) {
      await page.goto(pathToFileURL(path.join(__dirname, name)).href);
      const over = await page.evaluate(() => {
        const e = document.documentElement;
        return e.scrollWidth > e.clientWidth || e.scrollHeight > e.clientHeight;
      });
      if (over) { faults += 1; console.log(`${name} ${width}: the page is larger than the screen`); }
      await page.screenshot({ path: path.join(out, `${path.parse(name).name}-${width}.png`) });
    }
    await page.close();
  }
  await browser.close();
  console.log(`${names.length} pages, ${SIZES.length} sizes, ${faults} faults`);
})();
