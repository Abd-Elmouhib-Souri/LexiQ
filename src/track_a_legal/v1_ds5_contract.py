"""Strict Track B v1 contract validation for DS4."""

import json
from collections import Counter
from datetime import date
from decimal import Decimal, localcontext
from pathlib import Path

from jsonschema import Draft202012Validator

from src.track_b_accounting.calc.models import arrondi_millime



_SCHEMA_ROOT = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "mock_cards"
    / "schemas"
)

_REQUEST_SCHEMA = (
    _SCHEMA_ROOT / "track_b_rapport_request.v1.schema.json"
)

_RESPONSE_SCHEMA = (
    _SCHEMA_ROOT / "track_b_rapport_response.v1.schema.json"
)


def _validate(payload, schema_path, label):
    """Validate a payload against its official JSON Schema."""

    if not isinstance(payload, dict):
        raise ValueError(f"{label}: expected an object")

    schema = json.loads(
        schema_path.read_text(encoding="utf-8-sig")
    )

    Draft202012Validator.check_schema(schema)

    validator = Draft202012Validator(schema)

    error = next(validator.iter_errors(payload), None)

    if error is not None:
        location = ".".join(
            str(part) for part in error.absolute_path
        ) or "$"

        raise ValueError(
            f"{label}: invalid field at {location}"
        )


def validate_ds5_request(request):
    """Validate the official Track B report request."""

    _validate(request, _REQUEST_SCHEMA, "DS5 request")

    reference_date = request["params"].get("date")

    if reference_date is not None:
        try:
            parsed = date.fromisoformat(reference_date)
        except ValueError as error:
            raise ValueError("DS5 invalid calendar date") from error

        if parsed.isoformat() != reference_date:
            raise ValueError("DS5 non-canonical date")


def validate_ds5_response(response):
    """Validate the official Track B report response."""

    _validate(response, _RESPONSE_SCHEMA, "DS5 response")

    if response["status"] == "ok":
        _validate_report_consistency(response)


def validate_ds5_exchange(request, response):
    """Validate a correlated Track B request-response pair."""

    validate_ds5_request(request)
    validate_ds5_response(response)

    if response["request_id"] != request["request_id"]:
        raise ValueError("DS5 request identifier mismatch")

    if response["status"] == "ok":
        report = response["rapport"]

        if report["secteur"] != request["params"]["secteur"]:
            raise ValueError("DS5 sector mismatch")

        _validate_monetary_consistency(request, report)
        _validate_report_provenance(request, report)
        _validate_line_coverage(request, report)
        _validate_monetary_status(report)


def _citation_key(citation):
    """Return a deterministic citation identity."""

    return json.dumps(
        citation,
        sort_keys=True,
        ensure_ascii=False,
    )


def _validate_report_consistency(response):
    """Reject inconsistent report summaries and citations."""

    report = response["rapport"]
    lines = report["lignes"]

    # Recompute the exact status distribution.
    counts = Counter(line["statut"] for line in lines)

    expected_summary = {
        status: counts[status]
        for status in (
            "conforme",
            "ecart",
            "non_verifiable",
            "absente_de_la_fiche",
        )
    }

    if report["bilan"] != expected_summary:
        raise ValueError("DS5 inconsistent report summary")

    # Only comparable lines count as verified.
    no_verified_lines = (
        counts["conforme"] + counts["ecart"] == 0
    )

    if report["aucune_ligne_verifiee"] != no_verified_lines:
        raise ValueError("DS5 inconsistent verification indicator")

    # Global citations must equal the union of line citations.
    expected_citations = {
        _citation_key(citation)
        for line in lines
        for citation in line["citations"]
    }

    supplied_citations = [
        _citation_key(citation)
        for citation in response["citations"]
    ]

    if len(supplied_citations) != len(set(supplied_citations)):
        raise ValueError("DS5 duplicate global citations")

    if set(supplied_citations) != expected_citations:
        raise ValueError("DS5 inconsistent citation union")


