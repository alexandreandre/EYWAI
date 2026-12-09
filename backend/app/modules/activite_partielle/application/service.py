"""Activité partielle : réglage de la société et heures chômées du mois.

Les jours chômés se posent au calendrier (type « Activité partielle ») : le
bulletin en tire les deux lignes du mois (retenue et indemnité), calculées ici
(`lignes_du_calendrier`). La saisie d'heures du mois à la main reste un repli
pour un salarié sans jour d'activité partielle au calendrier. Un bulletin déjà
fait passe « À recalculer » ; un bulletin remis n'est pas touché.
"""

from __future__ import annotations

import calendar
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.core.database import get_supabase_admin_client
from app.modules.activite_partielle.domain.calendrier import (
    CLE_JOURS_DU_BULLETIN,
    ramener_au_total,
    TYPE_JOUR,
    _nombre,
    dans_la_periode,
    heures_chomees,
    jours_chomes,
)
from app.modules.activite_partielle.domain.calcul import (
    CLE_CALCUL_INDEMNITE,
    LIBELLE_INDEMNITE,
    LIBELLE_RETENUE,
    LIBELLES,
    TAUX_LEGAL,
    bornes_du_mois,
    bornes_legales,
    calculer,
    plafond_pose_a_la_main,
    smic_horaire_du_mois,
    heures_retenues,
    refus_periode,
    taux_horaire_du_contrat,
    taux_horaire_forfait_jours,
)

CHAMPS_REGLAGE = (
    "active",
    "date_debut",
    "date_fin",
    "taux_indemnite",
    "plancher_horaire",
    "plafond_horaire",
    "heures_par_jour",
    "reference_decision",
    "note",
)


def _db():
    return get_supabase_admin_client()


def _reglage_par_defaut(company_id: str) -> dict[str, Any]:
    # Les valeurs légales du mois en cours : un bulletin prend celles de son
    # mois (`bornes_du_mois`).
    aujourd_hui = date.today()
    plancher, plafond = bornes_legales(aujourd_hui.year, aujourd_hui.month)
    return {
        "company_id": company_id,
        "active": False,
        "date_debut": None,
        "date_fin": None,
        "taux_indemnite": TAUX_LEGAL,
        "plancher_horaire": plancher,
        "plafond_horaire": plafond,
        "heures_par_jour": None,
        "reference_decision": None,
        "note": None,
        "updated_at": None,
    }


def _nombres(r: dict[str, Any]) -> dict[str, Any]:
    out = dict(r)
    for cle in (
        "taux_indemnite",
        "plancher_horaire",
        "plafond_horaire",
        "heures_par_jour",
    ):
        if out.get(cle) is not None:
            out[cle] = float(out[cle])
    return out


def lire_reglage(company_id: str) -> dict[str, Any]:
    rows = (
        _db()
        .table("company_activite_partielle")
        .select("*")
        .eq("company_id", company_id)
        .execute()
        .data
        or []
    )
    if not rows:
        return _reglage_par_defaut(company_id)
    reglage = _nombres(rows[0])
    # Une valeur légale enregistrée (pré-remplie par l'écran) n'est pas un
    # choix : l'écran montre celle du mois en cours, chaque bulletin celle de
    # son mois (`bornes_du_mois`). Une valeur posée à la main reste telle quelle.
    aujourd_hui = date.today()
    reglage["plancher_horaire"], reglage["plafond_horaire"] = bornes_du_mois(
        reglage, aujourd_hui.year, aujourd_hui.month
    )
    return reglage


def enregistrer_reglage(
    company_id: str, body: dict[str, Any], user_id: str
) -> dict[str, Any]:
    ligne = {k: body.get(k) for k in CHAMPS_REGLAGE if k in body}
    for cle in ("date_debut", "date_fin"):
        if ligne.get(cle) is not None:
            ligne[cle] = str(ligne[cle])[:10]
    if (
        ligne.get("date_debut")
        and ligne.get("date_fin")
        and ligne["date_fin"] < ligne["date_debut"]
    ):
        raise ValueError("La fin de l'activité partielle est avant son début.")
    ligne.update(
        {
            "company_id": company_id,
            "updated_by": user_id,
            "updated_at": datetime.now(UTC).isoformat(),
        }
    )
    _db().table("company_activite_partielle").upsert(
        ligne, on_conflict="company_id"
    ).execute()
    return lire_reglage(company_id)


def _salaries_du_mois(company_id: str, year: int, month: int) -> list[dict[str, Any]]:
    fin = f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"
    rows = (
        _db()
        .table("employees")
        .select(
            "id, first_name, last_name, nom_usage, statut, salaire_de_base, duree_hebdomadaire, "
            "hire_date, employment_status, is_forfait_jour, specificites_paie, "
            "contract_end_date, current_exit_id, company_id"
        )
        .eq("company_id", company_id)
        .execute()
        .data
        or []
    )
    du_mois = [
        r
        for r in rows
        if str(r.get("hire_date") or "0000")[:10] <= fin
        and str(r.get("employment_status") or "actif") == "actif"
    ]
    # Le salaire que le bulletin du mois paie, pas celui de la fiche ce jour :
    # l'onglet posait les heures chômées d'un mois passé au salaire d'après
    # (SMIC du 01/12/2026 pour octobre, F6 du 05/12/2026).
    from app.modules.employees.application.salaire_du_mois import (
        fiches_au_salaire_du_mois,
    )

    return fiches_au_salaire_du_mois(_db(), company_id, du_mois, year, month)


def _lignes_ap_du_mois(company_id: str, year: int, month: int) -> list[dict[str, Any]]:
    return (
        _db()
        .table("monthly_inputs")
        .select("id, employee_id, name, amount, payroll_quantity")
        .eq("company_id", company_id)
        .eq("year", year)
        .eq("month", month)
        .in_("name", list(LIBELLES))
        .execute()
        .data
        or []
    )


def _jours_du_forfait(e: dict[str, Any]) -> float | None:
    from app.modules.payroll.engine.forfait_individuel import (
        jours_du_forfait_de_la_fiche,
    )

    try:
        jours = jours_du_forfait_de_la_fiche(e.get("specificites_paie"))
    except ValueError:
        jours = None
    if jours is None and e.get("company_id"):
        # Sans forfait sur la fiche, celui de la société, comme la
        # réduction générale (`jours_du_forfait_pour_reduction`).
        from app.modules.absences.infrastructure import leave_settings_repository

        jours = float(
            leave_settings_repository.get_leave_policy(str(e["company_id"])).rtt_forfait_annual_days
        )
    return jours


