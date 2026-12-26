"""La norme d'un signalement suit la date d'envoi (registre R-454).

« De la DSN à l'attestation employeur », § L (net-entreprises, v3.2) : « Seul un
signalement FCTU ancienne version est accepté par le dispositif DSN du 1er janvier
jusqu'à la mise en place de la nouvelle version ». En 2026, la P26V01 a ouvert le
21 janvier. Données inventées.
"""

from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from app.modules.dsn_export.application.builder import build_parsed_dsn_from_payroll
from app.modules.dsn_export.application.signalement_builder import construire_signalement
from app.modules.dsn_export.domain import norme
from app.modules.dsn_export.domain.fctu import fctu_depuis_mensuelle
from app.modules.dsn_export.domain.settings import ContactDeclaration, DsnSettings
from app.modules.dsn_export.domain.signalements import SignalementAFaire
from app.modules.dsn_export.domain.writer import encode_dsn_bytes

pytestmark = pytest.mark.unit

OUVERTURE = date(2027, 1, 20)

SOCIETE = {"siret": "12345678900015", "name": "SOCIETE TEST", "code_naf": "2562B",
           "address": {"rue": "1 RUE TEST", "code_postal": "75001", "ville": "PARIS"}}
SALARIE = {
    "id": "e1", "nir": "1640175123456", "last_name": "Testeur", "first_name": "Alix", "sexe": "M",
    "date_naissance": "1964-01-15", "lieu_naissance": "PARIS", "hire_date": "2010-01-01",
    "contract_type": "CDD", "contract_end_date": "2027-01-15", "statut": "Non-Cadre",
    "is_temps_partiel": True, "duree_hebdomadaire": 28, "matricule": "42", "idcc": "1486",
    "pcs": "389a", "job_title": "Technicien",
    "adresse": {"rue": "10 AVENUE TEST", "code_postal": "75010", "ville": "PARIS"},
    "specificites_paie": {"retraite_progressive": {
        "actif": True, "quotite": 0.8, "date_debut": "2026-10-01",
        "vieillesse_temps_plein": True, "complementaire_temps_plein": True}},
}
BULLETIN = {
    "salaire_brut": 2000.0, "synthese_net": {"net_imposable": 1600.0, "net_a_payer": 1500.0},
    "structure_cotisations": {"bloc_principales": [
        {"coti_id": "cet", "libelle": "CET", "base": 2000.0, "taux_salarial": 0.14,
         "montant_salarial": 2.8, "taux_patronal": 0.21, "montant_patronal": 4.2},
        {"coti_id": "surcotisation_vieillesse_plafonnee", "libelle": "Surcotisation", "base": 500.0,
         "taux_salarial": 0.069, "montant_salarial": 34.5}]},
}
REGLAGES = DsnSettings(contacts_declaration=[ContactDeclaration(
    nom="CONTACT PAIE", telephone="0400000000", email="paie@exemple.fr", code_destinataire="01")])


@pytest.fixture
def ouverte(monkeypatch):
    monkeypatch.setattr(norme, "OUVERTURE_P27V01", OUVERTURE)


@pytest.fixture
def non_publiee(monkeypatch):
    monkeypatch.setattr(norme, "OUVERTURE_P27V01", None)


# --- La règle -----------------------------------------------------------------


@pytest.mark.parametrize("envoi, attendue", [
    (date(2026, 12, 14), "P26V01"),
    (date(2027, 1, 5), "P26V01"),
    (date(2027, 1, 19), "P26V01"),
    (date(2027, 1, 20), "P27V01"),
    (date(2027, 6, 1), "P27V01"),
    (date(2028, 1, 5), "P27V01"),
])
def test_la_norme_suit_la_date_d_envoi(ouverte, envoi, attendue):
    assert norme.norme_du_signalement(envoi) == attendue


@pytest.mark.parametrize("envoi", [date(2026, 12, 14), date(2027, 1, 5), date(2027, 6, 1)])
def test_sans_date_d_ouverture_le_signalement_reste_en_p26(non_publiee, envoi):
    assert norme.norme_du_signalement(envoi) == "P26V01"


def test_sans_date_d_ouverture_un_avis_a_partir_du_1er_janvier(non_publiee):
    assert norme.avis_norme_du_signalement(date(2026, 12, 31)) is None
    avis = norme.avis_norme_du_signalement(date(2027, 1, 1))
    assert "P26V01" in avis and "P27V01" in avis and "date d'ouverture" in avis


