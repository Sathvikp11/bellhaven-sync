"""Configuration for the Bellhaven sync pipeline.

All environment-specific values live here so the rest of the codebase
only imports constants from this module.
"""

import os

BASE_URL = os.environ.get(
    "BELLHAVEN_BASE_URL",
    "https://analyst-assessment-production.up.railway.app",
)
API_BASE = BASE_URL + "/api/v1"

# The Bellhaven Senior Living parent account in the Meridian CRM.
BELLHAVEN_PARENT_ID = "0015QAPLGS3FVYEEEM"

# API token for the Meridian CRM (set via the BELLHAVEN_API_TOKEN
# environment variable; in CI it comes from the repository secret).
TOKEN = os.environ.get("BELLHAVEN_API_TOKEN", "")
