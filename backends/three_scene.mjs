// afu-engine three 后端：起本地服务 + 无头 chrome 逐帧出 PNG
// 用法: node three_scene.mjs <job.json> <frames_dir>
import http from 'http';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { createRequire } from 'module';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const jobPath = process.argv[2];
const outDir = process.argv[3];
// 第 3 个参数是 three-render 目录，由 afu_engine 经 afu_paths 传进来；
// 不传才回落到环境变量 / 本仓库 vendor/（不再写死某台机器的绝对路径）。
const THREE_ROOT = process.argv[4] || process.env.AFU_THREE_RENDER ||
  path.resolve(__dirname, '..', 'vendor', 'three-render');
const require = createRequire(path.join(THREE_ROOT, 'package.json'));
const puppeteer = require('puppeteer-core');
const job = JSON.parse(fs.readFileSync(jobPath, 'utf8'));
// glb 模型：读成 data URL 塞进 job，网页端直接用 GLTFLoader 载入（免开额外静态路由）
for (const o of (job.objects || [])) {
  if (o && o.type === 'glb' && o.src) {
    o.src_data = 'data:model/gltf-binary;base64,' + fs.readFileSync(o.src).toString('base64');
  }
}
const W = job.width || 640, H = job.height || 360;
const FPS = job.fps || 24;
const TOTAL = job.frames || Math.max(1, Math.round(FPS * (job.seconds || 3)));
const CHROME = process.env.AFU_CHROME ||
  path.join(THREE_ROOT, 'chrome/chrome-headless-shell-linux64/chrome-headless-shell');
const PORT = 8811 + Math.floor(Math.random() * 60);

const MIME = { '.html': 'text/html', '.js': 'text/javascript', '.json': 'application/json' };
const server = http.createServer((req, res) => {
  const url = decodeURIComponent(req.url.split('?')[0]);
  let file;
  if (url.startsWith('/three/')) {
    file = path.join(THREE_ROOT, 'node_modules', url.slice(1));
  } else {
    file = path.join(__dirname, url === '/' ? 'three_scene.html' : url);
  }
  fs.readFile(file, (e, d) => {
    if (e) { res.writeHead(404); return res.end('nf ' + url); }
    res.writeHead(200, { 'Content-Type': MIME[path.extname(file)] || 'application/octet-stream' });
    res.end(d);
  });
});

const pad = n => String(n).padStart(4, '0');

(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  await new Promise(r => server.listen(PORT, '127.0.0.1', r));
  const browser = await puppeteer.launch({
    executablePath: CHROME,
    headless: true,
    args: [
      '--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage',
      '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader',
      '--disable-gpu-sandbox', `--window-size=${W},${H}`
    ],
    defaultViewport: { width: W, height: H, deviceScaleFactor: 1 }
  });
  const page = await browser.newPage();
  page.on('console', m => console.log('[page]', m.text()));
  page.on('pageerror', e => console.log('[pageerror]', e.message));
  await page.evaluateOnNewDocument(j => { window.JOB = j; }, job);
  await page.goto(`http://127.0.0.1:${PORT}/three_scene.html`, { waitUntil: 'load', timeout: 60000 });
  await page.waitForFunction('window.READY === true', { timeout: 60000 });

  const t0 = Date.now();
  for (let i = 0; i < TOTAL; i++) {
    const t = i / TOTAL;
    const dataUrl = await page.evaluate((tt, ii) => window.renderFrameJ(tt, ii), t, i);
    fs.writeFileSync(path.join(outDir, `${pad(i)}.png`), Buffer.from(dataUrl.split(',')[1], 'base64'));
    if (i === 0 || (i + 1) % 10 === 0 || i === TOTAL - 1) {
      const s = (Date.now() - t0) / 1000;
      console.log(`[three] ${i + 1}/${TOTAL}  ${((Date.now() - t0) / (i + 1)).toFixed(0)} ms/帧  已用 ${s.toFixed(1)}s`);
    }
  }
  console.log(`[three] DONE ${TOTAL} 帧 总 ${((Date.now() - t0) / 1000).toFixed(1)}s`);
  await browser.close();
  server.close();
})().catch(e => { console.error('FATAL', e); server.close(); process.exit(1); });
