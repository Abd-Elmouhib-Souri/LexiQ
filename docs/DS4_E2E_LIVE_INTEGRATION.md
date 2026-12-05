# DS4 - Strict E2E LIVE Integration Guide

## 1. Current status

- Strict E2E orchestration implemented.
- Prepared execution qualified.
- Configured LIVE execution qualified with simulated providers.
- Real LIVE integration pending.
- No automatic legal conclusion or salary debt determination.
- Internal integration contracts require team approval.

## 2. Architecture

    DS1 authenticated context
        -> Independent coverage manifest
        -> Business preflight
        -> DS3 documentary review verification
        -> DS5 salary correlation
        -> Salary business assessment
        -> DS2 authorization and retrieval (LIVE only)
        -> DS4 legal analysis
        -> S7 legal deliverables
        -> S8 legal report
        -> Preparatory result

## 3. Orchestrator interfaces

Module: src.track_a_legal.v1_e2e_orchestrator

Class: StrictDS4E2EOrchestrator

Constructor dependencies:

- manifest_provider: mandatory.
- review_verifier: mandatory for reviewed documents.
- correlation_provider: mandatory for non-empty salary exchanges.
- ds2_authorization_provider: mandatory for LIVE retrieval.
- retrieval_provider: mandatory for LIVE retrieval.

Prepared execution:

    orchestrator.run(
        request=request,
        ds3_documents=documents,
        ds5_exchanges=exchanges,
    )

LIVE execution:

    orchestrator.run_live(
        request=request,
        ds2_request=retrieval_request,
        ds3_documents=documents,
        ds5_exchanges=exchanges,
    )

Providers must be configured by trusted server-side code.

## 4. DS1 - CoverageManifestProvider

Signature:

    provider(case_id=case_id, request_id=request_id)

Response version: ds4_e2e_manifest_provider.v1

Required response fields:

- provider_response_version
- case_id
- request_id
- actor_authenticated
- actor_authorized
- manifest_current
- manifest

Manifest version: ds4_e2e_coverage.v1

Manifest fields:

- manifest_version
- case_id
- request_id
- expected_ds3_document_ids
- expected_ds5_request_ids

Trust indicators must be actual boolean True values.

References must originate from independent trusted storage,
not from the untrusted submitted source collections.

## 5. DS1 - ReviewTrustVerifier

Signature:

    verifier(binding)

Response version: ds4_ds3_review_verification.v1

Required fields:

- verification_version
- binding_sha256
- verified
- reviewer_authenticated
- reviewer_authorized
- session_valid
- replay_policy_satisfied
- case_id
- request_id
- review_id
- organization_id
- user_id
- role

All five verification indicators must be True.

The backend must independently verify the original review,
actor identity, authorization, session, document association,
fact selection and replay policy.

The backend must not simply echo the supplied fingerprint.

Repeated verification must be read-only and idempotent.

Human confirmation does not prove official authenticity.

## 6. DS1 - SalaryCorrelationProvider

Signature:

    provider(case_id=case_id, request_id=request_id)

Response version: ds4_salary_correlation_provider.v1

Required fields:

- provider_response_version
- case_id
- request_id
- actor_authenticated
- actor_authorized
- associations_current
- correlation_manifest
- expected_correlation_sha256

Trust indicators must be actual boolean True values.

Manifest version: ds4_salary_correlation.v1

Manifest fields:

- correlation_version
- case_id
- request_id
- associations

Association fields:

- ds5_request_id
- association_mode
- subject_id
- document_ids

Supported modes:

- independent_simulation: null subject and empty documents.
- document_linked: known subject and matching documents.

The correlation fingerprint must bind independently stored
authorized salary exchanges and documentary associations.

Structural correlation does not establish salary debt.

## 7. DS1 - DS2AuthorizationProvider

Signature:

    provider(
        case_id=case_id,
        request_id=request_id,
        ds2_request_id=ds2_request_id,
    )

Response version: ds4_ds2_retrieval_authorization.v1

Required fields:

- authorization_version
- case_id
- request_id
- ds2_request_id
- actor_authenticated
- actor_authorized
- authorization_current
- retrieval_scope_authorized
- expected_ds4_request_sha256
- expected_ds2_request_sha256

All four authorization indicators must be True.

The provider receives identifiers only.

The backend must retrieve independently stored fingerprints
of the authorized complete DS4 and DS2 requests.

Requirements:

- Valid official request contracts.
- Non-blank retrieval query.
- Matching reference dates.
- No uncontrolled preexisting legal sources.
- Authorization before retrieval.

## 8. DS2 - DS2RetrievalProvider

Signature:

    provider(request, live=True)

Requirements:

- Official request and response contracts.
- Matching request identifiers.
- LIVE mode and successful retrieval.
- Preserve article versions and citations.
- Preserve temporal applicability metadata.
- No silent substitution of mock data.
- No automatic fallback.

DS4 does not independently prove corpus completeness.

## 9. DS3 - Documentary inputs

Each document contains:

- response
- subject_id
- document_links
- review_mode

