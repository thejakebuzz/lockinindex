# LockInIndex Audit Fulfillment Playbook

SOP for Mogul + local Claude Code to deliver a paid **$149 Carve-Out Report** (24 hours) or **$1,500 Acquisition & SMB Exit Blueprint** (48 hours). Target: draft ready for Jake's 2-minute sign-off in under 15 minutes.

## 0. Orders and links
| Tier | Price | Stripe Payment Link | Clock |
|---|---|---|---|
| Carve-Out Report | $149 one-time | https://buy.stripe.com/3cIdR29WbbjygD90rVawo0Q | 24 hours from intake |
| Acquisition & SMB Exit Blueprint | $1,500 one-time | https://buy.stripe.com/eVqcMYgkzafudqX4Ibawo0R | 48 hours from intake |

Both links redirect to https://lockinindex.com/audit/confirmed/, which asks the buyer to email intake to inquiries@lockinindex.com.

## 1. Spot the order (2 min)
1. Check Stripe (JRin Media account, live) for a successful payment on either product above. Note buyer name, email, amount, and payment time.
2. Find the buyer's intake email at inquiries@lockinindex.com: Platform/Builder, App URL or repo, Target deadline or acquisition close date, Specific auth/DB/payment notes.
3. If intake is missing, draft a short, friendly request for the 4 items for Jake to approve. Do not send anything without Jake's OK. The clock starts when intake arrives.
4. Log the order in a ledger line: serial ID, tier, buyer, builder, deadline, status.

## 2. Verify facts (3 min)
1. Match the builder to a slug in `data/builders.json` (for example `rocket-new`, `anything`, `bubble`, `lovable`, `replit`, `webflow`).
2. Open the platform's current terms, pricing/export docs, and any shutdown notice. Confirm export options, shutdown dates, and ownership clauses still match the builder record. If something changed, update the notes (and flag the builder record for a data refresh).
3. If the buyer gave an app URL, open it and note visible stack clues (hosting headers, auth provider, payment widgets). Do not log in to buyer systems or request credentials.

## 3. Generate the draft (3 min)
Save intake notes to a file, then run:

```
python3 fulfill_audit.py --tier report --builder rocket-new --client "Buyer Name" \
  --url https://buyer-app.example --deadline 2026-12-31 --notes /tmp/intake-notes.txt \
  --serial LI-2026-0001 --out /tmp/LI-2026-0001
```

Use `--tier blueprint` for the $1,500 tier. Output: `<out>.html` and `<out>.pdf` (headless Chromium via Python Playwright). Assign serial IDs in sequence (LI-2026-0001, LI-2026-0002, ...). Never commit client files or `/tmp/` output.

## 4. Tailor with Claude Code (5 min)
Run local Claude Code on the generated HTML to tailor it to the intake:
```
claude -p --permission-mode bypassPermissions "Edit /tmp/LI-2026-0001.html for this buyer: <intake notes>. Update the trapped-asset checklist statuses, intake-specific risks, and the Day-1 sequence. Keep every fact sourced; mark unknowns as 'To confirm'. Keep the Scope & Terms block unchanged. No em or en dashes. No promises of outcomes."
```
Then re-render the PDF from the edited HTML (open it in Playwright and call `page.pdf()` with the same settings), or rerun the script and reapply edits.

Blueprint tier extras: fill the diligence risk matrix for the specific deal, list seller-owned accounts (domain, Stripe, email, API keys), and size each fixed-bid work package (small / medium / large) without quoting prices.

## 5. Quality gate (2 min)
- Serial ID on cover, footer, and file name.
- Zero em dashes, en dashes, or dash entities: `pdftotext file.pdf - | grep -nP '\x{2014}|\x{2013}'` returns nothing.
- No mention of any privacy term on the PRIVACY_PHRASES list in verify.py, no last name, and no street or home address.
- No words like "guaranteed", "warranty", or "legal advice" outside the Scope & Terms block; no promise of migration success, zero downtime, deal approval, or contract enforceability.
- Scope & Terms block present on the last page; page footer shows serial and page numbers.
- Render pages to PNG (`pdftoppm -r 60 -png`) and glance for overflow, clipped tables, or blank pages.

## 6. Jake's 2-minute sign-off
Send Jake the PDF path, serial, tier, buyer, and a 3-line summary (verdict, top trapped assets, recommended target). Jake approves or asks for edits.

## 7. Deliver
After Jake approves, draft the delivery email from inquiries@lockinindex.com with the PDF attached for Jake's approval before sending. Offer an optional warm handoff to a vetted Migration Pro if the buyer wants hands-on execution. Mark the ledger line delivered.

## Scope & Terms (keep in every deliverable, unchanged)
- Deliverables are independent technical and operational informational assessments prepared for planning purposes only, not legal, financial, tax, or M&A transaction advice.
- LockInIndex / JRin Media makes no warranty or guarantee of migration outcomes, uptime, third-party platform behavior, or deal terms; platform terms and export capabilities can change without notice.
- All final legal, contract, and engineering execution decisions remain the sole responsibility of the buyer and their own counsel or developers.
- Total liability for any claim is strictly capped at the fee paid for the report or blueprint, and all sales are governed by these scope terms upon checkout.
