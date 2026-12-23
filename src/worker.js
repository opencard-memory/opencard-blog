/* OpenCard Blog — Cloudflare Worker (static assets embedded at build time) */
/*__ASSETS__*/

const SITE = "https://blog.opencard.uk";

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".xml": "application/xml; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml; charset=utf-8",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".png": "image/png",
  ".ico": "image/x-icon",
  ".webmanifest": "application/manifest+json; charset=utf-8",
};

const CSP = [
  "default-src 'self'",
  "img-src 'self' data: https:",
  "style-src 'self' 'unsafe-inline'",
  "script-src 'self' https://static.cloudflareinsights.com",
  "font-src 'self' data:",
  "connect-src 'self' https://koreabrawl.duckdns.org https://cloudflareinsights.com",
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
].join("; ");

const securityHeaders = {
  "Content-Security-Policy": CSP,
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
  "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
  "Cross-Origin-Opener-Policy": "same-origin",
  "X-XSS-Protection": "0",
};

const binaryCache = new Map();

function decodeBase64(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
}

function extOf(path) {
  const m = /\.[a-z0-9]+$/i.exec(path);
  return m ? m[0].toLowerCase() : "";
}

function cacheControlFor(path) {
  const ext = extOf(path);
  if (ext === ".html") return "public, max-age=60, s-maxage=300, stale-while-revalidate=60";
  if (ext === ".css" || ext === ".js") return "public, max-age=3600";
  if (ext === ".jpg" || ext === ".jpeg" || ext === ".png" || ext === ".svg" || ext === ".ico") {
    return "public, max-age=86400";
  }
  if (ext === ".xml" || ext === ".txt") return "public, max-age=600";
  return "public, max-age=300";
}

function withSecurity(headers) {
  for (const [k, v] of Object.entries(securityHeaders)) headers.set(k, v);
  return headers;
}

function makeHeaders(path, contentType, extra) {
  const h = new Headers();
  withSecurity(h);
  h.set("Content-Type", contentType || MIME[extOf(path)] || "application/octet-stream");
  h.set("Cache-Control", cacheControlFor(path));
  if (extra) {
    for (const [k, v] of Object.entries(extra)) h.set(k, v);
  }
  return h;
}

function redirect(location, status = 301) {
  const h = new Headers();
  withSecurity(h);
  h.set("Location", location);
  h.set("Cache-Control", "public, max-age=600");
  return new Response(null, { status, headers: h });
}

function textResponse(path, method, status = 200) {
  const body = ASSETS[path];
  if (typeof body !== "string") return null;
  const headers = makeHeaders(path, null, { "X-OpenCard-Blog": "static" });
  if (method === "HEAD") return new Response(null, { status, headers });
  return new Response(body, { status, headers });
}

function binaryResponse(path, method, status = 200) {
  const b64 = BINARY_ASSETS[path];
  if (!b64) return null;
  let bytes = binaryCache.get(path);
  if (!bytes) {
    bytes = decodeBase64(b64);
    binaryCache.set(path, bytes);
  }
  const headers = makeHeaders(path, null, { "X-OpenCard-Blog": "static" });
  headers.set("Content-Length", String(bytes.byteLength));
  if (method === "HEAD") return new Response(null, { status, headers });
  return new Response(bytes, { status, headers });
}

function notFound(method) {
  const res = textResponse("/404.html", method, 404);
  if (res) return res;
  const headers = makeHeaders("/404.html", "text/html; charset=utf-8");
  return new Response("<!doctype html><html lang=\"ko\"><meta charset=\"utf-8\"><title>404 · OpenCard Blog</title><body><h1>404</h1><p>Page not found. <a href=\"/\">OpenCard Blog</a></p></body></html>", {
    status: 404,
    headers,
  });
}

