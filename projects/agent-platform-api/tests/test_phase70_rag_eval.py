import pytest

from tests.rag_eval.run_eval import evaluate_rag_dataset


@pytest.mark.asyncio
async def test_rag_eval_harness_meets_quality_and_refusal_gates():
    """Verify EN/HI/Hinglish retrieval quality and calibrated min_confidence=0.45 refusal accuracy."""
    report = await evaluate_rag_dataset(thresholds=[0.45], top_k=4)
    assert report["total_queries"] >= 60
    assert report["recall_at_1"] >= 0.90
    assert report["recall_at_k"] >= 0.95
    assert report["mrr"] >= 0.90

    row = report["threshold_sweep"][0]
    assert row["min_confidence"] == 0.45
    assert row["false_refusals"] == 0
    assert row["refusal_f1"] >= 0.90
    assert row["decision_accuracy"] >= 0.95
