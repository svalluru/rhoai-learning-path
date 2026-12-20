// Contact sheets of every flow diagram on the learning pages, for a quick visual check.
//   cd tools/ui-verify && node flow-sheets.mjs [area-03]   -> /tmp/flowshots/area-NN-*.png
import { chromium } from 'playwright';
import fs from 'fs';
const dir = new URL('../../learning/', import.meta.url).pathname;
const only = process.argv[2] || 'area-';
const files = fs.readdirSync(dir).filter(f => f.startsWith(only) && f.endsWith('.html'));
fs.mkdirSync('/tmp/flowshots', { recursive: true });
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1500, height: 900 } });
for (const f of files) {
  await p.goto('file://' + dir + f);
  const { html, css, n } = await p.evaluate(() => {
    const s = [...document.querySelectorAll('svg.flow')];
    return {
      n: s.length,
      css: [...document.querySelectorAll('style')].map(x => x.textContent).join('\n'),
      html: s.map(x => { const c = x.closest('[id]'); return `<div style="border:1px solid #ccc;margin:4px;padding:4px;display:inline-block;vertical-align:top"><b>${c ? c.id : ''}</b><br>${x.outerHTML}</div>`; }).join('')
    };
  });
  const q = await b.newPage({ viewport: { width: 2000, height: 900 } });
  await q.setContent(`<style>${css}</style><body style="background:#fff">${html}</body>`);
  await q.screenshot({ path: `/tmp/flowshots/${f.replace('.html', '.png')}`, fullPage: true });
  await q.close(); console.log(f, n);
}
await b.close();
