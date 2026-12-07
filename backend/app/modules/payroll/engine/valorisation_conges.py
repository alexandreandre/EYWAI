"""Valorisation des congés payés : réglage de la société (CP-MAINT, 03/12/2026).

Sources ouvertes le 06/12/2026 :
- C. trav. L3141-24 (Légifrance, en vigueur depuis le 24/04/2024) : I. l'indemnité
  est égale au dixième de la rémunération brute totale de la période de
  référence, au prorata du congé dû ; II. elle ne peut être inférieure à la
  rémunération qu'aurait perçue le salarié s'il avait continué à travailler.
  L'article ne fixe pas le moment de la comparaison.
- Service-public F33359 (vérifié le 06/02/2026) : « C'est le montant le plus
  avantageux qui est versé » ; l'indemnité « est versée à la date habituelle de
  paiement du salaire ».

Deux valeurs, rangées dans `companies.settings.valorisation_conges` :
- `plus_favorable` (défaut, clé absente) : chaque mois, le plus avantageux des
  deux ; c'est le calcul d'avant ce réglage, inchangé au centime ;
- `maintien` : chaque mois, le maintien de salaire. Le plus avantageux est
  calculé quand même ; l'écart est gardé au bulletin (`valorisation_conges`),
  après les corrections à la main de la ligne (le plus avantageux moins le
  versé). À la fin de la période (mois du dernier jour de la période de
  référence) et à la sortie, le bulletin signale le reste dû, à verser par une
  ligne « Régularisation de congés payés ». La loi veut le plus avantageux : ce
  mode n'est tenable qu'avec cette alerte et cette ligne.

Corrections de la relecture du 06/12 :
- une régularisation solde d'abord le reste des périodes closes, la plus
  ancienne en premier ; seul l'excédent compte pour la période du mois. Tant
  qu'une période close a un reste, chaque bulletin le signale (D1) ;
- les écarts gardés se relisent sur les bulletins quel que soit le réglage :
  revenir au défaut ne les efface pas (D2) ;
- au CDD, le minimum légal L1242-16 verse déjà l'écart des congés pris : ce
  qu'il ajoute aux périodes se déduit du reste dû (D4) ;
- bulletins d'avant illisibles : une alerte le dit (D6).

Deuxième relecture (07/12) :
- une ligne « Régularisation de congés payés » s'inscrit toujours au bloc,
  quel que soit le réglage, lecture échouée comprise (R2) ;
- au maintien, le minimum du CDD compare aussi les régularisations versées
  pendant le contrat : il ne les repaie pas ; un trop-versé s'affiche (R3) ;
- seuls les bulletins du contrat en cours sont relus (période ≥ son début,
  contrat nul compris), sur trois ans glissants (R4, R5).

L'indemnité compensatrice de fin de contrat compare toujours les deux règles
(`calcul_indemnites_sortie`), quel que soit le réglage.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any

CLE_VALORISATION_CONGES = "valorisation_conges"
PLUS_FAVORABLE = "plus_favorable"
MAINTIEN = "maintien"
VALEURS_VALORISATION = (PLUS_FAVORABLE, MAINTIEN)

#: Libellé de la ligne que la RH saisit pour verser le reste dû (saisie du mois
#: ou prime du catalogue de ce nom).
LIBELLE_REGULARISATION_CONGES = "Régularisation de congés payés"
CODE_ALERTE_REGULARISATION = "conges_dixieme_a_regulariser"
#: Clé du bulletin (posée au mode « maintien », ou tant qu'un écart gardé reste dû).
CLE_BULLETIN = "valorisation_conges"
#: Clé de la photographie du dixième (cumuls lus) : les mouvements des bulletins d'avant.
CLE_PHOTOGRAPHIE = "valorisation"


def valorisation_des_parametres(parametres_paie: Mapping[str, Any] | None) -> str:
    """Le réglage lu dans `parametres_paie` (moteur) ; toute autre valeur vaut le défaut."""
    valeur = (parametres_paie or {}).get(CLE_VALORISATION_CONGES) if isinstance(parametres_paie, Mapping) else None
    return MAINTIEN if valeur == MAINTIEN else PLUS_FAVORABLE


def valorisation_de_la_societe(company: Mapping[str, Any] | None) -> str:
    """Le réglage lu dans la ligne `companies` (générateurs)."""
    reglages = (company or {}).get("settings") if isinstance(company, Mapping) else None
    return valorisation_des_parametres(reglages if isinstance(reglages, Mapping) else None)


def parametres_de_valorisation(company: Mapping[str, Any] | None) -> dict[str, str]:
    """La clé de `parametres_paie` (entreprise.json) : posée seulement au mode
    « maintien », pour que les autres bulletins restent identiques à la clé."""
    if valorisation_de_la_societe(company) == MAINTIEN:
        return {CLE_VALORISATION_CONGES: MAINTIEN}
    return {}


def valider_valorisation_conges(valeur: Any) -> str | None:
    """None retire la clé (défaut : le plus favorable chaque mois)."""
    if valeur is None:
        return None
    if valeur not in VALEURS_VALORISATION:
        raise ValueError(
            "La valorisation des congés payés est « Le plus favorable chaque mois » "
            "ou « Maintien chaque mois »."
        )
    return str(valeur)


def _normaliser(texte: Any) -> str:
    sans_accents = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode()
    return " ".join(sans_accents.lower().split())


_LIBELLE_NORMALISE = _normaliser(LIBELLE_REGULARISATION_CONGES)


def est_ligne_de_regularisation(ligne: Mapping[str, Any]) -> bool:
    return _normaliser(ligne.get("libelle") or ligne.get("name")).startswith(_LIBELLE_NORMALISE)


def montant_regularise(lignes: Iterable[Any]) -> float:
    """Ce que les lignes « Régularisation de congés payés » versent (gain moins perte)."""
    total = 0.0
    for ligne in lignes or []:
        if isinstance(ligne, Mapping) and est_ligne_de_regularisation(ligne):
            gain = ligne.get("gain")
            if gain is None:
                gain = ligne.get("montant")
            total += float(gain or 0.0) - float(ligne.get("perte") or 0.0)
    return round(total, 2)


def ecart_du_mois(maintien: float, plus_favorable: float) -> dict[str, float]:
    """Ce que le mois aurait versé au plus favorable, et l'écart non versé."""
    m = round(float(maintien or 0.0), 2)
    p = round(max(float(plus_favorable or 0.0), m), 2)
    return {"maintien": m, "plus_favorable": p, "ecart": round(p - m, 2)}


