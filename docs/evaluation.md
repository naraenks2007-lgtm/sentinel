# Project Sentinel — Evaluation & Metrics Methodology

Sentinel tracks operational evaluation metrics deterministically from PostgreSQL timestamps and execution records (`GET /api/dashboard/evaluation`):

| Metric | Calculation |
| :--- | :--- |
| **Investigation Duration (ms)** | Wall-clock elapsed milliseconds recorded on `InvestigationSession.duration_ms`. |
| **Recovery Success Rate (%)** | `(count(status == "executed") / count(status in {"executed", "failed"})) * 100`. |
| **Verification Success Rate (%)** | `(count(outcome == "successful") / total verification_results) * 100`. |
| **Mean Time to Recovery (MTTR, s)** | Average of `(resolved_at - first_observed_at)` in seconds across resolved incidents. |
| **Error Rate (%)** | `(failed_requests / total_requests) * 100` (returns `None` if `total_requests <= 0`). |
| **Latency Deviation (%)** | `((current_latency - baseline_latency) / baseline_latency) * 100` (returns `None` if `baseline <= 0`). |

**Calibration & Abstention Policy**:
- All AI root-cause hypotheses are explicitly tagged `calibration_status: "uncalibrated"` because no labeled ground-truth incident benchmark dataset has been evaluated against them yet.
- Numerical probability scores are never fabricated.
- When telemetry/evidence is missing, the coordinator abstains with `"Insufficient evidence to determine the root cause."`.
