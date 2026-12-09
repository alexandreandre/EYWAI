"""Le bulletin en détail, ligne par ligne, pour l'écran et l'impression détaillée.

Retour d'une gestionnaire de paie (04/12/2026) : « Sur Silae, j'ai tout à
l'écran, tout détaillé avec toutes les lignes, toutes les cotisations » ; « il
n'y a pas les bases » ; « les compteurs de congés, à l'écran […] le nombre
d'heures aussi ».

Fonction pure, comme `bulletin_view` : tout vient du bulletin enregistré
(`payslips.payslip_data`), lu tel quel. Rien n'est recalculé ; une valeur que
le bulletin n'a pas reste `None` (l'écran écrit « — »), jamais un zéro
inventé. Seules additions : les heures du mois, sommes des quantités des
lignes du bulletin, chacune dite avec sa source.

Le bulletin imprimé regroupe « Autres contributions » en une ligne (C. trav.
R3243-2) ; le détail garde chaque ligne, chaque taux salarial et patronal.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.modules.payroll.domain.net_avant_impot_imprime import net_avant_impot_imprime
from app.modules.payroll.documents.bulletin_view import (
    LIBELLES_CEGID,
    _colonne_conges,
    _date_fr,
    _lignes_hors_brut,
    construire_compteurs,
)
from app.modules.payroll.domain.heures_de_conges import heures_de_conges
from app.modules.payroll.domain.libelle_affiche import libelle_sans_origine

MOIS_LONGS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)

#: Lignes de brut, dans l'ordre du bulletin imprimé (`construire_lignes`).
#: `details_maintien` n'est pas relu : ses lignes sont déjà dans les absences.
SOURCES_DU_BRUT = (
    ("calcul_du_brut", "brut"),
    ("details_conges", "conges"),
    ("details_absences", "absences"),
)

AIDE_HEURES = (
    "Heures lues sur les lignes du bulletin (quantités), additionnées ; "
    "rien n'est recalculé."
)


def _nombre(valeur: Any) -> float | None:
    """Le nombre enregistré, ou None si le bulletin n'en a pas."""
    if valeur is None or isinstance(valeur, bool):
        return None
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def _pourcentage(taux: Any) -> float | None:
    """Taux de cotisation enregistré en fraction (0,069) → pourcentage (6,9)."""
    nombre = _nombre(taux)
    return None if nombre is None else round(nombre * 100, 4)


def _dict(valeur: Any) -> dict[str, Any]:
    return valeur if isinstance(valeur, dict) else {}


def _liste(valeur: Any) -> list[dict[str, Any]]:
    return [x for x in valeur if isinstance(x, dict)] if isinstance(valeur, list) else []


# --- En-tête ------------------------------------------------------------------


def _entete(bulletin: dict[str, Any]) -> dict[str, Any]:
    en_tete = _dict(bulletin.get("en_tete"))
    salarie = _dict(en_tete.get("salarie"))
    entreprise = _dict(en_tete.get("entreprise"))
    mois, annee = en_tete.get("mois"), en_tete.get("annee")
    try:
        periode = f"{MOIS_LONGS[int(mois) - 1]} {int(annee)}"
    except (TypeError, ValueError, IndexError):
        periode = str(en_tete.get("periode") or "")
    nom = str(
        salarie.get("nom_complet")
        or " ".join(p for p in (salarie.get("prenom"), salarie.get("nom")) if p)
        or ""
    ).strip()
    return {
        "periode": periode,
        "salarie": nom or None,
        "matricule": salarie.get("matricule") or None,
        "emploi": salarie.get("emploi") or None,
        "statut": salarie.get("statut") or None,
        "type_contrat": salarie.get("type_contrat") or None,
        "entreprise": entreprise.get("raison_sociale") or None,
        "du": _date_fr(en_tete.get("date_debut_periode")) or None,
        "au": _date_fr(en_tete.get("date_fin_periode")) or None,
        "paiement": _date_fr(en_tete.get("date_paiement")) or None,
    }


# --- Brut ---------------------------------------------------------------------


