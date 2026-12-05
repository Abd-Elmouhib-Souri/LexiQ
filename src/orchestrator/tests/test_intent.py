import pytest

from src.orchestrator.intent import parse_message
from src.orchestrator.models import Intent


@pytest.mark.parametrize(
    ("message", "expected_intent", "language"),
    [
        ("Quel article du code du travail s'applique ?", Intent.LEGAL_RESEARCH, "fr"),
        ("Calcule le salaire SMIG pour 2024-01-01.", Intent.PAYROLL_CALCULATION, "fr"),
        ("حلل هذه الفاتورة بمبلغ 1500 دينار", Intent.DOCUMENT_ANALYSIS, "ar"),
        ("حلل أدلة هذه القضية", Intent.CASE_ANALYSIS, "ar"),
        ("Rédige un avenant au contrat.", Intent.GENERATE_DELIVERABLE, "fr"),
    ],
)
def test_parser_routes_supported_fr_and_ar_messages(message, expected_intent, language) -> None:
    parsed = parse_message(message)
    assert parsed.intent is expected_intent
    assert parsed.language == language
    assert not parsed.needs_clarification


def test_parser_extracts_explicit_low_risk_entities() -> None:
    parsed = parse_message("Le salaire est 1500.500 TND selon l'article 14 au 2024-06-01.")
    assert parsed.entities == {
        "amounts": ("1500.500 TND",),
        "articles": ("article 14",),
        "dates": ("2024-06-01",),
    }


def test_unknown_message_requires_clarification() -> None:
    parsed = parse_message("Bonjour")
    assert parsed.intent is Intent.CLARIFICATION_REQUIRED
    assert parsed.needs_clarification


def test_blank_message_is_rejected() -> None:
    with pytest.raises(ValueError, match="message is required"):
        parse_message("  ")



@pytest.mark.parametrize('message',[
    'Analyse cette fiche de paie.',
    'Analyse ce bulletin de salaire.',
    'Lis ma fiche de paie.',
    'Extrais le salaire de base de cette fiche de paie.',
    'Quel est le salaire de base sur cette fiche de paie ?',
    'Quel montant est imprimé dans ce bulletin de salaire ?',
    'Vérifie le net à payer de ce bulletin de paie scanné.',
    'حلل كشف الأجر',
    'اقرأ كشف الراتب هذا',
    'استخرج الأجر الأساسي من كشف الأجر',
    'ما هو الأجر الأساسي في كشف الأجر هذا؟',
])
def test_explicit_payslip_reading_routes_to_ds3_without_pdf_keyword(message):
    from src.orchestrator.payroll_scope import payroll_scope_refusal
    parsed=parse_message(message)
    assert parsed.intent is Intent.DOCUMENT_ANALYSIS
    assert not parsed.needs_clarification
    assert payroll_scope_refusal(message) is None


@pytest.mark.parametrize('message',[
    'Calcule le salaire de base en mars 2026.',
    'Calcule ma fiche de paie complète.',
    'Simule une hausse de salaire sur cette fiche de paie.',
    'Quels sont mes droits concernant cette fiche de paie selon le code du travail ?',
    'Que prévoit la convention collective pour le bulletin de salaire ?',
    'Rédige un contrat de travail.',
    'Rédige un rapport sur cette fiche de paie.',
    'Génère une lettre à partir de cette fiche de paie.',
    'اكتب تقريرا عن كشف الأجر',
    'احسب الأجر في كشف الأجر',
    'ما هي حقوق العامل في كشف الأجر حسب مجلة الشغل؟',
])
def test_document_reading_does_not_swallow_calculations_or_legal_questions(message):
    assert parse_message(message).intent is not Intent.DOCUMENT_ANALYSIS
