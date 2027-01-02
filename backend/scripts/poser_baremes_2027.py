"""Pose en base les barèmes de paie de 2027 (`payroll_config`).

Usage, depuis backend/, PYTHONPATH=. :
    python scripts/poser_baremes_2027.py            simulation, n'écrit rien
    python scripts/poser_baremes_2027.py --ecrire   écrit une nouvelle version de chaque barème

Chaque barème modifié reçoit une nouvelle version ; l'ancienne reste en base, désactivée
(retour arrière : la réactiver). Une valeur déjà à jour n'est pas réécrite : le script se
relance sans risque, avant ou après la synchronisation mensuelle.

Refusé sans la ligne `baremes_figes_2026` (`figer_baremes.py`) : sans elle, un bulletin de
2026 refait ensuite prendrait les taux de 2027.

Textes, tous ouverts le 01/01/2027 :
- maladie et réduction générale : décret n° 2026-1364 du 30/12/2026 ;
- plafond de la Sécurité sociale : arrêté du 18/11/2026 ;
- saisies sur salaire : décret n° 2026-1240 du 22/12/2026 ;
- intérêt légal : arrêté du 17/12/2026 ;
- impôt à la source : loi n° 2026-1330 du 30/12/2026, art. 2, à partir du 01/03/2027 ;
- avantages en nature, frais professionnels : pages de l'Urssaf au 01/01/2027.

Le catalogue des primes n'a pas d'année, mais il passe ici aussi : la synchronisation du
01/01/2027, lancée depuis une branche ancienne, a effacé une prime du catalogue
(« Indemnités complémentaires de prévoyance », ajoutée le 26/12/2026). Le script remet
les primes du code absentes de la base, sans toucher aux autres.

Pas posés ici : la CSG des arrêts (datée dans le code), les plafonds d'indemnités
journalières (déduits par le moteur), les petits déplacements et le barème kilométrique
(pas encore publiés), le taux d'accident du travail de chaque société (notifié).
"""
from __future__ import annotations

import copy
import json
import sys
from typing import Any, Callable

from scraping.primes.primes import CATALOGUE

URSSAF = "https://www.urssaf.fr/accueil/outils-documentation/taux-baremes/"
JO = "https://www.legifrance.gouv.fr/jorf/id/"

TAUX_PAS = [0, 0.005, 0.013, 0.021, 0.029, 0.035, 0.041, 0.053, 0.075, 0.099, 0.119, 0.138,
            0.158, 0.179, 0.2, 0.24, 0.28, 0.33, 0.38, 0.43]
#: Bornes hautes mensuelles ; la dernière tranche (43 %) n'en a pas.
BORNES_PAS = {
    "guadeloupe_reunion_martinique": [1916, 2033, 2239, 2445, 2700, 2847, 2944, 3240, 4006, 5126,
                                      5822, 6744, 8081, 8982, 10209, 14040, 18655, 28471, 62233],
    "guyane_mayotte": [2052, 2218, 2473, 2788, 2895, 2994, 3093, 3436, 4741, 6137,
                       6921, 8031, 8834, 9788, 11360, 15282, 19438, 31153, 65757],
    "metropole": [1671, 1735, 1847, 1970, 2105, 2218, 2366, 2798, 3204, 3650,
                  4107, 4793, 5748, 7192, 8982, 12468, 16887, 26508, 56780],
}
DEBUT_GRILLE_PAS = "2027-03-01"

#: Rémunération mensuelle maximale, une pièce, par pièce principale.
LOGEMENT = [
    (2037.50, 81.10, 43.30), (2444.99, 94.60, 60.70), (2852.49, 108.00, 81.10),
    (3667.49, 121.40, 101.20), (4482.49, 148.90, 128.20), (5297.49, 175.50, 155.00),
    (6112.49, 202.80, 188.90), (6112.50, 229.40, 215.90),
]
#: Grand déplacement en métropole : repas, Paris et petite couronne, autres départements.
GRAND_DEPLACEMENT = {
    "pour les 3 premiers mois": (21.80, 77.90, 57.80),
    "au-delà du 3emois": (18.50, 66.20, 49.10),
    "au-delà du 24emois": (15.30, 54.50, 40.50),
}


def smic(b: dict) -> dict:
    """Même SMIC qu'au 01/12/2026 : l'année seule, sans palier au 01/01/2027."""
    b["annee"] = 2027
    return b


def pss(b: dict) -> dict:
    b.update(annuel=48900, trimestriel=12225, mensuel=4075, quinzaine=2038,
             hebdomadaire=940, journalier=224, horaire=30)
    return b


def reduction_generale(b: dict) -> dict:
    """Le SMIC de référence reste celui du 01/01/2026 (12,02 €)."""
    b["annee"] = 2027
    b["tdelta"] = {**b["tdelta"], "fnal_moins_50": 0.3778, "fnal_50_et_plus": 0.3818}
    b["smic_reference_horaire"] = 12.02
    return b


