"""Tests unitaires — complétude de la fiche paie d'un nouveau salarié."""

from datetime import date

import pytest

from app.modules.onboarding.domain.profile import (
    PAYROLL_REQUIRED_FIELDS,
    is_payroll_eligible,
    is_profile_complete,
    missing_payroll_fields,
    missing_payslip_fields,
    payroll_block_reason,
)


def _complete_employee():
    return {
        "nir": "1850574001234",
        "date_naissance": date(1985, 5, 1),
        "adresse": {"voie": "1 rue de la Paix", "ville": "Paris"},
        "coordonnees_bancaires": {"iban": "FR7630001007941234567890185"},
        "salaire_de_base": {"montant": 2500},
        "contract_type": "CDI",
    }


class TestMissingPayrollFields:
    def test_complete_profile_has_no_missing_fields(self):
        assert missing_payroll_fields(_complete_employee()) == []
        assert is_profile_complete(_complete_employee()) is True

    def test_recruitment_hire_minimal_profile_is_incomplete(self):
        # Fiche issue d'une embauche recrutement : état civil/contrat seulement.
        emp = {
            "first_name": "Jean",
            "last_name": "Dupont",
            "job_title": "Dev",
            "hire_date": date(2026, 5, 1),
        }
        missing = missing_payroll_fields(emp)
        assert len(missing) == len(PAYROLL_REQUIRED_FIELDS)
        assert is_profile_complete(emp) is False

    @pytest.mark.parametrize("mode", ["cheque", "especes", "chèque", "espèces", " Cheque "])
    def test_payé_par_cheque_ou_especes_le_rib_est_facultatif(self, mode):
        emp = _complete_employee()
        emp["coordonnees_bancaires"] = None
        emp["salary_payment_method"] = mode
        assert missing_payroll_fields(emp) == []
        assert is_profile_complete(emp) is True

    @pytest.mark.parametrize("mode", ["virement", None, ""])
    def test_payé_par_virement_ou_sans_mode_le_rib_reste_exige(self, mode):
        emp = _complete_employee()
        emp["coordonnees_bancaires"] = {}
        emp["salary_payment_method"] = mode
        assert missing_payroll_fields(emp) == ["Coordonnées bancaires (RIB)"]

    def test_le_mode_de_paiement_ne_dispense_que_du_rib(self):
        emp = _complete_employee()
        emp["salary_payment_method"] = "cheque"
        emp["coordonnees_bancaires"] = None
        emp["nir"] = ""
        assert missing_payroll_fields(emp) == ["Numéro de sécurité sociale"]

    def test_blank_values_count_as_missing(self):
        emp = _complete_employee()
        emp["nir"] = ""
        emp["adresse"] = {}
        emp["coordonnees_bancaires"] = {"iban": None}
        missing = missing_payroll_fields(emp)
        assert "Numéro de sécurité sociale" in missing
        assert "Adresse postale" in missing
        assert "Coordonnées bancaires (RIB)" in missing
        assert "Date de naissance" not in missing

    def test_partial_dict_is_present(self):
        emp = _complete_employee()
        emp["adresse"] = {"ville": "Lyon"}
        assert "Adresse postale" not in missing_payroll_fields(emp)

    def test_bic_without_valid_iban_counts_as_missing(self):
        emp = _complete_employee()
        emp["coordonnees_bancaires"] = {"bic": "BNPAFRPP", "iban": ""}
        missing = missing_payroll_fields(emp)
        assert "Coordonnées bancaires (RIB)" in missing
        assert is_profile_complete(emp) is False

    def test_short_iban_counts_as_missing(self):
        emp = _complete_employee()
        emp["coordonnees_bancaires"] = {"iban": "FR761234567890", "bic": "BNPAFRPP"}
        assert "Coordonnées bancaires (RIB)" in missing_payroll_fields(emp)

    @pytest.mark.parametrize(
        "iban",
        ["FR7630001007941234567890186", "FR76300010079412"],
        ids=["cle_fausse", "longueur_du_pays_fausse"],
    )
    def test_un_iban_faux_mais_bien_forme_ne_bloque_pas_la_paie(self, iban):
        """Un mauvais IBAN n'empêche pas de calculer la paie, seulement de faire le
        virement, dont l'aperçu le bloque (12/10/2026)."""
        emp = {**_complete_employee(), "employment_status": "actif"}
        emp["coordonnees_bancaires"] = {"iban": iban}
        assert "Coordonnées bancaires (RIB)" not in missing_payroll_fields(emp)
        assert payroll_block_reason(emp) is None


