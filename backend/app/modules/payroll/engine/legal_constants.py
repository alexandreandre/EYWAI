"""
Constantes structurelles légales (règles de droit stables, non scrapées).
"""

from __future__ import annotations

from datetime import date

# Temps de travail
DUREE_LEGALE_HEBDO = 35.0
DIVISEUR_JOURS_CALENDAIRES = 30.42
# Durée légale d'un forfait annuel en jours (Code du travail L3121-64) : le
# SMIC de la réduction générale d'un forfait plus court en est le prorata
# (CSS D241-7, IV, 3e alinéa).
JOURS_FORFAIT_LEGAL = 218

# Seuils d'effectif
SEUIL_EFFECTIF_FNAL = 50
SEUIL_EFFECTIF_CFP = 11
# Forfait social sur la prévoyance complémentaire (santé comprise) : CSS L137-15
# (moins de 11 salariés non assujettis) et L137-16 (taux de 8 %).
SEUIL_EFFECTIF_FORFAIT_SOCIAL_PREVOYANCE = 11
TAUX_FORFAIT_SOCIAL_PREVOYANCE = 0.08
# Taux de droit commun du forfait social (CSS L137-16 : « Le taux de la
# contribution mentionnée à l'article L. 137-15 est fixé à 20 %. »).
TAUX_FORFAIT_SOCIAL_DROIT_COMMUN = 0.20

# Bascule réduction générale : Fillon (RGCP) jusqu'en 2025, RGDU à partir de 2026
# (réforme des allègements généraux, LFSS 2025 art. 18 / décret n°2025-887).
ANNEE_BASCULE_RGDU = 2026
# Le SMIC de la réduction générale n'est pas toujours celui de l'année : « compris
# entre le Smic applicable au 1er janvier 2024 et le Smic en vigueur » (CSS
# L241-13, II bis), un décret le fixe. Année du bulletin → année dont le SMIC du
# 1er janvier est retenu. 2027 garde celui du 01/01/2026, 12,02 € (décret
# n° 2026-1364 du 30/12/2026 ; Urssaf, taux au 01/01/2027 ; ouverts le
# 01/01/2027). Une année absente prend son propre 1er janvier et le signale :
# ajouter ici l'année dès que son décret paraît (docs/exploitation/mise-a-jour-janvier.md).
ANNEE_DU_SMIC_DE_LA_REDUCTION: dict[int, int] = {2026: 2026, 2027: 2026}


def annee_du_smic_de_la_reduction(annee: int) -> int:
    """L'année dont le SMIC du 1er janvier sert à la réduction générale de `annee`."""
    return ANNEE_DU_SMIC_DE_LA_REDUCTION.get(annee, annee)


# Dès 2027, la prime de partage de la valeur compte encore dans la rémunération
# qui fait le coefficient, mais plus dans celle que le coefficient multiplie
# (loi n° 2026-1331, art. 9, I, C : au II de l'article L241-13, les mots
# « majorés […] du montant de la prime de partage de la valeur » sont supprimés).
ANNEE_PPV_HORS_ASSIETTE_DE_LA_REDUCTION = 2027

