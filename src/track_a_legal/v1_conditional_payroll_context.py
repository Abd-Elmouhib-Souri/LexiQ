"""Validate conditional payroll handoffs without establishing legal facts."""

from copy import deepcopy
from datetime import date
import math

from src.track_a_legal.v1_ds5_legal_context import build_ds5_legal_context


_CONTEXT_KEYS = {
    "case_id",
    "document_id",
    "subject_id",
    "evidence_id",
    "source_request_id",
    "case_reference_date",
    "source_reference",
    "declared_issues",
    "source_bundle_version",
    "association_status",
    "evaluation_status",
    "backend_document_association_verified",
    "legal_conclusion",
    "salary_claim",
    "use_as_established_legal_fact",
    "unit_conversion_performed",
    "scenarios",
    "documentary_provenance",
}

_JOINT_CONTEXT_KEYS = _CONTEXT_KEYS | {
    "requires_joint_consumption",
}

_SCENARIO_KEYS = {
    "scenario_id", "request_id",
    "parameter_states", "report_reservations",
}

_JOINT_SCENARIO_KEYS = _SCENARIO_KEYS | {
    "parameter_assessments",
}

_EXPECTED_PARAMETER_ASSESSMENTS = {
    "groupe_transport": {
        "transmitted_to_ds5": False,
        "verification_status": "not_independently_verified",
        "reason": "CALLER_DECLARATION_IS_NOT_AUTHENTICATED_CONFIRMATION",
    },
}


_PARAMETER_KEYS = {
    "secteur",
    "population",
    "anciennete_annees",
    "groupe_transport",
    "regime_conventionnel",
}

_RESERVATION_CODES = {
    "GRID_APPLICABILITY_UNVERIFIED",
    "SMIG_SUBSEQUENT_REVALUATIONS_UNVERIFIED",
}


_EXPECTED_RESERVATIONS = {'GRID_APPLICABILITY_UNVERIFIED': {'code': 'GRID_APPLICABILITY_UNVERIFIED', 'message_fr': "Comparaison avec une grille disponible dans le corpus ; son applicabilité juridique à la date demandée n'est pas confirmée. La dernière grille disponible ne constitue pas une preuve d'applicabilité.", 'message_ar': 'المقارنة مع جدول أجور متاح في المدونة؛ لم يتم تأكيد انطباقه القانوني في التاريخ المطلوب. آخر جدول متاح لا يثبت انطباقه.', 'reference': 'docs/LIMITES_TRACK_B.md §9 ; D6', 'origin': 'ds1_server_policy', 'status': 'pending_verification'}, 'SMIG_SUBSEQUENT_REVALUATIONS_UNVERIFIED': {'code': 'SMIG_SUBSEQUENT_REVALUATIONS_UNVERIFIED', 'message_fr': 'Le référentiel SMIG du corpus repose sur le décret n° 769 de 2022 ; les revalorisations postérieures ne sont pas vérifiées par Track B. Le montant retourné ne certifie pas le SMIG juridiquement applicable à la date demandée.', 'message_ar': 'مرجع الأجر الأدنى المضمون في المدونة هو الأمر عدد 769 لسنة 2022؛ لا يتحقق Track B من الزيادات اللاحقة. المبلغ المرجع لا يثبت الأجر الأدنى المنطبق قانونا في التاريخ المطلوب.', 'reference': 'docs/LIMITES_TRACK_B.md §8 ; D2/D6', 'origin': 'ds1_server_policy', 'status': 'pending_verification'}}

def _require(condition, message):
    """Reject inconsistent or unsupported conditional input."""
    if not condition:
        raise ValueError(message)


def _nonempty(value):
    """Validate explicit non-empty textual identifiers."""
    return isinstance(value, str) and bool(value.strip())


