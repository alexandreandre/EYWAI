"""Mutuelle pendant un congé parental d'éducation total (L22, 28/11/2026).

Salariée A (LEWIS, métallurgie) : en novembre, mois entier de congé parental,
Martine retenait la mutuelle (58,03 €) et la CSG de sa part patronale : net de
−63,66 € sur un mois sans salaire. L'ancien logiciel n'en retenait plus.

CCN de la métallurgie, annexe 9, art. 9.2.b (Légifrance KALIARTI000046315266,
ouvert le 28/11/2026) : les garanties d'un salarié en suspension non indemnisée
(« congé parental d'éducation total » cité) « sont maintenues […] pendant le mois
au cours duquel intervient cette suspension et le mois civil suivant, dès lors
qu'il y aura eu paiement de la cotisation pour le mois en cours. De fait, aucune
cotisation n'est due pour le mois civil suivant. » Au-delà, l'assureur prélève
directement le salarié qui veut rester affilié : rien au bulletin.

Donc : mois du début dû ; à partir du mois civil suivant, mois entier sans aucun
jour payé, aucune ligne de mutuelle, ni CSG ni forfait social sur la part
patronale ; mois partiel (retour) inchangé. Hors métallurgie, Martine n'a pas de
règle : la mutuelle reste, le bulletin le signale.

Aux deux générateurs (heures, forfait jours), par le vrai aiguillage.
"""

from __future__ import annotations

import calendar
from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.payroll.documents import payslip_generator as pg
from app.modules.payroll.documents import payslip_generator_forfait as pgf
from app.modules.payroll.engine.conge_parental import (
    ATTRIBUT_MUTUELLE_SUSPENDUE,
    CODE_MUTUELLE_DU_MOIS_DE_DEBUT,
    CODE_MUTUELLE_SANS_REMUNERATION,
    CODE_MUTUELLE_SUSPENDUE,
    suspension_de_tout_le_mois,
    poser_la_mutuelle_du_conge_parental,
)
from app.shared.domain.conge_parental import SOUS_TYPE_CONGE_PARENTAL
from tests.unit.payroll.profils_salaries import ANNEE, DEUX_GENERATEURS, MOIS, alertes, banc  # noqa: F401

pytestmark = pytest.mark.unit

MUTUELLE = {"adhesion": True, "libelle": "Mutuelle fictive", "montant_salarial": 30.0, "montant_patronal": 40.0}
DEPUIS_JUILLET = {"debut": "2026-07-01", "fin": "2027-06-30"}
DEPUIS_LE_PREMIER = {"debut": f"{ANNEE}-{MOIS:02d}-01", "fin": "2027-06-30"}


def _jours(annee: int, mois: int, periode: dict, premiers: int = 1, derniers: int | None = None) -> dict:
    fin = derniers or calendar.monthrange(annee, mois)[1]
    return {
        j: {"type": "absence_non_remuneree", "motif_absence": SOUS_TYPE_CONGE_PARENTAL, "periode_absence": periode}
        for j in range(premiers, fin + 1)
        if date(annee, mois, j).weekday() < 5
    }


def _voisins(periode: dict) -> dict:
    """Les mois voisins du congé (période décalée du forfait jours)."""
    voisins = {}
    for m in (MOIS - 1, MOIS + 1):
        debut_mois = date(ANNEE, m, 1).isoformat()
        if periode["debut"] <= debut_mois:
            voisins[(ANNEE, m)] = _jours(ANNEE, m, periode)
        elif periode["debut"][:7] == debut_mois[:7]:
            voisins[(ANNEE, m)] = _jours(ANNEE, m, periode, int(periode["debut"][8:]))
    return voisins


@pytest.fixture
def convention(monkeypatch):
    """La convention du bulletin (le banc n'en pose aucune)."""

    def poser(idcc: str) -> None:
        payload = {"idcc": idcc, "libelle": f"Convention {idcc}"}
        monkeypatch.setattr(pg, "build_convention_collective_payload", lambda *_a, **_k: dict(payload))
        monkeypatch.setattr(pgf, "build_convention_collective_payload", lambda *_a, **_k: dict(payload))

    return poser


