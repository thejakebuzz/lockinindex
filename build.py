#!/usr/bin/env python3
"""LockInIndex static site generator.

Zero dependencies. Reads data/builders.json and data/affiliates.json and writes
the complete production site to dist/.

Usage: python3 build.py
"""

import hashlib
import html
import json
import re
import shutil
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DIST = ROOT / "dist"

SITE = "https://lockinindex.com"
SITE_NAME = "LockInIndex"
EMAIL = "inquiries@lockinindex.com"
PUBLISHER = "LockInIndex"
DESK = "LockInIndex Research Desk"

BUILDERS = json.loads((DATA / "builders.json").read_text(encoding="utf-8"))
AFFILIATES = json.loads((DATA / "affiliates.json").read_text(encoding="utf-8"))
DESTS = AFFILIATES["destinations"]
STRIPE = AFFILIATES["stripe"]

BY_SLUG = {b["slug"]: b for b in BUILDERS}
VERIFIED = max(b["verified_date"] for b in BUILDERS)
BUILD_DATE = date.fromisoformat(VERIFIED)

RUBRIC = [
    ("code_export", "Code Export", 25,
     "Can you take the real source code (not a screenshot of it) out of the platform, on every plan, in a format a normal developer can run?"),
    ("database_export", "Database Export", 20,
     "Can you export every table, row, and uploaded file in a standard format (SQL dump, CSV, JSON) without support tickets?"),
    ("auth_portability", "Auth Portability", 15,
     "Do user accounts, password hashes, and OAuth settings survive the move, or must every user reset and every provider be rewired?"),
    ("domain_dns", "Domain & DNS", 10,
     "Do you control the domain and DNS records so you can point traffic somewhere else in minutes?"),
    ("self_hosting", "True Self-Hosting", 20,
     "Does the exported app actually run on standard hosting (Cloudflare, Vercel, a VPS) without the original platform's runtime?"),
    ("cancellation_window", "Cancellation Window", 10,
     "What happens to your data when you cancel or the platform closes, and how much notice do you get?"),
]

# Letter grade cutoffs (inclusive lower bounds on the 100-point Ownership Score).
CUTOFFS = [("A+", 93), ("A", 85), ("B+", 77), ("B", 66), ("C", 56), ("D", 45), ("F", 0)]

CATEGORIES = ["Shutdown Watch", "AI Builder", "Website Builder", "No-Code Builder",
              "Commerce Builder", "Open Benchmark"]

# Shutdown timelines. Every event below is taken from the verdict, summary,
# and rubric detail text of the matching record in data/builders.json.
GUIDES = {
    "rocket-new": {
        "ticker": "Rocket.new closes",
        "event": "Closes permanently",
        "deadline": "2026-12-31",
        "h1": "Rocket.new shuts down Dec 31, 2026. Get your app out now.",
        "timeline": [
            ("2026-11-28", "Shutdown notice emailed to users (33 days of notice)."),
            ("2026-12-05", "Credit features ended. GitHub sync, project downloads, and APK downloads stay open."),
            ("2026-12-31", "Full shutdown. Accounts, projects, data, and hosted custom-domain sites go offline permanently."),
        ],
    },
    "anything": {
        "ticker": "Anything hosting ends",
        "event": "Hosting ends",
        "deadline": "2027-01-04",
        "h1": "Anything hosting ends Jan 4, 2027. Unexported projects are deleted Mar 4.",
        "timeline": [
            ("2026-12-11", "Editor turned off. Sign-ups are closed."),
            ("2027-01-04", "Hosting shuts off. Custom domains pointing at Anything go offline unless repointed."),
            ("2027-03-04", "Unexported projects are permanently deleted. The migration ZIP stays available until this date."),
        ],
    },
    "mocha": {
        "ticker": "Mocha shut down",
        "event": "Shut down",
        "deadline": "2026-08-01",
        "h1": "Mocha shut down Aug 1, 2026. If you moved to Anything, the clock is running again.",
        "timeline": [
            ("2026-05-15", "Shutdown announced (78 days of notice)."),
            ("2026-08-01", "Mocha shut down. Hosted auth, databases, and backends terminated."),
            ("2027-01-04", "Anything hosting ends, including Mocha apps moved there with the $20-credit transfer."),
            ("2027-03-04", "Anything permanently deletes unexported projects."),
        ],
    },
}
GUIDE_ORDER = ["rocket-new", "anything", "mocha"]

PAGES = []  # (url_path, in_sitemap)


# ----------------------------------------------------------------- helpers

def esc(s):
    return html.escape(str(s), quote=True)


def fmt_date(iso, short=False):
    d = date.fromisoformat(iso)
    return d.strftime("%b ") + str(d.day) + ("" if short else d.strftime(", %Y"))


def days_until(iso):
    return (date.fromisoformat(iso) - BUILD_DATE).days


def days_label(iso):
    n = days_until(iso)
    if n > 1:
        return f"{n} days"
    if n == 1:
        return "1 day"
    if n == 0:
        return "today"
    return "closed"


def short_name(b):
    name = b["name"]
    return name.split(" (")[0].strip()


def grade_for(score):
    for g, lo in CUTOFFS:
        if score >= lo:
            return g
    return "F"


def tone(grade):
    """Emerald for A+/A (open), amber for B+/B/C (caution), crimson for D/F (trapped)."""
    g = grade.upper()
    if g.startswith("A"):
        return "ok"
    if g.startswith("B") or g == "C":
        return "warn"
    return "bad"


def gclass(grade):
    return "t-" + tone(grade)


def ratio_tone(score, mx):
    r = score / mx if mx else 0
    if r >= 0.85:
        return "ok"
    if r >= 0.5:
        return "warn"
    return "bad"


def diff_tone(d):
    if d in ("Trivial", "Easy"):
        return "ok"
    if d == "Moderate":
        return "warn"
    return "bad"


def is_shutdown(b):
    return b["category"] == "Shutdown Watch"


def is_closed(b):
    return bool(b["shutdown_date"]) and days_until(b["shutdown_date"]) < 0


def status_badge(b, always=False):
    if is_shutdown(b):
        label = "Shut Down" if is_closed(b) else "Shutdown Watch"
        return f'<span class="badge badge-bad"><i class="pulse" aria-hidden="true"></i>{esc(label)}</span>'
    if always:
        return f'<span class="badge badge-ok"><i class="dot" aria-hidden="true"></i>{esc(b["status"].title())}</span>'
    return ""


def grade_badge(grade, extra=""):
    cls = f"grade {gclass(grade)}" + (f" {extra}" if extra else "")
    return f'<span class="{cls}">{esc(grade)}</span>'


def jsonld(obj):
    return ('<script type="application/ld+json">'
            + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
            + "</script>")


def data_script(id_, obj):
    return (f'<script type="application/json" id="{id_}">'
            + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
            + "</script>")


def ext(url, text, cls=""):
    c = f' class="{cls}"' if cls else ""
    return f'<a{c} href="{esc(url)}" target="_blank" rel="noopener">{esc(text)}</a>'


def meter(score, mx, t=None):
    pct = round(100 * score / mx) if mx else 0
    t = t or ratio_tone(score, mx)
    return (f'<span class="meter" role="img" aria-label="{score} of {mx}">'
            f'<i class="m-{t}" style="width:{pct}%"></i></span>')


def countdown(iso):
    return f'<span class="cd" data-deadline="{iso}">{esc(days_label(iso))}</span>'


def publisher_ld():
    return {"@type": "Organization", "name": PUBLISHER, "url": SITE + "/",
            "email": EMAIL}


def author_ld():
    return {"@type": "Organization", "name": DESK, "url": SITE + "/about/"}


def breadcrumb_ld(items):
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": n, "item": SITE + p}
            for i, (n, p) in enumerate(items)
        ],
    }


def webpage_ld(path, title, desc):
    return {"@context": "https://schema.org", "@type": "WebPage", "name": title,
            "description": desc, "url": SITE + path, "dateModified": VERIFIED,
            "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": SITE + "/"},
            "publisher": publisher_ld()}


def crumbs(items):
    parts = []
    for i, (n, p) in enumerate(items):
        if i == len(items) - 1:
            parts.append(f'<span aria-current="page">{esc(n)}</span>')
        else:
            parts.append(f'<a href="{p}">{esc(n)}</a>')
    return '<nav class="crumbs" aria-label="Breadcrumb">' + '<span class="sep" aria-hidden="true">/</span>'.join(parts) + "</nav>"


# ----------------------------------------------------------------- groups, monograms, svg

GROUPS = [("all", "All"), ("shutdown", "Shutdown Watch"), ("ai", "AI Builders"), ("nocode", "No-Code"),
          ("web", "Website & Commerce"), ("open", "Open Benchmarks")]
GROUP_OF = {"Shutdown Watch": "shutdown", "AI Builder": "ai", "No-Code Builder": "nocode",
            "Website Builder": "web", "Commerce Builder": "web", "Open Benchmark": "open"}
GROUP_RANK = {"shutdown": 0, "ai": 1, "nocode": 2, "web": 3, "open": 4}

RUBRIC_SHORT = {"code_export": "Code", "database_export": "DB", "auth_portability": "Auth",
                "domain_dns": "DNS", "self_hosting": "Self-Host", "cancellation_window": "Cancel"}

MONOGRAMS = {
    "cloudflare-pages-github": "CF", "wordpress-org": "WP", "cursor": "Cu", "windsurf": "Ws",
    "v0-vercel": "v0", "bolt-new": "Bo", "lovable": "Lv", "tempo": "Te", "orchids": "Or",
    "flutterflow": "FF", "replit": "Rp", "emergent": "Em", "base44": "B4", "webflow": "Wf",
    "shopify": "Sh", "carrd": "Ca", "softr": "So", "framer": "Fr", "squarespace": "Sq",
    "glide": "Gl", "wix": "Wx", "bubble": "Bu", "anything": "An", "rocket-new": "Rk", "mocha": "Mo",
}
# Geometric palette for platform marks (identity only, not brand art). Each pair is base + deep shade.
MARK_PALETTE = [
    ("#2563EB", "#1E3A8A"), ("#0F766E", "#134E4A"), ("#7C3AED", "#4C1D95"), ("#B45309", "#78350F"),
    ("#0369A1", "#0C4A6E"), ("#BE185D", "#831843"), ("#15803D", "#14532D"), ("#4338CA", "#312E81"),
    ("#C2410C", "#7C2D12"), ("#334155", "#0F172A"), ("#0E7490", "#164E63"), ("#9333EA", "#581C87"),
    ("#A16207", "#713F12"),
]


def monogram(b):
    return MONOGRAMS.get(b["slug"]) or (short_name(b)[:2].title())


def mark_colors(b):
    order = sorted(BY_SLUG)
    i = order.index(b["slug"])
    return MARK_PALETTE[(i * 5) % len(MARK_PALETTE)], i


def mark_svg(b, size=32):
    (c1, c2), i = mark_colors(b)
    txt = monogram(b)
    # Two geometric variants so marks sharing a base color still read as distinct.
    if i % 2:
        deco = '<path d="M20 32h12V20z" fill="#fff" fill-opacity=".14"/>'
    else:
        deco = '<circle cx="28" cy="4" r="9" fill="#fff" fill-opacity=".12"/>'
    return (f'<svg class="mark" width="{size}" height="{size}" viewBox="0 0 32 32" aria-hidden="true" focusable="false">'
            f'<rect width="32" height="32" rx="8" fill="{c2}"/>'
            f'<rect x="1" y="1" width="30" height="30" rx="7" fill="{c1}"/>{deco}'
            f'<text x="16" y="20.5" text-anchor="middle" font-family="JetBrains Mono,ui-monospace,monospace" '
            f'font-size="12" font-weight="600" fill="#fff">{esc(txt)}</text></svg>')


def seg_bar(b, big=False):
    segs = []
    for key, label, mx, _ in RUBRIC:
        r = b["rubric"][key]
        segs.append(f'<i class="s-{ratio_tone(r["score"], r["max"])}" title="{esc(label)}: {r["score"]}/{r["max"]}"></i>')
    desc = ", ".join(f'{RUBRIC_SHORT[k]} {b["rubric"][k]["score"]}/{b["rubric"][k]["max"]}' for k, *_ in RUBRIC)
    cls = "segs segs-lg" if big else "segs"
    return f'<span class="{cls}" role="img" aria-label="Rubric: {esc(desc)}">' + "".join(segs) + "</span>"


def risk_order():
    def key(b):
        grp = GROUP_OF[b["category"]]
        if grp == "shutdown":
            closed = is_closed(b)
            # Active shutdowns first, soonest deadline first; closed platforms after.
            return (0, closed, b["shutdown_date"] if not closed else "", b["score"])
        return (GROUP_RANK[grp], False, "", b["score"], b["name"].lower())
    return sorted(BUILDERS, key=key)


def tiers():
    defs = [
        ("open", "Open", "A+ / A", "#10B981", lambda b: not is_shutdown(b) and b["grade"] in ("A+", "A")),
        ("portable", "Portable", "B+ / B", "#FBBF24", lambda b: not is_shutdown(b) and b["grade"] in ("B+", "B")),
        ("conditional", "Conditional", "C", "#F97316", lambda b: not is_shutdown(b) and b["grade"] == "C"),
        ("locked", "High Lock-In", "D / F", "#EF4444", lambda b: not is_shutdown(b) and b["grade"] in ("D", "F")),
        ("shutdown", "Shutting Down", "Watch", "#DC2626", is_shutdown),
    ]
    out = []
    for key, name, grades, color, fn in defs:
        members = sorted([b for b in BUILDERS if fn(b)], key=lambda b: -b["score"])
        out.append({"key": key, "name": name, "grades": grades, "color": color, "members": members})
    assert sum(len(t["members"]) for t in out) == len(BUILDERS)
    return out


def spectrum_svg():
    """Lock-In Spectrum: 100% stacked distribution bar plus one telemetry row per tier."""
    T = tiers()
    n = len(BUILDERS)
    W, top, rowh, lab_w, chip, gap = 420, 34, 48, 136, 28, 4
    H = top + rowh * len(T) + 4
    parts = [f'<svg class="spectrum" viewBox="0 0 {W} {H}" width="100%" role="img" '
             f'aria-labelledby="spec-t spec-d" preserveAspectRatio="xMidYMid meet">',
             '<title id="spec-t">Lock-In Spectrum: ownership distribution of all graded builders</title>',
             '<desc id="spec-d">' + esc("; ".join(f'{t["name"]} ({t["grades"]}): {len(t["members"])}' for t in T)) + '</desc>',
             '<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
             '<rect width="6" height="6" fill="#DC2626"/><rect width="2.5" height="6" fill="#7F1D1D"/></pattern></defs>']
    # stacked bar
    x, usable = 0.0, W - 2 * (len(T) - 1)
    for i, t in enumerate(T):
        w = usable * len(t["members"]) / n
        fill = "url(#hatch)" if t["key"] == "shutdown" else t["color"]
        parts.append(f'<rect x="{x:.1f}" y="4" width="{w:.1f}" height="14" rx="3" fill="{fill}">'
                     f'<title>{esc(t["name"])}: {len(t["members"])} of {n}</title></rect>')
        x += w + 2
    # rows
    for i, t in enumerate(T):
        y = top + i * rowh
        cnt = len(t["members"])
        lo = min(b["score"] for b in t["members"])
        hi = max(b["score"] for b in t["members"])
        rng = f"{lo}" if lo == hi else f"{lo}-{hi}"
        parts.append(f'<line x1="0" y1="{y}" x2="{W}" y2="{y}" stroke="#fff" stroke-opacity=".08"/>')
        parts.append(f'<rect x="0" y="{y + 13}" width="3" height="22" rx="1.5" fill="{t["color"]}"/>')
        parts.append(f'<text x="11" y="{y + 22}" class="sv-name">{esc(t["name"])}</text>')
        parts.append(f'<text x="11" y="{y + 37}" class="sv-sub">{esc(t["grades"])} &#183; {rng}</text>')
        for j, b in enumerate(t["members"]):
            cx = lab_w + j * (chip + gap)
            cy = y + 10
            # HTML <a> inside <foreignObject>: an SVG <a> exposes href as SVGAnimatedString, which the
            # Cloudflare email-decode script cannot read and logs as a console error.
            label = f'{esc(b["name"])}: {esc(b["grade"])}, {b["score"]}/100'
            parts.append(f'<foreignObject x="{cx}" y="{cy}" width="{chip}" height="{chip}">'
                         f'<a xmlns="http://www.w3.org/1999/xhtml" href="/builders/{b["slug"]}/" class="sv-chip" title="{label}" aria-label="{label}">'
                         f'<svg viewBox="{cx} {cy} {chip} {chip}" width="{chip}" height="{chip}" aria-hidden="true" focusable="false">'
                         f'<rect x="{cx}" y="{cy}" width="{chip}" height="{chip}" rx="6" fill="{t["color"]}" fill-opacity=".16" '
                         f'stroke="{t["color"]}" stroke-opacity=".55"/>'
                         f'<text x="{cx + chip / 2}" y="{cy + 18.5}" text-anchor="middle" class="sv-mono">{esc(monogram(b))}</text></svg></a></foreignObject>')
        parts.append(f'<text x="{W}" y="{y + 31}" text-anchor="end" class="sv-count">{cnt}</text>')
    parts.append("</svg>")
    return "".join(parts)


DIAGRAM_STAGES = [
    ("#DC2626", "01 / LOCKED BUILDER", "Vendor-held runtime", ["Proprietary Runtime", "Trapped Auth & DB", "Host-Tied DNS"], "x"),
    ("#2563EB", "02 / CARVE-OUT AUDIT", "Separation plan", ["IP & Contract Review", "Data/Auth Separation", "Cutover SLA Plan"], "dot"),
    ("#059669", "03 / OWNED STACK", "You hold the keys", ["GitHub Source Repo", "Postgres / Supabase", "Cloudflare Pages & Workers"], "check"),
]


def _glyph(kind, x, y, color):
    if kind == "x":
        return (f'<circle cx="{x}" cy="{y}" r="8" fill="{color}" fill-opacity=".1"/>'
                f'<path d="M{x - 3} {y - 3}l6 6M{x + 3} {y - 3}l-6 6" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>')
    if kind == "check":
        return (f'<circle cx="{x}" cy="{y}" r="8" fill="{color}" fill-opacity=".1"/>'
                f'<path d="M{x - 3.5} {y}l2.4 2.6 4.6-5" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>')
    return (f'<circle cx="{x}" cy="{y}" r="8" fill="{color}" fill-opacity=".1"/>'
            f'<circle cx="{x}" cy="{y}" r="2.6" fill="{color}"/>')


def _stage(x, y, w, h, stage, title_size=19):
    color, label, title, items, kind = stage
    out = [f'<g><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="#fff" stroke="{color}" stroke-width="1.5"/>',
           f'<rect x="{x + 18}" y="{y}" width="56" height="3" rx="1.5" fill="{color}"/>',
           f'<text x="{x + 20}" y="{y + 32}" class="dg-lab" fill="{color}">{esc(label)}</text>',
           f'<text x="{x + 20}" y="{y + 60}" class="dg-title" font-size="{title_size}">{esc(title)}</text>',
           f'<line x1="{x + 20}" y1="{y + 78}" x2="{x + w - 20}" y2="{y + 78}" stroke="#0F172A" stroke-opacity=".08"/>']
    for i, it in enumerate(items):
        iy = y + 104 + i * 30
        out.append(_glyph(kind, x + 30, iy - 5, color))
        out.append(f'<text x="{x + 48}" y="{iy}" class="dg-item">{esc(it)}</text>')
    out.append("</g>")
    return "".join(out)


def _arrow(x1, y1, x2, y2, label):
    if y1 == y2:
        head = f'M{x2 - 8} {y2 - 6}L{x2} {y2}L{x2 - 8} {y2 + 6}'
        lx, ly, anchor = (x1 + x2) / 2, y1 - 12, "middle"
    else:
        head = f'M{x2 - 6} {y2 - 8}L{x2} {y2}L{x2 + 6} {y2 - 8}'
        lx, ly, anchor = x1 + 14, (y1 + y2) / 2 + 4, "start"
    return (f'<g><path d="M{x1} {y1}L{x2} {y2}" stroke="#94A3B8" stroke-width="1.5" stroke-dasharray="4 4"/>'
            f'<path d="{head}" fill="none" stroke="#475569" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<text x="{lx}" y="{ly}" text-anchor="{anchor}" class="dg-arrow">{esc(label)}</text></g>')


def exit_diagram():
    """Reusable 3-stage IT carve-out diagram. Wide variant (920x260) plus a stacked variant for phones."""
    wide = ['<svg class="diagram diagram-wide" viewBox="0 0 920 260" width="100%" role="img" '
            'aria-label="Exit architecture: 01 locked builder, 02 carve-out audit, 03 owned stack">']
    xs = [2, 330, 658]
    for x, st in zip(xs, DIAGRAM_STAGES):
        wide.append(_stage(x, 16, 260, 228, st))
    wide.append(_arrow(268, 130, 324, 130, "audit"))
    wide.append(_arrow(596, 130, 652, 130, "cutover"))
    wide.append("</svg>")
    tall = ['<svg class="diagram diagram-tall" viewBox="0 0 360 676" width="100%" role="img" '
            'aria-label="Exit architecture: 01 locked builder, 02 carve-out audit, 03 owned stack">']
    for i, st in enumerate(DIAGRAM_STAGES):
        tall.append(_stage(2, 2 + i * 236, 356, 196, st, title_size=20))
    tall.append(_arrow(180, 202, 180, 234, "audit"))
    tall.append(_arrow(180, 438, 180, 470, "cutover"))
    tall.append("</svg>")
    return '<figure class="diagram-wrap">' + "".join(wide) + "".join(tall) + "</figure>"


def builder_payload(b):
    dest = DESTS[b["recommended_exit"]]
    return {
        "slug": b["slug"], "name": b["name"], "short": short_name(b),
        "category": b["category"], "status": b["status"], "grade": b["grade"],
        "score": b["score"], "difficulty": b["export_difficulty"],
        "shutdown": b["shutdown_date"], "verdict": b["verdict"],
        "trapped": b["what_stays_trapped"], "steps": b["escape_steps"][:3],
        "guide": f"/escape/{b['slug']}/" if b["slug"] in GUIDES else None,
        "mark": mark_svg(b, 40), "segs": seg_bar(b, big=True),
        "exit": {"name": dest["name"], "url": dest["url"], "grade": dest["grade"],
                 "tagline": dest["tagline"]},
    }


