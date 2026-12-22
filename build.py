#!/usr/bin/env python3
"""LockInIndex static site generator.

Zero dependencies. Reads data/builders.json and data/affiliates.json and writes
the complete production site to dist/.

Usage: python3 build.py
"""

import hashlib
import html
import json
import shutil
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DIST = ROOT / "dist"

SITE = "https://lockinindex.com"
SITE_NAME = "LockInIndex"
EMAIL = "inquiries@lockinindex.com"
PUBLISHER = "JRin Media"
EDITOR = "Jake R"
HANDLE = "@thejakebuzz"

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


def gclass(grade):
    g = grade.upper()
    if g.startswith("A"):
        return "g-a"
    if g.startswith("B"):
        return "g-b"
    if g == "C":
        return "g-c"
    if g == "D":
        return "g-d"
    return "g-f"


def ratio_class(score, mx):
    r = score / mx if mx else 0
    if r >= 0.85:
        return "g-a"
    if r >= 0.66:
        return "g-b"
    if r >= 0.5:
        return "g-c"
    if r >= 0.3:
        return "g-d"
    return "g-f"


def is_shutdown(b):
    return b["category"] == "Shutdown Watch"


def status_badge(b):
    cls = "st-alert" if is_shutdown(b) else "st-ok"
    return f'<span class="status {cls}">{esc(b["status"])}</span>'


def grade_badge(grade, extra=""):
    return f'<span class="grade {gclass(grade)} {extra}">{esc(grade)}</span>'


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


def meter(score, mx, cls=None):
    pct = round(100 * score / mx) if mx else 0
    cls = cls or ratio_class(score, mx)
    return (f'<span class="meter" role="img" aria-label="{score} of {mx}">'
            f'<i class="{cls}" style="width:{pct}%"></i></span>')


def countdown(iso):
    return f'<span class="cd" data-deadline="{iso}">{esc(days_label(iso))}</span>'


def publisher_ld():
    return {"@type": "Organization", "name": PUBLISHER, "url": SITE + "/about/",
            "email": EMAIL}


def author_ld():
    return {"@type": "Person", "name": EDITOR, "alternateName": HANDLE,
            "url": SITE + "/about/"}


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
    return '<nav class="crumbs" aria-label="Breadcrumb">' + '<span class="sep">/</span>'.join(parts) + "</nav>"


def builder_payload(b):
    dest = DESTS[b["recommended_exit"]]
    return {
        "slug": b["slug"], "name": b["name"], "short": short_name(b),
        "category": b["category"], "status": b["status"], "grade": b["grade"],
        "score": b["score"], "difficulty": b["export_difficulty"],
        "shutdown": b["shutdown_date"], "verdict": b["verdict"],
        "trapped": b["what_stays_trapped"], "steps": b["escape_steps"][:3],
        "guide": f"/escape/{b['slug']}/" if b["slug"] in GUIDES else None,
        "exit": {"name": dest["name"], "url": dest["url"], "grade": dest["grade"],
                 "tagline": dest["tagline"]},
    }


# ----------------------------------------------------------------- assets