def _salaire_mensuel(e: dict[str, Any]) -> float | None:
    """Le salaire du mois qui fait le salaire horaire (`_taux_horaire`)."""
    valeur = e.get("salaire_de_base")
    valeur = valeur.get("valeur") if isinstance(valeur, dict) else valeur
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def _taux_horaire(e: dict[str, Any]) -> float | None:
    """Salaire horaire de référence : contrat en heures, ou forfait en jours."""
    if e.get("is_forfait_jour"):
        return taux_horaire_forfait_jours(e.get("salaire_de_base"), _jours_du_forfait(e))
    return taux_horaire_du_contrat(
        e.get("salaire_de_base"), e.get("duree_hebdomadaire")
    )


def _plafond_du_mois(e: dict[str, Any]) -> tuple[float | None, float | None]:
    """Heures d'un mois entièrement chômé, et salaire du mois (R5122-19).

    Un mois civil entièrement chômé vaut la durée mensuelle du contrat
    (151,67 h à temps plein), pas la somme des jours ouvrés (22 × 7 = 154 h) :
    il ne retient jamais plus que le salaire. Ce sont les heures qui font le
    salaire horaire : contrat × 52 ÷ 12, ou au forfait jours 22 × jours ÷ 218
    jours de 7 h. Un mois en partie chômé est borné par sa durée prévue
    (`_duree_prevue_et_heures_non_chomees`), pas par cette durée.
    """
    valeur = e.get("salaire_de_base")
    valeur = valeur.get("valeur") if isinstance(valeur, dict) else valeur
    try:
        salaire = float(valeur)
    except (TypeError, ValueError):
        salaire = None
    try:
        if e.get("is_forfait_jour"):
            jours = float(_jours_du_forfait(e) or 218)
            heures = 22 * jours / 218 * 7
        else:
            heures = float(e.get("duree_hebdomadaire") or 35) * 52 / 12
    except (TypeError, ValueError):
        return None, salaire
    return (round(heures, 2) if heures > 0 else None), salaire


#: Jours sans heures dues : seules les heures faites y comptent.
_TYPES_SANS_HEURES_DUES = frozenset({"", "weekend", "repos"})

#: Jours payés sans être chômés : ils restent dus au salaire, hors activité partielle.
_TYPES_PAYES_NON_CHOMES = frozenset({"ferie", "conges_payes", "conge", "rtt", "ecole"})


def _sortie(e: dict[str, Any]) -> Any:
    """La sortie comme les générateurs la lisent (déjà posée sur leur fiche)."""
    if "exit_last_working_day" in e:
        return e.get("exit_last_working_day")
    from app.modules.payroll.documents.payslip_generator import resolve_date_sortie

    return resolve_date_sortie(e)


def _heures_jour_par_jour(
    e: dict[str, Any],
    reglage: dict[str, Any],
    prevu: list,
    reel: list,
    year: int,
    month: int,
) -> list[tuple[float, float, float]]:
    """Pour chaque jour du planning de la période : (heures prévues, heures
    non chômées, heures que la retenue laisse au salaire).

    - Heures prévues : celles du planning, jours chômés compris ; au forfait
      jours, une journée (ou la part prévue d'une journée) vaut 7 h. Repli
      quand le planning ne donne pas les heures d'un jour (0 ou vide) : un
      jour ouvré, du lundi au vendredi, vaut les heures par jour du contrat
      (`_heures_par_jour`), à temps plein ; un jour chômé les vaut toujours,
      comme `jours_chomes` le paie. Un week-end ou un repos n'en a pas.
    - Heures non chômées : dues un jour de travail (heures prévues, sans les
      heures sup), part faite d'un jour chômé ou d'un jour sans heures dues,
      heures d'un congé, d'un férié ou d'une absence. Un jour sans heures
      prévues ne vaut une journée qu'à temps plein : à temps partiel, rien ne
      dit qu'il était travaillé.
    - Heures que la retenue laisse au salaire : la part faite d'un jour
      chômé, un férié, un congé, une absence retenue à part ; pas un jour de
      travail prévu (la mensualisation le paie, comme l'ancien logiciel).
    """
    from app.modules.payroll.application.planning_apres_sortie import date_de_sortie

    def cle(j: dict[str, Any]) -> tuple[Any, Any, int]:
        return (j.get("annee"), j.get("mois"), int(j["jour"]))

    faites = {cle(j): _nombre(j.get("heures_faites")) for j in reel if j.get("jour")}
    forfait = bool(e.get("is_forfait_jour"))
    temps_plein = forfait or _nombre(e.get("duree_hebdomadaire") or 35) >= 35
    par_jour = _heures_par_jour(e, reglage)
    resultat: list[tuple[float, float, float]] = []
    for j in prevu:
        if not j.get("jour"):
            continue
        type_ = str(j.get("type") or "")
        fait = faites.get(cle(j), 0.0)
        prevues = _nombre(j.get("heures_prevues"))
        if forfait:
            # Une journée de forfait vaut 7 h ; un prévu en heures vaut une journée.
            fait = min(1.0, fait) * 7
            prevues = (prevues if prevues <= 1 else 1.0) * 7 if prevues > 0 else 0.0
        quand = date_de_sortie(
            f"{int(j.get('annee') or year):04d}-{int(j.get('mois') or month):02d}-{int(j['jour']):02d}"
        )
        ouvre = quand is not None and quand.weekday() < 5
        # Repli quand le planning ne donne pas les heures du jour : un jour
        # ouvré × les heures par jour du contrat, à temps plein.
        repli = par_jour if ouvre and temps_plein else 0.0
        if type_ == TYPE_JOUR:
            resultat.append((prevues or par_jour, min(fait, par_jour), min(fait, par_jour)))
        elif type_ in _TYPES_SANS_HEURES_DUES:
            resultat.append((0.0, min(fait, par_jour), 0.0))
        elif type_ == "travail":
            resultat.append((prevues or repli, prevues or min(fait, par_jour), 0.0))
        else:
            resultat.append((prevues or repli, prevues or repli, prevues or repli))
    return resultat


def _heures_hors_chomage(
    e: dict[str, Any],
    reglage: dict[str, Any],
    prevu: list,
    reel: list,
    year: int,
    month: int,
) -> float:
    """Heures de la période qui ne sont pas chômées (`_heures_jour_par_jour`)."""
    return round(sum(n for _, n, _ in _heures_jour_par_jour(e, reglage, prevu, reel, year, month)), 2)


