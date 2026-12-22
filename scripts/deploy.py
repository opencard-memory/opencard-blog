#!/usr/bin/env python3
"""Deploy OpenCard Blog Worker to Cloudflare (Workers + custom domain blog.opencard.uk).

Required environment variable (kept in the vault, never in the repo):
  CLOUDFLARE_STATUS_TOKEN   Cloudflare API token (Workers Scripts Edit + DNS/Workers Routes Edit on opencard.uk)

Usage:
  CLOUDFLARE_STATUS_TOKEN="$CLOUDFLARE_STATUS_TOKEN" python3 scripts/deploy.py

The build (scripts/build.py) embeds every pre-rendered HTML page, feed and OG image
into dist/worker.js, so this script uploads one module and wires the hostname:
  1. PUT  /accounts/{ACCOUNT}/workers/scripts/opencard-blog
  2. ensure AAAA  blog.opencard.uk -> 100:: (proxied)  [custom-domain placeholder]
  3. ensure Worker route blog.opencard.uk/* -> opencard-blog
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import urllib.error
import urllib.request
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build as blog_build  # noqa: E402

API = "https://api.cloudflare.com/client/v4"
ACCOUNT = os.environ.get("CF_ACCOUNT_ID", "c8d5330266914c4549b5ae3da3c9ecc0")
ZONE = os.environ.get("CF_ZONE_ID", "b58b38737d539b37cc30974e150d837d")
WORKER = "opencard-blog"
HOSTNAME = "blog.opencard.uk"
ROUTE_PATTERN = "blog.opencard.uk/*"
TOKEN = os.environ.get("CLOUDFLARE_STATUS_TOKEN", "")


def multipart(fields):
    boundary = "----ocblog" + uuid.uuid4().hex
    out = []
    for name, value, filename, ctype in fields:
        out.append(f"--{boundary}\r\n".encode())
        if filename is not None:
            out.append(f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode())
            out.append(f"Content-Type: {ctype or 'application/octet-stream'}\r\n\r\n".encode())
            out.append(value if isinstance(value, bytes) else value.encode())
            out.append(b"\r\n")
        else:
            out.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
            out.append(value if isinstance(value, bytes) else str(value).encode())
            out.append(b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def api(method, path, data=None, body=None, content_type=None):
    url = API + path
    headers = {"Authorization": f"Bearer {TOKEN}"}
    if content_type:
        headers["Content-Type"] = content_type
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw.decode(errors="replace")}


def upload_worker():
    dist = blog_build.build()
    script = dist.read_bytes()
    metadata = {
        "main_module": "worker.js",
        "compatibility_date": "2026-12-01",
        "bindings": [
            {"type": "plain_text", "name": "SITE_URL", "text": "https://blog.opencard.uk"},
        ],
    }
    body, ctype = multipart(
        [
            ("metadata", json.dumps(metadata), None, "application/json"),
            ("worker.js", script, "worker.js", "application/javascript+module"),
        ]
    )
    st, r = api("PUT", f"/accounts/{ACCOUNT}/workers/scripts/{WORKER}", body=body, content_type=ctype)
    if st != 200 or not r.get("success"):
        raise SystemExit(f"Worker upload failed: {st} {json.dumps(r)[:800]}")
    print("worker uploaded:", r.get("result", {}).get("modified_on") or "ok")


def ensure_dns():
    st, r = api("GET", f"/zones/{ZONE}/dns_records?name={HOSTNAME}")
    records = r.get("result", []) if st == 200 and isinstance(r, dict) else []
    for rec in records:
        if rec.get("type") == "AAAA" and rec.get("content") == "100::" and rec.get("proxied"):
            print("DNS AAAA placeholder already present:", HOSTNAME, "-> 100::")
            return True
    # no suitable placeholder: create one (if another record exists, report instead of overwriting)
    existing = [rec for rec in records if rec.get("name") == HOSTNAME]
    if existing:
        print("existing DNS records for hostname (not overwritten):", [(x.get("type"), x.get("content")) for x in existing])
        return False
    payload = {"type": "AAAA", "name": "blog", "content": "100::", "proxied": True, "ttl": 1}
    st, r = api("POST", f"/zones/{ZONE}/dns_records", payload)
    if st == 200 and r.get("success"):
        print("DNS AAAA created: blog.opencard.uk -> 100:: (proxied)")
        return True
    print("DNS create failed:", st, json.dumps(r)[:400])
    return False


def ensure_route():
    st, r = api("GET", f"/zones/{ZONE}/workers/routes")
    routes = r.get("result", []) if st == 200 and isinstance(r, dict) else []
    for route in routes:
        if route.get("pattern") == ROUTE_PATTERN:
            if route.get("script") == WORKER:
                print("worker route already set:", ROUTE_PATTERN, "->", WORKER)
                return True
            rid = route.get("id")
            st2, r2 = api("PUT", f"/zones/{ZONE}/workers/routes/{rid}", {"pattern": ROUTE_PATTERN, "script": WORKER})
            print("worker route updated:", st2, json.dumps(r2)[:300])
            return st2 == 200 and bool(r2.get("success"))
    st, r = api("POST", f"/zones/{ZONE}/workers/routes", {"pattern": ROUTE_PATTERN, "script": WORKER})
    if st == 200 and r.get("success"):
        print("worker route created:", ROUTE_PATTERN, "->", WORKER)
        return True
    print("worker route create failed:", st, json.dumps(r)[:400])
    return False


def main():
    if not TOKEN:
        raise SystemExit("missing env: CLOUDFLARE_STATUS_TOKEN")
    upload_worker()
    ensure_dns()
    ensure_route()
    print("done.")


if __name__ == "__main__":
    main()
