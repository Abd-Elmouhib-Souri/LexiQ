"""P0 DS4 publié + port DS1 ; sessions, DS3 et rapports simulés explicitement."""
import pytest
from copy import deepcopy
from types import SimpleNamespace

from src.orchestrator.dossier_server import DossierServerRuntime
from src.orchestrator.tests.test_dossier_analysis import case, response
from src.orchestrator.tests.test_dossier_document_context import reports
from src.track_a_legal.v1_ds3_contract_payroll_context import build_contract_payroll_context


def test_published_p0_builder_consumes_ds1_snapshot_without_promoting_facts(case):
    originals={};snapshots=[]
    def ds3(req):
        result=response(req)
        originals[result['document_id']]=deepcopy(result)
        return result
    def backend(**kwargs):
        snapshots.append(deepcopy(kwargs['snapshot']))
        return SimpleNamespace(run=lambda **unused:reports(case))
    runtime=DossierServerRuntime(resolve_session=lambda transport:case['session'],
        verify_session=lambda session:True,authorize=lambda **unused:True,
        load_cards=lambda **unused:case['cards'],strict_backend=backend,
        contract_context_builder=build_contract_payroll_context,
        load_document_pair=lambda **unused:{'contract_document_id':'contract','payslip_document_id':'pay'},
        ds3=ds3,clock=lambda:100)
    for doc in ['contract','pay']:
        review=runtime.handle('extract',{'dossier_id':case['dossier'],'document_id':doc,
            'language':'fr'},transport=object())['review']
        runtime.handle('confirm',{'dossier_id':case['dossier'],'document_id':doc,
            'review_id':review['review_id'],'confirmed_fields':['employee_name','base_salary'],
            'confirm_document_link':True},transport=object())
    result=runtime.handle('analyze',{'dossier_id':case['dossier']},transport=object())
    assert result['status']=='complete' and len(snapshots)==1
    snapshot=snapshots[0];envelope=snapshot['documentary_context'];context=envelope['context']
    assert context['contractual_salary']['original_field']['value']=='641.013'
    assert context['printed_salary']['original_field']['value']=='641.013'
    assert context['contractual_salary']['document_id']=='contract'
    assert context['printed_salary']['document_id']=='pay'
    assert context['contractual_salary']['user_confirmed'] is False
    assert context['printed_salary']['user_confirmed'] is False
    assert context['eligible_for_payroll_calculation'] is False
    assert context['legal_conclusion'] is None and context['lawyer_validated'] is False
    assert context['contract_context']['original_response']==originals['contract']
    assert context['original_payslip_response']==originals['pay']
    assert all(d['response']==originals[d['document_id']] for d in snapshot['documents'])
    assert len(envelope['review_receipts'])==2
    assert all(r['review_trust']=='authenticated_session' for r in envelope['review_receipts'])