function queryWith(url, location) {
  return location + url.search;
}

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const method = request.method;
    if (method !== "GET" && method !== "HEAD") {
      const headers = makeHeaders("/", "text/plain; charset=utf-8");
      headers.set("Allow", "GET, HEAD");
      return new Response("Method Not Allowed", { status: 405, headers });
    }

    // Only serve the canonical host (workers.dev preview and blog.opencard.uk both work)
    let path;
    try {
      path = decodeURIComponent(url.pathname);
    } catch (e) {
      return notFound(method);
    }
    if (path.includes("//") || path.includes("..") || path.includes("\\")) {
      return notFound(method);
    }

    // --- health check ---
    if (path === "/healthz" || path === "/health") {
      const body = JSON.stringify({
        ok: true,
        service: "opencard-blog",
        site: SITE,
        posts: Object.keys(ASSETS).filter((k) => k.startsWith("/posts/") && k.endsWith("/index.html")).length,
        languages: ["ko", "en"],
        assets: Object.keys(ASSETS).length,
        images: Object.keys(BINARY_ASSETS).length,
      });
      const headers = makeHeaders("/healthz", "application/json; charset=utf-8");
      headers.set("Cache-Control", "no-store");
      return new Response(method === "HEAD" ? null : body, { status: 200, headers });
    }

    // --- trailing slash / canonical redirects ---
    if (path === "/en") return redirect(queryWith(url, "/en/"));
    if (path === "/ko") return redirect(queryWith(url, "/"));
    if (path === "/ko/") return redirect(queryWith(url, "/"));
    if (path === "/posts" || path === "/posts/" || path === "/blog" || path === "/blog/") {
      return redirect(queryWith(url, "/"));
    }
    if (path === "/en/posts" || path === "/en/posts/" || path === "/en/blog" || path === "/en/blog/") {
      return redirect(queryWith(url, "/en/"));
    }
    if (path === "/feed" || path === "/feed.xml" || path === "/rss" || path === "/atom.xml") {
      return redirect(queryWith(url, "/rss.xml"));
    }
    if (path === "/en/feed" || path === "/en/feed.xml" || path === "/en/rss" || path === "/en/atom.xml") {
      return redirect(queryWith(url, "/en/rss.xml"));
    }
    if (path === "/terms/" || path === "/terms.html") return redirect(queryWith(url, "/terms"));
    if (path === "/privacy/" || path === "/privacy.html") return redirect(queryWith(url, "/privacy"));
    if (path === "/en/terms") return redirect(queryWith(url, "/terms?lang=en"));
    if (path === "/en/privacy") return redirect(queryWith(url, "/privacy?lang=en"));
    if (path === "/favicon.ico") return redirect("/icon.svg", 302);
    if (path === "/index.html") return redirect(queryWith(url, "/"));
    if (path === "/en/index.html") return redirect(queryWith(url, "/en/"));

    // post redirects (missing trailing slash)
    let m = /^(\/en)?\/posts\/([a-z0-9][a-z0-9-]*)$/.exec(path);
    if (m) return redirect(queryWith(url, path + "/"));

    // --- home ---
    if (path === "/") return textResponse("/index.html", method) || notFound(method);
    if (path === "/en/") return textResponse("/en/index.html", method) || notFound(method);

    // --- posts ---
    m = /^(\/en)?\/posts\/([a-z0-9][a-z0-9-]*)\/$/.exec(path);
    if (m) {
      const assetPath = `${m[1] || ""}/posts/${m[2]}/index.html`;
      const res = textResponse(assetPath, method);
      return res || notFound(method);
    }

    // --- legal ---
    if (path === "/terms") return textResponse("/terms.html", method) || notFound(method);
    if (path === "/privacy") return textResponse("/privacy.html", method) || notFound(method);

    // --- feeds / seo files ---
    if (path === "/rss.xml" || path === "/en/rss.xml" || path === "/sitemap.xml" || path === "/robots.txt") {
      return textResponse(path, method) || notFound(method);
    }

    // --- static text assets (styles.css, blog.js, icon.svg, terms.html, privacy.html, 404.html) ---
    if (ASSETS[path]) return textResponse(path, method);

    // --- binary assets (OG images) ---
    if (BINARY_ASSETS[path]) return binaryResponse(path, method);

    // --- some other extension request: 404 ---
    return notFound(method);
  },
};