def _validate_monetary_consistency(request, report):
    """Check monetary integrity without performing salary conversions."""

    params = request["params"]

    printed_base = params.get("salaire_base_imprime")
    printed_primes = {}

    # Reject ambiguous duplicate printed prime codes.
    for prime in params.get("primes_imprimees", []):
        code = prime["code"]

        if code in printed_primes:
            raise ValueError("DS5 duplicate printed prime code")

        printed_primes[code] = prime["montant"]

    expected_unit = {
        "mensuel": "TND/mois",
        "horaire": "TND/heure",
    }.get(params.get("mode_paie"))

    for line in report["lignes"]:
        rubric = line["rubrique"]
        status = line["statut"]
        code = line["code"]

        printed = line["montant_imprime"]
        reference = line["montant_convention"]
        difference = line["difference"]
        unit = line["unite"]

        reason = (line["motif"] or {}).get("code")

        # Preserve the original printed salary and prime amounts.
        if rubric in ("salaire_base", "smig"):
            if printed != printed_base:
                raise ValueError("DS5 printed base salary mismatch")

        elif rubric == "prime":
            if code not in printed_primes:
                raise ValueError("DS5 unknown printed prime")

            if printed != printed_primes[code]:
                raise ValueError("DS5 printed prime amount mismatch")

        elif rubric == "prime_absente":
            if code in printed_primes:
                raise ValueError("DS5 contradictory absent prime")

            if printed is not None or difference is not None:
                raise ValueError("DS5 invalid absent prime amount")

        # Never accept a difference between incompatible units.
        if reason == "UNITE_DIFFERENTE" and difference is not None:
            raise ValueError("DS5 difference across incompatible units")

        if rubric in ("salaire_base", "smig"):
            if status in ("conforme", "ecart"):

                if expected_unit is None or unit != expected_unit:
                    raise ValueError("DS5 incompatible salary unit")

            if (
                difference is not None
                and expected_unit is not None
                and unit != expected_unit
            ):
                raise ValueError("DS5 incompatible difference unit")

        # Validate reported TND differences according to D6/D108.
        # Preserve exact comparison status independently of rounding.
        if difference is not None:
            if printed is None or reference is None:
                raise ValueError("DS5 difference without amounts")

            if unit is None or not unit.startswith("TND/"):
                raise ValueError("DS5 unsupported difference unit")

            # Use sufficient decimal precision before D6 rounding.
            with localcontext() as context:
                context.prec = max(
                    28, len(printed), len(reference), len(difference)
                ) + 2

                exact_difference = (
                    Decimal(printed) - Decimal(reference)
                )

                expected = arrondi_millime(exact_difference)

            # Validate the numeric difference without changing the payload.
            if Decimal(difference) != expected:
                raise ValueError("DS5 incorrect monetary difference")


def _validate_report_provenance(request, report):
    """Preserve professional parameters and declared origins."""

    params = request["params"]
    fiche = report["fiche"]

    fields = (
        "population",
        "categorie",
        "sous_categorie",
        "anciennete_annees",
        "degre",
        "date",
        "regime_heures",
        "mode_paie",
    )

    # Reject silent modification of professional parameters.
    for field in fields:
        expected = params.get(field)
        actual = fiche.get(field)

        if actual != expected:
            raise ValueError(
                f"DS5 professional parameter mismatch: {field}"
            )

    # Preserve origins without inventing confirmation.
    if report["origines"] != params.get("origines", {}):
        raise ValueError("DS5 declared origins mismatch")

    # Prevent invented or omitted supporting documents.
    if Counter(report["documents_fournis"]) != Counter(
        params.get("documents_fournis", [])
    ):
        raise ValueError("DS5 supplied documents mismatch")

    # Preserve the printed degree in observations.
    for line in report["lignes"]:
        observation = line["observation"]

        if observation is not None:
            printed_degree = params.get("degre")

            if printed_degree is None:
                raise ValueError("DS5 invented printed degree")

            if observation["degre_imprime"] != str(printed_degree):
                raise ValueError("DS5 printed degree mismatch")


def _validate_line_coverage(request, report):
    """Ensure all requested salary components remain represented."""

    lines = report["lignes"]

    # Reject duplicate salary report lines.
    identities = [
        (line["rubrique"], line["code"])
        for line in lines
    ]

    if len(identities) != len(set(identities)):
        raise ValueError("DS5 duplicate report line")

    counts = Counter(line["rubrique"] for line in lines)

    # Base salary and SMIG must each have one report line.
    for rubric in ("salaire_base", "smig"):
        if counts[rubric] != 1:
            raise ValueError(
                f"DS5 invalid mandatory line coverage: {rubric}"
            )

    # Every printed prime must appear exactly once.
    expected_primes = Counter(
        prime["code"]
        for prime in request["params"].get("primes_imprimees", [])
    )

    actual_primes = Counter(
        line["code"]
        for line in lines
        if line["rubrique"] == "prime"
    )

    if actual_primes != expected_primes:
        raise ValueError("DS5 incomplete printed prime coverage")


def _validate_monetary_status(report):
    """Validate DS5 comparison status before monetary rounding."""

    from decimal import Decimal

    for line in report["lignes"]:
        status = line["statut"]

        # Non-verifiable lines must not become legal conclusions.
        if status not in ("conforme", "ecart"):
            continue

        printed = Decimal(line["montant_imprime"])
        conventional = Decimal(line["montant_convention"])

        # DS5 compares exact amounts before rounding the difference.
        expected = (
            "conforme" if printed >= conventional else "ecart"
        )

        if status != expected:
            raise ValueError("DS5 inconsistent monetary status")
