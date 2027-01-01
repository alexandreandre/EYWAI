"""
Chargement centralisé des barèmes payroll_config (moteur + simulation + tests).
"""

from __future__ import annotations

import json
import logging
import threading
import unicodedata
from datetime import date
from typing import Any, Dict, List, Optional

from app.modules.payroll.engine import legal_constants as lc


def _float_in_range(value: Any, *, name: str, min_v: float, max_v: float) -> Optional[str]:
    if value is None:
        return f"{name} manquant"
    try:
        f = float(value)
    except (TypeError, ValueError):
        return f"{name} non numérique: {value!r}"
    if not (min_v <= f <= max_v):
        return f"{name}={f} hors [{min_v}, {max_v}]"
    return None


def ensure_dict(val: Any) -> Dict[str, Any]:
    """Normalise une valeur attendue en dict (règles CCN, etc.)."""
    if val is None:
        return {}
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return val if isinstance(val, dict) else {}


def ensure_config_data(val: Any) -> Any:
    """Normalise payroll_config.config_data (dict, liste JSON, ou chaîne JSON).

    Important : certains barèmes (ex. taux_vmrr) sont stockés comme listes de
    lignes — ne pas les réduire à {} via ensure_dict.
    """
    if val is None:
        return {}
    if isinstance(val, (dict, list)):
        return val
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
        except json.JSONDecodeError:
            return {}
        if isinstance(parsed, (dict, list)):
            return parsed
        return {}
    return {}


def charger_db_baremes(supabase) -> Dict[str, Any]:
    """Lit payroll_config actif et retourne config_key -> config_data.

    Dans un calcul en lecture seule (le brut d'une prime rejoue le bulletin
    plusieurs fois, lot 31), les 4 Mo de barèmes ne se décodent qu'une fois.
    Entre deux calculs, le processus les garde tant que leur empreinte en base
    n'a pas changé (`_lire_db_baremes_gardes`).
    """
    from app.core.lecture_seule import lire_une_fois

    cle = (
        "payroll_config",
        getattr(supabase, "supabase_url", None),
        getattr(supabase, "supabase_key", None),
    )
    return lire_une_fois(cle, lambda: _lire_db_baremes_gardes(supabase, cle))


# ── Barèmes gardés par processus ───────────────────────────────────────────
#
# Chaque génération, aperçu ou simulation relisait les 4 Mo des barèmes actifs
# (`taux_vmrr` en fait 99 %) : 43 % du temps base du backend (audit de
# modernisation du 03/11/2026, R2 geste 4a). Le processus les garde désormais,
# et vérifie à chaque chargement, par une requête de quelques centaines
# d'octets, qu'aucune ligne active n'a changé : l'empreinte est la liste des
# (id, xmin) des lignes actives. Postgres donne un nouveau `xmin` à toute ligne
# écrite (UPDATE, même sans changer `version`, comme le font les migrations),
# une ligne ajoutée, retirée ou désactivée change la liste. Le cache se vide
# donc à la première lecture qui suit n'importe quelle écriture, quel qu'en soit
# l'auteur (autre instance du backend, script, migration, SQL à la main) : une
# invalidation à l'écriture ne verrait que celles de ce processus, une durée
# courte servirait des barèmes périmés pendant cette durée.
#
# Les barèmes sont gardés en JSON et rendus en copie neuve à chaque appel : le
# moteur peut modifier les siens sans toucher ceux du calcul suivant. Si la base
# ne donne pas `xmin`, rien n'est gardé : chaque appel relit tout, comme avant.

_COLONNES_EMPREINTE = "id, xmin"
_BAREMES_GARDES: Dict[tuple, tuple[tuple, str]] = {}
_SANS_EMPREINTE: set[tuple] = set()
_VERROU_BAREMES = threading.Lock()


def vider_baremes_gardes() -> None:
    """Oublie les barèmes gardés par ce processus (tests, outils)."""
    with _VERROU_BAREMES:
        _BAREMES_GARDES.clear()
        _SANS_EMPREINTE.clear()


def _empreinte(lignes: Any) -> Optional[tuple]:
    """(id, xmin) triés des lignes actives ; None si une ligne n'en a pas."""
    try:
        return tuple(sorted((str(ligne["id"]), str(ligne["xmin"])) for ligne in lignes))
    except (KeyError, TypeError):
        return None


def _xmin_refuse(exc: Exception) -> bool:
    """La base (PostgREST) ne sait pas rendre `xmin` : on lit sans garder."""
    code = str(getattr(exc, "code", "") or "")
    return code in {"42703", "PGRST100", "PGRST204"} or "xmin" in str(exc)


def _empreinte_en_base(supabase) -> Optional[tuple]:
    """L'empreinte des barèmes actifs en base ; None si elle n'a pas pu être lue."""
    try:
        reponse = (
            supabase.table("payroll_config")
            .select(_COLONNES_EMPREINTE)
            .eq("is_active", True)
            .execute()
        )
    except Exception:  # sans empreinte, on relit tout, comme avant
        logging.getLogger(__name__).warning(
            "Empreinte des barèmes illisible : barèmes relus en entier", exc_info=True
        )
        return None
    return _empreinte(reponse.data or [])


def _lire_db_baremes_gardes(supabase, cle: tuple) -> dict[str, Any]:
    """Les barèmes actifs : ceux gardés si leur empreinte n'a pas bougé, sinon relus."""
    with _VERROU_BAREMES:
        gardes = _BAREMES_GARDES.get(cle)
        sans_empreinte = cle in _SANS_EMPREINTE
    if sans_empreinte:
        return _lire_db_baremes(supabase)
    if gardes is not None:
        empreinte_gardee, texte = gardes
        if _empreinte_en_base(supabase) == empreinte_gardee:
            return json.loads(texte)
    try:
        baremes, empreinte = _lire_db_baremes_et_empreinte(supabase)
    except Exception as exc:
        if not _xmin_refuse(exc):
            raise
        logging.getLogger(__name__).warning(
            "La base ne rend pas xmin : barèmes relus à chaque calcul (%s)", exc
        )
        with _VERROU_BAREMES:
            _SANS_EMPREINTE.add(cle)
        return _lire_db_baremes(supabase)
    with _VERROU_BAREMES:
        if empreinte:
            _BAREMES_GARDES[cle] = (empreinte, json.dumps(baremes, ensure_ascii=False))
        else:
            _BAREMES_GARDES.pop(cle, None)
    return baremes