# ----------------------------------------------------------------- assets

CSS = r"""
:root{
  --ob:#090D16;--ob2:#0F172A;--canvas:#F8FAFC;--card:#FFFFFF;
  --ink:#0F172A;--ink2:#334155;--mute:#64748B;--faint:#94A3B8;
  --line:rgba(15,23,42,.08);--line2:rgba(15,23,42,.14);--line-d:rgba(255,255,255,.10);
  --ok:#059669;--ok-t:#ECFDF5;--ok-l:#10B981;
  --warn:#D97706;--warn-t:#FFFBEB;--warn-l:#FBBF24;
  --bad:#DC2626;--bad-t:#FEF2F2;--bad-l:#F87171;
  --blue:#2563EB;--blue-h:#1D4ED8;--blue-t:#EFF6FF;
  --sh1:0 1px 2px rgba(15,23,42,.04),0 1px 3px rgba(15,23,42,.05);
  --sh2:0 1px 2px rgba(15,23,42,.04),0 4px 10px -2px rgba(15,23,42,.06),0 14px 32px -10px rgba(15,23,42,.10);
  --sh3:0 2px 4px rgba(15,23,42,.04),0 10px 24px -6px rgba(15,23,42,.10),0 30px 60px -18px rgba(15,23,42,.18);
  --r:12px;--r-sm:8px;
  --sans:"Inter",system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  --disp:"Plus Jakarta Sans","Inter",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  --mono:"JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
}
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;scroll-padding-top:76px}
body{margin:0;background:var(--canvas);color:var(--ink);font:400 16px/1.55 var(--sans);-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;text-rendering:optimizeLegibility}
a{color:var(--blue);text-decoration:none}
a:hover{color:var(--blue-h);text-decoration:underline;text-underline-offset:3px}
:focus-visible{outline:2px solid var(--blue);outline-offset:2px;border-radius:4px}
h1,h2,h3,h4{font-family:var(--disp);font-weight:700;line-height:1.15;letter-spacing:-.02em;margin:0;color:inherit}
h1{font-size:clamp(30px,4.4vw,50px);font-weight:800;letter-spacing:-.03em;line-height:1.06}
h2{font-size:clamp(21px,2.3vw,27px)}
h3{font-size:17px;letter-spacing:-.01em}
p{margin:0 0 12px}
ul,ol{margin:0;padding:0}
figure{margin:0}
svg{display:block}
.wrap{max-width:1200px;margin:0 auto;padding:0 24px}
.narrow{max-width:820px}
.mono,.num,.cd,time{font-family:var(--mono);font-variant-numeric:tabular-nums}
.tnum{font-variant-numeric:tabular-nums}
.muted{color:var(--mute)}
.small{font-size:13.5px}
.skip{position:absolute;left:-9999px}
.skip:focus{left:12px;top:8px;background:#fff;color:var(--ink);padding:8px 12px;z-index:100;border-radius:8px}
.eyebrow{display:inline-block;font:600 11.5px/1.3 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--mute);margin:0 0 8px}
.vh{position:absolute!important;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}

/* ---------- shutdown ticker */
.ticker{background:var(--ob2);color:#CBD5E1;font:500 12.5px/1.35 var(--mono);border-bottom:1px solid var(--line-d);font-variant-numeric:tabular-nums}
.ticker .wrap{display:flex;flex-wrap:wrap;align-items:center;gap:6px 18px;padding-top:7px;padding-bottom:7px}
.ticker .flag{display:inline-flex;align-items:center;gap:8px;color:#FCA5A5;font-weight:600;letter-spacing:.08em;font-size:11px;text-transform:uppercase}
.ticker a{color:#E2E8F0;white-space:nowrap}
.ticker a:hover{color:#fff;text-decoration:underline}
.ticker a b{color:#FCA5A5;font-weight:600}
.ticker a.closed b{color:#94A3B8}
.ticker .all{margin-left:auto;color:#93C5FD}
.pulse{position:relative;display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--bad);flex:none}
.pulse::after{content:"";position:absolute;inset:-4px;border-radius:50%;border:2px solid var(--bad);opacity:0;animation:pulse 1.8s ease-out infinite}
@keyframes pulse{0%{transform:scale(.6);opacity:.8}100%{transform:scale(1.5);opacity:0}}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;background:currentColor;flex:none}

/* ---------- header */
.hdr{position:sticky;top:0;z-index:50;background:rgba(9,13,22,.92);-webkit-backdrop-filter:saturate(160%) blur(12px);backdrop-filter:saturate(160%) blur(12px);border-bottom:1px solid var(--line-d);color:#E2E8F0}
.hdr-in{display:flex;align-items:center;gap:20px;height:60px}
.brand{display:inline-flex;align-items:center;gap:10px;color:#fff;font:700 18px/1 var(--disp);letter-spacing:-.02em;flex:none;white-space:nowrap}
.brand:hover{color:#fff;text-decoration:none}
.brand .wm b{font-weight:800;color:#93C5FD}
.nav{display:flex;align-items:center;gap:6px;margin-left:auto}
.nav ul{display:flex;align-items:center;gap:2px;list-style:none}
.nav ul a{display:block;color:#CBD5E1;font:500 14px/1 var(--sans);padding:9px 11px;border-radius:8px}
.nav ul a:hover{color:#fff;background:rgba(255,255,255,.06);text-decoration:none}
.nav ul a[aria-current="page"]{color:#fff;background:rgba(255,255,255,.08)}
.nav-cta{margin-left:8px}
.nav-toggle{display:none;margin-left:auto;width:42px;height:42px;border-radius:10px;border:1px solid var(--line-d);background:rgba(255,255,255,.04);color:#fff;cursor:pointer;align-items:center;justify-content:center;padding:0}
.nav-toggle svg{width:20px;height:20px}
.nav-toggle .i-x{display:none}
.hdr.open .nav-toggle .i-x{display:block}
.hdr.open .nav-toggle .i-m{display:none}

/* ---------- buttons */
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;font:600 14.5px/1.2 var(--sans);padding:11px 16px;border-radius:10px;border:1px solid transparent;cursor:pointer;text-decoration:none;white-space:nowrap;transition:background .15s,box-shadow .15s,border-color .15s,color .15s}
.btn:hover{text-decoration:none}
.btn-primary{background:var(--blue);color:#fff;box-shadow:0 1px 2px rgba(15,23,42,.2),inset 0 1px 0 rgba(255,255,255,.14)}
.btn-primary:hover{background:var(--blue-h);color:#fff}
.btn-glass{background:rgba(255,255,255,.04);color:#E2E8F0;border-color:rgba(255,255,255,.16)}
.btn-glass:hover{background:rgba(255,255,255,.09);color:#fff;border-color:rgba(255,255,255,.26)}
.btn-line{background:#fff;color:var(--ink);border-color:var(--line2);box-shadow:var(--sh1)}
.btn-line:hover{border-color:rgba(15,23,42,.28);color:var(--ink)}
.btn-dark{background:var(--ob2);color:#fff}
.btn-dark:hover{background:#1E293B;color:#fff}
.btn-sm{font-size:13px;padding:8px 12px;border-radius:8px}
.btn-block{display:flex;width:100%}
.btn .arr{font-family:var(--mono)}
.btn-row{display:flex;flex-wrap:wrap;gap:10px}

/* ---------- dark bands */
.band{position:relative;overflow:hidden;background:radial-gradient(55% 70% at 88% 0%,rgba(37,99,235,.24),transparent 62%),radial-gradient(42% 60% at 0% 100%,rgba(5,150,105,.14),transparent 62%),var(--ob);color:#E2E8F0}
.band::before{content:"";position:absolute;inset:0;background-image:linear-gradient(rgba(255,255,255,.045) 1px,transparent 1px),linear-gradient(90deg,rgba(255,255,255,.045) 1px,transparent 1px);background-size:44px 44px;-webkit-mask-image:radial-gradient(ellipse 80% 90% at 60% 0%,#000 25%,transparent 78%);mask-image:radial-gradient(ellipse 80% 90% at 60% 0%,#000 25%,transparent 78%);pointer-events:none}
.band>.wrap{position:relative;z-index:1}
.band h1{color:#fff}
.band .eyebrow{color:#94A3B8}
.band a:not(.btn){color:#93C5FD}
.crumbs{font:500 12.5px/1.4 var(--mono);color:#94A3B8;margin-bottom:14px;display:flex;flex-wrap:wrap;gap:4px 0}
.crumbs a{color:#94A3B8!important}
.crumbs a:hover{color:#fff!important}
.crumbs .sep{margin:0 8px;color:#475569}
.crumbs [aria-current]{color:#E2E8F0}

/* ---------- home hero */
.hero{padding-top:52px;padding-bottom:56px}
.hero-grid{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,.95fr);gap:48px;align-items:start}
.pillbadge{display:inline-flex;flex-wrap:wrap;align-items:center;gap:6px 10px;font:500 11.5px/1.4 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:#BFDBFE;background:rgba(37,99,235,.12);border:1px solid rgba(96,165,250,.28);border-radius:999px;padding:6px 12px;margin-bottom:20px}
.pillbadge .bar{width:1px;height:12px;background:rgba(147,197,253,.4)}
.hero h1{max-width:17ch}
.hero .lead{font-size:18px;line-height:1.6;color:#CBD5E1;max-width:56ch;margin:18px 0 26px}
.hero .lead b{color:#fff;font-weight:600}
.stats3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));margin-top:30px;border:1px solid var(--line-d);border-radius:var(--r);background:rgba(255,255,255,.025)}
.stats3 div{padding:14px 16px}
.stats3 div+div{border-left:1px solid var(--line-d)}
.stats3 b{display:block;font:600 26px/1.1 var(--mono);color:#fff;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.stats3 b.red{color:#FCA5A5}
.stats3 span{display:block;font-size:12.5px;line-height:1.35;color:#94A3B8;margin-top:4px}
.glass{background:linear-gradient(180deg,rgba(255,255,255,.055),rgba(255,255,255,.02));border:1px solid var(--line-d);border-radius:16px;box-shadow:0 1px 0 rgba(255,255,255,.06) inset,0 30px 60px -30px rgba(0,0,0,.6)}
.chart-card{padding:18px 18px 14px}
.chart-head{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-bottom:12px}
.chart-head h2{font-size:15px;color:#fff;letter-spacing:-.01em}
.chart-head span{font:500 11.5px/1.3 var(--mono);color:#94A3B8}
.spectrum{width:100%;height:auto;overflow:visible}
.spectrum .sv-name{font:600 15px var(--disp);fill:#F1F5F9}
.spectrum .sv-sub{font:500 11.5px var(--mono);fill:#94A3B8}
.spectrum .sv-mono{font:600 11px var(--mono);fill:#F8FAFC}
.spectrum .sv-count{font:600 20px var(--mono);fill:#fff;font-variant-numeric:tabular-nums}
.spectrum .sv-chip{display:block;width:100%;height:100%;line-height:0}
.spectrum .sv-chip svg{display:block}
.spectrum .sv-chip rect{transition:fill-opacity .15s}
.spectrum .sv-chip:hover rect,.spectrum .sv-chip:focus rect{fill-opacity:.4}
.watch{margin-top:14px;display:grid;gap:8px}
.watch a{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:12px;align-items:center;padding:11px 14px;color:#E2E8F0;border-radius:12px}
.watch a:hover{text-decoration:none;border-color:rgba(248,113,113,.4)}
.watch .t b{display:block;color:#fff;font:600 14.5px/1.25 var(--disp)}
.watch .t span{display:block;font:500 12px/1.35 var(--mono);color:#94A3B8;margin-top:2px}
.cdpill{display:inline-flex;align-items:center;gap:7px;font:600 12px/1 var(--mono);font-variant-numeric:tabular-nums;color:#FECACA;background:rgba(220,38,38,.16);border:1px solid rgba(248,113,113,.35);border-radius:999px;padding:6px 10px;white-space:nowrap}
.cdpill.closed{color:#CBD5E1;background:rgba(148,163,184,.12);border-color:rgba(148,163,184,.28)}
.wcard .cdpill.closed{color:#475569;background:#F1F5F9;border-color:rgba(15,23,42,.14)}
.cdpill.light{color:var(--bad);background:var(--bad-t);border-color:rgba(220,38,38,.25)}

/* ---------- page hero (interior) */
.phero{padding-top:34px;padding-bottom:36px}
.phero h1{font-size:clamp(28px,3.6vw,42px);max-width:24ch}
.phero .lead{font-size:17px;line-height:1.6;color:#CBD5E1;max-width:64ch;margin:14px 0 0}
.phero .btn-row{margin-top:22px}
.telemetry{display:flex;flex-wrap:wrap;margin-top:24px;border:1px solid var(--line-d);border-radius:var(--r);background:rgba(255,255,255,.025)}
.telemetry div{flex:1 1 150px;padding:12px 16px;border-right:1px solid var(--line-d)}
.telemetry div:last-child{border-right:0}
.telemetry .k{display:block;font:500 11px/1.3 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:#94A3B8}
.telemetry .v{display:block;font:600 22px/1.25 var(--mono);color:#fff;font-variant-numeric:tabular-nums;margin-top:4px}
.telemetry .v.red{color:#FCA5A5}
.telemetry .v.sm{font-size:16px;line-height:1.5}

/* ---------- sections & cards */
.sec{padding:52px 0}
.sec.tight{padding:36px 0}
.sec+.sec{padding-top:0}
.sec-head{display:flex;flex-wrap:wrap;align-items:end;justify-content:space-between;gap:8px 20px;margin-bottom:18px}
.sec-head p{margin:0;color:var(--mute);font-size:14.5px;max-width:62ch}
.sec-head .eyebrow{margin-bottom:6px}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);box-shadow:var(--sh2)}
.card-pad{padding:22px}
.cards3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.cards2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.layout{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:28px;align-items:start;padding-top:32px;padding-bottom:56px}
.layout>div>.card+.card,.layout aside>.card+.card{margin-top:18px}
.layout aside{position:sticky;top:80px}
.card h2{font-size:20px}
.card-h{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:6px 16px;margin-bottom:14px}
.card-h p{margin:0;color:var(--mute);font-size:13px}

/* ---------- badges */
.grade{display:inline-flex;align-items:center;justify-content:center;min-width:38px;height:26px;padding:0 8px;border-radius:7px;font:700 13.5px/1 var(--mono);letter-spacing:-.01em;border:1px solid}
.t-ok{color:#047857;background:var(--ok-t);border-color:rgba(5,150,105,.28)}
.t-warn{color:#B45309;background:var(--warn-t);border-color:rgba(217,119,6,.30)}
.t-bad{color:#B91C1C;background:var(--bad-t);border-color:rgba(220,38,38,.28)}
.grade-lg{min-width:64px;height:52px;font-size:28px;border-radius:12px}
.badge{display:inline-flex;align-items:center;gap:7px;font:600 11px/1 var(--mono);letter-spacing:.06em;text-transform:uppercase;padding:5px 8px 5px 8px;border-radius:999px;border:1px solid;white-space:nowrap}
.badge-bad{color:#B91C1C;background:var(--bad-t);border-color:rgba(220,38,38,.25)}
.badge-ok{color:#047857;background:var(--ok-t);border-color:rgba(5,150,105,.25)}
.badge .pulse{width:7px;height:7px}
.band .badge-bad{color:#FECACA;background:rgba(220,38,38,.16);border-color:rgba(248,113,113,.35)}
.band .badge-ok{color:#A7F3D0;background:rgba(16,185,129,.12);border-color:rgba(52,211,153,.3)}
.catpill{display:inline-flex;align-items:center;font:500 11.5px/1 var(--sans);color:var(--ink2);background:#F1F5F9;border:1px solid var(--line);padding:4px 8px;border-radius:6px;white-space:nowrap}
.band .catpill{color:#CBD5E1;background:rgba(255,255,255,.06);border-color:var(--line-d)}
.exp{font:500 12.5px/1.2 var(--mono);white-space:nowrap}
.exp.e-ok{color:var(--ok)}.exp.e-warn{color:#B45309}.exp.e-bad{color:var(--bad)}
.mark{flex:none;border-radius:8px;box-shadow:0 1px 2px rgba(15,23,42,.18)}

/* rubric segments & meters */
.segs{display:inline-grid;grid-template-columns:repeat(6,1fr);gap:3px;width:132px;vertical-align:middle}
.segs i{display:block;height:8px;border-radius:2px}
.segs-lg{width:100%;max-width:280px;gap:4px}
.segs-lg i{height:10px;border-radius:3px}
.s-ok{background:var(--ok-l)}.s-warn{background:var(--warn-l)}.s-bad{background:var(--bad-l)}
.meter{display:block;position:relative;height:8px;border-radius:999px;background:#EEF2F7;overflow:hidden}
.meter i{position:absolute;left:0;top:0;bottom:0;border-radius:999px}
.m-ok{background:linear-gradient(90deg,#10B981,#059669)}
.m-warn{background:linear-gradient(90deg,#FBBF24,#D97706)}
.m-bad{background:linear-gradient(90deg,#F87171,#DC2626)}

/* ---------- scoreboard */
.sb-wrap{padding:44px 0 56px}
.sb-tools{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:10px;margin-bottom:12px}
.input,.select,.field input,.field select,.field textarea{font:500 15px/1.3 var(--sans);color:var(--ink);background:#fff;border:1px solid var(--line2);border-radius:10px;padding:10px 12px;min-height:44px;width:100%;box-shadow:var(--sh1);transition:border-color .15s,box-shadow .15s}
.input:focus,.select:focus,.field input:focus,.field select:focus,.field textarea:focus{outline:0;border-color:var(--blue);box-shadow:0 0 0 3px rgba(37,99,235,.16)}
.search{position:relative}
.search svg{position:absolute;left:12px;top:50%;transform:translateY(-50%);width:16px;height:16px;color:var(--faint);pointer-events:none}
.search .input{padding-left:36px}
.select{width:auto;padding-right:30px;font-size:14px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:14px}
.chip{display:inline-flex;align-items:center;gap:7px;font:500 13.5px/1 var(--sans);color:var(--ink2);background:#fff;border:1px solid var(--line2);border-radius:999px;padding:8px 13px;cursor:pointer;box-shadow:var(--sh1);transition:all .15s}
.chip:hover{border-color:rgba(15,23,42,.28)}
.chip .n{font:600 11.5px/1 var(--mono);color:var(--mute);font-variant-numeric:tabular-nums}
.chip[aria-pressed="true"]{background:var(--ob2);color:#fff;border-color:var(--ob2)}
.chip[aria-pressed="true"] .n{color:#93C5FD}
.chip.alert .pulse{width:7px;height:7px}
.chip.alert[aria-pressed="true"]{background:var(--bad);border-color:var(--bad)}
.chip.alert[aria-pressed="true"] .n{color:#FECACA}
.legend{display:flex;flex-wrap:wrap;align-items:center;gap:8px 18px;font:500 12px/1.3 var(--mono);color:var(--mute);padding:10px 14px;background:#fff;border:1px solid var(--line);border-radius:10px;margin-bottom:12px}
.legend .order{display:flex;flex-wrap:wrap;gap:4px 6px;align-items:center;color:var(--ink2)}
.legend .order em{font-style:normal;color:var(--faint)}
.legend .key{display:inline-flex;align-items:center;gap:6px}
.legend .key i{display:inline-block;width:14px;height:8px;border-radius:2px}
.legend .keys{display:flex;flex-wrap:wrap;gap:6px 14px;margin-left:auto}
.sb{background:#fff;border:1px solid var(--line);border-radius:14px;box-shadow:var(--sh2);overflow:hidden}
.sb-cols,.sb-main{display:grid;grid-template-columns:minmax(0,1fr) 150px 56px 84px 92px 228px;gap:14px;align-items:center}
.sb-cols{padding:10px 18px;font:600 10.5px/1 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--mute);background:#F8FAFC;border-bottom:1px solid var(--line)}
.sb-list{list-style:none}
.sb-row{border-top:1px solid var(--line)}
.sb-row:first-child{border-top:0}
.sb-row[hidden]{display:none}
.sb-row.shut{background:linear-gradient(90deg,var(--bad) 0 3px,transparent 3px)}
.sb-row.open-row{background:#FBFCFE}
.sb-main{padding:12px 18px}
.sb-id{display:flex;align-items:center;gap:12px;min-width:0}
.sb-idt{min-width:0}
.sb-name{display:block;font:600 15px/1.3 var(--disp);color:var(--ink);letter-spacing:-.01em;overflow-wrap:anywhere}
.sb-tags{display:flex;flex-wrap:wrap;gap:5px;margin-top:5px}
.sb-score{font:600 16px/1 var(--mono);font-variant-numeric:tabular-nums;color:var(--ink)}
.sb-score small{font-size:11.5px;color:var(--faint);font-weight:500}
.sb-act{display:flex;gap:6px;justify-content:flex-end}
.sb-inspect{font:500 12.5px/1 var(--sans);color:var(--ink2);background:#fff;border:1px solid var(--line2);border-radius:8px;padding:8px 10px;cursor:pointer;white-space:nowrap;display:inline-flex;align-items:center;gap:6px}
.sb-inspect:hover{border-color:rgba(15,23,42,.3)}
.sb-inspect svg{width:12px;height:12px;transition:transform .2s}
.sb-inspect[aria-expanded="true"]{background:var(--blue-t);border-color:rgba(37,99,235,.35);color:var(--blue-h)}
.sb-inspect[aria-expanded="true"] svg{transform:rotate(180deg)}
.sb-rc{font:600 12.5px/1 var(--sans);color:#fff;background:var(--ob2);border-radius:8px;padding:8px 10px;white-space:nowrap}
.sb-rc:hover{background:var(--blue);color:#fff;text-decoration:none}
.sb-detail{padding:4px 18px 18px 62px}
.sb-detail[hidden]{display:none}
.sb-detail .verdict{font-size:14.5px;color:var(--ink2);max-width:86ch;margin:4px 0 14px}
.rb-mini{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px 22px}
.rb-mini>div{font-size:12.5px}
.rb-mini .top{display:flex;justify-content:space-between;gap:8px;margin-bottom:6px}
.rb-mini .top span{color:var(--ink2);font-weight:500}
.rb-mini .top b{font:600 12.5px/1 var(--mono);font-variant-numeric:tabular-nums}
.rb-mini em{display:block;font-style:normal;font-size:12px;color:var(--mute);margin-top:5px}
.sb-detail .links{display:flex;flex-wrap:wrap;gap:8px 20px;margin-top:16px;font:500 13.5px/1.3 var(--sans)}
.sb-empty{padding:26px 18px;color:var(--mute);border-top:1px solid var(--line)}
.sb-foot{display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;font:500 12px/1.4 var(--mono);color:var(--mute);margin-top:12px}

/* ---------- destination + generic tables */
.dests{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.dests a{display:block;padding:18px;color:var(--ink);transition:box-shadow .15s,transform .15s}
.dests a:hover{text-decoration:none;box-shadow:var(--sh3);transform:translateY(-1px)}
.dests .row{display:flex;justify-content:space-between;align-items:center;gap:8px}
.dests b{font:700 16px/1.2 var(--disp)}
.dests span.t{display:block;font-size:13.5px;color:var(--mute);margin-top:8px}
.tbl{width:100%;border-collapse:collapse;font-size:14.5px}
.tbl th,.tbl td{text-align:left;padding:12px 14px;border-bottom:1px solid var(--line);vertical-align:top}
.tbl thead th{font:600 10.5px/1.2 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--mute);background:#F8FAFC}
.tbl tr:last-child td,.tbl tr:last-child th{border-bottom:0}
.tbl .num{text-align:right;white-space:nowrap}
.tbl .date{font-family:var(--mono);white-space:nowrap;font-variant-numeric:tabular-nums}
.tbl tr.past td{color:var(--mute)}
.tbl .cd{font-weight:600;color:var(--bad)}
.tbl tbody th{font-weight:600;color:var(--ink2);width:38%}
.tbl-card{padding:0;overflow:hidden}

/* ---------- report card */
.rc-hero{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:32px;align-items:start}
.rc-id{display:flex;align-items:center;gap:14px;margin-bottom:14px}
.rc-id .mark{width:52px;height:52px;border-radius:12px}
.rc-id .tags{display:flex;flex-wrap:wrap;gap:6px}
.rc-hero .verdict{font-size:17px;line-height:1.6;color:#CBD5E1;max-width:62ch;margin:14px 0 0}
.scorebox{padding:18px}
.scorebox .top{display:flex;align-items:center;gap:14px}
.scorebox .sc{font:600 34px/1 var(--mono);color:#fff;font-variant-numeric:tabular-nums;letter-spacing:-.03em}
.scorebox .sc small{font-size:15px;color:#94A3B8;font-weight:500}
.scorebox .lbl{font:500 11px/1.3 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:#94A3B8}
.scorebox .segs-lg{margin:16px 0 8px;max-width:none}
.scorebox .seglab{display:grid;grid-template-columns:repeat(6,1fr);gap:4px;font:500 9.5px/1.2 var(--mono);color:#94A3B8;text-align:center}
.scorebox dl{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;margin:16px 0 0;padding-top:14px;border-top:1px solid var(--line-d);font-size:13px}
.scorebox dt{color:#94A3B8}
.scorebox dd{margin:0;text-align:right;color:#E2E8F0;font-family:var(--mono);font-variant-numeric:tabular-nums}
.alertbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px 18px;background:var(--bad-t);border:1px solid rgba(220,38,38,.22);border-radius:12px;padding:12px 16px;color:#991B1B;font-weight:500;font-size:14.5px;margin-bottom:18px}
.alertbar .mono{font-weight:600}
.alertbar a{font-weight:600;color:#B91C1C}
.band .alertbar{margin:20px 0 0;background:rgba(220,38,38,.12);border-color:rgba(248,113,113,.32);color:#FECACA}
.band .alertbar a{color:#fff!important;text-decoration:underline}
.kt{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-bottom:18px}
.kt .card{padding:18px 20px;position:relative;overflow:hidden}
.kt .card::before{content:"";position:absolute;left:0;right:0;top:0;height:3px}
.kt .keep::before{background:var(--ok)}
.kt .trap::before{background:var(--bad)}
.kt h3{display:flex;align-items:center;gap:8px;margin-bottom:10px;font-size:16px}
.kt .keep h3{color:#047857}
.kt .trap h3{color:#B91C1C}
.kt ul{list-style:none}
.kt li{position:relative;padding:8px 0 8px 26px;border-top:1px solid var(--line);font-size:14.5px;color:var(--ink2)}
.kt li:first-child{border-top:0}
.kt li::before{position:absolute;left:0;top:9px;width:17px;height:17px;border-radius:50%;font:700 11px/17px var(--mono);text-align:center}
.kt .keep li::before{content:"+";background:var(--ok-t);color:var(--ok)}
.kt .trap li::before{content:"x";background:var(--bad-t);color:var(--bad)}
.rubric{list-style:none}
.rubric li{display:grid;grid-template-columns:190px minmax(0,1fr) 70px;gap:6px 20px;padding:16px 0;border-top:1px solid var(--line);align-items:center}
.rubric li:first-child{border-top:0;padding-top:4px}
.rubric .cat{font:600 14.5px/1.3 var(--disp)}
.rubric .cat small{display:block;font:500 11.5px/1.3 var(--mono);color:var(--mute);margin-top:3px}
.rubric .lab{font:500 13.5px/1.3 var(--sans);color:var(--ink2);margin-bottom:7px}
.rubric .meter{height:9px}
.rubric .pts{font:600 17px/1 var(--mono);text-align:right;font-variant-numeric:tabular-nums}
.rubric .pts small{color:var(--faint);font-weight:500;font-size:12px}
.rubric .det{grid-column:2 / 4;font-size:13.5px;color:var(--mute);margin:0}
.rubric li.total{border-top:1px solid var(--line2)}
.rubric li.total .cat{font-size:15.5px}
ol.steps{list-style:none;counter-reset:s}
ol.steps li{counter-increment:s;display:grid;grid-template-columns:34px minmax(0,1fr);gap:12px;padding:12px 0;border-top:1px solid var(--line);font-size:15px;color:var(--ink2)}
ol.steps li:first-child{border-top:0;padding-top:2px}
ol.steps li::before{content:counter(s,decimal-leading-zero);display:inline-flex;align-items:center;justify-content:center;width:30px;height:24px;border-radius:6px;background:var(--blue-t);color:var(--blue-h);font:600 12px/1 var(--mono)}
.sources{list-style:none}
.sources li{display:flex;justify-content:space-between;gap:16px;padding:10px 0;border-top:1px solid var(--line);font-size:14.5px}
.sources li:first-child{border-top:0;padding-top:0}
.sources .host{font:500 12px/1.6 var(--mono);color:var(--mute);white-space:nowrap}
.faq details{border-top:1px solid var(--line);padding:12px 0}
.faq details:first-of-type{border-top:0;padding-top:0}
.faq summary{cursor:pointer;font:600 15px/1.4 var(--disp);color:var(--ink);list-style:none;display:flex;justify-content:space-between;gap:12px}
.faq summary::-webkit-details-marker{display:none}
.faq summary::after{content:"+";font:500 16px/1.3 var(--mono);color:var(--mute)}
.faq details[open] summary::after{content:"-"}
.faq details p{margin:8px 0 0;font-size:14.5px;color:var(--ink2)}
.side-dark{background:var(--ob2);color:#CBD5E1;border:1px solid var(--ob2);border-radius:var(--r);padding:20px;box-shadow:var(--sh3);position:relative;overflow:hidden}
.side-dark::before{content:"";position:absolute;inset:0;background:radial-gradient(80% 60% at 100% 0%,rgba(37,99,235,.28),transparent 60%);pointer-events:none}
.side-dark>*{position:relative}
.side-dark h3{color:#fff;margin-bottom:8px}
.side-dark .eyebrow{color:#93C5FD}
.side-dark p{font-size:14px}
.side-dark .btn-row{margin-top:14px}
.layout aside .card{padding:20px}
.layout aside .card h3{margin-bottom:8px}
.layout aside .card p{font-size:14px;color:var(--ink2)}
.dest-line{display:flex;align-items:center;gap:10px;margin:6px 0 8px}
.dest-line b{font:700 18px/1.2 var(--disp)}
.related{list-style:none}
.related li a{display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;gap:10px;align-items:center;padding:9px 0;border-top:1px solid var(--line);color:var(--ink);font-size:14px}
.related li:first-child a{border-top:0}
.related li a:hover{text-decoration:none;color:var(--blue)}
.related .s{font:600 13px/1 var(--mono);color:var(--mute);font-variant-numeric:tabular-nums}

/* ---------- escape */
.watch-cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.wcard{padding:20px;display:flex;flex-direction:column;gap:10px;position:relative;overflow:hidden}
.wcard::before{content:"";position:absolute;left:0;right:0;top:0;height:3px;background:var(--bad)}
.wcard.closed::before{background:var(--faint)}
.wcard .row{display:flex;align-items:center;gap:10px}
.wcard h3{font-size:18px}
.wcard .when{font:600 24px/1.1 var(--mono);letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.wcard .when small{display:block;font:500 12px/1.4 var(--mono);color:var(--mute);letter-spacing:0;margin-top:5px}
.wcard p{font-size:14px;color:var(--ink2);margin:0}
.wcard .go{margin-top:auto;font-weight:600;font-size:14px}
.triage{overflow:hidden}
.tri-in{padding:18px 20px;border-bottom:1px solid var(--line);display:grid;gap:8px;background:#FBFCFE}
.tri-in label{font:600 11.5px/1.2 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--mute)}
.tri-in .select{width:100%;font-size:15px}
.tri-out{padding:20px}
.tri-out[hidden],.tri-empty[hidden]{display:none}
.tri-top{display:flex;flex-wrap:wrap;align-items:center;gap:10px 16px;margin-bottom:14px}
.tri-top h3{font-size:22px}
.tri-top .sc{font:600 20px/1 var(--mono);font-variant-numeric:tabular-nums}
.tri-top .sc small{font-size:12px;color:var(--faint);font-weight:500}
.tri-top .grow{margin-right:auto;display:flex;align-items:center;gap:12px;min-width:0}
.tri-segs{margin:-4px 0 16px}
.tri-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px}
.warnbox{background:var(--bad-t);border:1px solid rgba(220,38,38,.18);border-radius:10px;padding:12px 14px;font-size:14px;color:#7F1D1D}
.warnbox b{display:block;color:#B91C1C;font:600 11px/1.4 var(--mono);letter-spacing:.08em;text-transform:uppercase;margin-bottom:4px}
.warnbox ul{list-style:none}
.warnbox li{padding:3px 0}
.tri-dest{margin-top:16px;padding:12px 14px;border:1px solid var(--line);border-radius:10px}
.tri-dest .eyebrow{margin-bottom:6px}
.tri-dest p{margin:0;font-size:14px}
.tri-empty{padding:22px 20px;color:var(--mute);font-size:14.5px}
.tri-out .btn-row{margin-top:18px}
.playbooks{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.playbooks .card{padding:20px}
.playbooks .eyebrow{color:var(--blue)}
.playbooks h3{margin-bottom:8px}
.playbooks ul{list-style:none}
.playbooks li{position:relative;padding:6px 0 6px 18px;font-size:14px;color:var(--ink2);border-top:1px solid var(--line)}
.playbooks li:first-child{border-top:0}
.playbooks li::before{content:"";position:absolute;left:2px;top:14px;width:6px;height:6px;border-radius:2px;background:var(--blue)}
.diagram-wrap{padding:22px}
.diagram{width:100%;height:auto}
.diagram-tall{display:none;max-width:420px;margin:0 auto}
.diagram .dg-lab{font:600 12px var(--mono);letter-spacing:.06em}
.diagram .dg-title{font-family:var(--disp);font-weight:700;fill:#0F172A}
.diagram .dg-item{font:500 14px var(--sans);fill:#334155}
.diagram .dg-arrow{font:500 11px var(--mono);fill:#64748B;letter-spacing:.06em;text-transform:uppercase}
.diagram-cap{display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px 16px;font:500 12px/1.4 var(--mono);color:var(--mute);margin-top:14px;padding-top:12px;border-top:1px solid var(--line)}
.timeline{list-style:none;position:relative;margin-left:6px}
.timeline::before{content:"";position:absolute;left:5px;top:6px;bottom:6px;width:2px;background:var(--line2)}
.timeline li{position:relative;padding:0 0 18px 28px;font-size:14.5px;color:var(--ink2)}
.timeline li:last-child{padding-bottom:0}
.timeline li::before{content:"";position:absolute;left:0;top:5px;width:12px;height:12px;border-radius:50%;background:#fff;border:2px solid var(--faint)}
.timeline li.hot::before{background:var(--bad);border-color:var(--bad);box-shadow:0 0 0 4px rgba(220,38,38,.14)}
.timeline .d{display:block;font:600 13.5px/1.4 var(--mono);color:var(--ink);font-variant-numeric:tabular-nums}
.timeline li.hot .d{color:var(--bad)}

/* ---------- pros */
.desk{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.desk .card{padding:20px}
.desk .k{font:600 11px/1.3 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--blue)}
.desk h3{margin:8px 0 6px}
.desk p{font-size:14px;color:var(--ink2);margin:0}
.notice{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:18px;align-items:center;padding:18px 20px}
.notice .seal{font:600 11px/1.2 var(--mono);letter-spacing:.08em;text-transform:uppercase;text-align:center;color:var(--blue-h);background:var(--blue-t);border:1px solid rgba(37,99,235,.2);border-radius:12px;padding:10px 14px}
.notice .seal b{display:block;font-size:26px;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.notice p{margin:0;font-size:15px;color:var(--ink2)}
.form{padding:22px}
.form-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px}
.field{display:flex;flex-direction:column;gap:6px;min-width:0}
.field.full{grid-column:1 / -1}
.field label{font:600 11.5px/1.2 var(--mono);letter-spacing:.07em;text-transform:uppercase;color:var(--mute)}
.field textarea{min-height:110px;resize:vertical;line-height:1.5}
.field .hint{font-size:12.5px;color:var(--mute)}
.form .btn-row{margin-top:18px}
.req-out{margin-top:20px;border-top:1px solid var(--line);padding-top:18px}
.req-out[hidden]{display:none}
.req-out p{font-size:14px}
.codebox{width:100%;min-height:180px;font:500 13px/1.55 var(--mono);background:#F8FAFC;border:1px solid var(--line2);border-radius:10px;padding:12px 14px;color:var(--ink);resize:vertical}
.copied{font:600 12.5px/1 var(--mono);color:var(--ok);align-self:center}
.cta-band{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:20px;align-items:center;padding:26px 28px;border-radius:16px}
.cta-band h2{color:#fff;font-size:clamp(20px,2.3vw,26px)}
.cta-band p{margin:8px 0 0;color:#CBD5E1}
.pricing{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;align-items:stretch}
.price{padding:26px;display:flex;flex-direction:column;position:relative}
.price.feat{border:1px solid rgba(37,99,235,.45);box-shadow:0 0 0 4px rgba(37,99,235,.08),var(--sh3)}
.price .ribbon{position:absolute;top:-11px;right:20px;font:600 10.5px/1 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:#fff;background:var(--blue);padding:6px 9px;border-radius:999px}
.price h3{font-size:19px}
.price .amt{font:600 44px/1 var(--mono);letter-spacing:-.04em;margin:16px 0 6px;font-variant-numeric:tabular-nums}
.price .amt small{font-size:15px;color:var(--mute);font-weight:500;letter-spacing:0}
.price .sub{font-size:13.5px;color:var(--mute);margin:0}
.price ul{list-style:none;margin:18px 0 22px}
.price li{position:relative;padding:8px 0 8px 26px;border-top:1px solid var(--line);font-size:14.5px;color:var(--ink2)}
.price li::before{content:"";position:absolute;left:0;top:11px;width:16px;height:16px;border-radius:50%;background:var(--ok-t) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath d='M4.5 8.2l2.2 2.3 4.8-5' fill='none' stroke='%23059669' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/16px no-repeat}
.price .btn{margin-top:auto}
.price .stripe{display:flex;align-items:center;justify-content:center;gap:6px;font:500 11.5px/1.3 var(--mono);color:var(--mute);margin-top:10px}
.numlist{list-style:none;counter-reset:n}
.numlist li{counter-increment:n;display:grid;grid-template-columns:40px minmax(0,1fr);gap:12px;padding:14px 0;border-top:1px solid var(--line)}
.numlist li:first-child{border-top:0;padding-top:0}
.numlist li::before{content:counter(n,decimal-leading-zero);display:inline-flex;align-items:center;justify-content:center;width:34px;height:28px;border-radius:8px;background:#F1F5F9;color:var(--ink2);font:600 12.5px/1 var(--mono)}
.numlist b{display:block;font:600 15.5px/1.35 var(--disp);margin-bottom:3px;color:var(--ink)}
.numlist p{margin:0;font-size:14px;color:var(--mute)}
.pagebody{padding-top:32px;padding-bottom:56px}
.prose p,.prose li{font-size:16px;color:var(--ink2);max-width:72ch}
.prose h2{margin:0 0 12px}
.prose .card+.card{margin-top:18px}
.prose ul.dash{list-style:none}
.prose ul.dash li{position:relative;padding:6px 0 6px 20px}
.prose ul.dash li::before{content:"";position:absolute;left:2px;top:16px;width:8px;height:2px;background:var(--blue)}
.map{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:6px}
.map div{border:1px solid var(--line);border-radius:10px;padding:12px 14px;background:#FBFCFE}
.map b{display:block;font:600 14px/1.3 var(--disp);color:var(--ink)}
.map span{display:block;font:500 11px/1.4 var(--mono);color:var(--blue);letter-spacing:.06em;text-transform:uppercase;margin-bottom:4px}
.map p{font-size:13px!important;color:var(--mute)!important;margin:4px 0 0}
.creds{display:flex;flex-wrap:wrap;gap:8px;margin-top:18px}
.creds span{font:500 12px/1 var(--mono);color:#E2E8F0;background:rgba(255,255,255,.06);border:1px solid var(--line-d);border-radius:999px;padding:7px 11px}

/* ---------- exit audits */
.audit-cta{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:14px 24px;align-items:center;padding:18px 22px 18px 24px;position:relative;overflow:hidden}
.audit-cta::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:linear-gradient(180deg,var(--blue),var(--ok))}
.audit-cta .eyebrow{color:var(--blue);margin-bottom:4px}
.card.audit-cta h2{font-size:17px;line-height:1.35;letter-spacing:-.01em}
.audit-cta .ac-sub{margin:5px 0 0;font-size:13.5px;color:var(--mute);max-width:70ch}
.ac-side{display:flex;align-items:center;gap:12px}
.ac-tiers{display:flex;gap:6px}
.ac-tiers span{display:flex;flex-direction:column;gap:2px;font:500 10px/1.2 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--mute);border:1px solid var(--line);border-radius:8px;padding:6px 10px;background:#F8FAFC;white-space:nowrap}
.ac-tiers b{font:600 15px/1.15 var(--mono);color:var(--ink);letter-spacing:-.01em;font-variant-numeric:tabular-nums}
.price .eta{display:inline-flex;align-items:center;gap:8px;align-self:flex-start;font:500 12px/1.3 var(--mono);color:var(--ink2);background:#F1F5F9;border:1px solid var(--line);border-radius:999px;padding:5px 10px;margin:0 0 12px}
.price .eta i{width:7px;height:7px;border-radius:50%;background:var(--ok);flex:none}
.price .fit{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0 0}
.price .fit a{font:500 12px/1 var(--sans);color:var(--ink2);background:#fff;border:1px solid var(--line2);border-radius:6px;padding:5px 7px}
.price .fit a:hover{border-color:var(--blue);color:var(--blue-h);text-decoration:none}
.price.dil{border-color:rgba(15,23,42,.32);box-shadow:0 0 0 4px rgba(15,23,42,.05),var(--sh3)}
.price.dil::before{content:"";position:absolute;left:-1px;right:-1px;top:-1px;height:3px;border-radius:12px 12px 0 0;background:var(--ob2)}
.price.dil .ribbon{display:inline-flex;align-items:center;gap:6px;background:var(--ob2)}
.price.dil .ribbon i{width:6px;height:6px;border-radius:50%;background:var(--ok-l)}
.price-note{margin:14px 0 0;font-size:13.5px;color:var(--mute)}
.doc{overflow:hidden}
.doc-bar{display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px 16px;padding:12px 20px;background:var(--ob2);color:#94A3B8;font:500 11.5px/1.3 var(--mono);letter-spacing:.06em;text-transform:uppercase}
.doc-bar b{color:#fff;font-weight:600}
.doc-meta{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border-bottom:1px solid var(--line);background:#FBFCFE}
.doc-meta div{padding:10px 20px;border-right:1px solid var(--line);min-width:0}
.doc-meta div:last-child{border-right:0}
.doc-meta .k{display:block;font:500 10.5px/1.3 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--mute)}
.doc-meta .v{display:block;font:600 13.5px/1.4 var(--mono);color:var(--ink);margin-top:2px;font-variant-numeric:tabular-nums}
.mods{list-style:none;padding:4px 20px}
.mods li{display:grid;grid-template-columns:40px minmax(0,1fr) auto;gap:4px 16px;padding:13px 0;border-top:1px solid var(--line);align-items:start}
.mods li:first-child{border-top:0}
.mods .n{font:600 12.5px/1 var(--mono);color:var(--blue-h);background:var(--blue-t);border-radius:6px;padding:6px 0;text-align:center;font-variant-numeric:tabular-nums}
.mods h3{font-size:15.5px;letter-spacing:-.01em}
.mods p{margin:3px 0 0;font-size:13.5px;color:var(--mute)}
.mods .tier{font:600 10.5px/1 var(--mono);letter-spacing:.06em;text-transform:uppercase;padding:5px 8px;border-radius:999px;border:1px solid var(--line2);color:var(--ink2);white-space:nowrap}
.mods .tier.bp{color:#fff;background:var(--ob2);border-color:var(--ob2)}
.doc-foot{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 16px;padding:10px 20px;border-top:1px dashed var(--line2);font:500 11.5px/1.4 var(--mono);color:var(--mute)}
.scope-terms{border-top:1px solid var(--line);padding:16px 0 20px;font-size:12px;line-height:1.55;color:var(--mute)}
.scope-terms b{display:block;font:600 10.5px/1.4 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--ink2);margin-bottom:4px}
.scope-terms ul{list-style:none;max-width:110ch}
.scope-terms li{padding:1px 0}

/* ---------- footer */
.foot{background:var(--ob);color:#94A3B8;padding:36px 0 22px;font-size:13.5px;margin-top:0}
.foot .cols{display:grid;grid-template-columns:minmax(0,1.5fr) repeat(3,minmax(0,1fr));gap:24px}
.foot .brand{margin-bottom:10px}
.foot b{display:block;color:#E2E8F0;font:600 11px/1.4 var(--mono);letter-spacing:.08em;text-transform:uppercase;margin-bottom:10px}
.foot .brand b{display:inline;font:800 18px/1 var(--disp);letter-spacing:-.02em;text-transform:none;color:#93C5FD;margin:0}
.foot ul{list-style:none}
.foot li{padding:3px 0}
.foot a{color:#94A3B8}
.foot a:hover{color:#fff}
.foot p{margin:0 0 6px}
.foot .legal{margin-top:24px;padding-top:14px;border-top:1px solid var(--line-d);font-size:11.5px;line-height:1.6;color:#64748B}
.foot .legal p{max-width:none;margin:0 0 4px}

/* ---------- responsive */
@media (max-width:1080px){
  .sb-cols,.sb-main{grid-template-columns:minmax(0,1fr) 132px 50px 76px 86px 112px}
  .sb-rc-full{display:none}
  .sb-act{flex-direction:column;align-items:stretch}
  .sb-act>*{justify-content:center;text-align:center}
}
@media (max-width:1024px){
  .hero-grid{grid-template-columns:minmax(0,1fr);gap:32px}
  .hero h1{max-width:20ch}
  .layout{grid-template-columns:minmax(0,1fr)}
  .layout aside{position:static}
  .rc-hero{grid-template-columns:minmax(0,1fr)}
  .scorebox{max-width:520px}
  .rb-mini{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media (max-width:1100px){
  .nav-toggle{display:inline-flex}
  .nav{position:absolute;left:0;right:0;top:100%;display:block;margin:0;padding:10px 20px 18px;background:rgba(9,13,22,.98);border-bottom:1px solid var(--line-d);box-shadow:0 24px 40px -12px rgba(0,0,0,.5);visibility:hidden;opacity:0;transform:translateY(-8px);transition:opacity .18s,transform .18s,visibility 0s linear .18s;max-height:calc(100vh - 60px);overflow-y:auto}
  .hdr.open .nav{visibility:visible;opacity:1;transform:none;transition:opacity .18s,transform .18s}
  .nav ul{flex-direction:column;align-items:stretch;gap:0}
  .nav ul a{padding:14px 4px;font-size:16px;border-radius:0;border-bottom:1px solid var(--line-d)}
  .nav ul a:hover,.nav ul a[aria-current="page"]{background:none}
  .nav ul a[aria-current="page"]{color:#93C5FD}
  .nav-cta{display:flex;width:100%;margin:14px 0 0;padding:13px 16px}
}
@media (max-width:860px){
  .cards3,.watch-cards,.playbooks,.desk,.dests{grid-template-columns:minmax(0,1fr)}
  .map{grid-template-columns:minmax(0,1fr)}
}
@media (max-width:767px){
  .wrap{padding:0 16px}
  body{font-size:15.5px}
  .ticker{font-size:11.5px}
  .ticker .wrap{gap:4px 12px;padding-top:6px;padding-bottom:6px}
  .ticker .flag{width:100%}
  .ticker .all{display:none}
  .hdr-in{height:56px}
  .hero{padding-top:26px;padding-bottom:30px}
  .pillbadge{font-size:10px;padding:5px 10px;margin-bottom:14px;letter-spacing:.06em}
  .hero h1{font-size:30px}
  .hero .lead{font-size:15.5px;margin:12px 0 18px}
  .hero .btn-row .btn{flex:1 1 100%}
  .stats3{margin-top:20px}
  .stats3 div{padding:10px 10px}
  .stats3 b{font-size:20px}
  .stats3 span{font-size:11px}
  .chart-card{padding:14px 12px 10px}
  .watch a{padding:10px 12px;gap:10px}
  .phero{padding-top:22px;padding-bottom:24px}
  .phero h1{font-size:27px}
  .phero .lead{font-size:15.5px;margin-top:10px}
  .telemetry{margin-top:18px}
  .telemetry div{flex:1 1 45%;padding:10px 12px;border-right:0;border-bottom:1px solid var(--line-d)}
  .telemetry div:nth-child(odd){border-right:1px solid var(--line-d)}
  .telemetry div:last-child,.telemetry div:nth-last-child(2):nth-child(odd){border-bottom:0}
  .telemetry .v{font-size:18px}
  .sec{padding:32px 0}
  .sec.tight{padding:24px 0}
  .sb-wrap{padding:28px 0 36px}
  .sec-head{margin-bottom:12px}
  .sb-tools{grid-template-columns:minmax(0,1fr)}
  .select{width:100%}
  .search .input{font-size:16px}
  .chips{flex-wrap:wrap;gap:6px}
  .chip{padding:7px 10px;font-size:12.5px}
  .legend{padding:9px 12px;font-size:11px}
  .legend .keys{margin-left:0}
  .sb{background:none;border:0;box-shadow:none;overflow:visible}
  .sb-cols{display:none}
  .sb-list{display:grid;gap:10px}
  .sb-row,.sb-row:first-child{border:1px solid var(--line);border-radius:14px;background:#fff;box-shadow:var(--sh2);overflow:hidden}
  .sb-row.shut{border-left:3px solid var(--bad);background:#fff}
  .sb-main{grid-template-columns:auto auto minmax(0,1fr);grid-template-areas:"id id id" "grade score exp" "rub rub rub" "act act act";gap:12px 12px;padding:14px}
  .sb-id{grid-area:id;align-items:flex-start}
  .sb-grade{grid-area:grade}
  .sb-score{grid-area:score;align-self:center}
  .sb-exp{grid-area:exp;justify-self:end;align-self:center}
  .sb-rub{grid-area:rub}
  .sb-rub .segs{width:100%}
  .sb-act{grid-area:act;flex-direction:row}
  .sb-act>*{flex:1 1 0;justify-content:center;padding:10px}
  .sb-rc-full{display:inline}
  .sb-detail{padding:0 14px 16px}
  .rb-mini{grid-template-columns:minmax(0,1fr)}
  .sb-empty{border:1px solid var(--line);border-radius:14px;background:#fff}
  .layout{padding-top:20px;padding-bottom:36px;gap:18px}
  .card-pad,.layout aside .card,.side-dark{padding:18px 16px}
  .kt,.cards2,.pricing,.tri-grid,.form-grid{grid-template-columns:minmax(0,1fr)}
  .rubric li{grid-template-columns:minmax(0,1fr) 62px;gap:6px 12px}
  .rubric .bar{grid-column:1 / -1;order:3}
  .rubric .det{grid-column:1 / -1;order:4}
  .sources li{flex-direction:column;gap:2px}
  .notice,.cta-band{grid-template-columns:minmax(0,1fr)}
  .cta-band{padding:22px 18px}
  .diagram-wrap{padding:14px}
  .diagram-wide{display:none}
  .diagram-tall{display:block}
  .tbl.stack thead{display:none}
  .tbl.stack,.tbl.stack tbody,.tbl.stack tr,.tbl.stack td{display:block;width:100%}
  .tbl.stack tr{padding:12px 14px;border-bottom:1px solid var(--line)}
  .tbl.stack tr:last-child{border-bottom:0}
  .tbl.stack td{padding:3px 0;border:0;text-align:left}
  .tbl.stack td[data-l]::before{content:attr(data-l);display:inline-block;min-width:92px;font:600 10.5px/1.6 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--mute)}
  .tbl th,.tbl td{padding:10px 12px}
  .price{padding:22px 18px}
  .price .amt{font-size:38px}
  .foot{padding:28px 0 18px}
  .foot .cols{grid-template-columns:1fr 1fr;gap:18px}
  .foot .cols>div:first-child{grid-column:1 / -1}
  .hide-m{display:none}
  .pagebody{padding-top:20px;padding-bottom:36px}
  .audit-cta{grid-template-columns:minmax(0,1fr);gap:12px;padding:16px 16px 16px 18px}
  .ac-side{flex-wrap:wrap}
  .ac-side .btn{flex:1 1 100%}
  .ac-tiers{flex:1 1 100%}
  .ac-tiers span{flex:1 1 0}
  .doc-bar{padding:10px 16px}
  .doc-meta{grid-template-columns:repeat(2,minmax(0,1fr))}
  .doc-meta div{padding:9px 16px}
  .doc-meta div:nth-child(2n){border-right:0}
  .doc-meta div:nth-child(-n+2){border-bottom:1px solid var(--line)}
  .mods{padding:2px 16px}
  .mods li{grid-template-columns:36px minmax(0,1fr);gap:6px 12px}
  .mods .tier{grid-column:2;justify-self:start}
  .doc-foot{padding:10px 16px}
}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
@media print{.ticker,.hdr,.foot,.sb-tools,.chips{display:none}.band{background:#fff;color:#000}}
"""

