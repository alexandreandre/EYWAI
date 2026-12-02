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

from app.modules.dsn_import.domain.contrat_courant import CLE_SIGNALEMENT
from app.modules.dsn_import.domain.model import DsnFile, ParsedDsnSet
from app.modules.dsn_import.domain.user_messages import build_anomaly

NATURE_MENSUELLE = "01"
TYPE_ANNULE = "04"
#: 03 annule et remplace intégral, 05 annule et remplace sans individu.
TYPES_ANNULE_ET_REMPLACE = frozenset({"03", "05"})
RUBRIQUE_FRACTION = "S20.G00.05.003"
#: Anomalie bloquante : le serveur refuse aussi la validation (service.begin_commit).
CODE_DECLARATIONS_DU_MEME_MOIS = "declarations_du_meme_mois"
#: Date de constitution du fichier : deux exports d'une même déclaration ne diffèrent que par elle.
RUBRIQUE_DATE_DE_CONSTITUTION = "S20.G00.05.007"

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
        return build_anomaly(CODE_DECLARATIONS_DU_MEME_MOIS, message, severity="blocking")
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
        if not str(r.rubrique).startswith("S10.") and r.rubrique != RUBRIQUE_DATE_DE_CONSTITUTION
    )


def _nirs(dsn_file: DsnFile) -> set[str]:
    return {
        (ind.nir or ind.identifiant or "").strip()
        for etab in ParsedDsnSet._etablissements_from_file(dsn_file)
        for ind in etab.individus
    } - {""}


def retenir_les_declarations(parsed: ParsedDsnSet) -> list[dict[str, Any]]:
    """Garde dans `parsed.files` une déclaration par établissement, mois et fraction,
    et rend les anomalies qui disent chaque fichier écarté."""
    anomalies: list[dict[str, Any]] = []
    mensuelles: list[DsnFile] = []
    signalements: list[DsnFile] = []
    for f in parsed.files:
        nature = _code(f.declaration.nature)
        type_decl = _code(f.declaration.type_declaration)
        if type_decl == TYPE_ANNULE and (not nature or nature == NATURE_MENSUELLE):
            anomalies.append(
                _anomalie(
                    f"{f.file_name} : déclaration « annule » ({_mois(f)}). Une DSN mensuelle ne "
                    "s'annule pas, elle se remplace (« annule et remplace ») : le fichier n'est pas lu."
                )
            )
            continue
        (signalements if nature and nature != NATURE_MENSUELLE else mensuelles).append(f)

    # Un signalement n'est lu que si la DSN mensuelle de son mois n'est pas déposée :
    # elle reprend alors ses informations. Sinon (fin de contrat d'octobre déposée avec
    # les DSN de janvier à septembre), il donne la sortie ou l'arrêt, sans cumuls
    # (relecture du 02/12 : écarté, le salarié restait actif et payé).
    mois_deposes = {_cle(f)[:2] for f in mensuelles}
    # Une annulation ne vise que les salariés qu'elle déclare (relecture du 02/12 :
    # l'annulation de la fin de contrat de A écartait aussi celle de B).
    annules: dict[tuple, set[str]] = {}
    for f in signalements:
        if _code(f.declaration.type_declaration) == TYPE_ANNULE:
            annules.setdefault((_cle(f)[:2], _code(f.declaration.nature)), set()).update(_nirs(f))
    gardes: list[DsnFile] = []
    for f in signalements:
        nature = _code(f.declaration.nature)
        quoi = _NATURES.get(nature, f"une déclaration de nature {nature}")
        if _code(f.declaration.type_declaration) == TYPE_ANNULE or (
            _nirs(f) & annules.get((_cle(f)[:2], nature), set())
        ):
            anomalies.append(_anomalie(f"{f.file_name} : {quoi}, annulé(e) dans le dépôt : pas lu."))
        elif _cle(f)[:2] in mois_deposes:
            anomalies.append(
                _anomalie(
                    f"{f.file_name} : {quoi}, pas une DSN mensuelle. Il n'est pas lu : la DSN "
                    f"mensuelle de {_mois(f)} reprend ses informations."
                )
            )
        else:
            anomalies.append(
                _anomalie(
                    f"{f.file_name} : {quoi}. La DSN mensuelle de {_mois(f)} n'est pas déposée : "
                    "il est lu pour la sortie ou l'absence qu'il déclare, sans cumuls."
                )
            )
            gardes.append(f)
            for etab in ParsedDsnSet._etablissements_from_file(f):
                for ind in etab.individus:
                    for contrat in ind.contrats:
                        contrat.rubriques[CLE_SIGNALEMENT] = nature

    groupes: dict[tuple[str, str, str], list[DsnFile]] = {}
    for f in mensuelles:
        groupes.setdefault(_cle(f), []).append(f)

    gardees: list[DsnFile] = list(gardes)
    for fichiers in groupes.values():
        # Copies identiques (même fichier déposé deux fois, ou réexporté un autre jour) :
        # une seule est lue, quel que soit son type.
        uniques: list[DsnFile] = []
        vus: set = set()
        for f in fichiers:
            if _contenu(f) not in vus:
                vus.add(_contenu(f))
                uniques.append(f)
        mois = _mois(fichiers[0])
        if len(uniques) < len(fichiers):
            anomalies.append(
                _anomalie(
                    f"DSN de {mois} déposée plusieurs fois à l'identique "
                    f"({', '.join(f.file_name for f in fichiers)}) : lue une seule fois."
                )
            )
        if len(uniques) == 1:
            gardees.append(uniques[0])
            continue
        remplacantes = [
            f for f in uniques if _code(f.declaration.type_declaration) in TYPES_ANNULE_ET_REMPLACE
        ]
        if len(remplacantes) == 1:
            retenue = remplacantes[0]
            autres = ", ".join(f.file_name for f in uniques if f is not retenue)
            anomalies.append(
                _anomalie(
                    f"DSN de {mois} : la version « annule et remplace » ({retenue.file_name}) est "
                    f"lue ; {autres} qu'elle remplace ne l'est pas."
                )
            )
            gardees.append(retenue)
            continue
        fichiers = uniques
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
