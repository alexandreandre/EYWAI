"""Nouveau contrat d'un salarié parti : règles pures (refus, ancienneté, écritures).

Cas de référence : une salariée en CDD du 19/01/2026 au 31/05/2026, départ
archivé, revenue le 01/09/2026 en CDD.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.employees.domain.nouveau_contrat import (
    ContratPrecedent,
    Demande,
    contrat_precedent,
    date_anciennete,
    ecritures,
    fiche_rangee,
    message_de_succes,
    premier_jour_possible,
    raison_du_refus,
    raison_indisponible,
)

pytestmark = pytest.mark.unit

FICHE = {
    "employment_status": "parti",
    "hire_date": "2026-01-19",
    "date_debut_execution": None,
    "contract_type": "CDD",
    "contract_end_date": "2026-05-31",
    "seniority_reference_date": "2026-01-19",
    "duree_hebdomadaire": "39.00",
    "job_title": "Opératrice polyvalente",
    "salaire_de_base": {"type": "mensuel", "valeur": 1964.73},
}
DEPART = {"id": "depart-1", "last_working_day": "2026-05-31"}
PRECEDENT = ContratPrecedent("CDD", date(2026, 1, 19), date(2026, 5, 31))


def _demande(**champs) -> Demande:
    base = {
        "date_debut": date(2026, 9, 1),
        "contract_type": "CDD",
        "date_fin": date(2026, 12, 18),
        "duree_hebdomadaire": 39.0,
        "salaire_mensuel": 2017.22,
        "job_title": "Opératrice polyvalente",
        "reprendre_anciennete": False,
    }
    base.update(champs)
    return Demande(**base)


def _refus(fiche=FICHE, demande=None, *, bulletin=True, bascule=None, effets_par_mois=False):
    fiche = dict(fiche)
    return raison_du_refus(
        fiche,
        contrat_precedent(fiche, DEPART),
        demande or _demande(),
        bulletin_du_dernier_mois=bulletin,
        rang_de_bascule=bascule,
        effets_par_mois=effets_par_mois,
    )


class TestContratPrecedent:
    def test_debut_d_entree_et_fin_du_depart(self):
        assert contrat_precedent(FICHE, DEPART) == PRECEDENT

    def test_sans_depart_la_fin_de_contrat_de_la_fiche(self):
        assert contrat_precedent(FICHE, None).fin == date(2026, 5, 31)

    def test_un_depart_anticipe_l_emporte_sur_la_fin_prevue(self):
        assert contrat_precedent(FICHE, {"last_working_day": "2026-04-30"}).fin == date(2026, 4, 30)

    def test_un_cdi_parti_sans_depart_n_a_pas_de_fin_connue(self):
        fiche = {**FICHE, "contract_type": "CDI", "contract_end_date": None}
        assert contrat_precedent(fiche, None) is None


class TestIndisponible:
    def test_un_salarie_parti(self):
        assert raison_indisponible(FICHE, PRECEDENT) is None

    @pytest.mark.parametrize("statut", ["sorti", "inactif"])
    def test_les_autres_statuts_de_depart(self, statut):
        assert raison_indisponible({**FICHE, "employment_status": statut}, PRECEDENT) is None

    def test_un_depart_pas_cloture(self):
        raison = raison_indisponible({**FICHE, "employment_status": "en_sortie"}, PRECEDENT)
        assert "Clôturez-le dans Départs" in raison

    def test_un_salarie_actif(self):
        raison = raison_indisponible({**FICHE, "employment_status": "actif"}, PRECEDENT)
        assert raison == "Un nouveau contrat se crée sur la fiche d'un salarié parti."

    def test_fin_inconnue(self):
        assert "fin du contrat précédent est inconnue" in raison_indisponible(FICHE, None)


class TestRefus:
    def test_le_cas_de_reference_passe(self):
        assert _refus() is None

    def test_le_premier_jour_possible(self):
        assert premier_jour_possible(PRECEDENT) == date(2026, 6, 1)
        # Le lendemain de la fin, même dans le mois : un bulletin par contrat [D3].
        assert premier_jour_possible(ContratPrecedent("CDD", date(2026, 1, 1), date(2026, 12, 15))) == date(2026, 12, 16)
        assert premier_jour_possible(ContratPrecedent("CDD", date(2026, 1, 1), date(2026, 12, 31))) == date(2027, 1, 1)

    def test_avant_la_fin_du_precedent(self):
        assert _refus(demande=_demande(date_debut=date(2026, 5, 31))) == (
            "Le nouveau contrat doit commencer après la fin du précédent (31/05/2026). "
            "Il peut commencer le 01/06/2026 au plus tôt."
        )

    @staticmethod
    def _le_meme_mois(debut: date, **options):
        fiche = {**FICHE, "contract_end_date": "2026-05-15"}
        return raison_du_refus(
            fiche,
            contrat_precedent(fiche, {"last_working_day": "2026-05-15"}),
            _demande(date_debut=debut),
            bulletin_du_dernier_mois=options.get("bulletin", True),
            rang_de_bascule=None,
            effets_par_mois=options.get("effets_par_mois", False),
        )

    def test_le_meme_mois_que_la_fin_du_precedent_passe(self):
        """Deux bulletins dans le mois, un par contrat (D3, retour d'Elsa du 28/10)."""
        assert self._le_meme_mois(date(2026, 5, 20)) is None

    def test_le_jour_de_la_fin_du_precedent_est_refuse(self):
        assert self._le_meme_mois(date(2026, 5, 15)) == (
            "Le nouveau contrat doit commencer après la fin du précédent (15/05/2026). "
            "Il peut commencer le 16/05/2026 au plus tôt."
        )

    def test_le_meme_mois_exige_le_bulletin_du_precedent(self):
        assert self._le_meme_mois(date(2026, 5, 20), bulletin=False) == (
            "Générez d'abord le bulletin de 05/2026, dernier mois du contrat précédent : "
            "il ne pourra plus l'être ensuite."
        )

    def test_le_meme_mois_refuse_un_bulletin_avec_cet_ou_modulation(self):
        """Le CET et la modulation se défont par mois : régénérer l'un des deux
        bulletins déferait ceux de l'autre."""
        assert self._le_meme_mois(date(2026, 5, 20), effets_par_mois=True) == (
            "Le bulletin de 05/2026 du contrat précédent porte du CET ou de la modulation, "
            "qui ne se partagent pas entre deux bulletins du même mois. Le nouveau contrat "
            "peut commencer le 01/06/2026 au plus tôt."
        )

    def test_cet_ou_modulation_ne_genent_pas_un_debut_le_mois_suivant(self):
        assert _refus(effets_par_mois=True) is None

    def test_le_lendemain_au_premier_du_mois_passe(self):
        assert _refus(demande=_demande(date_debut=date(2026, 6, 1))) is None

    def test_cdd_sans_fin(self):
        assert _refus(demande=_demande(date_fin=None)) == "Indiquez la date de fin du CDD."

    def test_cdi_avec_fin(self):
        assert _refus(demande=_demande(contract_type="CDI")) == "Un CDI n'a pas de date de fin."

    def test_cdi_sans_fin_passe(self):
        assert _refus(demande=_demande(contract_type="CDI", date_fin=None)) is None

    def test_fin_avant_debut(self):
        assert _refus(demande=_demande(date_fin=date(2026, 8, 31))) == (
            "La date de fin est avant la date de début."
        )

    def test_type_inconnu(self):
        assert _refus(demande=_demande(contract_type="Intérim")) == (
            "Type de contrat inconnu : « Intérim »."
        )

    @pytest.mark.parametrize("duree", [0, -1, 49])
    def test_duree_invalide(self, duree):
        assert "Durée hebdomadaire invalide" in _refus(demande=_demande(duree_hebdomadaire=duree))

    def test_salaire_absent(self):
        assert _refus(demande=_demande(salaire_mensuel=0)) == (
            "Indiquez le salaire de base mensuel du nouveau contrat."
        )

    def test_dernier_bulletin_du_precedent_manquant(self):
        assert _refus(bulletin=False) == (
            "Générez d'abord le bulletin de 05/2026, dernier mois du contrat précédent : "
            "il ne pourra plus l'être ensuite."
        )

    def test_dernier_mois_paye_par_l_ancien_logiciel(self):
        """Mai est antérieur à la bascule de reprise (août) : il appartient à l'ancien logiciel."""
        assert _refus(bulletin=False, bascule=2026 * 12 + 8) is None

    def test_un_salarie_actif_est_refuse(self):
        assert _refus(fiche={**FICHE, "employment_status": "actif"}) == (
            "Un nouveau contrat se crée sur la fiche d'un salarié parti."
        )


class TestAnciennete:
    def test_case_decochee_l_anciennete_part_du_nouveau_contrat(self):
        assert date_anciennete(FICHE, PRECEDENT, _demande()) == date(2026, 9, 1)

    def test_case_cochee_la_date_du_contrat_precedent_est_gardee(self):
        fiche = {**FICHE, "seniority_reference_date": "2025-03-01"}
        assert date_anciennete(fiche, PRECEDENT, _demande(reprendre_anciennete=True)) == date(2025, 3, 1)

    def test_case_cochee_sans_date_d_anciennete_le_debut_du_precedent(self):
        """La date d'entrée change : un champ vide retomberait sur le nouveau début."""
        fiche = {**FICHE, "seniority_reference_date": None}
        assert date_anciennete(fiche, PRECEDENT, _demande(reprendre_anciennete=True)) == date(2026, 1, 19)


class TestEcritures:
    def test_le_contrat_range(self):
        periode, _, _ = ecritures(FICHE, PRECEDENT, _demande())
        assert periode == {"contract_type": "CDD", "date_debut": "2026-01-19", "date_fin": "2026-05-31"}

    def test_la_fiche_porte_le_nouveau_contrat(self):
        _, fiche, _ = ecritures(FICHE, PRECEDENT, _demande())
        assert fiche == {
            "hire_date": "2026-09-01",
            "date_debut_execution": None,
            "date_conclusion_contrat": None,
            "contract_type": "CDD",
            "contract_end_date": "2026-12-18",
            "duree_hebdomadaire": 39.0,
            "is_temps_partiel": False,
            "job_title": "Opératrice polyvalente",
            "employment_status": "actif",
            "current_exit_id": None,
            "seniority_reference_date": "2026-09-01",
            "classification_conventionnelle": {"numero_contrat_dsn": "00001"},
        }

    def test_le_nouveau_contrat_prend_le_numero_dsn_suivant(self):
        """Comme Quadra (00000, 00001…) : deux contrats d'un salarié déclarés le
        même mois ont deux numéros (CT 40.009 CCH-12, D3.2). Le reste de la
        classification suit."""
        fiche = {**FICHE, "classification_conventionnelle": {"numero_contrat_dsn": "00004", "niveau_dsn": "720"}}
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande())
        assert nouvelle["classification_conventionnelle"] == {"numero_contrat_dsn": "00005", "niveau_dsn": "720"}

    def test_le_contrat_range_garde_son_numero_dsn(self):
        fiche = {**FICHE, "classification_conventionnelle": {"numero_contrat_dsn": "00004"}}
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande())
        assert fiche_rangee(fiche, nouvelle)["classification_conventionnelle"] == {"numero_contrat_dsn": "00004"}

    def test_le_motif_de_recours_suit_d_un_cdd_a_un_cdd(self):
        """Des CDD successifs pour le même besoin (saisonnier…) ; le motif se
        corrige sur la fiche."""
        fiche = {
            **FICHE,
            "classification_conventionnelle": {"motif_recours": "03"},
            "specificites_paie": {"dsn_reprise": {"motif_recours": "03", "pas_type": "01"}},
        }
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande())
        assert nouvelle["classification_conventionnelle"]["motif_recours"] == "03"
        assert "specificites_paie" not in nouvelle

    def test_le_motif_de_recours_ne_suit_pas_vers_un_cdi(self):
        fiche = {
            **FICHE,
            "classification_conventionnelle": {"motif_recours": "03"},
            "specificites_paie": {"dsn_reprise": {"motif_recours": "03", "pas_type": "01"}},
        }
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande(contract_type="CDI", date_fin=None))
        assert "motif_recours" not in nouvelle["classification_conventionnelle"]
        assert nouvelle["specificites_paie"] == {"dsn_reprise": {"pas_type": "01"}}

    def test_la_fin_reprise_du_contrat_precedent_ne_suit_pas(self):
        """La fin du nouveau contrat est sur la fiche ; celle de la reprise DSN
        décrivait le contrat rangé (CT 40.010 CCH-11)."""
        fiche = {**FICHE, "specificites_paie": {"dsn_reprise": {"date_fin_contrat": "31052026", "pas_type": "01"}}}
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande())
        assert nouvelle["specificites_paie"] == {"dsn_reprise": {"pas_type": "01"}}
        assert fiche_rangee(fiche, nouvelle)["specificites_paie"]["dsn_reprise"]["date_fin_contrat"] == "31052026"

    def test_le_debut_repris_du_contrat_precedent_ne_suit_pas(self):
        """Le nouveau contrat commence à sa date d'embauche ; le début repris
        du cabinet décrivait le contrat rangé (CT § 2.1.2.3.2)."""
        fiche = {**FICHE, "specificites_paie": {"dsn_reprise": {"date_debut_contrat": "2026-03-02", "pas_type": "01"}}}
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande())
        assert nouvelle["specificites_paie"] == {"dsn_reprise": {"pas_type": "01"}}
        assert fiche_rangee(fiche, nouvelle)["specificites_paie"]["dsn_reprise"]["date_debut_contrat"] == "2026-03-02"

    def test_temps_partiel_et_poste_vide(self):
        _, fiche, _ = ecritures(FICHE, PRECEDENT, _demande(duree_hebdomadaire=24, job_title="  "))
        assert fiche["is_temps_partiel"] is True
        assert fiche["job_title"] == "Opératrice polyvalente"

    def test_le_salaire_change_est_historise_au_debut(self):
        _, _, salaire = ecritures(FICHE, PRECEDENT, _demande())
        assert salaire == {
            "ancien_salaire": {"type": "mensuel", "valeur": 1964.73},
            "nouveau_salaire": {"type": "mensuel", "valeur": 2017.22},
            "motif": "Nouveau contrat du 01/09/2026",
            "effective_date": "2026-09-01",
        }

    def test_le_meme_salaire_n_ecrit_pas_d_historique(self):
        _, _, salaire = ecritures(FICHE, PRECEDENT, _demande(salaire_mensuel=1964.73))
        assert salaire is None

    def test_le_maintien_apprenti_du_contrat_precedent_ne_suit_pas(self):
        """Un apprenti « maintien 79 % » qui signe un nouveau contrat n'a plus le
        maintien : le régime et sa date d'effet étaient ceux du contrat rangé."""
        fiche = {
            **FICHE,
            "contract_type": "Apprentissage",
            "specificites_paie": {
                "maintien_regime_apprenti": True,
                "apprenti_date_effet": "2025-09-01",
                "mutuelle": {"adhesion": True},
            },
        }
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande(contract_type="Apprentissage", date_fin=date(2027, 8, 31)))
        assert nouvelle["specificites_paie"] == {
            "maintien_regime_apprenti": False,
            "apprenti_date_effet": None,
            "mutuelle": {"adhesion": True},
        }
        assert fiche["specificites_paie"]["maintien_regime_apprenti"] is True  # la fiche lue n'est pas modifiée

    def test_les_drapeaux_de_precarite_et_d_iccp_du_contrat_precedent_ne_suivent_pas(self):
        """Une exclusion de précarité (refus de CDI, rupture à l'initiative du
        salarié…) tient à un contrat : le suivant repart sans elle. Les drapeaux
        d'ICCP, que le moteur ne lit plus (une ICCP ne s'exclut pas), aussi."""
        fiche = {
            **FICHE,
            "specificites_paie": {
                "cdd_sans_precarite": True,
                "exclure_prime_precarite": True,
                "cdd_sans_iccp": True,
                "exclure_iccp": True,
                "mutuelle": {"adhesion": True},
            },
        }
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande())
        assert nouvelle["specificites_paie"] == {
            "cdd_sans_precarite": False,
            "exclure_prime_precarite": False,
            "cdd_sans_iccp": False,
            "exclure_iccp": False,
            "mutuelle": {"adhesion": True},
        }
        assert fiche["specificites_paie"]["cdd_sans_iccp"] is True  # la fiche lue n'est pas modifiée

    def test_le_brut_paye_avant_la_reprise_reste_au_contrat_range(self):
        """Base de la prime de précarité du contrat rangé, pas du suivant."""
        fiche = {**FICHE, "specificites_paie": {"brut_contrat_avant_reprise": 8241.69, "mutuelle": {"adhesion": True}}}
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande())
        assert nouvelle["specificites_paie"] == {
            "brut_contrat_avant_reprise": None, "mutuelle": {"adhesion": True},
        }

    def test_l_historique_et_la_note_de_nature_restent_au_contrat_range(self):
        """Renouvellements et passage en CDI (09/12/2026) : propres au contrat rangé."""
        historique = [{"evenement": "renouvellement", "rang": 1}]
        note = {"date": "2026-04-01", "anciens": {"S21.G00.41.004": "02"}}
        fiche = {
            **FICHE,
            "classification_conventionnelle": {"pcs": "676a", "nature_changement": note},
            "specificites_paie": {"historique_contrat": historique, "mutuelle": {"adhesion": True}},
        }
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande())
        assert nouvelle["specificites_paie"] == {"mutuelle": {"adhesion": True}}
        assert "nature_changement" not in nouvelle["classification_conventionnelle"]
        rangee = fiche_rangee(fiche, nouvelle)
        assert rangee["specificites_paie"]["historique_contrat"] == historique
        assert rangee["classification_conventionnelle"]["nature_changement"] == note

    def test_l_historique_retire_avec_un_drapeau_remis_a_zero(self):
        fiche = {
            **FICHE,
            "specificites_paie": {"historique_contrat": [], "cdd_sans_iccp": True},
        }
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande())
        assert "historique_contrat" not in nouvelle["specificites_paie"]
        assert nouvelle["specificites_paie"]["cdd_sans_iccp"] is False

    def test_sans_drapeau_d_alternance_les_specificites_ne_sont_pas_reecrites(self):
        fiche = {**FICHE, "specificites_paie": {"mutuelle": {"adhesion": True}}}
        _, nouvelle, _ = ecritures(fiche, PRECEDENT, _demande())
        assert "specificites_paie" not in nouvelle


