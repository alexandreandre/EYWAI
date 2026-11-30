"""DSN mensuelles synthétiques pour les tests (aucune donnée réelle).

Une société fictive, des salariés fictifs, les blocs que la reprise des cumuls
lit : versement (50), rémunérations (51) et leurs activités (53), heures sup
exonérées (58), bases assujetties (78), SMIC retenu (79 type 01), réduction
générale (81 codes 018 et 106). Le texte suit l'ordre de la norme : chaque bloc
commence par sa rubrique `.001`.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field

#: SIREN fictifs à clé valide, et leurs SIRET (NIC 00010 / 00028).
SIREN_A, SIRET_A = "123456782", "12345678200010"
SIRET_A2 = "12345678200028"
SIREN_B, SIRET_B = "987654324", "98765432400019"
SIREN_C, SIRET_C = "111222337", "11122233700011"


def nir_fictif(debut13: str) -> str:
    """Un NIR de 15 caractères à clé valide (97 − n mod 97)."""
    cle = 97 - int(debut13) % 97
    return f"{debut13}{cle:02d}"


@dataclass
class Paie:
    """Le mois d'un salarié, tel que le cabinet l'a déclaré."""

    brut: float
    net_fiscal: float
    pas: float = 0.0
    heures: float = 151.67
    jours_plafond: float | None = None  # 53 unité 40 ; défaut : jours du mois
    smic: float | None = None  # 79 type 01 sous la base 03
    rg_018: float = 0.0  # signé, négatif pour une réduction
    rg_106: float = 0.0
    base_02: float | None = None  # assiette plafonnée ; défaut : le brut
    hs: list[tuple[str, float, float]] = field(default_factory=list)  # (017|018, heures, montant)
    net_hs_exo: float = 0.0  # 58 type 01


@dataclass
class Salarie:
    nir: str
    nom: str
    prenom: str
    date_debut: str = "01012020"  # JJMMAAAA
    naissance: str = "01011990"
    statut: str = "06"


def _m(valeur: float) -> str:
    return f"{valeur:.2f}"


def dsn(
    siren: str,
    nic: str,
    annee: int,
    mois: int,
    salaries: list[tuple[Salarie, Paie]],
    *,
    raison_sociale: str = "SOCIETE FICTIVE",
    type_declaration: str = "01",
) -> bytes:
    """Le fichier d'une DSN mensuelle (P26), une ligne par rubrique."""
    fin = calendar.monthrange(annee, mois)[1]
    debut_p, fin_p = f"01{mois:02d}{annee}", f"{fin:02d}{mois:02d}{annee}"
    lignes = [
        ("S10.G00.00.006", "P26V01"),
        ("S20.G00.05.001", "01"),
        ("S20.G00.05.002", type_declaration),
        ("S20.G00.05.005", debut_p),
        ("S21.G00.06.001", siren),
        ("S21.G00.06.002", nic),
        ("S21.G00.06.003", "2562B"),
        ("S21.G00.06.004", "1 rue Fictive"),
        ("S21.G00.06.005", "75001"),
        ("S21.G00.06.006", "PARIS"),
        ("S21.G00.11.001", nic),
        ("S21.G00.11.002", "2562B"),
        ("S21.G00.11.003", "1 rue Fictive"),
        ("S21.G00.11.004", "75001"),
        ("S21.G00.11.005", "PARIS"),
    ]
    for salarie, paie in salaries:
        lignes += [
            ("S21.G00.30.001", salarie.nir),
            ("S21.G00.30.002", salarie.nom),
            ("S21.G00.30.004", salarie.prenom),
            ("S21.G00.30.006", salarie.naissance),
            ("S21.G00.30.007", "PARIS"),
            ("S21.G00.40.001", salarie.date_debut),
            ("S21.G00.40.002", salarie.statut),
            ("S21.G00.40.007", "01"),
            ("S21.G00.40.017", "1486"),
            ("S21.G00.40.006", "Technicien"),
            ("S21.G00.50.001", fin_p),
            ("S21.G00.50.002", _m(paie.net_fiscal)),
            ("S21.G00.50.003", "01"),
            ("S21.G00.50.009", _m(paie.pas)),
            ("S21.G00.51.001", debut_p),
            ("S21.G00.51.002", fin_p),
            ("S21.G00.51.011", "001"),
            ("S21.G00.51.013", _m(paie.brut)),
            ("S21.G00.53.001", "01"),
            ("S21.G00.53.002", _m(paie.jours_plafond if paie.jours_plafond is not None else fin)),
            ("S21.G00.53.003", "40"),
            ("S21.G00.51.001", debut_p),
            ("S21.G00.51.002", fin_p),
            ("S21.G00.51.011", "002"),
            ("S21.G00.51.013", _m(paie.brut)),
            ("S21.G00.53.001", "01"),
            ("S21.G00.53.002", _m(paie.heures)),
        ]
        for type_hs, heures, montant in paie.hs:
            lignes += [
                ("S21.G00.51.001", debut_p),
                ("S21.G00.51.002", fin_p),
                ("S21.G00.51.011", type_hs),
                ("S21.G00.51.012", _m(heures)),
                ("S21.G00.51.013", _m(montant)),
            ]
        if paie.net_hs_exo:
            lignes += [
                ("S21.G00.58.001", debut_p),
                ("S21.G00.58.002", fin_p),
                ("S21.G00.58.003", "01"),
                ("S21.G00.58.004", _m(paie.net_hs_exo)),
            ]
        lignes += [
            ("S21.G00.78.001", "02"),
            ("S21.G00.78.002", debut_p),
            ("S21.G00.78.003", fin_p),
            ("S21.G00.78.004", _m(paie.base_02 if paie.base_02 is not None else paie.brut)),
            ("S21.G00.78.001", "03"),
            ("S21.G00.78.002", debut_p),
            ("S21.G00.78.003", fin_p),
            ("S21.G00.78.004", _m(paie.brut)),
        ]
        if paie.smic is not None:
            lignes += [("S21.G00.79.001", "01"), ("S21.G00.79.004", _m(paie.smic))]
        for code, montant in (("018", paie.rg_018), ("106", paie.rg_106)):
            if montant:
                lignes += [
                    ("S21.G00.81.001", code),
                    ("S21.G00.81.003", _m(paie.brut)),
                    ("S21.G00.81.004", _m(montant)),
                ]
    _ = raison_sociale
    return "\n".join(f"{r},'{v}'" for r, v in lignes).encode("utf-8")