JS = r"""
(function(){
  "use strict";
  var DAY = 864e5;
  function today(){ var n = new Date(); return new Date(n.getFullYear(), n.getMonth(), n.getDate()); }
  function parse(iso){ var p = iso.split("-"); return new Date(+p[0], +p[1]-1, +p[2]); }
  function daysLabel(iso){
    var n = Math.round((parse(iso) - today()) / DAY);
    if (n > 1) return n + " days";
    if (n === 1) return "1 day";
    if (n === 0) return "today";
    return "closed";
  }
  function $(s, r){ return (r || document).querySelector(s); }
  function $$(s, r){ return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function esc(s){ return String(s).replace(/[&<>"']/g, function(c){ return {"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]; }); }
  function tone(g){ g = g.toUpperCase(); if (g[0] === "A") return "t-ok"; if (g[0] === "B" || g === "C") return "t-warn"; return "t-bad"; }
  function dtone(d){ if (d === "Trivial" || d === "Easy") return "e-ok"; if (d === "Moderate") return "e-warn"; return "e-bad"; }
  function readData(id){ var el = document.getElementById(id); return el ? JSON.parse(el.textContent) : null; }
  function param(k){ try { return new URLSearchParams(location.search).get(k); } catch (e) { return null; } }

  /* live countdowns */
  $$("[data-deadline]").forEach(function(el){ el.textContent = daysLabel(el.getAttribute("data-deadline")); });

  /* mobile nav drawer */
  var hdr = $(".hdr"), tog = $(".nav-toggle");
  if (hdr && tog) {
    function setNav(open){
      hdr.classList.toggle("open", open);
      tog.setAttribute("aria-expanded", open ? "true" : "false");
      tog.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    }
    tog.addEventListener("click", function(){ setNav(tog.getAttribute("aria-expanded") !== "true"); });
    document.addEventListener("keydown", function(e){ if (e.key === "Escape" && hdr.classList.contains("open")) { setNav(false); tog.focus(); } });
    $$(".nav a", hdr).forEach(function(a){ a.addEventListener("click", function(){ setNav(false); }); });
    document.addEventListener("click", function(e){ if (hdr.classList.contains("open") && !hdr.contains(e.target)) setNav(false); });
    window.addEventListener("resize", function(){ if (window.innerWidth > 1100) setNav(false); });
  }

  /* scoreboard */
  var sb = $("#scoreboard");
  if (sb) {
    var list = $(".sb-list", sb), rows = $$(".sb-row", list), q = $("#sb-q", sb), sortSel = $("#sb-sort", sb);
    var chips = $$(".chip", sb), empty = $(".sb-empty", sb), count = $("#sb-count", sb), group = "all";
    function apply(){
      var term = (q.value || "").trim().toLowerCase(), mode = sortSel.value, shown = 0;
      var sorted = rows.slice().sort(function(a, b){
        var sa = +a.dataset.score, sb2 = +b.dataset.score, na = a.dataset.name, nb = b.dataset.name;
        if (mode === "low") return sa - sb2 || na.localeCompare(nb);
        if (mode === "high") return sb2 - sa || na.localeCompare(nb);
        if (mode === "alpha") return na.localeCompare(nb);
        return +a.dataset.risk - +b.dataset.risk;
      });
      sorted.forEach(function(r){
        var ok = (group === "all" || r.dataset.group === group) && (!term || r.dataset.search.indexOf(term) !== -1);
        r.hidden = !ok;
        if (ok) shown++;
        list.appendChild(r);
      });
      empty.hidden = shown !== 0;
      count.textContent = "Showing " + shown + " of " + rows.length + " platforms";
    }
    q.addEventListener("input", apply);
    sortSel.addEventListener("change", apply);
    chips.forEach(function(c){
      c.addEventListener("click", function(){
        group = c.dataset.group;
        chips.forEach(function(x){ x.setAttribute("aria-pressed", x === c ? "true" : "false"); });
        apply();
      });
    });
    rows.forEach(function(r){
      var btn = $(".sb-inspect", r), det = $(".sb-detail", r), lab = $(".lab", btn);
      btn.addEventListener("click", function(){
        var open = btn.getAttribute("aria-expanded") === "true";
        btn.setAttribute("aria-expanded", open ? "false" : "true");
        det.hidden = open;
        r.classList.toggle("open-row", !open);
        lab.textContent = open ? "Inspect Rubric" : "Hide Rubric";
      });
    });
    var pre = param("q"); if (pre) { q.value = pre; }
    var pg = param("group");
    if (pg) chips.forEach(function(c){ if (c.dataset.group === pg) { group = pg; chips.forEach(function(x){ x.setAttribute("aria-pressed", x === c ? "true" : "false"); }); } });
    apply();
  }

  /* exit triage */
  var tri = $("#triage-tool");
  if (tri) {
    var data = readData("lii-builders"), sel = $("#tri-pick", tri), out = $("#tri-out", tri), none = $("#tri-empty", tri);
    var map = {}; data.forEach(function(b){ map[b.slug] = b; });
    function render(){
      var b = map[sel.value];
      if (!b) { out.hidden = true; none.hidden = false; out.innerHTML = ""; return; }
      none.hidden = true; out.hidden = false;
      var badge = b.shutdown ? '<span class="badge badge-bad"><i class="pulse" aria-hidden="true"></i>' + esc(b.status) + "</span>" : "";
      var dl = b.shutdown ? '<div class="warnbox" style="margin-bottom:16px"><b>' + esc(b.status) + "</b>" + esc(b.verdict) + "</div>" : "";
      out.innerHTML =
        '<div class="tri-top"><div class="grow">' + b.mark + '<h3>' + esc(b.short) + "</h3>" + badge + "</div>" +
        '<span class="grade ' + tone(b.grade) + '">' + esc(b.grade) + "</span>" +
        '<span class="sc">' + b.score + "<small>/100</small></span>" +
        '<span class="exp ' + dtone(b.difficulty) + '">Export: ' + esc(b.difficulty) + "</span></div>" +
        '<div class="tri-segs">' + b.segs + "</div>" + dl +
        '<div class="tri-grid"><div><div class="warnbox"><b>What stays trapped</b><ul>' +
        b.trapped.map(function(t){ return "<li>" + esc(t) + "</li>"; }).join("") + "</ul></div>" +
        '<div class="tri-dest"><p class="eyebrow">Recommended exit</p><p><span class="grade ' + tone(b.exit.grade) + '">' + esc(b.exit.grade) + '</span> <a href="' + esc(b.exit.url) + '" target="_blank" rel="noopener"><b>' + esc(b.exit.name) + '</b></a></p><p class="muted small" style="margin-top:6px">' + esc(b.exit.tagline) + "</p></div></div>" +
        '<div><p class="eyebrow">First 3 escape steps</p><ol class="steps">' +
        b.steps.map(function(s){ return "<li><span>" + esc(s) + "</span></li>"; }).join("") + "</ol></div></div>" +
        '<div class="btn-row"><a class="btn btn-primary" href="/pros/?builder=' + encodeURIComponent(b.slug) + '#match">Match me with a Migration Pro</a>' +
        '<a class="btn btn-line" href="/builders/' + b.slug + '/">Full report card</a>' +
        (b.guide ? '<a class="btn btn-line" href="' + b.guide + '">Shutdown escape guide</a>' : "") + "</div>";
    }
    sel.addEventListener("change", function(){
      render();
      if (history.replaceState) history.replaceState(null, "", sel.value ? "?b=" + sel.value + "#triage" : location.pathname + "#triage");
    });
    var pb = param("b"); if (pb && map[pb]) sel.value = pb;
    render();
  }

  /* migration pro intake */
  var form = $("#intake");
  if (form) {
    var bdata = readData("lii-builders"), bmap = {};
    bdata.forEach(function(b){ bmap[b.slug] = b; });
    var bsel = $("#in-builder", form), dl = $("#in-deadline", form);
    var pre2 = param("builder");
    if (pre2 && bmap[pre2]) {
      bsel.value = pre2;
      if (bmap[pre2].shutdown && parse(bmap[pre2].shutdown) >= today() && !dl.value) dl.value = bmap[pre2].shutdown;
    }
    var outBox = $("#req-out"), ta = $("#req-text"), mail = $("#req-mail");
    form.addEventListener("submit", function(e){
      e.preventDefault();
      var b = bmap[bsel.value];
      var f = function(id){ return ($(id, form).value || "").trim(); };
      var lines = [
        "LockInIndex Exit Triage Request",
        "",
        "Builder: " + (b ? b.name + " (Grade " + b.grade + ", " + b.score + "/100, export: " + b.difficulty + ")" : "Not sure"),
        "Project URL: " + (f("#in-url") || "Not provided"),
        "Target deadline: " + (f("#in-deadline") || "Not provided"),
        "Budget range: " + (f("#in-budget") || "Not provided"),
        "Reply to: " + (f("#in-email") || "Reply to the sending address"),
        "",
        "Notes:",
        f("#in-notes") || "None",
        "",
        b ? "Report card: https://lockinindex.com/builders/" + b.slug + "/" : ""
      ];
      var text = lines.join("\n").trim();
      var subject = "Exit triage request: " + (b ? b.short : "Builder migration");
      var href = "mailto:inquiries@lockinindex.com?subject=" + encodeURIComponent(subject) + "&body=" + encodeURIComponent(text);
      ta.value = text;
      mail.setAttribute("href", href);
      outBox.hidden = false;
      outBox.scrollIntoView({behavior: "smooth", block: "start"});
      window.location.href = href;
    });
  }

  /* copy buttons */
  $$("[data-copy]").forEach(function(btn){
    btn.addEventListener("click", function(){
      var src = document.getElementById(btn.getAttribute("data-copy"));
      var text = "value" in src ? src.value : src.textContent;
      var flag = btn.parentNode.querySelector(".copied");
      function done(){ if (flag) { flag.textContent = "Copied"; setTimeout(function(){ flag.textContent = ""; }, 2400); } }
      function fallback(){
        var t = document.createElement("textarea"); t.value = text; t.setAttribute("readonly", "");
        t.style.position = "fixed"; t.style.opacity = "0"; document.body.appendChild(t); t.select();
        try { document.execCommand("copy"); done(); } catch (e) {}
        document.body.removeChild(t);
      }
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(done, fallback);
      } else { fallback(); }
    });
  });
})();
"""