def _generer(banc, profil, jours, voisins=None, mutuelle=True):  # noqa: F811
    specificites = {"prelevement_a_la_source": {"taux": 0.0, "is_personnalise": True}}
    if mutuelle:
        specificites["mutuelle"] = dict(MUTUELLE)
    return banc.generer(
        profil, jours=jours, jours_des_mois_voisins=voisins, fiche_en_plus={"specificites_paie": specificites}
    )


def _cotisations(donnees: dict) -> list[dict]:
    s = donnees.get("structure_cotisations") or {}
    lignes = [
        l
        for bloc in ("bloc_principales", "bloc_allegements", "bloc_csg_non_deductible")
        for l in (s.get(bloc) or [])
        if isinstance(l, dict)
    ]
    lignes += [l for l in ((s.get("bloc_autres_contributions") or {}).get("lignes") or []) if isinstance(l, dict)]
    return lignes


def _mutuelle(donnees: dict) -> list[dict]:
    return [l for l in _cotisations(donnees) if l.get("coti_id") == "mutuelle"]


def _montant(donnees: dict, coti_id: str) -> float:
    return round(
        sum(
            float(l.get("montant_salarial") or 0) + float(l.get("montant_patronal") or 0)
            for l in _cotisations(donnees)
            if l.get("coti_id") == coti_id
        ),
        2,
    )


def _messages(donnees: dict, code: str) -> list[dict]:
    return [a for a in donnees.get("alertes_baremes") or [] if isinstance(a, dict) and a.get("code") == code]


