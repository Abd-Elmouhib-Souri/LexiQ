# DS4 V7 - Legal eligibility qualification

Date: 2026-11-30
Branch: ds4/v7-repealed-source-eligibility
Base: ff8ca1ac51a9855a5089aa8bb1137cfb9d28bba6

## 1. Qualification result

- 184 tests passed in 42.69 seconds.
- 14 targeted regression suites.
- No detected regression within the tested scope.
- Eight implementation and test files.
- No DS2 corpus or shared schema modification.

## 2. Repealed legal sources

Construction metallique articles 38, 39, 40, 41 and 55.

- Explicit exclusion from substantive legal support.
- Exclusion from handler legal_sources_used.
- Protection of both DS2-to-DS4 adapters.
- Protection propagated to the five pillars and S7/S8.
- Documentary identifiers and assessments preserved.
- Original inputs preserved.
- No automatic legal conclusion.

The corpus reports these articles as repealed and citable.
Their text explicitly refers to avenant 5.

The recorded effective date of avenant 5 is 1996-07-01.
This date is not independently established as the exact
repeal date of each article.

Historical applicability remains unconfirmed.

## 3. D90 targeted temporal qualification

Article 28:
- Effective date: 2002-07-01.
- Origin: avenant:7:decret_ou_loi.

Articles 50 and 51:
- Effective date: 2016-08-01.
- Origin: avenant:14:nombre_orphelin.

Nine temporal scenarios verified.

General article dates do not establish the applicability
of every individual provision or monetary amount.

## 4. Article 53 BIS

The descriptive DS4 reference preserves the explicit BIS
suffix contained in the DS2 article identifier.

- Original article_number preserved.
- Original text and temporal dates preserved.
- Ordinary references preserved.
- Actual DS2 LIVE integration tested.
- PR89 joint context preserved.
- LIVE cache idempotence preserved.

## 5. Corpus integrity

Git corpus SHA256:
4be275c555d280de4ddc6939e69c6fdf86d2e1ec979d97b477d1a0e06c4384bf

Previously inspected working corpus SHA256:
ca380308fff1c97b44b89917caf94fae5920bef68e8918594167192de94f9ae9

The previously verified difference is attributable to
line-ending normalization.

## 6. Limitations and collective dependencies

- Targeted regression, not full repository qualification.
- Repealed corpus articles tested through local projections.
- Second adapter repeal test uses simulated DS2 input.
- PDF-mode exclusion tested with an empty directory.
- No independent authentication of original legal PDFs.
- D90 qualification limited to three selected articles.
- S7/S8 preserve identifiers and assessments, not all
  original DS2 citation and provenance metadata.
- No automatic historical applicability.
- No independent legal or lawyer validation.
- Compatibility with PR81 remains to be qualified.
- Base includes local PR89/V9/D43 integration.
- Publication requires coordination with the team.

## 7. Final qualification status

Technical targeted qualification: PASSED.
Legal validation: NOT ESTABLISHED.
Collective integration: PENDING.
