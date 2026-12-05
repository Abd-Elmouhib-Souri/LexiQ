# DS1 consumption of the official DS2 sector resolver

Base: main `2c351869bd38bfa40c18a7b3c69a88ea0d5f9db0`, after DS2 PR #136.

DS1 always consults DS2 `resolve_sector()` after removing social-protection expressions. Explicit designations from both paths are combined; generic ambiguity rules apply only when no explicit sector is found. This supports attached Arabic conjunctions using the official D21 vocabulary. Social-insurance expressions are removed before resolution. Existing explicit source IDs, canonical codes, longest-designation matching and clarification rules remain supported. No DS5 mapping or shared contract changes.

This is a sector-extraction integration, not a qualification of the complete LIVE retrieval pipeline. The ONNX and dense caches must be prepared on the actual demonstration machine using the DS2 tools. The latency figures reported by DS2 have not been independently reproduced by this change. No model download, silent fallback or automatic legal applicability decision is introduced.

Validation: 161 targeted sector tests; full orchestrator suite 736 passed in 69.83 seconds. No new DS2 LIVE search or latency measurement. The Python interpreter used for these tests has no onnxruntime installation and the default ~/.cache/legal_retrieval directory is absent; environment-specific cache overrides were not checked.

Follow-up to DS2 review: both explicit-sector paths are consulted before generic ambiguities. Regression coverage includes attached Arabic bank/insurance mentions, explicit foundry/metal construction with generic metallurgy, and canonical source IDs. Validation: 163 targeted DS1 tests, 738 full orchestrator tests (83.81 s), and 339 DS2 vocabulary/alias tests (3.87 s), all passing.
