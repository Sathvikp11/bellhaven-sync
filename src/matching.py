"""Matching between website locations and CRM accounts.

Rules (the full write-up is in the README):
- Candidates are CRM accounts in the exact same (city, state). The CRM's
  own city search is substring-based, so exact equality is enforced here.
- A strong match is a candidate whose normalized street equals the
  website street.
- A strong match classifies as:
    * exact -- same normalized name and Bellhaven parent: no change.
    * rename -- name differs, parent is already Bellhaven.
    * reparent -- name matches, parent is wrong, and the SOP does not
      force a CHOW (revenue == 0 or AR == 0).
    * reparent_rename -- name differs and parent is wrong, SOP allows
      a direct re-parent.
    * chow -- parent is wrong and revenue > 0 AND AR > 0: create a new
      account under the Bellhaven parent and link the old one.
- No candidate at the same street -> create a new account. A candidate
  in the same city but at a different street is NOT a match: the website
  location is created and the near-miss rejection is recorded.
- Bellhaven-family CRM accounts with no website location -> Needs Review.
- Two CRM accounts sharing normalized (street, city, state) where one is
  the correct Bellhaven record -> the other is a duplicate of it.

Note: not every CRM record carries an id (some use account_id, and a
few carry neither). Records without any id are skipped -- they cannot
be matched or updated through the API anyway.
"""

from .config import BELLHAVEN_PARENT_ID
from .normalize import normalize_care, normalize_name, normalize_street


def _account_id(account):
    """The CRM id for an account record (some records use account_id)."""
    return account.get("id") or account.get("account_id")


def sop_needs_chow(account):
    """SOP rule: lifetime revenue > 0 AND outstanding AR > 0 forces a CHOW."""
    return account.get("lifetime_revenue", 0) > 0 and account.get("outstanding_ar", 0) > 0


def is_bellhaven_family(account):
    """Parent is Bellhaven, or the account is Bellhaven-named (incl. parentless)."""
    if (account.get("parent_id") or "") == BELLHAVEN_PARENT_ID:
        return True
    return "bellhaven" in (account.get("name") or "").lower()


def _same_city_state(account, location):
    return (
        (account.get("city") or "").strip().lower() == location["city"].strip().lower()
        and (account.get("state") or "").strip().upper() == location["state"].strip().upper()
    )


def _strong_match(location, candidates):
    target = normalize_street(location["street"])
    for account in candidates:
        if normalize_street(account.get("street", "")) == target:
            return account
    return None


def new_account_payload(location):
    """Build the CRM payload for a website location (Bellhaven parent, Active).

    The address is sent under both plain and billing_* names: the CRM
    exposes it as "Billing street / city / state / zip" in some places
    and as street/city/state/zip in others, and the create endpoint only
    stores the billing_* variants.
    """
    care_types = [normalize_care(c) for c in location.get("care_types", [])]
    return {
        "name": location["name"],
        "parent_id": BELLHAVEN_PARENT_ID,
        "street": location["street"],
        "city": location["city"],
        "state": location["state"],
        "zip": location["zip"],
        "billing_street": location["street"],
        "billing_city": location["city"],
        "billing_state": location["state"],
        "billing_zip": location["zip"],
        "care_type": care_types[0] if care_types else "",
        "phone": location.get("phone", ""),
        "status": "Active",
    }


def _proposal(proposal_id, ptype, location, account, changes, api_calls, reason):
    if account:
        sop_check = {
            "lifetime_revenue": account.get("lifetime_revenue", 0),
            "outstanding_ar": account.get("outstanding_ar", 0),
            "chow": sop_needs_chow(account),
        }
    else:
        sop_check = {"lifetime_revenue": 0, "outstanding_ar": 0, "chow": False}
    return {
        "id": proposal_id,
        "type": ptype,
        "account_id": _account_id(account) if account else None,
        "account_name": account.get("name") if account else None,
        "location_url": location.get("url") if location else None,
        "evidence": {"website": location, "crm": account},
        "changes": changes,
        "api_calls": api_calls,
        "sop_check": sop_check,
        "reason": reason,
    }


def _patch_call(account, changes):
    return [{"method": "PATCH", "path": f"/accounts/{_account_id(account)}", "body": changes}]


def classify(location, account):
    """Classify one strong (same-street) website/CRM pair.

    Returns (type, changes, api_calls, reason).
    """
    same_name = normalize_name(account.get("name", "")) == normalize_name(location["name"])
    parent_ok = (account.get("parent_id") or "") == BELLHAVEN_PARENT_ID
    address = f"{location['street']}, {location['city']} {location['state']} {location['zip']}"
    if same_name and parent_ok:
        return "exact", {}, [], f"{address} matches exactly; name and parent already correct."
    if not parent_ok and sop_needs_chow(account):
        payload = new_account_payload(location)
        calls = [
            {"method": "POST", "path": "/accounts", "body": payload},
            {
                "method": "PATCH",
                "path": f"/accounts/{_account_id(account)}",
                "body": {"chow_current_account": "<new account id>"},
            },
        ]
        return (
            "chow",
            {"new_account": payload, "chow_current_account": "<new account id>"},
            calls,
            f"{address}, ${account.get('lifetime_revenue', 0):,} revenue, "
            f"${account.get('outstanding_ar', 0):,} AR -- revenue>0 AND AR>0 forces CHOW.",
        )
    changes = {}
    if not same_name:
        changes["name"] = location["name"]
    if not parent_ok:
        changes["parent_id"] = BELLHAVEN_PARENT_ID
    if parent_ok:
        ptype = "rename"
        reason = f"{address}; website name differs from CRM name."
    elif same_name:
        ptype = "reparent"
        reason = (
            f"{address} matches website exactly; lifetime revenue "
            f"${account.get('lifetime_revenue', 0):,} / AR ${account.get('outstanding_ar', 0):,} "
            "-- SOP allows direct re-parent."
        )
    else:
        ptype = "reparent_rename"
        reason = (
            f"{address} matches website exactly; lifetime revenue "
            f"${account.get('lifetime_revenue', 0):,} / AR ${account.get('outstanding_ar', 0):,} "
            "-- SOP allows direct re-parent and rename."
        )
    return ptype, changes, _patch_call(account, changes), reason