def _duree_prevue_et_heures_non_chomees(
    e: dict[str, Any],
    reglage: dict[str, Any],
    prevu: list,
    reel: list,
    year: int,
    month: int,
) -> tuple[float, float, float]:
    """La durée prévue de la période, ses heures non chômées et celles que la
    retenue laisse au salaire (`_heures_jour_par_jour`), qui bornent un
    mois en partie chômé (décision du 02/12/2026, d'après l'ancien logiciel et
    la fiche du ministère : « dans la limite de 35 h par semaine ») : un jour
    chômé se paie aux heures que le planning prévoit, et les heures chômées ne
    dépassent pas la durée prévue moins les heures non chômées. Octobre 2026
    plein (22 jours ouvrés, 154 h) avec un jour chômé : 154 − 147 = 7 h ; décembre 2026 (23 jours ouvrés, 161 h, le 25 férié) :
    161 − 154 = 7 h. Plus 151,67 h, qui ôtait 2,33 h en octobre et tout en
    décembre.

    Au forfait jours, un jour travaillé sans jour prévu (samedi, repos) ne
    retire rien : l'activité partielle s'y compte en jours chômés de 7 h, et
    ce jour en plus ne rattrape pas un jour chômé (LEWIS, octobre 2026 : le
    samedi 31 travaillé ôtait 7 h aux 4 jours chômés). Aux heures, les heures
    faites ces jours-là restent des heures travaillées de la période
    (R5122-19)."""
    jours = _heures_jour_par_jour(e, reglage, prevu, reel, year, month)
    forfait = bool(e.get("is_forfait_jour"))
    duree = sum(d for d, _, _ in jours)
    non_chomees = sum(n for d, n, _ in jours if d > 0 or not forfait)
    laissees = sum(p for _, _, p in jours)
    return round(duree, 2), round(non_chomees, 2), round(laissees, 2)


def _sous_contrat_toute_la_periode(
    e: dict[str, Any], debut: date, fin: date, year: int, month: int
) -> bool:
    """Ni entré ni sorti pendant la période ou le mois de paie : une sortie
    dans le mois proratise le salaire. Période décalée (elle commence le mois
    d'avant) et sortie dans le mois, même le dernier jour : plus d'un mois de
    jours, ils comptent un par un. Le bulletin paie le mois civil
    (`bornes_du_bulletin`) : une période décalée ne vient que de bornes
    données à `lignes_du_calendrier`."""
    from app.modules.payroll.application.planning_apres_sortie import date_de_sortie

    premier = date(year, month, 1)
    dernier = date(year, month, calendar.monthrange(year, month)[1])
    embauche = date_de_sortie(e.get("hire_date"))
    sortie = date_de_sortie(_sortie(e))
    return not (
        (embauche and embauche > min(debut, premier))
        or (sortie and sortie < max(fin, dernier))
        or (sortie and debut < premier and premier <= sortie <= dernier)
    )


def _rien_de_travaille(
    e: dict[str, Any],
    prevu: list,
    reel: list,
    debut: date,
    fin: date,
    year: int,
    month: int,
) -> bool:
    """Aucune heure faite, et chaque jour du lundi au vendredi de la période
    est au calendrier : en activité partielle, sans heures dues, ou payé sans
    être chômé (congé, férié) avec ses heures connues. Un jour absent du
    calendrier ne dit pas qu'il était chômé."""
    if any(_nombre(j.get("heures_faites")) > 0 for j in reel if j.get("jour")):
        return False
    temps_plein = bool(e.get("is_forfait_jour")) or _nombre(e.get("duree_hebdomadaire") or 35) >= 35
    jours: dict[date, dict[str, Any]] = {}
    for j in prevu:
        if not j.get("jour"):
            continue
        try:
            quand = date(int(j.get("annee") or year), int(j.get("mois") or month), int(j["jour"]))
        except (TypeError, ValueError):
            continue
        jours[quand] = j
    jour = debut
    while jour <= fin:
        if jour.weekday() < 5:
            j = jours.get(jour)
            type_ = None if j is None else str(j.get("type") or "")
            if type_ in _TYPES_PAYES_NON_CHOMES:
                if not (_nombre(j.get("heures_prevues")) > 0 or temps_plein):
                    return False
            elif type_ is None or (type_ != TYPE_JOUR and type_ not in _TYPES_SANS_HEURES_DUES):
                return False
        jour += timedelta(days=1)
    return any(str(j.get("type") or "") == TYPE_JOUR for j in jours.values())


def _plafond_de_la_periode(
    e: dict[str, Any],
    reglage: dict[str, Any],
    prevu: list,
    reel: list,
    debut: date,
    fin: date,
    year: int,
    month: int,
) -> dict[str, Any]:
    """Bornes des heures chômées et de la retenue sur la période (R5122-19),
    pour `calculer` ; vide pour un mois d'entrée ou de sortie (les jours
    comptent, le salaire du bulletin est proratisé).

    - Toute période : la retenue ne dépasse pas le salaire ; une période
      entièrement chômée retient le salaire.
    - Mois civil entier en partie chômé : les jours chômés se paient aux
      heures que le planning prévoit, au plus la durée prévue du mois moins
      les heures non chômées (`_duree_prevue_et_heures_non_chomees`) : 7 h
      pour un jour chômé d'octobre ou de décembre 2026. La retenue laisse
      au salaire la part faite des jours chômés, les fériés, les congés et
      les absences retenues à part.
    - Mois civil entier sans rien de travaillé : la durée mensuelle du contrat
      (`_plafond_du_mois`, 151,67 h en février comme en octobre) moins les
      jours payés (fériés, congés).
    - Période décalée (semaines entières, bornes données à la main) : sa
      durée est celle des jours qu'elle compte, les jours chômés comptent un
      par un. Le bulletin, l'écran et la DSN prennent le mois civil
      (`bornes_du_bulletin`).
    """
    if not _sous_contrat_toute_la_periode(e, debut, fin, year, month):
        return {}
    reference, salaire = _plafond_du_mois(e)
    autres = _heures_hors_chomage(e, reglage, prevu, reel, year, month)
    sans_travail = _rien_de_travaille(e, prevu, reel, debut, fin, year, month)
    bornes: dict[str, Any] = {
        "salaire": salaire,
        "tout_chome": autres <= 0 and sans_travail,
    }
    dernier = date(year, month, calendar.monthrange(year, month)[1])
    if reference and (debut, fin) == (date(year, month, 1), dernier):
        duree, non_chomees, laissees = _duree_prevue_et_heures_non_chomees(
            e, reglage, prevu, reel, year, month
        )
        bornes["heures_max"] = max(0.0, round(duree - non_chomees, 2))
        if salaire:
            # La retenue n'avale jamais la part faite d'un jour chômé, un
            # férié, un congé ni une absence retenue à part : au plus le
            # salaire moins ces heures au salaire horaire (salaire ÷ durée
            # mensuelle). Les heures chômées d'un mois de plus de 151,67 h
            # (octobre 154 h, décembre 161 h) peuvent la dépasser : décembre
            # tout chômé avec le 25 férié et 1 h faite ne garde plus 0 € mais
            # 8 h de salaire ; le brut n'est jamais négatif. Un jour de travail
            # prévu n'y entre pas : retenue de 7 h × taux par jour chômé, comme
            # l'ancien logiciel (décision du 02/12/2026).
            bornes["salaire"] = max(0.0, salaire * (reference - laissees) / reference)
        # Rien de travaillé : la durée du mois moins les jours payés (fériés,
        # congés), quel que soit le nombre de jours ouvrés du mois.
        bornes["heures_si_tout_chome"] = max(0.0, round(reference - autres, 2))
        bornes["sans_travail"] = sans_travail
    return bornes