BRAND_MARK = ('<svg width="28" height="28" viewBox="0 0 64 64" aria-hidden="true" focusable="false">'
              '<rect width="64" height="64" rx="14" fill="#0F172A"/>'
              '<rect x="1" y="1" width="62" height="62" rx="13" fill="none" stroke="#2563EB" stroke-opacity=".7" stroke-width="2"/>'
              '<path d="M18 16v32h14" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>'
              '<path d="M42 28v20" stroke="#fff" stroke-width="6" stroke-linecap="round"/>'
              '<circle cx="42" cy="17" r="4.5" fill="#2563EB"/></svg>')

FAVICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
           '<rect width="64" height="64" rx="14" fill="#090D16"/>'
           '<rect x="1.5" y="1.5" width="61" height="61" rx="12.5" fill="none" stroke="#2563EB" stroke-width="3"/>'
           '<path d="M18 16v32h14" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>'
           '<path d="M42 28v20" stroke="#fff" stroke-width="6" stroke-linecap="round"/>'
           '<circle cx="42" cy="17" r="4.5" fill="#2563EB"/></svg>')


def asset_hash(s):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:10]


CSS_V = asset_hash(CSS)
JS_V = asset_hash(JS)

FONTS = ("https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700"
         "&family=JetBrains+Mono:wght@400;500;600&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap")

NAV = [("Scoreboard", "/#scoreboard", "/"), ("Escape Hub", "/escape/", "/escape/"),
       ("Exit Audits", "/audit/", "/audit/"), ("Migration Pros", "/pros/", "/pros/"), ("Methodology", "/methodology/", "/methodology/"),
       ("About", "/about/", "/about/")]

ICON_MENU = ('<svg class="i-m" viewBox="0 0 20 20" aria-hidden="true"><path d="M3 6h14M3 10h14M3 14h14" '
             'stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>')
ICON_X = ('<svg class="i-x" viewBox="0 0 20 20" aria-hidden="true"><path d="M5 5l10 10M15 5L5 15" '
          'stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>')
ICON_SEARCH = ('<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.8" fill="none" stroke="currentColor" '
               'stroke-width="1.6"/><path d="M10.6 10.6L14 14" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>')
ICON_CHEV = ('<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5l3 3 3-3" fill="none" stroke="currentColor" '
             'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>')


# ----------------------------------------------------------------- layout

def ticker():
    items = []
    for slug in GUIDE_ORDER:
        b, g = BY_SLUG[slug], GUIDES[slug]
        if days_until(g["deadline"]) >= 0:
            items.append(f'<a href="/escape/{slug}/">{esc(short_name(b))} {esc(fmt_date(g["deadline"], short=True))} '
                         f'<b>({countdown(g["deadline"])})</b></a>')
        else:
            items.append(f'<a class="closed" href="/escape/{slug}/">{esc(short_name(b))} <b>(Shut Down)</b></a>')
    return ('<div class="ticker" role="region" aria-label="Shutdown Watch"><div class="wrap">'
            '<span class="flag"><i class="pulse" aria-hidden="true"></i>Shutdown Watch</span>' + "".join(items)
            + '<a class="all" href="/escape/">All deadlines</a></div></div>')