def _baremes_des_lignes(lignes: List[Dict[str, Any]]) -> dict[str, Any]:
    if not lignes:
        raise RuntimeError(
            "Aucune configuration de paie active trouvée dans Supabase."
        )
    return {
        c["config_key"]: ensure_config_data(c.get("config_data"))
        for c in lignes
    }


def _lire_db_baremes_et_empreinte(supabase) -> tuple[dict[str, Any], Optional[tuple]]:
    """Les barèmes et leur empreinte, d'une seule requête (même instantané)."""
    configs = (
        supabase.table("payroll_config")
        .select(f"{_COLONNES_EMPREINTE}, config_key, config_data")
        .eq("is_active", True)
        .execute()
    )
    lignes = configs.data or []
    return _baremes_des_lignes(lignes), _empreinte(lignes)


def _lire_db_baremes(supabase) -> dict[str, Any]:
    configs = (
        supabase.table("payroll_config")
        .select("config_key, config_data")
        .eq("is_active", True)
        .execute()
    )
    return _baremes_des_lignes(configs.data or [])


def charger_conventions_collectives(supabase) -> Dict[str, Any]:
    """Charge convention_collective_rules indexées par idcc_{idcc}.

    Une lecture ratée arrête le calcul (`LectureIndispensable`) : sans ses règles,
    la prime d'ancienneté disparaissait du bulletin avec un simple avertissement.
    """
    from app.modules.payroll.engine.lectures import lire_ou_arreter

    cc_rules_resp = lire_ou_arreter(
        lambda: supabase.table("convention_collective_rules")
        .select("idcc, rules")
        .execute(),
        "Les règles de la convention collective n'ont pas pu être lues",
    )
    conventions: Dict[str, Any] = {}
    for row in cc_rules_resp.data or []:
        idcc = row.get("idcc")
        rules = ensure_dict(row.get("rules"))
        if idcc:
            conventions[f"idcc_{idcc}"] = _enrich_cc_rules_with_seed(rules, str(idcc))
    return conventions


def _enrich_cc_rules_with_seed(rules: dict[str, Any], idcc: str) -> dict[str, Any]:
    """Complète les règles CCN manquantes (ex. prime d'ancienneté) via seed officiel."""
    try:
        from app.modules.collective_agreements.rules.schema import (
            CCRulesDocument,
            document_to_engine_rules,
        )
        from app.modules.collective_agreements.rules.seeds import (
            apply_seed_to_document,
            get_seed,
        )

        seed = get_seed(idcc)
        if not seed or not seed.prime:
            return rules
        doc = CCRulesDocument(idcc=idcc)
        doc = apply_seed_to_document(doc, seed)
        engine_rules = document_to_engine_rules(doc)
        prime = engine_rules.get("prime_anciennete")
        if not prime:
            return rules
        merged = dict(rules)
        existing = rules.get("prime_anciennete")
        if not isinstance(existing, dict) or not existing:
            merged["prime_anciennete"] = prime
            return merged

        # Une extraction Légifrance partielle ne doit pas neutraliser les
        # compléments déterministes du seed (plafond d'ancienneté, zones de
        # valeur du point, prorata…). Les valeurs extraites restent prioritaires.
        enriched_prime = dict(prime)
        enriched_prime.update(existing)
        for key in (
            "base_de_calcul",
            "eligibilite",
            "prorata",
            "taux_par_classe",
        ):
            defaults = prime.get(key)
            current = existing.get(key)
            if isinstance(defaults, dict) and isinstance(current, dict):
                enriched_prime[key] = {**defaults, **current}

        seed_zones = prime.get("valeurs_point") or []
        current_zones = existing.get("valeurs_point") or []
        if isinstance(seed_zones, list) and isinstance(current_zones, list):
            enriched_prime["valeurs_point"] = list(current_zones) + [
                zone for zone in seed_zones if zone not in current_zones
            ]

        merged["prime_anciennete"] = enriched_prime
        return merged
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Complément de convention (idcc %s) non appliqué", idcc, exc_info=True
        )
        from app.modules.payroll.engine.replis import CODE_REPLI_CONVENTION, noter_repli

        noter_repli(CODE_REPLI_CONVENTION)
        return rules


def _extract_primes_list(primes_data: Any) -> List[Dict[str, Any]]:
    if isinstance(primes_data, dict):
        primes_list = primes_data.get("primes", [])
    elif isinstance(primes_data, list):
        primes_list = primes_data
    else:
        primes_list = []
    return primes_list if isinstance(primes_list, list) else []


#: Ligne de `payroll_config` qui porte les barèmes d'une année terminée.
PREFIXE_BAREMES_FIGES = "baremes_figes_"
CLE_BAREMES_FIGES = "baremes_figes"


