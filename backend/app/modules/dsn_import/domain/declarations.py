"""Une déclaration par établissement et par mois dans un dépôt de plusieurs DSN (02/12/2026).

Norme DSN (cahier technique 2027.1, bloc S20.G00.05 ; fiche net-entreprises n° 749) :

- nature (S20.G00.05.001) : 01 DSN mensuelle ; 04 arrêt de travail, 05 reprise,
  07 fin de contrat (FCTU), 08 amorçage, 10 embauche : des signalements ; 09 DSN
  de substitution, émise par l'Urssaf ou la MSA ;
- type (S20.G00.05.002) : 01 normale, 02 normale sans individu, 03 annule et
  remplace intégral, 04 annule (interdit pour une DSN mensuelle), 05 annule et
  remplace sans individu ;
- fraction (S20.G00.05.003) : « 11 » pour une déclaration d'un seul morceau ;
  « 21 » et « 22 » pour deux fractions du même mois, qui se complètent.

Avant, chaque fichier déposé comptait : une DSN de mars et sa version « annule et
remplace » versaient leurs contrats l'une sur l'autre, et la fiche prenait celle
que l'ordre des fichiers mettait en dernier ; un signalement de fin de contrat
déposé avec les DSN mensuelles doublait les sommes du mois. Désormais le dépôt ne
lit qu'une déclaration par établissement, mois et fraction : la version « annule
et remplace » l'emporte ; les signalements sont écartés, car la DSN mensuelle
reprend leurs informations ; deux DSN normales différentes pour le même mois
arrêtent le dépôt (rien n'est deviné). Chaque fichier écarté est dit à l'aperçu.
"""

from __future__ import annotations

from typing import Any

from app.modules.dsn_import.domain.model import DsnFile, ParsedDsnSet
from app.modules.dsn_import.domain.user_messages import build_anomaly

NATURE_MENSUELLE = "01"
TYPE_ANNULE = "04"
#: 03 annule et remplace intégral, 05 annule et remplace sans individu.
TYPES_ANNULE_ET_REMPLACE = frozenset({"03", "05"})
RUBRIQUE_FRACTION = "S20.G00.05.003"

_NATURES = {
    "04": "un signalement d'arrêt de travail",
    "05": "un signalement de reprise après arrêt",
    "07": "un signalement de fin de contrat",
    "08": "un signalement d'amorçage",
    "09": "une DSN de substitution (émise par l'Urssaf)",
    "10": "une déclaration préalable à l'embauche",
}


def _code(valeur: str) -> str:
    v = (valeur or "").strip()
    return v.zfill(2) if v.isdigit() else v


def _anomalie(message: str, *, bloquante: bool = False) -> dict[str, Any]:
    if bloquante:
        return build_anomaly("declarations_du_meme_mois", message, severity="blocking")
    return build_anomaly("declaration_ecartee", message, severity="warning")


def _mois(dsn_file: DsnFile) -> str:
    periode = ParsedDsnSet._period_from_file(dsn_file) or ""
    return f"{periode[5:7]}/{periode[:4]}" if len(periode) >= 7 else "mois inconnu"


def _cle(dsn_file: DsnFile) -> tuple[str, str, str]:
    siret = ""
    for etab in ParsedDsnSet._etablissements_from_file(dsn_file):
        siret = ParsedDsnSet._resolve_etab_siret(etab, dsn_file)
        if siret:
            break
    fraction = (
        dsn_file.declaration.rubriques.get(RUBRIQUE_FRACTION) or "11"
    ).strip() or "11"
    return siret, ParsedDsnSet._period_from_file(dsn_file) or "", fraction


def _contenu(dsn_file: DsnFile) -> tuple[tuple[str, str], ...]:
    """Les rubriques de la déclaration, hors en-tête d'envoi (S10)."""
    return tuple(
        (r.rubrique, r.valeur)
        for r in dsn_file.raw_rubriques
        if not str(r.rubrique).startswith("S10.")
    )


def retenir_les_declarations(parsed: ParsedDsnSet) -> list[dict[str, Any]]:
    """Garde dans `parsed.files` une déclaration par établissement, mois et fraction,
    et rend les anomalies qui disent chaque fichier écarté."""
    anomalies: list[dict[str, Any]] = []
    mensuelles: list[DsnFile] = []
    for f in parsed.files:
        nature = _code(f.declaration.nature)
        type_decl = _code(f.declaration.type_declaration)
        if nature and nature != NATURE_MENSUELLE:
            quoi = _NATURES.get(nature, f"une déclaration de nature {nature}")
            anomalies.append(
                _anomalie(
                    f"{f.file_name} : {quoi}, pas une DSN mensuelle. Il n'est pas lu : la DSN "
                    f"mensuelle de {_mois(f)} reprend ses informations."
                )
            )
            continue
        if type_decl == TYPE_ANNULE:
            anomalies.append(
                _anomalie(
                    f"{f.file_name} : déclaration « annule » ({_mois(f)}). Une DSN mensuelle ne "
                    "s'annule pas, elle se remplace (« annule et remplace ») : le fichier n'est pas lu."
                )
            )
            continue
        mensuelles.append(f)

    groupes: dict[tuple[str, str, str], list[DsnFile]] = {}
    for f in mensuelles:
        groupes.setdefault(_cle(f), []).append(f)

    gardees: list[DsnFile] = []
    for fichiers in groupes.values():
        if len(fichiers) == 1:
            gardees.append(fichiers[0])
            continue
        mois = _mois(fichiers[0])
        remplacantes = [
            f
            for f in fichiers
            if _code(f.declaration.type_declaration) in TYPES_ANNULE_ET_REMPLACE
        ]
        if len(remplacantes) == 1:
            retenue = remplacantes[0]
            autres = ", ".join(f.file_name for f in fichiers if f is not retenue)
            anomalies.append(
                _anomalie(
                    f"DSN de {mois} : la version « annule et remplace » ({retenue.file_name}) est "
                    f"lue ; {autres} qu'elle remplace ne l'est pas."
                )
            )
            gardees.append(retenue)
            continue
        if not remplacantes and len({_contenu(f) for f in fichiers}) == 1:
            anomalies.append(
                _anomalie(
                    f"DSN de {mois} déposée {len(fichiers)} fois ({', '.join(f.file_name for f in fichiers)}) : "
                    "lue une seule fois."
                )
            )
            gardees.append(fichiers[0])
            continue
        quoi = (
            "plusieurs versions « annule et remplace »"
            if remplacantes
            else "plusieurs DSN normales différentes, sans « annule et remplace »"
        )
        anomalies.append(
            _anomalie(
                f"DSN de {mois} : {quoi} pour le même établissement "
                f"({', '.join(f.file_name for f in fichiers)}). Martine ne devine pas laquelle "
                "est la bonne : retirez celles qui ont été remplacées, puis déposez à nouveau.",
                bloquante=True,
            )
        )
        gardees.extend(fichiers)

    parsed.files = [f for f in parsed.files if any(f is g for g in gardees)]
    return anomalies