def header(active):
    links = []
    for name, href, key in NAV:
        cur = ' aria-current="page"' if key == active else ""
        links.append(f'<li><a href="{href}"{cur}>{esc(name)}</a></li>')
    return ('<header class="hdr"><div class="wrap hdr-in">'
            f'<a class="brand" href="/" aria-label="LockInIndex home">{BRAND_MARK}<span class="wm">LockIn<b>Index</b></span></a>'
            '<nav id="site-nav" class="nav" aria-label="Primary"><ul>' + "".join(links) + "</ul>"
            '<a class="btn btn-primary btn-sm nav-cta" href="/escape/#triage">Run Exit Triage</a></nav>'
            '<button type="button" class="nav-toggle" aria-expanded="false" aria-controls="site-nav" aria-label="Open menu">'
            f'{ICON_MENU}{ICON_X}</button>'
            "</div></header>")


def footer():
    return f"""<footer class="foot"><div class="wrap">
<div class="cols">
<div><a class="brand" href="/">{BRAND_MARK}<span class="wm">LockIn<b>Index</b></span></a>
<p>Ownership grades and exit plans for {len(BUILDERS)} AI website and app builders, scored with enterprise IT carve-out methodology.</p>
<p>{esc(DESK)} &#183; <a href="mailto:{EMAIL}">{EMAIL}</a></p></div>
<div><b>Index</b><ul><li><a href="/#scoreboard">Scoreboard</a></li><li><a href="/methodology/">Methodology</a></li><li><a href="/data/builders.json">Dataset (JSON)</a></li></ul></div>
<div><b>Escape</b><ul><li><a href="/escape/">Escape Hub</a></li><li><a href="/escape/rocket-new/">Rocket.new</a></li><li><a href="/escape/anything/">Anything</a></li><li><a href="/escape/mocha/">Mocha</a></li></ul></div>
<div><b>Desk</b><ul><li><a href="/audit/">Exit Audits</a></li><li><a href="/pros/">Migration Pros</a></li><li><a href="/pros/get-listed/">Get listed</a></li><li><a href="/about/">About</a></li></ul></div>
</div>
<div class="legal"><p>Grades are editorial opinion based on each platform's public documentation and official notices as of the verified date on every report card, re-verified twice monthly. Confirm current export options with the vendor before migrating. Grades are never sold; Migration Pro listings are paid placements and do not affect grades. Product names belong to their owners; LockInIndex is not affiliated with any graded platform. Corrections: <a href="mailto:{EMAIL}">{EMAIL}</a>.</p><p>&copy; 2026 {esc(PUBLISHER)}.</p></div>
</div></footer>"""


def page(path, title, desc, body, ld, active=None, og_type="website"):
    url = SITE + path
    lds = "".join(jsonld(x) for x in ld)
    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{url}">
<meta name="robots" content="index,follow,max-image-preview:large">
<meta name="theme-color" content="#090D16">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{url}">
<meta name="twitter:card" content="summary">
<meta name="author" content="{esc(SITE_NAME)}">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{FONTS.replace('&', '&amp;')}">
<link rel="stylesheet" href="/assets/site.css?v={CSS_V}">
<link rel="alternate" type="text/plain" title="LLM summary" href="/llms.txt">
{lds}
<script async src="https://www.googletagmanager.com/gtag/js?id=G-RV4Q6BX3WY"></script>
<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}gtag('js',new Date());gtag('config','G-RV4Q6BX3WY');</script>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
{ticker()}
{header(active)}
<main id="main">
{body}
</main>
{footer()}
<script src="/assets/app.js?v={JS_V}" defer></script>
</body>
</html>
"""
    return doc


def write(path, content, sitemap=True):
    rel = path.strip("/")
    out = DIST / rel / "index.html" if rel else DIST / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    PAGES.append((path, sitemap))


def phero(crumb_items, eyebrow, h1, lead="", extra=""):
    c = crumbs(crumb_items) if crumb_items else ""
    ld = f'<p class="lead">{lead}</p>' if lead else ""
    return (f'<div class="band"><div class="wrap phero">{c}<p class="eyebrow">{eyebrow}</p>'
            f'<h1>{h1}</h1>{ld}{extra}</div></div>')


def telemetry(items):
    cells = "".join(f'<div><span class="k">{esc(k)}</span><span class="v{(" " + cls) if cls else ""}">{v}</span></div>'
                    for k, v, cls in items)
    return f'<div class="telemetry">{cells}</div>'


# ----------------------------------------------------------------- shared blocks

def rubric_mini(b):
    cells = []
    for key, label, mx, _ in RUBRIC:
        r = b["rubric"][key]
        cells.append(
            f'<div><div class="top"><span>{esc(label)}</span><b>{r["score"]}/{r["max"]}</b></div>'
            f'{meter(r["score"], r["max"])}<em>{esc(r["label"])}</em></div>')
    return '<div class="rb-mini">' + "".join(cells) + "</div>"


def seg_legend():
    order = '<em>/</em>'.join(f"<span>{esc(RUBRIC_SHORT[k])}</span>" for k, *_ in RUBRIC)
    return ('<div class="legend" aria-label="Rubric bar legend"><span class="order">Rubric bar: ' + order + "</span>"
            '<span class="keys"><span class="key"><i class="s-ok"></i>&#8805;85% open</span>'
            '<span class="key"><i class="s-warn"></i>50 to 84% caution</span>'
            '<span class="key"><i class="s-bad"></i>&lt;50% trapped</span></span></div>')


def scoreboard():
    ordered = risk_order()
    risk_rank = {b["slug"]: i for i, b in enumerate(ordered)}
    counts = {g: sum(1 for b in BUILDERS if GROUP_OF[b["category"]] == g) for g, _ in GROUPS[1:]}
    chips = [f'<button type="button" class="chip" data-group="all" aria-pressed="true">All <span class="n">{len(BUILDERS)}</span></button>']
    for g, label in GROUPS[1:]:
        alert = " alert" if g == "shutdown" else ""
        dot = '<i class="pulse" aria-hidden="true"></i>' if g == "shutdown" else ""
        chips.append(f'<button type="button" class="chip{alert}" data-group="{g}" aria-pressed="false">{dot}{esc(label)} '
                     f'<span class="n">({counts[g]})</span></button>')
    rows = []
    for b in ordered:
        search = " ".join([b["name"], b["verdict"], b["summary"], b["category"], b["grade"], b["status"]]).lower()
        shut = " shut" if is_shutdown(b) else ""
        guide = (f'<a href="/escape/{b["slug"]}/">Shutdown escape guide</a>' if b["slug"] in GUIDES else "")
        dest = DESTS[b["recommended_exit"]]
        rows.append(f"""<li class="sb-row{shut}" data-name="{esc(b['name'].lower())}" data-score="{b['score']}" data-risk="{risk_rank[b['slug']]}" data-group="{GROUP_OF[b['category']]}" data-search="{esc(search)}">
<div class="sb-main">
<div class="sb-id">{mark_svg(b)}<div class="sb-idt"><span class="sb-name">{esc(b['name'])}</span><span class="sb-tags">{status_badge(b) if is_shutdown(b) else '<span class="catpill">' + esc(b['category']) + '</span>'}</span></div></div>
<div class="sb-rub">{seg_bar(b)}</div>
<div class="sb-grade">{grade_badge(b['grade'])}</div>
<div class="sb-score">{b['score']}<small>/100</small></div>
<div class="sb-exp"><span class="exp e-{diff_tone(b['export_difficulty'])}">{esc(b['export_difficulty'])}</span></div>
<div class="sb-act"><button type="button" class="sb-inspect" aria-expanded="false" aria-controls="rb-{b['slug']}"><span class="lab">Inspect Rubric</span>{ICON_CHEV}</button><a class="sb-rc" href="/builders/{b['slug']}/">Report Card<span class="sb-rc-full"> &#8594;</span></a></div>
</div>
<div class="sb-detail" id="rb-{b['slug']}" hidden>
<p class="verdict">{esc(b['verdict'])}</p>
{rubric_mini(b)}
<div class="links"><a href="/builders/{b['slug']}/">Full report card</a>{guide}<a href="/escape/?b={b['slug']}#triage">60-second exit triage</a><span class="muted">Best exit: {esc(dest['name'])} ({esc(dest['grade'])})</span></div>
</div>
</li>""")
    return f"""<section class="sb-wrap" id="scoreboard" aria-labelledby="sb-title"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Lock-In Index &#183; Verified {esc(fmt_date(VERIFIED))}</p><h2 id="sb-title">Ownership Scoreboard</h2></div>
<p>Shutdowns and AI builders first. Open benchmarks sit last as the reference baseline.</p></div>
<div class="sb-tools">
<label class="search"><span class="vh">Search builders</span>{ICON_SEARCH}<input id="sb-q" class="input" type="search" placeholder="Search platforms or verdicts (try: password, GitHub)" autocomplete="off"></label>
<select id="sb-sort" class="select" aria-label="Sort builders">
<option value="risk" selected>AI &amp; Risk First</option>
<option value="low">Score: Low to High</option>
<option value="high">Score: High to Low</option>
<option value="alpha">Name A-Z</option>
</select>
</div>
<div class="chips" role="group" aria-label="Filter by category">{''.join(chips)}</div>
{seg_legend()}
<div class="sb">
<div class="sb-cols" aria-hidden="true"><span>Platform</span><span>Rubric</span><span>Grade</span><span>Score</span><span>Export</span><span></span></div>
<ol class="sb-list">
{''.join(rows)}
</ol>
<div class="sb-empty" hidden>No platform matches that search. Try a name, or a word like "export" or "GitHub".</div>
</div>
<div class="sb-foot"><span id="sb-count">Showing {len(BUILDERS)} of {len(BUILDERS)} platforms</span><span><a href="/methodology/">How grades are scored</a></span></div>
</div></section>"""


def pro_cta_box(b):
    sn = short_name(b)
    return f"""<div class="side-dark">
<p class="eyebrow">Senior carve-out desk</p>
<h3>Need a pro to move your {esc(sn)} app?</h3>
<p>One free triage request with your builder, deadline, and budget. Matched to a vetted senior engineer who handles {esc(sn)} exits and commits to a cutover plan.</p>
<div class="btn-row"><a class="btn btn-primary btn-block" href="/pros/?builder={b['slug']}#match">Match me with a Migration Pro</a>
<a class="btn btn-glass btn-block" href="/escape/?b={b['slug']}#triage">Run the 60-second triage</a></div>
</div>"""


def dest_box(b):
    d = DESTS[b["recommended_exit"]]
    return f"""<div class="card">
<p class="eyebrow">Move it yourself</p>
<h3>Recommended destination</h3>
<div class="dest-line">{grade_badge(d['grade'])}<b>{esc(d['name'])}</b></div>
<p>{esc(d['tagline'])}.</p>
{ext(d['url'], 'Go to ' + d['name'], 'btn btn-line btn-block')}
</div>"""


def sources_list(b):
    items = []
    for s in b["sources"]:
        host = s["url"].split("//", 1)[-1].split("/", 1)[0].replace("www.", "")
        items.append(f'<li>{ext(s["url"], s["title"])}<span class="host">{esc(host)}</span></li>')
    return '<ul class="sources">' + "".join(items) + "</ul>"


def keep_trap(b):
    keep = "".join(f"<li>{esc(x)}</li>" for x in b["what_you_keep"])
    trap = "".join(f"<li>{esc(x)}</li>" for x in b["what_stays_trapped"])
    return (f'<div class="kt"><div class="card keep"><h3>What You Keep</h3><ul>{keep}</ul></div>'
            f'<div class="card trap"><h3>What Stays Trapped</h3><ul>{trap}</ul></div></div>')


def steps_list(b):
    return '<ol class="steps">' + "".join(f"<li><span>{esc(s)}</span></li>" for s in b["escape_steps"]) + "</ol>"


def builder_options():
    opts = []
    for c in CATEGORIES:
        group = sorted([b for b in BUILDERS if b["category"] == c], key=lambda x: x["name"].lower())
        opts.append(f'<optgroup label="{esc(c)}">' + "".join(
            f'<option value="{b["slug"]}">{esc(b["name"])}</option>' for b in group) + "</optgroup>")
    return "".join(opts)


def watch_cards():
    cards = []
    for slug in GUIDE_ORDER:
        b, g = BY_SLUG[slug], GUIDES[slug]
        live = days_until(g["deadline"]) >= 0
        pill = (f'<span class="cdpill light">{countdown(g["deadline"])} left</span>' if live
                else '<span class="cdpill closed">Shut Down</span>')
        cards.append(f"""<article class="card wcard{'' if live else ' closed'}">
<div class="row">{mark_svg(b)}<h3>{esc(short_name(b))}</h3>{grade_badge(b['grade'])}</div>
<div class="when">{esc(fmt_date(g['deadline']))}<small>{esc(g['event'])}</small></div>
<div>{pill}</div>
<p>{esc(b['summary'])}</p>
<a class="go" href="/escape/{slug}/">{esc(short_name(b))} escape guide &#8594;</a>
</article>""")
    return '<div class="watch-cards">' + "".join(cards) + "</div>"


def diagram_card():
    return (f'<div class="card diagram-wrap">{exit_diagram()}'
            '<div class="diagram-cap"><span>Same separation sequence used in enterprise IT divestitures</span>'
            '<span>Locked runtime &#8594; audited carve-out &#8594; owned stack</span></div></div>')


def df_count():
    return sum(1 for b in BUILDERS if b["grade"] in ("D", "F"))


# ----------------------------------------------------------------- pages

def build_home():
    n = len(BUILDERS)
    shut = [b for b in BUILDERS if is_shutdown(b)]
    df = df_count()
    watch = []
    for slug in GUIDE_ORDER:
        b, g = BY_SLUG[slug], GUIDES[slug]
        live = days_until(g["deadline"]) >= 0
        pill = (f'<span class="cdpill">{countdown(g["deadline"])}</span>' if live
                else '<span class="cdpill closed">Shut Down</span>')
        watch.append(f'<a class="glass" href="/escape/{slug}/">{mark_svg(b)}<span class="t"><b>{esc(short_name(b))}</b>'
                     f'<span>{esc(g["event"])} {esc(fmt_date(g["deadline"]))}</span></span>{pill}</a>')
    hero = f"""<div class="band"><div class="wrap hero"><div class="hero-grid">
<div>
<p class="pillbadge"><span>Enterprise IT carve-out rubric</span><span class="bar" aria-hidden="true"></span><span>{n} platforms audited</span></p>
<h1>Know what you actually own before your AI builder locks you in or shuts down.</h1>
<p class="lead">Every platform is graded the way an M&amp;A IT divestiture separates a business unit: who holds the source code, the data, the identity layer, the DNS, and the contract exit terms. <b>{df} of {n} earn a D or F. {len(shut)} are shutting down or already gone.</b></p>
<div class="btn-row"><a class="btn btn-primary" href="/escape/#triage">Run 60-Second Exit Triage <span class="arr" aria-hidden="true">&#8594;</span></a><a class="btn btn-glass" href="/escape/">View Shutdown Watch</a></div>
<div class="stats3">
<div><b>{n}</b><span>Platforms verified</span></div>
<div><b>{len(RUBRIC)}-pt</b><span>Ownership rubric</span></div>
<div><b class="red">{len(shut)}</b><span>Active shutdowns</span></div>
</div>
</div>
<div>
<figure class="glass chart-card"><div class="chart-head"><h2>Lock-In Spectrum</h2><span>{n} platforms &#183; {esc(fmt_date(VERIFIED))}</span></div>
{spectrum_svg()}
</figure>
<div class="watch">{''.join(watch)}</div>
</div>
</div></div></div>"""

    dests = []
    for key, d in DESTS.items():
        if not d["grade"].startswith("A"):
            continue
        dests.append(f'<a class="card" href="{esc(d["url"])}" target="_blank" rel="noopener"><span class="row"><b>{esc(d["name"])}</b>{grade_badge(d["grade"])}</span><span class="t">{esc(d["tagline"])}</span></a>')
    dest_sec = f"""<section id="destinations" class="sec"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Target state</p><h2>A-rated stacks to land on</h2></div><p>The recommended exits on every report card. Each one keeps code, data, and DNS in your name.</p></div>
<div class="dests">{''.join(dests)}</div>
</div></section>"""

    weights = "".join(
        f'<tr><td data-l="Category"><b>{esc(lab)}</b></td><td class="num" data-l="Points">{mx}</td><td class="muted" data-l="Check">{esc(q)}</td></tr>'
        for _, lab, mx, q in RUBRIC)
    method = f"""<section class="sec"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Rubric</p><h2>Six separation tests, 100 points</h2></div><p><a href="/methodology/">Full methodology &#8594;</a></p></div>
<div class="card tbl-card"><table class="tbl stack"><thead><tr><th>Category</th><th class="num">Points</th><th>What we check</th></tr></thead><tbody>{weights}</tbody></table></div>
</div></section>"""

    body = hero + scoreboard() + dest_sec + audit_cta_section(
        "Independent platform lock-in diligence for your app: ToS and IP ownership check, trapped-data inventory, "
        "and a Day 1 cutover plan. Delivered by email in 24 or 48 hours, no calls.") + method
    desc = (f"Independent ownership grades for {n} AI website and app builders: code export, database, auth, DNS, "
            "self-hosting, and cancellation. Shutdown deadlines for Rocket.new, Anything, and Mocha.")
    ld = [
        {"@context": "https://schema.org", "@type": "WebSite", "name": SITE_NAME, "url": SITE + "/",
         "description": desc, "inLanguage": "en", "publisher": publisher_ld()},
        {"@context": "https://schema.org", "@type": "Dataset",
         "name": "LockInIndex: Ownership Grades for AI Website and App Builders",
         "description": (f"Letter grades and 100-point ownership scores for {n} AI website and app builders, "
                         "scored on code export, database export, auth portability, domain and DNS control, "
                         "true self-hosting, and cancellation window, with exit steps and official sources."),
         "url": SITE + "/", "dateModified": VERIFIED, "isAccessibleForFree": True,
         "creator": publisher_ld(), "publisher": publisher_ld(),
         "keywords": ["vendor lock-in", "AI app builder", "no-code", "data portability", "platform shutdown"],
         "variableMeasured": [lab for _, lab, _, _ in RUBRIC] + ["Ownership Score", "Letter Grade"],
         "distribution": [{"@type": "DataDownload", "encodingFormat": "application/json",
                           "contentUrl": SITE + "/data/builders.json"}]},
    ]
    write("/", page("/", "LockInIndex: Ownership Grades and Exit Guides for AI App Builders", desc, body, ld, active="/"))


def build_builder(b):
    path = f"/builders/{b['slug']}/"
    sn = short_name(b)
    total = sum(b["rubric"][k]["score"] for k, *_ in RUBRIC)
    rub = []
    for key, label, mx, _ in RUBRIC:
        r = b["rubric"][key]
        rub.append(f"""<li><div class="cat">{esc(label)}<small>{mx} points</small></div>
<div class="bar"><div class="lab">{esc(r['label'])}</div>{meter(r['score'], r['max'])}</div>
<div class="pts">{r['score']}<small>/{r['max']}</small></div>
<p class="det">{esc(r['detail'])}</p></li>""")
    rub.append(f'<li class="total"><div class="cat">Ownership Score<small>sum of six categories</small></div>'
               f'<div class="bar">{meter(total, 100, tone(b["grade"]))}</div><div class="pts">{total}<small>/100</small></div></li>')

    alert = ""
    if b["slug"] in GUIDES:
        g = GUIDES[b["slug"]]
        left = (f' &#183; {countdown(g["deadline"])} left' if days_until(g["deadline"]) >= 0 else "")
        alert = (f'<div class="alertbar"><span class="mono">{esc(g["event"])}: {esc(fmt_date(g["deadline"]))}{left}</span>'
                 f'<a href="/escape/{b["slug"]}/">Open the {esc(sn)} escape guide &#8594;</a></div>')

    related = sorted([x for x in BUILDERS if x["category"] == b["category"] and x["slug"] != b["slug"]],
                     key=lambda x: -x["score"])
    rel_html = ""
    if related:
        rel_html = ('<div class="card"><p class="eyebrow">Also in ' + esc(b["category"]) + '</p><ul class="related">' + "".join(
            f'<li><a href="/builders/{x["slug"]}/">{mark_svg(x, 24)}<span>{esc(x["name"])}</span>{grade_badge(x["grade"])}<span class="s">{x["score"]}</span></a></li>'
            for x in related) + "</ul></div>")

    faqs = [
        (f"What is {sn}'s ownership grade?",
         f"{b['grade']} with an Ownership Score of {b['score']}/100, verified {fmt_date(b['verified_date'])}. {b['verdict']}"),
        (f"Can I export my code from {sn}?",
         f"{b['rubric']['code_export']['label']}: {b['rubric']['code_export']['detail']}"),
        (f"Can I export my database from {sn}?",
         f"{b['rubric']['database_export']['label']}: {b['rubric']['database_export']['detail']}"),
        (f"What stays trapped if I leave {sn}?", " ".join(x.rstrip(".") + "." for x in b["what_stays_trapped"])),
        (f"How do I move my site off {sn}?",
         " ".join(f"Step {i}: {s}" for i, s in enumerate(b["escape_steps"], 1))),
    ]
    if b["shutdown_date"]:
        faqs.insert(1, (f"When does {sn} shut down?", b["summary"]))
    faq_html = "".join(f"<details><summary>{esc(q)}</summary><p>{esc(a)}</p></details>" for q, a in faqs)
    seglab = "".join(f"<span>{esc(RUBRIC_SHORT[k])}</span>" for k, *_ in RUBRIC)

    hero = f"""<div class="band"><div class="wrap phero">
{crumbs([('Scoreboard', '/'), (b['category'], '/#scoreboard'), (sn, path)])}
<div class="rc-hero">
<div>
<div class="rc-id">{mark_svg(b, 52)}<div class="tags">{'' if is_shutdown(b) else '<span class="catpill">' + esc(b['category']) + '</span>'}{status_badge(b, always=True)}</div></div>
<p class="eyebrow">Ownership Report Card</p>
<h1>{esc(b['name'])}</h1>
<p class="verdict">{esc(b['verdict'])}</p>
{alert}
</div>
<div class="glass scorebox" aria-label="Grade {esc(b['grade'])}, {b['score']} out of 100">
<div class="top">{grade_badge(b['grade'], 'grade-lg')}<div><span class="lbl">Ownership Score</span><div class="sc">{b['score']}<small>/100</small></div></div></div>
{seg_bar(b, big=True)}
<div class="seglab" aria-hidden="true">{seglab}</div>
<dl><dt>Export difficulty</dt><dd>{esc(b['export_difficulty'])}</dd><dt>Status</dt><dd>{esc(b['status'].title())}</dd><dt>Verified</dt><dd><time datetime="{esc(b['verified_date'])}">{esc(b['verified_date'])}</time></dd></dl>
</div>
</div>
</div></div>"""

    body = f"""{hero}