Supported modes: reviewed and unreviewed.

Reviewed documents additionally require review_scope:

- review_id
- organization_id
- user_id
- role
- confirmed_fact_ids
- confirm_document_link

Preserve original responses and source provenance.

Unreviewed facts remain unconfirmed.

Reviewed facts require trusted backend verification.

Official documentary authenticity remains unconfirmed.

## 10. DS5 - Salary exchanges

Each exchange contains exactly:

- case_id
- request
- response

Preserve original DS5 requests and responses.

DS4 validates:

- Official contracts and identifiers.
- Monetary consistency and units.
- Professional hypotheses and declared origins.
- Printed salary references.
- Report line coverage and citations.
- Trusted correlation and temporal observations.
- Salary context integrity in S7 and S8.

Independent simulations remain distinct from
document-linked calculations.

No automatic determination of employee status,
professional classification or salary debt.

## 11. Canonical fingerprints

Use canonical_fingerprint from:

    src.track_a_legal.v1_ds3_review_integrity

Fingerprint rules:

- SHA-256.
- Sorted JSON object keys.
- Compact JSON separators.
- UTF-8 encoding.
- Unicode preserved.
- Non-finite numbers rejected.
- List ordering preserved.

All reference digests must be protected against unauthorized
modification and independently generated.

Matching hashes do not authenticate actors by themselves.

This is a project-specific convention, not RFC canonical JSON.

## 12. Safe execution interface

Module: src.track_a_legal.v1_e2e_safe_execution

    outcome = execute_e2e_safely(
        orchestrator=orchestrator,
        mode="live",
        arguments={
            "request": request,
            "ds2_request": retrieval_request,
            "ds3_documents": documents,
            "ds5_exchanges": exchanges,
        },
    )

Prepared mode omits ds2_request.

Execution version: ds4_safe_e2e_execution.v1

Outcomes:

- completed_preparatory
- blocked

Failure codes:

- COVERAGE_TRUST_FAILED
- DOCUMENT_REVIEW_FAILED
- BUSINESS_PREFLIGHT_FAILED
- SALARY_CORRELATION_FAILED
- DS2_AUTHORIZATION_FAILED
- DS2_RETRIEVAL_FAILED
- VALIDATION_FAILED
- INTERNAL_EXECUTION_FAILED

Failure responses exclude original exception messages,
tracebacks, partial reports and sensitive fingerprints.

No automatic retry or fallback.

Successful reports are not anonymized and require
server-side authorization and access control.

## 13. Legal and security limitations

- Backend trust assertions are not cryptographic proof.
- Human review is not official documentary authenticity.
- Temporal consistency is not legal applicability.
- Structural association is not proof of employment.
- Salary differences are not automatically salary debts.
- Preparatory execution is not lawyer validation.

Semantic reconstruction uses the same business implementation.
It detects result alteration but not common algorithmic defects.

## 14. Integration responsibilities

| Component | Responsibility |
|---|---|
| DS1 | Authentication and trusted backend providers |
| DS2 | Real legal retrieval and corpus completeness |
| DS3 | Original documentary responses and provenance |
| DS5 | Original salary exchanges |
| DS4 | Validation, orchestration, S7/S8 and safe errors |
| Team | Shared contracts and real E2E qualification |
| Legal expert | Official legal validation |

## 15. Qualification evidence

Global execution:

- 8041 passed.
- 2 failed due to outdated exception expectations.
- 1 skipped.
- 1 warning.
- Duration: 3786.25 seconds.

Targeted correction:

- 2 passed.
- Production code unchanged.
- Security checks preserved.

Consolidated evidence:

- 8043 successful tests across two executions.
- 1129 new tests qualified during P7.
- No known unresolved test failure.
- Historical limitation resolved by the 2026-11-29 execution.
- Skipped test documented; security behavior remains unverified.

Environment:

- Windows, Python 3.11.9.
- Dedicated validation environment.
- pytest 9.1.1.
- NumPy 2.3.5.
- FastAPI 0.143.0.
- HTTPX 0.28.1.
- Imported OpenCV 4.10.0.
- pip check successful.

OpenCV namespace reservation:

opencv-python 5.0.0.93 and opencv-contrib-python 4.10.0.84
are installed together. Review with DS3 is required.

The Paddle ccache warning was non-blocking.

## 16. LIVE activation checklist

- [ ] Approve internal DS4 integration contracts.
- [ ] Connect independent coverage manifest storage.
- [ ] Connect authenticated documentary review verification.
- [ ] Connect trusted salary association references.
- [ ] Connect independent DS2 retrieval authorization.
- [ ] Connect real DS2 LIVE retrieval.
- [ ] Confirm DS3 LIVE response alignment.
- [ ] Confirm DS5 salary assumptions and integration.
- [ ] Approve shared TND monetary policy.
- [ ] Activate documentary provenance.
- [ ] Execute real intercomponent success and failure scenarios.
- [ ] Complete human S6/S9 validation.
- [ ] Obtain official legal expert validation.

The system remains technically prepared for integration.
Real LIVE execution and legal validation are pending.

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
