from filinglens.eval.metrics import precision_at_k, recall_at_k


def test_metrics():
    assert recall_at_k(["a", "b", "c"], {"a", "c"}, 2) == 0.5
    assert precision_at_k(["a", "b", "c"], {"a", "c"}, 2) == 0.5