def periode_du_mois(annee: int, mois: int, mois_debut: int) -> date:
    """Premier jour de la période de référence qui contient le mois."""
    return date(annee if mois >= mois_debut else annee - 1, mois_debut, 1)


def fin_de_periode(debut: date) -> date:
    """Dernier jour de la période de référence commencée le `debut`."""
    try:
        lendemain = debut.replace(year=debut.year + 1)
    except ValueError:  # 29 février
        lendemain = debut.replace(year=debut.year + 1, day=28)
    return lendemain - timedelta(days=1)


def mouvement_du_bulletin(annee: int, mois: int, bloc: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Ce qu'un bulletin a gardé (écart) et versé (régularisation, plancher du CDD)."""
    if not isinstance(bloc, Mapping):
        return None
    return {
        "annee": int(annee),
        "mois": int(mois),
        "ecart": round(float(bloc.get("ecart") or 0.0), 2),
        "regularise": round(float(bloc.get("regularise") or 0.0), 2),
        "absorbe": round(float(bloc.get("absorbe_par_plancher") or 0.0), 2),
    }


def _solder(restes: dict[date, float], periodes: Iterable[date], montant: float) -> float:
    """Solde le reste positif des `periodes`, dans l'ordre ; rend ce qui n'a rien soldé."""
    for periode in periodes:
        if montant <= 0:
            break
        pris = min(max(restes.get(periode, 0.0), 0.0), montant)
        restes[periode] = restes.get(periode, 0.0) - pris
        montant -= pris
    return montant


def restes_par_periode(mouvements: Iterable[Mapping[str, Any]], mois_debut: int) -> dict[date, float]:
    """Le reste dû de chaque période, mouvement par mouvement, dans l'ordre des mois.

    L'écart d'un mois va à sa période. Une régularisation va d'abord au reste des
    périodes closes, la plus ancienne en premier ; seul l'excédent compte pour la
    période du mois, qui peut passer en négatif (trop-versé, ou avance que les
    écarts suivants rattrapent). Ce que le minimum du CDD ajoute (`absorbe`) ne
    solde que des restes positifs : au-delà, il est dû par la loi, ce n'est pas
    un trop-versé.
    """
    restes: dict[date, float] = {}
    for mv in sorted(mouvements or [], key=lambda m: (int(m["annee"]), int(m["mois"]))):
        periode = periode_du_mois(int(mv["annee"]), int(mv["mois"]), mois_debut)
        restes[periode] = restes.get(periode, 0.0) + float(mv.get("ecart") or 0.0)
        closes = sorted(q for q in restes if q < periode)
        excedent = _solder(restes, closes, float(mv.get("regularise") or 0.0))
        restes[periode] -= excedent
        _solder(restes, [*closes, periode], float(mv.get("absorbe") or 0.0))
    return {q: round(v, 2) for q, v in sorted(restes.items())}


def _euros(x: float) -> str:
    return f"{x:,.2f} €".replace(",", " ").replace(".", ",")


def _periode_en_clair(debut: date) -> str:
    return f"du {debut:%d/%m/%Y} au {fin_de_periode(debut):%d/%m/%Y}"


#: Où lire les écarts mois par mois (le tableau des congés n'a pas de montant) :
#: l'explication de la ligne, que l'onglet « Détail » du bulletin affiche.
OU_LIRE = "l'onglet « Détail » de chaque bulletin de la période, ligne « Indemnité de congés payés »"


def alerte_de_regularisation(
    mouvements: Iterable[Mapping[str, Any]],
    *,
    mois_debut: int,
    annee: int,
    mois: int,
    sortie: bool,
) -> dict[str, Any] | None:
    """Le reste dû au plus avantageux (L3141-24), mouvements du mois compris :
    - chaque mois, celui des périodes closes ;
    - au dernier mois de la période, et à la sortie, celui de la période en cours.
    None s'il n'y a rien à verser."""
    restes = restes_par_periode(mouvements, mois_debut)
    courante = periode_du_mois(annee, mois, mois_debut)
    dernier_mois = (fin_de_periode(courante).year, fin_de_periode(courante).month) == (annee, mois)
    dus = [(q, r) for q, r in restes.items() if q < courante and r >= 0.01]
    reste_courant = restes.get(courante, 0.0)
    if reste_courant >= 0.01 and (dernier_mois or sortie):
        dus.append((courante, reste_courant))
    if not dus:
        return None
    total = round(sum(r for _, r in dus), 2)
    if sortie:
        quand = "à la sortie"
    elif dus[-1][0] == courante:
        quand = "à la fin de la période"
    else:
        quand = "dès ce mois"
    detail = " ; ".join(
        f"période {_periode_en_clair(q)}{' (close)' if q < courante else ''} : {_euros(r)}" for q, r in dus
    )
    message = (
        f"Congés payés valorisés au maintien : la règle du dixième dépasse ce qui a été versé. "
        f"Reste dû — {detail}. La loi veut le plus avantageux (C. trav. L3141-24) : {quand}, saisir une ligne "
        f"« {LIBELLE_REGULARISATION_CONGES} » de {_euros(total)} (elle solde d'abord la période la plus ancienne). "
        f"Écarts mois par mois : {OU_LIRE}."
    )
    return {
        "code": CODE_ALERTE_REGULARISATION,
        "severity": "warning",
        "critique": False,
        "message": message,
        "montant": total,
        "periodes": [{"debut": q.isoformat(), "fin": fin_de_periode(q).isoformat(), "reste": r} for q, r in dus],
    }


CODE_ALERTE_TROP_VERSE = "conges_regularisation_trop_versee"


def alerte_de_trop_verse(
    mouvements: Iterable[Mapping[str, Any]],
    *,
    mois_debut: int,
    annee: int,
    mois: int,
    sortie: bool,
) -> dict[str, Any] | None:
    """Un reste dû négatif (régularisation au-delà des écarts gardés) s'affiche,
    jamais tu : au dernier mois de la période pour celle-ci, à la sortie pour
    toutes. En cours de période, une avance n'est pas encore un trop-versé."""
    restes = restes_par_periode(mouvements, mois_debut)
    courante = periode_du_mois(annee, mois, mois_debut)
    dernier_mois = (fin_de_periode(courante).year, fin_de_periode(courante).month) == (annee, mois)
    trop = [(q, round(-r, 2)) for q, r in restes.items() if r <= -0.01 and (sortie or (dernier_mois and q == courante))]
    if not trop:
        return None
    total = round(sum(t for _, t in trop), 2)
    detail = " ; ".join(f"période {_periode_en_clair(q)} : {_euros(t)}" for q, t in trop)
    quand = "à la sortie" if sortie else "à la fin de la période"
    return {
        "code": CODE_ALERTE_TROP_VERSE,
        "severity": "info",
        "critique": False,
        "message": (
            f"Congés payés : les lignes « {LIBELLE_REGULARISATION_CONGES} » dépassent les écarts gardés "
            f"au maintien ({quand}). Trop-versé — {detail}. Montants mois par mois : {OU_LIRE}."
        ),
        "montant": total,
        "periodes": [{"debut": q.isoformat(), "fin": fin_de_periode(q).isoformat(), "trop_verse": t} for q, t in trop],
    }


def reste_du_total(mouvements: Iterable[Mapping[str, Any]], mois_debut: int) -> float:
    """Le reste dû au plus avantageux, toutes périodes (écran de la société)."""
    return round(sum(r for r in restes_par_periode(mouvements, mois_debut).values() if r >= 0.01), 2)


CODE_ALERTE_LECTURE = "conges_valorisation_illisible"


def alerte_de_lecture_impossible() -> dict[str, Any]:
    """Jamais d'état silencieux : sans les bulletins d'avant, le reste dû est inconnu."""
    return {
        "code": CODE_ALERTE_LECTURE,
        "severity": "warning",
        "critique": False,
        "message": (
            "Valorisation des congés au maintien : les bulletins d'avant ce mois n'ont pas pu être relus, "
            "le reste dû au titre du dixième (C. trav. L3141-24) n'est pas calculé ce mois-ci. Régénérer le "
            f"bulletin ; sinon, vérifier les écarts sur {OU_LIRE}."
        ),
    }


def _mode_du_contexte(contexte: Any) -> str:
    entreprise = getattr(contexte, "entreprise", None) or {}
    return valorisation_des_parametres(entreprise.get("parametres_paie") if isinstance(entreprise, Mapping) else None)


def texte_du_maintien(contexte: Any, indemnite: float) -> str | None:
    """La phrase d'arbitrage du bulletin au réglage « maintien chaque mois »."""
    if _mode_du_contexte(contexte) != MAINTIEN:
        return None
    return (
        f"L'indemnité de congés payés est calculée au maintien de salaire ({_euros(float(indemnite or 0.0))}), "
        "selon le réglage de la société ; la règle du dixième est comparée à la fin de la période "
        "et à la sortie, et l'écart éventuel versé par une régularisation."
    )


_INDEMNITE_NORMALISEE = _normaliser("Indemnité de congés payés")


def _est_indemnite_du_mois(ligne: Mapping[str, Any]) -> bool:
    texte = _normaliser(ligne.get("libelle"))
    return texte.startswith(_INDEMNITE_NORMALISEE) and "compensatrice" not in texte


def indemnite_versee(lignes: Iterable[Any]) -> tuple[float, bool]:
    """L'indemnité de congés du mois réellement versée, corrections à la main comprises
    (ni l'indemnité compensatrice de fin de contrat, ni la régularisation), et si
    une de ses lignes a été corrigée à la main."""
    total, corrigee = 0.0, False
    for ligne in lignes or []:
        if isinstance(ligne, Mapping) and _est_indemnite_du_mois(ligne):
            total += float(ligne.get("gain") or 0.0) - float(ligne.get("perte") or 0.0)
            corrigee = corrigee or bool(ligne.get("correction"))
    return round(total, 2), corrigee


def expliquer_l_ecart(lignes_du_brut: Iterable[Any], bloc: Mapping[str, Any] | None) -> None:
    """Ajoute à l'explication de la ligne « Indemnité de congés payés » du mois
    l'écart gardé, pour l'onglet « Détail » du bulletin (seulement quand le mois
    a calculé un congé). Appelé après `poser_explications`."""
    if not isinstance(bloc, Mapping) or not float(bloc.get("plus_favorable") or 0.0):
        return
    ligne = next((l for l in lignes_du_brut or [] if isinstance(l, dict) and _est_indemnite_du_mois(l)), None)
    if ligne is None:
        return
    verse = bloc.get("verse")
    debut = (
        f"Ligne corrigée à la main : {_euros(float(verse))} versés"
        if verse is not None
        else f"Payée au maintien de salaire ({_euros(float(bloc.get('maintien') or 0.0))}), réglage de la société"
    )
    ecart = float(bloc.get("ecart") or 0.0)
    deja = str(ligne.get("explication") or "").strip().rstrip(".")
    ligne["explication"] = (deja + ". " if deja else "") + (
        f"{debut} ; le plus avantageux (règle du dixième comprise) donnait {_euros(float(bloc['plus_favorable']))}. "
        + (
            f"Écart gardé : {_euros(ecart)}, à verser par une ligne « {LIBELLE_REGULARISATION_CONGES} » "
            "à la fin de la période ou à la sortie (C. trav. L3141-24)."
            if ecart >= 0.01
            else "Aucun écart ce mois-ci."
        )
    )


def absorbe_par_le_plancher(detail_fin_contrat: Mapping[str, Any] | None) -> float:
    """Ce que le minimum légal du CDD (L1242-16) verse au-delà des périodes : il
    comprend déjà l'écart des congés pris pendant le contrat."""
    if not isinstance(detail_fin_contrat, Mapping) or detail_fin_contrat.get("plancher") is None:
        return 0.0
    par_periode = sum(float(p.get("retenu") or 0.0) for p in detail_fin_contrat.get("periodes") or [] if isinstance(p, Mapping))
    return round(max(float(detail_fin_contrat.get("total") or 0.0) - par_periode, 0.0), 2)


def _photographie(contexte: Any) -> Mapping[str, Any] | None:
    """Ce que la photographie du dixième a relu des bulletins d'avant (None : rien)."""
    photographie = (getattr(contexte, "cumuls", None) or {}).get("reference_dixieme_conges")
    lue = photographie.get(CLE_PHOTOGRAPHIE) if isinstance(photographie, Mapping) else None
    return lue if isinstance(lue, Mapping) else None


def regularise_pendant_le_contrat(contexte: Any, lignes_du_brut: Iterable[Any]) -> float:
    """Au maintien : les régularisations de congés versées pendant le contrat
    (bulletins d'avant, relus, et lignes du mois). Le minimum L1242-16 les
    compare : il ne repaie pas ce qui a déjà été versé. Au défaut : 0, le
    minimum ne change pas."""
    if _mode_du_contexte(contexte) != MAINTIEN:
        return 0.0
    historique = (_photographie(contexte) or {}).get("historique") or []
    avant = sum(float(m.get("regularise") or 0.0) for m in historique if isinstance(m, Mapping))
    return round(avant + montant_regularise(lignes_du_brut), 2)


def bloc_et_alerte_du_bulletin(
    contexte: Any,
    lignes_du_brut: Iterable[Any],
    annee: int,
    mois: int,
    *,
    sortie: bool,
    detail_fin_contrat: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """(bloc `valorisation_conges` du bulletin, alertes : reste dû, trop-versé,
    ou bulletins d'avant illisibles).

    Les écarts gardés et les alertes ne dépendent pas du réglage du moment : ils
    se lisent sur les bulletins (photographie `valorisation` des cumuls). Au
    défaut, une société sans écart gardé ni ligne « Régularisation de congés
    payés » n'a ni bloc ni alerte : son bulletin est inchangé. Une ligne de
    régularisation, elle, s'inscrit toujours au bloc : sans quoi elle ne serait
    comptée nulle part, et le reste réclamé chaque mois.
    """
    lignes = [l for l in lignes_du_brut or [] if isinstance(l, Mapping)]
    mode = _mode_du_contexte(contexte)
    lue = _photographie(contexte)
    historique = list((lue or {}).get("historique") or [])
    mois_debut = int((lue or {}).get("mois_debut") or 6)
    calcule = getattr(contexte, "valorisation_conges_du_mois", None)
    garde_avant = any(float(m.get("ecart") or 0.0) for m in historique)
    regularise = montant_regularise(lignes)
    if mode != MAINTIEN and not garde_avant and not regularise:
        # Au défaut, rien à relire ni à inscrire : le bulletin reste celui d'avant
        # le réglage, même si la lecture a échoué.
        return None, []
    du_mois = dict(calcule or ecart_du_mois(0.0, 0.0))
    if calcule:
        verse, corrigee = indemnite_versee(lignes)
        if corrigee:
            # Ligne corrigée à la main : l'écart est ce que le plus avantageux
            # aurait versé au-delà de l'indemnité réellement versée.
            du_mois["verse"] = verse
            du_mois["ecart"] = round(max(float(du_mois["plus_favorable"]) - verse, 0.0), 2)
    absorbe = absorbe_par_le_plancher(detail_fin_contrat) if sortie else 0.0
    courant = {"annee": annee, "mois": mois, "ecart": du_mois["ecart"], "regularise": regularise, "absorbe": absorbe}
    alertes: list[dict[str, Any]] = []
    if lue is None or lue.get("lecture") == "echec":
        # Jamais d'état silencieux : sans les bulletins d'avant, le reste dû est inconnu.
        alertes.append(alerte_de_lecture_impossible())
        if not (calcule or regularise or absorbe):
            return None, alertes
    else:
        mouvements = [*historique, courant]
        for alerte in (
            alerte_de_regularisation(mouvements, mois_debut=mois_debut, annee=annee, mois=mois, sortie=sortie),
            alerte_de_trop_verse(mouvements, mois_debut=mois_debut, annee=annee, mois=mois, sortie=sortie),
        ):
            if alerte:
                alertes.append(alerte)
    # Un bulletin sans congé calculé, sans régularisation ni alerte reste identique à la clé.
    if not (calcule or regularise or absorbe or alertes):
        return None, []
    bloc = {
        "mode": mode,
        "periode": periode_du_mois(annee, mois, mois_debut).isoformat(),
        **du_mois,
        "regularise": regularise,
    }
    if absorbe:
        bloc["absorbe_par_plancher"] = absorbe
    return bloc, alertes
