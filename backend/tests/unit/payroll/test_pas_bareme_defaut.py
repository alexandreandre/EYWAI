"""Un taux inconnu déclenche la grille par défaut, un taux nul reçu ne la déclenche pas.

Tant que la DGFiP n'a pas renvoyé de taux — un nouvel embauché avant le premier
compte rendu métier — l'employeur applique la grille. Prélever 0 % reviendrait à
décider à la place de l'administration.
"""

from datetime import date

from app.modules.payroll.engine.calcul_net import (
    CODE_TAUX_PAS_PERIME,
    _calculer_prelevement_a_la_source,
    _zone_pas,
    calculer_net_et_impot,
    taux_pas_neutre,
)
from tests.unit.payroll.fixtures.baremes_snapshot import baremes_snapshot
from tests.unit.payroll.helpers import build_test_contexte


class _Contexte:
    """Contexte minimal : seuls le bloc PAS, les barèmes et l'adresse comptent ici."""

    def __init__(self, bloc_pas, code_postal="79140", date_fin_periode=None):
        self.contrat = {"specificites_paie": {"prelevement_a_la_source": bloc_pas}}
        self.baremes = baremes_snapshot()
        self.entreprise = {
            "identification": {"adresse": {"code_postal": code_postal}}
        }
        self.is_alsace_moselle = False
        self.is_apprenti = False
        self.date_fin_periode = date_fin_periode


def _pas(bloc, net_imposable=2000.0, code_postal="79140", date_fin=None):
    return _calculer_prelevement_a_la_source(
        _Contexte(bloc, code_postal, date_fin), net_imposable
    )


def test_taux_inconnu_applique_la_grille():
    """2 000 € dépassent la dernière tranche de la fixture : 11 %."""
    assert _pas({}) == 220.0


def test_bloc_absent_applique_la_grille():
    assert _pas({"type_taux": "01"}) == 220.0


def test_taux_zero_recu_reste_a_zero():
    """Un 0 % transmis par la DGFiP est un taux, pas une absence de taux."""
    assert _pas({"taux": 0.0, "type_taux": "01"}) == 0.0


def test_taux_personnalise_ignore_la_grille():
    assert _pas({"taux": 5.0, "type_taux": "01"}) == 100.0


def test_un_taux_personnalise_perime_repasse_a_la_grille():
    """Un taux 01 dont la période a plus de deux mois sans nouvel envoi se périme
    (CGI 1671) : mai + 2 mois reste valable en juillet, se périme en août."""
    bloc = {"taux": 5.0, "type_taux": "01", "periode": "2026-05"}
    assert _pas(bloc, date_fin=date(2026, 7, 31)) == 100.0
    assert _pas(bloc, date_fin=date(2026, 8, 31)) == 220.0


def test_sans_periode_de_paie_le_taux_personnalise_reste_applique():
    """Sans période de paie lisible, on ne juge pas la péremption (compatibilité)."""
    assert _pas({"taux": 5.0, "type_taux": "01", "periode": "2026-01"}) == 100.0


def test_un_taux_personnalise_sans_periode_ne_se_perime_pas():
    """Un 01 transmis sans période (date d'envoi inconnue) reste appliqué."""
    assert _pas({"taux": 5.0, "type_taux": "01"}, date_fin=date(2026, 12, 31)) == 100.0


def test_un_taux_saisi_a_la_main_ne_se_perime_pas():
    """Saisi à la main (case « personnalisé »), sans type ni période : pas de date
    d'envoi, donc jamais périmé."""
    assert _pas({"taux": 5.0, "is_personnalise": True}, date_fin=date(2026, 12, 31)) == 100.0


