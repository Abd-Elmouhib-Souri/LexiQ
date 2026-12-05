from src.orchestrator.legal_retrieval_prompt import extract_legal_prompt


def test_vocabulary_maps_explicit_sector_and_worker_category() -> None:
    extracted = extract_legal_prompt("Quel est le préavis pour un cadre dans une banque ?")
    assert extracted.sector == "banques"
    assert extracted.worker_category == "cadre"
    assert extracted.source_id == "CCS-BANQUES"


def test_ouvrier_is_not_sent_as_a_worker_category() -> None:
    extracted = extract_legal_prompt("Quel article BTP s'applique à un ouvrier ?")
    assert extracted.sector == "btp"
    assert extracted.worker_category is None


def test_official_ds2_resolver_handles_attached_arabic_conjunction():
    result = extract_legal_prompt("ما هي الحقوق في قطاع والبنوك؟")
    assert result.sector == "banques"
    assert not result.sector_ambiguous


def test_official_resolver_does_not_turn_social_insurance_into_sector():
    result = extract_legal_prompt("ما هي قواعد والتأمين الاجتماعي؟")
    assert result.sector is None
    assert not result.sector_ambiguous


def test_attached_second_arabic_sector_requires_clarification():
    result = extract_legal_prompt("ما هي الحقوق في قطاع البنوك والتأمين؟")
    assert result.sector is None
    assert result.sector_ambiguous
    assert len(result.sector_choices_fr) == 2


def test_explicit_sector_wins_over_generic_metallurgy():
    for message, expected in [
        ("fonderie et métallurgie", "fonderies_metallurgie_constructions_mecaniques"),
        ("charpente métallique et métallurgie", "construction_metallique"),
        ("ما هي المنح في قطاع المعادن والمسابك؟", "fonderies_metallurgie_constructions_mecaniques"),
        ("CCS-CONSTRUCTION-METALLIQUE et métallurgie", "construction_metallique"),
    ]:
        result = extract_legal_prompt(message)
        assert result.sector == expected, message
        assert not result.sector_ambiguous, message
