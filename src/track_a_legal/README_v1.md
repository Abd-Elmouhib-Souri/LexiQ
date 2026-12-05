# DS4 Lawyer Track - Version 1

## 1. Scope

Owner: Ghofran Maaoui

DS4 v1 implements preparatory legal case analysis, reference
validation, evidence mapping, and structured responses.

The implementation follows the principle "Citation ou Silence":
no legal conclusion or citation is invented.

This version does not provide final legal advice.

## 2. Main components

| Module | Responsibility |
|---|---|
| `v1_handler.py` | Public entry point and structured responses |
| `v1_case_analysis.py` | Case analysis and status determination |
| `v1_timeline.py` | Timeline processing |
| `v1_reference_validation.py` | Reference checks |
| `v1_document_fact_validation.py` | Document fact assessment |
| `v1_legal_source_validation.py` | Legal source assessment |
| `v1_legal_version_validation.py` | Legal version checks |
| `v1_temporal_consistency.py` | Temporal consistency checks |

## 3. JSON contracts

Request schema:

`data/mock_cards/schemas/track_a_request.v1.schema.json`

Response schema:

`data/mock_cards/schemas/track_a_response.v1.schema.json`

Contract version: `track_a.v1`.

The official schemas are the source of truth for field-level
requirements and response constraints.

## 4. Entry point

```python
from src.track_a_legal.v1_handler import handle_v1

# Submit a request conforming to the official Request v1 schema.
response = handle_v1(request)
```

Possible response statuses:

- `ok`: a structured analysis result is returned.
- `refus`: the request is refused with a structured reason.
- `erreur`: an internal processing error is reported safely.

## 5. Analysis behavior

The analysis validates the request and checks references,
document facts, legal sources, and temporal information.

Evidence mapping uses explicit event-to-evidence references.
It does not invent evidence relationships.

The current analysis does not generate a legal conclusion.

## 6. Analysis statuses

The current decision priority is:

1. `contradictory_evidence`: explicit contradictions are declared.
2. `insufficient_evidence`: validation or evidence issues exist.
3. `preparatory`: neither condition above is detected.

Contradictions are not inferred automatically.

This priority is an implementation rule of DS4 v1, not a
requirement established by the JSON Schema alone.

## 7. Known contract limitations

The Response v1 schema currently requires
`result.contradictions` to contain zero items (`maxItems: 0`).

Therefore, declared contradiction details cannot be returned
in that field.

The status `contradictory_evidence` can indicate their presence,
but does not provide their detailed explanation.

Internal reference errors may contain more diagnostic
information than the public response exposes.

The `supported` analysis status is not produced by the current
case-analysis implementation.

No final legal conclusion or unsupported citation is generated.

## 8. Testing

Run DS4 tests:

```powershell
# Execute all DS4 tests.
python -m pytest src/track_a_legal/tests -q
```

Run the complete repository test suite:

```powershell
# Execute all discovered project tests.
python -m pytest -q
```

Historical full-suite result before the 2026-11-29 qualification:

747 passed (2026-11-17).

## 9. Integration notes

DS1 should consume the structured response through `handle_v1()`.

DS2 legal source assessments remain conservative when temporal
applicability cannot be confirmed.

DS3 document facts must be assessed before being treated as
confirmed support.

Any change to the official JSON contracts must be coordinated
with the team before integration.

## 10. Pending work

- Coordinate integration with DS1, DS2, and DS3.
- Clarify how detailed contradictions should be exposed.
- Complete domain-specific golden sets and evaluation metrics.
- Review and merge the v1 implementation through a Pull Request.

## Optional server-side PDF verification

PDF verification is disabled by default.

The trusted PDF directory must be configured by the server,
never by the end-user request.

    from src.track_a_legal.tools.ds1_v1_adapter import DS1TrackAV1Adapter
    from src.track_a_legal.tools.ds2_v1_pipeline import run_ds2_ds4_v1_pipeline

    adapter = DS1TrackAV1Adapter(pdf_root=trusted_pdf_directory)
    response = adapter(ds1_payload)

    response = run_ds2_ds4_v1_pipeline(
        ds4_request,
        ds2_request,
        pdf_root=trusted_pdf_directory,
    )

