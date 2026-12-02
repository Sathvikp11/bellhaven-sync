"""Daily sync pipeline: scrape -> fetch CRM -> match -> write proposals.

Run: python -m src.pipeline (needs BELLHAVEN_API_TOKEN in the environment).
Outputs: data/locations.json, data/accounts.json, data/proposals.json.
Idempotent: proposals whose target account already has a decision in
 data/decisions.json are dropped before writing proposals.json.
"""

import json
from collections import Counter
from pathlib import Path

from .crm import CRMClient
from .matching import find_duplicates, find_needs_review, match_locations
from .scraper import scrape_communities

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _decided_account_ids():
    """Account ids that already have a decision in data/decisions.json."""
    path = DATA_DIR / "decisions.json"
    if not path.exists():
        return set()
    decided = set()
    for decision in json.loads(path.read_text()):
        for key in ("account_id", "old_account_id"):
            if decision.get(key):
                decided.add(decision[key])
    return decided


def main():
    print("Scraping Bellhaven website...")
    locations = scrape_communities()
    print(f"  {len(locations)} communities")

    print("Fetching CRM accounts...")
    client = CRMClient()
    accounts = client.list_accounts()
    print(f"  {len(accounts)} accounts")

    proposals, near_misses, matched_ids = match_locations(locations, accounts)
    proposals += find_duplicates(accounts, locations)
    proposals += find_needs_review(accounts, matched_ids)

    decided = _decided_account_ids()
    if decided:
        before = len(proposals)
        proposals = [p for p in proposals if p.get("account_id") not in decided]
        print(f"Dropped {before - len(proposals)} proposals with existing decisions")

    DATA_DIR.mkdir(exist_ok=True)
    (DATA_DIR / "locations.json").write_text(json.dumps(locations, indent=2))
    (DATA_DIR / "accounts.json").write_text(json.dumps(accounts, indent=2))
    (DATA_DIR / "proposals.json").write_text(json.dumps(proposals, indent=2))
    (DATA_DIR / "near_misses.json").write_text(json.dumps(near_misses, indent=2))

    print()
    print(f"{'Type':<16}{'Count':>6}")
    print("-" * 22)
    for ptype, count in sorted(Counter(p["type"] for p in proposals).items()):
        print(f"{ptype:<16}{count:>6}")
    print("-" * 22)
    print(f"{'Total':<16}{len(proposals):>6}")
    print(f"Near-miss rejections recorded: {len(near_misses)}")
    print()
    print("Wrote data/locations.json, data/accounts.json, data/proposals.json")


if __name__ == "__main__":
    main()
