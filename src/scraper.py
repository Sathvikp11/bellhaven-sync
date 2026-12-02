"""Scraper for the Bellhaven Senior Living website.

Walks the public community directory (/communities?page=1..N) and then
visits each community detail page to pull the address, care offerings,
administrator and phone number. The directory is the source of truth for
which communities exist (it lists 34, even though the home page says 35).
"""

import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .config import BASE_URL

# Labels as they appear on a community detail page.
ADDRESS_LABEL = "ADDRESS"
CARE_LABEL = "CARE OFFERINGS"
ADMIN_LABEL = "ADMINISTRATOR"
PHONE_LABEL = "PHONE"

_ADDRESS_RE = re.compile(
    r"^(?P<street>.+?)\s*(?:,|\n)\s*(?P<city>[^,]+),\s*(?P<state>[A-Z]{2})\s+(?P<zip>\d{5}(?:-\d{4})?)\s*$",
    re.MULTILINE,
)


def _soup(session, url):
    resp = session.get(url, timeout=30)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "html.parser")


def _section_lines(soup, label):
    """Visible text lines under a labelled section heading."""
    text = soup.get_text("\n")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    try:
        start = next(i for i, line in enumerate(lines) if line.upper() == label)
    except StopIteration:
        return []
    out = []
    for line in lines[start + 1:]:
        if line.isupper() and len(line.split()) <= 3:
            break
        out.append(line)
    return out


def parse_address(address_text):
    """Split 'Street line / City, ST ZIP' into its parts."""
    flat = " ".join((address_text or "").split())
    match = _ADDRESS_RE.match(flat)
    if match:
        return (
            match.group("street"),
            match.group("city"),
            match.group("state"),
            match.group("zip"),
        )
    parts = [p.strip() for p in flat.split(",")]
    if len(parts) >= 3:
        state_zip = parts[-1].split()
        return (
            ", ".join(parts[:-2]),
            parts[-2],
            state_zip[0] if state_zip else "",
            state_zip[1] if len(state_zip) > 1 else "",
        )
    return flat, "", "", ""


def scrape_community(session, url):
    """Scrape one community detail page into a location dict."""
    soup = _soup(session, url)
    name = soup.find("h1").get_text(strip=True) if soup.find("h1") else ""
    address_lines = _section_lines(soup, ADDRESS_LABEL)
    care_lines = _section_lines(soup, CARE_LABEL)
    admin_lines = _section_lines(soup, ADMIN_LABEL)
    phone_lines = _section_lines(soup, PHONE_LABEL)
    street, city, state, zip_code = parse_address(" ".join(address_lines))
    return {
        "name": name,
        "street": street,
        "city": city,
        "state": state,
        "zip": zip_code,
        "care_types": care_lines,
        "administrator": admin_lines[0] if admin_lines else "",
        "phone": phone_lines[0] if phone_lines else "",
        "url": url,
    }


def scrape_communities(max_pages=10):
    """Scrape every community in the directory.

    Returns a list of dicts with keys: name, street, city, state, zip,
    care_types, administrator, phone, url.
    """
    session = requests.Session()
    session.headers.update({"User-Agent": "bellhaven-sync/1.0"})
    locations = []
    seen = set()
    for page in range(1, max_pages + 1):
        soup = _soup(session, f"{BASE_URL}/communities?page={page}")
        links = soup.select('a[href^="/communities/"]')
        slugs = []
        for link in links:
            href = link.get("href", "")
            slug = href.rstrip("/").split("/")[-1]
            if slug and slug != "communities" and slug not in seen:
                seen.add(slug)
                slugs.append(slug)
        if not slugs:
            break
        for slug in slugs:
            locations.append(
                scrape_community(session, urljoin(BASE_URL, f"/communities/{slug}"))
            )
    return locations


if __name__ == "__main__":
    import json

    print(json.dumps(scrape_communities(), indent=2))
