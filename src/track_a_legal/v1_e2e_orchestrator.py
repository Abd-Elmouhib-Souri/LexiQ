"""Strict local orchestration of the DS4 legal preparation pipeline."""

from copy import deepcopy
from typing import Any

from src.track_a_legal.v1_ds5_legal_context import (
    build_ds5_legal_context,
)

from src.track_a_legal.v1_e2e_salary_business_validation import (
    assess_salary_business_consistency,
)

from src.track_a_legal.v1_e2e_salary_correlation_provider import (
    SalaryCorrelationProvider,
    resolve_salary_correlation,
)

from src.track_a_legal.v1_e2e_preflight import (
    validate_e2e_preflight,
)

from src.track_a_legal.v1_e2e_ds2_retrieval import (
    DS2RetrievalProvider,
    prepare_e2e_ds2_sources,
)

from src.track_a_legal.v1_case_analysis import (
    analyze_case_v1,
)
from src.track_a_legal.v1_e2e_manifest_provider import (
    CoverageManifestProvider,
    resolve_e2e_coverage,
)
from src.track_a_legal.v1_ds3_review_trust import (
    ReviewTrustVerifier,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)
from src.track_a_legal.v1_legal_deliverables_s7 import (
    generate_legal_deliverables_s7,
)
from src.track_a_legal.v1_legal_report_s8 import (
    generate_legal_report_s8,
)



from src.track_a_legal.v1_e2e_ds2_authorization import (
    authorize_ds2_retrieval,
    DS2AuthorizationProvider,
)



from src.track_a_legal.v1_e2e_salary_business_validation import (
    assess_salary_business_consistency
    as _reconstruct_salary_business_reference,
)


from src.track_a_legal.v1_conditional_payroll_policy import (
    ConditionalPayrollPolicyProvider,
    ConditionalPayrollPolicyError,
    resolve_conditional_execution_policy,
)
from src.track_a_legal.v1_e2e_conditional_payroll_provider import (
    ConditionalPayrollProvider,
    resolve_conditional_payroll,
)
from src.track_a_legal.v1_conditional_payroll_gate import (
    authorize_conditional_deliverables,
)


