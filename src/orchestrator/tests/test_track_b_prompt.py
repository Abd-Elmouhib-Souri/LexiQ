import pytest

from src.orchestrator import sector_mapping
from src.orchestrator.sector_mapping import needs_sector_clarification, resolve_active_ds5_sector
from src.orchestrator.track_b_prompt import extract_track_b_prompt


def test_prompt_extractor_recognizes_prime_parameters() -> None:
    extracted = extract_track_b_prompt(
        "Calcule la prime de transport secteur construction métallique pour les cadres au 2024-06-01."
    )
    assert extracted.operation == "prime"
    assert extracted.missing == ()
    assert extracted.params == {
        "secteur": "METALLURGIE_BATIMENT", "code": "prime_transport",
        "groupe": "cadres", "date": "2024-06-01",
    }


def test_prompt_extractor_recognizes_btp_sector() -> None:
    extracted = extract_track_b_prompt(
        "Calcule le salaire de base BTP, catégorie 4, "
        "15 ans d'ancienneté au 2024-01-01 pour population admin_tech."
    )
    assert extracted.params["secteur"] == "BATIMENT_TRAVAUX_PUBLICS"


def test_prompt_extractor_builds_btp_occasionnel_with_required_subcategory() -> None:
    extracted = extract_track_b_prompt(
        "Calcule le salaire de base BTP pour population ouvriers_occasionnels, catégorie 7, "
        "sous-catégorie 2, au 2023-06-01."
    )
    assert extracted.missing == ()
    assert extracted.params == {
        "secteur": "BATIMENT_TRAVAUX_PUBLICS", "population": "ouvriers_occasionnels",
        "categorie": "7", "sous_categorie": "2", "date": "2023-06-01",
    }


def test_prompt_extractor_requests_subcategory_only_for_btp_categories_six_and_seven() -> None:
    extracted = extract_track_b_prompt(
        "Calcule le salaire de base BTP pour population ouvriers_occasionnels, catégorie 6, au 2023-06-01."
    )
    assert extracted.missing == ("sous_categorie",)


def test_prompt_extractor_reads_the_shared_table_for_associations() -> None:
    extracted = extract_track_b_prompt(
        "Calcule le salaire de base des associations, population techniciens, catégorie I, "
        "3 ans d'ancienneté au 2024-01-01."
    )
    assert extracted.params["secteur"] == "ASSOCIATIONS_PERSONNES_HANDICAPEES"


def test_prompt_extractor_never_maps_ambiguous_building_or_metallurgy() -> None:
    building = extract_track_b_prompt("Calcule le salaire de base bâtiment, catégorie 4 au 2024-01-01.")
    metallurgy = extract_track_b_prompt("Calcule le salaire de base métallurgie, catégorie 4 au 2024-01-01.")
    assert "secteur" in building.missing
    assert "secteur" in metallurgy.missing


def test_prompt_extractor_supports_newly_active_assurance_sector() -> None:
    extracted = extract_track_b_prompt("Calcule le salaire de base assurance, catégorie 4 au 2024-01-01.")
    assert extracted.params["secteur"] == "ASSURANCE"
    assert extracted.missing == ("anciennete_annees",)


def test_prompt_extractor_accepts_textual_category_codes_for_private_education() -> None:
    extracted = extract_track_b_prompt(
        "Calcule le salaire de base dans l'enseignement privé, population: instituteurs, "
        "catégorie instituteur_principal, 3 ans d'ancienneté au 2024-01-01."
    )
    assert extracted.missing == ()
    assert extracted.params == {
        "secteur": "ENSEIGNEMENT_PRIVE", "population": "instituteurs",
        "categorie": "instituteur_principal", "anciennete_annees": 3, "date": "2024-01-01",
    }


def test_prompt_extractor_marks_multiple_active_sectors_for_clarification() -> None:
    extracted = extract_track_b_prompt(
        "Calcule le salaire de base BTP et construction métallique, catégorie 4 au 2024-01-01."
    )
    assert extracted.sector_clarification is True
    assert "secteur" in extracted.missing


def test_sector_detection_does_not_match_unrelated_substrings() -> None:
    for message in (
        "Je veux comprendre mes cotisations de sécurité sociale.",
        "Je veux comprendre mes cotisations de sécurité-sociale.",
        "Calcule le salaire de base agent de sécurité sociale, catégorie 4, 5 ans d'ancienneté au 2024-01-01.",
        "Calcule le salaire de base agent de sécurité-sociale, catégorie 4, 5 ans d'ancienneté au 2024-01-01.",
        "Calcule le salaire de base assurance sociale, catégorie 4, 5 ans d'ancienneté au 2024-01-01.",
        "Calcule le salaire de base assurance-sociale, catégorie 4, 5 ans d'ancienneté au 2024-01-01.",
        "Calcule le salaire de base assurance maladie, catégorie 4, 5 ans d'ancienneté au 2024-01-01.",
        "Calcule le salaire de base assurance-maladie, catégorie 4, 5 ans d'ancienneté au 2024-01-01.",
        "احسب الأجر الأساسي في التأمين على المرض، الصنف 4، أقدمية 5 سنوات في 2024-01-01.",
        "احسب الأجر الأساسي في التأمين الاجتماعي، الصنف 4، أقدمية 5 سنوات في 2024-01-01.",
        "احسب الأجر الأساسي والتأمين على المرض، الصنف 4، أقدمية 5 سنوات في 2024-01-01.",
        "احسب الأجر الأساسي بالتأمين الاجتماعي، الصنف 4، أقدمية 5 سنوات في 2024-01-01.",
    ):
        assert resolve_active_ds5_sector(message) is None
        assert sector_mapping._matched_sectors(message.casefold()) == []
        assert needs_sector_clarification(message) is False