CSS = r"""
:root{
  --paper:#F7F4EE;--card:#FFFFFF;--rule:#D8D2C6;--ink:#14171A;--slate:#525860;
  --a-fg:#14532D;--a-bg:#DCFCE7;--b-fg:#115E59;--b-bg:#CCFBF1;--c-fg:#92400E;--c-bg:#FEF3C7;
  --d-fg:#9A3412;--d-bg:#FFEDD5;--f-fg:#991B1B;--f-bg:#FEE2E2;
  --serif:"Fraunces",Georgia,"Times New Roman",serif;
  --sans:"Plus Jakarta Sans",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  --mono:"JetBrains Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
}
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;scroll-padding-top:12px}
body{margin:0;background:var(--paper);color:var(--ink);font:400 16px/1.55 var(--sans);-webkit-font-smoothing:antialiased}
a{color:var(--ink);text-decoration-thickness:1px;text-underline-offset:3px}
a:hover{text-decoration-thickness:2px}
:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
h1,h2,h3{font-family:var(--serif);font-weight:600;line-height:1.12;letter-spacing:-.01em;margin:0}
h1{font-size:clamp(28px,4.2vw,46px)}
h2{font-size:clamp(22px,2.6vw,30px)}
h3{font-size:19px}
p{margin:0 0 12px}
ul,ol{margin:0;padding:0}
.wrap{max-width:1160px;margin:0 auto;padding:0 20px}
.narrow{max-width:780px}
.mono{font-family:var(--mono)}
.muted{color:var(--slate)}
.small{font-size:13px}
.kicker{font:600 11.5px/1.4 var(--mono);letter-spacing:.09em;text-transform:uppercase;color:var(--slate);margin:0 0 8px}
.crumbs{font:500 12.5px/1.4 var(--mono);color:var(--slate);padding:14px 0 0}
.crumbs a{color:var(--slate)}
.crumbs .sep{margin:0 8px;color:#A8A196}
.crumbs [aria-current]{color:var(--ink)}
.skip{position:absolute;left:-9999px}
.skip:focus{left:12px;top:8px;background:var(--card);padding:8px 12px;z-index:9}

/* ticker */
.ticker{background:var(--ink);color:var(--paper);font:500 12.5px/1 var(--mono)}
.ticker .wrap{max-width:1440px;display:flex;align-items:center;gap:14px;height:34px;overflow-x:auto;white-space:nowrap;scrollbar-width:none}
.ticker .wrap::-webkit-scrollbar{display:none}
.ticker a{color:var(--paper);text-decoration:none}
.ticker a:hover{text-decoration:underline}
.ticker .flag{background:var(--f-bg);color:var(--f-fg);padding:4px 7px;font-weight:700;letter-spacing:.06em;font-size:11px}
.ticker .item b{color:#FECACA;font-weight:700}
.ticker .dot{color:#8A8F96}
.ticker .go{margin-left:auto;text-decoration:underline!important;padding-left:8px}

/* masthead */
.mast{background:var(--paper);border-bottom:1px solid var(--ink)}
.mast .wrap{display:flex;align-items:center;justify-content:space-between;gap:18px;min-height:56px}
.logo{font:700 23px/1 var(--serif);text-decoration:none;letter-spacing:-.02em;display:flex;align-items:baseline;gap:8px}
.logo .tag{font:500 10.5px/1 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--slate)}
.nav{display:flex;gap:2px}
.nav a{font:600 14px/1 var(--sans);text-decoration:none;padding:9px 11px;color:var(--slate)}
.nav a:hover{color:var(--ink)}
.nav a[aria-current="page"]{color:var(--ink);box-shadow:inset 0 -2px 0 var(--ink)}
.nav a.urgent{color:var(--f-fg)}

/* hero */
.hero{padding:22px 0 16px}
.hero h1{max-width:20ch}
.hero .dek{font-size:17px;color:var(--slate);max-width:62ch;margin:10px 0 0}
.hero .dek b{color:var(--ink)}
.paths{display:grid;grid-template-columns:1fr 1fr;border:1px solid var(--ink);background:var(--card);margin-top:16px}
.paths a{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 16px;text-decoration:none}
.paths a+a{border-left:1px solid var(--ink)}
.paths a:hover{background:#FBFAF6}
.paths .q{display:block;font:500 12px/1.3 var(--mono);color:var(--slate);text-transform:uppercase;letter-spacing:.05em}
.paths .a{display:block;font:600 17px/1.3 var(--serif);margin-top:3px}
.paths .arr{font:600 18px/1 var(--mono)}
.paths a.pro{background:var(--ink);color:var(--paper)}
.paths a.pro .q{color:#B8BCC2}
.paths a.pro:hover{background:#262A2F}

/* sections */
section{padding:34px 0}
.sec-head{display:flex;align-items:end;justify-content:space-between;gap:16px;border-bottom:2px solid var(--ink);padding-bottom:8px;margin-bottom:16px}
.sec-head p{margin:0}
.rule-top{border-top:1px solid var(--rule)}
.card{background:var(--card);border:1px solid var(--rule)}

/* badges */
.grade{display:inline-flex;align-items:center;justify-content:center;min-width:38px;height:28px;padding:0 7px;font:700 15px/1 var(--mono);border:1px solid currentColor}
.g-a{color:var(--a-fg);background:var(--a-bg)}
.g-b{color:var(--b-fg);background:var(--b-bg)}
.g-c{color:var(--c-fg);background:var(--c-bg)}
.g-d{color:var(--d-fg);background:var(--d-bg)}
.g-f{color:var(--f-fg);background:var(--f-bg)}
.status{display:inline-block;font:600 11px/1 var(--mono);letter-spacing:.06em;text-transform:uppercase;padding:5px 7px;border:1px solid var(--rule);color:var(--slate);background:var(--card)}
.status.st-alert{color:var(--f-fg);background:var(--f-bg);border-color:var(--f-fg)}
.meter{display:inline-block;position:relative;height:8px;background:#ECE7DD;width:100%;vertical-align:middle}
.meter i{position:absolute;left:0;top:0;bottom:0;border-right:1px solid currentColor}
.meter i.g-a{background:var(--a-fg)}.meter i.g-b{background:var(--b-fg)}.meter i.g-c{background:#B45309}.meter i.g-d{background:var(--d-fg)}.meter i.g-f{background:var(--f-fg)}

/* scoreboard */
.sb{padding-top:6px}
.sb-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin-bottom:10px}
.sb-head h2{font-size:clamp(20px,2.3vw,26px)}
.sb-tools{display:flex;gap:8px;margin-bottom:8px}
.sb-tools input,.sb-tools select,.field input,.field select,.field textarea,.triage select{font:500 15px/1.2 var(--sans);color:var(--ink);background:var(--card);border:1px solid var(--ink);border-radius:0;padding:10px 12px;min-height:42px;width:100%}
.sb-tools input{flex:1}
.sb-tools select{width:auto;max-width:46%;font-size:14px}
.pills{display:flex;gap:6px;overflow-x:auto;padding-bottom:4px;margin-bottom:8px;scrollbar-width:thin}
.pill{flex:none;font:600 13px/1 var(--sans);padding:8px 11px;border:1px solid var(--rule);background:var(--card);color:var(--ink);cursor:pointer;border-radius:0}
.pill .n{font:500 11px/1 var(--mono);color:var(--slate);margin-left:4px}
.pill[aria-pressed="true"]{background:var(--ink);color:var(--paper);border-color:var(--ink)}
.pill[aria-pressed="true"] .n{color:#B8BCC2}
.pill.alert{border-color:var(--f-fg);color:var(--f-fg)}
.pill.alert[aria-pressed="true"]{background:var(--f-fg);color:#fff}
.sb-cols,.sb-btn{display:grid;grid-template-columns:34px minmax(0,1fr) 52px 170px 96px 128px;align-items:center;gap:12px}
.sb-cols{font:600 10.5px/1 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--slate);padding:0 12px 6px;border-bottom:1px solid var(--ink)}
.sb-cols span:last-child{text-align:right;padding-right:110px}
.sb-list{list-style:none;background:var(--card);border:1px solid var(--rule);border-top:0}
.sb-row{border-top:1px solid var(--rule);position:relative}
.sb-row:first-child{border-top:0}
.sb-row.shut{background:linear-gradient(90deg,var(--f-fg) 0 3px,transparent 3px)}
.sb-btn{width:100%;background:none;border:0;text-align:left;cursor:pointer;padding:9px 120px 9px 12px;font:inherit;color:inherit}
.sb-btn:hover{background:#FBFAF6}
.sb-rank{font:500 12px/1 var(--mono);color:var(--slate)}
.sb-name{display:block;font:600 15.5px/1.25 var(--sans);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sb-sub{display:block;font:500 12px/1.35 var(--sans);color:var(--slate);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sb-score{display:flex;align-items:center;gap:8px}
.sb-score b{font:700 15px/1 var(--mono);min-width:26px;text-align:right}
.sb-diff{font:500 12.5px/1.2 var(--mono);color:var(--slate)}
.sb-diff.urgent{color:var(--f-fg);font-weight:700}
.sb-chev{font:500 13px/1 var(--mono);color:var(--slate);text-align:right}
.sb-btn[aria-expanded="true"] .sb-chev{color:var(--ink)}
.sb-link{position:absolute;right:12px;top:9px;font:600 12.5px/1 var(--sans);padding:8px 9px;border:1px solid var(--ink);text-decoration:none;background:var(--card);white-space:nowrap}
.sb-link:hover{background:var(--ink);color:var(--paper)}
.sb-detail{padding:4px 12px 16px 58px;border-top:1px dashed var(--rule)}
.sb-detail p{font-size:14.5px;max-width:80ch;margin:10px 0 12px}
.rb-mini{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px 22px}
.rb-mini div{font-size:12.5px}
.rb-mini .top{display:flex;justify-content:space-between;gap:8px;margin-bottom:4px}
.rb-mini .top span{color:var(--slate)}
.rb-mini .top b{font:700 12.5px/1 var(--mono)}
.rb-mini em{display:block;font-style:normal;font-size:12px;color:var(--slate);margin-top:3px}
.sb-detail .links{display:flex;flex-wrap:wrap;gap:8px 18px;margin-top:14px;font:600 13.5px/1.3 var(--sans)}
.sb-empty{padding:22px 12px;color:var(--slate);background:var(--card);border:1px solid var(--rule);border-top:0}
.sb-foot{display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;font:500 12px/1.4 var(--mono);color:var(--slate);margin-top:8px}

/* spotlight + generic ledgers */
.spot{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));border:1px solid var(--ink);background:var(--card)}
.spot article{padding:18px;display:flex;flex-direction:column;gap:8px}
.spot article+article{border-left:1px solid var(--rule)}
.spot .when{font:700 26px/1.1 var(--mono);letter-spacing:-.02em}
.spot .when small{display:block;font:500 12px/1.4 var(--mono);color:var(--slate);letter-spacing:0;margin-top:4px}
.spot .cd{color:var(--f-fg);font-weight:700}
.spot p{font-size:14.5px;color:var(--slate);margin:0}
.spot .go{margin-top:auto;font-weight:700;font-size:14.5px}
.dests{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:0;border-top:1px solid var(--rule);border-left:1px solid var(--rule)}
.dests a{display:block;padding:14px 16px;border-right:1px solid var(--rule);border-bottom:1px solid var(--rule);background:var(--card);text-decoration:none}
.dests a:hover{background:#FBFAF6}
.dests .row{display:flex;justify-content:space-between;align-items:center;gap:8px}
.dests b{font:600 17px/1.2 var(--serif)}
.dests span.t{display:block;font-size:13.5px;color:var(--slate);margin-top:6px}
table.ledger{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--rule);font-size:14.5px}
.ledger th,.ledger td{text-align:left;padding:11px 12px;border-bottom:1px solid var(--rule);vertical-align:top}
.ledger th{font:600 10.5px/1.2 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--slate);border-bottom:1px solid var(--ink);background:var(--paper)}
.ledger td.num,.ledger th.num{font-family:var(--mono);text-align:right;white-space:nowrap}
.ledger .date{font-family:var(--mono);white-space:nowrap}
.ledger tr.past td{color:var(--slate)}
.ledger .cd{font-family:var(--mono);font-weight:700;color:var(--f-fg)}
.ledger-scroll{overflow-x:auto}

/* report card */
.rc-head{display:grid;grid-template-columns:minmax(0,1fr) 190px;gap:28px;align-items:start;padding:18px 0 22px;border-bottom:2px solid var(--ink)}
.rc-head h1{margin:2px 0 10px}
.rc-head .verdict{font:400 19px/1.45 var(--serif);max-width:62ch;margin:0}
.stamp{border:3px double var(--ink);background:var(--card);padding:14px 12px;text-align:center;transform:rotate(-1.5deg)}
.stamp .k{font:600 10.5px/1 var(--mono);letter-spacing:.12em;text-transform:uppercase;color:var(--slate)}
.stamp .letter{display:block;font:700 64px/1 var(--mono);margin:8px auto 6px;padding:8px 0;border:1px solid currentColor}
.stamp .sc{font:700 22px/1 var(--mono)}
.stamp .sc small{font-size:13px;color:var(--slate);font-weight:500}
.facts{display:flex;flex-wrap:wrap;gap:8px 26px;margin-top:16px;font:500 13px/1.4 var(--mono);color:var(--slate)}
.facts b{color:var(--ink);font-weight:700}
.alertbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;background:var(--f-bg);border:1px solid var(--f-fg);color:var(--f-fg);padding:12px 14px;margin-top:16px;font-weight:600;font-size:14.5px}
.alertbar a{color:var(--f-fg);font-weight:700}
.grid2{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:22px}
.grid-main{display:grid;grid-template-columns:minmax(0,1fr) 330px;gap:34px;align-items:start}
.rubric{list-style:none;border-top:1px solid var(--ink)}
.rubric li{display:grid;grid-template-columns:200px minmax(0,1fr) 64px;gap:6px 18px;padding:14px 0;border-bottom:1px solid var(--rule);align-items:center}
.rubric .cat{font-weight:700;font-size:15px}
.rubric .cat small{display:block;font:500 11.5px/1.3 var(--mono);color:var(--slate);margin-top:2px}
.rubric .lab{font:600 13.5px/1.3 var(--sans);margin-bottom:6px}
.rubric .meter{height:11px}
.rubric .pts{font:700 16px/1 var(--mono);text-align:right}
.rubric .pts small{color:var(--slate);font-weight:500;font-size:12px}
.rubric .det{grid-column:2 / 4;font-size:14px;color:var(--slate)}
.rubric li.total{border-bottom:2px solid var(--ink)}
.keep,.trap{background:var(--card);border:1px solid var(--rule);border-top:3px solid var(--a-fg);padding:16px 18px}
.trap{border-top-color:var(--f-fg)}
.keep h3,.trap h3{font-size:18px;margin-bottom:10px}
.keep ul,.trap ul{list-style:none}
.keep li,.trap li{padding:7px 0 7px 22px;border-top:1px solid #EEE9DF;position:relative;font-size:14.5px}
.keep li::before,.trap li::before{position:absolute;left:0;top:7px;font:700 13px/1.5 var(--mono)}
.keep li::before{content:"+";color:var(--a-fg)}
.trap li::before{content:"x";color:var(--f-fg)}
ol.steps{list-style:none;counter-reset:s;border-top:1px solid var(--ink)}
ol.steps li{counter-increment:s;display:grid;grid-template-columns:46px minmax(0,1fr);gap:12px;padding:14px 0;border-bottom:1px solid var(--rule);font-size:15.5px}
ol.steps li::before{content:counter(s,decimal-leading-zero);font:700 20px/1.2 var(--mono);color:var(--ink)}
.sources{list-style:none;border-top:1px solid var(--rule)}
.sources li{padding:10px 0;border-bottom:1px solid var(--rule);font-size:14.5px;display:flex;justify-content:space-between;gap:16px}
.sources .host{font:500 12px/1.5 var(--mono);color:var(--slate);white-space:nowrap}
.aside-box{background:var(--card);border:1px solid var(--ink);padding:16px 18px;margin-bottom:14px}
.aside-box.dark{background:var(--ink);color:var(--paper);border-color:var(--ink)}
.aside-box.dark a:not(.btn){color:var(--paper)}
.aside-box.dark .kicker{color:#B8BCC2}
.aside-box h3{margin-bottom:8px}
.aside-box p{font-size:14.5px}
.dest-line{display:flex;align-items:center;gap:10px;margin:4px 0 8px}
.dest-line b{font:600 19px/1.2 var(--serif)}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;font:700 14.5px/1.2 var(--sans);padding:11px 15px;border:1px solid var(--ink);background:var(--ink);color:var(--paper);text-decoration:none;cursor:pointer;border-radius:0}
.btn:hover{background:#2A2F35}
.btn.ghost{background:var(--card);color:var(--ink)}
.btn.ghost:hover{background:#F1EDE5}
.btn.inv{background:var(--paper);color:var(--ink);border-color:var(--paper)}
.btn.inv:hover{background:#fff}
.btn.block{display:flex;width:100%}
.btn-row{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.related{list-style:none;border-top:1px solid var(--rule)}
.related li a{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:12px;align-items:center;padding:10px 0;border-bottom:1px solid var(--rule);text-decoration:none}
.related .s{font:700 14px/1 var(--mono)}
.faq details{border-bottom:1px solid var(--rule);padding:12px 0}
.faq summary{cursor:pointer;font:600 16px/1.35 var(--serif)}
.faq details p{margin:8px 0 0;font-size:15px;color:#2B3036}

/* escape + triage */
.triage{background:var(--card);border:1px solid var(--ink)}
.triage-in{padding:16px 18px;border-bottom:1px solid var(--rule);display:grid;grid-template-columns:minmax(0,1fr);gap:8px}
.triage label{font:600 12px/1.2 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--slate)}
.tri-out{padding:18px}
.tri-out[hidden]{display:none}
.tri-top{display:flex;flex-wrap:wrap;align-items:center;gap:10px 18px;margin-bottom:12px}
.tri-top h3{font-size:22px;margin-right:auto}
.tri-top .sc{font:700 20px/1 var(--mono)}
.tri-top .sc small{font-size:12px;color:var(--slate);font-weight:500}
.tri-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:18px}
.tri-warn{background:var(--f-bg);border-left:3px solid var(--f-fg);padding:10px 14px;font-size:14.5px}
.tri-warn b{color:var(--f-fg);display:block;font:700 11px/1.4 var(--mono);letter-spacing:.08em;text-transform:uppercase;margin-bottom:4px}
.tri-warn ul{list-style:none}
.tri-warn li{padding:2px 0}
.tri-empty{padding:18px;color:var(--slate);font-size:14.5px}
.guide-links{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:0;border:1px solid var(--ink);background:var(--card)}
.guide-links a{padding:14px 16px;text-decoration:none;display:block}
.guide-links a+a{border-left:1px solid var(--rule)}
.guide-links a:hover{background:#FBFAF6}
.guide-links b{display:block;font:600 18px/1.2 var(--serif)}
.guide-links span{font:500 12.5px/1.5 var(--mono);color:var(--f-fg)}
.bigclock{display:flex;flex-wrap:wrap;gap:0;border:1px solid var(--ink);background:var(--card);margin-top:16px}
.bigclock div{padding:14px 18px;flex:1 1 180px}
.bigclock div+div{border-left:1px solid var(--rule)}
.bigclock .v{display:block;font:700 28px/1.1 var(--mono);letter-spacing:-.02em}
.bigclock .v.red{color:var(--f-fg)}
.bigclock .k{display:block;font:600 10.5px/1.4 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--slate);margin-bottom:4px}
.timeline{list-style:none;border-left:2px solid var(--ink);margin-left:6px}
.timeline li{position:relative;padding:0 0 18px 22px}
.timeline li::before{content:"";position:absolute;left:-7px;top:5px;width:12px;height:12px;background:var(--paper);border:2px solid var(--ink)}
.timeline li.hot::before{background:var(--f-fg);border-color:var(--f-fg)}
.timeline .d{font:700 14px/1.3 var(--mono);display:block}
.timeline li.hot .d{color:var(--f-fg)}

/* pros */
.notice{border:1px solid var(--ink);background:var(--card);display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:18px;align-items:center;padding:16px 18px}
.notice .seal{font:700 12px/1.2 var(--mono);letter-spacing:.08em;text-transform:uppercase;border:2px solid var(--ink);padding:10px 12px;text-align:center}
.notice .seal b{display:block;font-size:24px;letter-spacing:0}
.notice p{margin:0;font-size:15px}
.form{background:var(--card);border:1px solid var(--ink);padding:20px}
.form-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px 16px}
.field{display:flex;flex-direction:column;gap:6px}
.field.full{grid-column:1 / -1}
.field label{font:600 12px/1.2 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--slate)}
.field textarea{min-height:110px;resize:vertical;line-height:1.45}
.field .hint{font-size:12.5px;color:var(--slate)}
.req-out{margin-top:18px;border-top:2px solid var(--ink);padding-top:16px}
.req-out[hidden]{display:none}
.req-out textarea{width:100%;min-height:190px;font:500 13.5px/1.5 var(--mono);background:var(--paper);border:1px solid var(--rule);padding:12px;color:var(--ink);resize:vertical}
.copied{font:600 12.5px/1 var(--mono);color:var(--a-fg);margin-left:6px}
.getlisted{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:18px;align-items:center;background:var(--ink);color:var(--paper);padding:22px}
.getlisted h2{font-size:clamp(20px,2.4vw,27px)}
.getlisted p{margin:8px 0 0;color:#C9CDD2}
.pricing{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:18px}
.price{background:var(--card);border:1px solid var(--ink);padding:22px;display:flex;flex-direction:column}
.price.feat{border-width:2px;box-shadow:6px 6px 0 var(--ink)}
.price .amt{font:700 40px/1 var(--mono);letter-spacing:-.03em;margin:12px 0 4px}
.price .amt small{font-size:15px;color:var(--slate);font-weight:500;letter-spacing:0}
.price ul{list-style:none;margin:14px 0 18px;border-top:1px solid var(--rule)}
.price li{padding:8px 0 8px 20px;border-bottom:1px solid var(--rule);font-size:14.5px;position:relative}
.price li::before{content:"+";position:absolute;left:0;font:700 13px/1.6 var(--mono);color:var(--a-fg)}
.price .btn{margin-top:auto}
.demand td:first-child{font-weight:700}
.num-list{list-style:none;counter-reset:n}
.num-list li{counter-increment:n;display:grid;grid-template-columns:54px minmax(0,1fr);gap:12px;padding:14px 0;border-top:1px solid var(--rule)}
.num-list li::before{content:counter(n,decimal-leading-zero);font:700 22px/1.1 var(--mono)}
.num-list b{display:block;font:600 17px/1.3 var(--serif);margin-bottom:3px}
.num-list p{margin:0;font-size:14.5px;color:var(--slate)}
.prose h2{margin:28px 0 10px}
.prose p,.prose li{font-size:16.5px;max-width:70ch}
.prose ul.dash{list-style:none}
.prose ul.dash li{padding:4px 0 4px 18px;position:relative}
.prose ul.dash li::before{content:"-";position:absolute;left:0;font-family:var(--mono);color:var(--slate)}
.page-head{padding:22px 0 18px;border-bottom:2px solid var(--ink)}
.page-head .dek{font:400 19px/1.45 var(--serif);color:#2B3036;max-width:62ch;margin:10px 0 0}
.stats{display:flex;flex-wrap:wrap;border:1px solid var(--rule);background:var(--card)}
.stats div{flex:1 1 160px;padding:14px 16px}
.stats div+div{border-left:1px solid var(--rule)}
.stats b{display:block;font:700 30px/1 var(--mono)}
.stats span{font-size:13px;color:var(--slate)}
.stats b .cd{font:inherit;color:var(--f-fg)}

/* footer */
.foot{border-top:1px solid var(--ink);margin-top:40px;padding:26px 0 34px;font-size:13.5px;color:var(--slate)}
.foot .cols{display:grid;grid-template-columns:minmax(0,1.4fr) repeat(3,minmax(0,1fr));gap:24px}
.foot b{color:var(--ink);font:700 12px/1.4 var(--mono);letter-spacing:.06em;text-transform:uppercase;display:block;margin-bottom:8px}
.foot ul{list-style:none}
.foot li{padding:3px 0}
.foot a{color:var(--slate)}
.foot .legal{margin-top:22px;padding-top:14px;border-top:1px solid var(--rule);font-size:12px;line-height:1.6;max-width:110ch}

/* responsive */
@media (max-width:980px){
  .sb-cols,.sb-btn{grid-template-columns:28px minmax(0,1fr) 46px 120px 84px}
  .sb-cols span:nth-child(6),.sb-chev{display:none}
  .sb-cols span:last-child{padding-right:0}
  .grid-main{grid-template-columns:minmax(0,1fr)}
  .rb-mini{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media (max-width:760px){
  .wrap{padding:0 14px}
  body{font-size:15.5px}
  .ticker{font-size:11.5px}
  .ticker .wrap{height:30px;gap:10px}
  .ticker .go{display:none}
  .mast .wrap{flex-wrap:wrap;gap:0;min-height:0;padding-top:9px}
  .logo{font-size:21px}
  .logo .tag{display:none}
  .nav{width:100%;overflow-x:auto;margin:4px -14px 0;padding:0 8px;scrollbar-width:none}
  .nav::-webkit-scrollbar{display:none}
  .nav a{font-size:13px;padding:9px 8px;white-space:nowrap}
  .hero{padding:14px 0 10px}
  .hero h1{font-size:27px}
  .hero .dek{font-size:14.5px;margin-top:6px;line-height:1.45}
  .paths{margin-top:12px}
  .paths a{padding:9px 11px}
  .paths .q{font-size:10px}
  .paths .a{font-size:14.5px}
  .paths .arr{display:none}
  section{padding:26px 0}
  .sb-head{margin-bottom:8px}
  .sb-head p{display:none}
  .sb-tools input{font-size:16px;padding:9px 11px;min-height:40px}
  .sb-tools select{font-size:13px;padding:9px 6px;min-height:40px;max-width:40%}
  .pill{padding:7px 9px;font-size:12.5px}
  .sb-cols{display:none}
  .sb-list{border-top:1px solid var(--rule)}
  .sb-btn{grid-template-columns:minmax(0,1fr) 40px 32px;gap:10px;padding:9px 96px 9px 12px}
  .sb-rank,.sb-score .meter,.sb-diff{display:none}
  .sb-score b{min-width:0}
  .sb-link{top:10px;right:10px;font-size:12px;padding:7px 8px}
  .sb-link .full{display:none}
  .sb-detail{padding:4px 12px 14px}
  .rb-mini{grid-template-columns:minmax(0,1fr)}
  .spot,.guide-links,.dests,.pricing,.grid2,.tri-grid,.form-grid{grid-template-columns:minmax(0,1fr)}
  .spot article+article,.guide-links a+a{border-left:0;border-top:1px solid var(--rule)}
  .rc-head{grid-template-columns:minmax(0,1fr) 108px;gap:14px;padding:14px 0 18px}
  .rc-head .verdict{font-size:16.5px;grid-column:1 / -1}
  .stamp{padding:10px 8px}
  .stamp .letter{font-size:40px;padding:4px 0}
  .stamp .sc{font-size:17px}
  .rubric li{grid-template-columns:minmax(0,1fr) 58px}
  .rubric .bar{grid-column:1 / -1;order:3}
  .rubric .det{grid-column:1 / -1;order:4}
  .notice,.getlisted{grid-template-columns:minmax(0,1fr)}
  .foot .cols{grid-template-columns:1fr 1fr}
  .bigclock{display:grid;grid-template-columns:1fr 1fr}
  .bigclock div{padding:10px 12px}
  .bigclock div+div{border-left:0}
  .bigclock div:nth-child(even){border-left:1px solid var(--rule)}
  .bigclock div:nth-child(n+3){border-top:1px solid var(--rule)}
  .bigclock .v{font-size:19px}
  .hide-m{display:none}
  .sources li{flex-direction:column;gap:2px}
  .page-head .dek{font-size:16.5px}
}
@media (prefers-reduced-motion:reduce){*{scroll-behavior:auto!important}}
@media print{.ticker,.nav,.paths,.foot,.sb-tools,.pills{display:none}}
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
  function gclass(g){ g = g.toUpperCase(); if (g[0] === "A") return "g-a"; if (g[0] === "B") return "g-b"; if (g === "C") return "g-c"; if (g === "D") return "g-d"; return "g-f"; }
  function readData(id){ var el = document.getElementById(id); return el ? JSON.parse(el.textContent) : null; }
  function param(k){ try { return new URLSearchParams(location.search).get(k); } catch (e) { return null; } }

  /* live countdowns */
  $$("[data-deadline]").forEach(function(el){ el.textContent = daysLabel(el.getAttribute("data-deadline")); });

  /* scoreboard */
  var sb = $("#scoreboard");
  if (sb) {
    var list = $(".sb-list", sb), rows = $$(".sb-row", list), q = $("#sb-q", sb), sortSel = $("#sb-sort", sb);
    var pills = $$(".pill", sb), empty = $(".sb-empty", sb), count = $("#sb-count", sb), cat = "All";
    function apply(){
      var term = (q.value || "").trim().toLowerCase(), mode = sortSel.value, shown = 0;
      var sorted = rows.slice().sort(function(a, b){
        var sa = +a.dataset.score, sb2 = +b.dataset.score;
        if (mode === "risk") return sa - sb2 || a.dataset.name.localeCompare(b.dataset.name);
        if (mode === "alpha") return a.dataset.name.localeCompare(b.dataset.name);
        return sb2 - sa || a.dataset.name.localeCompare(b.dataset.name);
      });
      sorted.forEach(function(r){
        var ok = (cat === "All" || r.dataset.cat === cat) && (!term || r.dataset.search.indexOf(term) !== -1);
        r.hidden = !ok;
        if (ok) { shown++; $(".sb-rank", r).textContent = (shown < 10 ? "0" : "") + shown; }
        list.appendChild(r);
      });
      empty.hidden = shown !== 0;
      count.textContent = shown + " of " + rows.length + " builders";
    }
    q.addEventListener("input", apply);
    sortSel.addEventListener("change", apply);
    pills.forEach(function(p){
      p.addEventListener("click", function(){
        cat = p.dataset.cat;
        pills.forEach(function(x){ x.setAttribute("aria-pressed", x === p ? "true" : "false"); });
        apply();
      });
    });
    rows.forEach(function(r){
      var btn = $(".sb-btn", r), det = $(".sb-detail", r);
      btn.addEventListener("click", function(){
        var open = btn.getAttribute("aria-expanded") === "true";
        btn.setAttribute("aria-expanded", open ? "false" : "true");
        det.hidden = open;
        $(".sb-chev", r).textContent = open ? "Rubric +" : "Close -";
      });
    });
    var pre = param("q"); if (pre) { q.value = pre; }
    apply();
  }

  /* exit triage */
  var tri = $("#triage");
  if (tri) {
    var data = readData("lii-builders"), sel = $("#tri-pick", tri), out = $("#tri-out", tri), none = $("#tri-empty", tri);
    var map = {}; data.forEach(function(b){ map[b.slug] = b; });
    function render(){
      var b = map[sel.value];
      if (!b) { out.hidden = true; none.hidden = false; return; }
      none.hidden = true; out.hidden = false;
      var dl = b.shutdown ? '<div class="tri-warn" style="margin-bottom:12px"><b>' + esc(b.status) + "</b>" + esc(b.verdict) + "</div>" : "";
      out.innerHTML =
        '<div class="tri-top"><h3>' + esc(b.short) + '</h3><span class="grade ' + gclass(b.grade) + '">' + esc(b.grade) + "</span>" +
        '<span class="sc">' + b.score + "<small>/100</small></span>" +
        '<span class="status' + (b.shutdown ? " st-alert" : "") + '">Export: ' + esc(b.difficulty) + "</span></div>" + dl +
        '<div class="tri-grid"><div><div class="tri-warn"><b>What stays trapped</b><ul>' +
        b.trapped.map(function(t){ return "<li>" + esc(t) + "</li>"; }).join("") + "</ul></div>" +
        '<p class="kicker" style="margin-top:16px">Recommended A-rated exit</p>' +
        '<p><span class="grade ' + gclass(b.exit.grade) + '">' + esc(b.exit.grade) + '</span> <a href="' + esc(b.exit.url) + '" target="_blank" rel="noopener"><b>' + esc(b.exit.name) + "</b></a><br><span class=\"muted small\">" + esc(b.exit.tagline) + "</span></p></div>" +
        '<div><p class="kicker">First 3 escape steps</p><ol class="steps">' +
        b.steps.map(function(s){ return "<li><span>" + esc(s) + "</span></li>"; }).join("") + "</ol></div></div>" +
        '<div class="btn-row"><a class="btn" href="/pros/?builder=' + encodeURIComponent(b.slug) + '#match">Match me with a Migration Pro</a>' +
        '<a class="btn ghost" href="/builders/' + b.slug + '/">Full report card</a>' +
        (b.guide ? '<a class="btn ghost" href="' + b.guide + '">Shutdown escape guide</a>' : "") + "</div>";
    }
    sel.addEventListener("change", function(){
      render();
      if (history.replaceState) history.replaceState(null, "", sel.value ? "?b=" + sel.value + "#triage" : location.pathname);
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
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(done, function(){ fallback(); });
      } else { fallback(); }
      function fallback(){
        var t = document.createElement("textarea"); t.value = text; t.setAttribute("readonly", "");
        t.style.position = "fixed"; t.style.opacity = "0"; document.body.appendChild(t); t.select();
        try { document.execCommand("copy"); done(); } catch (e) {}
        document.body.removeChild(t);
      }
    });
  });
})();
"""

FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" fill="#14171A"/><rect x="5" y="5" width="54" height="54" fill="none" stroke="#F7F4EE" stroke-width="2"/><text x="32" y="44" text-anchor="middle" font-family="Georgia,serif" font-weight="700" font-size="34" fill="#F7F4EE">Li</text></svg>"""


def asset_hash(s):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:10]


CSS_V = asset_hash(CSS)
JS_V = asset_hash(JS)

FONTS = ("https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600;9..144,700"
         "&family=JetBrains+Mono:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap")

NAV = [("Index", "/"), ("Emergency Escape", "/escape/"), ("Migration Pros", "/pros/"),
       ("Methodology", "/methodology/"), ("About", "/about/")]


# ----------------------------------------------------------------- layout

def ticker():
    items = []
    for slug in GUIDE_ORDER:
        g = GUIDES[slug]
        when = fmt_date(g["deadline"])
        if days_until(g["deadline"]) >= 0:
            tail = f' (<b>{countdown(g["deadline"])}</b>)'
        else:
            tail = ""
        items.append(f'<a class="item" href="/escape/{slug}/">{esc(g["ticker"])} {esc(when)}{tail}</a>')
    sep = '<span class="dot" aria-hidden="true">/</span>'
    return ('<div class="ticker" role="region" aria-label="Shutdown deadlines"><div class="wrap">'
            '<span class="flag">SHUTDOWN WATCH</span>' + sep.join(items)
            + '<a class="go" href="/escape/">Emergency Escape</a></div></div>')