# --- Bout en bout, aux deux générateurs ---------------------------------------------------------


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_metallurgie_mois_entier_apres_le_debut_aucune_mutuelle_net_nul(banc, convention, profil):  # noqa: F811
    convention("3248")
    donnees = _generer(banc, profil, _jours(ANNEE, MOIS, DEPUIS_JUILLET), _voisins(DEPUIS_JUILLET))

    assert _mutuelle(donnees) == []
    assert _montant(donnees, "forfait_social") == 0.0
    assert _montant(donnees, "csg_deductible") == 0.0
    assert _montant(donnees, "csg_non_deductible") == 0.0
    assert float(donnees.get("salaire_brut") or 0) == pytest.approx(0.0, abs=0.01)
    assert float(donnees.get("net_a_payer") or 0) == pytest.approx(0.0, abs=0.01)
    assert float((donnees.get("synthese_net") or {}).get("net_imposable") or 0) == pytest.approx(0.0, abs=0.01)
    (mention,) = _messages(donnees, CODE_MUTUELLE_SUSPENDUE)
    assert mention["severity"] == "info"
    assert "01/07/2026" in mention["message"] and "annexe 9, art. 9.2.b" in mention["message"]
    assert CODE_MUTUELLE_SANS_REMUNERATION not in alertes(donnees)


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_metallurgie_mois_du_debut_entier_mutuelle_due(banc, convention, profil):  # noqa: F811
    convention("3248")
    donnees = _generer(banc, profil, _jours(ANNEE, MOIS, DEPUIS_LE_PREMIER), _voisins(DEPUIS_LE_PREMIER))

    (ligne,) = _mutuelle(donnees)
    assert (ligne["montant_salarial"], ligne["montant_patronal"]) == (30.0, 40.0)
    # La part patronale reste soumise à la CSG et au forfait social (12 salariés).
    assert _montant(donnees, "forfait_social") == pytest.approx(3.20, abs=0.001)
    assert _montant(donnees, "csg_deductible") > 0
    assert CODE_MUTUELLE_SUSPENDUE not in alertes(donnees)
    if profil == "heures":
        (mention,) = _messages(donnees, CODE_MUTUELLE_DU_MOIS_DE_DEBUT)
        assert mention["severity"] == "info"
    else:
        # Forfait jours : la période (21/09 au 25/10) porte des jours travaillés de septembre,
        # le mois n'est pas sans rémunération ; la mutuelle, due, se retient sans mention.
        assert _messages(donnees, CODE_MUTUELLE_DU_MOIS_DE_DEBUT) == []


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_metallurgie_mois_partiel_mutuelle_inchangee_sans_mention(banc, convention, profil):  # noqa: F811
    convention("3248")
    periode = {"debut": f"{ANNEE}-{MOIS:02d}-12", "fin": f"{ANNEE}-{MOIS:02d}-23"}
    partiel = _generer(banc, profil, _jours(ANNEE, MOIS, periode, 12, 23))

    (ligne,) = _mutuelle(partiel)
    assert (ligne["montant_salarial"], ligne["montant_patronal"]) == (30.0, 40.0)
    assert not any("conge_parental_mutuelle" in c for c in alertes(partiel))


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_metallurgie_jour_repasse_en_travail_mutuelle_gardee(banc, convention, profil):  # noqa: F811
    """Un jour du mois repassé en travail au planning : le mois n'est pas entièrement suspendu."""
    convention("3248")
    jours = _jours(ANNEE, MOIS, DEPUIS_JUILLET)
    premier_ouvre = min(jours)
    jours[premier_ouvre] = "travail"
    donnees = _generer(banc, profil, jours, _voisins(DEPUIS_JUILLET))

    assert len(_mutuelle(donnees)) == 1
    assert CODE_MUTUELLE_SUSPENDUE not in alertes(donnees)


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_hors_metallurgie_mutuelle_retenue_et_signalee(banc, convention, profil):  # noqa: F811
    convention("1486")
    donnees = _generer(banc, profil, _jours(ANNEE, MOIS, DEPUIS_JUILLET), _voisins(DEPUIS_JUILLET))

    (ligne,) = _mutuelle(donnees)
    assert (ligne["montant_salarial"], ligne["montant_patronal"]) == (30.0, 40.0)
    (alerte,) = _messages(donnees, CODE_MUTUELLE_SANS_REMUNERATION)
    assert alerte["severity"] == "warning"
    assert alerte["message"] == (
        "Congé parental : mutuelle retenue alors qu'aucune rémunération n'est versée ; vérifiez le contrat."
    )


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_sans_mutuelle_a_la_fiche_rien_a_dire(banc, convention, profil):  # noqa: F811
    convention("3248")
    donnees = _generer(banc, profil, _jours(ANNEE, MOIS, DEPUIS_JUILLET), _voisins(DEPUIS_JUILLET), mutuelle=False)

    assert _mutuelle(donnees) == []
    assert not any("conge_parental_mutuelle" in c for c in alertes(donnees))
    assert float(donnees.get("net_a_payer") or 0) == pytest.approx(0.0, abs=0.01)


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_sans_solde_au_planning_sans_demande_inchange(banc, convention, profil):  # noqa: F811
    """Sans demande validée, le sans solde n'a pas de bornes : la mutuelle reste retenue
    (le sans solde saisi par une demande : test_suspension_non_indemnisee_mutuelle.py)."""
    convention("3248")
    jours = {
        j: "absence_non_remuneree"
        for j in range(1, calendar.monthrange(ANNEE, MOIS)[1] + 1)
        if date(ANNEE, MOIS, j).weekday() < 5
    }
    donnees = _generer(banc, profil, jours)

    assert len(_mutuelle(donnees)) == 1
    assert not any("conge_parental_mutuelle" in c for c in alertes(donnees))


# --- La décision seule ----------------------------------------------------------------------------


def _jour(iso: str, periode: dict | None) -> dict:
    jour = {"date_complete": iso, "type": "absence_non_remuneree", "motif_absence": SOUS_TYPE_CONGE_PARENTAL}
    if periode:
        jour["periode_absence"] = periode
    return jour


OCTOBRE = (date(2026, 10, 1), date(2026, 10, 31))


def _octobre(periode: dict | None, sauf: tuple[int, ...] = ()) -> list[dict]:
    """Tous les jours ouvrés d'octobre en congé parental, sauf ceux donnés."""
    return [
        _jour(date(2026, 10, j).isoformat(), periode)
        for j in range(1, 32)
        if date(2026, 10, j).weekday() < 5 and j not in sauf
    ]


def _ctx(idcc="3248", ratio=0.0, adhesion=True):
    return SimpleNamespace(
        contrat={
            "remuneration": {"convention_collective": {"idcc": idcc}},
            "specificites_paie": {"mutuelle": {"adhesion": adhesion}},
        },
        ratio_plafond_ss=ratio,
        alertes_baremes=[],
    )