def _plafond_de_la_saisie(e: dict[str, Any], year: int, month: int) -> dict[str, Any]:
    """Saisie à la main, sans calendrier : bornée par la durée du mois et le
    salaire, seulement pour un salarié sous contrat tout le mois."""
    debut = date(year, month, 1)
    fin = date(year, month, calendar.monthrange(year, month)[1])
    if not _sous_contrat_toute_la_periode(e, debut, fin, year, month):
        return {}
    reference, salaire = _plafond_du_mois(e)
    return {"heures_max": reference, "salaire": salaire}


def _fr(nombre: float) -> str:
    return f"{nombre:g}".replace(".", ",")


def _heures_par_jour(e: dict[str, Any], reglage: dict[str, Any]) -> float:
    if e.get("is_forfait_jour"):
        return 7.0  # une journée de forfait vaut 7 h (fiche du ministère du Travail)
    return float(
        reglage.get("heures_par_jour")
        or round(float(e.get("duree_hebdomadaire") or 35) / 5, 2)
    )


def _nom(r: dict[str, Any]) -> str:
    nom = r.get("nom_usage") or r.get("last_name") or ""
    return f"{r.get('first_name') or ''} {nom}".strip()


def lister_mois(company_id: str, year: int, month: int) -> dict[str, Any]:
    reglage = lire_reglage(company_id)
    lignes = _lignes_ap_du_mois(company_id, year, month)
    par_salarie: dict[str, dict[str, Any]] = {}
    for ligne in lignes:
        p = par_salarie.setdefault(
            str(ligne["employee_id"]),
            {"heures": None, "retenue": 0.0, "indemnite": 0.0},
        )
        if ligne["name"] == LIBELLE_RETENUE:
            p["retenue"] += -float(ligne.get("amount") or 0)
            if ligne.get("payroll_quantity") is not None:
                p["heures"] = (p["heures"] or 0.0) + abs(
                    float(ligne["payroll_quantity"])
                )
        else:
            p["indemnite"] += float(ligne.get("amount") or 0)
    du_mois = _salaries_du_mois(company_id, year, month)
    recap = recap_du_calendrier(company_id, year, month, du_mois, reglage)
    au_bulletin = _indemnites_des_bulletins(company_id, year, month)
    salaries = []
    for e in sorted(du_mois, key=lambda r: _nom(r).lower()):
        eid = str(e["id"])
        heures_jour = _heures_par_jour(e, reglage)
        deja = par_salarie.get(eid)
        salaries.append(
            {
                "employee_id": eid,
                "nom": _nom(e),
                "statut": e.get("statut"),
                "taux_horaire": _taux_horaire(e),
                "forfait_jours": bool(e.get("is_forfait_jour")),
                "heures_par_jour": float(heures_jour),
                "deja": (
                    {
                        "heures": round(deja["heures"], 2)
                        if deja["heures"] is not None
                        else None,
                        "retenue": round(deja["retenue"], 2),
                        "indemnite": round(deja["indemnite"], 2),
                    }
                    if deja
                    else None
                ),
                # Jours posés au calendrier : ils font foi au bulletin.
                "calendrier": recap.get(eid),
                # L'indemnité du bulletin du mois, s'il existe : prime
                # d'ancienneté comprise (R5122-18). Sans bulletin, l'écran dit que
                # ses montants sont avant la prime, recalculés au bulletin.
                "indemnite_bulletin": au_bulletin.get(eid),
            }
        )
    return {
        "reglage": reglage,
        "refus": refus_periode(reglage, year, month),
        "salaries": salaries,
    }


#: Clé de la ligne de retenue calculée au calendrier : ses jours, [date ISO, heures].
CLE_JOURS_CHOMES = "jours_chomes"


def _deux_lignes(c: Any) -> list[dict[str, Any]]:
    """Les deux variables du mois que le moteur paie (forme de la saisie)."""
    return [
        {
            "name": LIBELLE_RETENUE,
            "description": f"{c.heures_chomees:g} h × {c.taux_horaire:.2f} €"
            + (
                " (ramenée au salaire du mois)"
                # Au-delà de l'arrondi du taux horaire affiché.
                if abs(c.retenue - round(c.heures_chomees * c.taux_horaire, 2)) > 0.5
                else ""
            ),
            "amount": -c.retenue,
            "payroll_quantity": c.heures_chomees,
            "is_socially_taxed": True,
            "is_taxable": True,
        },
        {
            "name": LIBELLE_INDEMNITE,
            "description": f"{c.heures_chomees:g} h × {c.indemnite_horaire:.2f} € ({c.regle})",
            "amount": c.indemnite,
            "payroll_quantity": c.heures_chomees,
            "is_socially_taxed": False,
            "is_taxable": True,
        },
    ]


def _temps_partiel(e: dict[str, Any] | None) -> bool:
    """Contrat sous la durée légale (L3123-1), hors forfait jours."""
    if not e or e.get("is_forfait_jour"):
        return False
    try:
        return float(e.get("duree_hebdomadaire") or 35) < 35
    except (TypeError, ValueError):
        return False