def cotisations(b: dict) -> dict:
    lignes = [c for c in b["cotisations"] if c.get("id") == "securite_sociale_maladie"]
    if len(lignes) != 1:
        raise SystemExit("cotisations : la ligne maladie n'est pas unique, rien n'est écrit.")
    lignes[0].update(patronal_plein=0.1293, patronal_reduit=0.0693)
    return b


def quotite_saisissable(b: dict) -> dict:
    bornes = [4600, 8960, 13330, 17670, 22020, 26470, None]
    fractions = [t["fraction"] for t in b["par_annee"]["2026"]["tranches"]]
    if len(fractions) != len(bornes):
        raise SystemExit("quotite_saisissable : tranches de 2026 inattendues, rien n'est écrit.")
    b["par_annee"]["2027"] = {
        "tranches": [
            {"fraction": f, "jusqu_a_annuel": borne} for f, borne in zip(fractions, bornes)
        ],
        "majoration_annuelle_par_personne_a_charge": 1790,
    }
    return b


def taux_interet_legal(b: dict) -> dict:
    b.update(
        semestre="2027-S1",
        taux_annuel=0.0333,
        source="Taux légal 1er semestre 2027, autres cas (créancier professionnel) : "
        "arrêté du 17/12/2026, service-public.gouv.fr F783, lu le 01/01/2027",
    )
    return b


def avantages_en_nature(b: dict) -> dict:
    b.update(
        repas=5.60,
        titre=7.57,
        logement=[
            {"remuneration_max_eur": r, "valeur_1_piece_eur": une, "valeur_par_piece_suppl_eur": sup}
            for r, une, sup in LOGEMENT
        ],
    )
    return b


def frais_pro(b: dict) -> dict:
    """Tout sauf les petits déplacements : le barème 2027 n'est pas publié."""
    s = b["FRAIS_PRO"][0]["sections"]
    s["repas"].update(
        sur_lieu_travail=7.60, hors_locaux_avec_restaurant=21.80, hors_locaux_sans_restaurant=10.60
    )
    t = s["teletravail"]
    t["indemnite_avec_accord"].update(
        par_jour=3.40, limite_mensuelle=74.80, par_mois_pour_1_jour_semaine=13.40
    )
    t["indemnite_sans_accord"].update(
        par_jour=2.70, limite_mensuelle=59.40, par_mois_pour_1_jour_semaine=11.20
    )
    t["materiel_informatique_perso"]["montant_mensuel"] = 56.10
    for ligne in s["grand_deplacement"]["metropole"]:
        trouve = [v for debut, v in GRAND_DEPLACEMENT.items() if ligne["periode_sejour"].startswith(debut)]
        if len(trouve) != 1:
            raise SystemExit(f"frais_pro : période inattendue « {ligne['periode_sejour']} », rien n'est écrit.")
        ligne["repas"], ligne["logement_paris_banlieue"], ligne["logement_province"] = trouve[0]
    m = s["mutation_professionnelle"]
    m["hebergement_provisoire"]["montant_par_jour"] = 86.50
    m["hebergement_definitif"].update(
        frais_installation=1734.70, majoration_par_enfant=144.60, plafond_total=2168.30
    )
    return b


def pas(b: dict) -> dict:
    """La grille de mars entre dans l'historique ET en grille courante : le moteur prend une
    grille courante absente du dernier palier pour une grille posée sans date. Janvier et
    février gardent le palier du 01/05/2026."""
    historique = [p for p in b.get("historique") or [] if p.get("date_debut") != DEBUT_GRILLE_PAS]
    if not any(p.get("date_debut") == "2026-05-01" for p in historique):
        raise SystemExit("pas : palier du 01/05/2026 absent, janvier et février seraient faux.")
    grille = [
        {
            "zone": zone,
            "periode": "mensuel_2027",
            "tranches": [{"taux": t, "plafond": p} for t, p in zip(TAUX_PAS, [*bornes, None], strict=True)],
        }
        for zone, bornes in BORNES_PAS.items()
    ]
    b["historique"] = [*historique, {"date_debut": DEBUT_GRILLE_PAS, "baremes": grille}]
    b["baremes"] = copy.deepcopy(grille)
    return b


def primes(b: dict) -> dict:
    """Remet les primes du code que la base n'a plus ; une prime présente ne change pas."""
    presentes = {p.get("id") for p in b["primes"]}
    b["primes"] += [copy.deepcopy(p) for p in CATALOGUE["primes"] if p["id"] not in presentes]
    return b


