// Screenshot a learning page (top of page):  node page-shot.mjs index.html /tmp/out.png [height]
import { chromium } from 'playwright';
const [f, out, h] = process.argv.slice(2);
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1400, height: +(h || 1400) } });
await p.goto('file://' + new URL('../../learning/' + f, import.meta.url).pathname);
await p.screenshot({ path: out }); await b.close();
