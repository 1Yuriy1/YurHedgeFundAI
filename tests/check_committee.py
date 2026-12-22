"""Check role isolation, handoffs and unavailable analysts without model or market access."""
import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))
from fund import committee  # noqa: E402


class Analyst:
    def __init__(self, fail=None):
        self.fail = fail
        self.seen = {}

    def complete(self, prompt, payload):
        role = next(k for k, (title, _) in committee.ROLES.items() if f"You are the {title}." in prompt)
        self.seen[role] = json.loads(payload)
        if role == self.fail:
            raise RuntimeError("sensitive error details")
        return f"Review by {role}"


with patch.object(committee, "supplement", side_effect=lambda role: f"data for {role}"):
    model = Analyst()
    opinions, failures = committee.review(model, {"sample": "evidence"})
    assert not failures and len(opinions) == len(model.seen) == 13
    assert not model.seen["quant"]["earlier reviews"]
    assert len(model.seen["pm"]["earlier reviews"]) == 9
    for role in ("risk", "compliance"):
        assert model.seen[role]["earlier reviews"]["pm"] == "Review by pm"
        assert len(model.seen[role]["earlier reviews"]) == 10
    assert set(model.seen["cio"]["earlier reviews"]) == set(opinions) - {"cio"}
    assert model.seen["scientist"]["additional evidence"] == "data for scientist"
    model = Analyst("risk")
    opinions, failures = committee.review(model, {})
    assert failures == ["risk"] and "cio" not in model.seen and "sensitive" not in str(opinions)
    assert committee.review(Analyst(), {}, "events") == ({"events": "Review by events"}, [])
print("all committee checks passed")
