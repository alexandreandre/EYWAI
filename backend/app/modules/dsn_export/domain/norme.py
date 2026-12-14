"""Version de la norme NEODeS d'un fichier DSN (registre R-454).

DSN mensuelle : elle suit le mois principal déclaré. Signalement d'arrêt, de reprise
ou de fin de contrat : elle suit la date d'envoi.

Sources ouvertes le 08/11/2026 : cahier technique 2027.1.3 et note différentielle
CT2026.1 → CT2027.1 (net-entreprises). Le journal de maintenance donne la P27V01
« en fonctionnement en janvier 2027 » ; une DSN d'un mois de 2026 reste en P26V01,
même déposée en janvier 2027.

Signalements, sources ouvertes le 14/12/2026 :
- « De la DSN à l'attestation employeur » (net-entreprises, v3.2), § L : « La nouvelle
  version est systématiquement ouverte par le dispositif DSN après la date d'exigibilité
  du 15 janvier […] Seul un signalement FCTU ancienne version, est accepté par le
  dispositif DSN du 1er janvier jusqu'à la mise en place de la nouvelle version » ;
- le journal de maintenance 2027 (V3, 09/11/2026) ne dit ni le jour de l'ouverture, ni
  jusqu'à quand la P26V01 reste acceptée ensuite. L'actualité « Nouvelle nomenclature
  NAF » (08/10/2026) prévoit les deux versions après la mise en production de janvier,
  avec les codes de la NAF 2025 « quelle que soit la version de norme (P27 et P26) ».
"""

from __future__ import annotations

from datetime import date
from typing import Optional

NORME_P26 = "P26V01"
NORME_P27 = "P27V01"

#: Dernière année dont le cahier technique est publié et lu.
_DERNIERE_ANNEE_CONNUE = 2027

#: Premier jour où net-entreprises accepte la P27V01 en production. None tant que la
#: date n'est pas publiée (actualités de net-entreprises.fr ; pour la P26V01, annonce le
#: 07/01/2026 et ouverture le 21/01/2026). Elle ne règle que les signalements.
OUVERTURE_P27V01: Optional[date] = None


def norme_de_la_periode(period: str) -> str:
    """Norme d'une DSN mensuelle « AAAA-MM ».

    Une année sans cahier lu est refusée : écrire la norme d'une autre année
    produirait un fichier faux sans le dire.
    """
    annee = int(period[:4])
    if annee > _DERNIERE_ANNEE_CONNUE:
        raise ValueError(
            f"Norme DSN de {annee} inconnue : le cahier technique de cette année "
            "reste à reporter dans Martine."
        )
    return NORME_P27 if annee == 2027 else NORME_P26


def norme_du_signalement(envoi: date) -> str:
    """Norme d'un signalement (04, 05, 07) envoyé ce jour-là.

    Sans date d'ouverture connue, la P26V01 : elle est la seule acceptée avant
    l'ouverture, et `avis_norme_du_signalement` prévient dès le 1er janvier 2027.
    """
    if OUVERTURE_P27V01 is not None and envoi >= OUVERTURE_P27V01:
        return NORME_P27
    return NORME_P26


def avis_norme_du_signalement(envoi: date) -> Optional[str]:
    """Ce qu'il faut vérifier sur la norme avant de déposer, ou None."""
    if envoi.year > _DERNIERE_ANNEE_CONNUE:
        return (
            f"La version {envoi.year} de la norme DSN n'est pas encore dans Martine : ce fichier "
            f"est en {norme_du_signalement(envoi)}. Si net-entreprises.fr a annoncé l'ouverture "
            "de la nouvelle version, prévenez l'équipe Martine avant de déposer."
        )
    if envoi.year >= 2027 and OUVERTURE_P27V01 is None:
        return (
            "Martine ne connaît pas encore la date d'ouverture de la norme DSN 2027 (P27V01) : "
            "ce fichier est dans celle de 2026 (P26V01), la seule acceptée avant cette "
            "ouverture. Si net-entreprises.fr l'a annoncée, prévenez l'équipe Martine avant "
            "de déposer."
        )
    return None


def porte_les_codes_ape(norme: str) -> bool:
    """S21.G00.06.003 et S21.G00.11.002 sont supprimées en P27V01 (note, § 11)."""
    return norme == NORME_P26


def porte_la_proratisation_du_plafond(norme: str) -> bool:
    """S21.G00.40.084 n'existe qu'à partir de la P27V01 (note, § 4.5)."""
    return norme != NORME_P26


def porte_les_amenagements(norme: str) -> bool:
    """Le bloc S21.G00.75 n'existe qu'à partir de la P27V01 (note, § 2.6)."""
    return norme != NORME_P26


def cet_patronale_sur_son_code(norme: str) -> bool:
    """P27V01 : la CET patronale quitte le 146 pour le 148 (note, § 8.2)."""
    return norme != NORME_P26