def masthead(active):
    links = []
    for name, href in NAV:
        cur = ' aria-current="page"' if href == active else ""
        cls = ' class="urgent"' if href == "/escape/" and active != "/escape/" else ""
        links.append(f'<a href="{href}"{cur}{cls}>{esc(name)}</a>')
    return ('<header class="mast"><div class="wrap">'
            '<a class="logo" href="/">LockInIndex<span class="tag">Ownership grades for AI builders</span></a>'
            '<nav class="nav" aria-label="Primary">' + "".join(links) + "</nav></div></header>")


def footer():
    return f"""<footer class="foot"><div class="wrap">
<div class="cols">
<div><b>LockInIndex</b><p>Independent ownership grades and exit guides for AI website and app builders. Published by {esc(PUBLISHER)}. Edited by {esc(EDITOR)} ({esc(HANDLE)}).</p><p><a href="mailto:{EMAIL}">{EMAIL}</a></p></div>
<div><b>Index</b><ul><li><a href="/">Lock-In Scoreboard</a></li><li><a href="/methodology/">Methodology</a></li><li><a href="/data/builders.json">Dataset (JSON)</a></li></ul></div>
<div><b>Escape</b><ul><li><a href="/escape/">Exit triage</a></li><li><a href="/escape/rocket-new/">Rocket.new</a></li><li><a href="/escape/anything/">Anything</a></li><li><a href="/escape/mocha/">Mocha</a></li></ul></div>
<div><b>Pros</b><ul><li><a href="/pros/">Find a Migration Pro</a></li><li><a href="/pros/get-listed/">Get listed</a></li><li><a href="/about/">About</a></li></ul></div>
</div>
<p class="legal">Grades reflect each platform's public documentation and official notices as of the verified date shown on every report card, and are re-verified twice a month. Platforms change their terms; confirm current export options with the vendor before you migrate. Grades are editorial opinion, are never sold, and are not influenced by Migration Pro listings, which are paid placements. Product names belong to their owners; LockInIndex is not affiliated with any graded platform. Corrections: <a href="mailto:{EMAIL}">{EMAIL}</a>. &copy; 2026 {esc(PUBLISHER)}.</p>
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
<meta name="theme-color" content="#F7F4EE">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{url}">
<meta name="twitter:card" content="summary">
<meta name="twitter:site" content="{HANDLE}">
<meta name="author" content="{esc(EDITOR)}">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{FONTS.replace('&', '&amp;')}">
<link rel="stylesheet" href="/assets/site.css?v={CSS_V}">
<link rel="alternate" type="text/plain" title="LLM summary" href="/llms.txt">
{lds}
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
{ticker()}
{masthead(active)}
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


# ----------------------------------------------------------------- shared blocks

def rubric_mini(b):
    cells = []
    for key, label, mx, _ in RUBRIC:
        r = b["rubric"][key]
        cells.append(
            f'<div><div class="top"><span>{esc(label)}</span><b>{r["score"]}/{r["max"]}</b></div>'
            f'{meter(r["score"], r["max"])}<em>{esc(r["label"])}</em></div>')
    return '<div class="rb-mini">' + "".join(cells) + "</div>"


def scoreboard():
    ordered = sorted(BUILDERS, key=lambda b: (-b["score"], b["name"]))
    counts = {c: sum(1 for b in BUILDERS if b["category"] == c) for c in CATEGORIES}
    pills = ['<button type="button" class="pill" data-cat="All" aria-pressed="true">All'
             f'<span class="n">{len(BUILDERS)}</span></button>']
    for c in CATEGORIES:
        alert = " alert" if c == "Shutdown Watch" else ""
        pills.append(f'<button type="button" class="pill{alert}" data-cat="{esc(c)}" aria-pressed="false">'
                     f'{esc(c)}<span class="n">{counts[c]}</span></button>')
    rows = []
    for i, b in enumerate(ordered, 1):
        search = " ".join([b["name"], b["verdict"], b["summary"], b["category"], b["grade"], b["status"]]).lower()
        diff_cls = " urgent" if b["export_difficulty"] in ("Urgent", "Closed") else ""
        shut = " shut" if is_shutdown(b) else ""
        sub = b["category"]
        if b["shutdown_date"]:
            sub = f'{b["status"].title()}: {fmt_date(b["shutdown_date"])}'
        guide = (f' <a href="/escape/{b["slug"]}/">Shutdown escape guide</a>'
                 if b["slug"] in GUIDES else "")
        dest = DESTS[b["recommended_exit"]]
        rows.append(f"""<li class="sb-row{shut}" data-name="{esc(b['name'].lower())}" data-score="{b['score']}" data-cat="{esc(b['category'])}" data-search="{esc(search)}">
