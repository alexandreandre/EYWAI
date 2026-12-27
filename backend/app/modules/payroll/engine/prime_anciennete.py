"""Orchestration prime d'ancienneté CCN (base + prorata mensuel)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

from app.modules.collective_agreements.rules.prime_calcul import (
    MOTIF_ANCIENNETE_INSUFFISANTE,
    calculer_prime_anciennete_plein_mois,
    cap_anciennete_annees,
    check_eligibilite_prime_anciennete,
    compute_anciennete_annees,
    est_prime_metallurgie,
    libelle_prime_metallurgie,
    message_point_introuvable,
    resolve_prime_anciennete_config,
)
from app.modules.collective_agreements.rules.resolver import (
    code_postal_from_entreprise,
    resolve_salaires_minima,
)
from app.modules.payroll.engine.contexte import ContextePaie

#: Majoration de la prime d'ancienneté au forfait en jours sur l'année (CCN métallurgie, art. 142 et 139).
MAJORATION_FORFAIT_JOURS_METALLURGIE = 0.30
from app.modules.payroll.engine.salaire_contractuel import salaire_du_mois_complet
from app.modules.payroll.engine.temps_travail_mois import (
    HEURES_MOIS_DUREE_LEGALE,
    TempsDuMois,
    dates_maintenues,
    part_du_mois_plein,
    ratio_du_temps_paye,
)
from app.shared.seniority_reference import resolve_date_anciennete_from_contrat


def _salaire_base_prime_anciennete(contexte: ContextePaie) -> float:
    """Base prime : contractuel total (base + HS struct) si salaire hors HS struct."""
    return salaire_du_mois_complet(contexte)


def _prorata_config(regles_prime: dict[str, Any], resolved: dict[str, Any]) -> dict[str, Any]:
    raw = dict(resolved.get("prorata") or regles_prime.get("prorata") or {})
    if not isinstance(raw, dict):
        raw = {}
    enabled = raw.get("enabled")
    if enabled is None:
        enabled = bool(raw.get("mode") and raw.get("mode") != "none")
    return {
        "enabled": bool(enabled),
        "mode": raw.get("mode") or "none",
        "inclure_heures_sup": bool(raw.get("inclure_heures_sup", True)),
        "maladie_si_maintien": bool(raw.get("maladie_si_maintien", True)),
        "ratio_plafond": raw.get("ratio_plafond"),
    }


def _resolve_date_entree(contexte: ContextePaie | Any) -> str:
    """Date d'ancienneté pour la prime — reprise prioritaire sur date d'embauche,
    repoussée de la moitié des congés parentaux à temps plein (L1225-54)."""
    from app.shared.seniority_reference import decaler_selon_le_contrat

    contrat = getattr(contexte, "contrat", None) or {}
    return decaler_selon_le_contrat(_date_entree_brute(contexte, contrat), contrat if isinstance(contrat, dict) else None)


def _date_entree_brute(contexte: ContextePaie | Any, contrat: Any) -> str:
    if isinstance(contrat, dict):
        ref = resolve_date_anciennete_from_contrat(contrat)
        if ref:
            return ref
    direct = getattr(contexte, "date_entree", None)
    if direct:
        return str(direct)
    if isinstance(contrat, dict):
        return contrat.get("contrat", {}).get("date_entree") or ""
    return ""


#: Prime d'ancienneté versée sur un mois dont aucun salaire n'est payé (L15, 27/11/2026).
CODE_PRIME_MOIS_SANS_SALAIRE = "prime_anciennete_mois_sans_salaire"

#: Plasturgie (IDCC 0292) : la prime y est due sur un mois sans salaire (L22).
IDCC_PLASTURGIE = "292"


def _idcc_du_contrat(contexte: Any) -> str:
    try:
        cc = (contexte.contrat.get("remuneration") or {}).get("convention_collective") or {}
    except AttributeError:
        return ""
    return str(cc.get("idcc") or "").strip().lstrip("0") if isinstance(cc, dict) else ""


def _signaler_prime_sur_un_mois_sans_salaire(
    contexte: ContextePaie,
    montant: float,
    temps_du_mois: TempsDuMois | None,
    *,
    jours_maintien: set[date] | None,
    maladie_si_maintien: bool,
) -> None:
    """Prime versée alors que le salaire du mois est retenu en entier, sans maintien : on le dit.

    Une convention qui ne la fait pas suivre le temps payé (plasturgie : « 0,80 % du salaire de
    base par année d'ancienneté », avenant « Collaborateurs », art. 14.2, accord du 28/06/2011)
    laisse un doute réel sur un mois sans aucun salaire : la prime « reste due intégralement sauf
    si la convention collective en dispose autrement » (Cass. soc., 17 mars 1982, n° 80-40.167,
    cité par Lamy), mais pas quand elle « s'ajoute au salaire réel » et varie avec l'horaire
    (Cass. soc., 2 avril 2025, n° 23-22.190, métallurgie). Le cabinet la verse entière sur un sans
    solde partiel. Le montant reste celui de la convention, la gestionnaire confirme ; le plafond
    de la Sécurité sociale en dépend (BOSS, assiette générale, § 860). Une prime qui suit le temps
    payé (métallurgie, L8) est déjà nulle ce mois-là et ne passe pas ici.

    L22 (28/11/2026) : en plasturgie le doute est levé, la prime est due (aucune clause d'absence
    à l'art. 14.2 ; Colorplast, octobre 2026 : prime versée seule sur un mois d'arrêt sans
    maintien). Le bulletin le mentionne simplement (`severity: info`). Les autres conventions
    gardent l'alerte.
    """
    if temps_du_mois is None or not temps_du_mois.mois_entierement_absent:
        return
    paye = ratio_du_temps_paye(
        temps_du_mois,
        jours_maintien=jours_maintien,
        maladie_si_maintien=maladie_si_maintien,
        inclure_heures_sup=False,
    )
    if paye.temps_retenu > 0:
        return
    alertes = getattr(contexte, "alertes_baremes", None)
    if not isinstance(alertes, list):
        return
    montant_txt = f"{montant:,.2f}".replace(",", " ").replace(".", ",")
    if _idcc_du_contrat(contexte) == IDCC_PLASTURGIE:
        # Plasturgie (L22, 28/11/2026) : la prime est due. L'avenant « Collaborateurs »
        # (art. 14.2, accord du 28/06/2011) la fixe à 0,80 % du salaire de base par année
        # d'ancienneté, sans aucune clause d'absence ; le cabinet de Colorplast la verse seule
        # sur un mois d'arrêt sans maintien (octobre 2026). Une simple mention, pas une alerte.
        alertes.append(
            {
                "code": CODE_PRIME_MOIS_SANS_SALAIRE,
                "severity": "info",
                "critique": False,
                "message": (
                    f"Prime d'ancienneté versée ({montant_txt} €) sur un mois sans salaire : "
                    "elle reste due en plasturgie (avenant « Collaborateurs », art. 14.2 : "
                    "0,80 % du salaire de base par année d'ancienneté, sans clause d'absence)."
                ),
            }
        )
        return
    alertes.append(
        {
            "code": CODE_PRIME_MOIS_SANS_SALAIRE,
            "severity": "warning",
            "critique": False,
            "message": (
                f"Prime d'ancienneté versée ({montant_txt} €) sur un mois sans aucun salaire "
                "(absence non payée ou arrêt sans maintien sur tout le mois). La convention ne dit "
                "pas si elle reste due : à confirmer. Si elle ne l'est pas, la retirer sur le bulletin."
            ),
        }
    )


def _nombre_fr(valeur: float, decimales: int = 2) -> str:
    texte = f"{valeur:,.{decimales}f}".replace(",", " ").replace(".", ",")
    return texte


def _nombre_court_fr(valeur: float) -> str:
    """Jusqu'à quatre décimales, sans zéros inutiles (16,269 ; 5,61)."""
    texte = f"{valeur:.4f}".rstrip("0").rstrip(".")
    if "." in texte and len(texte.split(".")[1]) < 2:
        texte = f"{valeur:.2f}"
    return texte.replace(".", ",")


def _origine_du_point(resolved: dict[str, Any]) -> str:
    if resolved.get("valeur_point_source") == "societe":
        return "Point saisi dans les réglages de la société"
    zone = str(resolved.get("zone_libelle") or "").split(" — ")[0].strip()
    return f"Point du territoire {zone}" if zone else "Point du territoire"


def _explication_metallurgie(
    plein_mois: Any,
    resolved: dict[str, Any],
    temps_detail: dict[str, Any],
    *,
    ratio: float,
    montant_final: float,
) -> str | None:
    """Le calcul de la prime en clair, sous la ligne (métallurgie, art. 142).

    Comme le détail de Silae que l'expert-comptable a montré le 10/12/2026 :
    point × taux de la classe × 100 × années, puis les heures du mois rapportées
    à 151,67 h (heures sup majorées comprises).
    """
    meta = plein_mois.meta or {}
    try:
        point = float(meta["valeur_point"])
        taux_classe = float(meta["taux_classe"])
        annees = float(meta["annees"])
        classe = int(meta["classe"])
    except (KeyError, TypeError, ValueError):
        return None
    par_annee = point * taux_classe * 100
    phrases = [
        f"{_origine_du_point(resolved)} : {_nombre_fr(point)} € × {_nombre_court_fr(taux_classe * 100)} %"
        f" (classe {classe}) × 100 = {_nombre_court_fr(par_annee)} € par année"
        f" × {_nombre_court_fr(annees)} ans"
    ]
    majoration_fj = meta.get("majoration_forfait_jours")
    if majoration_fj:
        phrases[0] += (
            f" × {_nombre_court_fr(1 + float(majoration_fj))} (forfait en jours, art. 139)"
        )
    phrases[0] += f" = {_nombre_fr(plein_mois.montant_plein_mois)} € pour un mois plein."
    if abs(ratio - 1.0) <= 1e-6:
        return " ".join(phrases)

    if temps_detail.get("mode") == "heures":
        reference_legale = HEURES_MOIS_DUREE_LEGALE
        reference = float(temps_detail.get("reference") or 0.0)
        heures_sup = float(temps_detail.get("heures_sup_majorees") or 0.0)
        complementaires = float(temps_detail.get("heures_complementaires") or 0.0)
        present = float(temps_detail.get("temps_retenu") or 0.0) - heures_sup - complementaires
        quotite = float(temps_detail.get("quotite") or 1.0)
        majoration = float(temps_detail.get("majoration_contrat") or 1.0)
        part_payee = present / reference if reference > 0 else 0.0
        base = quotite * reference_legale
        en_plus = quotite * (majoration - 1.0) * reference_legale
        non_paye = (1.0 - part_payee) * quotite * majoration * reference_legale
        total = ratio * reference_legale
        morceaux = [f"{_nombre_fr(base)} h de base"]
        if en_plus > 0.005:
            morceaux.append(f"+ {_nombre_fr(en_plus)} h (heures sup du contrat majorées)")
        if non_paye > 0.005:
            morceaux.append(
                f"− {_nombre_fr(non_paye)} h (temps non payé : {_nombre_fr(reference - present)} h du contrat)"
            )
        if heures_sup > 0.005:
            morceaux.append(f"+ {_nombre_fr(heures_sup)} h (heures sup du mois majorées)")
        if complementaires > 0.005:
            morceaux.append(f"+ {_nombre_fr(complementaires)} h (heures complémentaires du mois)")
        if abs(base + en_plus - non_paye + heures_sup + complementaires - total) <= 0.01 and len(morceaux) > 1:
            detail = " ".join(morceaux) + f" = {_nombre_fr(total)} h"
        else:
            detail = f"{_nombre_fr(total)} h"
        phrases.append(
            f"Ce mois : {detail}, rapportées à {_nombre_fr(reference_legale)} h :"
            f" {_nombre_fr(plein_mois.montant_plein_mois)} € × {_nombre_fr(total)}"
            f" ÷ {_nombre_fr(reference_legale)} = {_nombre_fr(montant_final)} €."
        )
    else:
        phrases.append(
            f"Ce mois : {_nombre_fr(ratio * 100)} % du temps payé :"
            f" {_nombre_fr(plein_mois.montant_plein_mois)} € × {_nombre_court_fr(ratio)}"
            f" = {_nombre_fr(montant_final)} €."
        )
    return " ".join(phrases)


def _presentation(
    plein_mois: Any,
    montant_final: float,
    ratio: float,
    *,
    au_prorata: bool | None = None,
    heures_sup: bool = False,
) -> tuple[str, float, float]:
    """Libellé, base et taux imprimés ; le montant ne change jamais.

    Métallurgie (taux par classe, E1 du 03/12) : en base le nombre d'années, en taux
    la valeur d'une année ce mois-ci (point × taux de la classe × 100, majoré au forfait
    jours, au prorata du temps payé), pour que base × taux redonne le montant au centime
    même lu à quatre décimales (écart au plus 15 × 0,00005 €). Le taux de la classe
    passe dans le libellé, en mots. Les autres conventions gardent leur présentation
    (salaire × taux du barème).

    Le libellé dit ce qui fait bouger la prime : « au prorata du temps payé » quand
    le temps payé baisse (absences non payées, activité partielle, temps partiel),
    « heures sup majorées comprises » quand elles la font monter (retour d'Elsa du
    09/12/2026 : « au prorata » seul sur une prime plus haute se lisait comme une
    prime réduite pendant l'arrêt maladie).
    """
    meta = plein_mois.meta or {}
    annees = meta.get("annees")
    classe = meta.get("classe")
    taux_classe = meta.get("taux_classe")
    if classe is not None and taux_classe is not None and annees:
        annees_f = float(annees)
        libelle = libelle_prime_metallurgie(
            annees_f,
            int(classe),
            float(taux_classe),
            majoration_forfait_jours=meta.get("majoration_forfait_jours"),
            au_prorata=(abs(ratio - 1.0) > 1e-9) if au_prorata is None else au_prorata,
            heures_sup=heures_sup,
        )
        return libelle, round(annees_f, 2), montant_final / annees_f
    taux = montant_final / plein_mois.base_plein_mois if plein_mois.base_plein_mois else ratio
    return plein_mois.libelle, plein_mois.base_plein_mois, taux


def calculer_ligne_prime_anciennete(
    contexte: ContextePaie,
    *,
    date_debut_periode: date,
    date_fin_periode: date,
    jours_maintien: set[int | date] | None = None,
    temps_du_mois: TempsDuMois | None = None,
) -> dict[str, Any] | None:
    """Calcule la ligne bulletin prime d'ancienneté (avec prorata si activé).

    `temps_du_mois` : ce que le générateur a retenu du mois (absences non payées,
    activité partielle, arrêts, jours hors contrat, heures sup). Le prorata en
    suit le temps payé (`temps_travail_mois.ratio_du_temps_paye`). Sans lui, le
    mois est réputé payé en entier.
    """
    # Les jours maintenus en dates de la période : un jour d'un autre mois n'est
    # jamais pris pour celui du mois qui porte le même numéro.
    maintenus = dates_maintenues(jours_maintien, date_debut_periode, date_fin_periode)
    specificites = contexte.contrat.get("specificites_paie", {}) or {}
    if isinstance(specificites, dict):
        prime_anc_spec = specificites.get("prime_anciennete", {}) or {}
        if isinstance(prime_anc_spec, dict) and prime_anc_spec.get(
            "incluse_dans_salaire_base"
        ):
            # La prime d'ancienneté est fondue dans le salaire de base
            # contractuel de ce salarié (cas rare mais réel : le bulletin
            # réel ne l'affiche pas comme ligne séparée). Le calcul reste
            # actif et correct pour tous les autres salariés — ce flag est
            # scopé par salarié via specificites_paie, jamais un hard-code.
            return None
    date_entree = _resolve_date_entree(contexte)
    if not date_entree:
        return None

    idcc = (
        contexte.contrat.get("remuneration", {})
        .get("convention_collective", {})
        .get("idcc")
    )
    if not idcc:
        return None

    regles_cc = contexte.baremes.get("conventions_collectives", {}).get(
        f"idcc_{idcc}", {}
    )
    if not regles_cc and str(idcc).isdigit():
        for variant in (str(idcc).zfill(4), str(idcc).lstrip("0") or "0"):
            regles_cc = contexte.baremes.get("conventions_collectives", {}).get(
                f"idcc_{variant}", {}
            )
            if regles_cc:
                break

    regles_prime = regles_cc.get("prime_anciennete", {})
    if not regles_prime:
        return None

    # La valeur du point du mois : un point territorial nouveau vaut dès la
    # publication de son extension (audit du 03/11/2026, B 3).
    resolved = resolve_prime_anciennete_config(
        regles_prime, contexte.entreprise, a_la_date=date_fin_periode
    )
    anciennete_annees = compute_anciennete_annees(
        date_entree, date_fin_periode, mode="floor"
    )
    anciennete_annees = cap_anciennete_annees(anciennete_annees, regles_prime)

    eligible, motif, motif_code = check_eligibilite_prime_anciennete(
        regles_prime=regles_prime,
        contrat=contexte.contrat,
        anciennete_annees=anciennete_annees,
        statut=contexte.statut_salarie,
        min_annees_override=resolved.get("min_annees_override"),
    )
    if not eligible:
        # Ancienneté insuffisante = cas normal d'un salarié récent (pas une anomalie
        # actionnable) : on n'émet pas d'alerte. Les autres motifs (statut exclu,
        # classification manquante) restent signalés par controle_prime_anciennete.
        if (
            motif
            and motif_code != MOTIF_ANCIENNETE_INSUFFISANTE
            and hasattr(contexte, "alertes_baremes")
        ):
            if isinstance(contexte.alertes_baremes, list):
                contexte.alertes_baremes.append(
                    {
                        "code": "prime_anciennete_non_eligible",
                        "message": motif,
                        "critique": False,
                        "severity": "info",
                    }
                )
        return None

    # Avant le premier palier du barème, l'absence de prime est normale :
    # `calculer_prime_anciennete_plein_mois` retourne None car le taux vaut 0,
    # ce qui ne doit pas être confondu avec une classification incomplète.
    paliers = regles_prime.get("bareme") or []
    seuils = []
    for palier in paliers:
        try:
            seuils.append(float(palier.get("annees_min")))
        except (AttributeError, TypeError, ValueError):
            continue
    if seuils and anciennete_annees < min(seuils):
        return None

    if est_prime_metallurgie(regles_prime) and resolved.get("valeur_point") is None:
        cp = resolved.get("code_postal") or code_postal_from_entreprise(
            contexte.entreprise
        )
        if isinstance(contexte.alertes_baremes, list):
            contexte.alertes_baremes.append(
                {
                    "code": "prime_anciennete_vp_zone_introuvable",
                    "message": message_point_introuvable(cp),
                    "critique": False,
                    "severity": "warning",
                }
            )
        return None

    minima_applicables = resolve_salaires_minima(
        regles_cc,
        code_postal=code_postal_from_entreprise(contexte.entreprise),
    )

    plein_mois = calculer_prime_anciennete_plein_mois(
        regles_prime=regles_prime,
        contrat=contexte.contrat,
        anciennete_annees=anciennete_annees,
        salaire_base_mensuel=_salaire_base_prime_anciennete(contexte),
        minima_applicables=minima_applicables,
        valeur_point=resolved.get("valeur_point"),
    )
    if plein_mois is None:
        if isinstance(contexte.alertes_baremes, list):
            contexte.alertes_baremes.append(
                {
                    "code": "prime_anciennete_classification_manquante",
                    "message": (
                        "Prime d'ancienneté non calculée : classification "
                        "conventionnelle (classe) manquante ou incomplète."
                    ),
                    "critique": False,
                    "severity": "warning",
                }
            )
        return None

    # CCN métallurgie, art. 142 : la prime « supporte […] les majorations […] au titre des
    # conventions de forfait en jours sur l'année, soit la majoration de 30 % dans les conditions
    # de l'article 139 » (Légifrance KALIARTI000046999200, ouvert le 08/11/2026).
    # La convention (IDCC 3248) l'impose, quel que soit le nom de la méthode des règles en base
    # (« valeur_du_point » avec un taux par classe chez Cartol et LEWIS).
    if str(idcc).strip().lstrip("0") == "3248" and getattr(contexte, "is_forfait_jour", False):
        plein_mois = replace(
            plein_mois,
            montant_plein_mois=round(plein_mois.montant_plein_mois * (1 + MAJORATION_FORFAIT_JOURS_METALLURGIE), 2),
            meta={**(plein_mois.meta or {}), "majoration_forfait_jours": MAJORATION_FORFAIT_JOURS_METALLURGIE},
        )

    prorata_cfg = _prorata_config(regles_prime, resolved)
    ratio = 1.0
    #: Le ratio du seul temps payé, sans les heures sup ni le plafond : il dit si
    #: le temps payé baisse ; l'écart avec `ratio`, si les heures sup la montent.
    ratio_du_temps_seul = 1.0
    temps_detail: dict[str, Any] = {}

    if prorata_cfg["enabled"] and prorata_cfg["mode"] != "none":
        plafond = prorata_cfg.get("ratio_plafond")
        try:
            plafond_f = float(plafond) if plafond is not None else None
        except (TypeError, ValueError):
            plafond_f = None

        # Les deux modes en base (« heures_contrat », et « jours_forfait » choisi
        # pour un forfait) mènent à la même règle : le temps payé du mois, mesuré
        # par le générateur dans son unité (heures, ou jours au forfait).
        if temps_du_mois is None:
            temps_du_mois = TempsDuMois(unite="heures", reference=1.0)
        if not est_prime_metallurgie(regles_prime) and temps_du_mois.majoration_contrat != 1.0:
            # La majoration des heures sup du contrat vient de l'art. 142 de la métallurgie. Ailleurs
            # (plasturgie : pourcentage d'un salaire de base qui porte déjà les heures sup
            # structurelles), elle les compterait deux fois (relecture du 11/12/2026).
            temps_du_mois = replace(temps_du_mois, majoration_contrat=1.0)
        if not est_prime_metallurgie(regles_prime) and temps_du_mois.heures_complementaires:
            # « Varie avec l'horaire de travail » : art. 142 de la métallurgie, elle seule.
            temps_du_mois = replace(temps_du_mois, heures_complementaires=0.0)
        # La prime d'un mois travaillé (plein mois × quotité du temps partiel ou du
        # forfait réduit, × majoration du contrat au-delà de 35 h) entre dans l'assiette de l'indemnité d'activité
        # partielle (R5122-18 ; `activite_partielle.indemnite_avec_la_prime`),
        # même quand un mois chômé en entier ramène la prime à zéro. Seulement
        # quand la prime baisse avec les heures chômées : une prime versée en
        # entier (sans prorata) les paie déjà, la compter deux fois serait trop.
        contexte.prime_anciennete_plein_mois = round(
            plein_mois.montant_plein_mois
            * part_du_mois_plein(
                temps_du_mois, inclure_heures_sup=prorata_cfg["inclure_heures_sup"]
            ),
            2,
        )
        temps = ratio_du_temps_paye(
            temps_du_mois,
            jours_maintien=maintenus,
            maladie_si_maintien=prorata_cfg["maladie_si_maintien"],
            inclure_heures_sup=prorata_cfg["inclure_heures_sup"],
            ratio_plafond=plafond_f,
        )
        ratio = temps.ratio
        ratio_du_temps_seul = ratio_du_temps_paye(
            temps_du_mois,
            jours_maintien=maintenus,
            maladie_si_maintien=prorata_cfg["maladie_si_maintien"],
            inclure_heures_sup=False,
            ratio_plafond=None,
        ).ratio
        temps_detail = {
            "temps_retenu": temps.temps_retenu,
            "reference": temps.reference,
            "ratio": temps.ratio,
            "mode": temps.mode,
            **temps.detail,
        }

        if ratio <= 0 and isinstance(contexte.alertes_baremes, list):
            contexte.alertes_baremes.append(
                {
                    "code": "prime_anciennete_prorata_zero",
                    "message": (
                        "Prime d'ancienneté nulle : temps de travail du mois insuffisant "
                        "(sans maintien de salaire)."
                    ),
                    "critique": False,
                    "severity": "info",
                }
            )

    montant_final = round(plein_mois.montant_plein_mois * ratio, 2)
    if montant_final <= 0:
        return None
    _signaler_prime_sur_un_mois_sans_salaire(
        contexte,
        montant_final,
        temps_du_mois,
        jours_maintien=maintenus,
        maladie_si_maintien=prorata_cfg["maladie_si_maintien"],
    )

    # Les heures complémentaires montent aussi la prime. Le libellé ne les nomme pas :
    # la DSN lirait la prime comme des heures payées ; l'explication les dit.
    part_complementaires = 0.0
    if temps_detail.get("heures_complementaires") and temps_du_mois is not None:
        part_complementaires = float(temps_detail["heures_complementaires"]) / float(
            temps_du_mois.reference_heures_sup or temps_du_mois.reference
        )

    libelle, quantite, taux_affichage = _presentation(
        plein_mois,
        montant_final,
        ratio,
        au_prorata=ratio_du_temps_seul < 1.0 - 1e-6,
        heures_sup=ratio - part_complementaires > max(ratio_du_temps_seul, 0.0) + 1e-6,
    )

    ligne: dict[str, Any] = {
        "libelle": libelle,
        "quantite": quantite,
        "taux": round(taux_affichage, 6),
        "gain": montant_final,
        "perte": None,
    }
    explication = _explication_metallurgie(
        plein_mois, resolved, temps_detail, ratio=ratio, montant_final=montant_final
    )
    if explication:
        ligne["explication"] = explication
    return {
        **ligne,
        "meta": {
            "plein_mois": plein_mois.montant_plein_mois,
            "ratio_prorata": ratio,
            "valeur_point": resolved.get("valeur_point"),
            **plein_mois.meta,
            **temps_detail,
        },
    }
