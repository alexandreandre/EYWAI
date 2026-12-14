"""Mapping DSN -> payloads entreprise / salarié / CC."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.modules.dsn_import.domain.model import (
    ContratBlock,
    EtablissementBlock,
    IndividuBlock,
    ParsedDsnSet,
)
from app.modules.dsn_import.domain.normalize import (
    build_address_dict,
    flatten_company_address,
    map_contract_type,
    map_sexe,
    map_statut_cadre,
    map_temps_partiel_dsn,
    normalize_date_dsn,
)
from app.modules.dsn_import.application.cumuls import extract_monthly_totals
from app.modules.dsn_import.domain.establishment_extract import enrich_establishment_payload
from app.modules.dsn_import.domain.dsn_absence_exit_mapping import (
    BLOC_ARRET,
    BLOC_SUSPENSION,
    bornes_arret,
    bornes_suspension,
    build_absence_payload_from_arret,
    build_absence_payload_from_suspension,
    build_exit_payload_from_fin_contrat,
    derniere_declaration,
    consigne_motif,
    libelle_motif,
    map_arret_motif,
    map_suspension_to_absence,
)
from app.modules.dsn_import.domain.contrat_courant import (
    MOTIF_SANS_010,
    anciennete_declaree,
    debut_de_l_anciennete,
    dernier_contrat,
    salaire_de_base_du_contrat,
    seulement_des_versements_apres_depart,
    versions_du_contrat,
)
from app.modules.dsn_import.domain.psc import (
    PREVOYANCE_DEDUITE_A_VERIFIER,
    PREVOYANCE_TOTAL_PARTAGE,
    PREVOYANCE_TRANCHES_A_VERIFIER,
    a_des_cotisations_psc,
    build_specificites_paie_psc,
)
from app.modules.dsn_import.domain.rubriques import (
    DISPOSITIFS_APPRENTISSAGE,
    R_S21_CTR_MOTIF_RECOURS,
)
from app.modules.dsn_import.application.boeth_import import (
    boeth_preview_columns,
    extract_boeth_from_contrat,
)
from app.modules.employees.domain.rules import is_temps_travail_incoherent

# Champs modifiables en preview (clé payload -> libellé UI)
EDITABLE_FIELDS: Dict[str, Dict[str, str]] = {
    "group": {
        "group_name": "Raison sociale",
        "siren": "SIREN",
    },
    "establishment": {
        "company_name": "Raison sociale",
        "siret": "SIRET",
        "code_naf": "Code NAF",
        "adresse_rue": "Adresse",
        "adresse_code_postal": "Code postal",
        "adresse_ville": "Ville",
        "taux_at_mp": "Taux AT/MP (%)",
        "paie_jour_de_fin": "Jour fin période paie",
        "paie_occurrence": "Occurrence paie",
    },
    "employee": {
        "last_name": "Nom",
        "first_name": "Prénom",
        "nir": "NIR",
        "email": "Email",
        "job_title": "Poste",
        "hire_date": "Date d'embauche",
        "salaire_brut": "Salaire brut mensuel",
        "is_temps_partiel": "Temps partiel",
        "duree_hebdomadaire": "Durée hebdomadaire (h)",
    },
}


REVIEW_REASON_LABELS: Dict[str, str] = {
    "brut_absent": "Brut non extrait de la DSN",
    "nir_incomplet": "NIR absent (NTT ou matricule utilisé)",
    "temps_partiel_incoherent": "Temps partiel détecté sans durée hebdo (< 35 h)",
    "boeth_conflict": "Conflit BOETH — la fiche sera conservée",
    "salaire_a_verifier": "Salaire de base à vérifier (mois incomplet ou estimé)",
    "versement_apres_depart": "Ancien salarié : seulement une prime versée après son départ (dates à vérifier, ou ignorer)",
    "duree_a_verifier": "Durée du travail que Martine ne lit pas dans la DSN : 35 h retenues, à vérifier",
    "anciennete_a_verifier": "Ancienneté déclarée à l'année près ou invraisemblable : à vérifier",
}

#: Unité de la quotité (S21.G00.40.011) que l'import ne sait pas lire : 10 heure,
#: 20 forfait jour et 21 forfait heure le sont ; pour les autres, la fiche prenait
#: 35 h sans rien dire (MAJI, un cadre déclaré « 99 », au forfait dans Martine, 02/12).
UNITES_DE_QUOTITE_NON_LUES = {
    "12": "à la journée",
    "31": "à la pige",
    "32": "à la vacation",
    "33": "à la tâche",
    "34": "au SMIC",
    "35": "à la part",
    "99": "« salarié non concerné » (souvent un dirigeant ou un mandataire)",
}


def compute_review_reasons_from_payload(
    payload: Dict[str, Any],
    *,
    effective_action: str = "create",
    is_existing: bool = False,
) -> List[str]:
    """Motifs nécessitant une relecture RH (non bloquants pour l'import)."""
    reasons: List[str] = []
    salaire = payload.get("salaire_de_base") or {}
    brut = float(salaire.get("valeur") or 0)
    if payload.get("_versement_apres_depart"):
        # Ancien salarié présent par une seule prime : c'est cela qu'il faut dire.
        pass
    elif brut <= 0 and not (is_existing and effective_action == "skip"):
        reasons.append("brut_absent")
    elif salaire.get("a_verifier") and not (is_existing and effective_action == "skip"):
        # Salaire tiré d'un mois incomplet, d'un mois plus ancien ou du brut total :
        # l'aperçu le montre (relecture du 01/12 : le drapeau n'était lu nulle part).
        reasons.append("salaire_a_verifier")
    if payload.get("_versement_apres_depart") and not (is_existing and effective_action == "skip"):
        reasons.append("versement_apres_depart")
    if payload.get("_duree_non_lue") and not (is_existing and effective_action == "skip"):
        reasons.append("duree_a_verifier")
    if payload.get("_anciennete_motif") and not (is_existing and effective_action == "skip"):
        reasons.append("anciennete_a_verifier")
    if not payload.get("nir") and (payload.get("ntt") or payload.get("matricule")):
        reasons.append("nir_incomplet")
    if is_temps_travail_incoherent(
        payload.get("is_temps_partiel"),
        payload.get("duree_hebdomadaire"),
    ):
        reasons.append("temps_partiel_incoherent")
    return reasons


def apply_review_flags(item: Dict[str, Any], *, effective_action: Optional[str] = None) -> None:
    """Met à jour needs_review / review_reasons sur un item salarié."""
    if item.get("item_type") != "employee":
        return
    payload = item.get("mapped_payload") or {}
    action = effective_action or item.get("action") or "create"
    reasons = compute_review_reasons_from_payload(
        payload,
        effective_action=action,
        is_existing=bool(item.get("is_existing")),
    )
    item["needs_review"] = bool(reasons)
    item["review_reasons"] = reasons
    cols = dict(item.get("preview_columns") or {})
    cols["brut"] = (payload.get("salaire_de_base") or {}).get("valeur")
    cols["is_temps_partiel"] = payload.get("is_temps_partiel")
    cols["duree_hebdomadaire"] = payload.get("duree_hebdomadaire")
    boeth = payload.get("_boeth")
    if boeth:
        cols.update(boeth_preview_columns(boeth))
    item["preview_columns"] = cols


def normalize_employee_edits(edits: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise les éditions preview salarié (clé plate salaire_brut -> salaire_de_base)."""
    out = dict(edits)
    if "salaire_brut" in out:
        raw = out.pop("salaire_brut")
        try:
            val = float(str(raw).replace(",", ".").replace(" ", ""))
        except (ValueError, TypeError):
            val = 0.0
        sb = out.get("salaire_de_base")
        if not isinstance(sb, dict):
            sb = {"type": "mensuel"}
        sb = dict(sb)
        sb["valeur"] = round(val, 2)
        sb["a_verifier"] = val <= 0
        out["salaire_de_base"] = sb

    if "is_temps_partiel" in out or "duree_hebdomadaire" in out:
        from app.modules.employees.domain.rules import normalize_temps_travail_fields

        raw_tp = out.get("is_temps_partiel")
        if isinstance(raw_tp, str):
            raw_tp = raw_tp.strip().lower() in ("1", "true", "oui", "yes")
        elif raw_tp is not None:
            raw_tp = bool(raw_tp)

        raw_duree = out.get("duree_hebdomadaire")
        try:
            duree = float(str(raw_duree).replace(",", ".")) if raw_duree not in (None, "") else None
        except (ValueError, TypeError):
            duree = None

        is_tp, heures = normalize_temps_travail_fields(raw_tp, duree)
        out["is_temps_partiel"] = is_tp
        out["duree_hebdomadaire"] = heures

    return out


def avec_corrections_de_l_apercu(payload: Dict[str, Any], edits: Dict[str, Any]) -> Dict[str, Any]:
    """La fiche lue dans la DSN, avec ce que le gestionnaire a corrigé à l'aperçu.

    Un salaire tapé à la main est celui de toute la durée du contrat : la fiche ne
    le marque plus « pour 35 h », comme quand on le saisit sur la fiche.
    """
    corrections = normalize_employee_edits(edits)
    fiche = {**payload, **corrections}
    if "salaire_de_base" in corrections and isinstance(fiche.get("specificites_paie"), dict):
        fiche["specificites_paie"] = {
            k: v for k, v in fiche["specificites_paie"].items() if k != "salaire_hors_hs_structurelles"
        }
    return fiche


def build_review_summary(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Agrège les motifs de relecture pour le résumé preview."""
    by_reason: Dict[str, int] = {}
    total = 0
    for it in items:
        if it.get("item_type") != "employee" or not it.get("needs_review"):
            continue
        total += 1
        for reason in it.get("review_reasons") or []:
            by_reason[reason] = by_reason.get(reason, 0) + 1
    return {"total": total, "by_reason": by_reason}


def build_actions_summary(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Agrège les actions create/update/skip par type d'item."""
    totals = {"create": 0, "update": 0, "skip": 0}
    by_type: Dict[str, Dict[str, int]] = {}
    for it in items:
        action = it.get("action", "create")
        if action not in totals:
            action = "create"
        totals[action] = totals.get(action, 0) + 1
        item_type = it.get("item_type", "other")
        bucket = by_type.setdefault(item_type, {"create": 0, "update": 0, "skip": 0})
        bucket[action] = bucket.get(action, 0) + 1
    return {"totals": totals, "by_type": by_type}


def enrich_summary_from_items(
    summary: Dict[str, Any],
    parsed: ParsedDsnSet,
    items: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Complète le résumé avec SIRET, IDCC, agrégats d'actions."""
    etabs = parsed.etablissements_by_siret()
    sirets = list(etabs.keys())
    summary = {**summary}
    summary["siret"] = sirets[0] if len(sirets) == 1 else (sirets[0] if sirets else None)
    summary["sirets"] = sirets

    idcc_map = collect_idcc_by_establishment(parsed)
    primary_idcc = None
    for idccs in idcc_map.values():
        if idccs:
            primary_idcc = idccs[0]
            break
    summary["primary_idcc"] = primary_idcc

    non_cumul = [it for it in items if it.get("item_type") != "cumul"]
    summary["actions_summary"] = build_actions_summary(non_cumul)
    summary["has_existing_dossier"] = any(
        it.get("action") == "update"
        for it in non_cumul
        if it.get("item_type") in ("group", "establishment")
    )
    return summary


def _is_generic_company_name(name: Optional[str]) -> bool:
    """Nom générique généré par l'import (pas une raison sociale DSN)."""
    if not name or not str(name).strip():
        return True
    n = str(name).strip()
    if n.startswith("Établissement "):
        return True
    if n.startswith("Groupe ") and n.replace("Groupe ", "").isdigit():
        return True
    return False


def apply_legal_name_to_preview(
    items: List[Dict[str, Any]],
    legal_name: str,
    *,
    single_establishment: bool = False,
) -> None:
    """
    Applique la raison sociale (DSN / SIRENE) sur l'entreprise, pas sur le groupe MARTINE.
    Le groupe reste un conteneur organisationnel discret.
    """
    clean = legal_name.strip()
    if not clean:
        return
    short = clean.split("(")[0].strip() or clean

    for it in items:
        item_type = it.get("item_type")
        payload = it.get("mapped_payload") or {}

        if item_type == "establishment":
            current = payload.get("company_name") or ""
            if _is_generic_company_name(current):
                payload["company_name"] = clean
                payload["raison_sociale"] = clean
                it["label"] = clean
                it["mapped_payload"] = payload

        elif item_type == "group":
            payload["group_name"] = f"Groupe {short}"
            payload["description"] = "Conteneur Martine — créé automatiquement à l'import DSN"
            payload["_scaffold"] = True
            it["label"] = f"Groupe {short}"
            it["mapped_payload"] = payload
            if single_establishment:
                it["is_scaffold"] = True
                it["label"] = f"Conteneur groupe ({short})"


def map_group_payload(parsed: ParsedDsnSet) -> Dict[str, Any]:
    siren = parsed.siren or ""
    raison = _find_raison_sociale(parsed)
    short = raison.split("(")[0].strip() if raison else ""
    return {
        "group_name": f"Groupe {short}" if short else f"Groupe {siren}",
        "siren": siren,
        "description": "Conteneur Martine — créé automatiquement à l'import DSN",
        "is_active": True,
    }


def _find_raison_sociale(parsed: ParsedDsnSet) -> str:
    for f in parsed.files:
        if f.entreprise.raison_sociale and not _looks_like_code(f.entreprise.raison_sociale):
            return f.entreprise.raison_sociale
        if f.etablissement_s20.raison_sociale and not _looks_like_code(f.etablissement_s20.raison_sociale):
            return f.etablissement_s20.raison_sociale
        if f.etablissement.raison_sociale and not _looks_like_code(f.etablissement.raison_sociale):
            return f.etablissement.raison_sociale
    return ""


def _default_establishment_name(etab: EtablissementBlock, siret: str) -> str:
    if etab.adresse_ville:
        return f"Établissement {etab.adresse_ville} ({siret[-5:]})"
    return f"Établissement {siret}"


def map_establishment_payload(
    etab: EtablissementBlock, siren: str, parsed: ParsedDsnSet
) -> Dict[str, Any]:
    addr = build_address_dict(etab.adresse_rue, etab.adresse_cp, etab.adresse_ville)
    raison = etab.raison_sociale or ""
    if not raison or _looks_like_code(raison):
        raison = _find_raison_sociale(parsed)
    if not raison or _looks_like_code(raison):
        raison = _default_establishment_name(etab, etab.siret)
    payload = {
        "company_name": raison,
        "raison_sociale": raison,
        "siret": etab.siret,
        "siren": siren or etab.siret[:9],
        "code_naf": etab.code_naf,
        "naf_ape": etab.code_naf,
        "effectif": etab.effectif or None,
        "is_active": True,
        **flatten_company_address(addr),
    }
    return enrich_establishment_payload(payload, etab, parsed)


def _looks_like_code(value: str) -> bool:
    """Évite d'utiliser un NIC/NAF comme raison sociale."""
    clean = value.replace(" ", "")
    if not clean:
        return True
    if clean.isdigit() and len(clean) <= 5:
        return True
    if len(clean) <= 6 and any(c.isdigit() for c in clean) and any(c.isalpha() for c in clean):
        return True
    return False


def _employee_label(ind: IndividuBlock) -> str:
    name = f"{ind.prenom} {ind.nom}".strip()
    if name:
        return name
    if ind.matricule:
        return f"Matricule {ind.matricule}"
    return ind.identifiant or "Salarié"


def _estimate_brut_from_contrat(contrat: ContratBlock) -> float:
    from app.modules.dsn_import.domain.model import IndividuBlock

    stub = IndividuBlock(contrats=[contrat])
    return extract_monthly_totals(stub).get("brut", 0.0)


def extract_pas(contrat: ContratBlock) -> Dict[str, Any]:
    """Reconstitue le prélèvement à la source depuis le dernier versement DSN.

    On retient le versement le plus récent porteur d'un taux PAS afin d'initialiser
    `specificites_paie.prelevement_a_la_source.taux` (consommé par le moteur de paie).
    """
    candidates = [
        v
        for v in contrat.versements
        if v.pas_type or v.pas_taux or v.pas or v.montant_soumis_pas
    ]
    if not candidates:
        return {}

    def _sort_key(ver: Any) -> str:
        d = (ver.date_versement or "").replace("-", "").replace("/", "")
        if len(d) == 8 and d.isdigit():
            return f"{d[4:8]}{d[2:4]}{d[0:2]}"
        return d

    ver = max(candidates, key=_sort_key)
    # `ver` porte un prélèvement à la source (type, taux, assiette ou montant) : on
    # enregistre le taux même s'il vaut 0,00 % — un taux personnalisé nul n'est pas
    # une absence de taux. Sans cela, un import mensuel ne pourrait pas rafraîchir un
    # taux redevenu nul (le merge conserverait l'ancien taux non nul).
    pas: Dict[str, Any] = {"taux": round(ver.pas_taux, 4)}
    if ver.pas_type:
        pas["type_taux"] = ver.pas_type
    if ver.pas_identifiant:
        pas["identifiant_taux"] = ver.pas_identifiant
    if ver.montant_soumis_pas:
        pas["assiette_dsn"] = round(ver.montant_soumis_pas, 2)
    if ver.pas:
        pas["montant_dsn"] = round(ver.pas, 2)
    return pas


def _date_iso(valeur: Optional[str]):
    from datetime import date as _d

    try:
        return _d.fromisoformat(str(valeur)[:10]) if valeur else None
    except ValueError:
        return None


def map_employee_payload(
    ind: IndividuBlock,
    etab: EtablissementBlock,
    siret: str,
) -> Dict[str, Any]:
    # Le dernier contrat déclaré : à l'import de plusieurs mois, le contrat de
    # janvier donnait le salaire, le taux d'impôt et le type de contrat (02/12).
    contrat = dernier_contrat(ind) or ContratBlock()
    is_tp, heures = map_temps_partiel_dsn(
        contrat.modalite_temps,
        contrat.unite_quotite,
        contrat.quotite,
        contrat.quotite_reference,
    )
    # Le salaire de base de la DSN (type 010), pas le brut total du mois ; repli
    # sur l'ancienne estimation quand la DSN n'en porte pas.
    base = salaire_de_base_du_contrat(ind, contrat)
    if base is not None:
        brut, base_a_verifier, motif_salaire = base.valeur, base.a_verifier, base.motif
    else:
        brut = _estimate_brut_from_contrat(contrat)
        base_a_verifier = True
        motif_salaire = MOTIF_SANS_010 if brut > 0 else None
    # Un salarié sorti ne sera plus payé : son salaire n'est pas à relire (38 des 50
    # signalements du rejeu du 01/12 étaient des partis).
    if contrat.fin_contrat and contrat.fin_contrat.date_fin:
        base_a_verifier, motif_salaire = brut <= 0, None
    # L'entrée est celle du contrat en cours, comme son type et sa fin (CDD
    # successifs : 3 fiches tenues à la main sur 4 font de même, 01/12).
    hire = normalize_date_dsn(contrat.date_debut) or normalize_date_dsn(contrat.rubriques.get("S21.G00.40.001", ""))
    end = normalize_date_dsn(contrat.date_fin)
    # L'ancienneté que la DSN déclare (bloc S21.G00.86), et un CDD ou un apprentissage
    # juste avant (L1243-11, L6222-16) : la plus ancienne, si elle précède l'entrée.
    declaree = anciennete_declaree(ind, contrat)
    entree = _date_iso(hire)
    debuts = [d for d in (debut_de_l_anciennete(ind, contrat),) if d and (entree is None or d < entree)]
    # Une ancienneté déclarée à moins d'un mois de l'entrée est l'entrée elle-même : Cartol
    # compte les jours depuis le 1er du mois d'entrée (relecture du 02/12 : entrée le 20/04,
    # ancienneté posée au 01/04, seuils atteints 19 jours trop tôt).
    if declaree and declaree.debut and (entree is None or declaree.debut < entree - timedelta(days=31)):
        debuts.append(declaree.debut)
    anciennete = min(debuts) if debuts else None

    contract_type = map_contract_type(contrat.nature)
    if str(contrat.dispositif or "").strip() in DISPOSITIFS_APPRENTISSAGE:
        contract_type = "apprentissage"
    pas = extract_pas(contrat)
    sexe = map_sexe(ind.sexe)
    # Le dernier mois du contrat qui porte des cotisations : un dernier mois sans
    # montant (arrêt long, congé sans solde, régularisation) laissait la fiche sans
    # taux (relecture du 02/12 : 8 salariés actifs sur 6 sociétés).
    contrat_psc = mois_ordinaire_de_la_psc(
        [c for c in versions_du_contrat(ind, contrat) if a_des_cotisations_psc(c)], etab.organismes_psc
    ) or contrat
    psc_block = build_specificites_paie_psc(contrat_psc, organismes_psc=etab.organismes_psc)
    psc_meta = psc_block.pop("_psc_meta", {})

    primes_dsn = [
        {
            "code": p.code,
            "montant": round(p.montant, 2),
            "date_debut": normalize_date_dsn(p.date_debut),
            "date_fin": normalize_date_dsn(p.date_fin),
        }
        for v in contrat.versements
        for p in v.primes
        if p.montant > 0
    ]

    statut_categoriel = map_statut_cadre(contrat.statut)
    # Motif de recours d'un CDD : relu par l'export DSN et par la prime de précarité (R-103).
    motif_recours = (contrat.rubriques.get(R_S21_CTR_MOTIF_RECOURS) or "").strip()

    from app.modules.collective_agreements.domain.classification import (
        normalize_classification_for_payroll,
    )

    classification = normalize_classification_for_payroll(
        {
            "idcc": contrat.idcc,
            "pcs": contrat.pcs,
            "libelle_emploi": contrat.libelle_emploi or None,
            "statut_categoriel": statut_categoriel,
            "code_statut_dsn": contrat.statut or None,
            "position": contrat.position_conv or None,
            "dispositif_politique_publique": contrat.dispositif or None,
            "numero_contrat_dsn": contrat.numero_contrat or None,
            "classification_dsn": contrat.rubriques.get("S21.G00.40.040"),
            "niveau_dsn": contrat.rubriques.get("S21.G00.40.041"),
            "taux_at_individuel_dsn": contrat.rubriques.get("S21.G00.40.043"),
            **({"motif_recours": motif_recours} if motif_recours else {}),
        }
    )

    payload: Dict[str, Any] = {
        "first_name": ind.prenom,
        "last_name": ind.nom,
        # Pas de clé `email` : la DSN n'en transporte aucune et une adresse fabriquée
        # passerait pour une adresse de contact valide (notifications envoyées dans le
        # vide, sans trace d'échec). Le champ est renseigné plus tard, par saisie ou par
        # l'import d'enrichissement.
        "nir": ind.nir or None,
        "ntt": ind.ntt or None,
        "matricule": ind.matricule or None,
        "date_naissance": normalize_date_dsn(ind.date_naissance),
        "lieu_naissance": ind.lieu_naissance or "Non renseigné",
        "nationalite": ind.nationalite or "Française",
        "adresse": build_address_dict(ind.adresse_rue, ind.adresse_cp, ind.adresse_ville),
        "coordonnees_bancaires": {"iban": "", "bic": ""},
        "hire_date": hire,
        **({"seniority_reference_date": anciennete.isoformat()} if anciennete else {}),
        "contract_type": contract_type,
        "contract_end_date": end,
        "statut": statut_categoriel,
        # S21.G00.40.011 = 20 : forfait jour. Le statut cadre ne le dit pas (E4, 06/11).
        "is_forfait_jour": (contrat.unite_quotite or "").strip() == "20",
        "job_title": contrat.libelle_emploi or contrat.pcs or "Salarié",
        "is_temps_partiel": is_tp,
        "duree_hebdomadaire": heures,
        "salaire_de_base": {
            "valeur": brut,
            "type": "mensuel",
            "a_verifier": base_a_verifier,
        },
        "classification_conventionnelle": classification,
        "elements_variables": {"primes_dsn": primes_dsn} if primes_dsn else {},
        "specificites_paie": {
            **psc_block,
            "prelevement_a_la_source": pas,
            # « Salaire saisi pour 35 h » sur la fiche : les heures au-delà en plus.
            **({"salaire_hors_hs_structurelles": True} if base is not None and base.pour_35_heures else {}),
            # Plus de « dsn_anciennete » : elle prenait la date de début des
            # blocs S21.G00.65, qui sont des suspensions du contrat (congé
            # sans solde, congé parental…), pas une ancienneté.
        },
        "collective_agreement_idcc": contrat.idcc,
        # Salariés en activité chez l'établisseur externe — pas le flux onboarding MARTINE.
        "employment_status": "actif",
        "import_source": "dsn",
        "_psc_meta": psc_meta,
        "_needs_review": base_a_verifier,
        # Pourquoi le salaire est à vérifier (aperçu seulement : les clés « _ » ne
        # sont jamais écrites dans la fiche).
        "_salaire_motif": motif_salaire if base_a_verifier else None,
        "_versement_apres_depart": seulement_des_versements_apres_depart(ind),
        # Unité de durée que l'import ne lit pas : la fiche dit 35 h, à vérifier.
        "_duree_non_lue": None if (contrat.fin_contrat and contrat.fin_contrat.date_fin)
        else UNITES_DE_QUOTITE_NON_LUES.get((contrat.unite_quotite or "").strip()),
        # Toujours posé (parti compris) : la validation ne réécrit pas la durée d'une fiche.
        "_quotite_illisible": (contrat.unite_quotite or "").strip() in UNITES_DE_QUOTITE_NON_LUES,
        # Ancienneté de la DSN à l'année près ou invraisemblable : à relire.
        "_anciennete_motif": declaree.motif if declaree else None,
    }

    # Champs d'état civil persistés uniquement si la migration correspondante est
    # appliquée (cf. _commit_employee qui filtre selon les colonnes réelles).
    if sexe:
        payload["sexe"] = sexe
    if ind.nom_usage:
        payload["nom_usage"] = ind.nom_usage.strip()

    # Alternance : la date de début d'exécution est le fait générateur du régime
    # apprenti (PAS, cotisations). On l'initialise sur la date de début du contrat.
    if contract_type in ("apprentissage", "professionnalisation") and hire:
        payload["date_debut_execution"] = hire
        payload["date_conclusion_contrat"] = hire

    boeth = extract_boeth_from_contrat(contrat, valid_from=hire)
    if boeth:
        payload["_boeth"] = boeth

    return payload


def collect_idcc_by_establishment(parsed: ParsedDsnSet) -> Dict[str, List[str]]:
    """Retourne {siret: [idcc, ...]} uniques."""
    out: Dict[str, set] = {}
    for siret, etab in parsed.etablissements_by_siret().items():
        idccs: set = set()
        for ind in etab.individus:
            for ctr in ind.contrats:
                if ctr.idcc:
                    idccs.add(ctr.idcc.strip())
        if idccs:
            out[siret] = sorted(idccs)
    return {k: list(v) for k, v in out.items()}


def _build_absence_exit_items(
    etab: EtablissementBlock,
    siret: str,
    non_reprises: Optional[Dict[Tuple[str, str], int]] = None,
) -> List[Dict[str, Any]]:
    """Sorties (bloc 62), arrêts (bloc 60) et autres suspensions (bloc 65).

    `non_reprises` compte, par (bloc, motif), les absences déclarées que Martine
    ne sait pas ranger : elles ne sont pas créées, l'aperçu les signale.
    """
    items: List[Dict[str, Any]] = []
    for ind in etab.individus:
        ident = ind.identifiant or ind.nom
        label = _employee_label(ind)
        contrat = ind.contrats[0] if ind.contrats else None
        if not contrat:
            continue

        # La sortie se lit sur le dernier contrat déclaré : à l'import de plusieurs
        # mois, le contrat de janvier ne porte pas la fin déclarée en juin (01/12).
        # Un salarié réembauché après une fin (CDD puis CDI) n'est pas sorti.
        dernier = dernier_contrat(ind, avec_signalements=True) or contrat
        if dernier.fin_contrat and dernier.fin_contrat.date_fin:
            exit_payload = build_exit_payload_from_fin_contrat(
                dernier.fin_contrat,
                siret=siret,
                nir=ind.nir or ident,
                employee_label=label,
            )
            if exit_payload:
                ref = f"exit:{siret}:{ident}:{exit_payload['source_key']}"
                items.append(
                    {
                        "item_type": "exit",
                        "source_ref": ref,
                        "action": "create",
                        "mapped_payload": exit_payload,
                        "label": f"Sortie — {label}",
                        "preview_columns": {
                            "exit_type": exit_payload.get("exit_type"),
                            "last_working_day": exit_payload.get("last_working_day"),
                            "motif_dsn": exit_payload.get("motif_dsn"),
                        },
                    }
                )

        # Tous les contrats de l'individu : à l'import de plusieurs mois, chaque
        # DSN ajoute le sien. Un arrêt redéclaré d'un mois sur l'autre, ou
        # prolongé, n'en fait qu'un (même motif, même dernier jour travaillé).
        arrets = [a for c in ind.contrats for a in c.arrets]
        suspensions = [s for c in ind.contrats for s in c.suspensions]
        if non_reprises is not None:
            # Une absence redéclarée chaque mois ne compte qu'une fois.
            vues = {
                (BLOC_ARRET, (a.motif or "").strip(), a.dernier_jour_travaille)
                for a in arrets
                if map_arret_motif(a.motif) is None
            } | {
                (BLOC_SUSPENSION, (s.motif or "").strip(), s.date_debut)
                for s in suspensions
                if map_suspension_to_absence(s.motif) is None
            }
            for bloc, motif, _ in vues:
                non_reprises[(bloc, motif)] = non_reprises.get((bloc, motif), 0) + 1

        blocs = [
            (arret, build_absence_payload_from_arret, "Arrêt")
            for arret in derniere_declaration(arrets, _cle_arret, bornes_arret)
        ] + [
            (suspension, build_absence_payload_from_suspension, "Suspension")
            for suspension in derniere_declaration(suspensions, _cle_suspension, bornes_suspension)
        ]
        for bloc, construire, nature in blocs:
            abs_payload = construire(
                bloc,
                siret=siret,
                nir=ind.nir or ident,
                employee_label=label,
            )
            if not abs_payload:
                continue
            ref = f"abs:{siret}:{ident}:{abs_payload['source_key']}"
            items.append(
                {
                    "item_type": "absence",
                    "source_ref": ref,
                    "action": "create",
                    "mapped_payload": abs_payload,
                    "label": f"{nature} — {label}",
                    "preview_columns": {
                        "absence_type": abs_payload.get("absence_type"),
                        "date_debut": abs_payload.get("date_debut"),
                        "date_fin": abs_payload.get("date_fin"),
                    },
                }
            )

    return items


def _cle_arret(arret: Any) -> Tuple[str, Optional[str]]:
    return (arret.motif or "").strip().zfill(2), normalize_date_dsn(arret.dernier_jour_travaille)


def _cle_suspension(suspension: Any) -> Tuple[str, Optional[str]]:
    return (suspension.motif or "").strip().zfill(3), normalize_date_dsn(suspension.date_debut)


def absences_non_reprises(non_reprises: Dict[Tuple[str, str], int]) -> List[Dict[str, Any]]:
    """Ce que l'aperçu dit des absences déclarées qui ne sont pas créées."""
    return [
        {
            "bloc": bloc,
            "motif": motif,
            "libelle": libelle_motif(bloc, motif),
            "nombre": nombre,
            **({"consigne": c} if (c := consigne_motif(bloc, motif)) else {}),
        }
        for (bloc, motif), nombre in sorted(non_reprises.items())
    ]


def partager_la_mutuelle_dans_la_societe(items: List[Dict[str, Any]]) -> None:
    """Part employeur de la mutuelle quand la DSN ne donne que le total (02/12/2026).

    « L'employeur assure au minimum la moitié du financement de la couverture
    collective à adhésion obligatoire » (CSS L911-7, III) : la formule de base de la
    société, la moins chère déclarée pour le même organisme, est partagée par moitié,
    et chaque salarié paie le reste (options isolé + enfants, couple, famille). Les
    formules tenues à la main d'après les bulletins réels le confirment pour Colorplast,
    Comitech, LEWIS et MAJI ; Cartol paie de 29,54 à 29,99 € selon la formule et Mont-Blanc
    toute la formule de base.
    C'est le repli : `repartir_selon_la_dsn`, appelée ensuite, pose la part que la DSN
    déclare quand elle permet de l'établir (Mont-Blanc compris)."""
    groupes: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for it in items:
        if it.get("item_type") != "employee":
            continue
        mutuelle = ((it.get("mapped_payload") or {}).get("specificites_paie") or {}).get("mutuelle") or {}
        lignes = mutuelle.get("lignes_specifiques") or []
        if not lignes or not lignes[0].get("repartition_estimee"):
            continue
        siret = (it.get("source_ref") or "").split(":")[1] if ":" in (it.get("source_ref") or "") else ""
        organisme = str((mutuelle.get("dsn") or {}).get("code_organisme") or (mutuelle.get("dsn") or {}).get("reference_contrat") or "")
        groupes.setdefault((siret, organisme), []).append(lignes[0])
    for lignes in groupes.values():
        totaux = [round(float(l.get("montant_salarial") or 0) + float(l.get("montant_patronal") or 0), 2) for l in lignes]
        base = min((x for x in totaux if x > 0), default=0.0)
        if base <= 0:
            continue
        employeur = math.ceil(round(base * 100) / 2) / 100
        for ligne, total in zip(lignes, totaux):
            pat = min(employeur, total)
            ligne["montant_patronal"] = pat
            ligne["montant_salarial"] = round(total - pat, 2)


def mois_ordinaire_de_la_psc(
    versions: List[ContratBlock], organismes_psc: Optional[List[Any]] = None
) -> Optional[ContratBlock]:
    """Le mois dont la fiche tire sa mutuelle et sa prévoyance : le plus récent, sauf s'il porte
    la marque d'une régularisation, auquel cas le mois d'avant (02/12/2026).

    Marques : une tranche de prévoyance négative (Comitech L.C., LEWIS G.D. et Y.H.), une
    tranche B déclarée alors que la tranche A n'atteint pas le plafond (Cartol D.G., 0,60 € :
    2,144 % au lieu de 2,31 %), une mutuelle ou un taux de prévoyance doublés ou triplés par
    rapport au mois d'avant (rappel ; MAJI S.H., juillet), un mois sans prévoyance après un mois
    qui en avait (absence). Un nouveau taux stable (avenant),
    une augmentation ou une promotion se lisent sur le dernier mois (relecture du 02/12 : un
    taux « le plus fréquent » les effaçait). `versions` : du plus récent au plus ancien."""
    if not versions:
        return None
    from app.modules.dsn_import.domain.psc import (
        COMPOSANT_TRANCHE_A,
        COMPOSANTS_TRANCHES_HAUTES,
        _base_de_cotisation,
        _base_du_taux,
        extract_psc_from_contrat,
    )
    from app.modules.payroll.engine.legal_constants import PSS_MENSUEL_PAR_ANNEE

    def resume(c: ContratBlock) -> Dict[str, Any]:
        p = extract_psc_from_contrat(c, organismes_psc)
        m, v = p.mutuelle_amounts, p.prevoyance_amounts
        idents = {(v.identifiant_affiliation or "").strip()} - {""} if v else set()
        ta = tb = 0.0
        negative = False
        for ver in c.versements:
            for cb in ver.composants_base:
                ident = (cb.identifiant_affiliation or "").strip()
                code = (cb.code or "").strip()
                if not ident or (idents and ident not in idents):
                    continue
                if code == COMPOSANT_TRANCHE_A or code in COMPOSANTS_TRANCHES_HAUTES:
                    negative = negative or float(cb.montant or 0) < 0
                    if code == COMPOSANT_TRANCHE_A:
                        ta += float(cb.montant or 0)
                    else:
                        tb += float(cb.montant or 0)
        base = _base_du_taux(v, _base_de_cotisation(c)) if v else 0.0
        try:
            plafond = float(PSS_MENSUEL_PAR_ANNEE.get(int((c.periode_dsn or "0")[:4]), 0) or 0)
        except ValueError:
            plafond = 0.0
        return {
            "M": round(m.montant_salarial + m.montant_patronal, 2) if m else 0.0,
            "P": round(v.montant_salarial + v.montant_patronal, 2) if v else 0.0,
            "taux": (v.montant_salarial + v.montant_patronal) / base if v and base > 0 else 0.0,
            "regularisation": negative or (tb > _AU_CENTIME and plafond > 0 and ta < plafond - 1.0),
        }

    def multiple(a: float, b: float) -> bool:
        return b > _AU_CENTIME and any(abs(a - k * b) <= max(_AU_CENTIME, 0.002 * k * b) for k in (2, 3))

    resumes = [resume(c) for c in versions]
    for i, (c, r) in enumerate(zip(versions, resumes)):
        avant = resumes[i + 1] if i + 1 < len(resumes) else None
        rappel = avant is not None and (multiple(r["M"], avant["M"]) or multiple(r["taux"], avant["taux"]))
        # Absent tout le mois : la mutuelle est due, la prévoyance n'a rien à prendre (Cartol
        # E.Q., J.B., S.S., D.D., Comitech T.L.) ; le taux est celui du mois d'avant.
        absent = avant is not None and r["P"] <= _AU_CENTIME and avant["P"] > _AU_CENTIME
        if not (r["regularisation"] or rappel or absent):
            return c
    return versions[0]


#: Écart toléré sur un montant déclaré (arrondis au centime des parts).
_AU_CENTIME = 0.02
#: Part des salariés qui peuvent démentir le contenu retenu du composant 04 (mois de
#: régularisation, d'absence) sans qu'il soit écarté.
_DEMENTIS_TOLERES = 0.10


def _mutuelle_selon(l: Dict[str, Any], hypothese: Optional[str]) -> Optional[float]:
    """La part employeur de la mutuelle d'un salarié selon ce que porte le composant 04."""
    if hypothese == "mutuelle":
        return l["c04"]
    if hypothese == "prevoyance":
        return round(l["t8"] - l["c04"], 2)
    return None


def _tenable(l: Dict[str, Any], hypothese: str) -> bool:
    """Le salarié (mutuelle et prévoyance déclarées) ne dément pas l'hypothèse."""
    if hypothese == "les_deux":
        return abs(l["c04"] - l["t8"]) <= _AU_CENTIME
    em = _mutuelle_selon(l, hypothese)
    ep = round(l["t8"] - em, 2)
    return _AU_CENTIME < em <= l["M"] + _AU_CENTIME and -_AU_CENTIME <= ep <= l["P"] + _AU_CENTIME


def _ce_que_porte_le_composant_04(lignes: List[Dict[str, Any]]) -> Optional[str]:
    """« mutuelle », « prevoyance » ou « les_deux » : ce que le logiciel de paie met dans le
    composant 04 de la base brute pour cette société, ou None si la DSN ne permet pas de le dire.

    Mesure du 02/12/2026 (Cegid Quadra, six sociétés) : la mutuelle seule pour Mont-Blanc,
    Comitech et Colorplast, la prévoyance seule pour LEWIS, les deux pour Cartol et MAJI,
    sans exception dans une même société. Sur les salariés qui ont les deux contrats :
      - « les deux » se lit directement : le composant égale l'assiette à 8 % ;
      - « mutuelle » ou « prévoyance » doit se prouver : dans une même formule de mutuelle et
        une même population, des salariés de prévoyances différentes (au moins 1 €) ont la même
        part employeur de mutuelle, ce que l'autre hypothèse dément. Un seul salarié, ou des
        salaires égaux, ne prouvent rien (relecture du 02/12 : un établissement d'un salarié
        prenait « mutuelle » par défaut)."""
    utiles = [l for l in lignes if l["M"] > _AU_CENTIME and l["P"] > _AU_CENTIME]
    if not utiles:
        return None

    def assez(hypothese: str) -> bool:
        dementis = sum(not _tenable(l, hypothese) for l in utiles)
        return dementis <= _DEMENTIS_TOLERES * len(utiles)

    def prouvee(hypothese: str) -> bool:
        par_formule: Dict[Tuple[str, float], List[Dict[str, Any]]] = {}
        for l in utiles:
            if _tenable(l, hypothese):
                par_formule.setdefault((l["statut"], l["M"]), []).append(l)
        prouve = False
        for groupe in par_formule.values():
            prevoyances = [l["P"] for l in groupe]
            if len(groupe) < 2 or max(prevoyances) - min(prevoyances) < 1.0:
                continue
            parts = sorted(_mutuelle_selon(l, hypothese) for l in groupe)
            mediane = parts[len(parts) // 2]
            if sum(abs(x - mediane) > _AU_CENTIME for x in parts) > _DEMENTIS_TOLERES * len(groupe):
                return False
            prouve = True
        return prouve

    prouvees = [h for h in ("mutuelle", "prevoyance") if assez(h) and prouvee(h)]
    if len(prouvees) == 1:
        return prouvees[0]
    if not prouvees and assez("les_deux"):
        return "les_deux"
    return None


def _part_de_prevoyance_par_population(lignes: List[Dict[str, Any]]) -> Dict[str, float]:
    """Quand le composant 04 porte les deux contrats : la part de la prévoyance payée par
    l'employeur, par population (cadres, non-cadres), tirée de la pente de l'assiette à 8 %
    sur le total de prévoyance, à formule de mutuelle égale. MAJI : 0,5 pour les non-cadres,
    1 pour les cadres (tranche A toute à l'employeur) ; Cartol : 0,5. Seulement sous le
    plafond : au-delà, la tranche B n'a pas le même partage et la pente est fausse
    (relecture du 02/12 : 0,78 au lieu de 1 pour un cadre de MAJI)."""
    parts: Dict[str, float] = {}

    def accord(pentes: List[float]) -> Optional[float]:
        pentes = sorted(pentes)
        mediane = pentes[len(pentes) // 2]
        proches = sum(abs(x - mediane) <= 0.01 for x in pentes)
        if -0.005 <= mediane <= 1.005 and proches >= (1 - _DEMENTIS_TOLERES) * len(pentes):
            return min(max(round(mediane, 4), 0.0), 1.0)
        return None

    for population in {l["statut"] for l in lignes}:
        sures: List[float] = []      # sous le plafond : la pente est exacte
        melees: List[float] = []     # avec un salarié au-delà : vraie seulement si les tranches se partagent pareil
        par_formule: Dict[float, List[Dict[str, Any]]] = {}
        for l in lignes:
            if l["statut"] != population or l["P"] <= _AU_CENTIME:
                continue
            if l["M"] <= _AU_CENTIME:
                (melees if l.get("tranche_b", 0.0) > _AU_CENTIME else sures).append(l["t8"] / l["P"])
            else:
                par_formule.setdefault(l["M"], []).append(l)
        for groupe in par_formule.values():
            groupe = sorted(groupe, key=lambda l: l["P"])
            for a, b in zip(groupe, groupe[1:]):
                if b["P"] - a["P"] >= 1.0:
                    pente = (b["t8"] - a["t8"]) / (b["P"] - a["P"])
                    au_dela = a.get("tranche_b", 0.0) > _AU_CENTIME or b.get("tranche_b", 0.0) > _AU_CENTIME
                    (melees if au_dela else sures).append(pente)
        part = accord(sures) if sures else (accord(melees) if len(melees) >= 2 else None)
        if part is not None:
            parts[population] = part
    return parts


def repartir_selon_la_dsn(items: List[Dict[str, Any]]) -> None:
    """La part employeur de la mutuelle et de la prévoyance que la DSN déclare (02/12/2026).

    L'assiette du forfait social à 8 % est la part employeur des deux contrats ensemble
    (`psc._forfait_social_a_8`) ; le composant 04 de la base brute en donne une partie, selon
    le logiciel (`_ce_que_porte_le_composant_04`). Part employeur de la mutuelle, par salarié :
      - composant 04 = mutuelle : le composant ; = prévoyance : l'assiette moins le composant ;
      - = les deux : l'assiette moins la part de la prévoyance payée par l'employeur, tirée de
        la pente par population (`_part_de_prevoyance_par_population`) ;
      - sinon, sans prévoyance déclarée ni affiliée : l'assiette.
    Une même formule a une même part employeur : un salarié qui s'en écarte (mois atypique,
    LEWIS M.E.) reprend la part commune, si elle vaut pour la plupart. La prévoyance prend le
    reste de l'assiette. Ce que la DSN ne permet pas d'établir garde la règle de la formule de
    base (`partager_la_mutuelle_dans_la_societe`, « à vérifier »). Mesure sur les six
    sociétés : avant, Mont-Blanc retenait 23,43 € au salarié sur une formule que l'employeur
    paie entière (46,86 €) et la prévoyance des cadres de MAJI, toute à l'employeur, était
    partagée par moitié."""
    par_societe: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = {}
    for it in items:
        if it.get("item_type") != "employee":
            continue
        payload = it.get("mapped_payload") or {}
        parts = (payload.get("_psc_meta") or {}).get("parts_dsn") or {}
        if parts.get("employeur_8") is None:
            continue
        ligne = {
            "M": float(parts.get("total_mutuelle") or 0.0),
            "P": float(parts.get("total_prevoyance") or 0.0),
            "t8": float(parts["employeur_8"]),
            "c04": float(parts.get("composant_04") or 0.0),
            "base": float(parts.get("base_prevoyance") or 0.0),
            "affiliee_prevoyance": bool(parts.get("affiliee_prevoyance")),
            "statut": str(payload.get("statut") or ""),
            "tranche_b": float(parts.get("tranche_b") or 0.0),
        }
        siret = (it.get("source_ref") or "").split(":")[1] if ":" in (it.get("source_ref") or "") else ""
        par_societe.setdefault(siret, []).append((payload, ligne))

    for membres in par_societe.values():
        lignes = [l for _, l in membres]
        contenu = _ce_que_porte_le_composant_04(lignes)
        pentes = _part_de_prevoyance_par_population(lignes) if contenu == "les_deux" else {}
        for l in lignes:
            em: Optional[float] = None
            if l["M"] > _AU_CENTIME:
                if contenu in ("mutuelle", "prevoyance"):
                    # Un salarié qui dément l'hypothèse (mois atypique) n'en reçoit rien.
                    if l["P"] <= _AU_CENTIME or _tenable(l, contenu):
                        em = _mutuelle_selon(l, contenu)
                elif contenu == "les_deux" and l["statut"] in pentes:
                    em = round(l["t8"] - pentes[l["statut"]] * l["P"], 2)
                elif (contenu is None and l["P"] <= _AU_CENTIME and not l["affiliee_prevoyance"]
                      and (abs(l["c04"] - l["t8"]) <= _AU_CENTIME or l["c04"] <= _AU_CENTIME)):
                    # Sans prévoyance, l'assiette est la mutuelle ; le composant 04 doit le
                    # confirmer (égal, ou vide) : sinon une prévoyance a pu être mal rangée
                    # (Colorplast M.G., F.G.).
                    em = l["t8"]
            l["em"] = em if em is not None and _AU_CENTIME < em <= l["M"] + _AU_CENTIME else None
        # Une même formule, une même part employeur, dans une même population (l'employeur
        # peut payer davantage aux cadres) : la part commune l'emporte.
        par_formule: Dict[Tuple[str, float], List[Dict[str, Any]]] = {}
        for l in lignes:
            if l["em"] is not None:
                par_formule.setdefault((l["statut"], l["M"]), []).append(l)
        for groupe in par_formule.values():
            valeurs = [round(l["em"], 2) for l in groupe]
            commune = max(set(valeurs), key=valeurs.count)
            if len(groupe) >= 3 and valeurs.count(commune) >= 0.6 * len(groupe):
                for l in groupe:
                    if round(l["em"], 2) != commune:
                        l["em"], l["atypique"] = commune, True
        for payload, l in membres:
            specificites = payload.get("specificites_paie") or {}
            mutuelle = (specificites.get("mutuelle") or {}).get("lignes_specifiques") or []
            prevoyance = (specificites.get("prevoyance") or {}).get("lignes_specifiques") or []
            etablie = False
            if mutuelle and l["em"] is not None:
                em = min(l["em"], l["M"])
                mutuelle[0]["montant_patronal"] = em
                mutuelle[0]["montant_salarial"] = round(l["M"] - em, 2)
                mutuelle[0].pop("repartition_estimee", None)
                mutuelle[0]["repartition_dsn"] = True
                etablie = True
            if not prevoyance or l["P"] <= _AU_CENTIME or l["base"] <= 0:
                continue
            if l.get("atypique"):
                continue  # son assiette du mois s'écarte de sa formule : rien n'en est tiré
            if l["M"] > _AU_CENTIME and not (etablie or (contenu == "les_deux" and mutuelle)):
                continue  # la part de mutuelle n'est pas établie : la prévoyance non plus
            # « Les deux » sans pente : la mutuelle garde la règle de la formule de base
            # (juste pour Cartol et MAJI), la prévoyance prend le reste de l'assiette.
            em_retenue = float(mutuelle[0]["montant_patronal"]) if mutuelle and l["M"] > _AU_CENTIME else 0.0
            ep = round(l["t8"] - em_retenue, 2)
            if not (-_AU_CENTIME <= ep <= l["P"] + _AU_CENTIME):
                continue
            ep = min(max(ep, 0.0), l["P"])
            prevoyance[0]["patronal"] = round(ep / l["base"], 6)
            prevoyance[0]["salarial"] = round((l["P"] - ep) / l["base"], 6)
            avertissements = (payload.get("_psc_meta") or {}).setdefault("warnings", [])
            if PREVOYANCE_TOTAL_PARTAGE in avertissements:
                avertissements.remove(PREVOYANCE_TOTAL_PARTAGE)
            if l["M"] > _AU_CENTIME and not etablie and PREVOYANCE_DEDUITE_A_VERIFIER not in avertissements:
                # Tirée d'une part de mutuelle elle-même estimée : à vérifier comme elle.
                avertissements.append(PREVOYANCE_DEDUITE_A_VERIFIER)
    poser_les_tranches_de_prevoyance(items)


#: Une tranche B plus petite donne un taux brouillé par l'arrondi au centime (Cartol :
#: 1,82 % pour 0,60 € de tranche B, au lieu de 1,53 %).
_TRANCHE_B_MINIMALE = 100.0


def poser_les_tranches_de_prevoyance(items: List[Dict[str, Any]]) -> None:
    """Les taux par tranche de la prévoyance d'un salarié au-delà du plafond (02/12/2026).

    Le taux unique tiré du montant du mois ne vaut que pour ce salaire. La tranche A vient
    des collègues du même contrat sous le plafond (au moins deux, d'accord), la tranche B
    s'en déduit : sur les DSN de 2026, Cartol (1,155 % et 1,53 % de chaque côté) et MAJI
    (0 / 1,69 % puis 1,206 / 0,804 %) redonnent les fiches. Sans collègue, ou si la tranche B
    sort hors de toute vraisemblance, le taux unique reste, signalé."""
    par_contrat: Dict[Tuple[str, str], List[Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]]] = {}
    for it in items:
        if it.get("item_type") != "employee":
            continue
        payload = it.get("mapped_payload") or {}
        parts = (payload.get("_psc_meta") or {}).get("parts_dsn") or {}
        lignes = ((payload.get("specificites_paie") or {}).get("prevoyance") or {}).get("lignes_specifiques") or []
        base = float(parts.get("base_prevoyance") or 0.0)
        if len(lignes) != 1 or base <= 0 or not parts.get("tranche_a"):
            continue
        siret = (it.get("source_ref") or "").split(":")[1] if ":" in (it.get("source_ref") or "") else ""
        cle = (siret, str(parts.get("contrat_prevoyance") or ""))
        par_contrat.setdefault(cle, []).append((payload, parts, lignes[0]))

    for membres in par_contrat.values():
        sous = [
            (round(l["salarial"] * b / p["tranche_a"], 5), round(l["patronal"] * b / p["tranche_a"], 5))
            for _, p, l in membres
            for b in [float(p["base_prevoyance"])]
            if float(p.get("tranche_b") or 0) <= _AU_CENTIME
        ]
        taux_a = max(set(sous), key=sous.count) if sous else None

        def tranche_b(p: Dict[str, Any], ligne: Dict[str, Any]) -> Tuple[float, float]:
            b, ta, tb = float(p["base_prevoyance"]), float(p["tranche_a"]), float(p["tranche_b"])
            return ((ligne["salarial"] * b - taux_a[0] * ta) / tb, (ligne["patronal"] * b - taux_a[1] * ta) / tb)

        fiable = taux_a is not None and sous.count(taux_a) >= 2 and sous.count(taux_a) >= 0.6 * len(sous)
        if taux_a is not None and not fiable and len(set(sous)) == 1:
            # Un seul collègue sous le plafond : confirmé si au moins deux salariés au-delà en
            # tirent la même tranche B (Cartol : 1,53 % pour D.F., J.L. et C.P.).
            b_tirees = [tranche_b(p, l) for _, p, l in membres if float(p.get("tranche_b") or 0) >= _TRANCHE_B_MINIMALE]
            fiable = len(b_tirees) >= 2 and all(
                max(x[i] for x in b_tirees) - min(x[i] for x in b_tirees) <= 0.0002 for i in (0, 1))
        # La tranche B du contrat, quand plusieurs salariés en tirent la même : elle vaut aussi
        # pour ceux dont la tranche B est trop petite pour donner un taux (Cartol, 0,60 €).
        commune: Optional[Tuple[float, float]] = None
        if fiable:
            b_tirees = [tranche_b(p, l) for _, p, l in membres if float(p.get("tranche_b") or 0) >= _TRANCHE_B_MINIMALE]
            if len(b_tirees) >= 2 and all(
                max(x[i] for x in b_tirees) - min(x[i] for x in b_tirees) <= 0.0002 for i in (0, 1)
            ):
                commune = tuple(round(sorted(x[i] for x in b_tirees)[len(b_tirees) // 2], 5) for i in (0, 1))
        for payload, p, ligne in membres:
            tb = float(p.get("tranche_b") or 0)
            if tb <= _AU_CENTIME:
                continue
            avertissements = (payload.get("_psc_meta") or {}).setdefault("warnings", [])
            if fiable and (tb >= _TRANCHE_B_MINIMALE or commune is not None):
                sal_b, pat_b = commune if commune is not None else tranche_b(p, ligne)
                if -0.0005 <= sal_b <= 0.1 and -0.0005 <= pat_b <= 0.1:
                    payload["specificites_paie"]["prevoyance"]["lignes_specifiques"] = [
                        {**ligne, "id": "prevoyance_dsn", "base": "brut_plafonne", "salarial": taux_a[0], "patronal": taux_a[1]},
                        {**ligne, "id": "prevoyance_dsn_2", "libelle": "Prévoyance tranche B (import DSN)",
                         "base": "tranche_2", "salarial": round(max(sal_b, 0.0), 5), "patronal": round(max(pat_b, 0.0), 5)},
                    ]
                    continue
            if PREVOYANCE_TRANCHES_A_VERIFIER not in avertissements:
                avertissements.append(PREVOYANCE_TRANCHES_A_VERIFIER)


def build_preview_items(parsed: ParsedDsnSet) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Construit les items de preview et le résumé."""
    items: List[Dict[str, Any]] = []
    siren = parsed.siren or ""

    etabs = parsed.etablissements_by_siret()
    single_establishment = len(etabs) == 1
    group_payload = map_group_payload(parsed)
    if single_establishment:
        group_payload["_scaffold"] = True
    items.append(
        {
            "item_type": "group",
            "source_ref": f"group:{siren}",
            "action": "create",
            "mapped_payload": group_payload,
            "label": group_payload.get("group_name"),
            "editable_fields": EDITABLE_FIELDS["group"],
            "is_scaffold": single_establishment,
        }
    )

    idcc_map = collect_idcc_by_establishment(parsed)
    non_reprises: Dict[Tuple[str, str], int] = {}

    for siret, etab in etabs.items():
        etab_payload = map_establishment_payload(etab, siren, parsed)
        items.append(
            {
                "item_type": "establishment",
                "source_ref": f"etab:{siret}",
                "action": "create",
                "mapped_payload": etab_payload,
                "label": etab_payload.get("company_name") or siret,
                "employee_count": len(etab.individus),
                "editable_fields": EDITABLE_FIELDS["establishment"],
                "payroll_extract": etab_payload.get("_dsn_extracted") or {},
                "payroll_conflicts": etab_payload.get("_payroll_conflicts") or {},
            }
        )
        for idcc in idcc_map.get(siret, []):
            items.append(
                {
                    "item_type": "collective_agreement",
                    "source_ref": f"cc:{siret}:{idcc}",
                    "action": "create",
                    "mapped_payload": {"siret": siret, "idcc": idcc},
                    "label": f"IDCC {idcc}",
                }
            )
        for ind in etab.individus:
            emp_payload = map_employee_payload(ind, etab, siret)
            ident = ind.identifiant or ind.nom
            ref = f"emp:{siret}:{ident}"
            emp_item = {
                "item_type": "employee",
                "source_ref": ref,
                "action": "create",
                "mapped_payload": emp_payload,
                "label": _employee_label(ind),
                "preview_columns": {
                    "nir": emp_payload.get("nir") or emp_payload.get("matricule") or "—",
                    "job_title": emp_payload.get("job_title"),
                    "hire_date": emp_payload.get("hire_date"),
                    "brut": emp_payload.get("salaire_de_base", {}).get("valeur"),
                    "is_temps_partiel": emp_payload.get("is_temps_partiel"),
                    "duree_hebdomadaire": emp_payload.get("duree_hebdomadaire"),
                },
                "editable_fields": EDITABLE_FIELDS["employee"],
            }
            apply_review_flags(emp_item)
            items.append(emp_item)

        items.extend(_build_absence_exit_items(etab, siret, non_reprises))

    partager_la_mutuelle_dans_la_societe(items)
    repartir_selon_la_dsn(items)

    summary = {
        "siren": siren,
        "period_min": parsed.period_min,
        "period_max": parsed.period_max,
        "establishment_count": len(etabs),
        "employee_count": sum(len(e.individus) for e in etabs.values()),
        "file_count": len(parsed.files),
        "absences_non_reprises": absences_non_reprises(non_reprises),
    }

    raison = _find_raison_sociale(parsed)
    if raison:
        apply_legal_name_to_preview(items, raison, single_establishment=single_establishment)

    return items, summary
