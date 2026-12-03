import http from 'node:http';
import fs from 'node:fs/promises';
import { apiHandler } from './server.mjs';

const host = '127.0.0.1';
const port = Number(process.env.PORT || 4173);
const origin = `http://${host}:${port}`;

// Serve only the assets this page uses. API requests share the same origin.
const assets = new Map([
  ['/', ['index.html', 'text/html; charset=utf-8']],
  ['/style.css', ['style.css', 'text/css; charset=utf-8']],
  ['/app.js', ['app.js', 'text/javascript; charset=utf-8']],
  ['/favicon.svg', ['favicon.svg', 'image/svg+xml']],
]);

async function readBody(request) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  return Buffer.concat(chunks);
}

http.createServer(async (request, response) => {
  try {
    const url = new URL(request.url, origin);
    if (url.pathname.startsWith('/api/')) {
      const body = ['GET', 'HEAD'].includes(request.method) ? undefined : await readBody(request);
      const result = await apiHandler(new Request(url, { method: request.method, headers: request.headers, body }));
      const content = await result.text();
      response.writeHead(result.status, Object.fromEntries(result.headers));
      response.end(content);
      return;
    }

    const asset = assets.get(url.pathname);
    if (!asset) {
      response.writeHead(404);
      response.end('Not found');
      return;
    }
    const [filename, contentType] = asset;
    const content = await fs.readFile(new URL(`./public/${filename}`, import.meta.url));
    response.writeHead(200, { 'Content-Type': contentType });
    response.end(content);
  } catch {
    response.writeHead(500);
    response.end('Server error');
  }
}).listen(port, host, () => console.log(`Local: ${origin}`));