<button type="button" class="sb-btn" aria-expanded="false" aria-controls="rb-{b['slug']}">
<span class="sb-rank">{i:02d}</span>
<span><span class="sb-name">{esc(b['name'])}</span><span class="sb-sub">{esc(sub)}</span></span>
{grade_badge(b['grade'])}
<span class="sb-score">{meter(b['score'], 100, gclass(b['grade']))}<b>{b['score']}</b></span>
<span class="sb-diff{diff_cls}">{esc(b['export_difficulty'])}</span>
<span class="sb-chev">Rubric +</span>
</button>
<a class="sb-link" href="/builders/{b['slug']}/"><span class="full">Full </span>Report Card</a>
<div class="sb-detail" id="rb-{b['slug']}" hidden>
<p>{esc(b['verdict'])}</p>
{rubric_mini(b)}
<div class="links"><a href="/builders/{b['slug']}/">Full Report Card</a>{guide} <a href="/escape/?b={b['slug']}#triage">60-second exit triage</a> <span class="muted">Best exit: {esc(dest['name'])} ({esc(dest['grade'])})</span></div>
</div>
</li>""")
    return f"""<section class="sb" id="scoreboard" aria-labelledby="sb-title">
<div class="wrap">
<div class="sb-head"><h2 id="sb-title">The Lock-In Index Scoreboard</h2><p class="small muted mono">Verified {esc(fmt_date(VERIFIED))}</p></div>
<div class="sb-tools">
<input id="sb-q" type="search" placeholder="Search builders or verdicts (try: password, GitHub)" aria-label="Search builders by name or verdict" autocomplete="off">
<select id="sb-sort" aria-label="Sort builders">
<option value="score">Ownership Score: High-Low</option>
<option value="risk">Highest Lock-In Risk First</option>
<option value="alpha">Alphabetical</option>
</select>
</div>
<div class="pills" role="group" aria-label="Filter by category">{''.join(pills)}</div>
<div class="sb-cols" aria-hidden="true"><span>#</span><span>Builder</span><span>Grade</span><span>Ownership Score</span><span>Export</span><span>Rubric</span></div>
<ol class="sb-list">
{''.join(rows)}
</ol>
<div class="sb-empty" hidden>No builder matches that search. Try a platform name, or a word like "export" or "GitHub".</div>
<div class="sb-foot"><span id="sb-count">{len(BUILDERS)} of {len(BUILDERS)} builders</span><span>Tap any row for the 6-point rubric. <a href="/methodology/">How grades work</a></span></div>
</div>
</section>"""


def pro_cta_box(b):
    sn = short_name(b)
    return f"""<div class="aside-box dark">
<p class="kicker">Path 2: hand it off</p>
<h3>Need a Pro to Move Your {esc(sn)} Site?</h3>
<p>Send one free triage request with your builder, deadline, and budget. It is matched to a verified Migration Pro who supports {esc(sn)}.</p>
<div class="btn-row"><a class="btn inv" href="/pros/?builder={b['slug']}#match">Match me with a Migration Pro</a>
<a class="btn ghost" href="/escape/?b={b['slug']}#triage">Run the 60-second triage</a></div>
</div>"""


def dest_box(b):
    d = DESTS[b["recommended_exit"]]
    return f"""<div class="aside-box">
<p class="kicker">Path 1: move it yourself</p>
<h3>Recommended A-Rated Destination</h3>
<div class="dest-line">{grade_badge(d['grade'])}<b>{esc(d['name'])}</b></div>
<p>{esc(d['tagline'])}.</p>
{ext(d['url'], 'Go to ' + d['name'], 'btn block')}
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
    return (f'<div class="grid2"><div class="keep"><h3>What You Keep</h3><ul>{keep}</ul></div>'
            f'<div class="trap"><h3>What Stays Trapped</h3><ul>{trap}</ul></div></div>')


def steps_list(b):
    return '<ol class="steps">' + "".join(f"<li><span>{esc(s)}</span></li>" for s in b["escape_steps"]) + "</ol>"


# ----------------------------------------------------------------- pages

