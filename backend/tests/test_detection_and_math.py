"""Deterministic metric math and anomaly detection tests."""

from app.detection.anomaly_engine import (
    compute_error_rate,
    compute_latency_deviation_pct,
    compute_moving_average,
    compute_rate_of_change,
    run_isolation_forest_check,
)


def test_metric_calculations_and_zero_guards():
    assert compute_error_rate(5, 100) == 5.0
    assert compute_error_rate(0, 0) is None
    assert compute_error_rate(3, -1) is None

    assert compute_latency_deviation_pct(150.0, 50.0) == 200.0
    assert compute_latency_deviation_pct(100.0, 0.0) is None

    assert compute_moving_average([10.0, 20.0, 30.0], window=2) == 25.0
    assert compute_moving_average([], window=5) is None

    assert compute_rate_of_change([100.0, 150.0]) == 50.0
    assert compute_rate_of_change([0.0, 50.0]) is None


def test_isolation_forest_requires_sufficient_history():
    too_short = run_isolation_forest_check([10.0] * 10, 50.0)
    assert too_short["executed"] is False

    normal_hist = [50.0 + (i * 0.25) for i in range(40)]
    outlier = run_isolation_forest_check(normal_hist, 500.0)
    assert outlier["executed"] is True
    assert outlier["is_outlier"] is True
    assert outlier["is_probability"] is False
