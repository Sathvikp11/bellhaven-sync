"""Review app: human review queue for sync proposals.

Run: python -m src.review_app  (http://localhost:5000)
- GET / lists every proposal in data/proposals.json with the website
  evidence next to the CRM evidence and the exact API payload that
  would be sent.
- POST /decide {proposal_id, decision: approved|rejected, note}
  writes the decision to data/decisions.json.

Nothing in this app touches the CRM. Writes happen only via
src/apply.py after review.
"""

import json
from pathlib import Path

from flask import Flask, jsonify, render_template_string, request

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
PROPOSALS_PATH = DATA_DIR / "proposals.json"
DECISIONS_PATH = DATA_DIR / "decisions.json"

app = Flask(__name__)

PAGE = """
<!doctype html>
<html>
<head><title>Bellhaven Sync - Review queue</title></head>
<body>
  <h1>Bellhaven Sync - Review queue</h1>
  <p>Nothing here touches the CRM. Approvals are applied later by
  <code>python -m src.apply --apply</code>.</p>
  {% for proposal in proposals %}
  <section style="border:1px solid #ccc; padding:1em; margin:1em 0;">
    <h2>#{{ proposal.id }} - {{ proposal.type }} - {{ proposal.account_name or proposal.changes.get('name', '') }}</h2>
    <p>{{ proposal.reason }}</p>
    <h3>Website evidence</h3>
    <pre>{{ proposal.evidence.website | tojson(indent=2) }}</pre>
    <h3>CRM evidence</h3>
    <pre>{{ proposal.evidence.crm | tojson(indent=2) }}</pre>
    <h3>API payload</h3>
    <pre>{{ proposal.api_calls | tojson(indent=2) }}</pre>
    <p>SOP check: revenue {{ proposal.sop_check.lifetime_revenue }},
       AR {{ proposal.sop_check.outstanding_ar }},
       CHOW {{ proposal.sop_check.chow }}</p>
    <form method="post" action="/decide">
      <input type="hidden" name="proposal_id" value="{{ proposal.id }}">
      <label>Decision
        <select name="decision">
          <option value="approved">approved</option>
          <option value="rejected">rejected</option>
        </select>
      </label>
      <label>Note <input type="text" name="note"></label>
      <button type="submit">Save decision</button>
    </form>
  </section>
  {% endfor %}
</body>
</html>
"""


def _load_proposals():
    if not PROPOSALS_PATH.exists():
        return []
    return json.loads(PROPOSALS_PATH.read_text())


def _load_decisions():
    if not DECISIONS_PATH.exists():
        return []
    return json.loads(DECISIONS_PATH.read_text())


@app.get("/")
def index():
    return render_template_string(PAGE, proposals=_load_proposals())


@app.post("/decide")
def decide():
    data = request.get_json(silent=True) or request.form
    proposal_id = data.get("proposal_id")
    decision = data.get("decision")
    note = data.get("note", "")
    if decision not in ("approved", "rejected"):
        return jsonify({"error": "decision must be 'approved' or 'rejected'"}), 400
    proposals = {str(p.get("id")): p for p in _load_proposals()}
    proposal = proposals.get(str(proposal_id), {})
    record = {
        "id": proposal.get("id", proposal_id),
        "type": proposal.get("type"),
        "account_id": proposal.get("account_id"),
        "account_name": proposal.get("account_name"),
        "location_url": proposal.get("location_url"),
        "changes": proposal.get("changes"),
        "reason": proposal.get("reason"),
        "decision": decision,
        "note": note,
    }
    decisions = _load_decisions()
    for i, existing in enumerate(decisions):
        if str(existing.get("id")) == str(proposal_id):
            decisions[i] = record
            break
    else:
        decisions.append(record)
    DATA_DIR.mkdir(exist_ok=True)
    DECISIONS_PATH.write_text(json.dumps(decisions, indent=2))
    return jsonify(record)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
