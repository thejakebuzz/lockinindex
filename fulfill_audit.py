#!/usr/bin/env python3
"""Generate a serialized LockInIndex deliverable as document-grade HTML + PDF.

Examples:
  python3 fulfill_audit.py --tier report --builder rocket-new --client "Sample Founder" \
      --url https://example-app.com --deadline 2026-12-31 --notes "Auth is platform-hosted." \
      --out /tmp/sample-carveout-report
  python3 fulfill_audit.py --tier blueprint --builder bubble --client "Sample Buyer" \
      --url https://example-saas.com --deadline 2027-01-15 --notes notes.txt

Writes <out>.html and <out>.pdf (PDF via headless Chromium through Python Playwright).
Zero dependencies beyond the Python Playwright package.
"""

import argparse
import datetime as dt
import hashlib
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

TIERS = {
    "report": {
        "name": "Carve-Out Report",
        "price": "$149",
        "sla": "24-hour async delivery",
        "audience": "Founders and teams moving off a shutting-down or locked-in builder",
    },
    "blueprint": {
        "name": "Acquisition & SMB Exit Blueprint",
        "price": "$1,500",
        "sla": "48-hour async delivery",
        "audience": "Micro-SaaS buyers and sellers and owners of live SMB revenue apps",
    },
}

SCOPE_TERMS = [
    "Deliverables are independent technical and operational informational assessments prepared for planning purposes only, not legal, financial, tax, or M&amp;A transaction advice.",
    "LockInIndex / JRin Media makes no warranty or guarantee of migration outcomes, uptime, third-party platform behavior, or deal terms; platform terms and export capabilities can change without notice.",
    "All final legal, contract, and engineering execution decisions remain the sole responsibility of the buyer and their own counsel or developers.",
    "Total liability for any claim is strictly capped at the fee paid for the report or blueprint, and all sales are governed by these scope terms upon checkout.",
]

DASHES = {
    "\u2014": ", ", "\u2013": " to ", "&" + "mdash;": ", ", "&" + "ndash;": " to ",
    "&#" + "8212;": ", ", "&#" + "8211;": " to ", "&#x" + "2014;": ", ", "&#x" + "2013;": " to ",
}


def clean(text):
    """Strip forbidden dash characters and escape HTML."""
    text = "" if text is None else str(text)
    for bad, good in DASHES.items():
        text = text.replace(bad, good)
    return html.escape(text, quote=True)


def read_notes(value):
    if not value:
        return ""
    p = Path(value)
    try:
        if len(value) < 240 and p.is_file():
            return p.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return value.strip()


def fmt_date(iso):
    try:
        return dt.date.fromisoformat(iso).strftime("%B %-d, %Y")
    except (TypeError, ValueError):
        return iso or "Not provided"


def serial_id(tier, builder, client, url):
    seed = f"{tier}|{builder}|{client}|{url}|{dt.date.today().isoformat()}"
    n = int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) % 10000
    return f"LI-{dt.date.today().year}-{n:04d}"


def risk_label(score):
    if score >= 85:
        return ("Low lock-in", "emerald")
    if score >= 66:
        return ("Moderate lock-in", "amber")
    if score >= 45:
        return ("High lock-in", "amber")
    return ("Severe lock-in", "crimson")


def ul(items, cls=""):
    if not items:
        return '<p class="muted">None recorded. Confirm during intake.</p>'
    return f'<ul class="{cls}">' + "".join(f"<li>{clean(i)}</li>" for i in items) + "</ul>"


def rubric_rows(b):
    rows = []
    for key, r in b.get("rubric", {}).items():
        pct = round(100 * r["score"] / r["max"]) if r.get("max") else 0
        rows.append(
            f'<tr><td>{clean(key.replace("_", " ").title())}</td><td>{clean(r.get("label"))}</td>'
            f'<td class="mono num">{r["score"]} / {r["max"]}</td>'
            f'<td class="barcell"><span class="bar"><i style="width:{pct}%"></i></span></td>'
            f'<td class="detail">{clean(r.get("detail"))}</td></tr>'
        )
    return "".join(rows)


def module(num, title, body):
    return (f'<section class="mod"><div class="modhead"><span class="mono num">{num}</span>'
            f'<h2>{title}</h2></div>{body}</section>')