class StrictDS4E2EOrchestrator:
    """Orchestrate DS4 with application-configured trust dependencies.

    Instantiate this class only from trusted application code.

    The manifest provider and review verifier must not originate
    from an external request payload or LLM instructions.
    """

    def __init__(
        self,
        *,
        manifest_provider: CoverageManifestProvider,
        review_verifier: ReviewTrustVerifier | None = None,
        correlation_provider: SalaryCorrelationProvider | None = None,
        ds2_authorization_provider: DS2AuthorizationProvider | None = None,
        retrieval_provider: DS2RetrievalProvider | None = None,
        conditional_policy_provider: ConditionalPayrollPolicyProvider | None = None,
        conditional_provider: ConditionalPayrollProvider | None = None,
    ) -> None:

        if not callable(manifest_provider):
            raise ValueError(
                "Trusted coverage manifest provider required."
            )

        if (
            review_verifier is not None
            and not callable(review_verifier)
        ):
            raise ValueError(
                "Invalid trusted review verifier."
            )

        if (
            retrieval_provider is not None
            and not callable(retrieval_provider)
        ):
            raise ValueError(
                "Invalid configured DS2 retrieval provider."
            )

        self._retrieval_provider = retrieval_provider

        for provider in (
            conditional_policy_provider,
            conditional_provider,
        ):
            if provider is not None and not callable(provider):
                raise ValueError(
                    "Invalid conditional payroll provider configuration."
                )

        if (
            conditional_provider is not None
            and conditional_policy_provider is None
        ):
            raise ValueError(
                "Conditional execution requires independent routing policy."
            )

        self._conditional_policy_provider = conditional_policy_provider
        self._conditional_provider = conditional_provider

        if (
            correlation_provider is not None
            and not callable(correlation_provider)
        ):
            raise ValueError(
                "Invalid salary correlation provider configuration."
            )

        self._correlation_provider = correlation_provider

        self._manifest_provider = manifest_provider
        self._review_verifier = review_verifier


        if (
            ds2_authorization_provider is not None
            and not callable(ds2_authorization_provider)
        ):
            raise ValueError(
                "Invalid DS2 authorization provider configuration."
            )

        self._ds2_authorization_provider = (
            ds2_authorization_provider
        )


    def run(
        self,
        *,
        request: dict[str, Any],
        ds3_documents: list[dict[str, Any]],
        ds5_exchanges: list[dict[str, Any]],
        conditional_payroll_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run the local strict pipeline on prepared source inputs."""

        # Reject malformed top-level inputs.
        if not isinstance(request, dict):
            raise ValueError("Invalid DS4 request.")

        if not isinstance(ds3_documents, list):
            raise ValueError("Invalid E2E DS3 collection.")

        if not isinstance(ds5_exchanges, list):
            raise ValueError("Invalid E2E DS5 collection.")

        # Maintain one consistent private snapshot for the whole run.
        request = deepcopy(request)
        documents = deepcopy(ds3_documents)
        exchanges = deepcopy(ds5_exchanges)
        conditional_context = deepcopy(conditional_payroll_context)

        source_snapshot = {
            "request": request,
            "ds3_documents": documents,
            "ds5_exchanges": exchanges,
        }

        source_fingerprint = canonical_fingerprint(
            source_snapshot
        )

        # STEP 1: mandatory independent source coverage.
        coverage_resolution = resolve_e2e_coverage(
            request=request,
            ds3_documents=documents,
            ds5_exchanges=exchanges,
            manifest_provider=self._manifest_provider,
        )

        coverage = coverage_resolution["coverage"]

        case_id = coverage["case_id"]
        request_id = coverage["request_id"]

        preflight = validate_e2e_preflight(
            request=request,
            ds3_documents=documents,
            ds5_exchanges=exchanges,
            review_verifier=self._review_verifier,
        )


        if preflight.get("preflight_validated") is not True:
            raise ValueError(
                "Mandatory E2E business preflight failed."
            )

        salary_correlation = self._resolve_salary_correlation(
            request=request,
            documents=documents,
            exchanges=exchanges,
            preflight=preflight,
        )


        salary_business = self._assess_salary_business(
            request=request,
            documents=documents,
            exchanges=exchanges,
            salary_correlation=salary_correlation,
            preflight=preflight,
        )

        conditional_authorization = self._authorize_conditional_execution(
            request=request,
            documents=documents,
            exchanges=exchanges,
            conditional_context=conditional_context,
            salary_correlation=salary_correlation,
        )



        return self._run_prepared(
            request=request,
            documents=documents,
            exchanges=exchanges,
            coverage=coverage,
            source_fingerprint=source_fingerprint,
            preflight=preflight,
            salary_correlation=salary_correlation,
            salary_business=salary_business,
            conditional_authorization=conditional_authorization,
        )

    def _authorize_conditional_execution(
        self,
        *,
        request,
        documents,
        exchanges,
        conditional_context,
        salary_correlation,
    ):
        """Resolve conditional routing using configured backend providers."""

        # Preserve legacy operation only outside configured conditional mode.
        if self._conditional_policy_provider is None:
            if conditional_context is not None:
                raise ConditionalPayrollPolicyError(
                    "Independent conditional policy provider required."
                )
            return None

        policy = resolve_conditional_execution_policy(
            request=request,
            conditional_context=conditional_context,
            policy_provider=self._conditional_policy_provider,
        )

        if policy["conditional_context_required"] is False:
            return None

        resolution = resolve_conditional_payroll(
            request=request,
            ds3_documents=documents,
            ds5_exchanges=exchanges,
            conditional_context=conditional_context,
            salary_resolution=salary_correlation,
            conditional_provider=self._conditional_provider,
        )

        return authorize_conditional_deliverables(
            resolution=resolution,
            case_id=request["case_id"],
            request_id=request["request_id"],
        )

    def _run_prepared(
        self,
        *,
        request: dict[str, Any],
        documents: list[dict[str, Any]],
        exchanges: list[dict[str, Any]],
        coverage: dict[str, Any],
        source_fingerprint: str,
        preflight: dict[str, Any],
        salary_correlation: dict[str, Any],
        salary_business: dict[str, Any],
        conditional_authorization: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Internal execution on already authorized source snapshots.
        case_id = coverage["case_id"]
        request_id = coverage["request_id"]

        source_snapshot = {
            "request": request,
            "ds3_documents": documents,
            "ds5_exchanges": exchanges,
        }

        # Require successful business preflight.
        if preflight.get("preflight_validated") is not True:
            raise ValueError(
                "Mandatory E2E business preflight failed."
            )

        if preflight.get("case_id") != case_id:
            raise ValueError("Preflight case_id mismatch.")

        if preflight.get("request_id") != request_id:
            raise ValueError("Preflight request_id mismatch.")

        if (
            preflight.get("ds3_document_count")
            != coverage["ds3_document_count"]
        ):
            raise ValueError(
                "Preflight documentary coverage mismatch."
            )

        if (
            preflight.get("ds5_exchange_count")
            != coverage["ds5_exchange_count"]
        ):
            raise ValueError(
                "Preflight salary coverage mismatch."
            )

        if canonical_fingerprint(source_snapshot) != source_fingerprint:
            raise ValueError(
                "E2E source mutation before analysis."
            )

        if salary_correlation.get("case_id") != case_id:
            raise ValueError("Salary correlation case mismatch.")

        if salary_correlation.get("request_id") != request_id:
            raise ValueError("Salary correlation request mismatch.")

        if (
            salary_correlation.get("salary_exchange_count")
            != coverage["ds5_exchange_count"]
        ):
            raise ValueError(
                "Salary correlation coverage mismatch."
            )

        if exchanges and (
            salary_correlation.get("backend_trust_checks_passed")
            is not True
            or salary_correlation.get("independent_reference_matched")
            is not True
            or salary_correlation.get("correlation_consistency_validated")
            is not True
        ):
            raise ValueError(
                "Mandatory trusted salary correlation failed."
            )

        if salary_business.get(
            "business_assessment_performed"
        ) is not True:
            raise ValueError(
                "Mandatory salary business assessment failed."
            )

        if salary_business.get("case_id") != case_id:
            raise ValueError(
                "Salary business assessment case mismatch."
            )

        if salary_business.get("request_id") != request_id:
            raise ValueError(
                "Salary business assessment request mismatch."
            )

        if (
            salary_business.get("salary_exchange_count")
            != coverage["ds5_exchange_count"]
        ):
            raise ValueError(
                "Salary business assessment coverage mismatch."
            )

        authorized_context = None

        if conditional_authorization is not None:
            if (
                conditional_authorization.get(
                    "preliminary_generation_allowed"
                ) is not True
                or conditional_authorization.get("case_id") != case_id
                or conditional_authorization.get("request_id") != request_id
            ):
                raise ValueError("Invalid internal conditional authorization.")

            authorized_context = deepcopy(
                conditional_authorization["conditional_payroll_context"]
            )

            if canonical_fingerprint(authorized_context) != (
                conditional_authorization["conditional_context_sha256"]
            ):
                raise ValueError("Authorized conditional context mismatch.")

        # STEP 2: execute the real DS4 analysis engine.
        # DS2 sources must already be prepared at this stage.
        analysis = analyze_case_v1(
            deepcopy(request)
        )


        # Compare actual DS4 assessments with validated preflight.
        actual_assessments = analysis.get(
            "document_fact_assessments",
            [],
        )

        if canonical_fingerprint(
            actual_assessments
        ) != preflight["documentary_assessments_sha256"]:

            raise ValueError(
                "E2E documentary assessments differ from preflight."
            )


        if analysis.get("case_id") != case_id:
            raise ValueError(
                "E2E DS4 analysis case_id mismatch."
            )

        # STEP 3: explicitly supply both documentary and salary
        # collections, including intentionally empty collections.
        deliverable_s7 = generate_legal_deliverables_s7(
            analysis,
            expected_ds3_context_sha256=preflight["documentary_context_sha256"],
            ds3_request=request,
            ds3_mixed_documents=documents,
            ds3_review_verifier=self._review_verifier,
            ds5_exchanges=exchanges,
            conditional_payroll_context=deepcopy(authorized_context),
        )


        # Require the original prevalidated salary reference.
        salary_context_s7 = deliverable_s7.get(
            "ds5_salary_context"
        )

        if not isinstance(
            salary_context_s7, dict
        ):

            raise ValueError(
                "Missing mandatory S7 salary context."
            )

        if canonical_fingerprint(
            salary_context_s7
        ) != preflight["salary_context_sha256"]:

            raise ValueError(
                "Prevalidated salary report context integrity mismatch: S7."
            )



        if canonical_fingerprint(
            deliverable_s7.get("ds3_document_context")
        ) != preflight["documentary_projection_sha256"]:

            raise ValueError(
                "Prevalidated documentary projection integrity mismatch."
            )


        # STEP 4: independently reconstruct S8 documentary data.
        report_s8 = generate_legal_report_s8(
            request,
            analysis,
            deliverable_s7,
            expected_ds3_context_sha256=preflight["documentary_context_sha256"],
            ds3_mixed_documents=documents,
            ds3_review_verifier=self._review_verifier,
            conditional_payroll_context=deepcopy(authorized_context),
            conditional_ds5_exchanges=(
                deepcopy(exchanges)
                if authorized_context is not None else None
            ),
        )


        # Require the original prevalidated salary reference.
        salary_context_s8 = report_s8.get(
            "ds5_salary_context"
        )

        if not isinstance(
            salary_context_s8, dict
        ):

            raise ValueError(
                "Missing mandatory S8 salary context."
            )

        if canonical_fingerprint(
            salary_context_s8
        ) != preflight["salary_context_sha256"]:

            raise ValueError(
                "Prevalidated salary report context integrity mismatch: S8."
            )



        if canonical_fingerprint(
            report_s8.get("ds3_document_context")
        ) != preflight["documentary_projection_sha256"]:

            raise ValueError(
                "Prevalidated documentary projection integrity mismatch."
            )


        # Require identical authorized conditional context in S7 and S8.
        for report in (deliverable_s7, report_s8):
            if authorized_context is None:
                if "conditional_payroll_context" in report:
                    raise ValueError("Unexpected conditional report context.")
            elif report.get("conditional_payroll_context") != authorized_context:
                raise ValueError("Conditional report context integrity mismatch.")

        # STEP 5: reject missing contexts or inconsistent coverage.
        for report in (deliverable_s7, report_s8):

            if report.get("case_id") != case_id:
                raise ValueError(
                    "E2E report case_id mismatch."
                )

            if report.get("lawyer_validated") is not False:
                raise ValueError(
                    "Unexpected E2E legal validation."
                )

            if report.get("legal_conclusion") is not None:
                raise ValueError(
                    "Unauthorized E2E legal conclusion."
                )

            documentary = report.get(
                "ds3_document_context"
            )

            salary = report.get(
                "ds5_salary_context"
            )

            if not isinstance(documentary, dict):
                raise ValueError(
                    "Missing mandatory E2E DS3 context."
                )

            if not isinstance(salary, dict):
                raise ValueError(
                    "Missing mandatory E2E DS5 context."
                )

            if documentary.get("case_id") != case_id:
                raise ValueError(
                    "E2E documentary context case mismatch."
                )

            if documentary.get("request_id") != request_id:
                raise ValueError(
                    "E2E documentary context request mismatch."
                )

            projected_ids = sorted(
                document["document_id"]
                for document in documentary["documents"]
            )

            if projected_ids != coverage["ds3_document_ids"]:
                raise ValueError(
                    "E2E projected document coverage mismatch."
                )

            if documentary.get("document_count") != (
                coverage["ds3_document_count"]
            ):
                raise ValueError(
                    "E2E projected document count mismatch."
                )

            if salary.get("case_id") != case_id:
                raise ValueError(
                    "E2E salary context case mismatch."
                )

            salary_ids = sorted(
                assessment["original_request"]["request_id"]
                for assessment in salary["salary_assessments"]
            )

            if salary_ids != coverage["ds5_request_ids"]:
                raise ValueError(
                    "E2E projected salary coverage mismatch."
                )

        # STEP 6: compare both independently produced contexts.
        for field in (
            "ds3_document_context",
            "ds5_salary_context",
        ):

            if canonical_fingerprint(
                deliverable_s7[field]
            ) != canonical_fingerprint(report_s8[field]):

                raise ValueError(
                    f"E2E S7/S8 context mismatch: {field}."
                )

        # Ensure the private source snapshot was not modified.
        if canonical_fingerprint(
            source_snapshot
        ) != source_fingerprint:

            raise ValueError(
                "E2E source snapshot mutation detected."
            )

        # Internal result, not the official shared Track A response.
        return {
            "pipeline_version": "ds4_strict_e2e.v1",
            "execution_scope": "prepared_inputs",
            "case_id": case_id,
            "request_id": request_id,
            "pipeline_status": "preparatory",
            "salary_business_context": {
                "assessment_version": salary_business[
                    "assessment_version"
                ],
                "business_assessment_performed": True,
                "salary_exchange_count": salary_business[
                    "salary_exchange_count"
                ],
                "temporal_status_counts": {
                    status: sum(
                        item["temporal_status"] == status
                        for item in salary_business["assessments"]
                    )
                    for status in (
                        "within_all_document_periods",
                        "outside_at_least_one_document_period",
                        "not_verifiable",
                        "not_applicable",
                    )
                },
                "association_authenticated": False,
                "employee_role_verified": False,
                "professional_consistency_verified": False,
                "temporal_business_consistency_verified": False,
                "official_authenticity_confirmed": False,
                "lawyer_validated": False,
                "salary_debt": None,
                "legal_conclusion": None,
            },
            "salary_correlation_context": {
                "resolution_version": salary_correlation[
                    "resolution_version"
                ],
                "correlation_status": (
                    "reference_matched"
                    if exchanges
                    else "not_provided"
                ),
                "backend_trust_checks_passed": salary_correlation[
                    "backend_trust_checks_passed"
                ],
                "independent_reference_matched": salary_correlation[
                    "independent_reference_matched"
                ],
                "salary_exchange_count": salary_correlation[
                    "salary_exchange_count"
                ],
                "document_linked_count": salary_correlation[
                    "document_linked_count"
                ],
                "independent_simulation_count": salary_correlation[
                    "independent_simulation_count"
                ],
                "association_authenticated": False,
                "temporal_business_consistency_verified": False,
                "official_authenticity_confirmed": False,
                "lawyer_validated": False,
                "salary_debt": None,
                "legal_conclusion": None,
            },
            "business_preflight_context": {
                "preflight_version": preflight["preflight_version"],
                "preflight_validated": True,
                "ds3_document_count": preflight["ds3_document_count"],
                "ds5_exchange_count": preflight["ds5_exchange_count"],
                "documentary_fact_count": preflight[
                    "documentary_fact_count"
                ],
                "confirmed_fact_count": preflight[
                    "confirmed_fact_count"
                ],
                "unconfirmed_fact_count": preflight[
                    "unconfirmed_fact_count"
                ],
                "official_authenticity_confirmed": False,
                "lawyer_validated": False,
                "legal_conclusion": None,
            },
            "coverage_validated": True,
            "coverage_summary": {
                "ds3_document_count": coverage[
                    "ds3_document_count"
                ],
                "ds5_exchange_count": coverage[
                    "ds5_exchange_count"
                ],
            },
            "analysis": deepcopy(analysis),
            "deliverable_s7": deepcopy(deliverable_s7),
            "report_s8": deepcopy(report_s8),
            "ds2_live_execution_performed": False,
            "official_authenticity_confirmed": False,
            "lawyer_validated": False,
            "legal_conclusion": None,
        }


    def run_live(
        self,
        *,
        request: dict[str, Any],
        ds2_request: dict[str, Any],
        ds3_documents: list[dict[str, Any]],
        ds5_exchanges: list[dict[str, Any]],
        conditional_payroll_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute strict DS2 retrieval before DS4 preparation."""

        if not callable(self._retrieval_provider):
            raise ValueError(
                "Configured DS2 retrieval provider required."
            )

        if not isinstance(request, dict):
            raise ValueError("Invalid DS4 request.")

        if not isinstance(ds2_request, dict):
            raise ValueError("Invalid DS2 request.")

        if not isinstance(ds3_documents, list):
            raise ValueError("Invalid E2E DS3 collection.")

        if not isinstance(ds5_exchanges, list):
            raise ValueError("Invalid E2E DS5 collection.")

        # Preserve a consistent snapshot before external calls.
        request = deepcopy(request)
        retrieval_request = deepcopy(ds2_request)
        documents = deepcopy(ds3_documents)
        exchanges = deepcopy(ds5_exchanges)
        conditional_context = deepcopy(conditional_payroll_context)

        # Authenticate and authorize coverage before DS2 retrieval.
        coverage_resolution = resolve_e2e_coverage(
            request=request,
            ds3_documents=documents,
            ds5_exchanges=exchanges,
            manifest_provider=self._manifest_provider,
        )

        coverage = coverage_resolution["coverage"]

        preflight = validate_e2e_preflight(
            request=request,
            ds3_documents=documents,
            ds5_exchanges=exchanges,
            review_verifier=self._review_verifier,
        )


        if preflight.get("preflight_validated") is not True:
            raise ValueError(
                "Mandatory E2E business preflight failed."
            )

        salary_correlation = self._resolve_salary_correlation(
            request=request,
            documents=documents,
            exchanges=exchanges,
            preflight=preflight,
        )


        salary_business = self._assess_salary_business(
            request=request,
            documents=documents,
            exchanges=exchanges,
            salary_correlation=salary_correlation,
            preflight=preflight,
        )

        conditional_authorization = self._authorize_conditional_execution(
            request=request,
            documents=documents,
            exchanges=exchanges,
            conditional_context=conditional_context,
            salary_correlation=salary_correlation,
        )



        if preflight.get("preflight_validated") is not True:
            raise ValueError(
                "Mandatory E2E business preflight failed."
            )

        if preflight["source_fingerprint"] != canonical_fingerprint({
            "request": request,
            "ds3_documents": documents,
            "ds5_exchanges": exchanges,
        }):
            raise ValueError(
                "Preflight source fingerprint mismatch."
            )

        # Execute the configured DS2 retrieval boundary.

        ds2_authorization = authorize_ds2_retrieval(
            ds4_request=request,
            ds2_request=retrieval_request,
            authorization_provider=self._ds2_authorization_provider,
        )

        # Require exact independent authorization indicators.
        for field in (
            "backend_trust_checks_passed",
            "retrieval_scope_authorized",
            "independent_reference_matched",
            "request_contracts_validated",
            "reference_dates_consistent",
        ):

            if ds2_authorization.get(field) is not True:
                raise ValueError(
                    "Mandatory DS2 authorization failed."
                )

        if ds2_authorization.get("case_id") != (
            request["case_id"]
        ):
            raise ValueError(
                "DS2 authorization case mismatch."
            )

        if ds2_authorization.get("request_id") != (
            request["request_id"]
        ):
            raise ValueError(
                "DS2 authorization request mismatch."
            )

        if ds2_authorization.get("ds2_request_id") != (
            retrieval_request["request_id"]
        ):
            raise ValueError(
                "DS2 authorization retrieval mismatch."
            )

        if ds2_authorization.get("resolution_version") != (
            "ds4_ds2_authorization_resolution.v1"
        ):
            raise ValueError(
                "Invalid DS2 authorization resolution version."
            )

        for field in (
            "retrieval_execution_performed",
            "legal_applicability_verified",
            "official_authenticity_confirmed",
            "lawyer_validated",
        ):

            if ds2_authorization.get(field) is not False:
                raise ValueError(
                    "Unverified DS2 authorization claim."
                )

        if (
            "legal_conclusion" not in ds2_authorization
            or ds2_authorization["legal_conclusion"] is not None
        ):
            raise ValueError(
                "Automatic legal conclusion rejected."
            )

        # Compare the exact objects that will be sent to DS2.
        if canonical_fingerprint(
            request
        ) != ds2_authorization["ds4_request_sha256"]:

            raise ValueError(
                "Authorized DS4 request integrity mismatch."
            )

        if canonical_fingerprint(
            retrieval_request
        ) != ds2_authorization["ds2_request_sha256"]:

            raise ValueError(
                "Authorized DS2 request integrity mismatch."
            )

        preparation = prepare_e2e_ds2_sources(
            ds4_request=request,
            ds2_request=retrieval_request,
            retrieval_provider=self._retrieval_provider,
        )

        prepared_request = deepcopy(
            preparation["prepared_request"]
        )

        if prepared_request.get("case_id") != coverage["case_id"]:
            raise ValueError(
                "Enriched DS4 case_id mismatch."
            )

        if prepared_request.get("request_id") != coverage["request_id"]:
            raise ValueError(
                "Enriched DS4 request_id mismatch."
            )

        # Only legal_sources may change during DS2 enrichment.
        original_without_sources = deepcopy(request)
        prepared_without_sources = deepcopy(prepared_request)

        original_without_sources.pop("legal_sources", None)
        prepared_without_sources.pop("legal_sources", None)

        if canonical_fingerprint(
            original_without_sources
        ) != canonical_fingerprint(prepared_without_sources):

            raise ValueError(
                "Unauthorized DS4 request enrichment."
            )

        # Use the same authorized coverage reference and snapshots.
        source_fingerprint = canonical_fingerprint({
            "request": prepared_request,
            "ds3_documents": documents,
            "ds5_exchanges": exchanges,
        })

        result = self._run_prepared(
            request=prepared_request,
            documents=documents,
            exchanges=exchanges,
            coverage=coverage,
            source_fingerprint=source_fingerprint,
            preflight=preflight,
            salary_correlation=salary_correlation,
            salary_business=salary_business,
            conditional_authorization=conditional_authorization,
        )

        # P0.4: preserve original legal citations in S7 and S8.
        from src.track_a_legal.v1_legal_source_projection import (
            project_live_legal_sources,
        )

        result = project_live_legal_sources(
            result=result,
            original_response=preparation["original_ds2_response"],
            prepared_request=prepared_request,
        )

        # Export minimized retrieval metadata only.
        result["execution_scope"] = "configured_ds2_retrieval"

        result["ds2_retrieval_provider_invoked"] = True

        result["ds2_retrieval_context"] = {
            "ds2_request_id": preparation["ds2_request_id"],
            "retrieval_mode_requested": preparation[
                "retrieval_mode_requested"
            ],
            "retrieval_mode_reported": preparation[
                "retrieval_mode_reported"
            ],
            "retrieval_status": preparation["retrieval_status"],
            "source_count": preparation["source_count"],
            "semantic_validation": deepcopy(
                preparation["semantic_validation"]
            ),
            "automatic_fallback_used": False,
            "real_live_execution_verified": False,
            "official_authenticity_confirmed": False,
            "lawyer_validated": False,
            "legal_conclusion": None,
        }

        # Provider invocation does not establish real LIVE execution.
        result["ds2_live_execution_performed"] = False


        result["ds2_authorization_context"] = {
            "resolution_version": ds2_authorization[
                "resolution_version"
            ],
            "ds2_request_id": ds2_authorization[
                "ds2_request_id"
            ],
            "authorization_origin": (
                "configured_backend_provider"
            ),
            "backend_trust_checks_passed": True,
            "retrieval_scope_authorized": True,
            "independent_reference_matched": True,
            "request_contracts_validated": True,
            "reference_dates_consistent": True,
            "explicit_reference_date_available": (
                ds2_authorization[
                    "explicit_reference_date_available"
                ]
            ),
            "legal_applicability_verified": False,
            "official_authenticity_confirmed": False,
            "lawyer_validated": False,
            "legal_conclusion": None,
        }

        return result


    def _resolve_salary_correlation(
        self,
        *,
        request,
        documents,
        exchanges,
        preflight,
    ):
        """Resolve mandatory salary associations before execution."""

        if preflight.get("preflight_validated") is not True:
            raise ValueError(
                "Mandatory business preflight required."
            )

        if preflight.get("salary_context_sha256") != (
            canonical_fingerprint(
                build_ds5_legal_context(
                    request["case_id"],
                    exchanges,
                )
            )
        ):
            raise ValueError(
                "Salary context differs from preflight."
            )

        source_snapshot = {
            "request": request,
            "ds3_documents": documents,
            "ds5_exchanges": exchanges,
        }

        if canonical_fingerprint(source_snapshot) != (
            preflight["source_fingerprint"]
        ):
            raise ValueError(
                "Salary correlation source snapshot mismatch."
            )

        # Explicitly empty salary collections require no backend call.
        if not exchanges:

            return {
                "resolution_version": (
                    "ds4_salary_correlation_resolution.v1"
                ),
                "case_id": request["case_id"],
                "request_id": request["request_id"],
                "backend_trust_checks_passed": False,
                "independent_reference_matched": False,
                "salary_exchange_count": 0,
                "document_linked_count": 0,
                "independent_simulation_count": 0,
                "association_authenticated": False,
                "legal_conclusion": None,
            }

        # Never fall back to a caller-declared association.
        result = resolve_salary_correlation(
            request=request,
            ds3_documents=documents,
            ds5_exchanges=exchanges,
            correlation_provider=self._correlation_provider,
        )

        if result.get("backend_trust_checks_passed") is not True:
            raise ValueError(
                "Trusted salary correlation required."
            )

        if result.get("independent_reference_matched") is not True:
            raise ValueError(
                "Independent salary correlation reference required."
            )

        if result.get("correlation_consistency_validated") is not True:
            raise ValueError(
                "Salary correlation consistency required."
            )

        if result.get("case_id") != request["case_id"]:
            raise ValueError("Salary correlation case mismatch.")

        if result.get("request_id") != request["request_id"]:
            raise ValueError("Salary correlation request mismatch.")

        if result.get("salary_exchange_count") != len(exchanges):
            raise ValueError(
                "Salary correlation exchange coverage mismatch."
            )

        if (
            result["document_linked_count"]
            + result["independent_simulation_count"]
            != len(exchanges)
        ):
            raise ValueError(
                "Salary correlation count mismatch."
            )

        if canonical_fingerprint(source_snapshot) != (
            preflight["source_fingerprint"]
        ):
            raise ValueError(
                "Source mutation during salary correlation."
            )

        return deepcopy(result)


    def _assess_salary_business(
        self,
        *,
        request,
        documents,
        exchanges,
        salary_correlation,
        preflight,
    ):
        """Assess only previously authorized salary associations."""

        snapshot = {
            "request": request,
            "ds3_documents": documents,
            "ds5_exchanges": exchanges,
        }

        fingerprint = canonical_fingerprint(snapshot)

        if fingerprint != preflight["source_fingerprint"]:
            raise ValueError(
                "Salary business source snapshot mismatch."
            )

        associations = []

        if exchanges:

            if (
                salary_correlation.get(
                    "backend_trust_checks_passed"
                ) is not True
                or salary_correlation.get(
                    "independent_reference_matched"
                ) is not True
                or salary_correlation.get(
                    "correlation_consistency_validated"
                ) is not True
            ):
                raise ValueError(
                    "Trusted correlation required before "
                    "salary business assessment."
                )

            correlation = salary_correlation["correlation"]

            if canonical_fingerprint(correlation) != (
                salary_correlation["correlation_sha256"]
            ):
                raise ValueError(
                    "Trusted salary correlation integrity mismatch."
                )

            # Reconstruct the manifest exclusively from the
            # previously verified correlation result.
            associations = [
                {
                    "ds5_request_id": item["ds5_request_id"],
                    "association_mode": item["association_mode"],
                    "subject_id": item["subject_id"],
                    "document_ids": deepcopy(
                        item["document_ids"]
                    ),
                }
                for item in correlation["associations"]
            ]

        manifest = {
            "correlation_version": "ds4_salary_correlation.v1",
            "case_id": request["case_id"],
            "request_id": request["request_id"],
            "associations": associations,
        }

        result = assess_salary_business_consistency(
            request=request,
            ds3_documents=documents,
            ds5_exchanges=exchanges,
            correlation_manifest=manifest,
        )

        if result.get("business_assessment_performed") is not True:
            raise ValueError(
                "Salary business assessment failed."
            )

        if result.get("structural_correlation_validated") is not True:
            raise ValueError(
                "Salary business correlation validation failed."
            )

        if result.get("case_id") != request["case_id"]:
            raise ValueError(
                "Salary business case mismatch."
            )

        if result.get("request_id") != request["request_id"]:
            raise ValueError(
                "Salary business request mismatch."
            )

        if result.get("salary_exchange_count") != len(exchanges):
            raise ValueError(
                "Salary business coverage mismatch."
            )

        expected = {
            item["ds5_request_id"]: item
            for item in associations
        }

        assessments = result["assessments"]

        actual_ids = [
            item["ds5_request_id"]
            for item in assessments
        ]

        if (
            len(actual_ids) != len(set(actual_ids))
            or set(actual_ids) != set(expected)
        ):
            raise ValueError(
                "Salary business association coverage mismatch."
            )

        # Preserve all association identities and modes.
        allowed_statuses = {
            "within_all_document_periods",
            "outside_at_least_one_document_period",
            "not_verifiable",
            "not_applicable",
        }

        for item in assessments:

            reference = expected[item["ds5_request_id"]]

            for field in (
                "association_mode",
                "subject_id",
            ):

                if item[field] != reference[field]:
                    raise ValueError(
                        "Salary business association mismatch."
                    )

            document_ids = [
                document["document_id"]
                for document in item[
                    "document_period_assessments"
                ]
            ]

            if sorted(document_ids) != sorted(
                reference["document_ids"]
            ):
                raise ValueError(
                    "Salary business documentary coverage mismatch."
                )

            if item["temporal_status"] not in allowed_statuses:
                raise ValueError(
                    "Invalid salary business temporal status."
                )

            if (
                reference["association_mode"]
                == "independent_simulation"
            ) != (
                item["temporal_status"] == "not_applicable"
            ):
                raise ValueError(
                    "Salary business temporal mode mismatch."
                )

            for field in (
                "employee_role_verified",
                "professional_consistency_verified",
                "legal_applicability_verified",
                "salary_amount_comparison_performed",
            ):

                if item.get(field) is not False:
                    raise ValueError(
                        "Unverified salary business claim."
                    )

            for field in ("salary_debt", "legal_conclusion"):

                if field not in item or item[field] is not None:
                    raise ValueError(
                        "Automatic salary conclusion rejected."
                    )

        # Preserve root-level legal limitations.
        for field in (
            "association_authenticated",
            "employee_role_verified",
            "professional_consistency_verified",
            "temporal_business_consistency_verified",
            "official_authenticity_confirmed",
            "lawyer_validated",
        ):

            if result.get(field) is not False:
                raise ValueError(
                    "Unverified salary business claim."
                )

        for field in ("salary_debt", "legal_conclusion"):

            if field not in result or result[field] is not None:
                raise ValueError(
                    "Automatic salary conclusion rejected."
                )

        if canonical_fingerprint(snapshot) != fingerprint:
            raise ValueError(
                "Source mutation during salary business assessment."
            )


        # Reconstruct the expected business assessment exclusively
        # from the authorized original sources.
        expected_business = _reconstruct_salary_business_reference(
            request=deepcopy(request),
            ds3_documents=deepcopy(documents),
            ds5_exchanges=deepcopy(exchanges),
            correlation_manifest=deepcopy(manifest),
        )

        # Require strict equality, including nested values,
        # professional origins, dates and temporal observations.
        if canonical_fingerprint(result) != (
            canonical_fingerprint(expected_business)
        ):

            raise ValueError(
                "Salary business semantic integrity mismatch."
            )

        # Preserve the original source snapshot.
        if canonical_fingerprint(snapshot) != fingerprint:

            raise ValueError(
                "Source mutation during semantic verification."
            )

        return deepcopy(result)
