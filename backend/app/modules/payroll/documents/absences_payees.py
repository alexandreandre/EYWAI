"""Les jours d'absence payés du mois, dits un par un au bulletin (retour du 28/12/2026).

Un RTT, un repos compensateur, une récupération ou un JTC ne retient rien : le
moteur n'écrit aucune ligne, et le bulletin ne disait pas que le salarié était
absent. Chaque jour a désormais sa ligne d'information, sa date et sa nature
(« RTT 26/10 », « RTT 27/10 (matin, 0,5 jour) »), sans montant : ni le brut, ni
la DSN, ni les exports n'en dépendent. Une absence qui a déjà ses lignes
(congés payés, arrêt, événement familial, sans solde…) n'est pas redite.

Mois civil du bulletin : un jour ne se lit que sur un bulletin, quelle que soit
la fenêtre des variables de la société.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

#: Clé du bulletin et de la saisie du mois (`saisies/MM.json`), posée seulement
#: s'il y a un jour à dire : les autres bulletins restent identiques à la clé.
CLE_ABSENCES_PAYEES = "absences_payees"

#: Demandes validées qui n'écrivent jamais le calendrier (recap_conges.py).
_DEMANDES_HORS_CALENDRIER = {"jtc": "JTC", "repos_senior": "Repos senior"}
#: Demandes dont le détail (demi-journée, heures) n'est pas au calendrier.
_DEMANDES_A_RELIRE = {*_DEMANDES_HORS_CALENDRIER, "recuperation_modulation"}
_DEMI_JOURNEES = {"matin": "matin", "apres_midi": "après-midi"}


def _nombre(valeur: Any) -> float | None:
    try:
        return float(valeur) if valeur is not None and not isinstance(valeur, bool) else None
    except (TypeError, ValueError):
        return None


def _nature_du_jour(jour: Mapping[str, Any], iso: str, repos: frozenset[str]) -> str | None:
    """La nature d'un jour de calendrier payé sans ligne au bulletin, sinon None."""
    type_jour = str(jour.get("type") or "")
    if type_jour == "rtt":
        return "RTT"
    if type_jour == "conge":
        # Un « Congé » du calendrier sans demande de repos validée : rien n'est inventé.
        return "Repos compensateur" if iso in repos else "Congé"
    if type_jour == "conges_payes" and jour.get("source_absence") == "recuperation_modulation":
        return "Récupération"
    if type_jour == "absence_justifiee":
        return "Absence justifiée"
    return None


def demandes_a_relire(demandes: Iterable[Mapping[str, Any]]) -> bool:
    """Une demande dont il faut lire la demi-journée ou les heures (une lecture de plus)."""
    return any(str(d.get("type") or "") in _DEMANDES_A_RELIRE for d in demandes or [])


def absences_payees_du_mois(
    prevus: Iterable[Mapping[str, Any]],
    demandes: Iterable[Mapping[str, Any]],
    year: int,
    month: int,
) -> list[dict[str, Any]]:
    """Un élément par jour : `date`, `nature`, et `demi_journee`, `jours` ou `heures`."""
    demandes = list(demandes or [])
    repos = frozenset(
        str(j)[:10]
        for d in demandes
        if d.get("type") == "repos_compensateur"
        for j in d.get("selected_days") or []
    )
    par_jour: dict[tuple[str, str], dict[str, Any]] = {}
    for jour in prevus or []:
        if not isinstance(jour, Mapping) or (jour.get("annee"), jour.get("mois")) != (year, month):
            continue
        if not isinstance(jour.get("jour"), int):
            continue
        iso = f"{year:04d}-{month:02d}-{jour['jour']:02d}"
        nature = _nature_du_jour(jour, iso, repos)
        if nature is None:
            continue
        absence: dict[str, Any] = {"date": iso, "nature": nature}
        demi = _DEMI_JOURNEES.get(str(jour.get("demi_journee") or ""))
        quotite = _nombre(jour.get("quotite_absence"))
        if demi:
            absence["demi_journee"] = demi
        absence["jours"] = quotite if quotite and 0 < quotite <= 1 else 0.5 if demi else 1.0
        if nature == "Absence justifiée" and _nombre(jour.get("heures")):
            absence["heures"] = _nombre(jour.get("heures"))
        par_jour[(iso, nature)] = absence
    prefixe = f"{year:04d}-{month:02d}-"
    for demande in demandes:
        type_demande = str(demande.get("type") or "")
        demis = demande.get("demi_journees") if isinstance(demande.get("demi_journees"), Mapping) else {}
        heures = demande.get("heures_par_jour") if isinstance(demande.get("heures_par_jour"), Mapping) else {}
        for iso in sorted({str(j)[:10] for j in demande.get("selected_days") or []}):
            if not iso.startswith(prefixe):
                continue
            if type_demande in _DEMANDES_HORS_CALENDRIER:
                nature = _DEMANDES_HORS_CALENDRIER[type_demande]
                demi = _DEMI_JOURNEES.get(str((demis or {}).get(iso) or ""))
                par_jour[(iso, nature)] = {
                    "date": iso, "nature": nature, "jours": 0.5 if iso in (demis or {}) else 1.0,
                    **({"demi_journee": demi} if demi else {}),
                }
            elif type_demande == "recuperation_modulation" and _nombre((heures or {}).get(iso)):
                # Prise en heures : le calendrier garde le jour travaillé.
                par_jour[(iso, "Récupération")] = {
                    "date": iso, "nature": "Récupération", "heures": _nombre((heures or {}).get(iso)),
                }
    return [par_jour[cle] for cle in sorted(par_jour)]


def _virgule(valeur: float) -> str:
    return f"{round(float(valeur), 2):g}".replace(".", ",")


def libelle_de_l_absence(absence: Mapping[str, Any]) -> str:
    """« RTT 26/10 », « RTT 27/10 (matin, 0,5 jour) », « Récupération 28/10 (0,5 h) »."""
    iso = str(absence.get("date") or "")
    texte = f"{absence.get('nature')} {iso[8:10]}/{iso[5:7]}"
    if absence.get("heures"):
        return f"{texte} ({_virgule(absence['heures'])} h)"
    jours = float(absence.get("jours") or 1.0)
    precisions = [str(absence["demi_journee"])] if absence.get("demi_journee") else []
    if jours < 1:
        precisions.append(f"{_virgule(jours)} jour")
    return f"{texte} ({', '.join(precisions)})" if precisions else texte


def lire_absences_payees(
    client: Any, employee_id: str, prevus: Iterable[Mapping[str, Any]],
    demandes: Iterable[Mapping[str, Any]], year: int, month: int,
    *, contrat: tuple[date | None, date | None] = (None, None),
) -> list[dict[str, Any]]:
    """Les absences payées du mois, en relisant la demi-journée et les heures des
    demandes seulement quand une demande du salarié en porte. Un jour d'avant l'entrée
    ou d'après la sortie n'est pas payé par ce contrat : il n'est pas dit."""
    demandes = list(demandes or [])
    if demandes_a_relire(demandes):
        demandes = (
            client.table("absence_requests")
            .select("type, selected_days, demi_journees, heures_par_jour")
            .eq("employee_id", employee_id)
            .eq("status", "validated")
            .execute()
        ).data or []
    entree, sortie = contrat
    return [
        a for a in absences_payees_du_mois(prevus, demandes, year, month)
        if (entree is None or a["date"] >= entree.isoformat())
        and (sortie is None or a["date"] <= sortie.isoformat())
    ]
