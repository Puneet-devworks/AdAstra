/**
 * Minimal Cloudflare Pages Function: same-origin proxy for /api/* -> fixed Northflank backend.
 *
 * Required environment variable on Cloudflare Pages:
 *   ADASTRA_BACKEND_URL=https://api.adastra.solutioneers.in
 */

const HOP_BY_HOP_AND_SPOOFABLE_HEADERS = [
  "host",
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "x-forwarded-for",
  "x-forwarded-host",
  "x-forwarded-proto",
  "forwarded",
  "cf-connecting-ip",
  "cf-ipcountry",
  "cf-ray",
  "cf-visitor",
];

const FORWARDED_REQUEST_HEADERS = [
  "accept",
  "accept-language",
  "authorization",
  "content-type",
  "cookie",
  "origin",
  "referer",
  "user-agent",
  "x-csrf-token",
  "x-request-id",
  "x-workspace-id",
];

export async function onRequest(context) {
  const { request, env } = context;
  const rawBackend = (env.ADASTRA_BACKEND_URL || "").trim().replace(/\/+$/, "");

  if (!rawBackend) {
    return new Response(
      JSON.stringify({ error: "proxy_misconfigured", message: "ADASTRA_BACKEND_URL is not configured." }),
      {
        status: 502,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-store, private",
        },
      }
    );
  }

  let backendBase;
  try {
    backendBase = new URL(rawBackend);
  } catch {
    return new Response(
      JSON.stringify({ error: "proxy_misconfigured", message: "ADASTRA_BACKEND_URL is invalid." }),
      {
        status: 502,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-store, private",
        },
      }
    );
  }

  if (backendBase.protocol !== "https:" && backendBase.protocol !== "http:") {
    return new Response(
      JSON.stringify({ error: "proxy_misconfigured", message: "Unsupported backend protocol." }),
      {
        status: 502,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-store, private",
        },
      }
    );
  }

  const incomingUrl = new URL(request.url);
  // Strictly allow /api/* only and reject path/origin smuggling tricks
  if (
    !incomingUrl.pathname.startsWith("/api/") ||
    incomingUrl.pathname.includes("//") ||
    incomingUrl.pathname.includes("\\") ||
    incomingUrl.pathname.includes("@")
  ) {
    return new Response(
      JSON.stringify({ error: "bad_request", message: "Invalid API proxy path." }),
      {
        status: 400,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-store, private",
        },
      }
    );
  }

  const targetUrl = new URL(`${incomingUrl.pathname}${incomingUrl.search}`, backendBase.origin);
  if (targetUrl.origin !== backendBase.origin) {
    return new Response(
      JSON.stringify({ error: "forbidden", message: "Proxy destination mismatch." }),
      {
        status: 403,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "no-store, private",
        },
      }
    );
  }

  const upstreamHeaders = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const val = request.headers.get(name);
    if (val !== null) {
      upstreamHeaders.set(name, val);
    }
  }
  for (const name of HOP_BY_HOP_AND_SPOOFABLE_HEADERS) {
    upstreamHeaders.delete(name);
  }
  // Ensure backend always sees the true frontend Origin (for allowlisted OIDC binding)
  if (!upstreamHeaders.has("origin")) {
    upstreamHeaders.set("origin", incomingUrl.origin);
  }

  const method = request.method.toUpperCase();
  const hasBody = method !== "GET" && method !== "HEAD";
  const upstreamResponse = await fetch(targetUrl.toString(), {
    method,
    headers: upstreamHeaders,
    body: hasBody ? request.body : undefined,
    redirect: "manual",
  });

  const respHeaders = new Headers();
  for (const [k, v] of upstreamResponse.headers.entries()) {
    const low = k.toLowerCase();
    if (low === "set-cookie" || low === "transfer-encoding" || low === "connection") {
      continue;
    }
    respHeaders.set(k, v);
  }
  // Preserve multiple Set-Cookie headers cleanly (host-only cookies on frontend domain)
  const setCookies =
    typeof upstreamResponse.headers.getSetCookie === "function"
      ? upstreamResponse.headers.getSetCookie()
      : [];
  for (const cookie of setCookies) {
    respHeaders.append("Set-Cookie", cookie);
  }

  // Never cache authenticated or dynamic API responses at the CDN edge
  respHeaders.set("Cache-Control", "no-store, private");
  respHeaders.set("Pragma", "no-cache");
  respHeaders.set("Vary", "Origin, Cookie");

  return new Response(upstreamResponse.body, {
    status: upstreamResponse.status,
    statusText: upstreamResponse.statusText,
    headers: respHeaders,
  });
}