def test_avec_la_date_d_ouverture_plus_d_avis_en_2027(ouverte):
    for envoi in (date(2027, 1, 5), date(2027, 1, 20), date(2027, 12, 31)):
        assert norme.avis_norme_du_signalement(envoi) is None


def test_en_2028_un_avis_tant_que_la_norme_suivante_n_est_pas_reportee(ouverte):
    assert "2028" in norme.avis_norme_du_signalement(date(2028, 1, 3))


def test_la_dsn_mensuelle_ne_depend_pas_de_la_date_d_ouverture(non_publiee):
    assert norme.norme_de_la_periode("2027-01") == "P27V01"
    assert norme.norme_de_la_periode("2026-12") == "P26V01"


# --- Arrêt (04) et reprise (05) -----------------------------------------------


def _signalement(nature, envoi, societe=SOCIETE):
    s = SignalementAFaire("e1", nature, "01", date(2027, 1, 4), date(2027, 1, 29), False,
                          date(2027, 1, 4), date(2027, 1, 9), date(2027, 1, 25) if nature == "05" else None)
    texte = construire_signalement(societe, SALARIE, s, settings=REGLAGES, essai=True, constitue_le=envoi)
    return dict(l.split(",", 1) for l in texte.strip().splitlines())


@pytest.mark.parametrize("nature", ["04", "05"])
def test_un_arret_et_une_reprise_suivent_la_date_d_envoi(ouverte, nature):
    avant, apres = _signalement(nature, date(2027, 1, 19)), _signalement(nature, date(2027, 1, 26))
    assert (avant["S10.G00.00.006"], apres["S10.G00.00.006"]) == ("'P26V01'", "'P27V01'")
    # Aucun code APE dans un 04 ou un 05, d'une norme à l'autre.
    for rubriques in (avant, apres):
        assert "S21.G00.06.003" not in rubriques and "S21.G00.11.002" not in rubriques
    a_part = ("S10.G00.00.006", "S20.G00.05.007")
    assert {k: v for k, v in avant.items() if k not in a_part} == {
        k: v for k, v in apres.items() if k not in a_part}


# --- Fin de contrat (07) ------------------------------------------------------


def _fctu(norme_du_fichier, fin="2027-01-15", societe=SOCIETE):
    dsn, _ = build_parsed_dsn_from_payroll(
        societe, [{"employee": {**SALARIE, "contract_end_date": fin}, "payslip_data": BULLETIN}], fin[:7],
        norme=norme_du_fichier,
    )
    texte = fctu_depuis_mensuelle(encode_dsn_bytes(dsn).decode("latin-1"),
                                  mois_solde=date.fromisoformat(fin), preavis={"S21.G00.63.001": "90"})
    valeurs = {}
    for ligne in texte.strip().splitlines():
        rubrique, valeur = ligne.split(",", 1)
        valeurs.setdefault(rubrique, []).append(valeur.strip("'"))
    return valeurs


def test_une_sortie_de_janvier_envoyee_avant_l_ouverture_est_entierement_en_p26():
    r = _fctu("P26V01")
    assert r["S10.G00.00.006"] == ["P26V01"]
    assert r["S21.G00.06.003"] == ["2562B"] and r["S21.G00.11.002"] == ["2562B"]
    assert "S21.G00.75.001" not in r
    assert "146" in r["S21.G00.81.001"] and "148" not in r["S21.G00.81.001"]


def test_une_sortie_de_janvier_envoyee_apres_l_ouverture_est_entierement_en_p27():
    r = _fctu("P27V01")
    assert r["S10.G00.00.006"] == ["P27V01"]
    assert "S21.G00.06.003" not in r and "S21.G00.11.002" not in r
    assert r["S21.G00.75.001"] == ["645"] and r["S21.G00.75.002"] == ["01012027"]
    assert "148" in r["S21.G00.81.001"] and "146" not in r["S21.G00.81.001"]
    # 40.044, 40.084 et 40.085 sont interdites dans un 07 (tableau des usages 2027.1.3).
    assert not {"S21.G00.40.044", "S21.G00.40.084", "S21.G00.40.085"} & set(r)


