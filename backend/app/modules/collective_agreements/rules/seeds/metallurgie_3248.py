"""Seed officiel IDCC 3248 — classes d'emplois, barème SMH national, prime d'ancienneté.

Source : CCN de la métallurgie du 7 février 2022 (Légifrance, KALITEXT000046314281) :
art. 62.1 pour les 18 classes ; annexe 6.1 (avenant du 20/02/2026) pour le barème SMH.
Les montants annuels sont convertis en mensuels (÷ 12) pour le moteur de paie.
"""

from __future__ import annotations

from app.modules.collective_agreements.rules.seeds import CCRulesSeed
from app.modules.collective_agreements.rules.seeds.valeurs_point_3248 import TERRITOIRES_3248
from app.modules.collective_agreements.rules.schema import (
    BaseCalculPrime,
    CpAnciennete,
    CpAncienneteTier,
    GrilleSalaires,
    PrimeAnciennete,
    PrimeAncienneteEligibilite,
    PrimeAncienneteProrata,
    SalaireMinimum,
    ValeurPointZone,
)

#: Les 18 classes d'emplois : (groupe, classe, cotation minimale, cotation maximale), en points.
#: CCN du 07/02/2022, art. 62.1 (texte ouvert sur Légifrance le 03/12/2026) : les 55 cotations
#: (6 à 60 points) se regroupent en 18 classes numérotées de 1 à 18, deux par groupe de A à I ;
#: un emploi se désigne par la lettre du groupe et le numéro de la classe (« D8 »). Pas de
#: coefficient : l'ancienne liste de Martine (coefficients 130 à 850, classe repartant à 1
#: dans chaque groupe, groupes « II » et « III ») était inventée.
CLASSES_EMPLOI: tuple[tuple[str, int, int, int], ...] = (
    ("A", 1, 6, 9),
    ("A", 2, 10, 12),
    ("B", 3, 13, 15),
    ("B", 4, 16, 18),
    ("C", 5, 19, 21),
    ("C", 6, 22, 24),
    ("D", 7, 25, 27),
    ("D", 8, 28, 30),
    ("E", 9, 31, 33),
    ("E", 10, 34, 36),
    ("F", 11, 37, 39),
    ("F", 12, 40, 42),
    ("G", 13, 43, 45),
    ("G", 14, 46, 48),
    ("H", 15, 49, 51),
    ("H", 16, 52, 54),
    ("I", 17, 55, 57),
    ("I", 18, 58, 60),
)


def classifications_de_la_convention() -> list[dict[str, object]]:
    """La liste proposée dans la fiche (`convention_classifications`, IDCC 3248) : une ligne
    par classe, groupe et numéro, sans coefficient (la convention n'en a pas)."""
    return [{"groupe_emploi": groupe, "classe_emploi": classe} for groupe, classe, _, _ in CLASSES_EMPLOI]


#: Barème unique annuel, base 35 h, par classe d'emploi. Avenant du 20/02/2026 (annexe 6.1),
#: étendu par arrêté du 20/05/2026. Une ligne par année : à compléter à chaque avenant.
SMH_ANNUEL_PAR_ANNEE: dict[int, dict[int, float]] = {
    2026: {
        1: 21_980.0,
        2: 22_100.0,
        3: 22_710.0,
        4: 23_620.0,
        5: 24_510.0,
        6: 25_780.0,
        7: 26_680.0,
        8: 28_700.0,
        9: 30_760.0,
        10: 33_970.0,
        11: 35_200.0,
        12: 37_000.0,
        13: 40_350.0,
        14: 44_250.0,
        15: 47_380.0,
        16: 52_370.0,
        17: 59_720.0,
        18: 68_450.0,
    },
}

# Taux base spécifique prime d'ancienneté par classe d'emploi (1→10), art. 142
_TAUX_PRIME_PAR_CLASSE: dict[str, float] = {
    "1": 0.0145,
    "2": 0.016,
    "3": 0.0175,
    "4": 0.0195,
    "5": 0.022,
    "6": 0.0245,
    "7": 0.026,
    "8": 0.029,
    "9": 0.033,
    "10": 0.038,
}


#: La source de chaque barème de SMH_ANNUEL_PAR_ANNEE, pour la grille de la convention.
_SOURCE_SMH: dict[int, str] = {
    2026: "Barème unique des SMH 2026 (annexe 6.1, avenant du 20/02/2026, étendu le 20/05/2026)",
}