Document identifiers must be safe local filenames.

Missing pages, unavailable documents, unsafe identifiers
and unmatched excerpts are reported through uncertain_information.

Sources failing documentary verification are excluded from
legal_sources_used when PDF verification is enabled.

A textual match does not establish official authenticity,
legal relevance or temporal applicability.

No automatic legal conclusion is authorized.

The shared Track A v1 JSON contracts remain unchanged.
Production activation requires coordination with DS1 and DS2.


## 12. Strict E2E integration extension - 2026-11-28

The official Track A v1 handler remains available.

The strict E2E integration extension provides:

- DS3 strict documentary validation.
- DS5 salary context and original exchange preservation.
- Trusted documentary review verification.
- Independent coverage validation.
- Trusted salary correlation.
- Salary business and temporal observations.
- DS2 retrieval authorization.
- Strict prepared and configured LIVE execution modes.
- S7/S8 documentary and salary integrity.
- Safe execution errors.

Main integration interfaces:

    from src.track_a_legal.v1_e2e_orchestrator import (
        StrictDS4E2EOrchestrator,
    )

    from src.track_a_legal.v1_e2e_safe_execution import (
        execute_e2e_safely,
    )

Provider configuration must remain server-side.

See the complete integration guide:

[DS4 E2E LIVE Integration](../../docs/DS4_E2E_LIVE_INTEGRATION.md)

Delivery documentation:

[DS4 Delivery](../../docs/ds4_track_a_v1_delivery/README.md)

Technical validation:

[Validation Report](../../docs/ds4_track_a_v1_delivery/VALIDATION_REPORT.md)

The extension is published on the dedicated DS4 branch.
Real LIVE integration, collective contract approval and
official legal validation remain pending.

## Updated qualification - 2026-11-29

The latest full-suite execution supersedes the historical
consolidated qualification figures as the current local baseline.

- 8070 passed.
- 0 failed.
- 1 skipped.
- 1 warning.
- Duration: 3620.37 seconds (1:00:20).
- Single full-suite execution.
- Includes 27 permanent Wiem R1-R6 regression tests.

The skipped test concerns Windows symbolic-link permissions.
The skipped security behavior remains unverified.
The Paddle ccache warning is non-blocking.

The previous 8043 successful tests across two executions
remain historical qualification evidence.

The historical OpenCV namespace reservation has been resolved locally; see the qualification update below.
Real LIVE integration, collective contract approval and
official legal validation remain pending.

## DS3 and OpenCV qualification update - 2026-11-29

### Local environment

- OpenCV namespace reservation resolved in the dedicated
  DS4 validation environment.
- Only opencv-contrib-python 4.10.0.84 is installed.
- Imported cv2 version: 4.10.0.
- PaddlePaddle: 3.3.1.
- PaddleOCR: 3.7.0.
- pip check: no broken requirements.
- DS3 regression: 414 passed, 0 failed, 1 skipped,
  1 warning in 95.93 seconds.
- Real local PaddleOCR scanned-payslip test passed.
- Tested delivery revision: 92d8046.

The skipped OCR cache security test requires symbolic-link
permissions unavailable on this Windows workstation.
Hadil reported a successful execution under Linux.
This external result was not independently reproduced by DS4.
The ccache warning is non-blocking.

### Ahmed DS3 response qualification

The original DS3 response REQ-DS3-ABS-001 was received
and qualified locally against the current DS4 interfaces.

- Case: CASE-DS4-ABS-001.
- Document: DS4-ABS-PAY-001.
- Three monetary facts converted with source citations.
- Strict request and response validation completed.
- S7/S8 preparatory reports generated successfully.
- No automatic confirmation of documentary facts.
- No authenticated backend association established.
- No fresh DS3 LIVE extraction performed by DS4.
- No legal conclusion or salary debt established.

Technical compatibility is established for the received response.
Authenticated confirmation and human legal validation remain pending.
