# bellhaven-sync

Daily sync between the Bellhaven Senior Living website and the Meridian
CRM: scrape the public community directory, match each community to its
CRM account, propose fixes, and — after human review — apply the
approved changes back to the CRM.

## Purpose

The website is the source of truth for which communities exist and what
they are called; the CRM is the system of record for the business. This
repo keeps the two in agreement:

- renames CRM accounts whose names drifted from the website,
- re-parents accounts that belong under the Bellhaven parent,
- handles ownership changes (CHOW) per the SOP,
- flags duplicate CRM records and accounts with no website presence.

## Setup

```bash
pip install -r requirements.txt
export BELLHAVEN_API_TOKEN=<token>
```

The token is stored as the `BELLHAVEN_API_TOKEN` repository secret for
the scheduled workflow.

## Running the pipeline

```bash
python -m src.pipeline
```

Scrapes all 34 communities from the website directory, fetches every CRM
account (paginated), runs the matching rules, and writes:

- `data/locations.json` — scraped website communities
- `data/accounts.json` — CRM accounts
- `data/proposals.json` — proposed changes, with website vs CRM evidence
- `data/near_misses.json` — same-city, different-street rejections

Re-runs are idempotent: proposals whose target account already has a
decision in `data/decisions.json` are dropped.

## Review app

```bash
python -m src.review_app
```

Open http://localhost:5000. Each proposal shows the website evidence
next to the CRM evidence and the exact API payload that would be sent.
Approve or reject each proposal; decisions are written to
`data/decisions.json`. Nothing in the review app touches the CRM.

## Applying approved decisions

```bash
python -m src.apply --dry-run   # print the calls, send nothing
python -m src.apply --apply     # write to the CRM
```

Only `decision == "approved"` rows are applied, in order: renames,
re-parents, duplicates and status changes first, then new accounts
(including the new accounts for CHOWs), then the CHOW links. After every
write the account is re-fetched and the changed fields are asserted to
have landed; results go to `data/applied.json`.

## Daily schedule

`.github/workflows/daily-sync.yml` runs at 07:00 America/Chicago daily
(`0 13 * * *` UTC) and on manual dispatch. The scheduled run only
generates proposals and commits the updated `data/` files. The apply
step runs only when the workflow is manually dispatched with
`apply: true`.

## SOP — change of ownership (CHOW)

When a CRM account sits under the wrong parent:

- lifetime revenue > 0 **AND** outstanding AR > 0 → CHOW: create a
  **new** account under the Bellhaven parent from the website details,
  then PATCH the old account with
  `{"chow_current_account": "<new account id>"}`. The old account is
  otherwise left exactly as-is.
- otherwise (revenue == 0 or AR == 0) → re-parent directly by PATCHing
  `{"parent_id": "0015QAPLGS3FVYEEEM"}`.

## Matching rules

- Candidates are CRM accounts in the exact same city and state. (The
  CRM's city search is substring-based, so exact equality is enforced
  here — e.g. Carlisle, PA is not New Carlisle, OH.)
- A strong match is a candidate whose normalized street equals the
  website street. Normalization lowercases, strips punctuation and
  expands abbreviations (`st` → `street`, `ave` → `avenue`,
  `dr` → `drive`, `rd` → `road`, `ln` → `lane`, `w` → `west`,
  `nw` → `northwest`, `pk` → `pike`); names expand `rehab` →
  `rehabilitation` and `centre` → `center`.
- Same street + same normalized name + Bellhaven parent → exact, no change.
- Same street + name differs → rename (plus re-parent if the parent is
  wrong and the SOP does not force a CHOW).
- Same street + wrong parent → re-parent, or CHOW per the SOP above.
- No candidate at the same street → create a new account under the
  Bellhaven parent.
- Same city but a different street → a different facility: create the
  website location and record the near-miss rejection. Never re-parent
  or rename across streets.
- Care vocabulary: website "Short-Term Rehabilitation & Nursing" =
  CRM "Skilled Nursing"; "Memory Support" = "Memory Care".
- Administrator names are **not** a matching key (except as a tiebreak
  when choosing a duplicate survivor).
- Bellhaven-family CRM accounts with no website location → status
  "Needs Review". They are deliberately **not** inactivated or
  re-parented — absence from the website alone does not prove a
  sale or closure.
- Two CRM accounts sharing normalized (street, city, state), where one
  is the correct Bellhaven record → the other is a duplicate: PATCH
  `{"duplicate_of_account": "<survivor id>", "status": "Inactive"}`.

Notes: the website home page says "35 communities" but the directory
lists 34 — the directory is the source of truth. No contacts are
created for new accounts (the website lists administrator names but no
emails — flagged as a follow-up, not invented). No "note" fields are
written to the CRM.

## Demo script

See [docs/demo-script.md](docs/demo-script.md) for the 2-minute
walkthrough: the Kettering proposal in the review app, the Union Square
near-miss rejection, and the applied changes in the CRM.
