"""Le rappel « prime à saisir » de la revue de pré-paie, branché sur la base.

Les primes versées par l'ancien logiciel les deux derniers mois repris, rien de saisi
ce mois-ci, sauf si une règle automatique de la société les prépare au bulletin.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from app.modules.payroll.application import preflight_anomalies
from app.shared.reprise_paie import Bascule

COMPANY_ID = "c0000000-0000-0000-0000-000000000001"
SAL_A = "e0000000-0000-0000-0000-00000000000a"
SAL_B = "e0000000-0000-0000-0000-00000000000b"


class _Requete:
    """Une requête Supabase : les filtres passent, la table rend ses lignes."""

    def __init__(self, lignes):
        self._lignes = lignes

    def __getattr__(self, _nom):
        return lambda *args, **kwargs: self

    def execute(self):
        return SimpleNamespace(data=self._lignes)


class _Base:
    def __init__(self, tables):
        self._tables = tables

    def table(self, nom):
        return _Requete(self._tables.get(nom, []))


def _salarie(eid, statut="actif"):
    return {
        "id": eid,
        "first_name": "Prénom",
        "last_name": "Nom",
        "team_id": None,
        "statut": "Non-Cadre",
        "is_forfait_jour": False,
        "contract_type": "CDI",
        "employment_status": statut,
    }


def _bulletins_repris(eid, *libelles):
    return [
        {
            "employee_id": eid,
            "year": 2026,
            "month": mois,
            "calcul_du_brut": [{"libelle": "Salaire de base", "gain": 1800}]
            + [{"libelle": l, "gain": 25} for l in libelles],
        }
        for mois in (8, 9)
    ]


_PERIMETRE = {"exclure_cadres": True, "exclure_alternants": True, "exclure_forfait_jours": True}
#: La règle d'assiduité de LEWIS : chaque semaine sans absence, lue au calendrier.
_ASSIDUITE = {**_PERIMETRE, "absence_types": [], "periode_assiduite": "semaine"}
#: Le panier de Mont Blanc : postes commencés entre 3 h et 5 h ou entre 11 h et 13 h.
_PANIER_A_PLAGES = {
    **_PERIMETRE,
    "plages_debut": [{"de": "03:00", "a": "05:00"}, {"de": "11:00", "a": "13:00"}],
}


def _regle(label, *, enabled=True, mode="auto", rule_type="per_week_without_absence", conditions=None):
    return {
        "label": label,
        "enabled": enabled,
        "generation_mode": mode,
        "rule_type": rule_type,
        "conditions": conditions if conditions is not None else _ASSIDUITE,
        "company_bonus_types": None,
    }


def _rappels(*, bulletins, regles=(), saisies=(), avant_bulletin=True, salaries=(SAL_A,), statut="actif"):
    base = _Base(
        {
            "payslips": list(bulletins),
            "monthly_inputs": list(saisies),
            "company_payroll_variable_rules": list(regles),
            "company_planning_settings": [
                {"auto_generate_payroll_variables_before_payslip": avant_bulletin}
            ],
        }
    )
    with patch.object(preflight_anomalies, "supabase", base), patch.object(
        preflight_anomalies, "lire_bascule", return_value=Bascule(annee=2026, mois=9)
    ):
        anomalies = preflight_anomalies._anomalies_primes_a_saisir(
            COMPANY_ID, 2026, 12, [_salarie(eid, statut) for eid in salaries]
        )
    return {a.employee_id: a.message for a in anomalies}


class TestRegleAutomatique:
    def test_mois_non_lance_la_regle_prepare_la_prime(self):
        # LEWIS en décembre : la paie n'est pas lancée, rien n'est saisi ; la règle
        # « Prime d'assiduité » écrira la prime au bulletin.
        assert (
            _rappels(
                bulletins=_bulletins_repris(SAL_A, "Prime de présence"),
                regles=[_regle("Prime d'assiduité")],
            )
            == {}
        )

    def test_reglage_coupe_le_rappel_reste(self):
        rappels = _rappels(
            bulletins=_bulletins_repris(SAL_A, "Prime de présence"),
            regles=[_regle("Prime d'assiduité")],
            avant_bulletin=False,
        )
        assert "Prime de présence" in rappels[SAL_A]

    def test_regle_suggeree_ou_coupee_ne_compte_pas(self):
        for regle in (_regle("Prime d'assiduité", mode="suggest"), _regle("Prime d'assiduité", enabled=False)):
            rappels = _rappels(bulletins=_bulletins_repris(SAL_A, "Prime de présence"), regles=[regle])
            assert SAL_A in rappels

    def test_regle_ciblee_seulement_pour_ses_salaries(self):
        rappels = _rappels(
            bulletins=_bulletins_repris(SAL_A, "Prime poste difficile")
            + _bulletins_repris(SAL_B, "Prime poste difficile"),
            regles=[
                _regle("Prime poste difficile", rule_type="fixed_monthly", conditions={"employee_ids": [SAL_A]})
            ],
            salaries=(SAL_A, SAL_B),
        )
        assert list(rappels) == [SAL_B]

    def test_le_nom_du_type_de_prime_compte_aussi(self):
        regle = {
            **_regle("Panier jour", rule_type="fixed_monthly", conditions={}),
            "company_bonus_types": {"libelle": "Indemnité poste"},
        }
        assert _rappels(bulletins=_bulletins_repris(SAL_A, "Prime de poste"), regles=[regle]) == {}


class TestSocieteAuxDeuxPrimes:
    def test_l_assiduite_ne_couvre_pas_la_presence(self):
        # Mont Blanc : présence ET assiduité, dans l'ancien logiciel et dans les
        # règles. Seule l'assiduité est préparée ici : la présence reste à saisir.
        rappels = _rappels(
            bulletins=_bulletins_repris(SAL_A, "Prime de presence", "Prime Assiduité Atelier"),
            regles=[_regle("Prime de présence", enabled=False), _regle("Prime d'assiduité")],
        )
        assert "Prime de presence" in rappels[SAL_A]
        assert "Assiduité" not in rappels[SAL_A]


class TestSaisiesDuMois:
    def test_une_saisie_a_la_main_ne_coupe_pas_le_synonyme(self):
        # Réglage coupé : seules les saisies portent la prime. B a une régularisation
        # « Prime de présence » tapée à la main ; A garde sa prime d'assiduité.
        rappels = _rappels(
            bulletins=_bulletins_repris(SAL_A, "Prime de présence")
            + _bulletins_repris(SAL_B, "Prime de présence"),
            regles=[_regle("Prime d'assiduité")],
            saisies=[
                {"employee_id": SAL_A, "name": "Prime d'assiduité"},
                {"employee_id": SAL_B, "name": "Régul. prime de présence septembre"},
            ],
            avant_bulletin=False,
            salaries=(SAL_A, SAL_B),
        )
        assert rappels == {}

    def test_rien_de_saisi_ni_de_regle_le_rappel_dit_quoi_faire(self):
        rappels = _rappels(bulletins=_bulletins_repris(SAL_A, "Prime de présence"))
        assert "Martine ne la calcule pas" in rappels[SAL_A]


class TestRegleQuiChoisitSesPostes:
    def test_panier_a_plages_le_rappel_reste_et_dit_de_verifier(self):
        # Mont Blanc : un salarié badge à 9 h 50 ; la règle « Panier » ne paie que les
        # débuts 03-05 h et 11-13 h. Elle ne le couvre pas forcément.
        rappels = _rappels(
            bulletins=_bulletins_repris(SAL_A, "Prime panier soumises"),
            regles=[_regle("Panier", rule_type="per_worked_day", conditions=_PANIER_A_PLAGES)],
        )
        assert rappels[SAL_A] == (
            "L'ancien logiciel versait « Prime panier soumises » chaque mois (25,00 € en "
            "09/2026) ; la règle automatique « Panier » de Martine ne paie que certains "
            "postes (début 03-05 h ou 11-13 h) : vérifiez qu'elle couvre ce salarié."
        )

    def test_jour_travaille_sans_plage_ni_seuil_fait_taire(self):
        assert (
            _rappels(
                bulletins=_bulletins_repris(SAL_A, "Prime panier soumises"),
                regles=[_regle("Panier", rule_type="per_worked_day", conditions=_PERIMETRE)],
            )
            == {}
        )

    def test_la_saisie_du_mois_reste_la_preuve(self):
        # Paie lancée : la règle à plages a écrit le panier de ce salarié.
        assert (
            _rappels(
                bulletins=_bulletins_repris(SAL_A, "Prime panier soumises"),
                regles=[_regle("Panier", rule_type="per_worked_day", conditions=_PANIER_A_PLAGES)],
                saisies=[{"employee_id": SAL_A, "name": "Panier"}],
            )
            == {}
        )


class TestSalarieQueLaGenerationNeTraitePas:
    def test_en_sortie_le_rappel_reste(self):
        rappels = _rappels(
            bulletins=_bulletins_repris(SAL_A, "Prime de présence"),
            regles=[_regle("Prime d'assiduité")],
            statut="en_sortie",
        )
        assert "Martine ne la calcule pas" in rappels[SAL_A]


class TestRegleIllisible:
    def test_condition_malformee_le_rappel_reste_la_revue_tient(self):
        for regle in (
            _regle("Prime d'assiduité", conditions="pas un dictionnaire"),
            _regle("Panier", rule_type="per_worked_day", conditions={"plages_debut": ["03:00"]}),
        ):
            rappels = _rappels(
                bulletins=_bulletins_repris(SAL_A, "Prime de présence", "Prime panier soumises"),
                regles=[regle],
            )
            assert "Martine ne la calcule pas" in rappels[SAL_A]


def test_les_petits_mots_ne_rapprochent_pas():
    # « Prime à la pièce » et « Indemnité à la journée » n'ont en commun que « à ».
    rappels = _rappels(
        bulletins=_bulletins_repris(SAL_A, "Prime à la pièce"),
        regles=[_regle("Indemnité à la journée", rule_type="fixed_monthly", conditions={})],
    )
    assert "Prime à la pièce" in rappels[SAL_A]