def _ligne_de_brut(source: dict[str, Any], origine: str) -> dict[str, Any]:
    texte = source.get("explication")
    return {
        "libelle": libelle_sans_origine(source.get("libelle")),
        "quantite": _nombre(source.get("quantite")),
        "taux": _nombre(source.get("taux")),
        "gain": _nombre(source.get("gain")),
        "retenue": _nombre(source.get("perte")),
        "explication": str(texte) if texte else None,
        # « Heures sup mises au compteur » : une ligne d'information, sans montant.
        "information": bool(source.get("is_informative")),
        "sous_total": bool(source.get("is_sous_total")),
        "corrigee": isinstance(source.get("correction"), dict),
        "origine": origine,
    }


def _brut(bulletin: dict[str, Any]) -> dict[str, Any]:
    lignes = [
        _ligne_de_brut(detail, origine)
        for cle, origine in SOURCES_DU_BRUT
        for detail in _liste(bulletin.get(cle))
    ]
    return {"lignes": lignes, "total": _nombre(bulletin.get("salaire_brut"))}


# --- Cotisations --------------------------------------------------------------


def _ligne_de_cotisation(source: dict[str, Any]) -> dict[str, Any]:
    return {
        "libelle": libelle_sans_origine(source.get("libelle")),
        "coti_id": source.get("coti_id") or None,
        "base": _nombre(source.get("base")),
        "taux_salarial": _pourcentage(source.get("taux_salarial")),
        "montant_salarial": _nombre(source.get("montant_salarial")),
        "taux_patronal": _pourcentage(source.get("taux_patronal")),
        "montant_patronal": _nombre(source.get("montant_patronal")),
        "corrigee": isinstance(source.get("correction"), dict),
    }


def _cotisations(bulletin: dict[str, Any]) -> dict[str, Any]:
    rubriques = []
    for rubrique in _liste(bulletin.get("cotisations_officielles")):
        code = str(rubrique.get("code") or "")
        rubriques.append(
            {
                "code": code or None,
                "libelle": LIBELLES_CEGID.get(code) or str(rubrique.get("libelle") or "").upper(),
                "lignes": [_ligne_de_cotisation(l) for l in _liste(rubrique.get("lignes"))],
                "total_salarial": _nombre(rubrique.get("total_salarial")),
                "total_patronal": _nombre(rubrique.get("total_patronal")),
            }
        )
    structure = _dict(bulletin.get("structure_cotisations"))
    return {
        "rubriques": rubriques,
        "total_salarial": _nombre(structure.get("total_salarial")),
        "total_patronal": _nombre(structure.get("total_patronal")),
    }


# --- Net ----------------------------------------------------------------------


def _net(bulletin: dict[str, Any]) -> dict[str, Any]:
    synthese = _dict(bulletin.get("synthese_net"))
    pied = _dict(bulletin.get("pied_de_page"))
    lignes = [
        {"libelle": "Net à payer avant impôt sur le revenu", "montant": _nombre(net_avant_impot_imprime(bulletin))},
        {"libelle": "Montant net social", "montant": _nombre(synthese.get("montant_net_social"))},
        {"libelle": "Net imposable", "montant": _nombre(synthese.get("net_imposable"))},
    ]
    if "montant_net_hs_exonerees" in synthese:
        lignes.append(
            {
                "libelle": "dont heures supplémentaires exonérées (net)",
                "montant": _nombre(synthese.get("montant_net_hs_exonerees")),
            }
        )
    apres = [
        {
            "libelle": str(ligne.get("libelle") or ""),
            "quantite": _nombre(ligne.get("base")),
            "taux": _nombre(ligne.get("taux")),
            "montant": _nombre(ligne.get("montant_salarial")),
        }
        for ligne in _lignes_hors_brut(bulletin)
    ]
    impot = _dict(synthese.get("impot_prelevement_a_la_source"))
    return {
        "lignes": lignes,
        "apres_cotisations": apres,
        "impot": {
            "base": _nombre(impot.get("base")),
            # Enregistré en pourcentage (4,1 pour 4,1 %).
            "taux": _nombre(impot.get("taux")),
            "montant": _nombre(impot.get("montant")),
        },
        "net_a_payer": _nombre(bulletin.get("net_a_payer")),
        "cout_employeur": _nombre(pied.get("cout_total_employeur")),
        "allegements": _nombre(pied.get("total_allegements_patronaux", pied.get("total_exonerations"))),
    }


# --- Compteurs ----------------------------------------------------------------

_COLONNES_CP = ("CP N-1", "CP N")


