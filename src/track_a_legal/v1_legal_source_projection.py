"""P0.4: preserve original DS2 legal source provenance."""

from copy import deepcopy

from src.track_a_legal.tools.ds2_v1_legal_sources import (
    map_ds2_to_v1_legal_sources,
)
from src.track_a_legal.v1_ds3_review_integrity import (
    canonical_fingerprint,
)


def project_live_legal_sources(
    *, result, original_response, prepared_request
):
    """Enrich S7/S8 without promoting sources into legal conclusions."""

    output = deepcopy(result)
    response = deepcopy(original_response)

    # Reconstituer uniquement la normalisation officielle existante.
    mapped = map_ds2_to_v1_legal_sources(response)

    if canonical_fingerprint(mapped) != canonical_fingerprint(
        prepared_request["legal_sources"]
    ):
        raise ValueError("DS2 legal source projection mismatch.")

    articles = response["results"]
    citations = response["citations"]

    if len(articles) != len(citations) or len(mapped) != len(articles):
        raise ValueError("DS2 legal citation coverage mismatch.")

    source_index = {}

    for article, citation, normalized in zip(
        articles, citations, mapped
    ):
        identifier = article["article_id"]

        if identifier in source_index:
            raise ValueError("Duplicate legal source projection.")

        if normalized["source_id"] != identifier:
            raise ValueError("Legal source identity mismatch.")

        if canonical_fingerprint(article["citation"]) != (
            canonical_fingerprint(citation)
        ):
            raise ValueError("Original DS2 citation mismatch.")

        source_index[identifier] = {
            "normalized": deepcopy(normalized),
            "article": deepcopy(article),
            "citation": deepcopy(citation),
        }

    # Enrichir les inventaires sans modifier les evaluations.
    for report_key, section_index in (
        ("deliverable_s7", 2),
        ("report_s8", 7),
    ):
        report = output[report_key]
        rows = report["sections"][section_index]["content"]

        ids = [row["source_id"] for row in rows]

        if len(ids) != len(set(ids)) or set(ids) != set(source_index):
            raise ValueError("Legal report source coverage mismatch.")

        for row in rows:
            source = source_index[row["source_id"]]

            # Conserver les references normalisees DS4.
            for key, value in source["normalized"].items():
                if key in row and canonical_fingerprint(row[key]) != (
                    canonical_fingerprint(value)
                ):
                    raise ValueError("Legal report metadata mismatch.")

                row[key] = deepcopy(value)

            # Distinguer explicitement les originaux DS2.
            row["original_ds2_article"] = deepcopy(source["article"])
            row["original_ds2_citation"] = deepcopy(source["citation"])
            row["citation_origin"] = "original_ds2_response"

            # La projection ne certifie aucune source juridique.
            row["official_authenticity_confirmed"] = False
            row["lawyer_validated"] = False

        if report.get("lawyer_validated") is not False:
            raise ValueError("Unauthorized legal validation.")

        if report.get("legal_conclusion") is not None:
            raise ValueError("Unauthorized legal conclusion.")

    return output
