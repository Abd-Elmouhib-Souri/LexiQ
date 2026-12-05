# DS4 - V4 Conditional Payroll Integration

## 1. Qualification status

- Owner: Ghofrane - DS4 Lawyer Track
- Date: 2026-11-29
- Branch: ds4/track-b-compliance-integration
- Status: technical qualification passed; collective integration pending.

## 2. Functional objective

Integrate DS1 conditional payroll annotations and DS5 salary
assessments into DS4 preliminary legal deliverables while
preserving original exchanges, documentary traceability,
professional hypotheses and legal uncertainty.

## 3. Implemented components

| Component | Responsibility |
|---|---|
| v1_conditional_payroll_context.py | Structural context validation |
| v1_conditional_payroll_business.py | Documentary business consistency |
| v1_e2e_conditional_payroll.py | E2E documentary and salary binding |
| v1_e2e_conditional_payroll_provider.py | Independent backend references |
| v1_conditional_payroll_gate.py | Preliminary generation authorization |
| v1_conditional_payroll_policy.py | Independent routing and anti-bypass |
| v1_e2e_orchestrator.py | PREPARED and configured LIVE integration |
| v1_e2e_safe_execution.py | Safe argument and failure handling |
| v1_legal_deliverables_s7.py | Conditional context preservation |
| v1_legal_report_s8.py | Independent context reconstruction |

## 4. Execution sequence

1. Independent source coverage.
2. Documentary and salary preflight.
3. Trusted salary correlation.
4. Salary business assessment.
5. Independent conditional routing policy.
6. Conditional context resolution.
7. Documentary business authorization gate.
8. DS2 authorization and retrieval in configured LIVE mode.
9. DS4 analysis.
10. S7 generation.
11. S8 generation and independent context reconstruction.
12. Final context integrity checks.

Conditional authorization precedes DS2 retrieval and
preliminary legal deliverable generation.

## 5. Technical guarantees

- Original DS5 exchanges preserved.
- Explicit professional hypotheses preserved.
- Case, request, document, subject and evidence consistency checked.
- Documentary citation references checked.
- Documentary employee name consistency checked.
- Required documentary parameters checked.
- Salary calculation and documentary period consistency checked.
- Exact conditional scenario identifier coverage.
- Duplicate and missing business evaluations rejected.
- Documentary conflicts block preliminary generation.
- Mandatory context omission rejected under configured policy.
- Unauthorized context injection rejected.
- Client-supplied internal authorization arguments rejected.
- Conditional failures normalized without internal error disclosure.
- No automatic fallback following conditional rejection.
- S7 and S8 conditional contexts checked against authorized context.
- No automatic salary debt or legal conclusion.

## 6. Qualification evidence

### Step 840 - E2E regression

- 26 test files.
- 1013 tests passed.
- Duration: 3297.37 seconds.
- Existing E2E regression: passed.

### Step 849 - Final targeted V4 qualification

| Test suite | Passed |
|---|---:|
| Conditional business validation | 28 |
| Conditional context validation | 40 |
| Conditional authorization gate | 21 |
| Conditional routing policy | 21 |
| Conditional S7/S8 integration | 15 |
| Conditional E2E resolution | 32 |
| Positive conditional E2E | 3 |
| Conditional routing integration | 12 |
| Total | 172 |

Duration: 185.57 seconds.

Both qualification runs passed without reported failures.
The runs overlap and must not be added as independent totals.

## 7. Positive E2E scenarios

The PREPARED and configured LIVE paths use real internal
DS4 validators and actual S7/S8 generation.

Synthetic documentary values, citation excerpts, extracted
facts and review references are rebuilt consistently.

Backend trust decisions and external retrieval responses
remain simulated.

Negative routing and blocking integration tests isolate
some upstream dependencies using mocks.

## 8. Explicit limitations

- No production backend authentication qualification.
- No production authorization or persistent storage qualification.
- Documentary consistency does not establish authenticity.
- Employee name consistency does not authenticate identity.
- Synthetic review references do not establish real human approval.
- Prime amount consistency does not verify prime classification.
- Prime line-to-code association requires further qualification.
- Professional hypotheses remain unverified.
- Applicable salary grid and subsequent SMIG changes remain
  subject to source verification.
- No official legal applicability or lawyer validation.
- Monetary rounding policy requires collective validation.

## 9. Production configuration requirement

The independent conditional policy provider must be
configured for every production entry point supporting
conditional payroll execution.

Legacy instances without conditional providers retain
their non-conditional compatibility behavior.

Consequently, anti-bypass protection depends on trusted
production routing and mandatory provider configuration.

The proposed internal provider contracts require
coordination with DS1 before collective integration.

## 10. Fixture provenance

The synthetic conditional handoff fixture is derived from:

- DS1 PR #89.
- Reviewed revision: cc38d2d.
- Source: docs/conditional_case_payroll/ds4_handoff.example.json.

The fixture is not an authenticated production case.

## 11. Contract preservation

No official shared Track A, Track B or DS3 contract
modification was introduced by this V4 implementation.

The conditional policy, resolution and authorization
structures are internal proposed DS4 integration contracts.

## 12. Delivery decision

V4 technical qualification: PASSED.

Collective review and integration: PENDING.

Production LIVE authentication: reserved for V9.

Human legal acceptance: reserved for V10.

No unilateral merge into main.
