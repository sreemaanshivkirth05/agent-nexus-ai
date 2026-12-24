from uuid import uuid4

import pytest
from pydantic import ValidationError

from shared.operations.contracts import HumanDecision, PolicyDefinition, evaluate_policy


@pytest.mark.parametrize(
    ("action", "research", "reason"),
    [
        ("maintenance_review", False, "denied_action"),
        ("invoice_followup", False, "missing_research"),
        ("invoice_followup", True, "human_approval_required"),
        ("utilization_review", True, "denied_action"),
    ],
)
def test_policy_precedence_and_human_approval(action, research, reason):
    policy = PolicyDefinition(
        allowed=["maintenance_review", "invoice_followup"],
        denied=["maintenance_review"],
        require_research=True,
    )
    result = evaluate_policy(policy, action, research)
    assert result.reason == reason
    assert result.allowed == (reason == "human_approval_required")


def test_approval_contract_rejects_client_supplied_actor():
    with pytest.raises(ValidationError):
        HumanDecision.model_validate(
            {
                "decision": "approve",
                "policy_id": uuid4(),
                "fingerprint": "a" * 64,
                "actor_id": uuid4(),
            }
        )
