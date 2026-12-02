"""Thin client for the Meridian CRM API.

All writes go through this client so the pipeline and the apply step share
one place that knows the auth header, pagination and status codes.
"""

import requests

from .config import API_BASE, TOKEN


class CRMClient:
    """Authenticated client for the Meridian CRM accounts API."""

    def __init__(self, token=TOKEN, api_base=API_BASE):
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}"})
        self.api_base = api_base

    def list_accounts(self, page_size=200):
        """Fetch every account, paginating until a page returns fewer rows."""
        accounts = []
        page = 1
        while True:
            resp = self.session.get(
                f"{self.api_base}/accounts",
                params={"page": page, "page_size": page_size},
                timeout=30,
            )
            resp.raise_for_status()
            batch = resp.json()
            if isinstance(batch, dict):
                batch = batch.get("accounts", batch.get("data", []))
            for account in batch:
                # Some records carry account_id instead of id.
                if "id" not in account and account.get("account_id"):
                    account["id"] = account["account_id"]
            accounts.extend(batch)
            if len(batch) < page_size:
                break
            page += 1
        return accounts

    def get_account(self, account_id):
        resp = self.session.get(f"{self.api_base}/accounts/{account_id}", timeout=30)
        resp.raise_for_status()
        return resp.json()

    def create_account(self, payload):
        """POST /accounts; the API returns 201 with the created account."""
        resp = self.session.post(f"{self.api_base}/accounts", json=payload, timeout=30)
        if resp.status_code != 201:
            resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict) and not data.get("id"):
            # The id may be nested under "account"/"data" or named account_id.
            nested = data.get("account") or data.get("data")
            if isinstance(nested, dict):
                data["id"] = nested.get("id") or nested.get("account_id")
            else:
                data["id"] = data.get("account_id")
        return data

    def update_account(self, account_id, payload):
        """PATCH /accounts/{id} with the fields to change."""
        resp = self.session.patch(
            f"{self.api_base}/accounts/{account_id}", json=payload, timeout=30
        )
        resp.raise_for_status()
        return resp.json()
