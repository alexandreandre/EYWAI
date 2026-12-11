"""Valeur du point de la prime d'ancienneté de la métallurgie, par territoire.

La CCN du 07/02/2022 (art. 142) ne fixe pas la valeur du point : chaque
territoire la négocie (accords territoriaux, annexe 8). Il n'existe pas de
valeur nationale.

Source des valeurs : tableau 2024-2026 du Code du travail numérique, fiche
« Prime d'ancienneté » de la convention 3248, lu le 10/12/2026. Un « - » du
tableau (pas d'accord cette année-là) ou une case vide (valeur pas encore
publiée) n'a pas d'entrée ici : la valeur de l'année d'avant reste.

Source des territoires : annexe 8.1 de la CCN (liste des CPTN et de leur champ),
version consolidée au 20/02/2026. Un département partagé entre deux territoires
prend celui qui en couvre la plus grande part ; l'exception est écrite dans
`precision` et se lit à l'écran. Le Nord et la Seine-Maritime se partagent entre
plusieurs territoires sans territoire principal : pas de valeur d'office, la
société saisit la sienne dans ses réglages.

Date d'effet : le 1er janvier de l'année du tableau. Un accord étendu plus tard
(Deux-Sèvres, Seine-et-Marne : entrées datées du seed principal) garde sa date.
"""

from __future__ import annotations

from typing import NamedTuple


class Territoire(NamedTuple):
    libelle: str
    departements: tuple[str, ...]
    #: Année → valeur du point (€).
    valeurs: dict[int, float]
    precision: str | None = None