<div class="wrap layout">
<div>
{keep_trap(b)}
<div class="card card-pad"><div class="card-h"><h2>6-Point Ownership Rubric</h2><p><a href="/methodology/">How it is scored</a></p></div>
<ol class="rubric">{''.join(rub)}</ol></div>
<div class="card card-pad"><div class="card-h"><h2>Escape checklist</h2><p>Run in order</p></div>{steps_list(b)}</div>
<div class="card card-pad"><div class="card-h"><h2>Verified official sources</h2><p class="mono">Checked {esc(b['verified_date'])}</p></div>{sources_list(b)}</div>
<div class="card card-pad faq"><div class="card-h"><h2>{esc(sn)} ownership questions</h2></div>{faq_html}</div>
{audit_cta(f"For {esc(sn)} apps: ToS and IP ownership check, trapped-data inventory, and a Day 1 DNS, auth, and database cutover plan, delivered async. Buying or selling one? The Blueprint covers Acquire.com and Flippa diligence.")}
</div>
<aside>
{pro_cta_box(b)}
{dest_box(b)}
{rel_html}
</aside>
</div>"""
    title = f"{sn} Lock-In Grade: {b['grade']} ({b['score']}/100) and Exit Guide | LockInIndex"
    desc = f"{sn} ownership grade {b['grade']} ({b['score']}/100). {b['summary']} What you keep, what stays trapped, and how to leave."
    if len(desc) > 300:
        desc = desc[:297].rsplit(" ", 1)[0] + "..."
    ld = [
        {"@context": "https://schema.org", "@type": "Article",
         "headline": f"{sn} Lock-In Grade: {b['grade']} ({b['score']}/100)",
         "description": b["verdict"], "datePublished": b["verified_date"], "dateModified": b["verified_date"],
         "author": author_ld(), "publisher": publisher_ld(), "mainEntityOfPage": SITE + path,
         "about": {"@type": "SoftwareApplication", "name": b["name"], "applicationCategory": b["category"]},
         "citation": [s["url"] for s in b["sources"]]},
        {"@context": "https://schema.org", "@type": "FAQPage",
         "mainEntity": [{"@type": "Question", "name": q,
                         "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faqs]},
        breadcrumb_ld([("Index", "/"), (sn, path)]),
    ]
    write(path, page(path, title, desc, body, ld, og_type="article"))


PLAYBOOKS = [
    ("Workstream 01", "Source of record", [
        "Push every export to a private GitHub repo you own before touching anything else.",
        "Tag the last known-good build so a rollback target exists.",
        "Inventory proprietary SDK calls and platform-only components that need replacement.",
    ]),
    ("Workstream 02", "Data and identity separation", [
        "Take a full SQL or CSV dump of every table plus uploaded files, then verify row counts.",
        "Confirm whether password hashes export. If not, plan a forced reset with user comms.",
        "Re-register OAuth apps, API keys, and webhooks under accounts you control.",
    ]),
    ("Workstream 03", "Cutover and Day 1", [
        "Lower DNS TTL 48 hours ahead, then repoint records during a quiet window.",
        "Run old and new stacks in parallel until logins, payments, and email are confirmed.",
        "Keep the source platform account open until the cutover is signed off.",
    ]),
]


def build_escape_hub():
    path = "/escape/"
    rows = [
        ("rocket-new", "Full shutdown: accounts, projects, data, hosted sites", "2026-12-31"),
        ("anything", "Hosting ends, custom domains go offline", "2027-01-04"),
        ("anything", "Unexported projects permanently deleted", "2027-03-04"),
        ("mocha", "Shut down: hosted auth, databases, backends terminated", "2026-08-01"),
    ]
    trs = []
    for slug, ev, iso in rows:
        b = BY_SLUG[slug]
        past = days_until(iso) < 0
        left = '<span class="muted">Closed</span>' if past else countdown(iso)
        trs.append(f'<tr class="{"past" if past else ""}"><td data-l="Platform"><a href="/builders/{slug}/"><b>{esc(short_name(b))}</b></a></td>'
                   f'<td data-l="Event">{esc(ev)}</td><td class="date" data-l="Date">{esc(fmt_date(iso))}</td><td class="num" data-l="Left">{left}</td>'
                   f'<td data-l="Guide"><a href="/escape/{slug}/">Escape guide</a></td></tr>')

    pb = "".join(f'<div class="card"><p class="eyebrow">{esc(k)}</p><h3>{esc(t)}</h3><ul>'
                 + "".join(f"<li>{esc(x)}</li>" for x in items) + "</ul></div>" for k, t, items in PLAYBOOKS)
    nxt = min((GUIDES[s]["deadline"] for s in GUIDE_ORDER if days_until(GUIDES[s]["deadline"]) >= 0))
    tel = telemetry([("Next deadline", esc(fmt_date(nxt)), "red"), ("Days left", countdown(nxt), "red"),
                     ("On Shutdown Watch", str(len(GUIDE_ORDER)), ""), ("Platforms in triage", str(len(BUILDERS)), "")])
    hero = phero([("Scoreboard", "/"), ("Escape Hub", path)], f"Escape Hub &#183; Verified {esc(fmt_date(VERIFIED))}",
                 "Get your app out before the deadline.",
                 f"Two AI builders shut off hosting in the next {days_until('2027-01-04')} days. Pick your platform for the trapped-data warning, the first three exit steps, and an A-rated place to land.",
                 '<div class="btn-row"><a class="btn btn-primary" href="#triage">Start the triage &#8594;</a><a class="btn btn-glass" href="/pros/#match">Hand it to a Migration Pro</a></div>' + tel)

    body = f"""{hero}
<section class="sec tight" id="shutdown-watch"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Shutdown Watch</p><h2>Active shutdowns</h2></div><p>Days left update live in your browser.</p></div>
{watch_cards()}
</div></section>
<section class="sec tight" id="triage"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Exit triage</p><h2>60-Second Exit Triage</h2></div><p>All {len(BUILDERS)} graded platforms. Grade, trapped assets, first three steps, and a landing zone.</p></div>
<div class="card triage" id="triage-tool">
<div class="tri-in"><label for="tri-pick">Which platform is your app on?</label>
<select id="tri-pick" class="select"><option value="">Choose a platform</option>{builder_options()}</select></div>
<div id="tri-empty" class="tri-empty">Pick a platform to see its grade, what stays trapped, and the first three steps out.</div>
<div id="tri-out" class="tri-out" hidden aria-live="polite"></div>
</div>
</div></section>
{audit_cta_section(f"Racing the {esc(short_name(BY_SLUG['rocket-new']))} or {esc(short_name(BY_SLUG['anything']))} deadline? Get the trapped-data inventory and Day 1 separation checklist in writing, delivered async in 24 hours.")}
<section class="sec tight" id="architecture"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Exit architecture</p><h2>How a carve-out actually runs</h2></div><p>Every migration follows the same three stages, whether it is a business unit leaving a parent company or an app leaving a builder.</p></div>
{diagram_card()}
</div></section>
<section class="sec tight" id="playbooks"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Migration playbooks</p><h2>The three workstreams</h2></div></div>
<div class="playbooks">{pb}</div>
</div></section>
<section class="sec tight" id="deadlines"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Ledger</p><h2>Every shutdown date</h2></div></div>
<div class="card tbl-card"><table class="tbl stack"><thead><tr><th>Platform</th><th>What happens</th><th>Date</th><th class="num">Left</th><th>Guide</th></tr></thead><tbody>{''.join(trs)}</tbody></table></div>
<div class="btn-row" style="margin-top:18px"><a class="btn btn-primary" href="/pros/#match">Match me with a Migration Pro</a><a class="btn btn-line" href="/#scoreboard">Compare all grades</a></div>
</div></section>
{data_script('lii-builders', [builder_payload(b) for b in BUILDERS])}"""
    desc = ("Shutdown deadlines for Rocket.new (Dec 31, 2026), Anything (Jan 4 and Mar 4, 2027), and Mocha, plus a "
            "60-second exit triage for 25 AI app and website builders.")
    ld = [webpage_ld(path, "Emergency Escape: AI Builder Shutdown Deadlines and Exit Triage", desc),
          breadcrumb_ld([("Index", "/"), ("Emergency Escape", path)])]
    write(path, page(path, "Emergency Escape: AI Builder Shutdown Deadlines and Exit Triage | LockInIndex",
                     desc, body, ld, active="/escape/"))


def build_guide(slug):
    b, g = BY_SLUG[slug], GUIDES[slug]
    sn = short_name(b)
    path = f"/escape/{slug}/"
    tl = []
    for iso, ev in g["timeline"]:
        hot = "hot" if days_until(iso) >= 0 else ""
        status = f' &#183; {countdown(iso)} left' if days_until(iso) >= 0 else " &#183; passed"
        tl.append(f'<li class="{hot}"><span class="d">{esc(fmt_date(iso))}{status}</span>{esc(ev)}</li>')

    future = [(iso, ev) for iso, ev in g["timeline"] if days_until(iso) >= 0]
    if future:
        nxt = future[0][0]
        cells = [("Next deadline", esc(fmt_date(nxt)), "red"), ("Days left", countdown(nxt), "red")]
    else:
        cells = [("Shut down", esc(fmt_date(g["deadline"])), "red")]
    cells += [("Ownership grade", f'{esc(b["grade"])} &#183; {b["score"]}/100', ""), ("Status", esc(b["status"]), "sm")]

    extra = ""
    if slug == "mocha":
        extra = f"""<div class="alertbar"><span>Moved your Mocha app to Anything? Anything hosting ends {esc(fmt_date('2027-01-04'))} ({countdown('2027-01-04')} left) and unexported projects are deleted {esc(fmt_date('2027-03-04'))}.</span><a href="/escape/anything/">Open the Anything escape guide &#8594;</a></div>"""

    hero = phero([("Scoreboard", "/"), ("Escape Hub", "/escape/"), (sn, path)],
                 f"Shutdown escape guide &#183; Verified {esc(fmt_date(b['verified_date']))}",
                 esc(g["h1"]), esc(b["verdict"]), telemetry(cells) + extra)

    others = "".join(f'<li><a href="/escape/{s}/">{mark_svg(BY_SLUG[s], 24)}<span>{esc(short_name(BY_SLUG[s]))}</span><span></span><span class="s">{esc(fmt_date(GUIDES[s]["deadline"]))}</span></a></li>'
                     for s in GUIDE_ORDER if s != slug)
    body = f"""{hero}
<div class="wrap layout">
<div>
<div class="card card-pad"><div class="card-h"><h2>Priority backup steps</h2><p>Do these in order</p></div>{steps_list(b)}</div>
<div class="card card-pad"><div class="card-h"><h2>Shutdown timeline</h2></div><ol class="timeline">{''.join(tl)}</ol></div>
<div style="margin-top:18px">{keep_trap(b)}</div>
<div class="card card-pad"><div class="card-h"><h2>Sources</h2><p class="mono">Checked {esc(b['verified_date'])}</p></div>{sources_list(b)}
<p class="small" style="margin:14px 0 0"><a href="/builders/{slug}/">Full {esc(sn)} report card with the 6-point rubric &#8594;</a></p></div>
</div>
<aside>
<div class="side-dark">
<p class="eyebrow">Senior rescue desk</p>
<h3>Out of time? Hand the cutover to a pro.</h3>
<p>Send your project URL, deadline, and budget in one free triage request. Matched to a vetted senior engineer who handles {esc(sn)} exits.</p>
<div class="btn-row"><a class="btn btn-primary btn-block" href="/pros/?builder={slug}#match">Match me with a Migration Pro</a></div>
</div>
{dest_box(b)}
<div class="card"><p class="eyebrow">Other shutdowns</p><ul class="related">{others}</ul></div>
</aside>
</div>"""
    title = f"{sn} Shutdown: {g['event']} {fmt_date(g['deadline'])}. Export and Escape Guide | LockInIndex"
    desc = f"{b['summary']} Priority backup steps, full timeline, sources, and Migration Pro help."
    ld = [{"@context": "https://schema.org", "@type": "Article", "headline": g["h1"], "description": b["verdict"],
           "datePublished": b["verified_date"], "dateModified": b["verified_date"], "author": author_ld(),
           "publisher": publisher_ld(), "mainEntityOfPage": SITE + path,
           "citation": [s["url"] for s in b["sources"]]},
          {"@context": "https://schema.org", "@type": "HowTo", "name": f"How to export your app from {sn}",
           "step": [{"@type": "HowToStep", "position": i, "text": s} for i, s in enumerate(b["escape_steps"], 1)]},
          breadcrumb_ld([("Index", "/"), ("Emergency Escape", "/escape/"), (sn, path)])]
    write(path, page(path, title, desc, body, ld, active="/escape/", og_type="article"))


DESK_STANDARDS = [
    ("Vetted senior engineers", "Listed pros show real migration work on the stacks they claim: a case, a public repo, or a client reference. No generalist marketplaces."),
    ("Clear SLA commitments", "Every listing states a first-response window and a written cutover plan before any work starts. Scope, timeline, and rollback are agreed up front."),
    ("Day 1 cutover readiness", "The goal is a stack you own on Day 1: code in your GitHub, data in your database, DNS in your registrar. Not cheapest, best."),
]


def build_pros():
    path = "/pros/"
    founding = STRIPE["founding_pro_monthly"]
    desk = "".join(f'<div class="card"><span class="k">Standard {i:02d}</span><h3>{esc(t)}</h3><p>{esc(d)}</p></div>'
                   for i, (t, d) in enumerate(DESK_STANDARDS, 1))
    hero = phero([("Scoreboard", "/"), ("Migration Pros", path)], "Migration Pros &#183; Senior carve-out desk",
                 "Senior engineers who move your app off a closing or locked-in builder.",
                 "Tell us the platform, the deadline, and the budget. One free triage request, matched to a vetted senior engineer with a written cutover plan and a clear SLA.",
                 '<div class="btn-row"><a class="btn btn-primary" href="#match">Request free triage &#8594;</a><a class="btn btn-glass" href="/pros/get-listed/">I rescue apps: get listed</a></div>')
    body = f"""{hero}
<section class="sec tight"><div class="wrap">
<div class="desk">{desk}</div>
</div></section>
<section class="sec tight" id="match"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Free exit triage</p><h2>Match me with a Migration Pro</h2></div><p>Builds a pre-filled email to {EMAIL} plus a copyable summary, so the request is never lost.</p></div>
<form id="intake" class="card form" novalidate>
<div class="form-grid">
<div class="field"><label for="in-builder">Current builder</label>
<select id="in-builder" name="builder"><option value="">Not sure / other</option>{builder_options()}</select></div>
<div class="field"><label for="in-url">Project URL</label>
<input id="in-url" name="url" type="text" inputmode="url" placeholder="myapp.com or the builder share link" autocomplete="url"></div>
<div class="field"><label for="in-deadline">Target deadline</label>
<input id="in-deadline" name="deadline" type="date"></div>
<div class="field"><label for="in-budget">Budget range</label>
<select id="in-budget" name="budget"><option value="">Choose a range</option><option>Under $500</option><option>$500 to $2,000</option><option>$2,000 to $5,000</option><option>$5,000 to $15,000</option><option>$15,000 and up</option><option>Not sure yet</option></select></div>
<div class="field full"><label for="in-email">Your email (for the reply)</label>
<input id="in-email" name="email" type="email" placeholder="you@company.com" autocomplete="email"></div>
<div class="field full"><label for="in-notes">Notes</label>
<textarea id="in-notes" name="notes" placeholder="What the app does, how many users, what has to keep working (logins, payments, domain), and anything already exported."></textarea>
<span class="hint">Do not include passwords or API keys.</span></div>
</div>
<div class="btn-row"><button class="btn btn-primary" type="submit">Build my triage request</button></div>
<div id="req-out" class="req-out" hidden>
<p class="eyebrow">Your request summary</p>
<p>Your email app should open with this filled in. If it did not, copy the summary and send it to <a href="mailto:{EMAIL}">{EMAIL}</a>.</p>
<textarea id="req-text" class="codebox" readonly aria-label="Request summary"></textarea>
<div class="btn-row" style="margin-top:12px"><button type="button" class="btn btn-dark" data-copy="req-text">Copy Request Summary</button><a id="req-mail" class="btn btn-line" href="mailto:{EMAIL}">Open in email</a><span class="copied" aria-live="polite"></span></div>
</div>
</form>
</div></section>
<section class="sec tight"><div class="wrap">
<div class="card notice"><div class="seal">Cohort<b>10</b>seats</div>
<p><b>Founding cohort open.</b> The first 10 verified Migration Pros lock in {esc(founding['price'])} founding pricing. Listings publish only after verification, so there are no placeholder agencies here.</p>
<a class="btn btn-line" href="/pros/get-listed/">Get Listed</a></div>
</div></section>
<section class="sec tight"><div class="wrap">
<div class="band cta-band"><div><h2>Are you a developer or agency who rescues stuck apps?</h2>
<p>Rocket.new, Anything, and Mocha users need exits on hard deadlines. Founding pros lock in {esc(founding['price'])}.</p></div>
<a class="btn btn-primary" href="/pros/get-listed/">Get Listed &#8594;</a></div>
</div></section>
{data_script('lii-builders', [builder_payload(b) for b in BUILDERS])}"""
    desc = ("Free exit triage for apps stuck on Rocket.new, Anything, Bubble, Lovable, Replit, Base44, and 19 other "
            "builders. Matched to verified Migration Pros.")
    ld = [webpage_ld(path, "Migration Pros: Free Exit Triage for Stuck Apps", desc),
          breadcrumb_ld([("Index", "/"), ("Migration Pros", path)])]
    write(path, page(path, "Migration Pros: Free Exit Triage for Stuck AI Builder Apps | LockInIndex",
                     desc, body, ld, active="/pros/"))


def build_get_listed():
    path = "/pros/get-listed/"
    f, p = STRIPE["founding_pro_monthly"], STRIPE["featured_partner_monthly"]
    focus = ["rocket-new", "anything", "lovable", "replit", "base44", "bubble"]
    rows = []
    for s in focus:
        b = BY_SLUG[s]
        when = esc(fmt_date(b["shutdown_date"])) if b["shutdown_date"] else '<span class="muted">Ongoing</span>'
        rows.append(f'<tr><td data-l="Builder"><a href="/builders/{s}/"><b>{esc(short_name(b))}</b></a></td><td data-l="Grade">{grade_badge(b["grade"])}</td>'
                    f'<td data-l="Export"><span class="exp e-{diff_tone(b["export_difficulty"])}">{esc(b["export_difficulty"])}</span></td><td class="date" data-l="Deadline">{when}</td>'
                    f'<td data-l="The job">{esc(b["what_stays_trapped"][0])}</td></tr>')
    hard = sum(1 for b in BUILDERS if b["export_difficulty"] in ("Hard", "Very Hard", "Urgent", "Closed"))
    df = df_count()
    try:
        f_amt = int("".join(ch for ch in f["price"].split("/")[0] if ch.isdigit()))
    except ValueError:
        f_amt = 0
    tel = telemetry([("Platforms graded", str(len(BUILDERS)), ""), ("Graded D or F", str(df), ""),
                     ("Hard to export", str(hard), ""), ("Rocket.new closes in", countdown("2026-12-31"), "red")])
    hero = phero([("Scoreboard", "/"), ("Migration Pros", "/pros/"), ("Get Listed", path)],
                 "For senior engineers and carve-out agencies",
                 "Founders stuck on closing AI builders need a senior engineer to move their app. Be the one they hire.",
                 f"Rocket.new closes {esc(fmt_date('2026-12-31'))}. Anything hosting ends {esc(fmt_date('2027-01-04'))}. Lovable, Replit, Base44, and Bubble apps hit walls on auth, secrets, and missing source code. LockInIndex routes those founders to a vetted carve-out desk: senior engineers, clear SLAs, Day 1 cutover readiness.",
                 '<div class="btn-row"><a class="btn btn-primary" href="#pricing">See listing plans &#8594;</a><a class="btn btn-glass" href="#verification">How verification works</a></div>' + tel)
    body = f"""{hero}
<section class="sec tight" id="architecture"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">The work</p><h2>What a listed pro delivers</h2></div><p>The same three-stage separation used in enterprise IT divestitures, scoped to one app.</p></div>
{diagram_card()}
</div></section>
<section class="sec tight"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Demand</p><h2>Where the rescue work is</h2></div><p>Pulled from the current report cards.</p></div>
<div class="card tbl-card"><table class="tbl stack"><thead><tr><th>Builder</th><th>Grade</th><th>Export</th><th>Deadline</th><th>The job a founder cannot do alone</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<p class="small muted" style="margin-top:12px">The math: {esc(f['price'])} is ${f_amt * 12:,} a year. One rescued Rocket.new or Bubble project from your listing pays for it.</p>
</div></section>
<section class="sec tight" id="pricing"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Pricing</p><h2>Listing plans</h2></div><p>Monthly, billed securely by Stripe. Cancel any month.</p></div>
<div class="pricing">
<div class="card price">
<p class="eyebrow">Founding cohort &#183; first 10 pros</p>
<h3>{esc(f['label'])}</h3>
<div class="amt">{esc(f['price'].split('/')[0])}<small>/mo</small></div>
<p class="sub">Founding price locked while your listing stays active.</p>
<ul>
<li>Verified listing in the Migration Pros directory</li>
<li>Your supported builders, website, and booking link</li>
<li>Eligible for free triage requests that match your builders</li>
<li>Founding price locked in while your listing stays active</li>
</ul>
{ext(f['url'], 'Claim a founding listing', 'btn btn-dark btn-block')}
<p class="stripe">Secure checkout via Stripe</p>
</div>
<div class="card price feat">
<span class="ribbon">Most visibility</span>
<p class="eyebrow">Featured partner</p>
<h3>{esc(p['label'])}</h3>
<div class="amt">{esc(p['price'].split('/')[0])}<small>/mo</small></div>
<p class="sub">Top placement where deadline-driven founders look first.</p>
<ul>
<li>Everything in the Founding listing</li>
<li>Featured placement at the top of the Migration Pros directory</li>
<li>Featured on the shutdown escape guides for builders you support</li>
<li>First look at triage requests for your builders</li>
</ul>
{ext(p['url'], 'Become a Featured Rescue Partner', 'btn btn-primary btn-block')}
<p class="stripe">Secure checkout via Stripe</p>
</div>
</div>
</div></section>
<section class="sec tight" id="verification"><div class="wrap"><div class="cards2">
<div class="card card-pad"><div class="card-h"><h2>How verification works</h2></div>
<ol class="numlist">
<li><div><b>You send the basics</b><p>Company name, website, the builders you migrate off, and a booking URL.</p></div></li>
<li><div><b>We check the work</b><p>Your website is live, your booking link works, and you show senior-level experience with the stacks you list (a migration case, a public repo, or a client reference).</p></div></li>
<li><div><b>Builder match</b><p>You are listed only against builders you can actually move people off. No blanket "we do everything" listings.</p></div></li>
<li><div><b>Ongoing checks</b><p>Listings are reviewed with the twice-monthly grade re-verification. Dead links or complaints pause a listing.</p></div></li>
</ol></div>
<div class="card card-pad"><div class="card-h"><h2>What happens after checkout</h2></div>
<ol class="numlist">
<li><div><b>Stripe checkout</b><p>Pay securely through Stripe. You land on a confirmation page with next steps.</p></div></li>
<li><div><b>Email your listing details</b><p>Send company name, website, supported builders, and booking URL to <a href="mailto:{EMAIL}">{EMAIL}</a>.</p></div></li>
<li><div><b>Listing goes live within 24 hours</b><p>Once your details arrive and pass verification, your listing is published within 24 hours.</p></div></li>
<li><div><b>Requests arrive by email</b><p>Matching triage requests are forwarded to you. Cancel any month by emailing <a href="mailto:{EMAIL}">{EMAIL}</a>.</p></div></li>
</ol></div>
</div>
<p class="small muted" style="margin-top:16px">Listings never change any builder's grade. See the <a href="/methodology/#independence">editorial independence policy</a>.</p>
</div></section>"""
    desc = (f"Get listed as a verified Migration Pro. Rescue apps from Rocket.new, Anything, Lovable, Replit, Base44, "
            f"and Bubble. {f['label']} {f['price']}, {p['label']} {p['price']}.")
    ld = [webpage_ld(path, "Get Listed as a Migration Pro", desc),
          {"@context": "https://schema.org", "@type": "Service", "name": "LockInIndex Migration Pro Listing",
           "provider": publisher_ld(), "url": SITE + path,
           "offers": [
               {"@type": "Offer", "name": f["label"], "price": f["price"].split("/")[0].lstrip("$"),
                "priceCurrency": "USD", "url": f["url"]},
               {"@type": "Offer", "name": p["label"], "price": p["price"].split("/")[0].lstrip("$"),
                "priceCurrency": "USD", "url": p["url"]}]},
          breadcrumb_ld([("Index", "/"), ("Migration Pros", "/pros/"), ("Get Listed", path)])]
    write(path, page(path, "Get Listed: Migration Pro Directory for AI Builder Rescues | LockInIndex",
                     desc, body, ld, active="/pros/"))


