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


def _salarie(eid):
    return {
        "id": eid,
        "first_name": "Prénom",
        "last_name": "Nom",
        "team_id": None,
        "statut": "Non-Cadre",
        "is_forfait_jour": False,
        "contract_type": "CDI",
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


def _regle(label, *, enabled=True, mode="auto", conditions=None):
    return {
        "label": label,
        "enabled": enabled,
        "generation_mode": mode,
        "conditions": conditions
        if conditions is not None
        else {"exclure_cadres": True, "exclure_alternants": True, "exclure_forfait_jours": True},
        "company_bonus_types": None,
    }


def _rappels(*, bulletins, regles=(), saisies=(), avant_bulletin=True, salaries=(SAL_A,)):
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
            COMPANY_ID, 2026, 12, [_salarie(eid) for eid in salaries]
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
            regles=[_regle("Prime poste difficile", conditions={"employee_ids": [SAL_A]})],
            salaries=(SAL_A, SAL_B),
        )
        assert list(rappels) == [SAL_B]

    def test_le_nom_du_type_de_prime_compte_aussi(self):
        regle = {**_regle("Panier jour"), "company_bonus_types": {"libelle": "Indemnité poste"}}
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
