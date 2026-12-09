"""Quality gates that run offline in CI (same logic as evals/run_evals.py)."""
from evals.run_evals import eval_rag, eval_routing


def test_rag_recall_and_faithfulness():
    r = eval_rag()
    assert r["recall_at_5"] >= 0.85
    assert r["faithfulness"] >= 0.90


def test_routing_accuracy():
    assert eval_routing()["routing_accuracy"] >= 0.90


def test_knowledge_refuses_when_not_in_policies():
    from storeops.agents.knowledge import extractive_answer

    out = extractive_answer("zebra quantum lasagna", [])
    assert out["grounded"] is False and out["citations"] == []