def match_locations(locations, accounts):
    """Match every website location against the CRM.

    Returns (proposals, near_misses, matched_account_ids). Exact matches
    produce no proposal; every other outcome does.
    """
    proposals = []
    near_misses = []
    matched_account_ids = set()
    proposal_id = 0
    for location in locations:
        proposal_id += 1
        candidates = [
            a for a in accounts if _same_city_state(a, location) and _account_id(a)
        ]
        account = _strong_match(location, candidates)
        if account is not None:
            matched_account_ids.add(_account_id(account))
            ptype, changes, api_calls, reason = classify(location, account)
            if ptype != "exact":
                proposals.append(
                    _proposal(proposal_id, ptype, location, account, changes, api_calls, reason)
                )
        else:
            payload = new_account_payload(location)
            proposals.append(
                _proposal(
                    proposal_id,
                    "create",
                    location,
                    None,
                    payload,
                    [{"method": "POST", "path": "/accounts", "body": payload}],
                    "Website lists this community; no CRM account at this street in this city.",
                )
            )
            for candidate in candidates:
                near_misses.append(
                    {
                        "location_url": location.get("url"),
                        "location_name": location["name"],
                        "location_street": location["street"],
                        "rejected_account_id": _account_id(candidate),
                        "rejected_account_name": candidate.get("name"),
                        "rejected_account_street": candidate.get("street"),
                        "reason": "Same city but different street -- different facility; "
                        "not re-parented or renamed.",
                    }
                )
    return proposals, near_misses, matched_account_ids


def _duplicate_score(account, locations):
    """How 'correct' an account looks; the highest score is the survivor.

    Correct name + Bellhaven parent + contacts wins; website admin/phone
    is the tiebreak.
    """
    score = 0
    if (account.get("parent_id") or "") == BELLHAVEN_PARENT_ID:
        score += 2
    if "bellhaven" in (account.get("name") or "").lower():
        score += 2
    if account.get("contacts"):
        score += 1
    for location in locations:
        if normalize_street(location["street"]) != normalize_street(account.get("street", "")):
            continue
        if location["city"].strip().lower() != (account.get("city") or "").strip().lower():
            continue
        contact_names = [c.get("name", "") for c in account.get("contacts", [])]
        if location.get("administrator") in contact_names:
            score += 1
        if location.get("phone") and location.get("phone") == account.get("phone"):
            score += 1
    return score


def find_duplicates(accounts, locations, start_id=1000):
    """Flag extra CRM accounts sharing normalized (street, city, state).

    A group only yields duplicates when one member is the correct
    Bellhaven record; the other members are duplicates of the survivor.
    """
    groups = {}
    for account in accounts:
        if not _account_id(account):
            continue
        key = (
            normalize_street(account.get("street", "")),
            (account.get("city") or "").strip().lower(),
            (account.get("state") or "").strip().upper(),
        )
        if key[0]:
            groups.setdefault(key, []).append(account)
    proposals = []
    proposal_id = start_id
    for key, group in groups.items():
        if len(group) < 2:
            continue
        if not any(is_bellhaven_family(a) for a in group):
            continue
        survivor = max(group, key=lambda a: _duplicate_score(a, locations))
        for account in group:
            if _account_id(account) == _account_id(survivor):
                continue
            proposal_id += 1
            changes = {"duplicate_of_account": _account_id(survivor), "status": "Inactive"}
            proposals.append(
                _proposal(
                    proposal_id,
                    "duplicate",
                    None,
                    account,
                    changes,
                    _patch_call(account, changes),
                    f"{account.get('street')}, {account.get('city')} {account.get('state')} "
                    f"{account.get('zip', '')} -- same normalized address as survivor "
                    f"{survivor.get('name')} ({_account_id(survivor)}).",
                )
            )
    return proposals


def find_needs_review(accounts, matched_account_ids, start_id=2000):
    """Bellhaven-family CRM accounts with no website location."""
    proposals = []
    proposal_id = start_id
    for account in accounts:
        account_id = _account_id(account)
        if not account_id:
            continue
        if account_id in matched_account_ids:
            continue
        if not is_bellhaven_family(account):
            continue
        proposal_id += 1
        changes = {"status": "Needs Review"}
        proposals.append(
            _proposal(
                proposal_id,
                "needs_review",
                None,
                account,
                changes,
                _patch_call(account, changes),
                "Bellhaven-family account with no location on the website; "
                "flagged for review, not inactivated or re-parented.",
            )
        )
    return proposals