class TestRibAbsentNArretePasLeBulletin:
    """La DSN ne porte aucun RIB : après le dépôt des DSN par l'expert-comptable,
    la paie de novembre était refusée pour chaque salarié (essai du 01/12/2026).
    Le RIB sert au virement, qui l'exige toujours ; la fiche reste « à compléter »."""

    @pytest.mark.parametrize("rib", [None, {}, {"iban": ""}], ids=["none", "vide", "iban_vide"])
    def test_sans_rib_le_bulletin_se_calcule(self, rib):
        emp = {**_complete_employee(), "employment_status": "actif", "coordonnees_bancaires": rib}
        assert missing_payslip_fields(emp) == []
        assert is_payroll_eligible(emp) is True
        assert payroll_block_reason(emp) is None

    def test_sans_rib_la_fiche_reste_a_completer(self):
        emp = {**_complete_employee(), "coordonnees_bancaires": None}
        assert missing_payroll_fields(emp) == ["Coordonnées bancaires (RIB)"]
        assert is_profile_complete(emp) is False

    def test_sans_rib_le_refus_ne_cite_que_ce_qui_bloque_le_calcul(self):
        emp = {**_complete_employee(), "employment_status": "actif", "coordonnees_bancaires": None}
        del emp["nir"]
        assert payroll_block_reason(emp) == (
            "Impossible de générer un bulletin : fiche paie incomplète. "
            "Manque : Numéro de sécurité sociale."
        )

    def test_un_iban_mal_forme_ne_bloque_pas_non_plus(self):
        emp = {**_complete_employee(), "employment_status": "actif"}
        emp["coordonnees_bancaires"] = {"iban": "PAS-UN-IBAN"}
        assert "Coordonnées bancaires (RIB)" in missing_payroll_fields(emp)
        assert payroll_block_reason(emp) is None


class TestTypeDeContratObligatoire:
    """Pas de bulletin sans type de contrat (promesse faite à Elsa, vidéo B, 02/11) :
    un apprenti a ses propres exonérations, et la DSN déclarerait un CDI."""

    @pytest.mark.parametrize("valeur", [None, "", "   "])
    def test_sans_type_de_contrat_la_fiche_est_incomplete(self, valeur):
        emp = _complete_employee()
        emp["contract_type"] = valeur
        assert missing_payroll_fields(emp) == ["Type de contrat"]
        assert is_profile_complete(emp) is False

    def test_sans_type_de_contrat_la_paie_refuse_et_dit_quoi(self):
        emp = _complete_employee()
        emp["employment_status"] = "actif"
        del emp["contract_type"]
        assert is_payroll_eligible(emp) is False
        assert payroll_block_reason(emp) == (
            "Impossible de générer un bulletin : fiche paie incomplète. "
            "Manque : Type de contrat."
        )


class TestPayrollEligibility:
    def test_en_onboarding_is_not_payroll_eligible(self):
        emp = {
            "employment_status": "en_onboarding",
            "first_name": "Terence",
            "last_name": "Martin",
        }
        assert is_payroll_eligible(emp) is False
        reason = payroll_block_reason(emp)
        assert reason is not None
        assert "onboarding" in reason.lower()

    def test_actif_incomplete_is_not_payroll_eligible(self):
        emp = {
            "employment_status": "actif",
            "first_name": "Terence",
            "last_name": "Martin",
        }
        assert is_payroll_eligible(emp) is False
        reason = payroll_block_reason(emp)
        assert reason is not None
        assert "incomplète" in reason.lower()

    def test_actif_complete_is_payroll_eligible(self):
        emp = _complete_employee()
        emp["employment_status"] = "actif"
        assert is_payroll_eligible(emp) is True
        assert payroll_block_reason(emp) is None


class TestMotifsDeRefusDeLaPaie:
    """Le refus dit son vrai motif : le statut, pas une fiche incomplète qui ne l'est pas."""

    def test_onboarding_fiche_complete_dit_de_passer_actif(self):
        emp = _complete_employee()
        emp["employment_status"] = "en_onboarding"
        reason = payroll_block_reason(emp)
        assert reason is not None
        assert "Actif" in reason
        assert "informations paie" not in reason
        assert "incomplète" not in reason.lower()

    def test_onboarding_fiche_incomplete_dit_aussi_ce_qui_manque(self):
        emp = {"employment_status": "en_onboarding", "first_name": "A", "last_name": "B"}
        reason = payroll_block_reason(emp)
        assert "Actif" in reason
        assert "manque" in reason.lower()

    @pytest.mark.parametrize(
        "statut,libelle",
        [("en_sortie", "en départ"), ("suspendu", "suspendu"), ("parti", "parti")],
    )
    def test_statut_non_actif_en_francais(self, statut, libelle):
        emp = _complete_employee()
        emp["employment_status"] = statut
        reason = payroll_block_reason(emp)
        assert libelle in reason.lower()
        assert "_" not in reason
