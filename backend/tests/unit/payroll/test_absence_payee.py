"""ABS-PAYEE (appel du 03/12, Zone 404) : « Absence payée accordée par l'entreprise ».

Le décès d'un grand-parent n'ouvre aucun congé légal : le Code du travail ne
vise que l'enfant, le conjoint, le concubin, le partenaire de Pacs, le père, la
mère, le beau-père, la belle-mère, le frère et la sœur (L3142-1 4° et L3142-4
5°, lus sur code.travail.gouv.fr le 06/12/2026). Service-public F2278 (vérifié
le 13/02/2026) : « Autre membre de la famille : pas de jour de congé. Toutefois,
la convention collective ou un accord […] peut prévoir un congé […]. Par
exemple, 1 jour en cas de décès d'un grand-parent ». Faute de type, la RH avait
posé « décès d'un beau-parent », qui donne 3 jours légaux à tort.

Traitement retenu, le plus sûr :
- le jour est payé comme travaillé : retenue puis maintien du même montant,
  comme l'événement familial ; brut, net et cotisations inchangés, aux deux
  générateurs ;
- aucune suspension en DSN : le contrat n'est pas suspendu, le salaire est payé ;
- l'acquisition des congés n'est pas réduite : seuls le sans solde et
  l'absence non rémunérée la réduisent (L3141-5 ne vise pas cette absence, mais
  L3141-4 assimile un mois de quatre semaines de travail, et un jour payé comme
  travaillé ne doit rien coûter au salarié) ;
- le jour n'est pas une heure de travail effectif pour les heures
  supplémentaires (L3121-28 ; service-public F2391, vérifié le 08/06/2026 :
  « sauf dispositions conventionnelles ou usages […], les heures non effectuées
  […] ne sont pas assimilées à du temps de travail effectif pour le décompte
  des heures supplémentaires »). Seul le congé payé y entre (Cass. soc.
  10/09/2025, n° 23-14.455).
"""

from __future__ import annotations

from datetime import date
from typing import get_args

import pytest

from app.modules.absences.domain.cp_absences_non_assimilees import (
    jours_non_assimiles_des_demandes,
    jours_non_assimiles_du_planning,
)
from app.modules.absences.domain.enums import AbsenceType, type_calendrier_projete
from app.modules.absences.domain.recap_conges import (
    CLES_COLONNES,
    compter_jours_du_calendrier,
    jours_des_demandes,
)
from app.modules.absences.schemas.requests import (
    AbsenceRequestBulkCreate,
    AbsenceRequestCreate,
)
from app.modules.dsn_export.domain.evenements import suspensions_du_bulletin
from app.modules.payroll.application.analyzer import analyser_horaires_du_mois
from app.modules.payroll.engine.codes_des_lignes import code_de_ligne_de_gain
from app.shared.domain.absence_calendar import (
    ABSENCE_CALENDAR_TYPES,
    ABSENCE_TYPE_TO_CALENDAR_TYPE,
)
from app.shared.domain.dixieme_conges import calculer_base_dixieme
from tests.unit.payroll.profils_salaries import PROFILS, banc  # noqa: F401

pytestmark = pytest.mark.unit

TYPE = "absence_payee"
LIGNE_DU_JOUR = "Absence payée par l'entreprise du {:%d/%m/%y}"
LIGNE_DU_MAINTIEN = "Maintien de salaire (absence payée)"


# ------------------------------------------------------------- type et pose


def test_le_type_se_pose_au_calendrier_sous_son_nom():
    assert TYPE in get_args(AbsenceType)
    assert ABSENCE_TYPE_TO_CALENDAR_TYPE[TYPE] == TYPE
    assert type_calendrier_projete(TYPE) == TYPE
    assert TYPE in ABSENCE_CALENDAR_TYPES


def test_la_demande_se_pose_jour_par_jour_et_pour_plusieurs_salaries():
    demande = AbsenceRequestCreate(
        employee_id="salarie-1", type=TYPE, selected_days=[date(2026, 10, 5), date(2026, 10, 6)]
    )
    assert demande.type == TYPE
    groupe = AbsenceRequestBulkCreate(
        type=TYPE, employee_ids=["salarie-1", "salarie-2"], selected_days=[date(2026, 12, 24)]
    )
    assert groupe.employee_ids == ["salarie-1", "salarie-2"]


# ------------------------------------------------------- les deux générateurs


def _lignes(donnees: dict) -> list[dict]:
    """Toutes les lignes du brut d'un bulletin, où que le générateur les range."""
    lignes = []
    for cle in ("calcul_du_brut", "details_absences", "lignes_composants_brut", "details_brut"):
        lignes += [l for l in donnees.get(cle) or [] if isinstance(l, dict)]
    lignes += [l for l in (donnees.get("salaire_de_base") or {}).get("lignes") or [] if isinstance(l, dict)]
    return lignes


def _empreinte(donnees: dict) -> dict:
    """Ce qu'un jour payé comme travaillé ne doit pas changer, au centime."""
    cotisations = [
        (c.get("libelle"), c.get("base"), c.get("montant_salarial"), c.get("montant_patronal"))
        for c in (donnees.get("structure_cotisations") or {}).get("bloc_principales", []) or []
    ]
    synthese = donnees.get("synthese_net") or {}
    return {
        "brut": round(float(donnees.get("salaire_brut") or 0), 2),
        "net": round(float(donnees.get("net_a_payer") or 0), 2),
        "net_imposable": round(float(synthese.get("net_imposable") or 0), 2),
        "cotisations": cotisations,
    }


