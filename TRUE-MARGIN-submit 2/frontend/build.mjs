import { execFileSync } from 'node:child_process';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const root = fileURLToPath(new URL('./', import.meta.url));
const data = execFileSync('python3', ['-B', 'build_data.py'], { cwd: root, encoding: 'utf8' });
const javascript = await build({
  absWorkingDir: root,
  entryPoints: ['src/app.tsx'],
  bundle: true,
  write: false,
  minify: true,
  format: 'iife',
  target: 'es2022',
  define: { __DEMO_DATA__: data, 'process.env.NODE_ENV': '"production"' },
});
const css = await readFile(new URL('./src/styles.css', import.meta.url), 'utf8');
const script = javascript.outputFiles[0].text.replace(/<\/script/gi, '<\\/script');
const page = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>TRUE MARGIN · 广告算账本</title>
<style>${css}</style>
</head>
<body><div id="root"></div><noscript>请在浏览器中启用 JavaScript 以体验离线 Demo。</noscript><script>${script}</script></body>
</html>
`;
const destination = new URL('./dist/', import.meta.url);
await mkdir(destination, { recursive: true });
await writeFile(new URL('index.html', destination), page, 'utf8');
