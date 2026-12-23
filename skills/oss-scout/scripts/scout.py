#!/usr/bin/env python3
"""oss-scout: zero-dependency candidate collector for engineering/framework research.

Only collects candidates into fixed JSON; selection is left to the agent/human.
Sources: GitHub Search API + npm registry search. PyPI JSON API is detail-only.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CACHE_TTL = 24 * 60 * 60
CACHE_DIR = Path(os.environ.get("OSS_SCOUT_CACHE", Path.home() / ".cache" / "oss-scout"))
UA = "oss-scout/0.1 (+https://github.com; zero-dependency research helper)"


def fetch_json(url, headers=None):
    hdrs = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.load(resp)


def cache_path(kind, query):
    key = urllib.parse.quote(f"{kind}:{query}", safe="")
    return CACHE_DIR / f"{key}.json"


def read_cache(path):
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - data.get("cached_at", 0) < CACHE_TTL:
            return data["items"]
    except (OSError, ValueError, KeyError):
        pass
    return None


def write_cache(path, items):
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"cached_at": time.time(), "items": items}, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def github_search(query, warnings):
    """Return (items, ok). ok=False means request failed; do not cache failures."""
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
        {"q": query, "sort": "stars", "per_page": 8}
    )
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        data = fetch_json(url, headers)
    except (urllib.error.HTTPError, urllib.error.URLError, ValueError, TimeoutError) as e:
        warnings.append(f"github: {type(e).__name__}: {e}")
        return [], False
    items = []
    for r in data.get("items", []):
        lic = r.get("license") or {}
        items.append({
            "source": "github",
            "name": r.get("full_name"),
            "url": r.get("html_url"),
            "stars": r.get("stargazers_count"),
            "updated_at": r.get("pushed_at"),
            "license": lic.get("spdx_id") or "unknown",
            "language": r.get("language") or "unknown",
            "summary": (r.get("description") or "").strip(),
            "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
    return items, True


def npm_license(pkg_name, warnings):
    """Fetch SPDX license from npm package detail; unknown on any failure."""
    url = "https://registry.npmjs.org/" + urllib.parse.quote(pkg_name, safe="@/")
    try:
        data = fetch_json(url)
        lic = data.get("license")
        if isinstance(lic, dict):
            lic = lic.get("type")
        return lic or "unknown"
    except (urllib.error.HTTPError, urllib.error.URLError, ValueError, TimeoutError):
        return "unknown"


def npm_search(query, warnings):
    """Return (items, ok). ok=False means request failed; do not cache failures."""
    url = "https://registry.npmjs.org/-/v1/search?" + urllib.parse.urlencode({"text": query, "size": 8})
    try:
        data = fetch_json(url)
    except (urllib.error.HTTPError, urllib.error.URLError, ValueError, TimeoutError) as e:
        warnings.append(f"npm: {type(e).__name__}: {e}")
        return [], False
    items = []
    for obj in data.get("objects", []):
        pkg = obj.get("package") or {}
        name = pkg.get("name")
        items.append({
            "source": "npm",
            "name": name,
            "url": pkg.get("links", {}).get("npm") or pkg.get("links", {}).get("homepage"),
            "stars": None,
            "updated_at": pkg.get("date"),
            "license": npm_license(name, warnings) if name else "unknown",
            "language": "JavaScript/TypeScript",
            "summary": (pkg.get("description") or "").strip(),
            "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
    return items, True


def main():
    ap = argparse.ArgumentParser(description="Collect open-source candidates (engineering type only in v1).")
    ap.add_argument("--type", action="append", required=True, help="Task type; v1 script implements 'engineering' only.")
    ap.add_argument("--query", required=True, help="Research keywords.")
    args = ap.parse_args()

    if args.type[0] != "engineering":
        print(f"unsupported primary type for v1 script: {args.type[0]} (see SKILL.md routing table)", file=sys.stderr)
        return 2

    warnings = []
    for extra in args.type[1:]:
        if extra != "engineering":
            warnings.append(f"secondary type '{extra}' not implemented in v1 script; query manually per SKILL.md routing table")

    items = []
    ok_count = 0
    source_count = 0
    for kind, fn in (("github", github_search), ("npm", npm_search)):
        source_count += 1
        cp = cache_path(kind, args.query)
        cached = read_cache(cp)
        if cached is not None:
            items.extend(cached)
            ok_count += 1
            continue
        found, ok = fn(args.query, warnings)
        if ok:
            ok_count += 1
            write_cache(cp, found)  # includes successful empty results; never caches failures
        items.extend(found)

    status = "ok" if ok_count == source_count else ("partial" if ok_count else "failed")
    result = {
        "status": status,
        "type": args.type,
        "query": args.query,
        "candidates": items,
        "warnings": warnings,
        "note": "Candidates only; decide use / adapt / build in PROJECT-RESEARCH.md.",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if ok_count else 1


if __name__ == "__main__":
    sys.exit(main())