# Plafonds SS / assiettes
COEFF_PLAFOND_IJ_PSS = 1.8
# IJ maladie (CSS R323-4) : salaire journalier de base = trois derniers
# salaires bruts ÷ 91,25, chacun retenu dans la limite de 1,4 Smic mensuel pour
# les arrêts depuis le 01/04/2025 (Smic du dernier jour du mois civil précédent).
DIVISEUR_SJB_TROIS_MOIS = 91.25
# IJ de maternité, de paternité et d'adoption (CSS R331-5, Légifrance
# LEGIARTI000054167779 ; même calcul depuis le 14/04/2021) : les trois
# derniers salaires ÷ 91,25, chaque paie retenue dans la limite du plafond
# mensuel de la Sécurité sociale (L241-3) en vigueur le dernier jour du mois
# civil qui précède l'arrêt, puis « diminué par application d'un taux
# forfaitaire représentatif de la part salariale des cotisations » : 21 %
# (arrêté du 28 mars 2013 ; service-public F2265, vérifié le 01/06/2026).
# Le plafond est celui « en vigueur le dernier jour du mois civil précédant
# celui de l'interruption de travail » (R331-5) : `PSS_MENSUEL_PAR_ANNEE`.
TAUX_FORFAITAIRE_IJ_MATERNITE = 0.21
# Plafond de la Sécurité sociale, par année : la seule table du code. Le barème
# `pss` de la base n'a pas de date d'effet ; un bulletin prend le plafond de son
# année ici (`baremes_loader.baremes_de_l_annee`), que la base soit à jour ou non.
# Une année absente lit le barème, avec une alerte. Valeurs mensuelle et
# journalière : arrêté annuel ; valeur horaire : Urssaf et service-public.
# 2024 à 2026 : urssaf.fr, « Plafonds de la Sécurité sociale » ; 2027 : arrêté du
# 18/11/2026 (JO du 28/11/2026, JORFTEXT000055159295) et service-public A15386
# (48 900 € par an, 30 € de l'heure) ; pages ouvertes le 14/12/2026.
PLAFONDS_SS_PAR_ANNEE: dict[int, dict[str, float]] = {
    2024: {"mensuel": 3864.0, "journalier": 213.0, "horaire": 29.0},
    2025: {"mensuel": 3925.0, "journalier": 216.0, "horaire": 29.0},
    2026: {"mensuel": 4005.0, "journalier": 220.0, "horaire": 30.0},
    2027: {"mensuel": 4075.0, "journalier": 224.0, "horaire": 30.0},
}
PSS_MENSUEL_PAR_ANNEE: dict[int, float] = {
    annee: plafonds["mensuel"] for annee, plafonds in PLAFONDS_SS_PAR_ANNEE.items()
}


def plafond_ss_annuel(annee: int) -> float | None:
    """Le plafond annuel (PASS) de l'année, douze fois le mensuel ; None si inconnu."""
    mensuel = PSS_MENSUEL_PAR_ANNEE.get(annee)
    return round(mensuel * 12, 2) if mensuel else None