TERRITOIRES_3248: tuple[Territoire, ...] = (
    Territoire("Ain", ("01",), {2024: 4.95, 2026: 5.10}),
    Territoire("Aisne", ("02",), {2024: 5.55, 2025: 5.64, 2026: 5.73}),
    Territoire("Alpes-Maritimes", ("06",), {2024: 5.00, 2025: 5.06, 2026: 5.16}),
    Territoire("Ardennes", ("08",), {2025: 5.04, 2026: 5.08}),
    Territoire("Aube", ("10",), {2024: 5.00, 2025: 5.05, 2026: 5.11}),
    Territoire(
        "Auvergne",
        ("03", "15", "63", "43"),
        {2024: 5.35, 2026: 5.43},
        "Haute-Loire : l'arrondissement d'Yssingeaux relève du territoire de la Loire.",
    ),
    Territoire("Bas-Rhin", ("67",), {2024: 5.82, 2025: 5.90, 2026: 5.95}),
    Territoire("Belfort-Montbéliard", ("90",), {2024: 5.00, 2025: 5.12, 2026: 5.22}),
    Territoire(
        "Bouches-du-Rhône et Alpes-de-Haute-Provence",
        ("13", "04"),
        {2024: 5.39, 2025: 5.41, 2026: 5.47},
    ),
    Territoire("Charente", ("16",), {2024: 5.72, 2025: 5.78, 2026: 5.83}),
    Territoire("Charente-Maritime", ("17",), {2024: 5.80, 2025: 5.91}),
    Territoire("Cher", ("18",), {2024: 6.07, 2025: 6.17, 2026: 6.26}),
    Territoire(
        "Corse-du-Sud et Haute-Corse", ("2A", "2B"), {2024: 3.30, 2025: 3.74, 2026: 4.15}
    ),
    Territoire("Côte-d'Or", ("21",), {2024: 5.32, 2025: 5.48, 2026: 5.57}),
    Territoire("Côtes-d'Armor", ("22",), {2024: 5.00, 2026: 5.15}),
    Territoire("Dordogne", ("24",), {2024: 5.30, 2026: 5.55}),
    Territoire(
        "Doubs",
        ("25",),
        {2024: 5.07, 2025: 5.17, 2026: 5.22},
        "Les cantons d'Audincourt, Bavans (sauf Lanans, Servin et Vaudrivillers), Bethoncourt,"
        " Montbéliard et Valentigney, une partie des communes du canton de Maîche, Péseux et"
        " Rosières-sur-Barbèche relèvent du territoire de Belfort-Montbéliard (annexe 8.1).",
    ),
    Territoire("Drôme et Ardèche", ("26", "07"), {2024: 5.27, 2025: 5.37, 2026: 5.42}),
    Territoire("Eure", ("27",), {2024: 5.86, 2025: 5.90, 2026: 5.95}),
    Territoire("Eure-et-Loir", ("28",), {2024: 5.65, 2025: 5.88, 2026: 6.08}),
    Territoire("Finistère", ("29",), {2024: 5.10, 2025: 5.25, 2026: 5.35}),
    Territoire("Gard et Lozère", ("30", "48"), {2024: 5.37, 2025: 5.45, 2026: 5.52}),
    Territoire(
        "Gironde et Landes",
        ("33", "40"),
        {2025: 5.58},
        "Landes : le canton de Saint-Martin-de-Seignanx relève du territoire des"
        " Pyrénées-Atlantiques et du Seignanx.",
    ),
    Territoire("Haut-Rhin", ("68",), {2024: 5.07, 2025: 5.15, 2026: 5.20}),
    Territoire("Haute-Marne", ("52",), {2025: 5.32, 2026: 5.40}),
    Territoire("Haute-Saône", ("70",), {2024: 5.00, 2025: 5.12, 2026: 5.22}),
    Territoire("Haute-Savoie", ("74",), {2024: 5.22, 2025: 5.40, 2026: 5.48}),
    Territoire("Hautes-Pyrénées", ("65",), {2025: 5.78, 2026: 5.86}),
    Territoire(
        "Hérault, Aude et Pyrénées-Orientales",
        ("34", "11", "66"),
        {2024: 5.17, 2025: 5.40},
    ),
    Territoire("Ille-et-Vilaine et Morbihan", ("35", "56"), {2024: 5.00, 2026: 5.08}),
    Territoire("Indre", ("36",), {2024: 6.22, 2025: 6.29}),
    Territoire("Indre-et-Loire", ("37",), {2024: 6.03, 2025: 6.12, 2026: 6.23}),
    Territoire(
        "Isère et Hautes-Alpes",
        ("38", "05"),
        {2024: 5.40, 2025: 5.50, 2026: 5.61},
        "Isère : le canton de Pont-de-Chéruy et la commune de La Verpillière"
        " relèvent du territoire du Rhône.",
    ),
    Territoire("Jura", ("39",), {2024: 5.00, 2025: 5.12, 2026: 5.22}),
    Territoire("Limousin", ("19", "23", "87"), {2025: 5.72, 2026: 5.78}),
    Territoire("Loire et arrondissement d'Yssingeaux", ("42",), {2025: 5.40, 2026: 5.48}),
    Territoire(
        "Loire-Atlantique",
        ("44",),
        {2026: 6.29},
        "La commune de Saint-Nicolas-de-Redon relève du territoire d'Ille-et-Vilaine"
        " et du Morbihan.",
    ),
    Territoire("Loiret", ("45",), {2024: 6.03, 2025: 6.12, 2026: 6.23}),
    Territoire("Loir-et-Cher", ("41",), {2026: 6.26}),
    Territoire("Lot-et-Garonne", ("47",), {2024: 5.80, 2026: 5.95}),
    Territoire("Maine-et-Loire", ("49",), {2024: 5.70, 2025: 5.75}),
    Territoire("Manche", ("50",), {2025: 5.60, 2026: 5.75}),
    Territoire("Marne", ("51",), {2025: 5.22, 2026: 5.30}),
    Territoire("Mayenne", ("53",), {2024: 5.30, 2025: 5.50, 2026: 5.57}),
    Territoire("Meurthe-et-Moselle", ("54",), {2024: 5.30, 2025: 5.32}),
    Territoire("Meuse", ("55",), {2024: 5.27, 2025: 5.32}),
    Territoire(
        "Midi-Pyrénées",
        ("09", "12", "31", "32", "46", "81", "82"),
        {2024: 5.20, 2025: 5.38},
    ),
    Territoire("Moselle", ("57",), {2024: 5.20, 2025: 5.27}),
    Territoire("Nièvre", ("58",), {2024: 5.17, 2025: 5.31, 2026: 5.41}),
    #: Regroupement de Midi-Pyrénées et de l'Hérault, l'Aude et les
    #: Pyrénées-Orientales en 2026 : remplace leurs deux valeurs à partir de 2026.
    Territoire(
        "Occitanie",
        ("09", "12", "31", "32", "46", "81", "82", "34", "11", "66"),
        {2026: 5.47},
    ),
    Territoire("Oise", ("60",), {2024: 5.46, 2025: 5.55, 2026: 5.65}),
    Territoire("Orne et Calvados", ("61", "14"), {2024: 5.50, 2026: 5.56}),
    Territoire("Pas-de-Calais", ("62",), {2025: 4.60, 2026: 4.80}),
    Territoire("Pyrénées-Atlantiques et Seignanx", ("64",), {2025: 5.90}),
    Territoire(
        "Région parisienne",
        ("75", "78", "91", "92", "93", "94", "95"),
        {2024: 5.20, 2025: 5.24, 2026: 5.29},
    ),
    Territoire("Rhône", ("69",), {2024: 4.45, 2025: 4.75, 2026: 5.10}),
    Territoire("Saône-et-Loire", ("71",), {2024: 5.70, 2025: 5.77, 2026: 5.86}),
    Territoire("Sarthe", ("72",), {2024: 5.48, 2025: 5.60, 2026: 5.67}),
    Territoire("Savoie", ("73",), {2024: 5.40, 2025: 5.50, 2026: 5.56}),
    Territoire(
        "Somme",
        ("80",),
        {2024: 5.70, 2025: 5.80, 2026: 5.87},
        "Les anciens cantons d'Ault, Friville-Escarbotin, Gamaches, Moyenneville,"
        " Saint-Valery-sur-Somme et la commune de Hautvillers-Ouville forment le"
        " territoire du Vimeu.",
    ),
    Territoire("Var", ("83",), {2024: 5.00, 2025: 5.06, 2026: 5.13}),
    Territoire("Vaucluse", ("84",), {2024: 5.00, 2025: 5.06, 2026: 5.13}),
    Territoire("Vendée", ("85",), {2026: 5.57}),
    Territoire("Vienne", ("86",), {2024: 5.67, 2025: 5.77, 2026: 5.85}),
    Territoire("Vosges", ("88",), {2024: 5.03, 2025: 5.12}),
    Territoire("Yonne", ("89",), {2024: 5.17, 2025: 5.31, 2026: 5.41}),
)

