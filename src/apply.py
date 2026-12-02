"""Apply approved decisions to the Meridian CRM.

Run: python -m src.apply --apply    (writes to the CRM)
     python -m src.apply --dry-run  (prints the calls, sends nothing)

Only decisions with decision == "approved" are applied, in this order:
  1. renames, re-parents, duplicates and status changes (PATCHes)
  2. creates -- new accounts and the new accounts for CHOWs (POSTs)
  3. CHOW links -- PATCH the old account's chow_current_account
After every write the account is re-fetched and the changed fields are
asserted to have landed. Results go to data/applied.json.

Creates are idempotent: if an earlier partial run already created the
account (same name and parent, plus the same street/city/state or the
same phone), the existing account is reused instead of creating a
duplicate, and any fields the earlier run failed to store are repaired
with a PATCH.
"""

import argparse
import json
import sys
from pathlib import Path

from .config import BELLHAVEN_PARENT_ID
from .crm import CRMClient
from .normalize import normalize_street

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


def _create_payload(new_account):
    """The POST/PATCH body for a new account.

    The address is sent under both plain and billing_* names: the CRM
    exposes it as "Billing street / city / state / zip" in some places
    and as street/city/state/zip in others, and the create endpoint only
    stores the billing_* variants.
    """
    payload = dict(new_account)
    payload.setdefault("billing_street", new_account.get("street"))
    payload.setdefault("billing_city", new_account.get("city"))
    payload.setdefault("billing_state", new_account.get("state"))
    payload.setdefault("billing_zip", new_account.get("zip"))
    return payload


def _created_id(created):
    """Id of a newly created account, whatever shape the API returned."""
    if not isinstance(created, dict):
        return None
    if created.get("id"):
        return created["id"]
    if created.get("account_id"):
        return created["account_id"]
    for key in ("account", "data"):
        nested = created.get(key)
        if isinstance(nested, dict):
            if nested.get("id"):
                return nested["id"]
            if nested.get("account_id"):
                return nested["account_id"]
    return None


def _find_existing_account_id(accounts, payload):
    """Id of an account already matching the new-account payload, else None.

    Matches on name and parent, plus the same normalized street/city/state
    -- or the same phone, which also catches accounts an earlier partial
    run created without an address. The parent check matters for CHOWs,
    where the old account shares the name (and address) but sits under a
    different parent.
    """
    target_street = normalize_street(payload.get("street", ""))
    for account in accounts:
        if (account.get("name") or "").strip().lower() != payload["name"].strip().lower():
            continue
        if (account.get("parent_id") or "") != payload.get("parent_id"):
            continue
        street_ok = normalize_street(account.get("street", "")) == target_street
        city_ok = (account.get("city") or "").strip().lower() == payload["city"].strip().lower()
        state_ok = (account.get("state") or "").strip().upper() == payload["state"].strip().upper()
        phone_ok = bool(payload.get("phone")) and (account.get("phone") or "") == payload["phone"]
        if not ((street_ok and city_ok and state_ok) or phone_ok):
            continue
        account_id = account.get("id") or account.get("account_id")
        if account_id:
            return account_id
    return None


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
    existing_accounts = [] if dry_run else client.list_accounts()
    for decision in approved:
        if decision["type"] not in PHASE_2_TYPES:
            continue
        payload = decision["new_account"]
        create_payload = _create_payload(payload)
        if dry_run:
            print(f"[{decision['id']}] POST /accounts {create_payload}")
            new_ids[decision["id"]] = "<new account id>"
        else:
            new_id = _find_existing_account_id(existing_accounts, payload)
            if new_id:
                print(
                    f"[{decision['id']}] account already exists, reusing {new_id}; "
                    f"repairing with PATCH /accounts/{new_id} {create_payload}"
                )
                client.update_account(new_id, create_payload)
            else:
                print(f"[{decision['id']}] POST /accounts {create_payload}")
                created = client.create_account(create_payload)
                new_id = _created_id(created)
                if not new_id:
                    new_id = _find_existing_account_id(client.list_accounts(), payload)
                if not new_id:
                    raise RuntimeError(
                        f"Could not determine the id of the account created for "
                        f"decision {decision['id']}: {created!r}"
                    )
            new_ids[decision["id"]] = new_id
            _verify(client, new_id, payload)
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