def _parametres_du_mois(
    reglage: dict[str, Any], year: int, month: int, employee: dict[str, Any] | None
) -> dict[str, Any]:
    """Taux, plancher et plafond du mois du bulletin (`bornes_du_mois`), et le
    SMIC horaire du mois pour un salarié à temps partiel (R5122-18, 7e alinéa)."""
    plancher, plafond = bornes_du_mois(reglage, year, month)
    return {
        "taux_indemnite": float(reglage["taux_indemnite"]),
        "plancher": plancher,
        "plafond": plafond,
        "smic_temps_partiel": smic_horaire_du_mois(year, month) if _temps_partiel(employee) else None,
    }


def _calcul(
    heures: float,
    taux: float,
    reglage: dict[str, Any],
    bornes: dict[str, Any] | None = None,
    *,
    year: int,
    month: int,
    employee: dict[str, Any] | None = None,
) -> Any:
    """`bornes` : celles de la période (`_plafond_de_la_periode`). Plancher et
    plafond du mois du bulletin ; SMIC horaire au temps partiel."""
    return calculer(
        heures,
        taux,
        **_parametres_du_mois(reglage, year, month, employee),
        **(bornes or {}),
    )


def _jours_du_calendrier(
    e: dict[str, Any], reglage: dict[str, Any], prevu: list, reel: list
) -> list:
    return jours_chomes(
        prevu,
        reel,
        forfait_jours=bool(e.get("is_forfait_jour")),
        heures_par_jour=_heures_par_jour(e, reglage),
    )


def bornes_du_bulletin(year: int, month: int, *, sortie: Any = None) -> tuple[date, date]:
    """Les jours d'activité partielle que le bulletin du mois paie : ceux de son
    mois civil, du 1er au dernier jour, aux heures comme au forfait jours. Une
    seule source pour les deux générateurs, l'écran « Activité partielle » et
    la DSN.

    L'allocation est liquidée mensuellement (R5122-14) ; l'ancien logiciel paie
    de même (« Act. partiel. JJMMAA », LEWIS). Du 17/11 au 02/12/2026, les jours
    suivaient la fenêtre des variables (heures) ou la période de paie (forfait
    jours) : octobre de LEWIS ne payait que le 01 au 25/10, le 26 au 31/10
    glissait en novembre. Les heures sup, les paniers et les absences non
    rémunérées gardent la fenêtre des variables.

    `sortie` (date ou texte ISO) : au mois de sortie, la période s'arrête au
    dernier jour du contrat. Les jours d'avant la reprise (`_apres_la_reprise`)
    et d'avant l'embauche (`_pas_avant_l_embauche`) en sont retirés par
    `lignes_du_calendrier` et `_jours_et_plafonds`.
    """
    from app.modules.payroll.application.planning_apres_sortie import date_de_sortie

    debut = date(year, month, 1)
    fin = date(year, month, calendar.monthrange(year, month)[1])
    depart = date_de_sortie(sortie)
    return debut, (min(fin, depart) if depart is not None else fin)


def _apres_la_reprise(company_id: str, year: int, month: int, debut: date) -> date:
    from app.shared.reprise_paie import fin_de_la_reprise_au_premier_mois

    fin_reprise = fin_de_la_reprise_au_premier_mois(company_id, year, month)
    return max(debut, fin_reprise + timedelta(days=1)) if fin_reprise else debut