def _unite(titre: str) -> str:
    return "h" if "(h)" in titre else "j"


def _colonne_cp_absente(titre: str) -> dict[str, Any]:
    return {"titre": titre, "acquis": None, "pris": None, "solde": None}


def _compteurs(bulletin: dict[str, Any]) -> dict[str, Any] | None:
    """Les compteurs tels que le bulletin les imprime (fin de mois), CP N-1 et N
    toujours présents : « — » quand le bulletin ne les porte pas."""
    solde = _dict(_dict(bulletin.get("pied_de_page")).get("solde_conges"))
    imprimes = construire_compteurs(bulletin)
    if not solde or imprimes is None:
        return None
    cles_cp = {"CP N-1": "conges_payes_periode_precedente", "CP N": "conges_payes"}
    colonnes: list[dict[str, Any]] = []
    for titre in _COLONNES_CP:
        compteur = solde.get(cles_cp[titre])
        colonne = (
            _colonne_conges(titre, compteur) if isinstance(compteur, dict) else _colonne_cp_absente(titre)
        )
        colonne["periode"] = _dict(compteur).get("periode") or None
        colonnes.append(colonne)
    for colonne in imprimes["colonnes"]:
        if colonne["titre"] in _COLONNES_CP:
            continue
        colonnes.append({**colonne, "periode": None})
    for colonne in colonnes:
        colonne["unite"] = _unite(colonne["titre"])
    return {
        "date_reference": imprimes.get("date_reference") or None,
        "colonnes": colonnes,
        "notes": list(imprimes.get("notes") or []),
    }


# --- Heures du mois -----------------------------------------------------------


def _somme(lignes: Iterable[dict[str, Any]]) -> float | None:
    quantites = [_nombre(l.get("quantite")) for l in lignes]
    quantites = [q for q in quantites if q is not None]
    return round(sum(quantites), 2) if quantites else None


def _libelle(ligne: dict[str, Any]) -> str:
    return str(ligne.get("libelle") or "").strip()


def heures_du_mois(bulletin: dict[str, Any]) -> list[dict[str, Any]]:
    """Les heures du mois lues sur les lignes : {libelle, valeur, unite, aide}.

    `valeur` None : le bulletin n'a pas la ligne (l'écran écrit « — »)."""
    brut = _liste(bulletin.get("calcul_du_brut"))
    absences = _liste(bulletin.get("details_absences"))
    forfait = bool(bulletin.get("forfait_jours_annuel")) or any(
        _libelle(l).lower().startswith("salaire de base") and "forfait" in _libelle(l).lower() for l in brut
    )

    def heures_sup(prefixe: str) -> float | None:
        return _somme(
            l for l in brut if _libelle(l).startswith(prefixe) and "major" in _libelle(l).lower()
        )

    def ligne(libelle: str, valeur: Any, unite: str = "h", aide: str | None = None) -> dict[str, Any]:
        return {"libelle": libelle, "valeur": valeur, "unite": unite, "aide": aide}

    resultat: list[dict[str, Any]] = []
    if forfait:
        cumuls = _dict(_dict(bulletin.get("cumuls")).get("cumuls"))
        resultat += [
            ligne("Forfait annuel", _nombre(bulletin.get("forfait_jours_annuel")), "j", "Volume du forfait jours."),
            ligne(
                "Jours travaillés depuis janvier",
                _nombre(cumuls.get("jours_travailles_forfait")),
                "j",
                "Cumul tenu par Martine sur les bulletins de l'année.",
            ),
            ligne(
                "Jours d'absence retenus",
                _somme(l for l in absences if _nombre(l.get("perte"))),
                "j",
                "Quantités des lignes d'absence du bulletin.",
            ),
        ]
    else:
        contrat = _somme(l for l in brut if _libelle(l) == "Salaire de base")
        absence_retenue = _somme(
            [l for l in absences if _nombre(l.get("perte"))]
            + [
                l
                for l in brut
                if _nombre(l.get("perte")) and _libelle(l).startswith(("Absence", "Abs."))
            ]
        )
        conges_payes = heures_de_conges(bulletin)
        travaillees = None
        if contrat is not None:
            # Une absence du mois entier peut dépasser l'horaire (mois de 154 h retenues
            # pour 151,67 h) : jamais d'heures travaillées négatives.
            travaillees = max(round(contrat - (absence_retenue or 0.0) - (conges_payes or 0.0), 2), 0.0)
        resultat += [
            ligne(
                "Heures du contrat (salaire de base)",
                contrat,
                aide="Quantité de la ligne « Salaire de base ».",
            ),
            ligne(
                "Heures d'absence retenues",
                absence_retenue,
                aide="Arrêts, absences non rémunérées ou injustifiées, entrée ou sortie en cours de mois.",
            ),
            ligne("Heures de congés payés", conges_payes, aide="Lignes « Absence congés payés »."),
            ligne(
                "Heures travaillées",
                travaillees,
                aide="Heures du contrat moins les absences et les congés payés du mois ; "
                "heures supplémentaires à part.",
            ),
        ]
    for libelle, prefixe in (
        ("Heures supplémentaires payées", "Heures suppl."),
        ("Heures complémentaires payées", "Heures complémentaires"),
    ):
        valeur = heures_sup(prefixe)
        # Au forfait jours, ni l'une ni l'autre n'existe : pas de ligne « — ».
        if valeur is not None or not forfait:
            resultat.append(ligne(libelle, valeur, aide=f"Lignes « {prefixe} … majorées »."))
    au_compteur = _somme(l for l in brut if _libelle(l).startswith("Heures sup mises au compteur"))
    if au_compteur is not None:
        resultat.append(
            ligne("Heures mises au compteur de récupération", au_compteur, aide="Ligne d'information du bulletin.")
        )
    chomees = _somme(l for l in brut if _libelle(l).startswith("Heures chômées"))
    if chomees is not None:
        resultat.append(ligne("Heures chômées (activité partielle)", chomees, aide="Ligne « Heures chômées »."))
    return resultat