def build_html(a, b, dests):
    tier = TIERS[a.tier]
    sid = a.serial or serial_id(a.tier, a.builder, a.client, a.url)
    today = dt.date.today()
    risk, tone = risk_label(b["score"])
    dest = dests.get(b.get("recommended_exit"), {})
    dest_name = dest.get("name", b.get("recommended_exit", "Open stack"))
    shutdown = b.get("shutdown_date")
    notes = read_notes(a.notes)

    status_line = clean(b.get("status", ""))
    if shutdown and "shutdown" not in status_line.lower():
        status_line += f' <span class="mono">Shutdown {clean(fmt_date(shutdown))}</span>'
    elif shutdown:
        status_line += f' <span class="mono">Closes {clean(fmt_date(shutdown))}</span>'

    deadline_note = ""
    if a.deadline:
        deadline_note = f"Your stated deadline is <b>{clean(fmt_date(a.deadline))}</b>. "
    if shutdown:
        deadline_note += (f"{clean(b['name'])} is scheduled to shut down on <b>{clean(fmt_date(shutdown))}</b>, "
                          "so every export should be pulled and verified before that date.")

    m01 = f"""
<div class="verdict">
  <div class="score {tone}"><span class="mono big">{b['score']}</span><span class="mono">/ 100</span>
    <span class="grade mono">{clean(b['grade'])}</span></div>
  <div><p class="kicker mono">{clean(risk)} &#183; {status_line}</p>
  <p>{clean(b.get('verdict'))}</p>
  <p>{deadline_note}</p></div>
</div>
<table class="rubric"><thead><tr><th>Axis</th><th>Rating</th><th>Score</th><th>Level</th><th>Finding</th></tr></thead>
<tbody>{rubric_rows(b)}</tbody></table>
<p class="small muted">Scores come from the LockInIndex six-axis ownership rubric, last verified {clean(fmt_date(b.get('verified_date')))}. See lockinindex.com/methodology/.</p>"""

    m02 = f"""
<p>{clean(b.get('summary'))}</p>
<p>Before any move, re-read the platform's current terms on three points: who owns the generated code and content,
whether the account or license can be transferred to a buyer or new entity, and what data the platform keeps after cancellation.
Terms can change without notice, so record the date and a copy or screenshot of each clause you rely on.
This section summarizes published platform terms for planning and is not a legal opinion.</p>
<div class="grid2">
  <div class="card"><h3>Export difficulty</h3><p class="mono">{clean(b.get('export_difficulty'))}</p></div>
  <div class="card"><h3>Platform status</h3><p class="mono">{status_line}</p></div>
</div>"""
    if a.tier == "blueprint":
        m02 += """
<table class="rubric"><thead><tr><th>Risk area</th><th>Question for diligence</th><th>Owner</th></tr></thead><tbody>
<tr><td>Code ownership</td><td>Do the terms assign generated code and assets to the account holder?</td><td>Buyer counsel</td></tr>
<tr><td>Assignability</td><td>Can the platform account, domain, and subscriptions transfer with the sale?</td><td>Buyer counsel</td></tr>
<tr><td>Data rights</td><td>Can all user, order, and content data be exported in standard formats?</td><td>Technical reviewer</td></tr>
<tr><td>Third-party services</td><td>Which API keys, payment accounts, and email senders belong to the seller personally?</td><td>Technical reviewer</td></tr>
</tbody></table>"""

    m03 = f"""
<div class="grid2">
  <div class="card ok"><h3>What you keep</h3>{ul(b.get('what_you_keep'))}</div>
  <div class="card bad"><h3>What stays trapped</h3>{ul(b.get('what_stays_trapped'))}</div>
</div>
<h3>Trapped-asset checklist</h3>
<table class="rubric"><thead><tr><th>Asset</th><th>Check</th><th>Status</th></tr></thead><tbody>
<tr><td>Source code</td><td>Full repository or ZIP exported and builds locally</td><td class="mono">To confirm</td></tr>
<tr><td>Database</td><td>Schema and rows exported (SQL dump, CSV, or JSON)</td><td class="mono">To confirm</td></tr>
<tr><td>User accounts</td><td>Password hashes or reset flow available for migration</td><td class="mono">To confirm</td></tr>
<tr><td>Files and media</td><td>Uploads downloaded from platform storage</td><td class="mono">To confirm</td></tr>
<tr><td>Domain and DNS</td><td>Registrar account owned by the client, records documented</td><td class="mono">To confirm</td></tr>
<tr><td>Payments and email</td><td>Stripe, email sender, and webhooks re-pointable</td><td class="mono">To confirm</td></tr>
</tbody></table>"""

    m04 = f"""
<p>Recommended A-rated target for this platform: <b>{clean(dest_name)}</b>{(' (' + clean(dest.get('grade')) + ')') if dest.get('grade') else ''}.
{clean(dest.get('tagline', ''))}</p>
<table class="rubric"><thead><tr><th>Layer</th><th>Owned option</th><th>Why</th></tr></thead><tbody>
<tr><td>Source control</td><td>GitHub (private repository)</td><td>Code lives outside any builder from day one</td></tr>
<tr><td>Hosting</td><td>{clean(dest_name)}</td><td>Standard deploys from Git, portable to other hosts</td></tr>
<tr><td>Database</td><td>Supabase or another managed Postgres</td><td>Standard SQL with pg_dump export at any time</td></tr>
<tr><td>Auth</td><td>Supabase Auth or another open provider</td><td>Users and sessions stay under your control</td></tr>
<tr><td>DNS</td><td>Cloudflare DNS at your own registrar account</td><td>Fast cutover and simple rollback</td></tr>
</tbody></table>"""

    steps = b.get("escape_steps", [])
    m05 = f"""
<h3>Platform-specific exit steps</h3>
<ol>{''.join(f'<li>{clean(s)}</li>' for s in steps)}</ol>
<h3>Day-1 cutover sequence</h3>
<ol>
<li><b>T minus 48 hours:</b> lower DNS TTL to 300 seconds; freeze schema changes; take a final export snapshot.</li>
<li><b>T minus 24 hours:</b> deploy the exported app to the target stack on a staging hostname and run login, payment, and email tests.</li>
<li><b>Cutover:</b> put the old app in read-only mode if possible, sync final data changes, switch DNS to the new host.</li>
<li><b>T plus 1 hour:</b> verify homepage, login, checkout, forms, and transactional email on the live domain.</li>
<li><b>T plus 7 days:</b> keep the old platform reachable until the new stack has run cleanly, then cancel.</li>
</ol>
<h3>Rollback plan</h3>
<p>Keep the previous DNS records saved before cutover. If a critical flow fails and cannot be fixed within the agreed window,
restore the saved DNS records to point back to the old platform while it remains available, then retry after fixing on staging.</p>"""

    m06 = """
<table class="rubric"><thead><tr><th>Work package</th><th>Scope</th><th>Acceptance check</th></tr></thead><tbody>
<tr><td>1. Export and repository</td><td>Pull code, assets, and data; create the owned Git repository</td><td>Clean local build from the repository</td></tr>
<tr><td>2. Data migration</td><td>Recreate schema, import data, verify row counts</td><td>Row counts match the export</td></tr>
<tr><td>3. Auth separation</td><td>Move users to the owned auth provider, plan password resets</td><td>Test users sign in on staging</td></tr>
<tr><td>4. Integrations</td><td>Re-point payments, webhooks, email, and API keys</td><td>Test payment and email succeed</td></tr>
<tr><td>5. DNS cutover</td><td>Lower TTL, switch records, monitor</td><td>Live domain serves the new stack over HTTPS</td></tr>
</tbody></table>
<p>Hand this scope to any senior engineer for a fixed-bid quote. Pricing is set by the engineer you choose; LockInIndex can introduce a vetted Migration Pro on request.</p>"""
    if a.tier == "report":
        m06 = m06.replace("Hand this scope", "This scope is a planning outline. Hand it")

    intake = f"""
<table class="meta">
<tr><th>Prepared for</th><td>{clean(a.client)}</td><th>Serial ID</th><td class="mono">{clean(sid)}</td></tr>
<tr><th>Platform / builder</th><td>{clean(b['name'])}</td><th>Deliverable</th><td>{clean(tier['name'])}</td></tr>
<tr><th>App URL or repo</th><td>{clean(a.url) or 'Not provided'}</td><th>Prepared</th><td class="mono">{today.strftime('%B %-d, %Y')}</td></tr>
<tr><th>Target deadline</th><td>{clean(fmt_date(a.deadline)) if a.deadline else 'Not provided'}</td><th>Delivery window</th><td>{clean(tier['sla'])}</td></tr>
</table>"""
    if notes:
        paras = "".join(f"<p>{clean(p.strip())}</p>" for p in re.split(r"\n\s*\n", notes) if p.strip())
        intake += f'<div class="card notes"><h3>Intake notes</h3>{paras}</div>'

    sources = "".join(
        f'<li>{clean(s.get("title"))}: <span class="mono small">{clean(s.get("url"))}</span></li>'
        for s in b.get("sources", []))
    scope = "".join(f"<li>{t}</li>" for t in SCOPE_TERMS)

    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>{clean(tier['name'])} {clean(sid)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&family=Plus+Jakarta+Sans:wght@700;800&display=swap">
<style>
@page {{ size: Letter; margin: 16mm 15mm 18mm; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-family: Inter, system-ui, sans-serif; color: #0F172A; font-size: 10.5pt; line-height: 1.5; background: #fff; }}
.mono {{ font-family: 'JetBrains Mono', ui-monospace, monospace; font-variant-numeric: tabular-nums; }}
.cover {{ background: #090D16; color: #E2E8F0; padding: 26px 28px; border-radius: 10px;
  background-image: linear-gradient(rgba(148,163,184,.08) 1px, transparent 1px), linear-gradient(90deg, rgba(148,163,184,.08) 1px, transparent 1px); background-size: 22px 22px; }}
.brand {{ display: flex; justify-content: space-between; align-items: center; font-size: 9pt; letter-spacing: .08em; text-transform: uppercase; color: #94A3B8; }}
.brand b {{ color: #fff; letter-spacing: .02em; text-transform: none; font-family: 'Plus Jakarta Sans', sans-serif; font-size: 12pt; }}
h1 {{ font-family: 'Plus Jakarta Sans', sans-serif; font-size: 24pt; line-height: 1.15; margin: 18px 0 6px; color: #fff; }}
.cover .sub {{ color: #CBD5E1; margin: 0 0 4px; }}
.meta {{ width: 100%; border-collapse: collapse; margin-top: 18px; background: #fff; color: #0F172A; border-radius: 8px; overflow: hidden; }}
.meta th, .meta td {{ text-align: left; padding: 7px 10px; border-bottom: 1px solid #E2E8F0; font-size: 9.5pt; vertical-align: top; }}
.meta th {{ width: 17%; color: #475569; font-weight: 600; background: #F8FAFC; }}
.mod {{ margin-top: 22px; break-inside: auto; }}
.modhead {{ display: flex; align-items: baseline; gap: 10px; border-bottom: 2px solid #0F172A; padding-bottom: 5px; margin-bottom: 10px; }}
.modhead h2 {{ font-family: 'Plus Jakarta Sans', sans-serif; font-size: 14pt; margin: 0; }}
.modhead .num {{ color: #2563EB; font-weight: 600; }}
h3 {{ font-size: 10.5pt; margin: 12px 0 6px; }}
p {{ margin: 0 0 8px; }}
.verdict {{ display: flex; gap: 16px; align-items: stretch; }}
.score {{ min-width: 120px; border-radius: 8px; padding: 12px; text-align: center; background: #F8FAFC; border: 1px solid #E2E8F0; }}
.score .big {{ display: block; font-size: 30pt; font-weight: 600; line-height: 1; }}
.score .grade {{ display: block; margin-top: 6px; font-weight: 600; }}
.emerald .big, .emerald .grade {{ color: #059669; }} .amber .big, .amber .grade {{ color: #D97706; }} .crimson .big, .crimson .grade {{ color: #DC2626; }}
.kicker {{ font-size: 9pt; letter-spacing: .06em; text-transform: uppercase; color: #475569; }}
table.rubric {{ width: 100%; border-collapse: collapse; margin: 10px 0 6px; font-size: 9.3pt; }}
table.rubric th {{ text-align: left; background: #F1F5F9; color: #334155; font-weight: 600; padding: 6px 8px; border-bottom: 1px solid #CBD5E1; }}
table.rubric td {{ padding: 6px 8px; border-bottom: 1px solid #E2E8F0; vertical-align: top; }}
td.num {{ white-space: nowrap; }} td.detail {{ color: #334155; }}
.barcell {{ width: 70px; }} .bar {{ display: block; height: 6px; background: #E2E8F0; border-radius: 3px; overflow: hidden; }} .bar i {{ display: block; height: 100%; background: #2563EB; }}
.grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 8px 0; }}
.card {{ border: 1px solid #E2E8F0; border-radius: 8px; padding: 10px 14px; background: #F8FAFC; break-inside: avoid; }}
.card h3 {{ margin-top: 0; }} .card.ok {{ border-top: 3px solid #059669; }} .card.bad {{ border-top: 3px solid #DC2626; }}
.notes {{ margin-top: 12px; color: #0F172A; }}
.notes h3 {{ color: #0F172A; }}
ul, ol {{ margin: 4px 0 8px; padding-left: 20px; }} li {{ margin: 3px 0; }}
.muted {{ color: #64748B; }} .small {{ font-size: 8.6pt; }}
.terms {{ margin-top: 26px; border-top: 1px solid #CBD5E1; padding-top: 8px; color: #64748B; font-size: 8pt; line-height: 1.45; break-inside: avoid; }}
.terms h3 {{ font-size: 8.5pt; margin: 0 0 4px; color: #475569; text-transform: uppercase; letter-spacing: .06em; }}
.terms ul {{ padding-left: 14px; }}
.foot {{ margin-top: 8px; display: flex; justify-content: space-between; color: #94A3B8; font-size: 8pt; }}
</style></head><body>
<header class="cover">
  <div class="brand"><b>LockInIndex</b><span class="mono">{clean(sid)}</span></div>
  <h1>{clean(tier['name'])}</h1>
  <p class="sub">{clean(b['name'])} exit assessment for {clean(a.client)}</p>
  <p class="sub small">{clean(tier['audience'])}</p>
  {intake}
</header>
{module('01', 'Executive Verdict &amp; Lock-In Grade', m01)}
{module('02', 'Contract / ToS &amp; IP Ownership Audit', m02)}
{module('03', 'Trapped-Asset Inventory', m03)}
{module('04', 'Target Stack Architecture', m04)}
{module('05', 'Day-1 Cutover Sequence &amp; Rollback Plan', m05)}
{module('06', 'Fixed-Bid Engineering Scope', m06)}
<section class="mod"><div class="modhead"><span class="mono num">07</span><h2>Sources</h2></div><ul>{sources or '<li>LockInIndex builder records</li>'}</ul>
<p class="small muted">Platform terms and export capabilities were checked against the LockInIndex builder record and the sources above. Confirm current terms on the platform before acting.</p></section>
<footer class="terms"><h3>Scope &amp; Terms</h3><ul>{scope}</ul>
<div class="foot"><span>LockInIndex &#183; JRin Media &#183; inquiries@lockinindex.com</span><span class="mono">{clean(sid)}</span></div></footer>
</body></html>
"""
    for bad in DASHES:
        if bad in doc:
            doc = doc.replace(bad, DASHES[bad])
    return sid, doc


def render_pdf(html_path, pdf_path, sid):
    from playwright.sync_api import sync_playwright
    footer = ('<div style="width:100%;font-size:7.5pt;color:#94A3B8;font-family:Inter,sans-serif;padding:0 15mm;'
              'display:flex;justify-content:space-between;"><span>LockInIndex &#183; Scope &amp; Terms on last page</span>'
              f'<span>{html.escape(sid)} &#183; Page <span class="pageNumber"></span> of <span class="totalPages"></span></span></div>')
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(html_path.resolve().as_uri(), wait_until="networkidle")
        page.pdf(path=str(pdf_path), format="Letter", print_background=True, display_header_footer=True,
                 header_template="<span></span>", footer_template=footer,
                 margin={"top": "14mm", "bottom": "16mm", "left": "15mm", "right": "15mm"})
        browser.close()


def main():
    ap = argparse.ArgumentParser(description="Generate a LockInIndex Carve-Out Report or Exit Blueprint (HTML + PDF).")
    ap.add_argument("--tier", required=True, choices=sorted(TIERS))
    ap.add_argument("--builder", required=True, help="builder slug from data/builders.json")
    ap.add_argument("--client", required=True)
    ap.add_argument("--url", default="")
    ap.add_argument("--deadline", default="", help="YYYY-MM-DD")
    ap.add_argument("--notes", default="", help="inline text or path to a notes file")
    ap.add_argument("--serial", default="", help="override serial ID, e.g. LI-2026-0042")
    ap.add_argument("--out", default="", help="output path without extension (default ./deliverables/<serial>)")
    ap.add_argument("--no-pdf", action="store_true")
    a = ap.parse_args()

    builders = json.loads((DATA / "builders.json").read_text(encoding="utf-8"))
    by_slug = {b["slug"]: b for b in builders}
    if a.builder not in by_slug:
        sys.exit(f"Unknown builder '{a.builder}'. Known: {', '.join(sorted(by_slug))}")
    dests = json.loads((DATA / "affiliates.json").read_text(encoding="utf-8")).get("destinations", {})

    sid, doc = build_html(a, by_slug[a.builder], dests)
    out = Path(a.out) if a.out else ROOT / "deliverables" / sid
    out.parent.mkdir(parents=True, exist_ok=True)
    html_path = out.with_suffix(".html")
    html_path.write_text(doc, encoding="utf-8")
    print(f"Serial: {sid}")
    print(f"HTML:   {html_path}")
    if not a.no_pdf:
        pdf_path = out.with_suffix(".pdf")
        render_pdf(html_path, pdf_path, sid)
        print(f"PDF:    {pdf_path}")


if __name__ == "__main__":
    main()