def test_social_protection_wording_cannot_hide_a_building_clarification() -> None:
    message = "Calcule le salaire de base dans le bâtiment et ma sécurité sociale, catégorie 4 au 2024-01-01."
    assert needs_sector_clarification(message) is True


def test_explicit_assurance_still_routes_to_its_active_sector() -> None:
    assert resolve_active_ds5_sector("Calcule le salaire de base assurance, catégorie 4 au 2024-01-01.") == "ASSURANCE"
    assert resolve_active_ds5_sector("Calcule le salaire de base pour une compagnie d'assurance, catégorie 4 au 2024-01-01.") == "ASSURANCE"


def test_sector_detection_keeps_specific_gardiennage_expressions() -> None:
    assert [sector["ds2_code"] for sector in sector_mapping._matched_sectors("contrat de gardiennage")] == [
        "gardiennage_securite_transport_fonds",
    ]
    assert [sector["ds2_code"] for sector in sector_mapping._matched_sectors("transport de fonds")] == [
        "gardiennage_securite_transport_fonds",
    ]
    assert [sector["ds2_code"] for sector in sector_mapping._matched_sectors("agent de sécurité")] == [
        "gardiennage_securite_transport_fonds",
    ]
    assert resolve_active_ds5_sector("Calcule le salaire de base pour un agent de sécurité, catégorie 4 au 2024-01-01.") == "GARDIENNAGE_SECURITE_TRANSPORT_FONDS"


# D21 v0.2 : un mot partagé par plusieurs conventions mène à une précision
# entre les codes de sa règle, jamais à un secteur choisi.
@pytest.mark.parametrize("term,codes", [
    ("boissons", {"boissons_alcoolisees", "boissons_gazeuses_jus_eaux_minerales"}),
    ("مشروبات", {"boissons_alcoolisees", "boissons_gazeuses_jus_eaux_minerales"}),
    ("سيارات", {"constructeurs_concessionnaires_automobiles", "location_voitures"}),
    ("mécanique", {"fonderies_metallurgie_constructions_mecaniques", "mecanique_generale_stations_service"}),
    ("café", {"cafes_restaurants_bars", "torrefaction_cafe"}),
    ("nettoyage", {"produits_nettoyage_insecticides", "teintureries_blanchisseries"}),
    ("métallurgie", {"construction_metallique", "fonderies_metallurgie_constructions_mecaniques"}),
    ("المعادن", {"construction_metallique", "fonderies_metallurgie_constructions_mecaniques"}),
    ("matériaux de construction", {"commerce_materiaux_bois_acier", "materiaux_construction"}),
    ("مواد البناء", {"commerce_materiaux_bois_acier", "materiaux_construction"}),
    ("bâtiment", {"btp", "construction_metallique"}),
])
def test_shared_sector_words_request_the_d21_choices(term: str, codes: set[str]) -> None:
    message = f"Calcule le salaire de base {term}, catégorie 3, 5 ans d'ancienneté au 2025-01-01."
    extracted = extract_track_b_prompt(message)
    assert "secteur" not in extracted.params
    assert extracted.sector_clarification is True
    assert {s["ds2_code"] for s in sector_mapping._clarification_sectors(message.casefold())} == codes


@pytest.mark.parametrize("term,secteur", [
    ("hôtel", "HOTELS_TOURISTIQUES"),
    ("pharmacie", "PERSONNEL_PHARMACIES"),
    ("commerce de matériaux de construction", "COMMERCE_MATERIAUX_BOIS_ACIER"),
    ("fabrication de matériaux de construction", "MATERIAUX_CONSTRUCTION"),
    ("charpente métallique", "METALLURGIE_BATIMENT"),
    ("fonderie", "FONDERIE_METALLURGIE_MECANIQUE"),
])
def test_explicit_sector_wins_over_a_shared_word(term: str, secteur: str) -> None:
    extracted = extract_track_b_prompt(f"Calcule le salaire de base {term}, catégorie 3, 5 ans d'ancienneté au 2025-01-01.")
    assert extracted.params.get("secteur") == secteur
    assert extracted.sector_clarification is False


@pytest.mark.parametrize("term", ["commerce", "voiture", "تجارة"])
def test_word_without_alias_or_rule_leaves_sector_missing(term: str) -> None:
    extracted = extract_track_b_prompt(f"Calcule le salaire de base {term}, catégorie 3, 5 ans d'ancienneté au 2025-01-01.")
    assert "secteur" in extracted.missing
    assert extracted.sector_clarification is False
