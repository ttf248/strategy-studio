import { readFileSync } from "node:fs";
import { join } from "node:path";

export const defaultApiOrigin = "http://127.0.0.1:8000";
const runtimeConfigFilename = "strategy-studio-frontend-runtime.json";

type FrontendRuntimePayload = {
  apiOrigin?: unknown;
};

function readFrontendRuntimePayload(): FrontendRuntimePayload {
  try {
    return JSON.parse(readFileSync(join(process.cwd(), runtimeConfigFilename), "utf-8")) as FrontendRuntimePayload;
  } catch {
    return {};
  }
}

export function resolveBackendOrigin(): string {
  const payload = readFrontendRuntimePayload();
  const rawOrigin = typeof payload.apiOrigin === "string" ? payload.apiOrigin : defaultApiOrigin;
  return rawOrigin.replace(/\/+$/, "");
}

function copyProxyHeaders(source: Headers): Headers {
  const headers = new Headers(source);
  headers.delete("connection");
  headers.delete("content-length");
  headers.delete("host");
  return headers;
}

function acceptsGzip(value: string): boolean {
  const encodings = new Map(value.toLowerCase().split(",").map((part) => {
    const [name, ...parameters] = part.trim().split(";");
    const quality = parameters.map((item) => item.trim()).find((item) => item.startsWith("q="));
    const weight = quality ? Number(quality.slice(2)) : 1;
    return [name, Number.isFinite(weight) && weight >= 0 && weight <= 1 ? weight : 0] as const;
  }));
  return (encodings.get("gzip") ?? encodings.get("*") ?? 0) > 0;
}

export async function proxyBackendRequest(request: Request, upstreamPath: string): Promise<Response> {
  const incomingUrl = new URL(request.url);
  const upstreamUrl = new URL(upstreamPath, `${resolveBackendOrigin()}/`);
  upstreamUrl.search = incomingUrl.search;
  const method = request.method.toUpperCase();
  const upstreamHeaders = copyProxyHeaders(request.headers);
  // Node fetch 会自动解压响应；让上游传原文，在浏览器这一跳压缩一次。
  upstreamHeaders.set("accept-encoding", "identity");
  const response = await fetch(upstreamUrl, {
    method,
    headers: upstreamHeaders,
    body: method === "GET" || method === "HEAD" ? undefined : await request.arrayBuffer(),
    cache: "no-store",
    redirect: "manual",
    signal: request.signal,
  });
  const headers = new Headers(response.headers);
  const contentLength = headers.get("content-length");
  headers.delete("content-length");
  headers.delete("transfer-encoding");
  headers.delete("connection");
  // 即便上游忽略 identity，也不能把已解压的 body 配上旧压缩头转发。
  if (/^(gzip|deflate|br)$/i.test(headers.get("content-encoding") ?? "")) {
    headers.delete("content-encoding");
  }
  let body = response.body;
  if (body && method !== "HEAD" && /\bapplication\/(?:[\w.-]+\+)?json\b/i.test(headers.get("content-type") ?? "") && !headers.has("content-encoding")) {
    const vary = headers.get("vary");
    if (!vary?.split(",").some((item) => ["accept-encoding", "*"].includes(item.trim().toLowerCase()))) {
      headers.set("vary", vary ? `${vary}, Accept-Encoding` : "Accept-Encoding");
    }
    if (response.status !== 206 && !/\bno-transform\b/i.test(headers.get("cache-control") ?? "") && (contentLength === null || Number(contentLength) >= 1024) && acceptsGzip(request.headers.get("accept-encoding") ?? "")) {
      body = body.pipeThrough(new CompressionStream("gzip"));
      headers.set("content-encoding", "gzip");
      const etag = headers.get("etag");
      if (etag && !etag.startsWith("W/")) headers.set("etag", `W/${etag}`);
    }
  }
  return new Response(body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}