# Minimum de l'IJ de repos, fixé par arrêté (R331-5, 3e alinéa) : « le montant
# ne peut pas être inférieur à 11,12 € » en 2026, 11,32 € en 2027 (service-public
# F2265, ouvert le 01/01/2027). Une
# année absente n'en applique aucun (une année après la dernière connue le signale
# au bulletin, code `ij_maternite_minimum_absent`).
IJ_MATERNITE_MINIMUM_PAR_ANNEE: dict[int, float] = {2026: 11.12, 2027: 11.32}
COEFF_PLAFOND_SJB_SMIC = 1.4
# Abattement « contrats courts » du prélèvement à la source (CGI 204 H, III-1-d) :
# la moitié du Smic mensuel net imposable, montant en vigueur au versement
# (BOI-IR-PAS-20-20-30-10 § 260). Montants du BOI-BAREME-000037 § 30, versions
# du 10/04/2025 (1 477,63 €), du 07/04/2026 (1 495,04 €) et du 06/07/2026
# (1 531,12 €) ; 778 € au 01/12/2026 (net-entreprises.fr, « Information :
# revalorisation du SMIC au 1er décembre 2026 », 02/12/2026, ouvert le 04/12).
# Montants publiés, arrondis à l'euro par l'administration : ni recalculés du
# Smic net (un euro d'écart possible), ni rangés dans le barème « pas » que la
# synchro des taux réécrit en entier. (début, montant), du plus ancien au plus
# récent. Un palier du Smic postérieur au dernier montant est signalé au
# bulletin (calcul_net._montant_de_l_abattement).
ABATTEMENT_PAS_CONTRATS_COURTS: tuple[tuple[date, float], ...] = (
    (date(2024, 11, 1), 739.0),
    (date(2026, 1, 1), 748.0),
    (date(2026, 6, 1), 766.0),
    (date(2026, 12, 1), 778.0),
)
# IJ accident du travail / maladie professionnelle (CSS R433-2) : salaire
# journalier de base retenu dans la limite d'une fraction du plafond annuel de
# la Sécurité sociale, fixée par la date de l'arrêt — 0,834 %, puis 0,226 %
# (« l'équivalent de 1,8 Smic ») pour les arrêts survenus depuis le 01/11/2026
# (décret n° 2026-909 du 30/09/2026, art. 1er 2° et art. 3). Paliers
# (début, taux), du plus ancien au plus récent.
TAUX_PLAFOND_SJB_AT_MP_PASS: tuple[tuple[date, float], ...] = (
    (date.min, 0.00834),
    (date(2026, 11, 1), 0.00226),
)
# Montants maximaux d'IJ par jour : jusqu'aux arrêts de 2026, les paliers datés du
# barème `ij_plafonds`. Ensuite ils se déduisent des règles ci-dessus (plafond de
# la Sécurité sociale, Smic), sans attendre qu'un palier soit posé en base
# (`maintien_salaire_service.plafonds_ij_deduits`). Les textes ne fixent que les
# taux (R433-1 à R433-3, R323-4, R331-5), aucun montant ni arrondi ; la CNAM
# publie le résultat au centime, et la même déduction redonne ses montants de
# novembre 2026 (65,17 €, 86,89 €, 104,02 €, 42,97 €) et de janvier 2027 pour la
# maladie (43,67 € ; ameli.fr, pages ouvertes le 14/12/2026).
DEBUT_PLAFONDS_IJ_DEDUITS = date(2027, 1, 1)
FACTEUR_PLAFOND_TRANCHE_2 = 8
# Assurance chômage, AGS, APEC et abattement de 1,75 % de la CSG/CRDS : limite de
# 4 plafonds de la Sécurité sociale (Unédic, « Quelles contributions chômage » :
# « 16 020 € par mois en 2026 (4 fois le plafond mensuel de la sécurité
# sociale) » ; service-public F31409 pour l'AGS, F2302 pour l'APEC et la CSG ;
# Agirc-Arrco, paramètres 2026 pour l'APEC ; pages lues le 11/11/2026).
FACTEUR_PLAFOND_QUATRE_PLAFONDS = 4

# Seuils SMIC (maintien / allocations)
SEUIL_SMIC_MALADIE = 2.5
SEUIL_SMIC_ALLOC = 3.5

# Taux IJSS légaux (structure de calcul, non scrapés)
TAUX_IJSS_MALADIE = 0.50
TAUX_IJSS_MALADIE_3_ENFANTS = 0.66
TAUX_IJSS_AT_MP_J1_28 = 0.60
TAUX_IJSS_AT_MP_J29 = 0.80
#: IJ AT/MP : jamais plus que le gain journalier net, salaire journalier moins
#: 21 % (fiche service-public F175, vérifiée au 01/11/2026).
TAUX_FORFAITAIRE_GAIN_JOURNALIER_NET = 0.21
TAUX_IJSS_MI_TEMPS = 0.50

# Maintien employeur (tranches courantes)
TRANCHE_MAINTIEN_90 = 0.90
TRANCHE_MAINTIEN_66 = 2.0 / 3.0

# Transport
TAUX_REMBOURSEMENT_TRANSPORT = 0.50

# Exonération IR heures supplémentaires/complémentaires (art. 81 quater CGI,
# loi pouvoir d'achat n°2022-1158 du 16 août 2022, applicable aux
# rémunérations versées à compter du 1ᵉʳ janvier 2022) : plafond ANNUEL,
# exprimé en montant NET imposable des HS/HC (i.e. rémunération brute des
# HS/HC diminuée de la CSG/CRDS qui reste due dessus), apprécié par salarié
# tous employeurs confondus, sur l'année CIVILE. Au-delà, le surplus
# redevient imposable au barème progressif (reste exonéré de cotisations
# sociales salariales à 11,31 %, mécanisme distinct — cf.
# `calcul_cotisations.py`). Source : BOI-RSA-CHAMP-20-50-20-40, BOSS
# Exo-HS-30, service-public.gouv.fr.
PLAFOND_EXONERATION_IR_HS_ANNUEL_NET = 7500.0