def _validate_annotation(name, annotation):
    """Validate declared parameter metadata without authenticating it."""
    _require(
        isinstance(annotation, dict)
        and set(annotation) == {
            "value", "status", "origin", "reference"
        },
        "Invalid conditional parameter annotation.",
    )

    status = annotation["status"]
    value = annotation["value"]

    _require(
        status in ("confirmed", "hypothesis", "unknown"),
        "Invalid conditional parameter status.",
    )
    _require(
        annotation["origin"] in ("carte", "utilisateur"),
        "Invalid conditional parameter origin.",
    )
    _require(
        _nonempty(annotation["reference"]),
        "Missing conditional parameter reference.",
    )

    if status == "unknown":
        _require(value is None, "Unknown parameter must be null.")
        return

    _require(value is not None, "Missing conditional parameter value.")

    if name in ("secteur", "population", "groupe_transport"):
        _require(_nonempty(value), "Invalid textual parameter.")

    elif name == "regime_conventionnel":
        _require(
            type(value) is int and 1 <= value <= 168,
            "Invalid conventional regime.",
        )

    elif name == "anciennete_annees":
        _require(
            type(value) in (int, float)
            and math.isfinite(value)
            and value >= 0,
            "Invalid seniority parameter.",
        )


def _validate_reservations(reservations, response):
    """Require prudence annotations whenever DS5 returns reference amounts."""
    _require(isinstance(reservations, list), "Invalid reservations.")

    lines = (response.get("rapport") or {}).get("lignes", [])
    expected = set()

    for line in lines:
        if line.get("montant_convention") is None:
            continue

        if line.get("rubrique") == "salaire_base":
            expected.add("GRID_APPLICABILITY_UNVERIFIED")

        if line.get("rubrique") == "smig":
            expected.add("SMIG_SUBSEQUENT_REVALUATIONS_UNVERIFIED")

    seen = set()

    for reservation in reservations:
        _require(
            isinstance(reservation, dict)
            and set(reservation) == {
                "code", "message_fr", "message_ar",
                "reference", "origin", "status"
            },
            "Invalid payroll reservation structure.",
        )

        code = reservation["code"]

        _require(
            code in _RESERVATION_CODES and code not in seen,
            "Unknown or duplicate payroll reservation.",
        )
        _require(
            reservation["origin"] == "ds1_server_policy"
            and reservation["status"] == "pending_verification",
            "Invalid reservation provenance.",
        )
        _require(
            all(
                _nonempty(reservation[key])
                for key in ("message_fr", "message_ar", "reference")
            ),
            "Incomplete payroll reservation.",
        )

        _require(
            reservation == _EXPECTED_RESERVATIONS[code],
            "Modified payroll reservation content.",
        )

        seen.add(code)

    _require(seen == expected, "Missing or unexpected payroll reservations.")


