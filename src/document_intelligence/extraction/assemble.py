"""Assemblage de la réponse ds3.v2 d'une fiche de paie, d'un contrat de travail ou d'une facture (étape 5 de DS3).

Entrées :
- la requête DS1 (DS3Request v2) ;
- le document au format intermédiaire (lignes avec page, bbox, confiance) ;
- la réponse de Gemini (GeminiPayslipAnswer) : pour chaque champ, la valeur recopiée et sa ligne ;
- le profil du type de document (DocumentProfile) : la liste des champs et leurs règles (fiche de paie, contrat D44,
  facture D112).

Traitement, entièrement par du code :
1. vérification de chaque valeur contre le document (verify.py) ;
2. normalisation au format du contrat (normalize.py) ;
3. citation = la ligne du document (page, bbox, texte exact) ;
4. confiance = celle de la ligne (1.0 en natif, valeur de l'OCR sinon), jamais celle de Gemini ;
5. résumé écrit par le code à partir des valeurs retenues (aucun texte libre du modèle).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict

from src.document_intelligence.contract.v2.models import (
    DocumentAnalysis,
    DocumentCitation,
    DocumentType,
    DS3Request,
    DS3Response,
    ExtractedField,
    Language,
    PayLine,
    Refus,
    ResponseMeta,
    ValueType,
)
from src.document_intelligence.extraction.normalize import (
    EMPLOYMENT_STATUSES,
    PAY_MODES,
    SALARY_UNITS,
    currency_status,
    dinar_named,
    month_period,
    normalize_amount,
    normalize_category,
    normalize_contract_type,
    normalize_currency,
    normalize_date,
    normalize_enum,
    normalize_hours,
    normalize_person_name,
    normalize_vat_rate,
    to_latin_digits,
)
from src.document_intelligence.extraction.verify import RawField, canon, verify_all, verify_field
from src.document_intelligence.intermediate import IntermediateDocument, TextLine

PIPELINE_VERSION: Final = "ds3-extract-0.1.0"
COMPUTED_BY: Final = "document_intelligence.service"


class RawPayLine(BaseModel):
    """Ligne de prime ou d'indemnité, telle que Gemini l'a recopiée."""

    model_config = ConfigDict(extra="forbid")

    label: str
    amount: str | None
    line_id: str | None


class GeminiPayslipAnswer(BaseModel):
    """Réponse de Gemini, quel que soit le type de document : type lu, champs recopiés et lignes de montants.

    Le nom date de la première version (fiches de paie seulement) ; il est gardé pour ne rien casser.
    """

    model_config = ConfigDict(extra="forbid")

    document_type: DocumentType
    fields: dict[str, RawField]
    pay_lines: list[RawPayLine] = []


# ------------------------------------------------------------------ règles par champ


def _text(raw: str) -> str | None:
    return " ".join(raw.split()) or None


def _integer(raw: str) -> str | None:
    text = to_latin_digits(raw).strip()
    return text if text.isdigit() and len(text) <= 3 else None


def _period_start(raw: str) -> str | None:
    """« 01/03/2026 » ou « Mars 2026 » -> premier jour."""
    period = month_period(raw)
    return normalize_date(raw) or (period[0] if period else None)


def _period_end(raw: str) -> str | None:
    """« 31/03/2026 » ou « Mars 2026 » -> dernier jour."""
    period = month_period(raw)
    return normalize_date(raw) or (period[1] if period else None)


@dataclass(frozen=True)
class FieldSpec:
    value_type: ValueType
    normalize: Callable[[str], str | None]
    currency: bool = False


PAYSLIP_FIELDS: Final[dict[str, FieldSpec]] = {
    "employee_name": FieldSpec("texte", normalize_person_name),
    "period_start": FieldSpec("date", _period_start),
    "period_end": FieldSpec("date", _period_end),
    "hire_date": FieldSpec("date", normalize_date),
    "seniority_years_printed": FieldSpec("texte", _text),
    "category": FieldSpec("texte", normalize_category),
    "sub_category": FieldSpec("texte", _text),
    "grade": FieldSpec("entier", _integer),
    "job_qualification": FieldSpec("texte", _text),
    "employment_status": FieldSpec("enum", lambda raw: normalize_enum(raw, EMPLOYMENT_STATUSES)),
    "pay_mode": FieldSpec("enum", lambda raw: normalize_enum(raw, PAY_MODES)),
    "work_hours_regime": FieldSpec("entier", normalize_hours),
    "base_salary": FieldSpec("montant", normalize_amount, currency=True),
    "gross_salary": FieldSpec("montant", normalize_amount, currency=True),
    "cnss_employee": FieldSpec("montant", normalize_amount, currency=True),
}

# Documents dont chaque montant doit imprimer le dinar tunisien sur sa propre ligne (revues DS1 et DS4, PR #120) :
# sinon le montant n'est pas renvoyé (value = null, valeur_incoherente, complete = false), la citation garde le texte
# imprimé et un avertissement dit pourquoi. Aucune devise n'est déduite d'une autre ligne. La fiche de paie n'est pas
# dans cette liste : une fiche tunisienne n'imprime en général aucune devise (aucune des fiches fictives) ; une
# devise étrangère ou ambiguë imprimée sur sa ligne rend quand même le montant null.
DINAR_REQUIRED: Final = frozenset({"contrat_travail"})

# Contrat de travail (D44) : champs demandés par DS4 et DS5. Une valeur n'est renvoyée que si elle est imprimée ;
# le secteur et la convention ne sont jamais déduits, et le type n'est jamais déduit d'une date de fin.
CONTRACT_FIELDS: Final[dict[str, FieldSpec]] = {
    "employee_name": FieldSpec("texte", normalize_person_name),
    "employer_name": FieldSpec("texte", _text),
    "contract_type": FieldSpec("enum", normalize_contract_type),
    "start_date": FieldSpec("date", normalize_date),
    "end_date": FieldSpec("date", normalize_date),
    "signature_date": FieldSpec("date", normalize_date),
    "trial_period": FieldSpec("texte", _text),
    "job_qualification": FieldSpec("texte", _text),
    "category": FieldSpec("texte", normalize_category),
    "grade": FieldSpec("entier", _integer),
    "base_salary": FieldSpec("montant", normalize_amount, currency=True),
    "salary_unit": FieldSpec("enum", lambda raw: normalize_enum(raw, SALARY_UNITS)),
    "work_hours_regime": FieldSpec("entier", normalize_hours),
    "collective_agreement": FieldSpec("texte", _text),
    "sector": FieldSpec("texte", _text),
}

# Facture (D112) : identification, parties et totaux imprimés. Rien n'est calculé : un total absent reste absent.
INVOICE_FIELDS: Final[dict[str, FieldSpec]] = {
    "invoice_number": FieldSpec("texte", _text),
    "invoice_date": FieldSpec("date", normalize_date),
    "due_date": FieldSpec("date", normalize_date),
    "supplier_name": FieldSpec("texte", _text),
    "supplier_tax_id": FieldSpec("texte", _text),
    "client_name": FieldSpec("texte", _text),
    "client_tax_id": FieldSpec("texte", _text),
    "currency": FieldSpec("enum", normalize_currency),
    "total_ht": FieldSpec("montant", normalize_amount, currency=True),
    "vat_rate": FieldSpec("entier", normalize_vat_rate),
    "total_vat": FieldSpec("montant", normalize_amount, currency=True),
    "stamp_duty": FieldSpec("montant", normalize_amount, currency=True),
    "total_ttc": FieldSpec("montant", normalize_amount, currency=True),
}
TOTAL_TOLERANCE: Final = Decimal("0.010")  # même tolérance que la détection d'anomalie de DS5 (D32)


# ------------------------------------------------------------------ assemblage


class _Citations:
    """Une citation par ligne utilisée ; citation_id = identifiant de la ligne (ex. "p1_l7")."""

    def __init__(self, document_id: str) -> None:
        self.document_id = document_id
        self.by_id: dict[str, DocumentCitation] = {}

    def cite(self, line: TextLine) -> str:
        if line.line_id not in self.by_id:
            self.by_id[line.line_id] = DocumentCitation(
                citation_id=line.line_id, document_id=self.document_id, page=line.page,
                bbox=list(line.bbox) if line.bbox is not None else None, excerpt=line.text,
            )
        return line.line_id


def _no_dinar_warning(name: str, line_id: str) -> str:
    return (f"{name} : devise non établie sur la ligne {line_id} (aucun dinar tunisien imprimé) ; montant non "
            "renvoyé, la citation garde le texte imprimé. Confirmer la devise avant tout calcul.")


def _millimes_warning(name: str, line_id: str) -> str:
    return (f"{name} : millimes (sous-unité du dinar) imprimés sur la ligne {line_id} ; nombre non renvoyé en TND et "
            "non converti, la citation garde le texte imprimé.")


def _pay_lines(raw_lines: list[RawPayLine], doc: IntermediateDocument, citations: _Citations,
               dinar_required: bool = False) -> tuple[list[PayLine], list[str], int]:
    """Lignes de paie (primes) vérifiées. Renvoie aussi le nombre de lignes proposées par Gemini puis rejetées
    (montant ou libellé absent de la ligne citée) : elles ne sont pas renvoyées, et le résultat est incomplet
    (revue DS4 de la PR #120)."""
    lines: list[PayLine] = []
    warnings: list[str] = []
    rejected = 0
    for raw in raw_lines:
        checked = verify_field(f"pay_lines « {raw.label} »", RawField(raw=raw.amount, line_id=raw.line_id), doc)
        warnings.extend(checked.warnings)
        if checked.line is None or checked.raw is None:
            rejected += 1
            continue  # montant rejeté : la ligne de paie n'est pas renvoyée (voir l'avertissement)
        if canon(raw.label) not in canon(checked.line.text):
            warnings.append(f"pay_lines : libellé « {raw.label} » absent de la ligne {checked.line.line_id}, ignoré.")
            rejected += 1
            continue
        amount = normalize_amount(checked.raw)
        status = currency_status(checked.line.text)
        if amount is not None and status == "etrangere":
            amount = None
            warnings.append(f"pay_lines « {raw.label} » : devise autre que le dinar tunisien, ou ambiguë, montant non "
                            "renvoyé.")
        elif amount is not None and status == "millimes":
            amount = None
            warnings.append(_millimes_warning(f"pay_lines « {raw.label} »", checked.line.line_id))
        elif amount is not None and dinar_required and status == "absente":
            amount = None
            warnings.append(_no_dinar_warning(f"pay_lines « {raw.label} »", checked.line.line_id))
        lines.append(PayLine(
            label=_text(raw.label) or raw.label,
            amount=amount,
            confidence=checked.line.confidence,
            citation_id=citations.cite(checked.line),
            unreadable_reason=None if amount else "valeur_incoherente",
        ))
    return lines, warnings, rejected


def _payslip_summary(fields: dict[str, ExtractedField], lang: Language) -> str:
    def v(name: str) -> str | None:
        return fields[name].value

    if lang == "ar":
        parts = ["كشف أجر"]
        if v("period_start") and v("period_end"):
            parts.append(f"من {v('period_start')} إلى {v('period_end')}")
        if v("category"):
            parts.append(f"الصنف {v('category')}")
        if v("grade"):
            parts.append(f"الدرجة {v('grade')}")
        return "، ".join(parts) + "."
    parts = ["Fiche de paie"]
    if v("period_start") and v("period_end"):
        parts.append(f"du {v('period_start')} au {v('period_end')}")
    if v("category"):
        parts.append(f"catégorie {v('category')}")
    if v("grade"):
        parts.append(f"échelon {v('grade')}")
    return parts[0] + (" " + ", ".join(parts[1:]) if len(parts) > 1 else "") + "."


def _contract_summary(fields: dict[str, ExtractedField], lang: Language) -> str:
    def v(name: str) -> str | None:
        return fields[name].value

    if lang == "ar":
        parts = ["عقد شغل" + (f" ({v('contract_type')})" if v("contract_type") else "")]
        if v("start_date"):
            parts.append(f"ابتداء من {v('start_date')}")
        if v("end_date"):
            parts.append(f"إلى {v('end_date')}")
        if v("category"):
            parts.append(f"الصنف {v('category')}")
        if v("grade"):
            parts.append(f"الدرجة {v('grade')}")
        return "، ".join(parts) + "."
    parts = ["Contrat de travail" + (f" {v('contract_type')}" if v("contract_type") else "")]
    if v("start_date"):
        parts.append(f"à partir du {v('start_date')}")
    if v("end_date"):
        parts.append(f"jusqu'au {v('end_date')}")
    if v("category"):
        parts.append(f"catégorie {v('category')}")
    if v("grade"):
        parts.append(f"échelon {v('grade')}")
    return parts[0] + (" " + ", ".join(parts[1:]) if len(parts) > 1 else "") + "."


def _invoice_summary(fields: dict[str, ExtractedField], lang: Language) -> str:
    def v(name: str) -> str | None:
        return fields[name].value

    if lang == "ar":
        parts = ["فاتورة" + (f" عدد {v('invoice_number')}" if v("invoice_number") else "")]
        if v("invoice_date"):
            parts.append(f"بتاريخ {v('invoice_date')}")
        if v("total_ttc"):
            parts.append(f"المبلغ الجملي {v('total_ttc')} د.ت")
        return "، ".join(parts) + "."
    parts = ["Facture" + (f" n° {v('invoice_number')}" if v("invoice_number") else "")]
    if v("invoice_date"):
        parts.append(f"du {v('invoice_date')}")
    if v("total_ttc"):
        parts.append(f"total TTC {v('total_ttc')} TND")
    return parts[0] + (" " + ", ".join(parts[1:]) if len(parts) > 1 else "") + "."


Check = Callable[[dict[str, ExtractedField], list[PayLine], IntermediateDocument], tuple[list[str], bool]]
"""Contrôles propres à un type de document, après lecture : (avertissements, résultat incomplet ?)."""


def _no_check(fields: dict[str, ExtractedField], pay_lines: list[PayLine],
              doc: IntermediateDocument) -> tuple[list[str], bool]:
    return [], False


def _null_amounts(fields: dict[str, ExtractedField], pay_lines: list[PayLine]) -> None:
    """Tous les montants de la facture à null (valeur_incoherente), sans devise affirmée (currency = null) ; leurs
    citations restent (revue DS1 de la PR #122)."""
    for name, spec in INVOICE_FIELDS.items():
        if spec.value_type == "montant" and fields[name].citation_id is not None:
            update: dict[str, Any] = {"currency": None}
            if fields[name].value is not None:
                update |= {"value": None, "unreadable_reason": "valeur_incoherente"}
            fields[name] = fields[name].model_copy(update=update)
    for i, line in enumerate(pay_lines):
        if line.amount is not None:
            pay_lines[i] = line.model_copy(update={"amount": None, "unreadable_reason": "valeur_incoherente"})


def _invoice_check(fields: dict[str, ExtractedField], pay_lines: list[PayLine],
                   doc: IntermediateDocument) -> tuple[list[str], bool]:
    """Contrôles de la facture après lecture (D112). Modifie `fields` et `pay_lines` sur place.

    1. Devise (revue DS5 de la PR #122) : le contrat ne porte que des TND. Aucun montant n'est renvoyé (null,
       `valeur_incoherente`, citations gardées) si la devise lue est une autre devise, si elle est illisible, ou si
       Gemini ne l'a pas lue alors qu'une autre devise est imprimée dans le document. Revues DS1 et DS4 de la PR #120 :
       si le dinar tunisien n'est imprimé nulle part dans la facture, aucun montant n'est renvoyé non plus (devise non
       établie) ; les citations gardent les montants imprimés.
    2. Un total hors taxes cité sur la ligne d'un article n'est pas un total imprimé : non renvoyé.
    3. Total TTC imprimé différent de HT + TVA + timbre (au-delà de 0,010) : avertissement seulement. Les valeurs
       restent celles imprimées ; DS3 ne corrige rien.
    """
    warnings: list[str] = []
    currency = fields["currency"]
    text = "\n".join(line.text for page in doc.pages for line in page.lines)
    if currency.unreadable_reason == "valeur_incoherente":
        why = "Devise imprimée autre que le dinar"
    elif currency.unreadable_reason == "zone_illisible":
        why = "Devise illisible"
    elif currency.value is None and currency_status(text) == "etrangere":
        why = "Devise autre que le dinar imprimée dans le document"
    elif currency.value is None and not dinar_named(text):  # « millimes » seuls ne nomment pas le dinar (revue #120)
        why = "Devise non établie (aucun dinar tunisien imprimé dans la facture)"
    else:
        why = None
    if why is not None:
        _null_amounts(fields, pay_lines)
        warnings.append(f"{why} : montants non renvoyés (le contrat ds3.v2 ne porte que des montants en TND, aucune "
                        "conversion ; les citations gardent les montants imprimés).")
        return warnings, True

    total_ht = fields["total_ht"]
    if total_ht.value is not None and any(line.citation_id == total_ht.citation_id for line in pay_lines):
        fields["total_ht"] = total_ht.model_copy(update={"value": None, "unreadable_reason": "valeur_incoherente"})
        warnings.append(f"total_ht : cité sur la ligne d'un article ({total_ht.citation_id}), ce n'est pas un total "
                        "imprimé : non renvoyé.")

    def amount(name: str) -> Decimal | None:
        value = fields[name].value
        return Decimal(value) if value is not None else None

    ht, vat, stamp, ttc = (amount(n) for n in ("total_ht", "total_vat", "stamp_duty", "total_ttc"))
    if ht is not None and vat is not None and ttc is not None:
        expected = ht + vat + (stamp or Decimal(0))
        if abs(expected - ttc) > TOTAL_TOLERANCE:
            warnings.append(f"Total TTC imprimé ({ttc}) différent de HT + TVA + timbre ({expected}) : écart "
                            f"{abs(expected - ttc)} TND. Valeurs renvoyées telles qu'imprimées, à vérifier.")
    return warnings, False


@dataclass(frozen=True)
class DocumentProfile:
    """Ce qui change d'un type de document à l'autre : ses champs, son résumé et ses contrôles. Le reste est commun."""

    document_type: DocumentType
    fields: dict[str, FieldSpec]
    summary: Callable[[dict[str, ExtractedField], Language], str]
    check: Check = _no_check


PAYSLIP_PROFILE: Final = DocumentProfile("fiche_de_paie", PAYSLIP_FIELDS, _payslip_summary)
CONTRACT_PROFILE: Final = DocumentProfile("contrat_travail", CONTRACT_FIELDS, _contract_summary)
INVOICE_PROFILE: Final = DocumentProfile("facture", INVOICE_FIELDS, _invoice_summary, _invoice_check)
PROFILES: Final[dict[str, DocumentProfile]] = {
    profile.document_type: profile for profile in (PAYSLIP_PROFILE, CONTRACT_PROFILE, INVOICE_PROFILE)
}


def _languages(doc: IntermediateDocument) -> list[Language]:
    found = {line.language for page in doc.pages for line in page.lines}
    langs: list[Language] = []
    if found & {"ar", "mixte"}:
        langs.append("ar")
    if found & {"fr", "mixte"}:
        langs.append("fr")
    return langs or ["fr"]


def _type_confidence(answer: GeminiPayslipAnswer, req: DS3Request) -> tuple[float, list[str]]:
    """Règle provisoire (à valider) : la confiance du type dépend de l'accord avec le type attendu par DS1."""
    expected = req.options.expected_type
    if expected is None:
        return 0.80, []
    if answer.document_type == expected:
        return 0.95, []
    return 0.50, [f"Type lu « {answer.document_type} » différent du type attendu « {expected} »."]


def build_payslip_response(req: DS3Request, doc: IntermediateDocument, answer: GeminiPayslipAnswer,
                           processing_ms: int = 0, profile: DocumentProfile = PAYSLIP_PROFILE) -> dict[str, Any]:
    """Construit la réponse ds3.v2 (dict JSON) à partir de la réponse de Gemini, selon le profil du document."""
    envelope: dict[str, Any] = {
        "request_id": req.request_id, "case_id": req.case_id, "computed_by": COMPUTED_BY, "mode": "live",
        "operation": req.operation, "card_id": req.context.card_id, "document_id": req.document.document_id,
        "meta": ResponseMeta(pipeline_version=PIPELINE_VERSION, processing_ms=processing_ms),
    }
    citations = _Citations(req.document.document_id)
    verified, warnings = verify_all(answer.fields, doc, list(profile.fields))

    fields: dict[str, ExtractedField] = {}
    for name, spec in profile.fields.items():
        check = verified[name]
        currency: Literal["TND"] | None = "TND" if spec.currency else None
        if check.line is None or check.raw is None:
            fields[name] = ExtractedField(value=None, value_type=spec.value_type, confidence=0.0,
                                          citation_id=None, unreadable_reason=check.reason, currency=currency)
            continue
        value = spec.normalize(check.raw)
        no_currency = False  # montant non renvoyé faute de dinar tunisien établi : aucune devise n'est affirmée
        if value is None:
            warnings.append(f"{name} : « {check.raw} » imprimé mais non convertible, valeur non renvoyée.")
        elif spec.currency and currency_status(check.line.text) == "etrangere":
            value, no_currency = None, True  # jamais présenté comme des dinars ; la citation montre la devise
            warnings.append(f"{name} : devise autre que le dinar tunisien, ou ambiguë, imprimée sur la ligne "
                            f"{check.line.line_id}, montant non renvoyé (aucune conversion).")
        elif spec.currency and currency_status(check.line.text) == "millimes":
            value = None
            warnings.append(_millimes_warning(name, check.line.line_id))
        elif (spec.currency and profile.document_type in DINAR_REQUIRED
              and currency_status(check.line.text) == "absente"):
            value, no_currency = None, True
            warnings.append(_no_dinar_warning(name, check.line.line_id))
        fields[name] = ExtractedField(
            value=value, value_type=spec.value_type, confidence=check.line.confidence,
            citation_id=citations.cite(check.line),
            unreadable_reason=None if value is not None else "valeur_incoherente",
            currency=None if no_currency else currency,
        )

    pay_lines, pay_warnings, rejected_lines = _pay_lines(answer.pay_lines, doc, citations,
                                                         dinar_required=profile.document_type in DINAR_REQUIRED)
    warnings.extend(pay_warnings)
    check_warnings, incomplete_by_check = profile.check(fields, pay_lines, doc)
    warnings.extend(check_warnings)

    if not citations.by_id:
        # Aucune valeur vérifiée : on ne renvoie rien plutôt qu'un résultat vide (« citation ou silence »).
        return DS3Response(
            **envelope, status="refus", citations=[], result=None, warnings=warnings,
            ds3_code="UNREADABLE_DOCUMENT",
            refus=Refus(code="SOURCE_MANQUANTE",
                        message_fr="Aucune valeur lisible dans ce document : rien n'est extrait.",
                        message_ar="لا توجد أي قيمة مقروءة في هذه الوثيقة."),
        ).to_json()

    type_confidence, type_warnings = _type_confidence(answer, req)
    incomplete = {"zone_illisible", "valeur_incoherente"}
    # complete : tous les champs lus, toutes les primes renvoyées ont un montant exploitable, et aucune prime
    # proposée par Gemini n'a été rejetée (revue DS4 de la PR #120 : une prime écartée peut être une prime réelle
    # mal localisée, le résultat n'est donc pas complet).
    complete = (not incomplete_by_check and all(f.unreadable_reason not in incomplete for f in fields.values())
                and all(line.unreadable_reason is None for line in pay_lines) and rejected_lines == 0)
    analysis = DocumentAnalysis(
        document_type=answer.document_type,
        document_type_confidence=type_confidence,
        languages=_languages(doc),
        page_count=doc.page_count,
        complete=complete,
        summary=profile.summary(fields, req.lang),
        fields=fields,
        pay_lines=pay_lines,
    )
    return DS3Response(
        **envelope, status="ok", refus=None, citations=list(citations.by_id.values()), result=analysis,
        warnings=type_warnings + warnings,
    ).to_json()