@pytest.mark.parametrize(
    ("debut", "attendu"),
    (
        ("2026-09-30", True),  # mois civil suivant le début : rien de dû
        ("2026-07-01", True),  # au-delà : rien au bulletin
        ("2026-10-01", False),  # mois du début : dû
    ),
)
def test_decision_metallurgie(debut, attendu):
    ctx = _ctx()
    periode = {"debut": debut, "fin": "2027-06-30"}
    poser_la_mutuelle_du_conge_parental(ctx, _octobre(periode), 2026, 10, *OCTOBRE)
    assert (getattr(ctx, ATTRIBUT_MUTUELLE_SUSPENDUE) is not None) is attendu
    codes = [a["code"] for a in ctx.alertes_baremes]
    assert codes == [CODE_MUTUELLE_SUSPENDUE if attendu else CODE_MUTUELLE_DU_MOIS_DE_DEBUT]


def test_decision_idcc_avec_zeros_et_retour_dans_le_mois():
    ctx = _ctx(idcc="03248")
    # Fin du congé le 20/10 : le mois n'est pas couvert, la mutuelle reste.
    poser_la_mutuelle_du_conge_parental(
        ctx, _octobre({"debut": "2026-07-01", "fin": "2026-10-20"}), 2026, 10, *OCTOBRE
    )
    assert getattr(ctx, ATTRIBUT_MUTUELLE_SUSPENDUE) is None
    assert ctx.alertes_baremes == []


def test_decision_un_jour_ouvre_sans_evenement_garde_la_mutuelle():
    """Aux heures, un jour travaillé n'est pas au calendrier des événements : il manque."""
    ctx = _ctx()
    poser_la_mutuelle_du_conge_parental(ctx, _octobre(DEPUIS_JUILLET, sauf=(1,)), 2026, 10, *OCTOBRE)
    assert getattr(ctx, ATTRIBUT_MUTUELLE_SUSPENDUE) is None
    assert ctx.alertes_baremes == []


def test_decision_un_jour_travaille_ou_en_conge_paye_de_la_periode_garde_la_mutuelle():
    """Au forfait jours, le plafond ne lit pas le planning : les événements le disent."""
    for jour_paye in (
        {"date_complete": "2026-10-01", "type": "travail_base", "heures": 1.0},
        {"date_complete": "2026-10-02", "type": "conge_paye", "heures": 7.0},
        {"date_complete": "2026-10-02", "type": "arret_maladie", "heures": 0.0},
    ):
        ctx = _ctx()
        cal = _octobre(DEPUIS_JUILLET, sauf=(int(jour_paye["date_complete"][-2:]),)) + [jour_paye]
        poser_la_mutuelle_du_conge_parental(ctx, cal, 2026, 10, *OCTOBRE)
        assert getattr(ctx, ATTRIBUT_MUTUELLE_SUSPENDUE) is None, jour_paye
    # Hors de la période (fenêtre étendue) ou un week-end : sans effet.
    ctx = _ctx()
    cal = _octobre(DEPUIS_JUILLET) + [
        {"date_complete": "2026-11-02", "type": "travail_base", "heures": 7.0},
        {"date_complete": "2026-10-03", "type": "weekend", "heures": 0.0},
    ]
    poser_la_mutuelle_du_conge_parental(ctx, cal, 2026, 10, *OCTOBRE)
    assert getattr(ctx, ATTRIBUT_MUTUELLE_SUSPENDUE) is not None


def test_decision_sans_bornes_rien():
    assert suspension_de_tout_le_mois(None, [_jour("2026-10-05", None)], 2026, 10) is None
    assert suspension_de_tout_le_mois(None, [], 2026, 10) is None


def test_decision_reposee_a_chaque_bulletin():
    """Le contexte d'un bulletin précédent ne déteint pas : la décision est remise à zéro."""
    ctx = _ctx()
    setattr(ctx, ATTRIBUT_MUTUELLE_SUSPENDUE, (date(2026, 7, 1), date(2027, 6, 30)))
    poser_la_mutuelle_du_conge_parental(ctx, [], 2026, 10, *OCTOBRE)
    assert getattr(ctx, ATTRIBUT_MUTUELLE_SUSPENDUE) is None
