#!/usr/bin/env python3
"""Post-build checks for dist/. Exits non-zero on any failure.

Usage: python3 build.py && python3 verify.py
"""

import json
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
SITE = "https://lockinindex.com"

# Built from code points so this file stays free of the characters it hunts for.
FORBIDDEN = {
    "em dash": chr(0x2014),
    "en dash": chr(0x2013),
    "mdash entity": "&" + "mdash;",
    "ndash entity": "&" + "ndash;",
    "decimal em dash entity": "&#" + "8212;",
    "decimal en dash entity": "&#" + "8211;",
    "hex em dash entity": "&#x" + "2014;",
    "hex en dash entity": "&#x" + "2013;",
}
# Hex entities are case-insensitive in HTML, so match those case-insensitively too.
FORBIDDEN_CI = {"hex em dash entity", "hex en dash entity"}
BANNED_PHRASES = ["this page covers", "this guide", "who this is for", "linkedin", "lorem ipsum",
                  "deloitte", "d-ice", "saudi", "jake r", "jrin media", "pmp", "usaf veteran", "thejakebuzz"]
# Privacy terms that must never appear in the generator or data sources either.
PRIVACY_PHRASES = ["deloitte", "d-ice", "saudi", "linkedin"]
# Branding terms that must never appear in sources or dist.
BRAND_PHRASES = ["jake r", "jrin media", "pmp", "usaf veteran", "thejakebuzz"]
TEXT_EXT = {".html", ".css", ".js", ".json", ".xml", ".txt", ".svg", ""}
# Optional fulfillment sources: scanned for dashes and privacy terms when present.
OPTIONAL_SOURCES = ["fulfill_audit.py", "FULFILLMENT_PLAYBOOK.md"]
# Promise words allowed only inside the Scope & Terms notice, which negates them.
PROMISE_WORDS = re.compile(r"guarantee|warranty|legal advice", re.I)
SCOPE_BLOCK = re.compile(r'<aside class="scope-terms".*?</aside>', re.S)
SCOPE_HEAD = ("Scope &amp; Terms", "Scope & Terms")
LIABILITY_CAP = "Total liability for any claim is strictly capped at the fee paid for the report or blueprint"
NOINDEX = '<meta name="robots" content="noindex">'
STRIPE_PAGES = {
    "pros/get-listed/index.html": ["founding_pro_monthly", "featured_partner_monthly"],
    "audit/index.html": ["carve_out_report_once", "exit_blueprint_once"],
}


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.ids, self.ld_blocks, self.h1 = [], set(), [], 0
        self.title = self.canonical = None
        self._in_ld = self._in_title = False
        self._buf = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        for key in ("href", "src"):
            if a.get(key):
                self.links.append((tag, a[key]))
        if tag == "h1":
            self.h1 += 1
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href")
        if tag == "title":
            self._in_title, self._buf = True, []
        if tag == "script" and a.get("type") == "application/ld+json":
            self._in_ld, self._buf = True, []

    def handle_endtag(self, tag):
        if tag == "script" and self._in_ld:
            self.ld_blocks.append("".join(self._buf))
            self._in_ld = False
        if tag == "title" and self._in_title:
            self.title = "".join(self._buf).strip()
            self._in_title = False

    def handle_data(self, data):
        if self._in_ld or self._in_title:
            self._buf.append(data)


def url_path(index_file):
    rel = index_file.parent.relative_to(DIST).as_posix()
    return "/" if rel == "." else f"/{rel}/"


def resolve(page_file, href):
    """Return (target_file, fragment) for an internal href, or None if external."""
    parts = urlsplit(href)
    if parts.scheme in ("http", "https"):
        if parts.netloc not in ("lockinindex.com", "www.lockinindex.com"):
            return None
    elif parts.scheme or href.startswith("//"):
        return None  # mailto:, tel:, protocol-relative externals
    path = unquote(parts.path)
    if not path:
        target = page_file
    elif path.startswith("/"):
        target = DIST / path.lstrip("/")
    else:
        target = (page_file.parent / path).resolve()
    if path.endswith("/") or (path and target.is_dir()):
        target = target / "index.html"
    return target, parts.fragment