def build_home():
    n = len(BUILDERS)
    shut = [b for b in BUILDERS if is_shutdown(b)]
    df = sum(1 for b in BUILDERS if b["grade"] in ("D", "F"))
    hero = f"""<div class="hero"><div class="wrap">
<p class="kicker">The Lock-In Index &middot; {n} builders graded<span class="hide-m"> &middot; Verified {esc(fmt_date(VERIFIED))}</span></p>
<h1>Can you take your app with you when you leave?</h1>
<p class="dek">Ownership grades for {n} AI website and app builders on code, data, auth, DNS, self-hosting, and cancellation. <b>{df} earn a D or F. {len(shut)} are shutting down or already gone.</b></p>
<div class="paths">
<a href="#destinations"><span><span class="q">Moving it yourself?</span><span class="a">Compare A-rated open stacks</span></span><span class="arr" aria-hidden="true">&darr;</span></a>
<a class="pro" href="/pros/"><span><span class="q">Need a pro to move it?</span><span class="a">Hire a Migration Pro</span></span><span class="arr" aria-hidden="true">&rarr;</span></a>
</div>
</div></div>"""

    cards = []
    for slug in GUIDE_ORDER:
        b, g = BY_SLUG[slug], GUIDES[slug]
        if days_until(g["deadline"]) >= 0:
            when_sub = f'{esc(g["event"])} &middot; {countdown(g["deadline"])} left'
        else:
            when_sub = f'{esc(g["event"])} &middot; window closed'
        cards.append(f"""<article>
<div>{status_badge(b)} {grade_badge(b['grade'])}</div>
<h3>{esc(short_name(b))}</h3>
<div class="when">{esc(fmt_date(g['deadline']))}<small>{when_sub}</small></div>
<p>{esc(b['summary'])}</p>
<a class="go" href="/escape/{slug}/">{esc(short_name(b))} escape guide &rarr;</a>
</article>""")
    spotlight = f"""<section id="shutdown-watch" class="rule-top"><div class="wrap">
<div class="sec-head"><h2>Shutdown Watch</h2><p class="small"><a href="/escape/">All deadlines and exit triage</a></p></div>
<div class="spot">{''.join(cards)}</div>
</div></section>"""

    dests = []
    for key, d in DESTS.items():
        if not d["grade"].startswith("A"):
            continue
        dests.append(f'<a href="{esc(d["url"])}" target="_blank" rel="noopener"><span class="row"><b>{esc(d["name"])}</b>{grade_badge(d["grade"])}</span><span class="t">{esc(d["tagline"])}</span></a>')
    dest_sec = f"""<section id="destinations" class="rule-top"><div class="wrap">
<div class="sec-head"><h2>A-Rated Open Stacks to Move To</h2><p class="small muted">Recommended exits on every report card</p></div>
<div class="dests">{''.join(dests)}</div>
<div class="btn-row" style="margin-top:16px"><a class="btn" href="/escape/">Find my exit in 60 seconds</a><a class="btn ghost" href="/pros/">Or hire a Migration Pro</a></div>
</div></section>"""

    weights = "".join(
        f'<tr><td>{esc(lab)}</td><td class="num">{mx}</td><td class="muted">{esc(q)}</td></tr>'
        for _, lab, mx, q in RUBRIC)
    method = f"""<section class="rule-top"><div class="wrap">
<div class="sec-head"><h2>Six questions, 100 points</h2><p class="small"><a href="/methodology/">Full methodology</a></p></div>
<div class="ledger-scroll"><table class="ledger"><thead><tr><th>Rubric category</th><th class="num">Points</th><th>What we check</th></tr></thead><tbody>{weights}</tbody></table></div>
</div></section>"""

    body = hero + scoreboard() + spotlight + dest_sec + method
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
        rub.append(f"""<li><div class="cat">{esc(label)}<small>/{mx} points</small></div>
<div class="bar"><div class="lab">{esc(r['label'])}</div>{meter(r['score'], r['max'])}</div>
<div class="pts">{r['score']}<small>/{r['max']}</small></div>
<p class="det">{esc(r['detail'])}</p></li>""")
    rub.append(f'<li class="total"><div class="cat">Ownership Score<small>sum of six categories</small></div>'
               f'<div class="bar">{meter(total, 100, gclass(b["grade"]))}</div><div class="pts">{total}<small>/100</small></div></li>')

    alert = ""
    if b["slug"] in GUIDES:
        g = GUIDES[b["slug"]]
        left = (f' &middot; {countdown(g["deadline"])} left' if days_until(g["deadline"]) >= 0 else "")
        alert = (f'<div class="alertbar"><span class="mono">{esc(g["event"])}: {esc(fmt_date(g["deadline"]))}{left}</span>'
                 f'<a href="/escape/{b["slug"]}/">Open the {esc(sn)} escape guide</a></div>')

    related = sorted([x for x in BUILDERS if x["category"] == b["category"] and x["slug"] != b["slug"]],
                     key=lambda x: -x["score"])
    rel_html = ""
    if related:
        rel_html = '<div class="aside-box"><p class="kicker">Also in ' + esc(b["category"]) + '</p><ul class="related">' + "".join(
            f'<li><a href="/builders/{x["slug"]}/"><span>{esc(x["name"])}</span>{grade_badge(x["grade"])}<span class="s">{x["score"]}</span></a></li>'
            for x in related) + "</ul></div>"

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

    body = f"""<div class="wrap">
{crumbs([('Index', '/'), (b['category'], '/#scoreboard'), (sn, path)])}
<header class="rc-head">
<div>
<p class="kicker">{esc(b['category'])} &middot; Report Card</p>
<h1>{esc(b['name'])}</h1>
<p class="verdict">{esc(b['verdict'])}</p>
<div class="facts"><span>Ownership Score <b>{b['score']}/100</b></span><span>Status {status_badge(b)}</span><span>Export difficulty <b>{esc(b['export_difficulty'])}</b></span><span>Verified <b>{esc(b['verified_date'])}</b></span></div>
{alert}
</div>
<div class="stamp {gclass(b['grade'])}" aria-label="Grade {esc(b['grade'])}, {b['score']} out of 100">
<span class="k">Lock-In Grade</span>
<span class="letter">{esc(b['grade'])}</span>
<span class="sc">{b['score']}<small>/100</small></span>
</div>
</header>
<div class="grid-main" style="margin-top:26px">
<div>
<section style="padding-top:0"><div class="sec-head"><h2>6-Point Ownership Scorecard</h2><p class="small"><a href="/methodology/">Rubric</a></p></div>
<ol class="rubric">{''.join(rub)}</ol></section>
<section style="padding-top:6px"><div class="sec-head"><h2>The Ledger</h2></div>{keep_trap(b)}</section>
<section style="padding-top:6px"><div class="sec-head"><h2>Step-by-Step Escape Checklist</h2></div>{steps_list(b)}</section>
<section style="padding-top:6px"><div class="sec-head"><h2>Verified Official Sources</h2><p class="small mono muted">Checked {esc(b['verified_date'])}</p></div>{sources_list(b)}</section>
<section class="faq" style="padding-top:6px"><div class="sec-head"><h2>{esc(sn)} Ownership Questions</h2></div>{faq_html}</section>
</div>
<aside>
{dest_box(b)}
{pro_cta_box(b)}
{rel_html}
</aside>
</div>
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
        trs.append(f'<tr class="{"past" if past else ""}"><td><a href="/builders/{slug}/"><b>{esc(short_name(b))}</b></a></td>'
                   f'<td>{esc(ev)}</td><td class="date">{esc(fmt_date(iso))}</td><td class="num">{left}</td>'
                   f'<td><a href="/escape/{slug}/">Escape guide</a></td></tr>')

    opts = []
    for c in CATEGORIES:
        group = sorted([b for b in BUILDERS if b["category"] == c], key=lambda x: x["name"].lower())
        opts.append(f'<optgroup label="{esc(c)}">' + "".join(
            f'<option value="{b["slug"]}">{esc(b["name"])}</option>' for b in group) + "</optgroup>")

    glinks = []
    for slug in GUIDE_ORDER:
        b, g = BY_SLUG[slug], GUIDES[slug]
        left = (f'{countdown(g["deadline"])} left' if days_until(g["deadline"]) >= 0 else "Window closed: recovery steps")
        glinks.append(f'<a href="/escape/{slug}/"><b>{esc(short_name(b))} escape guide</b>'
                      f'<span>{esc(g["event"])} {esc(fmt_date(g["deadline"]))} &middot; {left}</span></a>')

    body = f"""<div class="wrap">
<header class="page-head">
<p class="kicker">Emergency Escape &middot; Verified {esc(fmt_date(VERIFIED))}</p>
<h1>Get your app out before the deadline.</h1>
<p class="dek">Two AI builders shut off hosting in the next {days_until('2027-01-04')} days. Pick your builder for the trapped-data warning, the first three exit steps, and an A-rated place to land.</p>
</header>
<section style="padding-top:22px" id="deadlines"><div class="sec-head"><h2>Active Shutdown Deadlines</h2><p class="small mono muted">Days left update live</p></div>
<div class="ledger-scroll"><table class="ledger"><thead><tr><th>Platform</th><th>What happens</th><th>Date</th><th class="num">Left</th><th>Guide</th></tr></thead><tbody>{''.join(trs)}</tbody></table></div>
</section>
<section id="triage" style="padding-top:6px"><div class="sec-head"><h2>60-Second Exit Triage</h2><p class="small muted">All {len(BUILDERS)} graded builders</p></div>
<div class="triage">
<div class="triage-in"><label for="tri-pick">Which builder is your app on?</label>
<select id="tri-pick"><option value="">Choose a builder</option>{''.join(opts)}</select></div>
<div id="tri-empty" class="tri-empty">Pick a builder to see its grade, what stays trapped, and the first three steps out.</div>
<div id="tri-out" class="tri-out" hidden aria-live="polite"></div>
</div>
</section>
<section style="padding-top:6px"><div class="sec-head"><h2>Shutdown Escape Guides</h2></div>
<div class="guide-links">{''.join(glinks)}</div>
<div class="btn-row" style="margin-top:16px"><a class="btn" href="/pros/#match">Match me with a Migration Pro</a><a class="btn ghost" href="/#scoreboard">Compare all grades</a></div>
</section>
</div>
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
        hot = " hot" if days_until(iso) >= 0 else ""
        status = f' &middot; {countdown(iso)} left' if days_until(iso) >= 0 else " &middot; passed"
        tl.append(f'<li class="{hot.strip()}"><span class="d">{esc(fmt_date(iso))}{status}</span>{esc(ev)}</li>')

    future = [(iso, ev) for iso, ev in g["timeline"] if days_until(iso) >= 0]
    if future:
        nxt = future[0][0]
        clock = (f'<div><span class="k">Next deadline</span><span class="v red">{esc(fmt_date(nxt))}</span></div>'
                 f'<div><span class="k">Days left</span><span class="v red">{countdown(nxt)}</span></div>')
    else:
        clock = (f'<div><span class="k">Shut down</span><span class="v red">{esc(fmt_date(g["deadline"]))}</span></div>')
    clock += (f'<div><span class="k">Ownership grade</span><span class="v">{esc(b["grade"])} &middot; {b["score"]}/100</span></div>'
              f'<div><span class="k">Status</span><span class="v" style="font-size:18px">{esc(b["status"])}</span></div>')

    extra = ""
    if slug == "mocha":
        extra = f"""<div class="alertbar"><span>Moved your Mocha app to Anything? Anything hosting ends {esc(fmt_date('2027-01-04'))} ({countdown('2027-01-04')} left) and unexported projects are deleted {esc(fmt_date('2027-03-04'))}.</span><a href="/escape/anything/">Open the Anything escape guide</a></div>"""

    body = f"""<div class="wrap">
{crumbs([('Index', '/'), ('Emergency Escape', '/escape/'), (sn, path)])}
<header class="page-head" style="padding-top:12px">
<p class="kicker">Shutdown Escape Guide &middot; Verified {esc(fmt_date(b['verified_date']))}</p>
<h1>{esc(g['h1'])}</h1>
<p class="dek">{esc(b['verdict'])}</p>
<div class="bigclock">{clock}</div>
{extra}
</header>
<div class="grid-main" style="margin-top:26px">
<div>
<section style="padding-top:0"><div class="sec-head"><h2>Priority Backup Steps</h2><p class="small muted">Do these in order</p></div>{steps_list(b)}</section>
<section style="padding-top:6px"><div class="sec-head"><h2>Shutdown Timeline</h2></div><ol class="timeline">{''.join(tl)}</ol></section>
<section style="padding-top:6px"><div class="sec-head"><h2>What You Keep, What Stays Trapped</h2></div>{keep_trap(b)}</section>
<section style="padding-top:6px"><div class="sec-head"><h2>Sources</h2><p class="small mono muted">Checked {esc(b['verified_date'])}</p></div>{sources_list(b)}
<p class="small" style="margin-top:12px"><a href="/builders/{slug}/">Full {esc(sn)} report card with the 6-point rubric</a></p></section>
</div>
<aside>
<div class="aside-box dark">
<p class="kicker">Migration Pro rescue</p>
<h3>Out of time? Hand the move to a pro.</h3>
<p>Send your project URL, deadline, and budget in one free triage request. It is matched to a verified Migration Pro who handles {esc(sn)} exits.</p>
<div class="btn-row"><a class="btn inv" href="/pros/?builder={slug}#match">Match me with a Migration Pro</a></div>
</div>
{dest_box(b)}
<div class="aside-box"><p class="kicker">Other shutdowns</p><ul class="related">{''.join(f'<li><a href="/escape/{s}/"><span>{esc(short_name(BY_SLUG[s]))}</span><span class="s">{esc(fmt_date(GUIDES[s]["deadline"]))}</span></a></li>' for s in GUIDE_ORDER if s != slug)}</ul></div>
</aside>
</div>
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


def build_pros():
    path = "/pros/"
    opts = []
    for c in CATEGORIES:
        group = sorted([b for b in BUILDERS if b["category"] == c], key=lambda x: x["name"].lower())
        opts.append(f'<optgroup label="{esc(c)}">' + "".join(
            f'<option value="{b["slug"]}">{esc(b["name"])}</option>' for b in group) + "</optgroup>")
    founding = STRIPE["founding_pro_monthly"]
    body = f"""<div class="wrap">
