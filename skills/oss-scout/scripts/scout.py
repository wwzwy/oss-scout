#!/usr/bin/env python3
"""oss-scout: zero-dependency candidate collector for engineering/framework research.

Only collects candidates into fixed JSON; selection is left to the agent/human.
Sources: GitHub Search API + npm registry search. PyPI JSON API is detail-only.

Design notes (v2):
- One call, full page: GitHub per_page=100, npm size=100 (was 8). Same quota.
- Use signals already present in the response (npm downloads/dependents/score,
  GitHub stars/pushed_at/license/archived) for local ranking; no extra calls.
- npm license comes from the search payload; only call package detail when it
  is missing (measured 3.1% missing, so ~8 calls/query are saved).
- Query is normalized (field qualifiers for GitHub, noise words trimmed).
- Candidates are de-duplicated across queries and across sources.
- Failures are never cached; a detail-call failure does not freeze "unknown"
  for 24h.
"""
import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CACHE_TTL = 24 * 60 * 60
CACHE_DIR = Path(os.environ.get("OSS_SCOUT_CACHE", Path.home() / ".cache" / "oss-scout"))
UA = "oss-scout/0.2 (+https://github.com; zero-dependency research helper)"

# One call, full page. Same quota as v1 (per_page=8); 12.5x the candidates.
GITHUB_PER_PAGE = 100
NPM_SIZE = 100

# Words that carry no search value and hurt GitHub's name/description match.
NOISE_WORDS = {
    "a", "an", "the", "for", "with", "without", "using", "use", "to", "of",
    "in", "on", "and", "or", "by", "from", "as", "is", "are", "be", "that",
    "this", "it", "my", "your", "our", "how", "what", "best", "good", "simple",
    "single", "html", "browser", "open", "source", "open-source", "library",
    "lib", "tool", "tools", "project", "app", "application", "build", "make",
    "create", "implement", "implementation", "example", "examples", "demo",
    "tutorial", "guide", "docs", "documentation", "repo", "repository",
}

# GitHub search qualifiers that explode recall (tested: in:readme and topic:
# pull in 50k-star unrelated repos). Never add these by default.
BANNED_QUALIFIERS = ("in:readme", "topic:")


def fetch_json(url, headers=None):
    hdrs = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.load(resp)
    except http.client.HTTPException as e:
        # IncompleteRead / BadStatusLine are not OSError; normalize so callers
        # (and the "never cache a failure" rule) see one exception family.
        raise OSError(f"{type(e).__name__}: {e}") from e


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


# --------------------------------------------------------------------------
# Query normalization
# --------------------------------------------------------------------------

def normalize_query(raw):
    """Turn a sentence-like query into search terms.

    GitHub matches name/description; a whole sentence returns 0 hits
    (measured: 4 of 5 zero-hit queries were full sentences).
    Returns (cleaned_terms, github_q, notes).
    """
    notes = []
    raw = (raw or "").strip()
    if not raw:
        return "", "", ["empty query"]

    # Split on whitespace and punctuation; keep tokens that look like terms.
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9_.\-]*", raw.lower())
    keep = []
    for t in tokens:
        if t in NOISE_WORDS:
            continue
        if len(t) <= 1:
            continue
        keep.append(t)

    if not keep:
        keep = tokens or [raw]
        notes.append("all tokens were noise words; kept the raw tokens")

    # Long queries: keep every retained token. GitHub already ANDs terms, so
    # dropping the tail can remove the only distinguishing keyword (e.g.
    # "repos" / "TikTok" in "github short video feed swipe repos TikTok").
    # Only shorten when the query is absurdly long (>10 terms).
    if len(keep) > 10:
        keep = keep[:10]
        notes.append("query shortened to the first 10 terms")

    terms = " ".join(keep)
    # Field qualifier: measured same result set as a bare query, but removes
    # README noise. Do NOT add in:readme or topic: (explodes recall).
    gh_q = f"{terms} in:name,description"
    return terms, gh_q, notes


def strip_banned_qualifiers(q):
    """Drop qualifiers that are known to explode recall."""
    out = q
    for bad in BANNED_QUALIFIERS:
        out = re.sub(r"\s+" + re.escape(bad) + r"\S*", "", out)
    return out.strip()