@pytest.mark.parametrize(
    "contract_unit,pay_mode,contract_amount,expected_difference,mutation",
    [
        pytest.param(
            "mensuel", "mensuel", "641.013", False, None,
            id="positive-monthly-equal",
        ),
        pytest.param(
            "mensuel", "mensuel", "700.000", True, None,
            id="positive-monthly-different",
        ),
        pytest.param(
            "horaire", "mensuel", "4.000", None, None,
            id="positive-incompatible-units",
        ),
        pytest.param(
            "mensuel", "mensuel", "641.013", False,
            "confirm_contract_unit",
            id="security-confirm-contract-unit",
        ),
        pytest.param(
            "mensuel", "mensuel", "641.013", False,
            "confirm_printed_mode",
            id="security-confirm-printed-mode",
        ),
        pytest.param(
            "mensuel", "mensuel", "641.013", False,
            "remove_contract_unit",
            id="security-remove-contract-unit",
        ),
        pytest.param(
            "mensuel", "mensuel", "641.013", False,
            "remove_printed_mode",
            id="security-remove-printed-mode",
        ),
    ],
)
def test_ds4_salary_projection_probe(
    case,
    contract_unit,
    pay_mode,
    contract_amount,
    expected_difference,
    mutation,
):
    originals={};snapshots=[]
    def ds3(req):
        result=response(req)

        ident = result["document_id"]

        fields = result["result"]["fields"]

        salary = fields["base_salary"]

        salary_cite = next(
            c for c in result["citations"]
            if c["citation_id"] == salary["citation_id"]
        )

        if ident == "contract":
            unit_name = "salary_unit"
            unit_value = contract_unit

            salary["value"] = contract_amount

            salary_cite["excerpt"] = (
                f"Salaire brut : {contract_amount} TND"
            )

        else:
            unit_name = "pay_mode"
            unit_value = pay_mode

            salary_cite["excerpt"] = (
                "Salaire net : 641.013 TND"
            )

        unit_cite = deepcopy(salary_cite)

        unit_cite["citation_id"] = (
            f"probe-unit-{ident}"
        )

        unit_cite["excerpt"] = (
            f"{unit_name}: {unit_value}"
        )

        result["citations"].append(unit_cite)

        fields[unit_name] = deepcopy(salary)

        fields[unit_name].update({
            "value": unit_value,
            "value_type": "enum",
            "confidence": 0.99,
            "citation_id": unit_cite["citation_id"],
            "unreadable_reason": None,
        })
        originals[result['document_id']]=deepcopy(result)
        return result
    def backend(**kwargs):
        snapshots.append(deepcopy(kwargs['snapshot']))
        return SimpleNamespace(run=lambda **unused:reports(case))
    runtime=DossierServerRuntime(resolve_session=lambda transport:case['session'],
        verify_session=lambda session:True,authorize=lambda **unused:True,
        load_cards=lambda **unused:case['cards'],strict_backend=backend,
        contract_context_builder=build_contract_payroll_context,
        load_document_pair=lambda **unused:{'contract_document_id':'contract','payslip_document_id':'pay'},
        ds3=ds3,clock=lambda:100)
    for doc in ['contract','pay']:
        review=runtime.handle('extract',{'dossier_id':case['dossier'],'document_id':doc,
            'language':'fr'},transport=object())['review']
        runtime.handle('confirm',{'dossier_id':case['dossier'],'document_id':doc,
            'review_id':review['review_id'],'confirmed_fields':['employee_name','base_salary'],
            'confirm_document_link':True},transport=object())
    result=runtime.handle('analyze',{'dossier_id':case['dossier']},transport=object())
    assert result['status']=='complete' and len(snapshots)==1
    snapshot=snapshots[0];envelope=snapshot['documentary_context'];context=envelope['context']
    assert context['contractual_salary']['original_field']['value']==contract_amount
    assert context['printed_salary']['original_field']['value']=='641.013'
    assert context['contractual_salary']['document_id']=='contract'
    assert context['printed_salary']['document_id']=='pay'
    assert context['contractual_salary']['user_confirmed'] is False
    assert context['printed_salary']['user_confirmed'] is False
    assert context['eligible_for_payroll_calculation'] is False
    assert context['legal_conclusion'] is None and context['lawyer_validated'] is False
    assert context['contract_context']['original_response']==originals['contract']
    assert context['original_payslip_response']==originals['pay']
    assert all(d['response']==originals[d['document_id']] for d in snapshot['documents'])
    assert len(envelope['review_receipts'])==2
    assert all(r['review_trust']=='authenticated_session' for r in envelope['review_receipts'])

    assert context["observed_amounts_differ"] is expected_difference

    assert context["comparability_status"] == "not_established"
    assert context["association_status"] == "caller_declared"
    assert context["official_authenticity_confirmed"] is False

    assert context["legal_contradiction_established"] is False
    assert context["unit_conversion_performed"] is False
    assert context["salary_claim"] is None

    for key, ident, field_name in [
        ("contractual_salary_unit", "contract", "salary_unit"),
        ("printed_pay_mode", "pay", "pay_mode"),
    ]:

        observation = context[key]

        original_field = (
            originals[ident]["result"]["fields"][field_name]
        )

        original_citation = next(
            c for c in originals[ident]["citations"]
            if c["citation_id"] == original_field["citation_id"]
        )

        assert observation["original_field"] == original_field
        assert observation["original_citation"] == original_citation
        assert observation["document_id"] == ident
        assert observation["user_confirmed"] is False

        receipt = next(
            r for r in envelope["review_receipts"]
            if r["document_id"] == ident
        )

        assert observation["evidence_id"] == receipt["evidence_id"]
        assert field_name not in receipt["confirmed_fields"]

    # La normalisation DS3 ne doit pas effacer le libelle.
    assert "brut" in (
        context["contractual_salary"]["original_citation"]["excerpt"]
    )

    assert "net" in (
        context["printed_salary"]["original_citation"]["excerpt"]
    )

    if mutation is None:
        return

    # Soumettre un builder volontairement defectueux
    # au veritable adaptateur documentaire.
    from src.orchestrator.dossier_document_context import (
        build_documentary_context,
    )

    from src.orchestrator.strict_ds4_backend import (
        BackendTrustError,
    )

    def bad_builder(**kwargs):

        result = build_contract_payroll_context(**kwargs)

        if mutation == "confirm_contract_unit":
            result["contractual_salary_unit"]["user_confirmed"] = True

        elif mutation == "confirm_printed_mode":
            result["printed_pay_mode"]["user_confirmed"] = True

        elif mutation == "remove_contract_unit":
            del result["contractual_salary_unit"]

        elif mutation == "remove_printed_mode":
            del result["printed_pay_mode"]

        return result

    with pytest.raises(BackendTrustError):

        build_documentary_context(
            deepcopy(snapshot),
            contract_document_id="contract",
            payslip_document_id="pay",
            builder=bad_builder,
            now=100,
        )
