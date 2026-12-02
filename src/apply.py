"""Apply approved decisions to the Meridian CRM.

Run: python -m src.apply --apply    (writes to the CRM)
     python -m src.apply --dry-run  (prints the calls, sends nothing)

Only decisions with decision == "approved" are applied, in this order:
  1. renames, re-parents, duplicates and status changes (PATCHes)
  2. creates -- new accounts and the new accounts for CHOWs (POSTs)
  3. CHOW links -- PATCH the old account's chow_current_account
After every write the account is re-fetched and the changed fields are
asserted to have landed. Results go to data/applied.json.
"""

import argparse
import json
import sys
from pathlib import Path

from .config import BELLHAVEN_PARENT_ID
from .crm import CRMClient

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Phase 1: single-account updates that do not depend on any other write.
PHASE_1_TYPES = {"rename", "reparent", "reparent_rename", "duplicate", "needs_review"}
# Phase 2: new accounts (plain creates and the new half of a CHOW).
PHASE_2_TYPES = {"create", "chow"}


def _patch_for(decision):
    """PATCH body for a phase-1 decision."""
    ptype = decision["type"]
    if ptype == "rename":
        return {"name": decision["to"]}
    if ptype == "reparent":
        return {"parent_id": BELLHAVEN_PARENT_ID}
    if ptype == "reparent_rename":
        return {"name": decision["to"], "parent_id": BELLHAVEN_PARENT_ID}
    if ptype == "duplicate":
        return {"duplicate_of_account": decision["duplicate_of"], "status": "Inactive"}
    if ptype == "needs_review":
        return {"status": "Needs Review"}
    return None


def _verify(client, account_id, expected):
    """Re-GET the account and assert every changed field landed."""
    account = client.get_account(account_id)
    for field, value in expected.items():
        if account.get(field) != value:
            raise AssertionError(
                f"Verification failed for {account_id}: "
                f"field {field!r} is {account.get(field)!r}, expected {value!r}"
            )
    return True


def apply_decisions(client, decisions, dry_run=False):
    """Apply approved decisions in phase order. Returns applied records."""
    approved = [d for d in decisions if d.get("decision") == "approved"]
    applied = []
    new_ids = {}  # proposal id -> id of the account created for it

    def record(proposal_id, account_id, new_account_id=None):
        applied.append(
            {
                "proposal_id": proposal_id,
                "account_id": account_id,
                "new_account_id": new_account_id,
                "verified": True,
            }
        )

    # Phase 1: renames, re-parents, duplicates, status changes.
    for decision in approved:
        if decision["type"] not in PHASE_1_TYPES:
            continue
        body = _patch_for(decision)
        account_id = decision["account_id"]
        print(f"[{decision['id']}] PATCH /accounts/{account_id} {body}")
        if not dry_run:
            client.update_account(account_id, body)
            _verify(client, account_id, body)
        record(decision["id"], account_id)

    # Phase 2: create new accounts (plain creates and CHOW new accounts).
    for decision in approved:
        if decision["type"] not in PHASE_2_TYPES:
            continue
        payload = decision["new_account"]
        print(f"[{decision['id']}] POST /accounts {payload}")
        if dry_run:
            new_ids[decision["id"]] = "<new account id>"
        else:
            created = client.create_account(payload)
            new_ids[decision["id"]] = created.get("id")
            _verify(client, new_ids[decision["id"]], payload)
        if decision["type"] == "create":
            record(decision["id"], new_ids[decision["id"]], new_ids[decision["id"]])
        else:  # chow: the record tracks the old account and the new one
            record(decision["id"], decision["old_account_id"], new_ids[decision["id"]])

    # Phase 3: CHOW links -- point the old account at the new one.
    for decision in approved:
        if decision["type"] != "chow":
            continue
        new_id = new_ids[decision["id"]]
        old_id = decision["old_account_id"]
        body = {"chow_current_account": new_id}
        print(f"[{decision['id']}] PATCH /accounts/{old_id} {body}")
        if not dry_run:
            client.update_account(old_id, body)
            _verify(client, old_id, body)

    return applied


def main(argv=None):
    parser = argparse.ArgumentParser(description="Apply approved decisions to the CRM.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--apply", action="store_true", help="Write to the CRM")
    group.add_argument("--dry-run", action="store_true", help="Print calls, send nothing")
    args = parser.parse_args(argv)

    decisions = json.loads((DATA_DIR / "decisions.json").read_text())
    client = CRMClient()
    applied = apply_decisions(client, decisions, dry_run=args.dry_run)

    if args.dry_run:
        print(f"\nDry run: {len(applied)} approved decision(s) would be applied.")
        return 0

    DATA_DIR.mkdir(exist_ok=True)
    (DATA_DIR / "applied.json").write_text(json.dumps(applied, indent=2))
    print(f"\nApplied {len(applied)} decision(s); wrote data/applied.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