def main():
    if not DIST.is_dir():
        print("dist/ not found. Run python3 build.py first.")
        return 1
    failures = []
    files = sorted(p for p in DIST.rglob("*") if p.is_file())
    html_files = [p for p in files if p.suffix == ".html"]
    parsed = {}

    # 1. Forbidden characters and phrases, in dist/ and in the generator sources.
    sources = [ROOT / "build.py", ROOT / "verify.py"] + sorted((ROOT / "data").glob("*.json"))
    sources += [ROOT / name for name in OPTIONAL_SOURCES if (ROOT / name).is_file()]
    for f in files + sources:
        if f.is_relative_to(DIST) and f.suffix not in TEXT_EXT:
            continue
        text = f.read_text(encoding="utf-8")
        for name, needle in FORBIDDEN.items():
            n = text.lower().count(needle.lower()) if name in FORBIDDEN_CI else text.count(needle)
            if n:
                failures.append(f"{f.relative_to(ROOT)}: {n} x {name}")
        low = text.lower()
        if f.name != "verify.py" and not f.is_relative_to(DIST):
            for phrase in PRIVACY_PHRASES + BRAND_PHRASES:
                if phrase in low:
                    failures.append(f"{f.relative_to(ROOT)}: privacy term '{phrase}'")
        if f.is_relative_to(DIST):
            for phrase in BANNED_PHRASES:
                if phrase in low:
                    failures.append(f"{f.relative_to(ROOT)}: banned phrase '{phrase}'")
            outside = SCOPE_BLOCK.sub("", text)
            for word in sorted({m.group(0).lower() for m in PROMISE_WORDS.finditer(outside)}):
                failures.append(f"{f.relative_to(ROOT)}: '{word}' outside the Scope & Terms notice")

    # 2. Parse every page; JSON-LD must exist and be valid.
    ld_count = 0
    for f in html_files:
        p = PageParser()
        p.feed(f.read_text(encoding="utf-8"))
        parsed[f] = p
        rel = f.relative_to(ROOT)
        if not p.ld_blocks:
            failures.append(f"{rel}: no JSON-LD block")
        for i, block in enumerate(p.ld_blocks):
            try:
                obj = json.loads(block)
            except json.JSONDecodeError as e:
                failures.append(f"{rel}: JSON-LD block {i} invalid: {e}")
                continue
            items = obj if isinstance(obj, list) else [obj]
            for it in items:
                if it.get("@context") != "https://schema.org" or "@type" not in it:
                    failures.append(f"{rel}: JSON-LD block {i} missing @context/@type")
            ld_count += 1
        if not p.title:
            failures.append(f"{rel}: missing <title>")
        if p.h1 != 1:
            failures.append(f"{rel}: expected exactly one <h1>, found {p.h1}")
        if f.name == "index.html":
            expected = SITE + url_path(f)
            if p.canonical != expected:
                failures.append(f"{rel}: canonical {p.canonical} != {expected}")

    # 3. Internal links and fragment targets.
    link_count = 0
    for f, p in parsed.items():
        for tag, href in p.links:
            r = resolve(f, href)
            if r is None:
                continue
            link_count += 1
            target, frag = r
            if not target.is_file():
                failures.append(f"{f.relative_to(ROOT)}: broken internal link {href}")
                continue
            if frag and target.suffix == ".html":
                tp = parsed.get(target)
                if tp is not None and frag not in tp.ids:
                    failures.append(f"{f.relative_to(ROOT)}: missing anchor #{frag} in {href}")

    # 4. Sitemap covers every indexable page (noindex pages stay out).
    noindexed = {url_path(f) for f in html_files if f.name == "index.html" and NOINDEX in f.read_text(encoding="utf-8")}
    pages = {url_path(f) for f in html_files if f.name == "index.html"} - noindexed
    try:
        tree = ET.parse(DIST / "sitemap.xml")
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = {e.text[len(SITE):] for e in tree.getroot().findall("s:url/s:loc", ns)}
        if locs != pages:
            failures.append(f"sitemap mismatch: missing {sorted(pages - locs)}, extra {sorted(locs - pages)}")
        for must in ("/audit/confirmed/", "/pros/confirmed/"):
            if must not in noindexed:
                failures.append(f"{must} must carry a noindex robots meta")
            if must in locs:
                failures.append(f"{must} must not be in sitemap.xml")
    except (ET.ParseError, FileNotFoundError) as e:
        failures.append(f"sitemap.xml: {e}")

    # 5. Required files and pages.
    builders = json.loads((ROOT / "data" / "builders.json").read_text(encoding="utf-8"))
    required = ["index.html", "escape/index.html", "escape/rocket-new/index.html", "escape/anything/index.html",
                "escape/mocha/index.html", "pros/index.html", "pros/get-listed/index.html",
                "pros/confirmed/index.html", "audit/index.html", "audit/confirmed/index.html", "methodology/index.html", "about/index.html",
                "sitemap.xml", "robots.txt", "llms.txt", "llms-full.txt", "_headers"]
    required += [f"builders/{b['slug']}/index.html" for b in builders]
    for r in required:
        if not (DIST / r).is_file():
            failures.append(f"missing required file dist/{r}")

    # 6. Stripe links come straight from data/affiliates.json, each on its sales page.
    aff = json.loads((ROOT / "data" / "affiliates.json").read_text(encoding="utf-8"))
    for rel, keys in STRIPE_PAGES.items():
        fp = DIST / rel
        text = fp.read_text(encoding="utf-8") if fp.is_file() else ""
        for key in keys:
            plan = aff["stripe"].get(key)
            if plan is None:
                failures.append(f"data/affiliates.json is missing stripe.{key}")
            elif plan["url"] not in text:
                failures.append(f"dist/{rel} is missing Stripe link for {key}")

    # 6b. Exit audit pages carry the Scope & Terms notice and the liability cap.
    for rel in ("audit/index.html", "audit/confirmed/index.html"):
        fp = DIST / rel
        text = fp.read_text(encoding="utf-8") if fp.is_file() else ""
        block = " ".join(SCOPE_BLOCK.findall(text))
        if not any(h in block for h in SCOPE_HEAD):
            failures.append(f"dist/{rel}: missing Scope & Terms notice")
        if LIABILITY_CAP not in block:
            failures.append(f"dist/{rel}: missing liability cap sentence in Scope & Terms")

    # 7. llms.txt mentions every builder.
    llms = (DIST / "llms.txt").read_text(encoding="utf-8")
    for b in builders:
        if f"/builders/{b['slug']}/" not in llms:
            failures.append(f"llms.txt missing {b['slug']}")

    print(f"HTML pages:          {len(html_files)}")
    print(f"Sitemap URLs:        {len(pages)}")
    print(f"Builder report cards:{len(builders):>4}")
    print(f"JSON-LD blocks:      {ld_count} (all valid)" if not any("JSON-LD" in x for x in failures) else f"JSON-LD blocks:      {ld_count}")
    print(f"Internal links:      {link_count} checked")
    print(f"Files scanned:       {len(files)} in dist/ + {len(sources)} sources")
    if failures:
        print(f"\nFAILED with {len(failures)} problem(s):")
        for x in failures:
            print("  - " + x)
        return 1
    print("\nPASS: zero em/en dashes, valid JSON-LD on every page, zero broken internal links, "
          "promise words only inside Scope & Terms.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
