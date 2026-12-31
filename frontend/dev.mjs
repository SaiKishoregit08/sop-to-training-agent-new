import { readFile } from "node:fs/promises";
import { createServer, request as httpRequest } from "node:http";
import { basename } from "node:path";
import { fileURLToPath } from "node:url";
import { context } from "esbuild";

const host = "127.0.0.1";
const uiPort = Number(process.env.WORKBENCH_UI_PORT ?? 5173);
const apiPort = Number(process.env.WORKBENCH_API_PORT ?? 8000);
if (![uiPort, apiPort].every((port) => Number.isInteger(port) && port > 0 && port <= 65535) || uiPort === apiPort) {
  throw new Error("Set distinct WORKBENCH_UI_PORT and WORKBENCH_API_PORT values between 1 and 65535.");
}

const ui = `http://${host}:${uiPort}`;
const api = `http://${host}:${apiPort}`;
const index = new URL("./index.html", import.meta.url);
const builder = await context({
  absWorkingDir: fileURLToPath(new URL("./", import.meta.url)),
  entryPoints: ["src/main.jsx"],
  bundle: true,
  jsx: "automatic",
  target: "es2022",
  loader: { ".png": "dataurl", ".woff2": "dataurl" },
  outdir: "dist",
  write: false,
});
const assets = {
  "/assets/main.js": "text/javascript; charset=utf-8",
  "/assets/main.css": "text/css; charset=utf-8",
};
const hopByHop = ["connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade"];

function forwardedHeaders(headers) {
  const omitted = new Set([...hopByHop, ...(headers.connection ?? "").toLowerCase().split(/\s*,\s*/)]);
  return Object.fromEntries(Object.entries(headers).filter(([name]) => !omitted.has(name)));
}

function reply(response, status, body, type = "application/json; charset=utf-8") {
  response.writeHead(status, { "Content-Type": type, "Cache-Control": "no-store" });
  response.end(body);
}

function forward(request, response, url) {
  const upstream = httpRequest(api, {
    path: url.pathname + url.search,
    method: request.method,
    headers: { ...forwardedHeaders(request.headers), host: `${host}:${apiPort}` },
  }, (backend) => {
    response.writeHead(backend.statusCode, forwardedHeaders(backend.headers));
    backend.on("error", () => response.destroy());
    backend.pipe(response);
  });
  upstream.on("error", () => {
    if (response.destroyed) return;
    if (response.headersSent) response.destroy();
    else reply(response, 502, JSON.stringify({ detail: `Start the workbench backend at ${api} and try again.` }));
  });
  request.on("error", () => upstream.destroy());
  response.on("close", () => {
    if (!response.writableFinished) upstream.destroy();
  });
  request.pipe(upstream);
}

async function serve(request, response) {
  const url = new URL(request.url, ui);
  if (url.pathname === "/health" || url.pathname.startsWith("/api/") || url.pathname.startsWith("/workbench/") || url.pathname.startsWith("/images/")) {
    forward(request, response, url);
    return;
  }
  if (request.method !== "GET" && request.method !== "HEAD") {
    reply(response, 405, '{"detail":"Method not allowed."}');
    return;
  }
  if (url.pathname === "/") {
    reply(response, 200, await readFile(index), "text/html; charset=utf-8");
    return;
  }
  if (Object.hasOwn(assets, url.pathname)) {
    const { outputFiles } = await builder.rebuild();
    const bundle = outputFiles.find((file) => basename(file.path) === basename(url.pathname));
    if (bundle) {
      reply(response, 200, bundle.contents, assets[url.pathname]);
      return;
    }
  }
  reply(response, 404, '{"detail":"Not found."}');
}

const server = createServer((request, response) => {
  serve(request, response).catch((error) => {
    console.error(error.message);
    reply(response, 500, '{"detail":"The frontend build failed. Check the frontend terminal."}');
  });
});
server.on("error", async (error) => {
  console.error(error.message);
  await builder.dispose();
  process.exitCode = 1;
});
server.listen(uiPort, host, () => console.log(`Workbench frontend: ${ui}\nBackend API: ${api}`));