def test_message_de_succes():
    assert message_de_succes(PRECEDENT, _demande()) == (
        "Nouveau contrat enregistré : CDD du 01/09/2026 au 18/12/2026. Le contrat "
        "précédent (CDD du 19/01/2026 au 31/05/2026) est dans les contrats passés. Le "
        "bulletin de 09/2026 peut être généré."
    )
    assert message_de_succes(PRECEDENT, _demande(contract_type="CDI", date_fin=None)).startswith(
        "Nouveau contrat enregistré : CDI à partir du 01/09/2026."
    )


def test_message_de_succes_d_un_mois_partage():
    """Le mois commun aura deux bulletins : le message le dit [D3]."""
    precedent = ContratPrecedent("CDD", date(2026, 1, 19), date(2026, 5, 15))
    assert message_de_succes(precedent, _demande(date_debut=date(2026, 5, 20))) == (
        "Nouveau contrat enregistré : CDD du 20/05/2026 au 18/12/2026. Le contrat "
        "précédent (CDD du 19/01/2026 au 15/05/2026) est dans les contrats passés. "
        "05/2026 aura deux bulletins : celui du contrat précédent (jusqu'au 15/05/2026), "
        "déjà généré, et celui du nouveau contrat (depuis le 20/05/2026), à générer."
    )