class TestUnTauxPerimeSeDit:
    """Le mois où le taux se périme, le net bouge sans geste de personne : on le dit."""

    @staticmethod
    def _nets(bloc, mois):
        contexte = build_test_contexte()
        contexte.contrat["specificites_paie"]["prelevement_a_la_source"] = bloc
        contexte.entreprise = {"identification": {"adresse": {"code_postal": "79140"}}}
        contexte.baremes = {**contexte.baremes, "pas": baremes_snapshot()["pas"], "pas_historique": []}
        contexte.date_fin_periode = date(2026, mois, 28)
        contexte.alertes_baremes = []
        nets = calculer_net_et_impot(contexte, 2500.0, [], 500.0, [], 0.0)
        return nets, [a for a in contexte.alertes_baremes if a["code"] == CODE_TAUX_PAS_PERIME]

    def test_l_ancien_taux_et_la_grille_sont_ecrits(self):
        bloc = {"taux": 5.5, "type_taux": "01", "periode": "2026-05"}
        nets, alertes = self._nets(bloc, 8)
        assert nets["pas_a_la_grille"] is True
        assert nets["taux_pas_applique"] == 11.0
        assert len(alertes) == 1
        assert "(5,5 %) date de 05/2026" in alertes[0]["message"]
        assert "(11 %)" in alertes[0]["message"]

    def test_un_taux_encore_valable_ne_dit_rien(self):
        nets, alertes = self._nets({"taux": 5.5, "type_taux": "01", "periode": "2026-05"}, 7)
        assert nets["pas_a_la_grille"] is False
        assert alertes == []

    def test_sans_taux_recu_la_grille_sans_cette_alerte(self):
        nets, alertes = self._nets({}, 8)
        assert nets["pas_a_la_grille"] is True
        assert alertes == []


class TestTauxBareme:
    """Un taux de type barème est recalculé, jamais rejoué d'un mois sur l'autre.

    Le 13 n'est pas un taux du salarié : c'est le résultat de la grille appliquée
    à la paie d'un mois donné. Une DSN nous transmet celui de son mois ; le
    reprendre tel quel le mois suivant figerait un barème qui doit suivre la paie.
    """

    def test_le_taux_recu_en_dsn_ne_gele_pas_la_grille(self):
        """5,3 % venus d'un mois plus faible : 2 000 € doivent donner 11 %."""
        assert _pas({"taux": 5.3, "type_taux": "13"}) == 220.0

    def test_un_bareme_a_zero_ne_gele_pas_non_plus(self):
        """Le cas de juin 2026 : 0 % déclaré sous le seuil, la paie remonte ensuite."""
        assert _pas({"taux": 0.0, "type_taux": "13"}) == 220.0

    def test_sous_le_premier_seuil_le_bareme_ne_preleve_rien(self):
        assert _pas({"taux": 5.3, "type_taux": "13"}, net_imposable=1500.0) == 0.0

    def test_les_baremes_territoriaux_suivent_la_meme_regle(self):
        for code in ("23", "33", "17", "27", "37"):
            assert _pas({"taux": 5.3, "type_taux": code}) == 220.0

    def test_un_type_inconnu_reste_applique_tel_quel(self):
        """Prudence : un code hors nomenclature n'est pas présumé être un barème."""
        assert _pas({"taux": 5.0, "type_taux": "99"}) == 100.0


def test_grille_sous_le_premier_seuil_ne_preleve_rien():
    assert _pas({}, net_imposable=1500.0) == 0.0


class TestUnites:
    def test_le_bareme_est_rendu_en_pourcentage(self):
        """Le barème stocke des fractions ; le moteur raisonne en pourcentage."""
        assert taux_pas_neutre(baremes_snapshot()["pas"], 5000.0, "metropole") == 11.0

    def test_bareme_vide_ne_preleve_rien(self):
        assert taux_pas_neutre([], 2000.0) == 0.0


class TestZone:
    def test_metropole_par_defaut(self):
        assert _zone_pas(_Contexte({}, "79140")) == "metropole"

    def test_antilles_reunion(self):
        assert _zone_pas(_Contexte({}, "97200")) == "guadeloupe_reunion_martinique"

    def test_guyane_mayotte(self):
        assert _zone_pas(_Contexte({}, "97300")) == "guyane_mayotte"

    def test_alsace_moselle_reste_en_metropole(self):
        """L'Alsace-Moselle est une particularité d'assurance maladie, pas d'impôt."""
        ctx = _Contexte({}, "57000")
        ctx.is_alsace_moselle = True
        assert _zone_pas(ctx) == "metropole"

    def test_adresse_absente_retombe_sur_metropole(self):
        ctx = _Contexte({})
        ctx.entreprise = {}
        assert _zone_pas(ctx) == "metropole"