def build_confirmed():
    path = "/pros/confirmed/"
    tmpl = ("Company name:\nWebsite:\nSupported builders (for example Rocket.new, Anything, Lovable, Replit, Base44, Bubble):\n"
            "Booking URL:\nPlan purchased:\nEmail used at checkout:")
    mail = ("mailto:" + EMAIL + "?subject=" + "Migration%20Pro%20listing%20details"
            + "&body=" + "".join(c if c.isalnum() else "%{:02X}".format(ord(c)) for c in tmpl))
    hero = phero([("Scoreboard", "/"), ("Migration Pros", "/pros/"), ("Confirmed", path)],
                 '<span style="color:#6EE7B7">&#9679;</span> Checkout complete',
                 "You are in. One email and your listing goes live.",
                 f"Send the four details below to {EMAIL}. Your listing is verified and published within 24 hours of that email.")
    body = f"""{hero}
<section class="sec tight"><div class="wrap narrow">
<div class="card card-pad">
<div class="card-h"><h2>Send these four details</h2></div>
<ol class="numlist">
<li><div><b>Company name</b><p>As you want it shown on the directory.</p></div></li>
<li><div><b>Website</b><p>Your live site or portfolio.</p></div></li>
<li><div><b>Supported builders</b><p>Which platforms you move apps off (Rocket.new, Anything, Lovable, Replit, Base44, Bubble, or any of the <a href="/#scoreboard">{len(BUILDERS)} graded builders</a>).</p></div></li>
<li><div><b>Booking URL</b><p>Where a founder can book a call or request a quote.</p></div></li>
</ol>
</div>
<div class="card card-pad" style="margin-top:18px">
<p class="eyebrow">Copy this template</p>
<textarea id="listing-tmpl" class="codebox" readonly style="min-height:150px" aria-label="Listing details template">{esc(tmpl)}</textarea>
<div class="btn-row" style="margin-top:12px"><a class="btn btn-primary" href="{esc(mail)}">Email {EMAIL}</a><button type="button" class="btn btn-line" data-copy="listing-tmpl">Copy template</button><span class="copied" aria-live="polite"></span></div>
</div>
<p class="small muted" style="margin-top:18px">Next: read <a href="/pros/get-listed/#pricing">what your plan includes</a> or see the <a href="/escape/">active shutdown deadlines</a> founders are racing.</p>
</div></section>"""
    desc = "Migration Pro checkout complete. Email your company name, website, supported builders, and booking URL to publish your listing."
    ld = [webpage_ld(path, "Migration Pro Checkout Confirmed", desc),
          breadcrumb_ld([("Index", "/"), ("Migration Pros", "/pros/"), ("Confirmed", path)])]
    write(path, noindex(page(path, "Listing Confirmed: Next Steps for Migration Pros | LockInIndex", desc, body, ld,
                             active="/pros/")), sitemap=False)


# ----------------------------------------------------------------- exit audits

CARVE = STRIPE["carve_out_report_once"]
BLUEPRINT = STRIPE["exit_blueprint_once"]
AUDIT_FIT = ["rocket-new", "anything", "bubble", "lovable", "replit", "webflow", "wix", "framer"]
DILIGENCE_FIT = ["bubble", "lovable", "replit", "webflow"]

SCOPE_TERMS = [
    "Deliverables are independent technical and operational informational assessments prepared for planning "
    "purposes only, not legal, financial, tax, or M&A transaction advice.",
    f"{SITE_NAME} makes no warranty or guarantee of migration outcomes, uptime, third-party platform "
    "behavior, or deal terms; platform terms and export capabilities can change without notice.",
    "All final legal, contract, and engineering execution decisions remain the sole responsibility of the buyer "
    "and their own counsel or developers.",
    "Total liability for any claim is strictly capped at the fee paid for the report or blueprint, and all sales "
    "are governed by these scope terms upon checkout.",
]


def price_amount(plan):
    """'$1,500 one-time' -> '1500'."""
    return "".join(ch for ch in plan["price"].split(" ")[0] if ch.isdigit())


def price_short(plan):
    return plan["price"].split(" ")[0]


def noindex(doc):
    return doc.replace('<meta name="robots" content="index,follow,max-image-preview:large">',
                       '<meta name="robots" content="noindex">')


def scope_terms():
    items = "".join(f"<li>{esc(x)}</li>" for x in SCOPE_TERMS)
    return (f'<aside class="scope-terms" id="scope-terms" aria-label="Scope and Terms"><div class="wrap">'
            f'<b>Scope &amp; Terms</b><ul>{items}</ul></div></aside>')


def audit_cta(sub, eyebrow="Written exit audit &#183; 100% async", tag="div"):
    return f"""<{tag} class="card audit-cta">
<div><p class="eyebrow">{eyebrow}</p>
<h2>Need a written Carve-Out Report ({esc(price_short(CARVE))}) or Acquisition Exit Blueprint ({esc(price_short(BLUEPRINT))})?</h2>
<p class="ac-sub">{sub}</p></div>
<div class="ac-side"><div class="ac-tiers"><span><b>{esc(price_short(CARVE))}</b>24h report</span><span><b>{esc(price_short(BLUEPRINT))}</b>48h blueprint</span></div>
<a class="btn btn-dark" href="/audit/">See exit audits <span class="arr" aria-hidden="true">&#8594;</span></a></div>
</{tag}>"""


def audit_cta_section(sub):
    return f'<section class="sec tight" aria-label="Exit audits"><div class="wrap">{audit_cta(sub)}</div></section>'


def build_audit():
    path = "/audit/"
    rk, an = BY_SLUG["rocket-new"], BY_SLUG["anything"]
    rk_d, an_d = rk["shutdown_date"], an["shutdown_date"]
    c_amt, b_amt = price_short(CARVE), price_short(BLUEPRINT)

    tel = telemetry([("Carve-Out Report", esc(c_amt), ""), ("Exit Blueprint", esc(b_amt), ""),
                     ("Delivery", "24h / 48h", ""), (f"{short_name(rk)} closes in", countdown(rk_d), "red")])
    hero = phero([("Scoreboard", "/"), ("Exit Audits", path)],
                 "Exit Audits &#183; 100% async &#183; Fixed price",
                 "Platform lock-in diligence, in writing, before you migrate, buy, or sell.",
                 f"An independent Carve-Out Report or Acquisition &amp; SMB Exit Blueprint for apps built on "
                 f"Rocket.new, Anything, Bubble, Lovable, Replit, Webflow, Wix, and Framer. Scored on the same "
                 f'<a href="/methodology/">6-point ownership rubric</a> behind all {len(BUILDERS)} report cards, '
                 f"delivered by email in 24 or 48 hours. No discovery calls.",
                 '<div class="btn-row"><a class="btn btn-primary" href="#pricing">Compare the two tiers '
                 '<span class="arr" aria-hidden="true">&#8594;</span></a>'
                 '<a class="btn btn-glass" href="#deliverable">Preview the deliverable</a></div>' + tel)

    fit = "".join(f'<a href="/builders/{s}/">{esc(short_name(BY_SLUG[s]))}</a>' for s in AUDIT_FIT)
    pricing = f"""<section class="sec tight" id="pricing"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Pricing</p><h2>Two tiers. One-time. Fixed price.</h2></div><p>Pay once through Stripe. No retainer, no subscription, no discovery call.</p></div>
<div class="pricing">
<div class="card price">
<p class="eyebrow">Tier 1 &#183; Founders and teams</p>
<h3>Carve-Out Report</h3>
<div class="amt">{esc(c_amt)}<small> one-time</small></div>
<span class="eta"><i aria-hidden="true"></i>24-hour async delivery</span>
<p class="sub">For solo founders and teams on a shutting-down or locked-in builder who need to know exactly what leaves with them, and in what order.</p>
<div class="fit" aria-label="Builders covered">{fit}</div>
<ul>
<li>Serialized PDF report, written for your app</li>
<li>Current ToS and IP ownership check for your builder</li>
<li>Exact trapped-data inventory: code, tables, files, users, secrets</li>
<li>Day 1 DNS, auth, and database separation checklist</li>
<li>Target stack recommendation scored on the ownership rubric</li>
</ul>
{ext(CARVE['url'], 'Order the Carve-Out Report', 'btn btn-primary btn-block')}
<p class="stripe">Secure checkout via Stripe &#183; {esc(c_amt)} one-time</p>
</div>
<div class="card price dil">
<span class="ribbon"><i aria-hidden="true"></i>Diligence tier</span>
<p class="eyebrow">Tier 2 &#183; Acquisitions and live SMB apps</p>
<h3>Acquisition &amp; SMB Exit Blueprint</h3>
<div class="amt">{esc(b_amt)}<small> one-time</small></div>
<span class="eta"><i aria-hidden="true"></i>48-hour async delivery</span>
<p class="sub">For Micro-SaaS buyers and sellers on Acquire.com and Flippa ($50K to $2M deals) and SMB apps already earning revenue.</p>
<ul>
<li>Independent Platform Lock-In and Technical Due Diligence Memo</li>
<li>Contract / ToS assignability and IP risk matrix</li>
<li>Data, auth, and secrets separation architecture</li>
<li>Vendor-neutral Fixed-Bid Cutover Specification you can hand to any senior engineer</li>
<li>Risk register with owner, likelihood, and impact per item</li>
</ul>
{ext(BLUEPRINT['url'], 'Order the Exit Blueprint', 'btn btn-dark btn-block')}
<p class="stripe">Secure checkout via Stripe &#183; {esc(b_amt)} one-time</p>
</div>
</div>
<p class="price-note">Not sure which one fits? See <a href="#faq-tier">which tier fits</a>. Both start the moment your intake email arrives.</p>
</div></section>"""

    def blist(slugs, right):
        return '<ul class="related">' + "".join(
            f'<li><a href="/builders/{s}/">{mark_svg(BY_SLUG[s], 24)}<span>{esc(short_name(BY_SLUG[s]))}</span>'
            f'{grade_badge(BY_SLUG[s]["grade"])}<span class="s">{right(BY_SLUG[s])}</span></a></li>' for s in slugs) + "</ul>"

    uses = f"""<section class="sec tight" id="use-cases"><div class="wrap"><div class="cards2">
<div class="card card-pad">
<p class="eyebrow">Acquire.com and Flippa</p>
<h2>Micro-SaaS technical due diligence for builder-made apps</h2>
<p class="small muted" style="margin:8px 0 12px">A listing built on Bubble, Lovable, Replit, or Webflow carries platform risk a revenue sheet never shows: who holds the code, whether users and password hashes can move, and whether the vendor terms allow a transfer. The Blueprint puts that platform lock-in diligence in writing for the buyer or the seller.</p>
{blist(DILIGENCE_FIT, lambda b: f"{b['score']}/100")}
</div>
<div class="card card-pad">
<p class="eyebrow">Shutdown exits</p>
<h2>AI builder shutdown exits on a hard deadline</h2>
<p class="small muted" style="margin:8px 0 12px">{esc(short_name(rk))} shuts down {esc(fmt_date(rk_d))}. {esc(short_name(an))} hosting ends {esc(fmt_date(an_d))}. The Carve-Out Report inventories what is trapped and sequences the export so code, data, and users leave in the right order.</p>
{blist(["rocket-new", "anything"], lambda b: esc(fmt_date(b["shutdown_date"], short=True)))}
<p class="small" style="margin:12px 0 0"><a href="/escape/">Open the Escape Hub and every shutdown date &#8594;</a></p>
</div>
</div></div></section>"""

    sample = BY_SLUG["bubble"]
    mods = [
        ("01", "Executive Verdict and Lock-In Grade",
         "One-page verdict, letter grade on the 6-point rubric, and the three findings that matter most.", "both"),
        ("02", "Contract / ToS and IP Ownership Audit",
         "Who owns the code, content, and data under the current terms, and what an assignment or transfer allows.", "both"),
        ("03", "Trapped-Asset Inventory",
         "Every table, file store, user record, secret, webhook, and workflow, marked exportable, partial, or trapped.", "both"),
        ("04", "Target Stack Architecture",
         "Where the app lands, scored on the same rubric, with data, auth, and secrets separated by design.", "both"),
        ("05", "Day-1 Cutover Sequence and Rollback Plan",
         "DNS, auth, and database separation in order, with the rollback point for each step.", "both"),
        ("06", "Fixed-Bid Engineering Scope",
         "A vendor-neutral cutover specification and risk register a senior engineer can price as a fixed bid.", "bp"),
    ]
    mod_html = "".join(
        f'<li><span class="n">{n}</span><div><h3>{esc(t)}</h3><p>{esc(d)}</p></div>'
        f'<span class="tier{" bp" if k == "bp" else ""}">{"Blueprint" if k == "bp" else "Report + Blueprint"}</span></li>'
        for n, t, d, k in mods)
    deliverable = f"""<section class="sec tight" id="deliverable"><div class="wrap">
<div class="sec-head"><div><p class="eyebrow">Deliverable</p><h2>What's Inside the Deliverable</h2></div><p>Six modules, one serialized PDF. The Report covers modules 01 to 05; the Blueprint adds the fixed-bid scope and risk register.</p></div>
<div class="card doc" aria-label="Sample layout of a LockInIndex exit audit document">
<div class="doc-bar"><span><b>LockInIndex</b> &#183; Carve-Out Report</span><span>Serial LII-CR-0000 &#183; Sample layout</span></div>
<div class="doc-meta">
<div><span class="k">Subject</span><span class="v">{esc(short_name(sample))} app</span></div>
<div><span class="k">Lock-in grade</span><span class="v">{esc(sample['grade'])} &#183; {sample['score']}/100</span></div>
<div><span class="k">Export</span><span class="v">{esc(sample['export_difficulty'])}</span></div>
<div><span class="k">Format</span><span class="v">PDF &#183; async</span></div>
</div>
<ol class="mods">{mod_html}</ol>
<div class="doc-foot"><span>Prepared independently. No vendor sponsorship.</span><span>Grades: <a href="/builders/{sample['slug']}/">{esc(short_name(sample))} report card</a></span></div>
</div>
</div></section>"""

    faqs = [
        ("faq-async", "Is delivery really 100% async?",
         f"Yes. No discovery calls are required. After checkout you send one intake email, and the written deliverable "
         f"arrives by email: the Carve-Out Report within 24 hours and the Acquisition &amp; SMB Exit Blueprint within 48 "
         f"hours of a complete intake. Follow-up questions are answered by email."),
        ("faq-tier", "Which tier fits my situation?",
         f'Choose the Carve-Out Report ({esc(c_amt)}) if you are a founder or team moving your own app off a locked-in '
         f'or <a href="/escape/">shutting-down builder</a> and need the trapped-data inventory and Day 1 checklist. '
         f'Choose the Exit Blueprint ({esc(b_amt)}) if money or customers are on the line: you are buying or selling an '
         f'app on Acquire.com or Flippa, or running an SMB app with live revenue, and need a diligence memo, an IP risk '
         f'matrix, and a cutover spec an engineer can bid on.'),
        ("faq-intake", "What do I send after checkout?",
         f'One email to <a href="mailto:{EMAIL}">{EMAIL}</a> with four items: the platform or builder, the app URL or '
         f"repo, your target deadline or acquisition close date, and any specific auth, database, or payment notes. "
         f"The delivery clock starts when that email arrives."),
        ("faq-confidential", "How is confidentiality handled?",
         "Strictly. Your app, repo, deal details, and intake notes are used only to prepare your deliverable. Nothing "
         "is published, nothing changes a public grade, and nothing is shared with a Migration Pro unless you ask for "
         "a handoff. If your deal requires a mutual NDA, say so in the intake email before sending repo access."),
        ("faq-handoff", "Can someone carry out the migration for me?",
         'Optional. If you want hands-on code execution, we can make a warm handoff to a vetted '
         '<a href="/pros/">Migration Pro</a> with your deliverable attached, so they start from the written scope. '
         "You choose whether to engage them, and you contract with them directly."),
        ("faq-counsel", "Does the deliverable replace my lawyer or developer?",
         "No. It is an independent technical and operational assessment for planning. Contract interpretation, deal "
         "terms, and engineering execution stay with you and your own counsel and developers. The full scope is "
         'listed in <a href="#scope-terms">Scope &amp; Terms</a> at the bottom of the page.'),
        ("faq-refund", "What if I need a refund?",
         f'Email <a href="mailto:{EMAIL}">{EMAIL}</a>. If we decline the engagement before work starts, for example '
         "because the platform is outside the builders we cover, the full fee is refunded. Once the written "
         "deliverable has been sent, the fee is non-refundable because the work product is already in your hands."),
    ]
    faq_html = "".join(f'<details id="{i}"><summary>{esc(q)}</summary><p>{a}</p></details>' for i, q, a in faqs)
    faq = f"""<section class="sec tight" id="faq"><div class="wrap narrow">
<div class="card card-pad faq"><div class="card-h"><h2>Exit audit questions</h2></div>{faq_html}</div>
<p class="small muted" style="margin:14px 0 0">Related: <a href="/escape/">Escape Hub</a> &#183; <a href="/pros/">Migration Pros</a> &#183; <a href="/methodology/">Methodology</a> &#183; <a href="/#scoreboard">All {len(BUILDERS)} report cards</a></p>
</div></section>"""

    body = hero + pricing + deliverable + uses + faq + scope_terms()
    title = "Micro-SaaS Technical Due Diligence and AI Builder Exit Audits | LockInIndex"
    desc = (f"Platform lock-in diligence for Acquire.com and Flippa apps on Bubble, Lovable, Replit, and Webflow, plus "
            f"{c_amt} Carve-Out Reports for Rocket.new and Anything shutdown exits. Async, 24 or 48 hours.")

    def plain(a):
        return html.unescape(re.sub(r"<[^>]+>", "", a))

    offer_desc = {"carve_out_report_once": "24-hour async Carve-Out Report for apps on locked-in or shutting-down builders.",
                  "exit_blueprint_once": "48-hour async platform lock-in and technical due diligence blueprint for acquisitions and SMB apps."}
    ld = [
        {"@context": "https://schema.org", "@type": "Service", "name": "LockInIndex Exit Audits",
         "serviceType": "Platform lock-in and technical due diligence", "provider": publisher_ld(),
         "url": SITE + path, "description": desc, "areaServed": "Worldwide",
         "offers": [{"@type": "Offer", "name": plan["label"], "price": price_amount(plan), "priceCurrency": "USD",
                     "url": plan["url"], "description": offer_desc[key]}
                    for key, plan in (("carve_out_report_once", CARVE), ("exit_blueprint_once", BLUEPRINT))]},
        {"@context": "https://schema.org", "@type": "FAQPage",
         "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": plain(a)}}
                        for _, q, a in faqs]},
        breadcrumb_ld([("Index", "/"), ("Exit Audits", path)]),
    ]
    write(path, page(path, title, desc, body, ld, active="/audit/"))


