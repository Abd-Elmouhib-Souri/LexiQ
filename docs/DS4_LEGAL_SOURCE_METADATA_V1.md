# DS4 - Legal Source Metadata and Citability V1

## 1. Scope

Branch: ds4/legal-source-metadata-v1
Base revision: 46d7ea30304d3d4d7d2c30373c747b3ca44c34e9
Validation date: 2026-11-28

This implementation prepares DS4 for enriched DS2 legal-source
metadata while preserving conservative legal reasoning.

The official DS2 response schema remains unchanged by this PR.

This PR extends the official Track A v1 request schema
(data/mock_cards/schemas/track_a_request.v1.schema.json)
with four optional legal-source metadata properties:

- doc_kind: non-nullable enum.
- citable: non-nullable boolean.
- effective_from_origin: nullable string.
- sector: nullable string.

The extension is backward compatible with historical requests.
Its collective authorization remains pending. DS2 decisions
D74 and D90 do not constitute approval of the Track A v1
contract extension.

## 2. Supported metadata

| Field | Type | DS4 policy |
|---|---|---|
| doc_kind | Optional string enum | article, annexe, section, pointeur |
| citable | Optional boolean | Explicit false excludes legal support |
| effective_from_origin | Optional string or null | Provenance only |
| sector | Optional string or null | Documentary metadata only |

Missing fields remain absent.
Explicit null values are preserved where permitted.
No metadata is invented.

The aligned metadata types follow the official DS2 contract. Collective approval of their inclusion in Track A v1 remains pending.

## 3. Citability rules

- citable=false excludes the source from legal support.
- doc_kind=pointeur excludes the source from legal support.
- A pointer with citable=true is contradictory and excluded.
- Excluded sources remain available for diagnostic traceability.
- Candidate references are not certified legal conclusions.
- Legacy sources retain historical processing behavior.

Diagnostic codes:

- NON_CITABLE_LEGAL_SOURCE
- POINTER_NOT_LEGAL_SUPPORT
- CITABILITY_METADATA_CONTRADICTION

## 4. Adapter and reasoning safeguards

Both DS2-to-DS4 adapters preserve available metadata.

The internal adapter separates candidate identifiers from
complete diagnostic traceability.

Candidate citations retain their original relative order.

Global and per-result citation consistency remains mandatory,
including for excluded sources.

Candidate identifiers are independently recomputed before
building pillar assessments.

Missing, injected, duplicated or reordered candidate identifiers
are rejected.

When all sources are excluded, the reasoning engine returns
insufficient_sources without legal conclusions or citation IDs.

## 5. Temporal validation

Excluded sources cannot establish applicable-version group
coherence or create false applicable-version conflicts.

Independent temporal diagnostics remain available.

An effective-date origin does not establish legal applicability.

No legal validity is inferred from sector metadata.

## 6. Handler, S7 and S8 integration

Excluded sources do not appear in candidate legal rules.

S8 preserves excluded sources in diagnostic information.

S8 independently recomputes the S7 legal-rule collection and
rejects inconsistent supplied rules.

This includes injected, removed, modified or reordered rules.

Reports remain preparatory and lawyer_validated remains false.

No automatic legal conclusion is produced.

## 7. Validation results

| Test category | Passed |
|---|---:|
| Historical DS4 regression suite | 472 |
| Citability metadata and pillars | 15 |
| Version-group validation | 11 |
| Handler/S7/S8 integration | 8 |
| S7/S8 rule consistency | 7 |
| Simulated enriched DS2 contract | 13 |
| Mixed sources and reference integrity | 11 |
| Total | 537 |

Final execution: 537 passed in 14.82s.

Command:

    python -m pytest src/track_a_legal/tests -q --tb=short

Five permanent regression-test modules were added.

## 8. Contract compatibility

The official enriched DS2 contract is available through PR #104.
This PR consumes that contract without modifying the DS2 schema.

Temporary schema extensions previously used for validation
were removed during the official contract alignment.

All four metadata fields are preserved by both DS4 adapters.
Historical responses without optional metadata remain supported.

The Track A v1 request schema is explicitly extended with the
four optional properties documented in section 1.

This extension requires collective approval before integration.
No authorizing decision identifier has been established yet.

No production validation bypass is introduced.