#: Territoires sans département propre (une partie du Nord, de la Seine-Maritime,
#: de la Somme, du Doubs) : connus pour l'écran, jamais choisis d'office.
TERRITOIRES_SANS_DEPARTEMENT_3248: tuple[Territoire, ...] = (
    Territoire("Flandre maritime", (), {2024: 5.30, 2026: 5.46}),
    Territoire("Flandre-Douaisis", (), {2025: 4.60, 2026: 4.80}),
    Territoire("Maubeuge (arrondissement d'Avesnes)", (), {2024: 4.63, 2025: 4.80, 2026: 4.90}),
    Territoire("Valenciennes et Cambrai", (), {2024: 4.46, 2025: 4.60, 2026: 4.73}),
    Territoire("Arrondissement du Havre", (), {2024: 5.97, 2025: 6.02, 2026: 6.07}),
    Territoire("Rouen et Dieppe", (), {2024: 5.90, 2025: 5.93, 2026: 5.98}),
    Territoire("Vimeu", (), {2024: 6.10, 2025: 6.16, 2026: 6.20}),
)

#: Départements partagés entre plusieurs territoires sans territoire principal.
DEPARTEMENTS_PARTAGES_3248: dict[str, str] = {
    "59": (
        "Le Nord se partage entre la Flandre maritime, la Flandre-Douaisis,"
        " Maubeuge et Valenciennes-Cambrai"
    ),
    "76": "La Seine-Maritime se partage entre l'arrondissement du Havre et Rouen-Dieppe",
}