def test_une_sortie_de_decembre_envoyee_apres_l_ouverture_n_a_pas_de_bloc_75():
    """Fiche consigne n° 3394, cas 1 : un aménagement fini avant 2027 ne s'y déclare pas."""
    r = _fctu("P27V01", fin="2026-12-31")
    assert r["S10.G00.00.006"] == ["P27V01"]
    assert "S21.G00.06.003" not in r and "S21.G00.75.001" not in r


def test_le_code_naf_n_est_exige_que_par_la_p26():
    sans_naf = {**SOCIETE, "code_naf": ""}
    assert _fctu("P27V01", societe=sans_naf)["S10.G00.00.006"] == ["P27V01"]
    with pytest.raises(ValueError, match="NAF"):
        _fctu("P26V01", societe=sans_naf)


# --- Le service ---------------------------------------------------------------

MODULE = "app.modules.exports.application.signalements"


@pytest.fixture
def service():
    from app.modules.exports.application import signalements

    jours = [date(2027, 1, j).isoformat() for j in range(4, 30)]
    arret = {"employee_id": "e1", "type": "arret_maladie", "selected_days": jours, "subrogation_active": False,
             "arret_type": None, "created_at": "2027-01-04T09:00:00+00:00"}
    with patch(f"{MODULE}._arrets", return_value=[arret]), \
         patch(f"{MODULE}._envoyes", return_value=[]), \
         patch(f"{MODULE}._depuis", return_value=date(2026, 10, 1)), \
         patch(f"{MODULE}._effectif", return_value=20), \
         patch(f"{MODULE}._noms", return_value={"e1": "A. T.", "e2": "B. U."}), \
         patch(f"{MODULE}._sorties", return_value=[{"employee_id": "e2", "exit_type": "fin_cdd",
                                                     "last_working_day": "2027-01-15", "status": "validee"}]), \
         patch(f"{MODULE}._contrats", return_value=[]), \
         patch(f"{MODULE}._bulletins", return_value={("e2", 2027, 1)}), \
         patch(f"{MODULE}._essai", side_effect=lambda _c, essai: essai):
        yield signalements


@pytest.mark.parametrize("envoi, attendue", [(date(2027, 1, 18), "P26V01"), (date(2027, 1, 21), "P27V01")])
def test_la_fin_de_contrat_demande_la_dsn_du_mois_dans_la_norme_de_l_envoi(service, ouverte, envoi, attendue):
    mensuelle = ("S20.G00.05.001,'01'\r\nS21.G00.30.001,'1640175123456'\r\n"
                 "S21.G00.50.001,'31012027'\r\nS21.G00.62.001,'15012027'\r\n").encode("latin-1")
    with patch(f"{MODULE}.generate_dsn_file", return_value=mensuelle) as generation:
        service.apercu("c1", employee_id="e2", nature="07", debut="2027-01-15", aujourd_hui=envoi)
    assert generation.call_args.kwargs["norme"] == attendue


def test_la_liste_et_le_message_portent_l_avis_tant_que_la_date_manque(service, non_publiee):
    lignes = service.lister("c1", aujourd_hui=date(2027, 1, 18))["a_faire"]
    assert {l["nature"] for l in lignes} == {"04", "07"}
    assert all("P26V01" in l["avis"] for l in lignes)
    with patch(f"{MODULE}._fichier", return_value="S10.G00.00.001,'Martine Paie'\n"), \
         patch(f"{MODULE}.upload_export_file", return_value="exports/c1/x.dsn"), \
         patch(f"{MODULE}.create_signed_url", return_value="https://lien"), \
         patch(f"{MODULE}.commands.record_export_history", return_value="x1"):
        resultat = service.generer("c1", "u1", employee_id="e1", nature="04", debut="2027-01-04",
                                   essai=False, aujourd_hui=date(2027, 1, 18))
    assert resultat["message"].startswith("Déposez-le sur net-entreprises.fr avant le ")
    assert "P26V01" in resultat["message"]


def test_date_connue_la_liste_ne_porte_plus_d_avis_de_norme(service, ouverte):
    lignes = service.lister("c1", aujourd_hui=date(2027, 1, 18))["a_faire"]
    assert not any("P26V01" in (l.get("avis") or "") for l in lignes)


def test_l_avis_du_mois_precedent_reste_a_cote_de_celui_de_la_norme(service, non_publiee):
    (fin,) = [l for l in service.lister("c1", aujourd_hui=date(2027, 1, 15))["a_faire"] if l["nature"] == "07"]
    assert "DSN de 12/2026" in fin["avis"] and "P26V01" in fin["avis"]