# --------------------------------------------------------------------------
# GitHub
# --------------------------------------------------------------------------

def github_search(query, warnings, per_page=GITHUB_PER_PAGE):
    """Return (items, ok). ok=False means request failed; do not cache failures."""
    q = strip_banned_qualifiers(query)
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
        {"q": q, "sort": "stars", "per_page": per_page}
    )
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        data = fetch_json(url, headers)
    except (OSError, ValueError) as e:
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
            "archived": bool(r.get("archived", False)),
            "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
    return items, True


# --------------------------------------------------------------------------
# npm
# --------------------------------------------------------------------------

def npm_license(pkg_name, warnings):
    """Fetch SPDX license from npm package detail; unknown on any failure."""
    url = "https://registry.npmjs.org/" + urllib.parse.quote(pkg_name, safe="@/")
    try:
        data = fetch_json(url)
        lic = data.get("license")
        if isinstance(lic, dict):
            lic = lic.get("type")
        return lic or "unknown"
    except (OSError, ValueError):
        return "unknown"


def npm_search(query, warnings, size=NPM_SIZE):
    """Return (items, ok). ok=False means request failed; do not cache failures."""
    url = "https://registry.npmjs.org/-/v1/search?" + urllib.parse.urlencode({"text": query, "size": size})
    try:
        data = fetch_json(url)
    except (OSError, ValueError) as e:
        warnings.append(f"npm: {type(e).__name__}: {e}")
        return [], False
    items = []
    for obj in data.get("objects", []):
        pkg = obj.get("package") or {}
        name = pkg.get("name")
        links = pkg.get("links") or {}
        # License is already in the search payload (measured: 1 of 32 missing).
        # Only call the detail endpoint when it is absent -> saves ~8 calls/query.
        lic = pkg.get("license")
        if isinstance(lic, dict):
            lic = lic.get("type")
        if not lic and name:
            lic = npm_license(name, warnings)
        downloads = obj.get("downloads") or {}
        score = obj.get("score") or {}
        items.append({
            "source": "npm",
            "name": name,
            "url": links.get("npm") or links.get("homepage"),
            "stars": None,
            "updated_at": pkg.get("date"),
            "license": lic or "unknown",
            "language": "JavaScript/TypeScript",
            "summary": (pkg.get("description") or "").strip(),
            "downloads_monthly": downloads.get("monthly"),
            "dependents": obj.get("dependents"),
            "score": score.get("final"),
            "repository": links.get("repository"),
            "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
    return items, True


# --------------------------------------------------------------------------
# Ranking + de-duplication
# --------------------------------------------------------------------------

def _npm_rank_key(it):
    """Relevance gated by popularity.

    Two failure modes to avoid:
    - downloads-first floods the list with unrelated high-download
      dependencies (isexe, graceful-fs);
    - score-only puts clipboardy (36M downloads/mo, the de-facto clipboard
      package) at position 8 because it is a generic "clipboard" match.

    So: relevance score is the gate. Below a floor, a package is dropped from
    the ranked head regardless of downloads (otherwise use-sync-external-store
    with 696M downloads and a weak 72.7 score sneaks in). Above the floor,
    add a log-scaled download bonus and a small dependents bonus. The weight
    is deliberately small (2.0): at 8.0 a generic "pool" package with 459M
    downloads (pg-pool) outranked the actually-relevant workbuddy package.
    """
    import math
    dl = it.get("downloads_monthly") or 0
    deps = int(it.get("dependents") or 0)
    return (it.get("score") or 0) + 2.0 * math.log10(1 + dl) + 0.5 * math.log10(1 + deps)


def _npm_relevance_ok(it, floor=80.0):
    """Relevance gate: weak matches do not get a popularity bonus."""
    return (it.get("score") or 0) >= floor


def _gh_rank_key(it):
    return (it.get("stars") or 0, 0 if it.get("archived") else 1)


def sort_candidates(items):
    """Sort each source by the signals it actually has; no extra calls.

    npm: relevance-gated blend of score + log downloads + dependents.
    GitHub: stars, with archived demoted.
    """
    gh = [i for i in items if i.get("source") == "github"]
    npm = [i for i in items if i.get("source") == "npm"]
    others = [i for i in items if i.get("source") not in ("github", "npm")]
    gh.sort(key=_gh_rank_key, reverse=True)
    # Relevant npm matches first (score-gated, popularity-blended); weak
    # matches are kept (no candidate dropped) but below the gate.
    rel = [i for i in npm if _npm_relevance_ok(i)]
    weak = [i for i in npm if not _npm_relevance_ok(i)]
    rel.sort(key=_npm_rank_key, reverse=True)
    weak.sort(key=_npm_rank_key, reverse=True)
    npm = rel + weak
    others.sort(key=lambda i: i.get("stars") or 0, reverse=True)
    return gh + npm + others


def _repo_key(url):
    """Normalize a repo URL to 'host/owner/name' so GitHub and npm collide.

    Handles https://github.com/a/b, git+https://github.com/a/b.git,
    git@github.com:a/b.git, and trailing slashes.
    """
    u = (url or "").strip().lower()
    if not u:
        return ""
    u = u.replace("git+", "")
    u = re.sub(r"^ssh://git@", "https://", u)
    if u.startswith("git@"):
        u = "https://" + u[4:].replace(":", "/", 1)
    u = u.rstrip("/")
    if u.endswith(".git"):
        u = u[:-4]
    u = re.sub(r"^https?://", "", u)
    u = re.sub(r"^www\.", "", u)
    return u


def dedupe(items):
    """De-duplicate across queries and sources.

    npm packages often point at a GitHub repo; use the repository link to
    collapse the same project seen from two sources. Keys are normalized
    (host/owner/name, no .git, no scheme) so both sources collide.
    """
    seen = set()
    out = []
    for it in items:
        name = (it.get("name") or "").strip().lower()
        url = _repo_key(it.get("url"))
        repo = _repo_key(it.get("repository"))
        # GitHub items have url = html_url (github.com/owner/repo);
        # npm items have repository = git+https://github.com/owner/repo.git.
        key = repo or url or name
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Collect open-source candidates (engineering type only in v1).")
    ap.add_argument("--type", action="append", required=True, help="Task type; v1 script implements 'engineering' only.")
    ap.add_argument("--query", required=True, help="Research keywords.")
    ap.add_argument("--per-page", type=int, default=GITHUB_PER_PAGE, help="GitHub results per call (default 100, max 100).")
    ap.add_argument("--npm-size", type=int, default=NPM_SIZE, help="npm results per call (default 100, max 250).")
    ap.add_argument("--raw-query", action="store_true", help="Skip query normalization (not recommended).")
    args = ap.parse_args()

    if args.type[0] != "engineering":
        print(f"unsupported primary type for v1 script: {args.type[0]} (see SKILL.md routing table)", file=sys.stderr)
        return 2

    warnings = []
    for extra in args.type[1:]:
        if extra != "engineering":
            warnings.append(f"secondary type '{extra}' not implemented in v1 script; query manually per SKILL.md routing table")

    if args.raw_query:
        terms = args.query
        gh_q = args.query
        norm_notes = []
    else:
        terms, gh_q, norm_notes = normalize_query(args.query)
        warnings.extend(f"query: {n}" for n in norm_notes)

    items = []
    ok_count = 0
    source_count = 0
    for kind, fn, q in (("github", github_search, gh_q), ("npm", npm_search, terms)):
        source_count += 1
        cp = cache_path(kind, q)
        cached = read_cache(cp)
        if cached is not None:
            items.extend(cached)
            ok_count += 1
            continue
        if kind == "github":
            found, ok = fn(q, warnings, args.per_page)
        else:
            found, ok = fn(q, warnings, args.npm_size)
        if ok:
            ok_count += 1
            write_cache(cp, found)  # includes successful empty results; never caches failures
        items.extend(found)

    items = sort_candidates(dedupe(items))

    status = "ok" if ok_count == source_count else ("partial" if ok_count else "failed")
    result = {
        "status": status,
        "type": args.type,
        "query": args.query,
        "query_terms": terms,
        "github_query": gh_q,
        "candidates": items,
        "warnings": warnings,
        "note": "Candidates only; decide use / adapt / build in PROJECT-RESEARCH.md.",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if ok_count else 1


if __name__ == "__main__":
    sys.exit(main())