def build_audit_confirmed():
    path = "/audit/confirmed/"
    tmpl = ("Tier purchased (Carve-Out Report or Exit Blueprint):\nEmail used at checkout:\n"
            "1. Platform / Builder:\n2. App URL or repo:\n3. Target deadline or acquisition close date:\n"
            "4. Auth / database / payment notes:")
    mail = ("mailto:" + EMAIL + "?subject=" + "Exit%20audit%20intake"
            + "&body=" + "".join(c if c.isalnum() else "%{:02X}".format(ord(c)) for c in tmpl))
    hero = phero([("Scoreboard", "/"), ("Exit Audits", "/audit/"), ("Confirmed", path)],
                 '<span style="color:#6EE7B7">&#9679;</span> Payment confirmed',
                 "Payment confirmed. One intake email starts the clock.",
                 f"Send the four details below to {EMAIL}. The 24-hour clock (Carve-Out Report) or 48-hour clock "
                 f"(Exit Blueprint) starts when your intake arrives.")
    body = f"""{hero}
<section class="sec tight"><div class="wrap narrow">
<div class="card card-pad">
<div class="card-h"><h2>Send these four details</h2><p>To <a href="mailto:{EMAIL}">{EMAIL}</a></p></div>
<ol class="numlist">
<li><div><b>Platform / Builder</b><p>Rocket.new, Anything, Bubble, Lovable, Replit, Webflow, Wix, Framer, or any of the <a href="/#scoreboard">{len(BUILDERS)} graded builders</a>.</p></div></li>
<li><div><b>App URL or repo</b><p>The live app, plus a repo link or export if you have one. Read-only access is enough.</p></div></li>
<li><div><b>Target deadline or acquisition close date</b><p>A shutdown date, a launch date, or the day the deal closes.</p></div></li>
<li><div><b>Specific auth, DB, or payment notes</b><p>Login providers, database or file stores, Stripe or other billing, and anything you already know is stuck.</p></div></li>
</ol>
</div>
<div class="card card-pad" style="margin-top:16px">
<p class="eyebrow">Copy this template</p>
<textarea id="intake-tmpl" class="codebox" readonly style="min-height:150px" aria-label="Exit audit intake template">{esc(tmpl)}</textarea>
<div class="btn-row" style="margin-top:12px"><a class="btn btn-primary" href="{esc(mail)}">Email {EMAIL}</a><button type="button" class="btn btn-line" data-copy="intake-tmpl">Copy template</button><span class="copied" aria-live="polite"></span></div>
</div>
<p class="small muted" style="margin:16px 0 0">Delivery is 100% async by email, no call needed. Want hands-on execution after delivery? Ask for a warm handoff to a vetted <a href="/pros/">Migration Pro</a>. Racing a shutdown? Start the export now with the <a href="/escape/">Escape Hub</a>.</p>
</div></section>
{scope_terms()}"""
    desc = "Exit audit payment confirmed. Email your platform, app URL or repo, deadline, and auth, database, and payment notes to start delivery."
    ld = [webpage_ld(path, "Exit Audit Payment Confirmed", desc),
          breadcrumb_ld([("Index", "/"), ("Exit Audits", "/audit/"), ("Confirmed", path)])]
    write(path, noindex(page(path, "Payment Confirmed: Exit Audit Intake | LockInIndex", desc, body, ld,
                             active="/audit/")), sitemap=False)


CARVE_MAP = [
    ("Code Export", "Application separation", "Source code and build pipeline move to a repository the new owner controls."),
    ("Database Export", "Data extraction", "Every record is extracted in a standard format with counts reconciled before cutover."),
    ("Auth Portability", "Identity separation", "User directories and credentials move without a mass reset or lost access."),
    ("Domain & DNS", "Network cutover", "Records are repointed in minutes with a tested rollback path."),
    ("True Self-Hosting", "Stand-alone operation", "The app runs on standard infrastructure with no dependency on the parent runtime."),
    ("Cancellation Window", "Exit terms and notice", "Contract terms define how long data survives after the relationship ends."),
]


def build_methodology():
    path = "/methodology/"
    rub = "".join(f'<tr><td data-l="Category"><b>{esc(lab)}</b></td><td class="num" data-l="Weight">{mx}</td><td data-l="Earns points">{esc(q)}</td></tr>' for _, lab, mx, q in RUBRIC)
    bounds = []
    prev_hi = 100
    for g, lo in CUTOFFS:
        n = sum(1 for b in BUILDERS if b["grade"] == g)
        bounds.append(f'<tr><td>{grade_badge(g)}</td><td class="num">{lo} to {prev_hi}</td><td class="num">{n}</td></tr>')
        prev_hi = lo - 1
    cmap = "".join(f'<div><span>{esc(ws)}</span><b>{esc(lab)}</b><p>{esc(d)}</p></div>' for lab, ws, d in CARVE_MAP)
    hero = phero([("Scoreboard", "/"), ("Methodology", path)], f"Methodology &#183; Last verified {esc(fmt_date(VERIFIED))}",
                 "How the Lock-In Index grades ownership.",
                 "One question decides every grade: if you had to leave tomorrow, what comes with you? The rubric is adapted from enterprise M&amp;A IT divestiture, SLA, and software-contract carve-out methodology, where a business unit has to leave its parent with its systems, data, and contracts intact.",
                 telemetry([("Categories", str(len(RUBRIC)), ""), ("Points", "100", ""), ("Re-verification", "2x / month", "sm"), ("Platforms", str(len(BUILDERS)), "")]))
    body = f"""{hero}
<div class="wrap prose pagebody">
<div class="card card-pad"><h2>The 6-point rubric</h2>
<div class="card tbl-card" style="box-shadow:none"><table class="tbl stack"><thead><tr><th>Category</th><th class="num">Weight</th><th>What earns the points</th></tr></thead><tbody>{rub}<tr><td data-l="Category"><b>Ownership Score</b></td><td class="num" data-l="Weight"><b>100</b></td><td data-l="Earns points">Sum of all six categories</td></tr></tbody></table></div>
<p style="margin-top:14px">Code and self-hosting carry the most weight (45 points together) because they decide whether a move is a copy-and-deploy or a full rebuild. Database export is next: data you cannot export is a business you cannot move.</p>
</div>
<div class="card card-pad" id="carve-out"><h2>Why carve-out methodology</h2>
<p>In an enterprise divestiture, a business unit leaving its parent has to stand up on its own systems by Day 1. Every application, database, identity store, network dependency, and vendor contract gets mapped, separated, and cut over under a service-level plan. Leaving an AI builder is the same problem at a smaller scale, so each rubric category maps to a carve-out workstream.</p>
<div class="map">{cmap}</div>
</div>
<div class="card card-pad" id="grades"><h2>Letter grade cutoffs</h2>
<div class="card tbl-card" style="box-shadow:none;max-width:520px"><table class="tbl"><thead><tr><th>Grade</th><th class="num">Ownership Score</th><th class="num">Builders now</th></tr></thead><tbody>{''.join(bounds)}</tbody></table></div>
<p style="margin-top:14px">Color follows the grade everywhere on the site: emerald for A+ and A (open), amber for B+, B, and C (caution), crimson for D and F (trapped).</p>
</div>
<div class="card card-pad"><h2>Status and Shutdown Watch</h2>
<p>A platform that announces a shutdown moves to the Shutdown Watch category and its Self-Hosting and Cancellation Window scores drop to reflect the closing platform. Its report card then leads with the deadline, and a dedicated escape guide is published with the full timeline.</p>
<p>Export difficulty (Trivial, Easy, Moderate, Hard, Very Hard, Urgent, Closed) is a plain-English summary of how much work a typical move takes. It is shown next to the grade, and it does not change the score.</p>
</div>
<div class="card card-pad" id="verification"><h2>Sources and re-verification</h2>
<ul class="dash">
<li>Every rubric score is based on the platform's official documentation, help center, pricing and terms pages, and official shutdown notices. Where a platform has not published a notice in its own docs, the report card cites the clearest independent write-up of the announcement.</li>
<li>Every builder is re-verified twice a month. The verified date on each report card shows the last check.</li>
<li>When a platform changes an export feature, a plan, or a shutdown date, the score, grade, and escape steps are updated in the next re-verification, or sooner for shutdowns.</li>
<li>The full dataset is published as <a href="/data/builders.json">JSON</a> so every score can be checked.</li>
</ul>
</div>
<div class="card card-pad" id="independence"><h2>Editorial independence</h2>
<ul class="dash">
<li>Grades are never for sale. No platform can pay to be graded, re-graded, or left off the index.</li>
<li>Migration Pro listings are paid placements. They are labeled as listings and never influence any builder's grade or score.</li>
<li>Recommended destinations are chosen on their own ownership grade. Destination links go directly to the official site.</li>
<li>Platforms and readers can send corrections with a source link to <a href="mailto:{EMAIL}">{EMAIL}</a>. Accepted corrections are reflected in the next verified date.</li>
</ul>
</div>
<div class="card card-pad"><h2>Publisher</h2>
<p>LockInIndex is an independent research and carve-out desk. Contact: <a href="mailto:{EMAIL}">{EMAIL}</a>. More on the <a href="/about/">About page</a>.</p>
</div>
</div>"""
    desc = ("How LockInIndex grades AI builders: Code Export 25, Database Export 20, Auth Portability 15, Domain and DNS 10, "
            "True Self-Hosting 20, Cancellation Window 10. Grade cutoffs and twice-monthly re-verification.")
    ld = [webpage_ld(path, "LockInIndex Methodology", desc),
          breadcrumb_ld([("Index", "/"), ("Methodology", path)])]
    write(path, page(path, "Methodology: The 6-Point Ownership Rubric | LockInIndex", desc, body, ld,
                     active="/methodology/"))


def build_about():
    path = "/about/"
    hero = phero([("Scoreboard", "/"), ("About", path)], "About",
                 "An independent registry of who really owns what you build.",
                 f"AI builders make it fast to ship an app. They do not all make it easy to leave. LockInIndex grades {len(BUILDERS)} of them on what you can take with you, and shows the exit before you need it.",
                 '<div class="creds"><span>Independent research desk</span><span>M&amp;A IT divestiture method</span><span>SLA &amp; contract carve-out</span></div>')
    body = f"""{hero}
<div class="wrap narrow prose pagebody">
<div class="card card-pad"><h2>Research Desk</h2>
<p>LockInIndex is an independent research and carve-out desk. The grading approach comes from enterprise M&amp;A IT divestiture work: separating applications, data, identity, and vendor contracts from a parent organization so a business can run on its own from Day 1, under defined service levels.</p>
<p>The same questions decide whether a founder can leave an AI builder: who holds the source, where the data lives, whether users can still sign in, who controls DNS, and what the contract says happens at exit. The Lock-In Index applies that carve-out discipline to {len(BUILDERS)} platforms and publishes the result.</p>
</div>
<div class="card card-pad"><h2>What LockInIndex publishes</h2>
<ul class="dash">
<li><a href="/#scoreboard">The Scoreboard</a>: letter grades and 100-point Ownership Scores for {len(BUILDERS)} AI app, website, no-code, and commerce builders.</li>
<li><a href="/escape/">Escape Hub</a>: shutdown deadlines, a 60-second exit triage, and step-by-step guides for Rocket.new, Anything, and Mocha.</li>
<li><a href="/pros/">Migration Pros</a>: a directory of vetted senior engineers and agencies who move apps off locked-in platforms.</li>
<li><a href="/methodology/">Methodology</a>: the 6-point rubric, grade cutoffs, and the editorial independence policy.</li>
</ul>
</div>
<div class="card tbl-card"><table class="tbl"><tbody>
<tr><th scope="row">Publisher</th><td>{esc(DESK)}</td></tr>
<tr><th scope="row">Contact</th><td><a href="mailto:{EMAIL}">{EMAIL}</a></td></tr>
<tr><th scope="row">Re-verification</th><td>Twice monthly</td></tr>
<tr><th scope="row">Last verified</th><td class="mono">{esc(VERIFIED)}</td></tr>
</tbody></table></div>
<div class="card card-pad" style="margin-top:18px"><h2>Corrections and tips</h2>
<p>Spotted a changed export feature, a new shutdown notice, or a wrong score? Email <a href="mailto:{EMAIL}">{EMAIL}</a> with a link to the official source. Platform teams are welcome to send documentation; grades change only when the evidence does.</p>
</div>
</div>"""
    desc = f"LockInIndex is an independent ownership grade and exit guide registry for AI builders, published by the {DESK}."
    ld = [{"@context": "https://schema.org", "@type": "AboutPage", "name": "About LockInIndex", "url": SITE + path,
           "description": desc, "publisher": publisher_ld(),
           "mainEntity": {"@type": "Organization", "name": PUBLISHER, "url": SITE + "/", "email": EMAIL,
                          "department": author_ld()}},
          breadcrumb_ld([("Index", "/"), ("About", path)])]
    write(path, page(path, "About LockInIndex: Publisher and Editorial Policy", desc, body, ld, active="/about/"))


def build_404():
    body = phero([], "Error 404", "That page moved or never existed.",
                 "If you are racing a shutdown deadline, start with the exit triage.",
                 '<div class="btn-row"><a class="btn btn-primary" href="/escape/#triage">Run Exit Triage &#8594;</a><a class="btn btn-glass" href="/">Scoreboard</a></div>')
    body += f'<section class="sec tight"><div class="wrap">{watch_cards()}</div></section>'
    desc = "Page not found on LockInIndex."
    doc = page("/404.html", "Page Not Found | LockInIndex", desc, body, [webpage_ld("/404.html", "Page Not Found", desc)])
    doc = noindex(doc)
    (DIST / "404.html").write_text(doc, encoding="utf-8")


# ----------------------------------------------------------------- text files

def build_text_files():
    urls = [p for p, s in PAGES if s]
    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        pri = "1.0" if u == "/" else ("0.9" if u.startswith(("/escape/", "/audit/")) else "0.8")
        sm.append(f"  <url><loc>{SITE}{u}</loc><lastmod>{VERIFIED}</lastmod><priority>{pri}</priority></url>")
    sm.append("</urlset>")
    (DIST / "sitemap.xml").write_text("\n".join(sm) + "\n", encoding="utf-8")

    (DIST / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n", encoding="utf-8")

    ordered = sorted(BUILDERS, key=lambda b: (-b["score"], b["name"]))
    lines = [
        "# LockInIndex",
        "",
        f"> Independent ownership grades and exit guides for {len(BUILDERS)} AI website and app builders. "
        "Each builder gets a 100-point Ownership Score and letter grade across six categories: Code Export (25), "
        "Database Export (20), Auth Portability (15), Domain & DNS (10), True Self-Hosting (20), Cancellation Window (10). "
        f"Last verified {VERIFIED}. Published by the {DESK}. Contact: {EMAIL}.",
        "",
        "## Shutdown Watch",
        "",
    ]
    for slug in GUIDE_ORDER:
        b, g = BY_SLUG[slug], GUIDES[slug]
        ev = "; ".join(f"{iso}: {t}" for iso, t in g["timeline"])
        lines.append(f"- [{short_name(b)} escape guide]({SITE}/escape/{slug}/): {b['status']}, grade {b['grade']} ({b['score']}/100). {ev}")
    lines += ["", "## Builder grades", ""]
    for b in ordered:
        sd = f", shutdown date {b['shutdown_date']}" if b["shutdown_date"] else ""
        lines.append(f"- [{b['name']}]({SITE}/builders/{b['slug']}/): {b['grade']} ({b['score']}/100), "
                     f"{b['category']}, status {b['status']}{sd}, export {b['export_difficulty']}. {b['summary']}")
    lines += ["", "## Key pages", "",
              f"- [Lock-In Index Scoreboard]({SITE}/): all grades, searchable and sortable",
              f"- [Emergency Escape]({SITE}/escape/): shutdown deadlines and 60-second exit triage",
              f"- [Migration Pros]({SITE}/pros/): free exit triage requests matched to verified migration developers",
              f"- [Get Listed]({SITE}/pros/get-listed/): {STRIPE['founding_pro_monthly']['label']} {STRIPE['founding_pro_monthly']['price']}, "
              f"{STRIPE['featured_partner_monthly']['label']} {STRIPE['featured_partner_monthly']['price']}",
              f"- [Exit Audits]({SITE}/audit/): platform lock-in and Micro-SaaS technical due diligence, "
              f"{STRIPE['carve_out_report_once']['label']} {STRIPE['carve_out_report_once']['price']} (24-hour async), "
              f"{STRIPE['exit_blueprint_once']['label']} {STRIPE['exit_blueprint_once']['price']} (48-hour async)",
              f"- [Methodology]({SITE}/methodology/): rubric weights, grade cutoffs, re-verification, editorial independence",
              f"- [About]({SITE}/about/): publisher details",
              "", "## Optional", "",
              f"- [Full builder details]({SITE}/llms-full.txt): every rubric score, what you keep, what stays trapped, escape steps, and sources",
              f"- [Dataset JSON]({SITE}/data/builders.json): machine-readable source data", ""]
    (DIST / "llms.txt").write_text("\n".join(lines), encoding="utf-8")

    full = [
        "# LockInIndex: Full Builder Report Cards",
        "",
        f"> Complete ownership grades for {len(BUILDERS)} AI website and app builders. Verified {VERIFIED}. "
        f"Source: {SITE}/ . Publisher: {DESK}. Contact: {EMAIL}.",
        "",
        "## Rubric",
        "",
    ]
    for _, lab, mx, q in RUBRIC:
        full.append(f"- {lab} ({mx} points): {q}")
    full += ["", "## Grade cutoffs", ""]
    prev = 100
    for g, lo in CUTOFFS:
        full.append(f"- {g}: {lo} to {prev}")
        prev = lo - 1
    full += ["", "## Shutdown timelines", ""]
    for slug in GUIDE_ORDER:
        full.append(f"### {short_name(BY_SLUG[slug])}")
        full.append("")
        for iso, t in GUIDES[slug]["timeline"]:
            full.append(f"- {iso}: {t}")
        full.append(f"- Guide: {SITE}/escape/{slug}/")
        full.append("")
    full += ["## Builders (sorted by Ownership Score)", ""]
    for b in ordered:
        d = DESTS[b["recommended_exit"]]
        full += [f"### {b['name']}", "",
                 f"- Report card: {SITE}/builders/{b['slug']}/",
                 f"- Grade: {b['grade']}",
                 f"- Ownership Score: {b['score']}/100",
                 f"- Category: {b['category']}",
                 f"- Status: {b['status']}",
                 f"- Shutdown date: {b['shutdown_date'] or 'none announced'}",
                 f"- Export difficulty: {b['export_difficulty']}",
                 f"- Verified: {b['verified_date']}",
                 f"- Verdict: {b['verdict']}",
                 f"- Recommended exit: {d['name']} ({d['grade']}) {d['url']}",
                 "", "Rubric:"]
        for key, lab, mx, _ in RUBRIC:
            r = b["rubric"][key]
            full.append(f"- {lab}: {r['score']}/{r['max']} ({r['label']}). {r['detail']}")
        full += ["", "What you keep:"] + [f"- {x}" for x in b["what_you_keep"]]
        full += ["", "What stays trapped:"] + [f"- {x}" for x in b["what_stays_trapped"]]
        full += ["", "Escape steps:"] + [f"{i}. {s}" for i, s in enumerate(b["escape_steps"], 1)]
        full += ["", "Sources:"] + [f"- {s['title']}: {s['url']}" for s in b["sources"]]
        full.append("")
    (DIST / "llms-full.txt").write_text("\n".join(full), encoding="utf-8")

    headers = """/*
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  Referrer-Policy: strict-origin-when-cross-origin
  Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=()
  Strict-Transport-Security: max-age=31536000; includeSubDomains
  Content-Security-Policy: default-src 'self'; script-src 'self' 'sha256-9wCYfsGMHB45c+AIlFV+15r9M5uspFRIhr0w39GEqns=' https://www.googletagmanager.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data: https://*.google-analytics.com https://*.googletagmanager.com; connect-src 'self' https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; object-src 'none'

/assets/*
  Cache-Control: public, max-age=31536000, immutable

/data/*
  Access-Control-Allow-Origin: *
  Cache-Control: public, max-age=3600

/*.txt
  Cache-Control: public, max-age=3600

/sitemap.xml
  Cache-Control: public, max-age=3600
"""
    (DIST / "_headers").write_text(headers, encoding="utf-8")


# ----------------------------------------------------------------- main

def validate_data():
    errors = []
    for b in BUILDERS:
        total = sum(b["rubric"][k]["score"] for k, *_ in RUBRIC)
        if total != b["score"]:
            errors.append(f"{b['slug']}: rubric sums to {total}, score is {b['score']}")
        if grade_for(b["score"]) != b["grade"]:
            errors.append(f"{b['slug']}: score {b['score']} maps to {grade_for(b['score'])}, data says {b['grade']}")
        for key, _, mx, _ in RUBRIC:
            if b["rubric"][key]["max"] != mx:
                errors.append(f"{b['slug']}: {key} max is {b['rubric'][key]['max']}, expected {mx}")
        if b["recommended_exit"] not in DESTS:
            errors.append(f"{b['slug']}: unknown recommended_exit {b['recommended_exit']}")
        if b["category"] not in CATEGORIES:
            errors.append(f"{b['slug']}: unknown category {b['category']}")
    for slug, g in GUIDES.items():
        if BY_SLUG[slug]["shutdown_date"] != g["deadline"]:
            errors.append(f"guide {slug}: deadline {g['deadline']} differs from data {BY_SLUG[slug]['shutdown_date']}")
    if errors:
        raise SystemExit("Data validation failed:\n  " + "\n  ".join(errors))


def main():
    validate_data()
    if DIST.exists():
        shutil.rmtree(DIST)
    (DIST / "assets").mkdir(parents=True)
    (DIST / "data").mkdir()
    (DIST / "assets" / "site.css").write_text(CSS.strip() + "\n", encoding="utf-8")
    (DIST / "assets" / "app.js").write_text(JS.strip() + "\n", encoding="utf-8")
    (DIST / "favicon.svg").write_text(FAVICON, encoding="utf-8")
    shutil.copyfile(DATA / "builders.json", DIST / "data" / "builders.json")

    build_home()
    for b in sorted(BUILDERS, key=lambda b: -b["score"]):
        build_builder(b)
    build_escape_hub()
    for slug in GUIDE_ORDER:
        build_guide(slug)
    build_pros()
    build_get_listed()
    build_confirmed()
    build_audit()
    build_audit_confirmed()
    build_methodology()
    build_about()
    build_404()
    build_text_files()

    html_count = len(list(DIST.rglob("*.html")))
    print(f"Built {html_count} HTML pages ({sum(1 for _, s in PAGES if s)} in sitemap) to {DIST.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