<header class="page-head">
<p class="kicker">Migration Pros Directory</p>
<h1>Get a verified pro to move your app off a closing or locked-in builder.</h1>
<p class="dek">Tell us the builder, the deadline, and the budget. One free triage request, matched to a verified pro who supports that platform.</p>
</header>
<section style="padding-top:20px">
<div class="notice"><div class="seal">Cohort<b>10</b>seats</div>
<p><b>Founding Cohort Open.</b> The first 10 verified Migration Pros lock in {esc(founding['price'])} Founding Pricing. Listings publish only after verification, so you will not find placeholder agencies here.</p>
<a class="btn ghost" href="/pros/get-listed/">Get Listed</a></div>
</section>
<section id="match" style="padding-top:4px"><div class="sec-head"><h2>Free Exit Triage: Match Me With a Migration Pro</h2></div>
<form id="intake" class="form" novalidate>
<div class="form-grid">
<div class="field"><label for="in-builder">Current builder</label>
<select id="in-builder" name="builder"><option value="">Not sure / other</option>{''.join(opts)}</select></div>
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
<div class="btn-row"><button class="btn" type="submit">Build my triage request</button></div>
<div id="req-out" class="req-out" hidden>
<p class="kicker">Your request summary</p>
<p class="small">Your email app should open with this filled in. If it did not, copy the summary and send it to <a href="mailto:{EMAIL}">{EMAIL}</a>.</p>
<textarea id="req-text" readonly aria-label="Request summary"></textarea>
<div class="btn-row"><button type="button" class="btn" data-copy="req-text">Copy Request Summary</button><a id="req-mail" class="btn ghost" href="mailto:{EMAIL}">Open in email</a><span class="copied" aria-live="polite"></span></div>
</div>
</form>
</section>
<section style="padding-top:6px">
<div class="getlisted"><div><h2>Are you a developer or agency who rescues stuck apps? Get Listed.</h2>
<p>Rocket.new, Anything, and Mocha users need exits on hard deadlines. Founding pros lock in {esc(founding['price'])}.</p></div>
<a class="btn inv" href="/pros/get-listed/">Get Listed</a></div>
</section>
</div>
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
        rows.append(f'<tr><td><a href="/builders/{s}/">{esc(short_name(b))}</a></td><td>{grade_badge(b["grade"])}</td>'
                    f'<td class="mono">{esc(b["export_difficulty"])}</td><td class="date">{when}</td>'
                    f'<td>{esc(b["what_stays_trapped"][0])}</td></tr>')
    hard = sum(1 for b in BUILDERS if b["export_difficulty"] in ("Hard", "Very Hard", "Urgent", "Closed"))
    df = sum(1 for b in BUILDERS if b["grade"] in ("D", "F"))
    try:
        f_amt = int("".join(ch for ch in f["price"].split("/")[0] if ch.isdigit()))
    except ValueError:
        f_amt = 0
    body = f"""<div class="wrap">
{crumbs([('Index', '/'), ('Migration Pros', '/pros/'), ('Get Listed', path)])}
<header class="page-head" style="padding-top:12px">
<p class="kicker">For developers and agencies</p>
<h1>Founders stuck on closing AI builders need someone to move their app. Be the one they hire.</h1>
<p class="dek">Rocket.new closes {esc(fmt_date('2026-12-31'))}. Anything hosting ends {esc(fmt_date('2027-01-04'))}. Lovable, Replit, Base44, and Bubble apps hit walls on auth, secrets, and missing source code. LockInIndex sends those founders to verified Migration Pros.</p>
</header>
<section style="padding-top:20px">
<div class="stats">
<div><b>{len(BUILDERS)}</b><span>builders graded, each with a Migration Pro CTA</span></div>
<div><b>{df}</b><span>graded D or F for ownership</span></div>
<div><b>{hard}</b><span>rated Hard, Very Hard, Urgent, or Closed to export</span></div>
<div><b>{countdown('2026-12-31')}</b><span>until Rocket.new closes</span></div>
</div>
</section>
<section style="padding-top:6px"><div class="sec-head"><h2>Where the rescue work is</h2><p class="small muted">From the current report cards</p></div>
<div class="ledger-scroll"><table class="ledger demand"><thead><tr><th>Builder</th><th>Grade</th><th>Export</th><th>Deadline</th><th>The job a founder cannot do alone</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<p class="small muted" style="margin-top:10px">The math: {esc(f['price'])} is ${f_amt * 12:,} a year. One rescued Rocket.new or Bubble project from your listing pays for it.</p>
</section>
<section id="pricing" style="padding-top:6px"><div class="sec-head"><h2>Pricing</h2><p class="small muted">Monthly, billed by Stripe</p></div>
<div class="pricing">
<div class="price">
<p class="kicker">Founding cohort &middot; first 10 pros</p>
<h3>{esc(f['label'])}</h3>
<div class="amt">{esc(f['price'].split('/')[0])}<small>/mo</small></div>
<ul>
<li>Verified listing in the Migration Pros directory</li>
<li>Your supported builders, website, and booking link</li>
<li>Eligible for free triage requests that match your builders</li>
<li>Founding price locked in while your listing stays active</li>
</ul>
{ext(f['url'], 'Claim a founding listing', 'btn block')}
</div>
<div class="price feat">
<p class="kicker">Most visibility</p>
<h3>{esc(p['label'])}</h3>
<div class="amt">{esc(p['price'].split('/')[0])}<small>/mo</small></div>
<ul>
<li>Everything in the Founding listing</li>
<li>Featured placement at the top of the Migration Pros directory</li>
<li>Featured on the shutdown escape guides for builders you support</li>
<li>First look at triage requests for your builders</li>
</ul>
{ext(p['url'], 'Become a Featured Rescue Partner', 'btn block')}
</div>
</div>
</section>
<section style="padding-top:6px"><div class="grid2">
<div><div class="sec-head"><h2>How Verification Works</h2></div>
<ol class="num-list">
<li><div><b>You send the basics</b><p>Company name, website, the builders you migrate off, and a booking URL.</p></div></li>
<li><div><b>We check the work</b><p>Your website is live, your booking link works, and you show real experience with the stacks you list (for example a migration case, a public repo, or a client reference).</p></div></li>
<li><div><b>Builder match</b><p>You are listed only against builders you can actually move people off. No blanket "we do everything" listings.</p></div></li>
<li><div><b>Ongoing checks</b><p>Listings are reviewed with the twice-monthly grade re-verification. Dead links or complaints get a listing paused.</p></div></li>
</ol></div>
<div><div class="sec-head"><h2>What Happens After Checkout</h2></div>
<ol class="num-list">
<li><div><b>Stripe checkout</b><p>Pay securely through Stripe. You land on a confirmation page with next steps.</p></div></li>
<li><div><b>Email your listing details</b><p>Send company name, website, supported builders, and booking URL to <a href="mailto:{EMAIL}">{EMAIL}</a>.</p></div></li>
<li><div><b>Listing goes live within 24 hours</b><p>Once your details arrive and pass verification, your listing is published within 24 hours.</p></div></li>
<li><div><b>Requests arrive by email</b><p>Matching triage requests are forwarded to you. Cancel any month by emailing <a href="mailto:{EMAIL}">{EMAIL}</a>.</p></div></li>
</ol></div>
</div></section>
<p class="small muted">Listings never change any builder's grade. Grades are editorial and never for sale. See the <a href="/methodology/#independence">editorial independence policy</a>.</p>
</div>"""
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
    body = f"""<div class="wrap narrow">
<header class="page-head">
<p class="kicker">Checkout complete</p>
<h1>You are in. One email and your listing goes live.</h1>
<p class="dek">Send the four details below to {EMAIL}. Your listing is verified and published within 24 hours of that email.</p>
</header>
<section style="padding-top:20px">
<ol class="num-list">
<li><div><b>Company name</b><p>As you want it shown on the directory.</p></div></li>
<li><div><b>Website</b><p>Your live site or portfolio.</p></div></li>
<li><div><b>Supported builders</b><p>Which platforms you move apps off (Rocket.new, Anything, Lovable, Replit, Base44, Bubble, or any of the <a href="/#scoreboard">{len(BUILDERS)} graded builders</a>).</p></div></li>
<li><div><b>Booking URL</b><p>Where a founder can book a call or request a quote.</p></div></li>
</ol>
<div class="form" style="margin-top:18px">
<p class="kicker">Copy this template</p>
<textarea id="listing-tmpl" class="mono" readonly style="width:100%;min-height:150px;font:500 13.5px/1.5 var(--mono);background:var(--paper);border:1px solid var(--rule);padding:12px" aria-label="Listing details template">{esc(tmpl)}</textarea>
<div class="btn-row"><a class="btn" href="{esc(mail)}">Email {EMAIL}</a><button type="button" class="btn ghost" data-copy="listing-tmpl">Copy template</button><span class="copied" aria-live="polite"></span></div>
</div>
<p class="small muted" style="margin-top:18px">Next: read <a href="/pros/get-listed/#pricing">what your plan includes</a> or see the <a href="/escape/">active shutdown deadlines</a> founders are racing.</p>
</section>
</div>"""
    desc = "Migration Pro checkout complete. Email your company name, website, supported builders, and booking URL to publish your listing."
    ld = [webpage_ld(path, "Migration Pro Checkout Confirmed", desc),
          breadcrumb_ld([("Index", "/"), ("Migration Pros", "/pros/"), ("Confirmed", path)])]
    write(path, page(path, "Listing Confirmed: Next Steps for Migration Pros | LockInIndex", desc, body, ld,
                     active="/pros/"))