#: Barème, ce qui le change, la raison écrite en base, le lien officiel.
POSES: dict[str, tuple[Callable[[dict], dict], str, str]] = {
    "smic": (smic, "SMIC inchangé au 01/01/2027 (12,51 €) : année 2027", URSSAF + "montant-smic.html"),
    "pss": (pss, "Plafond 2027 : 4 075 € par mois (arrêté du 18/11/2026)", URSSAF + "plafonds-securite-sociale.html"),
    "reduction_generale": (
        reduction_generale,
        "Réduction générale 2027 : Tdelta 0,3778 / 0,3818, SMIC de référence 12,02 € (décret 2026-1364)",
        JO + "JORFTEXT000055402421",
    ),
    "cotisations": (
        cotisations,
        "Maladie patronale 2027 : 12,93 % et 6,93 % (décret 2026-1364)",
        URSSAF + "taux-cotisations-secteur-prive.html",
    ),
    "quotite_saisissable": (
        quotite_saisissable, "Saisies sur salaire 2027 (décret 2026-1240)", JO + "JORFTEXT000055333168",
    ),
    "taux_interet_legal": (
        taux_interet_legal, "Intérêt légal, 1er semestre 2027 : 3,33 % (arrêté du 17/12/2026)",
        JO + "JORFTEXT000055333257",
    ),
    "avantages_en_nature": (
        avantages_en_nature, "Avantages en nature 2027 (Urssaf)", URSSAF + "avantages-en-nature.html",
    ),
    "frais_pro": (
        frais_pro, "Frais professionnels 2027 (Urssaf), sauf petits déplacements", URSSAF + "frais-professionnels.html",
    ),
    "pas": (
        pas, "Grille d'impôt à la source au 01/03/2027 (loi 2026-1330, art. 2)", JO + "JORFTEXT000055398620",
    ),
    "primes": (
        primes,
        "Catalogue des primes : remise des primes du code effacées par la synchronisation du 01/01/2027",
        "https://www.urssaf.fr/accueil/outils-documentation/taux-baremes.html",
    ),
}


def differences(avant: Any, apres: Any, chemin: str = "") -> list[str]:
    """Les valeurs qui changent, une ligne chacune."""
    if isinstance(avant, dict) and isinstance(apres, dict):
        return [
            d
            for cle in sorted({*avant, *apres}, key=str)
            for d in differences(avant.get(cle), apres.get(cle), f"{chemin}.{cle}" if chemin else str(cle))
        ]
    if isinstance(avant, list) and isinstance(apres, list) and len(avant) == len(apres):
        return [d for i, (a, b) in enumerate(zip(avant, apres)) for d in differences(a, b, f"{chemin}[{i}]")]
    if avant == apres:
        return []
    return [f"{chemin} : {_court(avant)} → {_court(apres)}"]


def _court(valeur: Any) -> str:
    texte = json.dumps(valeur, ensure_ascii=False)
    return texte if len(texte) <= 90 else f"{texte[:87]}..."


def baremes_2027(actifs: dict[str, dict]) -> dict[str, dict]:
    """Les barèmes à écrire, parmi les barèmes actifs ; ceux déjà à jour n'y sont pas."""
    if "baremes_figes_2026" not in actifs:
        raise SystemExit("baremes_figes_2026 absent : lancer d'abord figer_baremes.py 2026.")
    absents = [cle for cle in POSES if cle not in actifs]
    if absents:
        raise SystemExit(f"Barèmes absents de la base : {', '.join(absents)}. Rien n'est écrit.")
    nouveaux = {cle: pose(copy.deepcopy(actifs[cle])) for cle, (pose, _, _) in POSES.items()}
    return {cle: b for cle, b in nouveaux.items() if b != actifs[cle]}


def main() -> None:
    ecrire = "--ecrire" in sys.argv
    from app.core.database import get_supabase_admin_client
    from app.modules.rates.infrastructure.repository import SupabaseRatesWriter

    lignes = (
        get_supabase_admin_client()
        .table("payroll_config")
        .select("config_key, config_data")
        .eq("is_active", True)
        .is_("company_id", "null")
        .in_("config_key", [*POSES, "baremes_figes_2026"])
        .execute()
        .data
    )
    actifs = {ligne["config_key"]: ligne["config_data"] for ligne in lignes}
    nouveaux = baremes_2027(actifs)
    for cle in POSES:
        if cle not in nouveaux:
            print(f"{cle} : déjà à jour")
            continue
        print(f"{cle} : {POSES[cle][1]}")
        for ligne in differences(actifs[cle], nouveaux[cle]):
            print(f"    {ligne}")
    if not ecrire:
        print("Simulation : rien n'est écrit (--ecrire pour écrire).")
        return
    for cle, bareme in nouveaux.items():
        _, commentaire, lien = POSES[cle]
        r = SupabaseRatesWriter().save_manual_version(
            config_key=cle, new_config_data=bareme, comment=commentaire, source_links=[lien]
        )
        print(f"{cle} : version {r['version']} écrite")


if __name__ == "__main__":
    main()