# --- Cumuls de l'année --------------------------------------------------------

#: (clé des cumuls, libellé, unité) dans l'ordre de l'écran.
CUMULS = (
    ("brut_annee_civile", "Brut de l'année", "€"),
    ("net_imposable", "Net imposable de l'année", "€"),
    ("impot_preleve_a_la_source", "Impôt prélevé à la source de l'année", "€"),
    ("heures_remunerees", "Heures rémunérées de l'année", "h"),
    ("heures_supplementaires_remunerees", "Heures supplémentaires de l'année", "h"),
    ("montant_net_hs_exonerees_cumul", "Net des heures sup. exonérées de l'année", "€"),
    ("reduction_generale_patronale", "Réduction générale de l'année", "€"),
)


def _cumuls(bulletin: dict[str, Any], cumuls_en_base: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    from app.modules.payroll.documents.payslip_editor import cumuls_pour_le_rendu

    bloc = _dict(cumuls_pour_le_rendu(bulletin, cumuls_en_base))
    valeurs = _dict(bloc.get("cumuls"))
    if not valeurs:
        return None
    forfait = bool(bulletin.get("forfait_jours_annuel"))
    lignes = []
    for cle, libelle, unite in CUMULS:
        if cle == "brut_annee_civile":
            valeur = valeurs.get("brut_annee_civile", valeurs.get("brut_total"))
        else:
            valeur = valeurs.get(cle)
        if valeur is None:
            continue
        if cle == "heures_remunerees" and forfait:
            libelle = "Heures retenues pour la réduction générale (année)"
        lignes.append({"libelle": libelle, "valeur": _nombre(valeur), "unite": unite})
    return lignes or None


# --- Point d'entrée -----------------------------------------------------------


def construire_detail(
    bulletin: dict[str, Any], cumuls_en_base: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Le bulletin enregistré, tout détaillé : brut, cotisations, net, impôt,
    compteurs, heures et cumuls. `cumuls_en_base` : ceux d'`employee_schedules`
    pour un mois repris sans bloc de cumuls (comme l'aperçu)."""
    bulletin = _dict(bulletin)
    return {
        "entete": _entete(bulletin),
        "brut": _brut(bulletin),
        "cotisations": _cotisations(bulletin),
        "net": _net(bulletin),
        "compteurs": _compteurs(bulletin),
        "heures": heures_du_mois(bulletin),
        "aide_heures": AIDE_HEURES,
        "cumuls": _cumuls(bulletin, cumuls_en_base),
    }