def validate_conditional_payroll_context(*, case_id, exchanges, context):
    """Validate a complete conditional DS1 handoff conservatively.

    Structural consistency is not authentication or legal validation.
    The original exchanges and context are never modified.
    """

    _require(_nonempty(case_id), "Invalid DS4 case identifier.")

    _require(
        isinstance(context, dict)
        and set(context) in (_CONTEXT_KEYS, _JOINT_CONTEXT_KEYS),
        "Invalid conditional payroll context structure.",
    )

    joint_context = set(context) == _JOINT_CONTEXT_KEYS

    if joint_context:
        _require(
            context["requires_joint_consumption"] is True,
            "Joint conditional consumption must be required.",
        )

    context = deepcopy(context)
    exchanges = deepcopy(exchanges)

    # Validate the original DS5 pairs using the existing DS4 adapter.
    build_ds5_legal_context(case_id, exchanges)

    _require(bool(exchanges), "Conditional DS5 exchanges required.")

    # Validate identifiers and declared source references.
    for key in (
        "case_id", "document_id", "subject_id", "evidence_id",
        "source_request_id", "source_reference",
    ):
        _require(_nonempty(context[key]), "Missing conditional identifier.")

    _require(context["case_id"] == case_id, "Conditional case mismatch.")

    reference_date = context["case_reference_date"]

    _require(
        isinstance(reference_date, str)
        and date.fromisoformat(reference_date).isoformat() == reference_date,
        "Invalid case reference date.",
    )

    _require(
        context["source_bundle_version"] == "ds1.conditional_payroll.v0",
        "Unsupported conditional bundle version.",
    )

    # Never promote caller declarations to trusted facts.
    _require(
        context["association_status"] == "caller_declared"
        and context["evaluation_status"] == "pending_verification"
        and context["backend_document_association_verified"] is False
        and context["legal_conclusion"] is None
        and context["salary_claim"] is None
        and context["use_as_established_legal_fact"] is False
        and context["unit_conversion_performed"] is False,
        "Unsafe conditional payroll claims.",
    )

    issues = context["declared_issues"]

    _require(
        isinstance(issues, list) and all(_nonempty(i) for i in issues),
        "Invalid declared issues.",
    )

    # Validate minimized documentary references.
    provenance = context["documentary_provenance"]

    _require(
        isinstance(provenance, list) and bool(provenance),
        "Missing documentary provenance.",
    )

    seen_citations = set()

    for item in provenance:
        _require(
            isinstance(item, dict)
            and set(item) == {"citation_id", "document_id", "page"},
            "Invalid documentary provenance structure.",
        )
        _require(
            item["document_id"] == context["document_id"],
            "Foreign documentary reference.",
        )
        _require(
            _nonempty(item["citation_id"])
            and item["citation_id"] not in seen_citations,
            "Invalid or duplicate documentary citation.",
        )
        _require(
            type(item["page"]) is int and item["page"] >= 1,
            "Invalid documentary citation page.",
        )

        seen_citations.add(item["citation_id"])

    # Bind each scenario to exactly one official DS5 request.
    by_id = {
        exchange["request"]["request_id"]: exchange
        for exchange in exchanges
    }

    scenarios = context["scenarios"]

    _require(
        isinstance(scenarios, list)
        and 1 <= len(scenarios) <= 4
        and len(scenarios) == len(exchanges),
        "Conditional scenario coverage mismatch.",
    )

    seen_scenarios = set()
    seen_requests = set()

    for scenario in scenarios:
        _require(
            isinstance(scenario, dict)
            and set(scenario) == (
                _JOINT_SCENARIO_KEYS
                if joint_context else _SCENARIO_KEYS
            ),
            "Invalid conditional scenario structure.",
        )

        if joint_context:
            assessments = scenario["parameter_assessments"]

            _require(
                isinstance(assessments, dict)
                and assessments == _EXPECTED_PARAMETER_ASSESSMENTS
                and assessments["groupe_transport"][
                    "transmitted_to_ds5"
                ] is False,
                "Invalid conditional parameter assessments.",
            )

        scenario_id = scenario["scenario_id"]
        request_id = scenario["request_id"]

        _require(
            _nonempty(scenario_id) and scenario_id not in seen_scenarios,
            "Invalid or duplicate scenario identifier.",
        )
        _require(
            _nonempty(request_id)
            and request_id in by_id
            and request_id not in seen_requests,
            "Invalid conditional request association.",
        )

        seen_scenarios.add(scenario_id)
        seen_requests.add(request_id)

        states = scenario["parameter_states"]

        _require(
            isinstance(states, dict)
            and {"secteur", "population"} <= set(states)
            and set(states) <= _PARAMETER_KEYS,
            "Invalid conditional parameter set.",
        )

        for name, annotation in states.items():
            _validate_annotation(name, annotation)

        exchange = by_id[request_id]
        params = exchange["request"]["params"]
        origins = params.get("origines") or {}

        # Sector and population are explicit simulation parameters.
        for name in ("secteur", "population"):
            _require(
                states[name]["value"] == params.get(name),
                "Conditional parameter value mismatch.",
            )
            _require(
                states[name]["origin"] == origins.get(name),
                "Conditional parameter origin mismatch.",
            )

        # Check declared seniority without authenticating its provenance.
        if "anciennete_annees" in states:
            seniority = states["anciennete_annees"]

            if seniority["status"] != "unknown":
                _require(
                    seniority["value"] == params.get("anciennete_annees"),
                    "Conditional seniority value mismatch.",
                )
                _require(
                    origins.get("anciennete_annees")
                    in ("fiche", seniority["origin"]),
                    "Conditional seniority origin mismatch.",
                )

        # A caller declaration alone cannot establish a transport group.
        for prime in params.get("primes_imprimees") or []:
            if prime.get("code") == "prime_transport":
                _require(
                    (
                        "groupe" not in prime
                        if joint_context
                        else prime.get("groupe") is None
                    ),
                    "Unverified transport group in official DS5 request.",
                )

        _validate_reservations(
            scenario["report_reservations"],
            exchange["response"],
        )

    _require(
        seen_requests == set(by_id),
        "Incomplete conditional request coverage.",
    )

    return context