#: Lundi 05/10/2026 retypé au planning (heures prévues gardées), mardi 06 posé
#: par une demande validée (la projection l'écrit à 0 h).
JOURS = {5: TYPE, 6: {"type": TYPE, "heures_prevues": 0.0}}


@pytest.mark.parametrize("profil", PROFILS)
def test_le_jour_ne_retient_rien_et_se_lit_au_bulletin(banc, profil):  # noqa: F811
    travaille = banc.generer(profil)
    payee = banc.generer(profil, jours=JOURS)

    assert _empreinte(payee) == _empreinte(travaille)

    lignes = {str(l.get("libelle")): l for l in _lignes(payee)}
    jours = [lignes.get(LIGNE_DU_JOUR.format(date(2026, 10, j))) for j in (5, 6)]
    assert all(jours), sorted(lignes)
    maintien = lignes.get(LIGNE_DU_MAINTIEN)
    assert maintien, sorted(lignes)
    retenues = [l for l in _lignes(payee) if "(absence payée)" in str(l.get("libelle")) or l in jours]
    assert round(sum(float(l.get("perte") or 0) for l in retenues), 2) == maintien["gain"] > 0


@pytest.mark.parametrize("profil", ("heures", "forfait_jours"))
def test_aucune_suspension_en_dsn(banc, profil):  # noqa: F811
    payee = banc.generer(profil, jours=JOURS)
    assert suspensions_du_bulletin(payee) == []


def test_un_contrat_de_39_heures_garde_ses_heures_sup_du_contrat(banc):  # noqa: F811
    """La quote-part d'heures sup structurelles du jour est retirée puis maintenue."""
    fiche = {"duree_hebdomadaire": 39, "salaire_de_base": {"valeur": 2800.0}}
    travaille = banc.generer("heures", fiche_en_plus=fiche)
    payee = banc.generer("heures", fiche_en_plus=fiche, jours=JOURS)
    assert _empreinte(payee) == _empreinte(travaille)
    libelles = {str(l.get("libelle")) for l in _lignes(payee)}
    assert "Heures sup. du contrat non faites (absence payée)" in libelles


# ------------------------------------------------- heures sup et congés payés


def _semaine(type_lundi: str, heures_prevues_lundi: float):
    """Lundi 05/10/2026 non travaillé, mardi à vendredi pointés 9 h : 36 h faites."""
    prevu = [{"annee": 2026, "mois": 10, "jour": 5, "type": type_lundi, "heures_prevues": heures_prevues_lundi}]
    prevu += [
        {"annee": 2026, "mois": 10, "jour": j, "type": "travail", "heures_prevues": 7.0} for j in (6, 7, 8, 9)
    ]
    reel = [{"annee": 2026, "mois": 10, "jour": j, "type": "travail", "heures_faites": 9.0} for j in (6, 7, 8, 9)]
    return prevu, reel


@pytest.mark.parametrize("heures_prevues", [7.0, 0.0])
def test_le_jour_n_est_pas_du_travail_effectif_pour_les_heures_sup(heures_prevues):
    prevu, reel = _semaine(TYPE, heures_prevues)
    evenements = analyser_horaires_du_mois(prevu, reel, 35.0, 2026, 10, "T")
    hs = round(sum(e["heures"] for e in evenements if e["type"].startswith("travail_hs")), 2)
    assert hs == 1.0
    # Le jour atteint le bulletin, même posé à 0 h par une demande validée.
    assert [e["jour"] for e in evenements if e["type"] == TYPE] == [5]


def test_le_recapitulatif_des_conges_compte_le_jour_dans_sa_colonne():
    calendrier = {"periode": {"annee": 2026, "mois": 10}, "calendrier_prevu": [{"jour": 5, "type": TYPE}]}
    jours = compter_jours_du_calendrier(calendrier, date(2026, 10, 1), date(2026, 10, 31), demandes=jours_des_demandes([]))
    assert jours[TYPE] == 1.0
    assert TYPE in CLES_COLONNES


def test_l_acquisition_des_conges_n_est_pas_reduite():
    planning = [{"year": 2026, "month": 10, "planned_calendar": {"calendrier_prevu": [{"jour": 5, "type": TYPE}]}}]
    assert jours_non_assimiles_du_planning(planning) == frozenset()
    demandes = [{"type": TYPE, "status": "validated", "selected_days": ["2026-10-05"]}]
    assert jours_non_assimiles_des_demandes(demandes) == frozenset()


# ------------------------------------------------------ codes et dixième


@pytest.mark.parametrize(
    ("ligne", "code"),
    [
        ({"libelle": "Absence payée par l'entreprise du 05/10/26", "perte": 115.36}, "brut:absence_payee:05-10-26"),
        ({"libelle": "Heures sup. du contrat non faites (absence payée)", "perte": 12.0}, "brut:reduction_hs_absence_payee"),
        ({"libelle": "Maintien de salaire (absence payée)", "gain": 127.36}, "brut:maintien_absence_payee"),
    ],
)
def test_chaque_ligne_a_son_code(ligne, code):
    assert code_de_ligne_de_gain(ligne) == code


def test_le_dixieme_garde_le_salaire_du_jour_sans_alerte():
    lignes = [
        {"libelle": "Salaire de base", "gain": 2500.0},
        {"libelle": "Absence payée par l'entreprise du 05/10/26", "perte": 115.36},
        {"libelle": "Maintien de salaire (absence payée)", "gain": 115.36},
    ]
    base = calculer_base_dixieme(2500.0, lignes)
    assert base.base == 2500.0
    assert base.alertes == ()