def lignes_du_calendrier(
    company_id: str,
    employee: dict[str, Any],
    year: int,
    month: int,
    prevu: list[dict[str, Any]],
    reel: list[dict[str, Any]],
    saisies: list[dict[str, Any]],
    *,
    bornes: tuple[date, date] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Saisies du bulletin, avec l'activité partielle lue dans le calendrier.

    `prevu` et `reel` : les jours lus (ils portent `annee` et `mois`) ;
    `bornes` : la période du bulletin (`bornes_du_bulletin` : le mois civil,
    jusqu'à la sortie), le mois civil à défaut. Les jours d'avant la reprise et
    d'avant l'embauche en sont exclus. Sans jour « Activité
    partielle » dans la période, rien ne change (la saisie à la main, s'il y
    en a une, compte). Sinon les deux lignes sont calculées depuis les jours
    chômés et remplacent celles saisies à la main : le calendrier fait foi.
    Rien n'est écrit en base. Rend aussi l'alerte du bulletin quand le calcul
    n'a pas pu se faire ou sort du réglage.
    """
    debut, fin = bornes or bornes_du_bulletin(year, month)
    saisies = _calcul_des_lignes_de_l_onglet(company_id, employee, saisies, year, month)
    if not any(str(j.get("type") or "") == TYPE_JOUR for j in prevu):
        return saisies, None
    debut = _pas_avant_l_embauche(employee, _apres_la_reprise(company_id, year, month, debut))
    prevu_du_mois = dans_la_periode(prevu, debut, fin, annee=year, mois=month)
    reel_du_mois = dans_la_periode(reel, debut, fin, annee=year, mois=month)
    if not any(str(j.get("type") or "") == TYPE_JOUR for j in prevu_du_mois):
        return saisies, None
    reglage = lire_reglage(company_id)
    jours = _jours_du_calendrier(employee, reglage, prevu_du_mois, reel_du_mois)
    heures = heures_chomees(jours)
    if heures <= 0:
        return saisies, None
    taux = _taux_horaire(employee)
    if not taux:
        return saisies, {
            "code": "activite_partielle_sans_taux",
            "severity": "warning",
            "critique": True,
            "message": (
                f"Activité partielle au calendrier ({heures:g} h) non payée : "
                "le salaire de base manque sur la fiche. Complétez-le, puis "
                "recalculez ce bulletin."
            ),
        }
    plafond = _plafond_de_la_periode(
        employee, reglage, prevu_du_mois, reel_du_mois, debut, fin, year, month
    )
    c = _calcul(heures, taux, reglage, plafond, year=year, month=month, employee=employee)
    gardees = [r for r in saisies if r.get("name") not in LIBELLES]
    if c.heures_chomees <= 0:
        # Jamais en silence : le jour reste au calendrier, le bulletin le paie.
        return gardees, {
            "code": "activite_partielle_sans_heure",
            "severity": "warning",
            "critique": False,
            "message": (
                f"Jours d'activité partielle au calendrier ({_fr(heures)} h), mais "
                "les heures dues du mois sont déjà travaillées ou payées (congés, "
                "fériés) : aucune heure chômée n'est retenue. Vérifiez le calendrier."
            ),
        }
    commun = {
        "company_id": company_id,
        "employee_id": str(employee.get("id") or ""),
        "year": year,
        "month": month,
        "source": "calendrier_activite_partielle",
    }
    lignes = [{**commun, **ligne} for ligne in _deux_lignes(c)]
    # Les dates des jours payés, imprimées sous la ligne (retour d'Elsa du 08/12) :
    # leurs heures ramenées à celles de la ligne, comme pour la DSN.
    lignes[0][CLE_JOURS_CHOMES] = [
        [quand.isoformat(), heures]
        for quand, heures in ramener_au_total(
            [
                (date(int(j.annee or year), int(j.mois or month), int(j.jour)), j.heures)
                for j in sorted(jours, key=lambda j: (j.annee or year, j.mois or month, j.jour))
            ],
            c.heures_chomees,
        )
    ]
    # Ce qu'il faut au bulletin pour porter la prime d'ancienneté dans
    # l'assiette de l'indemnité (R5122-18), une fois la prime connue
    # (`payroll.engine.activite_partielle.indemnite_avec_la_prime`).
    lignes[1][CLE_CALCUL_INDEMNITE] = _calcul_de_l_indemnite(c, employee, reglage, year, month)
    refus = refus_periode(reglage, year, month)
    au_dela = _au_dela_de_la_duree_legale(employee)
    alerte = (
        {
            "code": "activite_partielle_hors_reglage",
            "severity": "warning",
            "critique": False,
            "message": (
                f"Jours d'activité partielle au calendrier, payés ({heures:g} h), "
                f"mais : {refus} Vérifiez le réglage de la société."
                + (f" {au_dela}" if au_dela else "")
            ),
        }
        if refus
        else {
            "code": "activite_partielle_au_dela_de_35_h",
            "severity": "warning",
            "critique": False,
            "message": au_dela,
        }
        if au_dela
        else None
    )
    return gardees + lignes, alerte


def _calcul_de_l_indemnite(
    c: Any, employee: dict[str, Any], reglage: dict[str, Any], year: int, month: int
) -> dict[str, Any]:
    calcul = {
        "heures": c.heures_chomees,
        "taux_horaire": c.taux_horaire,
        "salaire_mensuel": _salaire_mensuel(employee),
        **_parametres_du_mois(reglage, year, month, employee),
    }
    if calcul["smic_temps_partiel"] is None:
        # Clé absente au temps plein : le calcul porté reste celui d'avant.
        del calcul["smic_temps_partiel"]
    a_la_main = plafond_pose_a_la_main(reglage)
    if a_la_main is not None:
        # Le bulletin recalcule le plafond au SMIC de ses barèmes (2,7 SMIC) ; un
        # plafond posé à la main le garde s'il est plus haut.
        calcul["plafond_a_la_main"] = a_la_main
    return calcul


def _calcul_des_lignes_de_l_onglet(
    company_id: str, employee: dict[str, Any], saisies: list[dict[str, Any]], year: int, month: int
) -> list[dict[str, Any]]:
    """L'indemnité posée depuis l'onglet « Activité partielle » (`poser_heures_du_mois`)
    reçoit le même calcul que celle du calendrier, pour que le bulletin y porte la
    prime d'ancienneté (R5122-18). Elle se reconnaît sans colonne nouvelle : son
    nom, sa marque `manual_override`, ses heures, et un montant égal à ce que
    l'onglet calcule aujourd'hui pour ces heures. Une ligne retouchée à la main
    (autre montant) reste telle quelle. Rien n'est écrit : la ligne est copiée."""
    candidates = [
        i
        for i, r in enumerate(saisies)
        if r.get("name") == LIBELLE_INDEMNITE
        and r.get("manual_override")
        and _nombre(r.get("payroll_quantity")) > 0
        and CLE_CALCUL_INDEMNITE not in r
    ]
    if not candidates:
        return saisies
    taux = _taux_horaire(employee)
    if not taux:
        return saisies
    reglage = lire_reglage(company_id)
    resultat = list(saisies)
    for i in candidates:
        ligne = saisies[i]
        c = _calcul(_nombre(ligne["payroll_quantity"]), taux, reglage, year=year, month=month, employee=employee)
        if abs(c.indemnite - _nombre(ligne.get("amount"))) < 0.005:
            resultat[i] = {
                **ligne,
                CLE_CALCUL_INDEMNITE: _calcul_de_l_indemnite(c, employee, reglage, year, month),
            }
    return resultat


def _au_dela_de_la_duree_legale(e: dict[str, Any]) -> str | None:
    """Contrat au-delà de 35 h (A4, 18/11) : la phrase qui le dit, ou None.

    R5122-18 : l'heure chômée se paie sur la rémunération (heures sup
    structurelles comprises) ramenée à la durée légale, 151,67 h. R5122-19 :
    sont indemnisables les heures sous la durée légale ; au-delà, seulement si
    un accord (ou une convention de forfait) conclu avant le 24/04/2020 le
    prévoit. Martine ne connaît pas cet accord : elle calcule au taux du
    contrat, et le bulletin le dit plutôt que de se taire.
    """
    if e.get("is_forfait_jour"):
        return None
    try:
        hebdo = float(e.get("duree_hebdomadaire") or 35)
    except (TypeError, ValueError):
        return None
    if hebdo <= 35:
        return None
    return (
        f"Activité partielle d'un salarié à {_fr(hebdo)} h par semaine : Martine "
        "calcule l'heure chômée au taux du contrat. La loi la paie sur la durée "
        "légale (151,67 h) et n'indemnise les heures au-delà de 35 h que si un "
        "accord le prévoit. Vérifiez l'indemnité avant de valider."
    )


def mois_voisins(year: int, month: int) -> list[tuple[int, int]]:
    """Le mois et ses deux voisins, lus ensemble (`calendriers_des_lignes`) ;
    l'activité partielle n'en garde que les jours de sa période, le mois civil
    (`bornes_du_bulletin`)."""
    return [
        (year - 1, 12) if month == 1 else (year, month - 1),
        (year, month),
        (year + 1, 1) if month == 12 else (year, month + 1),
    ]


def calendriers_des_lignes(
    rows: list[dict[str, Any]], year: int, month: int
) -> dict[str, tuple[list, list]]:
    """Par salarié : jours prévus et réels des mois voisins (lignes de
    `employee_schedules`), chacun marqué de son `annee` et de son `mois`."""
    voisins = mois_voisins(year, month)
    par_salarie: dict[str, tuple[list, list]] = {}
    for row in rows:
        if (int(row.get("year")), int(row.get("month"))) not in voisins:
            continue
        an, mois = int(row["year"]), int(row["month"])
        prevu, reel = par_salarie.setdefault(str(row.get("employee_id")), ([], []))
        for j in (row.get("planned_calendar") or {}).get("calendrier_prevu") or []:
            prevu.append({**j, "annee": an, "mois": mois})
        for j in (row.get("actual_hours") or {}).get("calendrier_reel") or []:
            reel.append({**j, "annee": an, "mois": mois})
    return par_salarie


def _pas_avant_l_embauche(e: dict[str, Any], debut: date) -> date:
    """Jamais un jour chômé d'avant l'entrée du contrat : le bulletin de
    l'ancien contrat l'a payé (relecture A9, 18/11)."""
    from app.modules.payroll.application.planning_apres_sortie import date_de_sortie

    embauche = date_de_sortie(e.get("hire_date"))
    return max(debut, embauche) if embauche is not None else debut


def _avant_la_sortie(
    e: dict[str, Any], prevu: list, reel: list, year: int, month: int
) -> tuple[list, list, date]:
    """La sortie lue comme les deux générateurs la lisent : jours d'après la
    sortie écartés, période jusqu'au jour de sortie (`bornes_du_bulletin`).
    Sans cela, l'écran et la DSN comptaient des jours chômés que le bulletin ne
    paie pas, ou en oubliaient."""
    from app.modules.payroll.application import planning_apres_sortie

    sortie = planning_apres_sortie.date_de_sortie(_sortie(e))
    _, fin = bornes_du_bulletin(year, month, sortie=sortie)
    if sortie is not None:
        prevu, reel, _ = planning_apres_sortie.ecarter_apres_la_sortie(prevu, reel, sortie)
    return prevu, reel, fin


def jours_chomes_des_bulletins(
    company_id: str,
    year: int,
    month: int,
    salaries: list[dict[str, Any]],
    calendriers: dict[str, tuple[list, list]],
    reglage: dict[str, Any] | None = None,
) -> dict[str, list[tuple[date, float]]]:
    """Par salarié : (date, heures chômées) des jours que le bulletin du mois
    paie, même période que lui (`bornes_du_bulletin` : le mois civil, jusqu'à
    la sortie), hors jours d'avant la reprise et d'avant l'embauche. Un
    salarié sans jour « Activité partielle » posé n'y est pas. Au plafond de la période (R5122-19), les heures des derniers jours sont
    réduites : la somme est celle du bulletin, les dates restent."""
    return {
        eid: _ramener_aux_heures_du_bulletin(jours, bornes)
        for eid, (jours, bornes) in _jours_et_plafonds(
            company_id, year, month, salaries, calendriers, reglage
        ).items()
    }


def _ramener_aux_heures_du_bulletin(
    jours: list[tuple[date, float]], bornes: dict[str, Any]
) -> list[tuple[date, float]]:
    """Les jours, leurs heures ramenées au total du bulletin (`heures_retenues`)."""
    if not jours or not bornes:
        return jours
    return ramener_au_total(jours, heures_retenues(round(sum(h for _, h in jours), 2), **bornes))


def avec_les_jours_d_activite_partielle(bulletin: Any, saisies: list[dict[str, Any]] | None) -> Any:
    """Le bulletin, avec les jours chômés que sa ligne paie (`CLE_JOURS_DU_BULLETIN`),
    aux deux générateurs ; inchangé sans activité partielle au calendrier."""
    jours = jours_chomes_des_saisies(saisies)
    if not jours or not isinstance(bulletin, dict):
        return bulletin
    return {**bulletin, CLE_JOURS_DU_BULLETIN: jours}


def jours_chomes_des_saisies(saisies: list[dict[str, Any]] | None) -> list[list[Any]] | None:
    """Les jours que porte la ligne d'activité partielle calculée au calendrier
    (`lignes_du_calendrier`), pour le bulletin ; None sans elle."""
    for ligne in saisies or []:
        if isinstance(ligne, dict) and ligne.get("name") == LIBELLE_RETENUE and ligne.get(CLE_JOURS_CHOMES):
            return list(ligne[CLE_JOURS_CHOMES])
    return None


def _jours_et_plafonds(
    company_id: str,
    year: int,
    month: int,
    salaries: list[dict[str, Any]],
    calendriers: dict[str, tuple[list, list]],
    reglage: dict[str, Any] | None = None,
) -> dict[str, tuple[list[tuple[date, float]], dict[str, Any]]]:
    debut_du_mois: date | None = None
    resultat: dict[
        str, tuple[list[tuple[date, float]], dict[str, Any]]
    ] = {}
    for e in salaries:
        eid = str(e["id"])
        prevu, reel = calendriers.get(eid, ([], []))
        if not any(str(j.get("type") or "") == TYPE_JOUR for j in prevu):
            continue
        if reglage is None:
            reglage = lire_reglage(company_id)
        if debut_du_mois is None:
            debut, _ = bornes_du_bulletin(year, month)
            debut_du_mois = _apres_la_reprise(company_id, year, month, debut)
        debut = _pas_avant_l_embauche(e, debut_du_mois)
        prevu, reel, fin = _avant_la_sortie(e, prevu, reel, year, month)
        prevu_p = dans_la_periode(prevu, debut, fin, annee=year, mois=month)
        reel_p = dans_la_periode(reel, debut, fin, annee=year, mois=month)
        jours = _jours_du_calendrier(e, reglage, prevu_p, reel_p)
        if jours:
            resultat[eid] = (
                [(date(j.annee or year, j.mois or month, j.jour), j.heures) for j in jours],
                _plafond_de_la_periode(e, reglage, prevu_p, reel_p, debut, fin, year, month),
            )
    return resultat


def recap_du_calendrier(
    company_id: str, year: int, month: int, salaries: list[dict[str, Any]], reglage: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """Par salarié : jours et heures chômés que le bulletin du mois paie (même
    période que lui, `bornes_du_bulletin` : le mois civil), et leur effet."""
    ids = [str(e["id"]) for e in salaries]
    if not ids:
        return {}
    voisins = mois_voisins(year, month)
    rows = (
        _db()
        .table("employee_schedules")
        .select("employee_id, year, month, planned_calendar, actual_hours")
        .in_("employee_id", ids)
        .in_("year", sorted({a for a, _ in voisins}))
        .in_("month", sorted({m for _, m in voisins}))
        .execute()
        .data
        or []
    )
    par_salarie = _jours_et_plafonds(
        company_id, year, month, salaries, calendriers_des_lignes(rows, year, month), reglage
    )
    recap: dict[str, dict[str, Any]] = {}
    for e in salaries:
        eid = str(e["id"])
        jours, plafond = par_salarie.get(eid) or ([], {})
        heures = round(sum(h for _, h in jours), 2)
        if heures <= 0:
            continue
        taux = _taux_horaire(e)
        # Même calcul que le bulletin, plafond compris (R5122-19).
        c = (
            _calcul(heures, taux, reglage, plafond, year=year, month=month, employee=e)
            if taux
            else None
        )
        recap[eid] = {
            "jours": [quand.day for quand, _ in jours],
            "heures": c.heures_chomees if c else heures,
            "retenue": c.retenue if c else None,
            "indemnite": c.indemnite if c else None,
        }
    return recap


def _indemnites_des_bulletins(company_id: str, year: int, month: int) -> dict[str, float]:
    """Par salarié : l'indemnité d'activité partielle de ses bulletins du mois."""
    from app.modules.payroll.engine.activite_partielle import PRIME_ID_INDEMNITE

    rows = (
        _db()
        .table("payslips")
        .select("employee_id, revenus:payslip_data->revenus_hors_brut_imposables")
        .eq("company_id", company_id)
        .eq("year", year)
        .eq("month", month)
        .execute()
        .data
        or []
    )
    par_salarie: dict[str, float] = {}
    for r in rows:
        revenus = r.get("revenus")
        if revenus is None:
            revenus = (r.get("payslip_data") or {}).get("revenus_hors_brut_imposables")
        for ligne in revenus or []:
            if isinstance(ligne, dict) and ligne.get("prime_id") == PRIME_ID_INDEMNITE:
                eid = str(r["employee_id"])
                par_salarie[eid] = round(par_salarie.get(eid, 0.0) + _nombre(ligne.get("montant")), 2)
    return par_salarie


def _bulletin_remis(employee_id: str, year: int, month: int) -> bool:
    from app.modules.payslips.application import commands as payslip_cmds
    from app.modules.payslips.application.dto import PayslipBadRequestError

    existant = payslip_cmds._fetch_existing_payslip(employee_id, year, month)
    if not existant:
        return False
    try:
        payslip_cmds.refuser_si_remis(existant, year, month)
    except PayslipBadRequestError:
        return True
    return False


def poser_heures_du_mois(
    company_id: str,
    year: int,
    month: int,
    saisies: list[dict[str, Any]],
    user_id: str,
) -> dict[str, Any]:
    """Pose (ou remplace) les deux lignes d'activité partielle de chaque salarié.

    0 heure retire les lignes. Un bulletin remis n'est pas touché : la
    correction se fait le mois suivant.
    """
    reglage = lire_reglage(company_id)
    refus = refus_periode(reglage, year, month)
    if refus:
        raise ValueError(refus)
    salaries = {str(e["id"]): e for e in _salaries_du_mois(company_id, year, month)}
    existantes = _lignes_ap_du_mois(company_id, year, month)
    resultats: list[dict[str, Any]] = []
    cibles: list[tuple[str, int, int]] = []
    for saisie in saisies:
        eid = str(saisie["employee_id"])
        e = salaries.get(eid)
        if e is None:
            resultats.append(
                {
                    "employee_id": eid,
                    "statut": "refuse",
                    "message": "Salarié introuvable dans la société ce mois-ci.",
                }
            )
            continue
        heures = float(saisie.get("heures") or 0)
        if heures < 0 or heures > 250:
            resultats.append(
                {
                    "employee_id": eid,
                    "nom": _nom(e),
                    "statut": "refuse",
                    "message": "Nombre d'heures impossible.",
                }
            )
            continue
        if _bulletin_remis(eid, year, month):
            resultats.append(
                {
                    "employee_id": eid,
                    "nom": _nom(e),
                    "statut": "bulletin_remis",
                    "message": "Bulletin déjà remis : rien n'est changé ; régularisez le mois suivant.",
                }
            )
            continue
        taux = _taux_horaire(e)
        if heures > 0 and not taux:
            resultats.append(
                {
                    "employee_id": eid,
                    "nom": _nom(e),
                    "statut": "refuse",
                    "message": "Salaire de base absent de la fiche : taux horaire inconnu.",
                }
            )
            continue
        anciennes = [
            str(ligne["id"]) for ligne in existantes if str(ligne["employee_id"]) == eid
        ]
        if anciennes:
            _db().table("monthly_inputs").delete().in_("id", anciennes).eq(
                "company_id", company_id
            ).execute()
        if heures <= 0:
            resultats.append(
                {
                    "employee_id": eid,
                    "nom": _nom(e),
                    "statut": "retire" if anciennes else "rien",
                }
            )
            if anciennes:
                cibles.append((eid, year, month))
            continue
        # Sans calendrier, seule la durée mensuelle du contrat borne la saisie.
        c = _calcul(
            heures, taux, reglage, _plafond_de_la_saisie(e, year, month), year=year, month=month, employee=e
        )
        commun = {
            "company_id": company_id,
            "employee_id": eid,
            "year": year,
            "month": month,
            "manual_override": True,
        }
        _db().table("monthly_inputs").insert(
            [{**commun, **ligne} for ligne in _deux_lignes(c)]
        ).execute()
        cibles.append((eid, year, month))
        resultats.append(
            {
                "employee_id": eid,
                "nom": _nom(e),
                "statut": "pose",
                "heures": c.heures_chomees,
                "taux_horaire": c.taux_horaire,
                "indemnite_horaire": c.indemnite_horaire,
                "retenue": c.retenue,
                "indemnite": c.indemnite,
                "regle": c.regle,
                **(
                    {
                        "message": (
                            f"{_fr(heures)} h saisies, ramenées à {_fr(c.heures_chomees)} h : "
                            "la durée mensuelle du contrat (article R5122-19)."
                        )
                    }
                    if c.plafonne
                    else {}
                ),
            }
        )
    from app.modules.monthly_inputs.application.queries import bulletins_a_recalculer

    return {
        "resultats": resultats,
        "bulletins_a_recalculer": bulletins_a_recalculer(company_id, cibles)
        if cibles
        else [],
    }
