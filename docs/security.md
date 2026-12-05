# Project Sentinel — Security Architecture

1. **No Arbitrary Infrastructure Execution**: The LLM never executes shell commands, Docker commands, or arbitrary HTTP calls. It can only output a string `recommended_action` which the backend validates against `remediation_actions` and `ALLOWED_DEMO_TARGETS`.
2. **Mandatory Human Approval**: Actions with `requires_approval=True` cannot execute until an authenticated `operator` or `admin` creates an `ApprovalRecord` via `POST /api/recovery/{id}/approve`.
3. **No Self-Approval**: AI agents have no credentials or code path to approve recovery executions.
4. **Prompt-Injection Defense**: All untrusted logs, traces, metrics, and historical memories are wrapped in `<UNTRUSTED_DATA>` delimiters (`wrap_untrusted_data` in `app/core/security.py`) with explicit instruction-like pattern flagging.
5. **Secret Isolation & Redaction**: API keys are loaded strictly from environment variables, never returned to the frontend (`/api/settings/status` returns only boolean `configured`), scrubbed before Hindsight retention (`scrub_sensitive_text`), and masked in JSON logs (`redact_secrets`).
6. **Isolated Fault Lab**: Fault injection targets strictly the isolated demo services (`demo-api`, `demo-worker`, `demo-postgres`, `toxiproxy-gateway`), with bounded durations (`10s–300s`) and emergency stop.
7. **Verification Gate**: `PATCH /api/incidents/{id}` refuses `status="resolved"` unless a passing `VerificationResult` (`outcome == "successful"`) exists in PostgreSQL.
