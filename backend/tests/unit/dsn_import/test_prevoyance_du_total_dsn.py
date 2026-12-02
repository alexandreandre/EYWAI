"""Le taux de prévoyance tiré du montant que la DSN déclare (02/12/2026).

Essai du premier bulletin sur une copie de LEWIS : les non-cadres n'avaient aucun taux
(la paie prenait un taux par défaut, 0,465 % au lieu de 0,73 % de chaque côté) ; le
cadre avait tout le total en part salariale et 1,5 % patronal en plus.
"""

from app.modules.dsn_import.domain.model import ContratBlock, VersementBlock
from app.modules.dsn_import.domain.psc import (
    PscCotisationAmounts,
    _base_de_cotisation,
    _build_prevoyance_lignes,
)


def _total(montant: float) -> PscCotisationAmounts:
    # Le parseur range le total déclaré (bloc 81, code 059) en part salariale.
    return PscCotisationAmounts(montant_salarial=montant, montant_patronal=0.0, base=0.0, code="059")


def test_non_cadre_le_total_donne_le_taux_partage_a_parts_egales():
    # LEWIS, septembre : 27,98 € pour une base soumise de 1 916,60 € ; fiche : 0,7297 %.
    (ligne,) = _build_prevoyance_lignes(_total(27.98), "Non-Cadre", 1916.60)
    assert (ligne["salarial"], ligne["patronal"]) == (0.007299, 0.007299)
    assert ligne["base"] == "brut"


def test_cadre_le_total_n_est_pas_paye_deux_fois():
    # 83,48 € pour 6 250 € : tranches 1 et 2 du contrat de LEWIS (44,86 + 38,62).
    (ligne,) = _build_prevoyance_lignes(_total(83.48), "Cadre", 6250.0)
    # Chaque part arrondie au centime, comme le bulletin : 41,74 + 41,74.
    assert round(ligne["salarial"] * 6250.0, 2) + round(ligne["patronal"] * 6250.0, 2) == 83.48
    assert ligne["patronal"] < 0.015


def test_une_repartition_declaree_est_gardee():
    montants = PscCotisationAmounts(montant_salarial=10.0, montant_patronal=30.0, base=0.0, code="059")
    (ligne,) = _build_prevoyance_lignes(montants, "Non-Cadre", 2000.0)
    assert (ligne["salarial"], ligne["patronal"]) == (0.005, 0.015)


def test_la_base_est_la_base_brute_soumise_pas_le_brut_avec_l_activite_partielle():
    versement = VersementBlock()
    versement.rubriques["bases"] = {"02": 1916.60, "03": 1916.60}
    contrat = ContratBlock(versements=[versement])
    assert _base_de_cotisation(contrat) == 1916.60


def _salarie_mutuelle(total: float, organisme: str = "GAN") -> dict:
    pat = round(total / 2, 2)
    return {
        "item_type": "employee",
        "source_ref": "emp:12345678900011:x",
        "mapped_payload": {"specificites_paie": {"mutuelle": {
            "dsn": {"code_organisme": organisme},
            "lignes_specifiques": [{"montant_salarial": round(total - pat, 2), "montant_patronal": pat, "repartition_estimee": True}],
        }}},
    }


def test_la_moitie_de_la_formule_de_base_de_la_societe_va_a_l_employeur():
    """Comitech, bulletins réels : isolé 58,47 € partagé (29,23 / 29,24), famille
    156,59 € → 127,36 € salarié et 29,23 € employeur. CSS L911-7, III."""
    from app.modules.dsn_import.application.mapping import partager_la_mutuelle_dans_la_societe

    items = [_salarie_mutuelle(58.47), _salarie_mutuelle(156.59), _salarie_mutuelle(30.0, organisme="AUTRE")]
    partager_la_mutuelle_dans_la_societe(items)
    parts = [
        (l["montant_salarial"], l["montant_patronal"])
        for it in items
        for l in it["mapped_payload"]["specificites_paie"]["mutuelle"]["lignes_specifiques"]
    ]
    assert parts == [(29.23, 29.24), (127.35, 29.24), (15.0, 15.0)]


def test_un_mois_de_regularisation_ne_donne_pas_le_taux():
    from app.modules.dsn_import.domain.model import CotisationIndividuelleBlock
    from app.modules.dsn_import.domain.psc import a_des_cotisations_psc

    def mois(montant: float) -> ContratBlock:
        versement = VersementBlock()
        versement.rubriques["bases"] = {"03": 2000.0}
        versement.cotisations_individuelles.append(
            CotisationIndividuelleBlock(code="059", montant_salarial=montant, identifiant_affiliation="1")
        )
        return ContratBlock(versements=[versement])

    assert a_des_cotisations_psc(mois(29.20)) is True
    assert a_des_cotisations_psc(mois(-10.70)) is False