def build_methodology():
    path = "/methodology/"
    rub = "".join(f'<tr><td><b>{esc(lab)}</b></td><td class="num">{mx}</td><td>{esc(q)}</td></tr>' for _, lab, mx, q in RUBRIC)
    bounds = []
    prev_hi = 100
    for g, lo in CUTOFFS:
        n = sum(1 for b in BUILDERS if b["grade"] == g)
        bounds.append(f'<tr><td>{grade_badge(g)}</td><td class="num">{lo} to {prev_hi}</td><td class="num">{n}</td></tr>')
        prev_hi = lo - 1
    body = f"""<div class="wrap">
<header class="page-head">
<p class="kicker">Methodology &middot; Last verified {esc(fmt_date(VERIFIED))}</p>
<h1>How the Lock-In Index grades ownership.</h1>
<p class="dek">One question decides every grade: if you had to leave tomorrow, what comes with you? Six weighted categories add up to a 100-point Ownership Score, and the score maps to a letter grade.</p>
</header>
<div class="prose">
<section style="padding-top:20px"><h2 style="margin-top:0">The 6-point rubric</h2>
<div class="ledger-scroll"><table class="ledger"><thead><tr><th>Category</th><th class="num">Weight</th><th>What earns the points</th></tr></thead><tbody>{rub}<tr><td><b>Ownership Score</b></td><td class="num"><b>100</b></td><td>Sum of all six categories</td></tr></tbody></table></div>
<p style="margin-top:14px">Code and self-hosting carry the most weight (45 points together) because they decide whether a move is a copy-and-deploy or a full rebuild. Database export is next: data you cannot export is a business you cannot move.</p>
</section>
<section style="padding-top:6px" id="grades"><h2>Letter grade cutoffs</h2>
<div class="ledger-scroll"><table class="ledger" style="max-width:520px"><thead><tr><th>Grade</th><th class="num">Ownership Score</th><th class="num">Builders now</th></tr></thead><tbody>{''.join(bounds)}</tbody></table></div>
</section>
<section style="padding-top:6px"><h2>Status and Shutdown Watch</h2>
<p>A platform that announces a shutdown moves to the Shutdown Watch category and its Self-Hosting and Cancellation Window scores drop to reflect the closing platform. Its report card then leads with the deadline, and a dedicated escape guide is published with the full timeline.</p>
<p>Export difficulty (Trivial, Easy, Moderate, Hard, Very Hard, Urgent, Closed) is a plain-English summary of how much work a typical move takes. It is shown next to the grade, and it does not change the score.</p>
</section>
<section style="padding-top:6px" id="verification"><h2>Sources and re-verification</h2>
<ul class="dash">
<li>Every rubric score is based on the platform's official documentation, help center, pricing and terms pages, and official shutdown notices. Where a platform has not published a notice in its own docs, the report card cites the clearest independent write-up of the announcement.</li>
<li>Every builder is re-verified twice a month. The verified date on each report card shows the last check.</li>
<li>When a platform changes an export feature, a plan, or a shutdown date, the score, grade, and escape steps are updated in the next re-verification, or sooner for shutdowns.</li>
<li>The full dataset is published as <a href="/data/builders.json">JSON</a> so every score can be checked.</li>
</ul>
</section>
<section style="padding-top:6px" id="independence"><h2>Editorial independence</h2>
<ul class="dash">
<li>Grades are never for sale. No platform can pay to be graded, re-graded, or left off the index.</li>
<li>Migration Pro listings are paid placements. They are labeled as listings and never influence any builder's grade or score.</li>
<li>Recommended destinations are chosen on their own ownership grade. Destination links go directly to the official site.</li>
<li>Platforms and readers can send corrections with a source link to <a href="mailto:{EMAIL}">{EMAIL}</a>. Accepted corrections are reflected in the next verified date.</li>
</ul>
</section>
<section style="padding-top:6px"><h2>Publisher</h2>
<p>LockInIndex is published by {esc(PUBLISHER)} and edited by {esc(EDITOR)} ({esc(HANDLE)}). Contact: <a href="mailto:{EMAIL}">{EMAIL}</a>. More on the <a href="/about/">About page</a>.</p>
</section>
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
    body = f"""<div class="wrap narrow">
<header class="page-head">
<p class="kicker">About</p>
<h1>An independent registry of who really owns what you build.</h1>
<p class="dek">AI builders make it fast to ship an app. They do not all make it easy to leave. LockInIndex grades {len(BUILDERS)} of them on what you can take with you, and shows the exit before you need it.</p>
</header>
<div class="prose">
<section style="padding-top:20px">
<h2 style="margin-top:0">What LockInIndex publishes</h2>
<ul class="dash">
<li><a href="/#scoreboard">The Lock-In Index</a>: letter grades and 100-point Ownership Scores for {len(BUILDERS)} AI app, website, no-code, and commerce builders.</li>
<li><a href="/escape/">Emergency Escape</a>: shutdown deadlines, a 60-second exit triage, and step-by-step guides for Rocket.new, Anything, and Mocha.</li>
<li><a href="/pros/">Migration Pros</a>: a directory of verified developers and agencies who move apps off locked-in platforms.</li>
<li><a href="/methodology/">Methodology</a>: the 6-point rubric, grade cutoffs, and the editorial independence policy.</li>
</ul>
</section>
<section style="padding-top:6px">
<h2>Publisher</h2>
<table class="ledger" style="max-width:560px"><tbody>
<tr><th scope="row">Publisher</th><td>{esc(PUBLISHER)}</td></tr>
<tr><th scope="row">Editor</th><td>{esc(EDITOR)}</td></tr>
<tr><th scope="row">Handle</th><td class="mono">{esc(HANDLE)}</td></tr>
<tr><th scope="row">Contact</th><td><a href="mailto:{EMAIL}">{EMAIL}</a></td></tr>
<tr><th scope="row">Re-verification</th><td>Twice monthly</td></tr>
<tr><th scope="row">Last verified</th><td class="mono">{esc(VERIFIED)}</td></tr>
</tbody></table>
</section>
<section style="padding-top:6px">
<h2>Corrections and tips</h2>
<p>Spotted a changed export feature, a new shutdown notice, or a wrong score? Email <a href="mailto:{EMAIL}">{EMAIL}</a> with a link to the official source. Platform teams are welcome to send documentation; grades change only when the evidence does.</p>
</section>
</div>
</div>"""
    desc = f"LockInIndex is an independent ownership grade and exit guide registry for AI builders, published by {PUBLISHER} and edited by {EDITOR} ({HANDLE})."
    ld = [{"@context": "https://schema.org", "@type": "AboutPage", "name": "About LockInIndex", "url": SITE + path,
           "description": desc, "publisher": publisher_ld(),
           "mainEntity": {"@type": "Organization", "name": PUBLISHER, "url": SITE + "/", "email": EMAIL,
                          "founder": author_ld()}},
          breadcrumb_ld([("Index", "/"), ("About", path)])]
    write(path, page(path, "About LockInIndex: Publisher and Editorial Policy", desc, body, ld, active="/about/"))


def build_404():
    body = """<div class="wrap narrow"><header class="page-head"><p class="kicker">404</p>
<h1>That page moved or never existed.</h1>
<p class="dek">If you are racing a shutdown deadline, start with the exit triage.</p>
<div class="btn-row"><a class="btn" href="/escape/">Emergency Escape</a><a class="btn ghost" href="/">Lock-In Index</a></div>
</header></div>"""
    desc = "Page not found on LockInIndex."
    doc = page("/404.html", "Page Not Found | LockInIndex", desc, body, [webpage_ld("/404.html", "Page Not Found", desc)])
    doc = doc.replace('<meta name="robots" content="index,follow,max-image-preview:large">',
                      '<meta name="robots" content="noindex">')
    (DIST / "404.html").write_text(doc, encoding="utf-8")


# ----------------------------------------------------------------- text files

def build_text_files():
    urls = [p for p, s in PAGES if s]
    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        pri = "1.0" if u == "/" else ("0.9" if u.startswith("/escape/") else "0.8")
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
        f"Last verified {VERIFIED}. Published by {PUBLISHER}, edited by {EDITOR} ({HANDLE}). Contact: {EMAIL}.",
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
        f"Source: {SITE}/ . Publisher: {PUBLISHER}. Editor: {EDITOR} ({HANDLE}). Contact: {EMAIL}.",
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
  Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; object-src 'none'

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
    build_methodology()
    build_about()
    build_404()
    build_text_files()

    html_count = len(list(DIST.rglob("*.html")))
    print(f"Built {html_count} HTML pages ({len(PAGES)} in sitemap) to {DIST.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