def _build_smh_grille() -> GrilleSalaires:
    """La grille mensuelle de la convention : le dernier barème de SMH_ANNUEL_PAR_ANNEE ÷ 12.

    Jusqu'au 03/12/2026, une copie à part, étiquetée « 2025 », portait le barème de 2024
    (avenant du 11/07/2023, D8 = 28 450 €) : une seule source désormais.
    """
    annee = max(SMH_ANNUEL_PAR_ANNEE)
    bareme = SMH_ANNUEL_PAR_ANNEE[annee]
    minima = [
        SalaireMinimum(
            coefficient=float(classe),
            valeur=round(bareme[classe] / 12, 2),
            libelle=f"Groupe {groupe} — Classe {classe}",
        )
        for groupe, classe, _, _ in CLASSES_EMPLOI
    ]
    return GrilleSalaires(
        zone_type="national",
        zone_libelle="National — SMH",
        minima=minima,
        date_effet=f"{annee}-01-01",
        source_titre=_SOURCE_SMH.get(annee, f"Barème unique des SMH {annee}"),
    )


def _build_prime() -> PrimeAnciennete:
    return PrimeAnciennete(
        bareme=[],
        base_de_calcul=BaseCalculPrime(
            methode="metallurgie_prime_anciennete",
            valeur=5.83,
        ),
        taux_par_classe=dict(_TAUX_PRIME_PAR_CLASSE),
        eligibilite=PrimeAncienneteEligibilite(
            min_annees=3.0,
            max_annees=15.0,
            statuts_exclus=["Cadre"],
            classe_max_taux=10,
        ),
        prorata=PrimeAncienneteProrata(
            enabled=True,
            mode="heures_contrat",
            inclure_heures_sup=True,
            maladie_si_maintien=True,
            sans_pointage_policy="plein_mois",
        ),
        valeurs_point=[
            # Pas de zone nationale : la valeur du point n'existe que par
            # territoire (art. 142 ; la valeur 5,83 € d'ici était inventée).
            ValeurPointZone(
                zone_type="departemental",
                zone_libelle="Deux-Sèvres — valeur du point",
                departements=["79"],
                valeur=5.70,
            ),
            # Accord des Deux-Sèvres du 31/10/2025 (5,80 € au 01/01/2026),
            # étendu par arrêté du 03/03/2026, JORF du 06/03/2026 : pour tous
            # les employeurs à la publication (audit du 03/11/2026, B 3).
            ValeurPointZone(
                zone_type="departemental",
                zone_libelle="Deux-Sèvres — valeur du point 2026",
                departements=["79"],
                valeur=5.80,
                date_effet="2026-03-06",
            ),
            ValeurPointZone(
                zone_type="departemental",
                zone_libelle="Seine-et-Marne — valeur du point",
                departements=["77"],
                valeur=5.24,
            ),
            # Tableau du Code du travail numérique : 5,20 € en 2024, 5,24 € en 2025 (une zone
            # datée passe avant la zone sans date ci-dessus).
            ValeurPointZone(
                zone_type="departemental",
                zone_libelle="Seine-et-Marne — valeur du point 2024",
                departements=["77"],
                valeur=5.20,
                date_effet="2024-01-01",
            ),
            ValeurPointZone(
                zone_type="departemental",
                zone_libelle="Seine-et-Marne — valeur du point 2025",
                departements=["77"],
                valeur=5.24,
                date_effet="2025-01-01",
            ),
            # Avenant de Seine-et-Marne du 23/01/2026 (5,29 € au 01/01/2026),
            # étendu par arrêté du 04/05/2026, JORF du 08/05/2026.
            ValeurPointZone(
                zone_type="departemental",
                zone_libelle="Seine-et-Marne — valeur du point 2026",
                departements=["77"],
                valeur=5.29,
                date_effet="2026-05-08",
            ),
            *_zones_territoriales(),
        ],
    )


def _zones_territoriales() -> list[ValeurPointZone]:
    """Une zone par territoire et par année du tableau (valeurs_point_3248).

    La Seine-et-Marne et les Deux-Sèvres n'y sont pas : leurs entrées, plus
    haut, sont datées à l'extension de l'accord.
    """
    zones: list[ValeurPointZone] = []
    for territoire in TERRITOIRES_3248:
        for annee, valeur in sorted(territoire.valeurs.items()):
            zones.append(
                ValeurPointZone(
                    zone_type=(
                        "departemental" if len(territoire.departements) == 1 else "regional"
                    ),
                    zone_libelle=f"{territoire.libelle} — valeur du point {annee}",
                    departements=list(territoire.departements),
                    valeur=valeur,
                    date_effet=f"{annee}-01-01",
                    precision=territoire.precision,
                )
            )
    return zones


def _build_cp_anciennete() -> CpAnciennete:
    return CpAnciennete(
        mode="cumulative_rules",
        seniority_reference="cp_period_end",
        tiers=[
            CpAncienneteTier(category="all", min_years=2, days=1),
            CpAncienneteTier(category="all", min_years=2, min_age=45, days=1),
            CpAncienneteTier(category="all", min_years=20, min_age=55, days=1),
            CpAncienneteTier(category="forfait", min_years=1, days=1),
        ],
    )


METALLURGIE_3248_SEED = CCRulesSeed(
    grille=_build_smh_grille(),
    prime=_build_prime(),
    cp_anciennete=_build_cp_anciennete(),
)