def assembler_baremes(
    db_baremes: Dict[str, Any],
    conventions_collectives: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Construit le dict self.baremes final (source unique moteur + simulation).
    """
    pas_data = db_baremes.get("pas", {})
    if isinstance(pas_data, dict):
        pas_baremes = pas_data.get("baremes", [])
        # Grilles datées (`historique` : date d'effet + grille), lues par
        # `calcul_net.grille_pas_du_mois` : un mois passé garde la sienne.
        pas_historique = [
            p
            for p in pas_data.get("historique") or []
            if isinstance(p, dict) and isinstance(p.get("baremes"), list) and p.get("baremes")
        ]
    else:
        pas_baremes = []
        pas_historique = []

    primes_list = _extract_primes_list(db_baremes.get("primes", {}))

    taux_vmrr = db_baremes.get("taux_vmrr", {})
    if isinstance(taux_vmrr, list):
        vmrr_payload: Any = taux_vmrr
    else:
        vmrr_payload = taux_vmrr

    baremes = {
        "cotisations": db_baremes.get("cotisations", {}),
        "pas": pas_baremes if isinstance(pas_baremes, list) else [],
        "pas_historique": pas_historique,
        "smic": db_baremes.get("smic", {}),
        "pss": db_baremes.get("pss", {}),
        "frais_pro": db_baremes.get("frais_pro", {}),
        "heures_supp": db_baremes.get("heures_supp", {}),
        "primes": primes_list,
        "conventions_collectives": conventions_collectives or {},
        "ij_plafonds": db_baremes.get("ij_plafonds", {}),
        "baremes_km": db_baremes.get("baremes_km", {}),
        "taux_vmrr": vmrr_payload,
        "alternance": db_baremes.get("alternance", {}),
        "reduction_generale": db_baremes.get("reduction_generale", {}),
        "stage": db_baremes.get("stage", {}),
        "cdd": db_baremes.get("cdd", {}),
        "interim": db_baremes.get("interim", {}),
        "conges": db_baremes.get("conges", {}),
        # Exonération JEI (`exoneration_jei.calculer_exoneration_jei` lit `actif`, les plafonds
        # et les cotisations exonérées) : sans cette clé, elle ne s'appliquait jamais.
        "jei": db_baremes.get("jei", {}),
    }
    figes = {
        cle[len(PREFIXE_BAREMES_FIGES):]: valeur
        for cle, valeur in db_baremes.items()
        if cle.startswith(PREFIXE_BAREMES_FIGES) and isinstance(valeur, dict)
    }
    if figes:
        baremes[CLE_BAREMES_FIGES] = figes
    return baremes


#: Dans le bloc `pss` d'un bulletin : le plafond mensuel de la base, écarté parce
#: qu'il n'est celui d'aucune année connue (`controler_baremes_sans_annee` le dit).
CLE_PLAFOND_SS_ECARTE = "mensuel_de_la_base_ecarte"


def plafonds_ss_de_l_annee(pss: Any, annee: int) -> Any:
    """Le bloc `pss` de l'année du bulletin : `legal_constants` quand il la connaît.

    Le barème de la base n'a pas de date d'effet : avant sa mise à jour, janvier
    2027 prenait le plafond de 2026 ; après, un bulletin de 2026 refait prenait
    celui de 2027. La base n'est lue que pour une année que le code ne connaît
    pas. À jour, son bloc est rendu tel quel.
    """
    connus = lc.PLAFONDS_SS_PAR_ANNEE.get(annee)
    if connus is None:
        return pss
    de_l_annee = {"annuel": lc.plafond_ss_annuel(annee), "trimestriel": connus["mensuel"] * 3, **connus}
    bloc = pss if isinstance(pss, dict) else {}
    if "mensuel" in bloc and all(bloc.get(cle, v) == v for cle, v in de_l_annee.items()):
        return bloc
    if bloc.get("mensuel") is not None and _annee_du_plafond_ss(bloc) is None:
        de_l_annee[CLE_PLAFOND_SS_ECARTE] = bloc["mensuel"]
    return de_l_annee


def baremes_de_l_annee(baremes: Dict[str, Any], annee: int) -> Dict[str, Any]:
    """Les barèmes à appliquer à un bulletin de `annee`.

    `payroll_config` ne garde qu'une version active, sans date d'effet. Quand les
    barèmes de janvier sont posés, `scripts/figer_baremes.py` fige ceux de l'année
    qui se termine dans une ligne `baremes_figes_<année>` : un mois de cette année
    régénéré ou régularisé ensuite se recalcule à ses taux. Sans ligne figée, les
    barèmes actifs s'appliquent et `controler_annee_des_baremes` le signale. Le
    plafond de la Sécurité sociale est toujours celui de l'année
    (`plafonds_ss_de_l_annee`), copie horaire du barème des stages comprise.
    """
    fige = (baremes.get(CLE_BAREMES_FIGES) or {}).get(str(annee))
    if fige:
        relus = assembler_baremes(fige, baremes.get("conventions_collectives"))
        baremes = {**baremes, **{cle: relus[cle] for cle in fige if cle in relus}}
        if "pas" in fige:
            # La grille figée va avec ses dates : avec celles de l'année suivante, chaque
            # bulletin au taux non personnalisé portait l'alerte « grille sans date ».
            baremes["pas_historique"] = relus["pas_historique"]
    pss = plafonds_ss_de_l_annee(baremes.get("pss"), annee)
    if pss is not baremes.get("pss"):
        baremes = {**baremes, "pss": pss}
    stage = baremes.get("stage")
    if annee in lc.PLAFONDS_SS_PAR_ANNEE and isinstance(stage, dict) and stage.get("plafond_horaire_ss"):
        horaire = lc.PLAFONDS_SS_PAR_ANNEE[annee]["horaire"]
        if stage["plafond_horaire_ss"] != horaire:
            baremes = {**baremes, "stage": {**stage, "plafond_horaire_ss": horaire}}
    return baremes


def baremes_lookup(
    baremes: Dict[str, Any],
    cle: str,
    *chemin: str,
    alertes: Optional[List[Dict[str, Any]]] = None,
    critique: bool = False,
) -> Any:
    """
    Lit une valeur scrapée dans baremes. Si absente : None + alerte (pas de défaut numérique).
    """
    bloc = baremes.get(cle)
    if bloc is None:
        _ajouter_alerte(
            alertes,
            code="bareme_cle_absente",
            cle=cle,
            chemin=list(chemin),
            critique=critique,
            message=f"Clé barème absente : {cle}",
        )
        return None

    cur: Any = bloc
    path_so_far: List[str] = []
    for segment in chemin:
        path_so_far.append(str(segment))
        if isinstance(cur, dict):
            if segment in cur:
                cur = cur[segment]
            elif str(segment) in cur:
                cur = cur[str(segment)]
            else:
                _ajouter_alerte(
                    alertes,
                    code="bareme_chemin_absent",
                    cle=cle,
                    chemin=path_so_far,
                    critique=critique,
                    message=f"Valeur absente : {cle}.{'.'.join(path_so_far)}",
                )
                return None
        elif isinstance(cur, list):
            try:
                idx = int(segment)
            except (TypeError, ValueError):
                _ajouter_alerte(
                    alertes,
                    code="bareme_chemin_invalide",
                    cle=cle,
                    chemin=path_so_far,
                    critique=critique,
                    message=f"Chemin invalide {cle}.{'.'.join(path_so_far)}",
                )
                return None
            if 0 <= idx < len(cur):
                cur = cur[idx]
            else:
                _ajouter_alerte(
                    alertes,
                    code="bareme_chemin_absent",
                    cle=cle,
                    chemin=path_so_far,
                    critique=critique,
                    message=f"Valeur absente : {cle}.{'.'.join(path_so_far)}",
                )
                return None
        else:
            _ajouter_alerte(
                alertes,
                code="bareme_chemin_invalide",
                cle=cle,
                chemin=path_so_far,
                critique=critique,
                message=f"Chemin invalide {cle}.{'.'.join(path_so_far)}",
            )
            return None

    return cur


CODE_ALERTE_VM_HORS_PERIODE = "vm_taux_hors_periode"


def _ajouter_alerte(
    alertes: Optional[List[Dict[str, Any]]],
    *,
    code: str,
    cle: str,
    chemin: List[str],
    critique: bool,
    message: str,
) -> None:
    if alertes is None:
        return
    alertes.append(
        {
            "code": code,
            "config_key": cle,
            "chemin": chemin,
            "critique": critique,
            "severity": "warning" if critique else "info",
            "message": message,
            "donnee_non_officielle": True,
        }
    )


class BaremesDUneAnneePassee(ValueError):
    """Les barèmes chargés sont d'une année antérieure à la période calculée.

    Ne refuse plus que le calcul inverse (`refuser_baremes_d_une_annee_passee`) :
    un bulletin se calcule, avec une alerte. `ValueError` : rendue à l'écran.
    """


#: Les seuls barèmes qui portent leur année, dans leur contenu : `payroll_config`
#: n'a pas de date d'effet. La synchro du SMIC pose `annee` à chaque écriture ;
#: celle de la réduction générale ne touche ni `annee` ni
#: `smic_reference_horaire`, qui se mettent à jour ensemble, à la main.
#: (clé, libellé court, complément du nom « barème … »)
_BAREMES_DATES = (
    ("smic", "SMIC", "du SMIC"),
    ("reduction_generale", "réduction générale", "de la réduction générale"),
)

CODE_BAREMES_ANNEE_SUIVANTE = "baremes_d_une_annee_suivante"
CODE_BAREME_ANNEE_PASSEE = "bareme_d_une_annee_passee"
CODE_PLAFOND_SS_NON_DECLARE = "plafond_ss_annee_non_declaree"
CODE_PLAFOND_SS_BASE_DIFFERE = "plafond_ss_base_differe"
CODE_JOUR_SOLIDARITE_AUTRE_ANNEE = "jour_solidarite_autre_annee"


def _annees_des_baremes(
    baremes: Dict[str, Any], annee_du_bulletin: int
) -> tuple[list[tuple[str, str, str, int]], list[tuple[str, str, str, int]]]:
    """Les barèmes datés d'avant et d'après l'année du bulletin."""
    anterieurs: list[tuple[str, str, str, int]] = []
    posterieurs: list[tuple[str, str, str, int]] = []
    for cle, libelle, complement in _BAREMES_DATES:
        bloc = baremes.get(cle)
        if not isinstance(bloc, dict):
            continue
        try:
            annee = int(bloc.get("annee"))
        except (TypeError, ValueError):
            continue
        if annee < annee_du_bulletin:
            anterieurs.append((cle, libelle, complement, annee))
        elif annee > annee_du_bulletin:
            posterieurs.append((cle, libelle, complement, annee))
    return anterieurs, posterieurs


def controler_annee_des_baremes(
    baremes: Dict[str, Any], annee_du_bulletin: int
) -> List[Dict[str, Any]]:
    """Signale les barèmes datés d'une autre année que le bulletin, sans bloquer.

    Janvier 2027 avec les barèmes de 2026 (barème de la réduction générale
    saisi à la main, pas encore remis à jour) : le bulletin se calcule avec le
    dernier barème connu, et une alerte par barème le dit, au bulletin et dans
    la liste du mois, pour régulariser dès la parution du nouveau (12/10/2026 :
    aucune paie ne se bloque au 1er janvier). Avant, c'était un refus de tout
    bulletin. Un bulletin de 2026 recalculé avec les barèmes de 2027 se calcule
    aussi (décembre se corrige souvent en janvier), avec une alerte. Un barème
    sans `annee` n'est pas contrôlé.
    """
    anterieurs, posterieurs = _annees_des_baremes(baremes, annee_du_bulletin)
    alertes: List[Dict[str, Any]] = [
        {
            "code": CODE_BAREME_ANNEE_PASSEE,
            "config_key": cle,
            "critique": False,
            "severity": "warning",
            "message": (
                f"Barème {annee} {complement} appliqué en {annee_du_bulletin} : "
                "à régulariser dès la parution du nouveau."
            ),
        }
        for cle, _libelle, complement, annee in anterieurs
    ]
    if posterieurs:
        alertes.append(
            {
                "code": CODE_BAREMES_ANNEE_SUIVANTE,
                "critique": False,
                "severity": "warning",
                "message": (
                    f"Bulletin de {annee_du_bulletin} calculé avec les barèmes d'une "
                    "année suivante ("
                    + ", ".join(f"{libelle} {annee}" for _c, libelle, _x, annee in posterieurs)
                    + ") : vérifiez les montants avant de le valider."
                ),
            }
        )
    return alertes


def _annee_du_plafond_ss(pss: Any) -> Optional[int]:
    """L'année du plafond mensuel connu que vaut le barème, ou None.

    Le barème `pss` ne porte ni année ni date d'effet : seul
    `legal_constants.PSS_MENSUEL_PAR_ANNEE` dit de quelle année est un montant.
    """
    if not isinstance(pss, dict):
        return None
    try:
        mensuel = float(pss.get("mensuel"))
    except (TypeError, ValueError):
        return None
    annees = [annee for annee, valeur in lc.PSS_MENSUEL_PAR_ANNEE.items() if valeur == mensuel]
    return max(annees) if annees else None


def _euros(montant: Any) -> str:
    """« 4 075 » ou « 4 075,50 » ; le texte tel quel s'il ne se lit pas."""
    try:
        valeur = float(montant)
    except (TypeError, ValueError):
        return str(montant)
    texte = f"{valeur:,.2f}".replace(",", " ").replace(".", ",")
    return texte.removesuffix(",00")


def _alerte_bareme_passe(
    cle: str, annee_du_bareme: int, complement: str, annee_du_bulletin: int
) -> Dict[str, Any]:
    return {
        "code": CODE_BAREME_ANNEE_PASSEE,
        "config_key": cle,
        "critique": False,
        "severity": "warning",
        "message": (
            f"Barème {annee_du_bareme} {complement} appliqué en {annee_du_bulletin} : "
            "à régulariser dès la parution du nouveau."
        ),
    }


def controler_baremes_sans_annee(
    baremes: Dict[str, Any], annee_du_bulletin: int
) -> List[Dict[str, Any]]:
    """Signale, sans bloquer, un plafond de la Sécurité sociale périmé ou douteux.

    Ce barème change chaque 1er janvier et ne porte pas de champ `annee` :
    `controler_annee_des_baremes` ne le voit pas. Il se date par son montant. Une
    année que le code connaît ne dit rien (`plafonds_ss_de_l_annee` l'applique),
    sauf quand la base porte un montant d'aucune année : une des deux valeurs est
    fausse. Les plafonds d'indemnités journalières ne se contrôlent plus : à partir
    des arrêts de 2027 ils se déduisent du plafond et du Smic. Le PAS reste hors
    contrôle (grille légitimement reconduite quand la loi de finances est tardive).
    """
    alertes: List[Dict[str, Any]] = []
    pss = baremes.get("pss")
    if isinstance(pss, dict) and pss.get(CLE_PLAFOND_SS_ECARTE) is not None:
        return [
            {
                "code": CODE_PLAFOND_SS_BASE_DIFFERE,
                "config_key": "pss",
                "critique": False,
                "severity": "warning",
                "message": (
                    f"Plafond de la Sécurité sociale de {annee_du_bulletin} : Martine applique "
                    f"{_euros(pss['mensuel'])} € par mois (arrêté), la page des taux porte "
                    f"{_euros(pss[CLE_PLAFOND_SS_ECARTE])} €. À signaler au support."
                ),
            }
        ]
    annee_pss = _annee_du_plafond_ss(pss)
    if annee_pss is not None:
        if annee_pss < annee_du_bulletin:
            alertes.append(
                _alerte_bareme_passe(
                    "pss", annee_pss, "du plafond de la Sécurité sociale", annee_du_bulletin
                )
            )
    elif (
        isinstance(pss, dict)
        and pss.get("mensuel") is not None
        and annee_du_bulletin > max(lc.PSS_MENSUEL_PAR_ANNEE)
    ):
        alertes.append(
            {
                "code": CODE_PLAFOND_SS_NON_DECLARE,
                "config_key": "pss",
                "critique": False,
                "severity": "warning",
                "message": (
                    f"Plafond de la Sécurité sociale de {annee_du_bulletin} inconnu de "
                    "Martine : les indemnités de maternité lisent le barème courant. "
                    "À signaler au support."
                ),
            }
        )
    return alertes


def controler_jour_solidarite(
    parametres_paie: Optional[Dict[str, Any]], annee_du_bulletin: int
) -> List[Dict[str, Any]]:
    """Signale une journée de solidarité réglée sur une autre année que le bulletin.

    Le réglage est une date complète : une autre année, et le moteur ne reconnaît
    plus aucune journée. Sans réglage, il retient le lundi de Pentecôte.
    """
    brut = (parametres_paie or {}).get("jour_solidarite")
    try:
        jour = date.fromisoformat(str(brut)[:10])
    except ValueError:
        return []
    if jour.year == annee_du_bulletin:
        return []
    return [
        {
            "code": CODE_JOUR_SOLIDARITE_AUTRE_ANNEE,
            "critique": False,
            "severity": "warning",
            "message": (
                f"Journée de solidarité réglée au {jour:%d/%m/%Y} : elle ne vaut pas pour "
                f"{annee_du_bulletin}, aucune journée n'est reconnue sur ce bulletin. "
                "Saisissez la date de l'année dans les paramètres de la société."
            ),
        }
    ]


def refuser_baremes_d_une_annee_passee(
    baremes: Dict[str, Any], annee: int
) -> None:
    """Refus du calcul inverse avec des barèmes d'une année passée.

    Le calcul inverse est une simulation qui n'affiche pas d'alerte : son
    résultat, tiré des barèmes de l'année d'avant, serait faux en silence.
    """
    anterieurs, _ = _annees_des_baremes(baremes, annee)
    if anterieurs:
        raise BaremesDUneAnneePassee(
            f"Les barèmes {annee} ne sont pas encore chargés (chargés : "
            + ", ".join(f"{libelle} {a}" for _c, libelle, _x, a in anterieurs)
            + "). Le calcul n'est pas fait : contactez le support."
        )


def controler_integrite_baremes(baremes: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Contrôles de présence et plausibilité non bloquants."""
    alertes: List[Dict[str, Any]] = []

    smic = baremes.get("smic") or {}
    if isinstance(smic, dict):
        cg = smic.get("cas_general")
        msg = _float_in_range(cg, name="smic.cas_general", min_v=9.0, max_v=20.0)
        if msg:
            alertes.append(
                {
                    "code": "integrite_smic",
                    "severity": "warning",
                    "message": msg,
                    "donnee_non_officielle": True,
                }
            )
    else:
        alertes.append(
            {
                "code": "integrite_smic_absent",
                "severity": "warning",
                "message": "Barème SMIC absent",
                "donnee_non_officielle": True,
            }
        )

    pss = baremes.get("pss") or {}
    if isinstance(pss, dict):
        mensuel = pss.get("mensuel")
        msg = _float_in_range(mensuel, name="pss.mensuel", min_v=3000.0, max_v=6000.0)
        if msg:
            alertes.append(
                {
                    "code": "integrite_pss",
                    "severity": "warning",
                    "message": msg,
                    "donnee_non_officielle": True,
                }
            )
    else:
        alertes.append(
            {
                "code": "integrite_pss_absent",
                "severity": "warning",
                "message": "Barème PSS absent",
                "donnee_non_officielle": True,
            }
        )

    reduction_generale = baremes.get("reduction_generale") or {}
    if isinstance(reduction_generale, dict) and reduction_generale:
        # Contrôles de plausibilité des paramètres RGDU (cohérent avec baremes_lookup).
        controles_rgdu = [
            ("reduction_generale.tmin", reduction_generale.get("tmin"), 0.0, 0.05),
            ("reduction_generale.p", reduction_generale.get("p"), 1.0, 3.0),
            (
                "reduction_generale.point_sortie_smic",
                reduction_generale.get("point_sortie_smic"),
                3.0,
                3.0,
            ),
        ]
        tdelta = reduction_generale.get("tdelta")
        if isinstance(tdelta, dict):
            controles_rgdu.append(
                ("reduction_generale.tdelta.fnal_moins_50", tdelta.get("fnal_moins_50"), 0.30, 0.45)
            )
            controles_rgdu.append(
                ("reduction_generale.tdelta.fnal_50_et_plus", tdelta.get("fnal_50_et_plus"), 0.30, 0.45)
            )
        for nom, valeur, min_v, max_v in controles_rgdu:
            msg = _float_in_range(valeur, name=nom, min_v=min_v, max_v=max_v)
            if msg:
                alertes.append(
                    {
                        "code": "integrite_reduction_generale",
                        "severity": "warning",
                        "message": msg,
                        "donnee_non_officielle": True,
                    }
                )

    cotisations = baremes.get("cotisations") or {}
    liste: List[Any] = []
    if isinstance(cotisations, dict):
        root_key = next(
            (k for k, v in cotisations.items() if isinstance(v, list)), None
        )
        if root_key:
            liste = cotisations.get(root_key, [])
        elif isinstance(cotisations.get("cotisations"), list):
            liste = cotisations["cotisations"]
    if not liste:
        alertes.append(
            {
                "code": "integrite_cotisations_vides",
                "severity": "warning",
                "message": "Liste des cotisations vide",
                "donnee_non_officielle": True,
            }
        )

    return alertes


def _normaliser_taux_vm_decimal(raw: Any) -> Optional[float]:
    """Convertit une valeur barème VM en décimal (0.025), sans défaut arbitraire.

    Deux représentations coexistent dans les barèmes scrapés :
    - numérique déjà décimal (0.0015) ou pourcentage numérique (0.15 → /100) ;
    - chaîne avec « % » (« 0,15% » = 0,15 % = 0.0015) : le signe pilote la
      division par 100, sinon « 0,15% » serait lu comme 0.15 (soit 15 %).
    """
    if raw is None:
        return None
    had_percent = False
    if isinstance(raw, str):
        s = raw.strip()
        had_percent = "%" in s
        s = s.replace(",", ".").replace("%", "").strip()
        if not s:
            return None
        try:
            val = float(s)
        except ValueError:
            return None
    else:
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return None
    if had_percent:
        return val / 100.0
    if abs(val) > 1:
        val = val / 100.0
    return val


def _lignes_vmrr(taux_vmrr: Any) -> List[Dict[str, Any]]:
    if isinstance(taux_vmrr, list):
        return [r for r in taux_vmrr if isinstance(r, dict)]
    if isinstance(taux_vmrr, dict):
        inner = taux_vmrr.get("rows") or taux_vmrr.get("taux") or []
        if isinstance(inner, list):
            return [r for r in inner if isinstance(r, dict)]
    return []


def _libelle_commune_vmrr(row: Dict[str, Any]) -> str:
    """Libellé de la commune d'une ligne VM, tous schémas scrapés confondus.

    Ne jamais renvoyer un champ de code : le barème fichierdirect URSSAF expose
    « Code commune INSEE » ET « Communes concernées ». Comme « code commune »
    contient le mot « commune », l'ancienne heuristique renvoyait le code INSEE
    (ex. « 79062 ») au lieu du nom (« CERIZAY ») → aucune commune ne matchait.
    """
    # 1) Clés de nom explicites (Open Data canonique + fichierdirect XLSX).
    for key in (
        "nom_commune",
        "commune",
        "Communes concernées",
        "libelle",
        "Commune",
        "LIBCOM",
        "libcom",
        "libcommune",
    ):
        val = row.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    # 2) Générique : une clé mentionnant « commune » mais qui n'est pas un code.
    for key, val in row.items():
        if val is None or not str(val).strip():
            continue
        key_l = str(key).lower()
        if "commune" in key_l and "code" not in key_l and "insee" not in key_l:
            return str(val).strip()
    return ""


def _somme_taux_officiels(row: Dict[str, Any]) -> Optional[float]:
    """Somme VM + VMA + VMRR d'une ligne Open Data URSSAF brute (taux en %).

    Les trois prélèvements se cumulent : le versement mobilité de l'autorité
    organisatrice, son additionnel et le versement régional et rural. Ne retenir
    que l'un d'eux sous-évalue la cotisation patronale.
    """
    if "taux_vmr" not in row and "taux_vma" not in row:
        return None
    total = 0.0
    trouve = False
    for key in ("taux_vm", "taux_vma", "taux_vmr"):
        val = row.get(key)
        if val is None or str(val).strip() == "":
            continue
        try:
            total += float(str(val).replace(",", ".").replace("%", "").strip())
        except ValueError:
            continue
        trouve = True
    return total / 100.0 if trouve else None


def _jour_vmrr(value: Any) -> str:
    return str(value or "").strip().replace("-", "")[:8]


def _ligne_couvre_le_jour(row: Dict[str, Any], jour: str) -> bool:
    debut, fin = _jour_vmrr(row.get("date_debut")), _jour_vmrr(row.get("date_fin"))
    return (not debut or debut <= jour) and (not fin or fin >= jour)


def _lignes_en_vigueur(
    rows: List[Dict[str, Any]], jour_reference: Optional[date] = None
) -> List[Dict[str, Any]]:
    """Les lignes en vigueur au jour de référence, la plus récente d'abord.

    Le barème URSSAF historise les taux (Cerizay : 0,10 % jusqu'au 31/12/2025 puis
    0,25 %). Sans ce tri, la première ligne rencontrée pouvait être périmée. Le
    jour de référence est le dernier du mois du bulletin (R-268) ; sans lui, le
    jour même. Aucune ligne au jour de référence : toutes, la plus récente d'abord.
    """
    if not rows:
        return []
    jour = (jour_reference or date.today()).strftime("%Y%m%d")
    en_vigueur = [row for row in rows if _ligne_couvre_le_jour(row, jour)]
    retenues = en_vigueur or rows
    return sorted(retenues, key=lambda row: _jour_vmrr(row.get("date_debut")), reverse=True)


def _signaler_ligne_hors_periode(
    lignes: List[Dict[str, Any]],
    jour_reference: Optional[date],
    commune: str,
    alertes: Optional[List[Dict[str, Any]]],
) -> None:
    """Le barème ne garde qu'une ligne par commune : un mois ancien peut en être privé.

    Le taux reste celui de la ligne connue ; le bulletin le dit (R-268).
    """
    if jour_reference is None or not lignes:
        return
    jour = jour_reference.strftime("%Y%m%d")
    if any(_ligne_couvre_le_jour(row, jour) for row in lignes):
        return
    debut = max(_jour_vmrr(row.get("date_debut")) for row in lignes)
    _ajouter_alerte(
        alertes,
        code=CODE_ALERTE_VM_HORS_PERIODE,
        cle="taux_vmrr",
        chemin=[commune],
        critique=False,
        message=(
            f"Versement mobilité de « {commune} » : le barème URSSAF ne connaît pas le "
            f"taux de {jour_reference.strftime('%m/%Y')} (ligne connue : début {debut}). "
            "Martine a pris le taux connu ; vérifiez celui de la période avant de valider."
        ),
    )


def _taux_ligne_vmrr(row: Dict[str, Any]) -> Optional[float]:
    somme = _somme_taux_officiels(row)
    if somme is not None:
        return somme
    for key in ("taux", "Taux", "taux_vm", "TAUX", "Taux VM", "TauxVM", "Taux\nVMRR"):
        if key in row:
            taux = _normaliser_taux_vm_decimal(row[key])
            if taux is not None:
                return taux
    for key, val in row.items():
        if "taux" in str(key).lower():
            taux = _normaliser_taux_vm_decimal(val)
            if taux is not None:
                return taux
    return None


def commune_entreprise_depuis_donnees(entreprise: Dict[str, Any]) -> Optional[str]:
    ident = entreprise.get("identification") or {}
    adresse = ident.get("adresse") or {}
    ville = adresse.get("ville")
    if ville and str(ville).strip():
        return str(ville).strip()
    return None


def resoudre_taux_vm_officiel(
    taux_vmrr: Any,
    commune: Optional[str],
    *,
    alertes: Optional[List[Dict[str, Any]]] = None,
    jour_reference: Optional[date] = None,
) -> Optional[float]:
    """
    Taux VM applicable depuis le barème scrapé URSSAF (taux_vmrr) et la commune.
    Aucune valeur en dur : None + alerte si barème, commune ou ligne absents.
    `jour_reference` : dernier jour du mois du bulletin ; sans lui, le jour même.
    """
    commune_clean = str(commune).strip() if commune else ""
    if not commune_clean:
        _ajouter_alerte(
            alertes,
            code="vm_commune_absente",
            cle="taux_vmrr",
            chemin=[],
            critique=False,
            message="Commune entreprise absente — taux VM non résolu depuis le barème scrapé",
        )
        return None

    if not taux_vmrr:
        _ajouter_alerte(
            alertes,
            code="vm_bareme_absent",
            cle="taux_vmrr",
            chemin=[],
            critique=False,
            message=(
                "Barème taux_vmrr absent — synchronisez la source "
                "« Versement mobilité » (VM) dans les référentiels taux"
            ),
        )
        return None

    rows = _lignes_vmrr(taux_vmrr)
    if not rows:
        _ajouter_alerte(
            alertes,
            code="vm_bareme_vide",
            cle="taux_vmrr",
            chemin=[],
            critique=False,
            message="Barème taux_vmrr vide — relancez le scraping VM",
        )
        return None

    commune_norm = _normaliser_libelle_commune(commune_clean)

    # 1) Villes à arrondissements : « Paris » → « PARIS 01 »…, « Marseille » →
    #    « MARSEILLE 01 »… Elles priment sur la ligne de la commune entière, qui
    #    ne porte que le versement régional (Marseille 13055 : 0,08 % seulement,
    #    contre 2,08 % sur chaque arrondissement). Suffixe strictement numérique :
    #    « PARISOT » et « MARSEILLE EN BEAUVAISIS » sont d'autres communes.
    taux_arrondissements: set[float] = set()
    if len(commune_norm) >= 4:
        arrondissements = [
            row
            for row in rows
            if (lib := _normaliser_libelle_commune(_libelle_commune_vmrr(row)))
            and lib.startswith(f"{commune_norm} ")
            and lib[len(commune_norm) + 1 :].strip().isdigit()
        ]
        lignes_arrondissements = _lignes_en_vigueur(arrondissements, jour_reference)
        taux_arrondissements = {
            taux
            for row in lignes_arrondissements
            if (taux := _taux_ligne_vmrr(row)) is not None
        }
        if len(taux_arrondissements) == 1:
            _signaler_ligne_hors_periode(
                lignes_arrondissements, jour_reference, commune_clean, alertes
            )
            return taux_arrondissements.pop()

    # 2) Égalité exacte du libellé — évite EU⊂MAGNIEU, RI⊂CERIZAY
    exacts = [
        row
        for row in rows
        if _libelle_commune_vmrr(row)
        and _normaliser_libelle_commune(_libelle_commune_vmrr(row)) == commune_norm
    ]
    for row in _lignes_en_vigueur(exacts, jour_reference):
        taux = _taux_ligne_vmrr(row)
        if taux is not None:
            _signaler_ligne_hors_periode([row], jour_reference, commune_clean, alertes)
            return taux

    if taux_arrondissements:
        _ajouter_alerte(
            alertes,
            code="vm_taux_ambigu",
            cle="taux_vmrr",
            chemin=[commune_clean],
            critique=False,
            message=(
                f"Plusieurs taux VM pour « {commune_clean} » "
                f"({sorted(taux_arrondissements)}) — précisez la commune exacte"
            ),
        )
        return None

    _ajouter_alerte(
        alertes,
        code="vm_commune_introuvable",
        cle="taux_vmrr",
        chemin=[commune_clean],
        critique=False,
        message=(
            f"Taux VM introuvable pour « {commune_clean} » dans le barème scrapé taux_vmrr"
        ),
    )
    return None


def _normaliser_libelle_commune(value: str) -> str:
    """Normalise un libellé commune pour comparaison VM (casse, accents, tirets).

    Les accents sont retirés pour que la commune de l'entreprise (« Cérizay »)
    matche le barème URSSAF (« CERIZAY »), qui est en majuscules non accentuées.
    """
    s = str(value or "").strip().lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    for old, new in (("-", " "), ("'", " "), ("’", " ")):
        s = s.replace(old, new)
    return " ".join(s.split())


def taux_vm_entreprise_depuis_donnees(entreprise: Dict[str, Any]) -> Optional[float]:
    raw = (
        (entreprise.get("parametres_paie") or {})
        .get("taux_specifiques", {})
        .get("taux_versement_mobilite")
    )
    if raw is None:
        return None
    return _normaliser_taux_vm_decimal(raw)


SEUIL_EFFECTIF_VERSEMENT_MOBILITE = 11


def _effectif_entreprise(entreprise: Dict[str, Any]) -> Optional[int]:
    """Effectif déclaré sur la fiche, None s'il n'est pas renseigné."""
    raw = (entreprise.get("parametres_paie") or {}).get("effectif")
    try:
        effectif = int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None
    return effectif if effectif and effectif > 0 else None


def resoudre_taux_vm_pour_paie(
    baremes: Dict[str, Any],
    entreprise: Dict[str, Any],
    *,
    alertes: Optional[List[Dict[str, Any]]] = None,
    jour_reference: Optional[date] = None,
) -> Optional[float]:
    """
    Taux de versement mobilité pour le bulletin, None si aucune cotisation.

    1. Moins de 11 salariés : pas assujetti (art. L2333-64 CGCT), rien à
       chercher, rien à signaler.
    2. Barème URSSAF (taux_vmrr) + commune de l'entreprise.
    3. Repli sur le taux saisi sur la fiche entreprise.
    4. Commune connue mais absente du barème : aucune autorité organisatrice
       ne lève de versement mobilité sur cette commune. Pas de cotisation et
       pas d'alerte — le barème URSSAF liste précisément les communes
       assujetties. Une alerte à chaque bulletin faisait paniquer pour rien
       (MAJI à Villette-d'Anthon, retour du 14/09).
    5. Alerte, d'une seule forme, seulement quand on ne peut pas savoir :
       commune non renseignée, barème non synchronisé, ou commune ambiguë.
    """
    effectif = _effectif_entreprise(entreprise)
    if effectif is not None and effectif < SEUIL_EFFECTIF_VERSEMENT_MOBILITE:
        return None

    commune = commune_entreprise_depuis_donnees(entreprise)
    taux_vmrr = baremes.get("taux_vmrr")
    alertes_resolution: List[Dict[str, Any]] = []
    taux_officiel = resoudre_taux_vm_officiel(
        taux_vmrr, commune, alertes=alertes_resolution, jour_reference=jour_reference
    )
    if taux_officiel is not None:
        if alertes is not None:
            alertes.extend(
                a for a in alertes_resolution if a.get("code") == CODE_ALERTE_VM_HORS_PERIODE
            )
        return taux_officiel

    taux_entreprise = taux_vm_entreprise_depuis_donnees(entreprise)
    if taux_entreprise is not None:
        return taux_entreprise

    codes = {a.get("code") for a in alertes_resolution}
    if not commune:
        _ajouter_alerte(
            alertes,
            code="vm_commune_absente",
            cle="taux_vmrr",
            chemin=[],
            critique=False,
            message=(
                "Versement mobilité non vérifié : la commune de l'entreprise n'est pas "
                "renseignée (fiche Entreprise)."
            ),
        )
        return None
    if "vm_bareme_absent" in codes or "vm_bareme_vide" in codes:
        _ajouter_alerte(
            alertes,
            code="vm_bareme_absent",
            cle="taux_vmrr",
            chemin=[],
            critique=False,
            message=(
                "Versement mobilité non vérifié : barème URSSAF non synchronisé "
                "(référentiels taux, source « Versement mobilité »)."
            ),
        )
        return None
    if "vm_taux_ambigu" in codes:
        _ajouter_alerte(
            alertes,
            code="vm_taux_ambigu",
            cle="taux_vmrr",
            chemin=[commune],
            critique=False,
            message=(
                f"Versement mobilité non vérifié : plusieurs taux pour « {commune} », "
                "précisez l'arrondissement sur la fiche Entreprise."
            ),
        )
        return None
    # Commune absente du barème : pas de versement mobilité sur cette commune.
    return None


def comparer_taux_vm_entreprise(
    taux_entreprise: Optional[float],
    taux_vmrr: Any,
    *,
    commune: Optional[str] = None,
    tolerance: float = 0.001,
) -> Optional[Dict[str, Any]]:
    """
    Contrôle optionnel : taux VM saisi manuellement sur l'entreprise vs barème scrapé.
    Si aucune surcharge (null ou 0), le barème scrapé fait foi — pas d'alerte ici.
    """
    if taux_entreprise is None:
        return None

    try:
        te = float(taux_entreprise)
    except (TypeError, ValueError):
        return {
            "code": "vm_entreprise_invalide",
            "severity": "warning",
            "message": "Taux VM entreprise non numérique",
        }

    if abs(te) > 1:
        te = te / 100.0

    if abs(te) <= 1e-9:
        return None

    taux_officiel = resoudre_taux_vm_officiel(taux_vmrr, commune, alertes=None)
    if taux_officiel is None:
        if not taux_vmrr:
            return {
                "code": "vm_bareme_absent",
                "severity": "info",
                "message": (
                    "Barème taux_vmrr absent — impossible de contrôler la surcharge VM "
                    "entreprise"
                ),
            }
        return None

    if abs(te - taux_officiel) > tolerance:
        return {
            "code": "vm_ecart_taux",
            "severity": "warning",
            "message": (
                f"Écart VM : entreprise={te:.4f} vs officiel={taux_officiel:.4f}"
            ),
            "taux_entreprise": te,
            "taux_officiel": taux_officiel,
        }
    return None
