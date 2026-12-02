# Demo script (2 minutes)

Walkthrough of the Bellhaven sync: review, apply, verify.

## 1. The review queue — Kettering (0:00–0:45)

Open the review app (`python -m src.review_app`, http://localhost:5000)
and open the **Bellhaven of Kettering** proposal.

- Website evidence: **Bellhaven of Kettering, 3313 Wilmington Pike,
  Kettering, OH 45429**.
- CRM evidence: **three** records share that address —
  - `Kettering Care Centre` (Harborview parent, $0 revenue / $0 AR),
  - `Kettering Nursing & Rehabilitation` (no parent, $0 / $0),
  - `Kettering Senior Campus` (Cedar Trail parent, $0 / $0).
- The proposal re-parents and renames `Kettering Care Centre` to
  **Bellhaven of Kettering** under the Bellhaven parent. It is the
  survivor because it is the only one framed as a named facility with a
  parent link; the other two become duplicates (proposals 17–18).
- Approve it.

## 2. The near-miss — Union Square (0:45–1:20)

Open the **Bellhaven at Union Square** proposal.

- Website evidence: **Bellhaven at Union Square, 118 Union Square Dr,
  New Albany, OH 43054**, admin Phil Holloway.
- The CRM's candidate in the same city is **Union Square Senior Living**
  (Juniper Point parent, **240 Market St**, New Albany, OH 43054).
- Same city and a similar name — but a different street, a different
  administrator and a different phone. That is a different facility, so
  the proposal **creates** a new account instead of re-parenting, and the
  re-parent of Union Square Senior Living is **rejected** (no-action).
- The same pattern applies to Maplewood: Bellhaven of Maplewood
  (210 Orchard Ln, Assisted Living) is not Maplewood Senior Care Center
  (431 Main St, Skilled Nursing).

## 3. Apply and verify in the CRM (1:20–2:00)

- In GitHub, open **Actions → Daily sync → Run workflow** with
  `apply: true`. The run applies only the approved decisions, then
  verifies every write by re-GETting each changed account.
- In the CRM browser, confirm:
  - **Bellhaven of Kettering** is now under the **Bellhaven** parent.
  - A **new Bellhaven of Marietta** account exists under the Bellhaven
    parent, and the old Marietta record has **CHOW Current Account**
    pointing at it (same for Tiffin).
  - The four new accounts (Batavia, Carlisle, Hudson, Union Square)
    exist under the Bellhaven parent.
  - The seven duplicates (including Bellhaven of Owosso) are **Inactive**
    with `duplicate_of_account` set to their survivor.
  - The four accounts with no website location show **Needs Review**.