## 9. Limitations and pending decisions

- Collective authorization of the Track A v1 extension is pending.
- Sector metadata does not confirm the applicable convention.
- Date provenance does not certify legal effectiveness.
- S8 rule consistency does not authenticate the input analysis
  or validate every other S7 section.
- Official DS2 contract alignment and targeted LIVE validation
  are documented in the qualification section below.
- Authenticated end-to-end LIVE qualification remains pending
  for this PR.
- Independent documentary and human legal validation remain pending.

Historical repository-wide qualification:
6787 passed, 1 skipped, 1 warning in 334.70s.
The warning concerned missing ccache in Paddle.
This historical run is not the latest review qualification.

## 10. Delivery status

Local DS4 implementation and regression tests: validated.

Official DS2 contract alignment: qualified.

Collective Track A v1 extension approval: pending.

Independent legal validation: pending.

Production readiness and legal certification: not established.

## Official DS2 contract qualification - 2026-11-29

Qualification baseline:
- PR #81 revision: 994168d.
- Main revision: 5fb669f.
- PR #104 official DS2 metadata contract available in main.
- Local isolated merge completed without conflicts.
- Official DS2 schema preserved unchanged.

Contract alignment:
- doc_kind: optional, non-nullable enum.
- citable: optional, non-nullable boolean.
- effective_from_origin: optional, nullable string.
- sector: required and nullable in DS2, optional and nullable in DS4.

Functional qualification:
- Temporary schema extensions removed from DS1 and DS4 tests.
- Invalid metadata rejection tests updated.
- Source count integrity assertion added.
- 84 targeted tests passed, zero failures, in 5.41 seconds.

Independent DS2 LIVE qualification:
- Two new executions against the versioned local corpus.
- Requests: REQ-DS4-POST-C-ART-23 and REQ-DS4-POST-C-ART-26.
- Reference date: 2026-03-01.
- Sector: construction_metallique.
- Both executions returned mode=live and status=ok.
- Four retrieved sources processed successfully.
- All four metadata fields preserved by both DS4 adapters.
- Original responses and citations preserved.
- No automatic legal conclusion or final reasoning citation.

Remaining limitations:
- Historical responses may omit optional metadata.
- Documentary citability does not establish legal applicability.
- D90 source-level legal verification remains pending.
- Authenticated multi-module LIVE execution remains pending.
- Human legal validation remains pending.
- Collective approval of Track A v1 metadata extensions remains pending.

This qualification supersedes the simulated enriched-schema
qualification as the current targeted validation evidence.
Historical results remain preserved.

### Inter-module regression qualification

Tested revision: 08e16d3f7b9d7854a726226b5c45e3dd778fea49.

Scope: DS1 orchestrator, DS2 legal retrieval and DS4 Track A.

- 1292 passed, 0 failed, 1 skipped, 2 warnings.
- Duration: 53.00 seconds.
- Official DS2 contract preserved unchanged.
- Working tree clean after execution.
- Skipped test: test_legal_corpus_committed.py:56.
- Reason: DS2_ARCHIVE_JSON not defined; external archive unavailable.
- External archive verification remains unexecuted.
- Two HeritageAbsent warnings originate from tests
  using deliberately absent inheritance paths.

The PR remains subject to collective approval.
Authenticated end-to-end LIVE execution and human legal
validation are not established by these results.

## Merge conflict resolution - 2026-12-02

- Previous PR head: 40bf0340a330ca0c8bd6d4aa7c94c942beb1b462.
- Main revision: 32b17def01577c7a9c655d2c09440e0f02506363.
- Resolved conflict: src/track_a_legal/v1_legal_report_s8.py.
- Main functionality fully preserved in the resolved file.
- PR81 exclusion diagnostics preserved.
- PR81 S7/S8 rule consistency checks preserved.

Targeted regression qualification:

- Tested tree: 9af003c8d96b2ac510deb3b7f90294b37e550377.
- Test suites: 19.
- Results: 517 passed, 0 failed.
- Duration: 325.11 seconds.
- Candidate integrity: valid.
- Git diff check: passed.

This documentation-only update follows the tested tree.
The executable source remains unchanged.

Collective approval of the Track A v1 extension is pending.
Human legal validation and production readiness are not established.
