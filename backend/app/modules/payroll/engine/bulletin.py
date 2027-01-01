from app.core.logging import get_logger, log_payroll_debug

from .contexte import ContextePaie
from app.shared.seniority_reference import decaler_selon_le_contrat
from typing import Any, Dict, List, Optional
from datetime import date
import calendar

from .cotisations_rubriques import construire_cotisations_officielles
from .report_conges_arret import alerte_report_conges_apres_arret
from .valorisation_conges import (
    CODE_ALERTE_DIXIEME_A_VERIFIER,
    bloc_et_alerte_du_bulletin,
    expliquer_l_ecart,
    texte_du_maintien,
)
from .calcul_reduction_generale import smic_de_reference_pour_explication
from app.modules.payroll.application.compensation_semaines import avec_saisie_manuelle
from app.modules.payroll.domain.explications_lignes import (
    depart_reduction_pour_explication,
    poser_explications,
    reduction_deja_pour_explication,
)


logger = get_logger("modules.payroll.engine.bulletin")
# moteur_paie/bulletin.py

def _get_end_date_for_month(
    target_annee: int, target_mois: int, jour_cible: int, occurrence_cible: int
) -> date:
    _, num_days = calendar.monthrange(target_annee, target_mois)
    jours_trouves = [
        date(target_annee, target_mois, day)
        for day in range(1, num_days + 1)
        if date(target_annee, target_mois, day).weekday() == jour_cible
    ]
    if not jours_trouves:
        return date(target_annee, target_mois, num_days)
    try:
        if occurrence_cible > 0:
            return jours_trouves[occurrence_cible - 1]
        return jours_trouves[occurrence_cible]
    except IndexError:
        return jours_trouves[-1]


#: Réglage société `settings.date_paiement` — quand payer, indépendamment de
#: la date à laquelle la gestionnaire de paie arrête les variables.
DATE_PAIEMENT_DERNIER_JOUR = "dernier_jour_du_mois"
DATE_PAIEMENT_ARRETE = "arrete_des_variables"


def _calculer_date_paiement(contexte: ContextePaie, annee: int, mois: int) -> str:
    """Date de paiement du bulletin.

    Elle était déduite de l'arrêté des variables : une société dont les heures
    sup s'arrêtent à l'avant-dernier vendredi se voyait payer ce jour-là. Les
    deux n'ont pourtant rien à voir — Colorplast arrête ses variables le 22 et
    paie le 31. D'où un réglage propre, `settings.date_paiement`.

    Sans réglage, le comportement historique est conservé à l'identique : aucun
    bulletin existant ne bouge tant que personne n'a choisi.
    """
    from app.modules.payroll.engine.period_forfait import est_mode_mois_calendaire

    parametres = contexte.entreprise.get("parametres_paie", {})
    regles_paie = parametres.get("periode_de_paie", {})
    jour_reference = regles_paie.get("jour_de_fin", 4)
    occurrence_reference = regles_paie.get("occurrence", -2)

    dernier_jour = date(annee, mois, calendar.monthrange(annee, mois)[1]).isoformat()

    choix = parametres.get("date_paiement")
    if choix == DATE_PAIEMENT_DERNIER_JOUR:
        return dernier_jour
    if choix != DATE_PAIEMENT_ARRETE and choix is not None:
        # Valeur inattendue en base : on ne fait pas tomber un bulletin pour
        # ça, on retombe sur le comportement historique.
        logger.warning("Réglage date_paiement inconnu : %r — repli historique", choix)

    if est_mode_mois_calendaire(jour_reference):
        return dernier_jour
    date_paiement = _get_end_date_for_month(
        annee, mois, int(jour_reference), int(occurrence_reference)
    )
    return date_paiement.isoformat()


def _formater_classification(contrat: Dict[str, Any]) -> Optional[str]:
    classification = contrat.get("remuneration", {}).get(
        "classification_conventionnelle", {}
    )
    if not isinstance(classification, dict) or not classification:
        return None
    coeff = classification.get("coefficient")
    classe = classification.get("classe_emploi") or classification.get("classe")
    if coeff is not None:
        try:
            coeff_num = float(coeff)
            coeff_txt = str(int(coeff_num)) if coeff_num == int(coeff_num) else str(coeff)
        except (TypeError, ValueError):
            coeff_txt = str(coeff)
        return coeff_txt
    parts = [
        classification.get("niveau"),
        classification.get("echelon"),
        classification.get("position"),
        classification.get("libelle"),
        classe,
    ]
    texte = " ".join(str(p) for p in parts if p)
    return texte or None


def _formater_convention_collective(contrat: Dict[str, Any]) -> Optional[str]:
    ccn = contrat.get("remuneration", {}).get("convention_collective", {})
    if not isinstance(ccn, dict) or not ccn:
        return None
    libelle = ccn.get("libelle") or ccn.get("nom")
    idcc = ccn.get("idcc") or ccn.get("code_idcc")
    if libelle and idcc:
        return f"{libelle} (IDCC {idcc})"
    return libelle or (f"IDCC {idcc}" if idcc else None)


def _extraire_naf_ape(entreprise: Dict[str, Any]) -> Optional[str]:
    identification = entreprise.get("identification", {})
    for key in ("naf_ape", "naf", "code_naf", "naf_code", "ape"):
        value = identification.get(key) or entreprise.get(key)
        if value:
            return str(value)
    return None


def _pss_de_la_periode(contexte) -> float:
    """Plafond mensuel de la Sécurité sociale effectivement retenu ce mois-ci.

    Le plafond plein du barème, réduit du ratio posé par le run de paie
    (`ratio_plafond_periode`) : entrée ou sortie en cours de mois, suspension du
    contrat sans rémunération. Sans ratio, le plafond plein.
    """
    plein = float((contexte.baremes.get("pss", {}) or {}).get("mensuel", 0.0) or 0.0)
    ratio = getattr(contexte, "ratio_plafond_ss", None)
    try:
        ratio = float(ratio) if ratio is not None else 1.0
    except (TypeError, ValueError):
        ratio = 1.0
    if not 0.0 <= ratio < 1.0:
        return plein
    return round(plein * ratio, 2)


def _jours_fr(valeur: float) -> str:
    """« 2 j », « 0,5 j », « 1,25 j » : au plus deux décimales, virgule."""
    texte = f"{round(float(valeur), 2):.2f}".rstrip("0").rstrip(".")
    return f"{texte.replace('.', ',')} j"


#: Le dixième n'a pas pu être calculé : la phrase ne prétend pas l'avoir comparé.
DIXIEME_NON_COMPARABLE = (
    "Dixième non comparable : rémunération de la période d'acquisition inconnue."
)


def _dixieme_non_compare(contexte: Any) -> bool:
    """Le calcul des congés a retenu le maintien seul, faute de rémunération connue."""
    alertes = getattr(contexte, "alertes_baremes", None) or []
    return any(isinstance(a, dict) and a.get("code") == CODE_ALERTE_DIXIEME_A_VERIFIER for a in alertes)


def alertes_des_compteurs_de_conges(
    solde_conges: Optional[Dict[str, Any]],
    *,
    bulletin_de_sortie: bool = False,
) -> List[Dict[str, Any]]:
    """Les alertes que les compteurs du bulletin appellent (décisions du 12/10/2026).

    Congé payé ou RTT posé au-delà du solde : payé en entier, décompté, le
    solde passe en négatif. On ne retient rien : on le dit, la gestionnaire pose
    un congé sans solde si l'excédent ne doit pas être payé.

    Au départ, les RTT et JTC non pris restent « Néant » (ni payés ni retenus) :
    selon l'accord de la société, ils se paient ou se perdent. On le dit.
    Le repos compensateur obligatoire, lui, est dû (D3121-23) : on le dit aussi.
    """
    if not isinstance(solde_conges, dict):
        return []
    alertes: List[Dict[str, Any]] = []
    if bulletin_de_sortie:
        restes = []
        for cle, nom in (("rtt", "RTT"), ("jtc", "JTC")):
            compteur = solde_conges.get(cle)
            solde = float(compteur.get("solde") or 0.0) if isinstance(compteur, dict) else 0.0
            if solde > 0:
                restes.append(f"{_jours_fr(solde)} de {nom}")
        if restes:
            alertes.append(
                {
                    "code": "rtt_jtc_non_payes_au_depart",
                    "severity": "warning",
                    "critique": False,
                    "message": (
                        f"Départ : {' et '.join(restes)} non pris, ni payés ni retenus "
                        "(« Néant » sur le reçu), à vérifier selon "
                        "l'accord de la société : paiement ou perte des jours non pris."
                    ),
                }
            )
    repos = solde_conges.get("repos_compensateur")
    if bulletin_de_sortie and isinstance(repos, dict):
        reste = float(repos.get("solde") or 0.0)
        if reste > 0:
            from app.modules.modulation.domain.hour_account_rules import heures_en_texte

            alertes.append(
                {
                    "code": "repos_compensateur_du_au_depart",
                    "severity": "warning",
                    "critique": False,
                    "heures": reste,
                    "message": (
                        f"Départ : {heures_en_texte(reste)} de repos compensateur "
                        "obligatoire acquises et non prises. Elles sont dues en argent "
                        "(C. trav. D3121-23) et Martine ne les paie pas seule : "
                        "ajoutez leur paiement à ce bulletin depuis la page Primes."
                    ),
                }
            )
    # Repos seniors (plasturgie) : l'accord dit lui-même que les jours non
    # pris ne sont pas indemnisés à la rupture (art. 4). Rien à payer : on le
    # dit pour que personne ne les cherche sur le reçu.
    repos_seniors = solde_conges.get("repos_seniors")
    if bulletin_de_sortie and isinstance(repos_seniors, dict):
        reste = float(repos_seniors.get("solde") or 0.0)
        if reste > 0:
            alertes.append(
                {
                    "code": "repos_seniors_perdus_au_depart",
                    "severity": "info",
                    "critique": False,
                    "message": (
                        f"Départ : {_jours_fr(reste)} de repos seniors non pris, "
                        "perdus sans indemnité (accord plasturgie du 18 avril 2025, art. 4)."
                    ),
                }
            )
    recuperation = solde_conges.get("recuperation")
    if bulletin_de_sortie and isinstance(recuperation, dict):
        reste = float(recuperation.get("solde") or 0.0)
        if reste > 0:
            from app.modules.modulation.domain.hour_account_rules import heures_en_texte

            alertes.append(
                {
                    "code": "recuperation_non_prise_au_depart",
                    "severity": "warning",
                    "critique": False,
                    "message": (
                        f"Départ : {heures_en_texte(reste)} de récupération non prises "
                        "restent au compteur. Elles sont dues : payez-les depuis la carte "
                        "« Heures de récupération » du bulletin (« Payer le solde », et "
                        "« Payer ces heures ce mois-ci » pour celles du mois)."
                    ),
                }
            )
    for cle, code, quoi, solde_de in (
        ("conges_payes", "conge_au_dela_du_solde", "Congés payés pris", "de congés payés"),
        ("rtt", "rtt_au_dela_du_solde", "RTT pris", "de RTT"),
    ):
        compteur = solde_conges.get(cle)
        if not isinstance(compteur, dict):
            continue
        depassement = float(compteur.get("depassement") or 0.0)
        if depassement <= 0:
            continue
        paye, si_ils, devaient = (
            ("payés", "S'ils", "devaient") if depassement >= 2 else ("payé", "S'il", "devait")
        )
        alertes.append(
            {
                "code": code,
                "severity": "warning",
                "critique": False,
                "message": (
                    f"{quoi} au-delà du solde : {_jours_fr(depassement)} {paye} en "
                    f"entier, le solde {solde_de} est négatif d'autant. {si_ils} ne "
                    f"{devaient} pas être {paye}, posez un congé sans solde à la place."
                ),
            }
        )
    return alertes


def _est_bulletin_de_sortie(contexte: Any, annee: int, mois: int) -> bool:
    """Départ rattaché au bulletin, dernier mois d'un CDD ou d'une mission."""
    if getattr(contexte, "depart_du_mois", False) is True:
        return True
    debut = date(annee, mois, 1)
    fin = date(annee, mois, calendar.monthrange(annee, mois)[1])
    for nom in ("est_dernier_mois_cdd", "est_dernier_mois_mission"):
        test = getattr(contexte, nom, None)
        try:
            if callable(test) and test(debut, fin) is True:
                return True
        except Exception:  # noqa: BLE001 — une date de fin illisible n'est pas un départ
            continue
    return False


def date_de_sortie_du_bulletin(
    contexte: Any, annee: int, mois: int, bulletin_de_sortie: bool
) -> date | None:
    """Le dernier jour du contrat, quand c'est le bulletin de sortie de ce mois.

    Le bulletin porte « la période [...] à laquelle se rapporte le salaire »
    (C. trav. R3243-1 5°, lu le 10/11/2026) : au départ, elle s'arrête à ce
    jour (fin de CDD le 02/10 : du 01/10 au 02/10)."""
    if not bulletin_de_sortie:
        return None
    contrat = (getattr(contexte, "contrat", None) or {}).get("contrat") or {}
    for cle in ("date_sortie", "date_fin_contrat"):
        valeur = contrat.get(cle)
        if not valeur:
            continue
        try:
            jour = valeur if isinstance(valeur, date) else date.fromisoformat(str(valeur)[:10])
        except ValueError:
            continue
        if (jour.year, jour.month) == (annee, mois):
            return jour
        return None
    return None


def solder_les_conges_au_depart(
    solde_conges: dict[str, Any] | None,
    detail_iccp: dict[str, Any] | None,
    *,
    iccp_versee: bool,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Les compteurs de congés payés du bulletin de sortie, soldés à zéro.

    Les jours restants au départ sont payés en indemnité compensatrice (C. trav.
    L3141-28) : le bulletin les montre « payés », solde à zéro (réunion du
    10/11/2026). Quand l'indemnité calculée ne porte pas sur les jours du
    compteur, rien n'est soldé et on le dit. Sans indemnité versée, rien ne
    bouge : l'alerte « sortie sans indemnité » s'en charge."""
    if not iccp_versee or not isinstance(solde_conges, dict):
        return solde_conges, None
    cles = ("conges_payes_periode_precedente", "conges_payes")
    restes = {
        cle: round(max(0.0, float((solde_conges.get(cle) or {}).get("solde") or 0.0)), 2)
        for cle in cles
        if isinstance(solde_conges.get(cle), dict)
    }
    au_compteur = round(sum(restes.values()), 2)
    if au_compteur <= 0:
        return solde_conges, None
    periodes = (detail_iccp or {}).get("periodes") if isinstance(detail_iccp, dict) else None
    if periodes:
        indemnises = round(
            sum(float(p.get("restants") or 0.0) for p in periodes if isinstance(p, dict)), 2
        )
        if abs(indemnises - au_compteur) > 0.01:
            return solde_conges, {
                "code": "compteurs_conges_non_soldes_au_depart",
                "severity": "warning",
                "critique": False,
                "message": (
                    f"Départ : {_jours_fr(au_compteur)} de congés payés au compteur, "
                    f"{_jours_fr(indemnises)} payés en indemnité compensatrice. Les "
                    "compteurs ne sont pas soldés : vérifiez l'indemnité avant de valider."
                ),
            }
    soldes = dict(solde_conges)
    for cle, reste in restes.items():
        if reste > 0:
            soldes[cle] = {**solde_conges[cle], "indemnise": reste, "solde": 0.0}
    return soldes, None


def build_solde_conges_pied_de_page(
    employee_id: Optional[str], annee: int, mois: int, date_fin_variables: Any = None
) -> Optional[Dict[str, Any]]:
    """Le solde de congés imprimé : les congés pris ne comptent que jusqu'à la
    fin de la fenêtre des variables, comme leur paiement."""
    if not employee_id:
        return None
    fin_fenetre: Optional[date] = None
    if date_fin_variables:
        try:
            fin_fenetre = (
                date_fin_variables
                if isinstance(date_fin_variables, date)
                else date.fromisoformat(str(date_fin_variables)[:10])
            )
        except ValueError:
            fin_fenetre = None
    try:
        from app.modules.absences.application.queries import (
            get_absence_balances_for_payslip,
        )

        balances = get_absence_balances_for_payslip(
            employee_id, annee, mois, date_fin_prises=fin_fenetre
        )
    except Exception as exc:
        logger.warning("Impossible de calculer le solde de congés pour le bulletin: %s", exc)
        from app.modules.payroll.engine.replis import CODE_REPLI_SOLDES_CONGES, noter_repli

        noter_repli(CODE_REPLI_SOLDES_CONGES)
        return None
    return balances or None


def _extraire_employee_id(contexte: ContextePaie) -> Optional[str]:
    employee_id = contexte.contrat.get("employee_id")
    if employee_id:
        return str(employee_id)
    salarie = contexte.contrat.get("salarie", {})
    if isinstance(salarie, dict) and salarie.get("id"):
        return str(salarie["id"])
    return None


def _participation_brut_numeraire(lignes_brut: List[Dict[str, Any]]) -> float:
    """Brut participation / intéressement (numéraire), hors salaire_brut."""
    total = 0.0
    for ligne in lignes_brut:
        libelle = (ligne.get("libelle") or "").lower()
        if "participation" in libelle and "brut" in libelle:
            total += float(ligne.get("gain") or 0)
    return round(total, 2)


def _participation_numeraire_depuis_resultats(
    resultats_nets: Dict[str, Any],
) -> float:
    """Participation effectivement versée en numéraire (hors part placée en PEE)."""
    total = 0.0
    for participation in resultats_nets.get("participations") or []:
        if not isinstance(participation, dict):
            continue
        brut = float(participation.get("brut") or 0)
        part_pee = float(participation.get("part_pee") or 0)
        total += max(0.0, brut - part_pee)
    return round(total, 2)


def _acompte_participation_deja_verse(
    primes_non_soumises: List[Dict[str, Any]],
) -> float:
    """Acompte participation déjà versé (retenue nette du mois, non une réduction de masse)."""
    total = 0.0
    for prime in primes_non_soumises:
        libelle = (prime.get("libelle") or "").lower()
        montant = float(prime.get("montant") or 0)
        if montant < 0 and "acompte" in libelle and "participation" in libelle:
            total += abs(montant)
    return round(total, 2)


def _rappel_par_mois_du_bulletin(contexte) -> Dict[str, Any]:
    """Ce que ce bulletin rappelle pour chaque mois, quand il verse un rappel.

    Les bulletins suivants le lisent : un mois déjà rappelé ne l'est pas une
    seconde fois. La clé n'est posée que s'il y a un rappel, les autres
    bulletins gardent leur forme.
    """
    remuneration = contexte.contrat.get("remuneration") or {}
    evolution = remuneration.get("evolution_salaire_mois")
    rappel = evolution.get("rappel") if isinstance(evolution, dict) else None
    par_mois = rappel.get("par_mois") if isinstance(rappel, dict) else None
    if not isinstance(par_mois, dict):
        return {}
    propre: Dict[str, float] = {}
    for mois_rappele, montant in par_mois.items():
        try:
            valeur = round(float(montant or 0.0), 2)
        except (TypeError, ValueError):
            continue
        if valeur > 0:
            propre[str(mois_rappele)] = valeur
    return {"rappel_salaire_par_mois": propre} if propre else {}


def _salaire_base_mensuel_en_vigueur(contexte) -> float | None:
    """Salaire de base mensuel appliqué en fin de mois (après évolution).

    Mémorisé dans le bulletin (`parametres.salaire_base_mensuel`) pour que le
    rappel de salaire sache, plus tard, à quel taux ce mois a été payé.
    """
    remuneration = contexte.contrat.get("remuneration") or {}
    evolution = remuneration.get("evolution_salaire_mois")
    if isinstance(evolution, dict):
        try:
            valeur = float(evolution.get("salaire_fin_mois"))
            if valeur > 0:
                return round(valeur, 2)
        except (TypeError, ValueError):
            pass
    salaire = remuneration.get("salaire_de_base")
    brut = salaire.get("valeur") if isinstance(salaire, dict) else salaire
    try:
        valeur = float(brut)
    except (TypeError, ValueError):
        return None
    return round(valeur, 2) if valeur > 0 else None


def total_allegements_patronaux(cotisations_officielles: list) -> float:
    """Allègements PATRONAUX du mois : le bloc « Allègement cotis. employeur ».

    Réduction générale, déduction forfaitaire sur heures sup… La réduction
    SALARIALE sur heures sup est une exonération aussi, mais elle ne diminue
    pas la charge de l'employeur : les cabinets ne la comptent pas dans ce
    bloc (Quadra, salarié 146 juillet 2026 : 256,05 = 230,05 + 26,00). L'afficher
    dedans faisait lire « 321,37 contre 256,05 » là où l'écart réel est de
    14,49 (retour Gaëlle 12/09).
    """
    for rubrique in cotisations_officielles or []:
        if rubrique.get("code") == "exonerations":
            patronal = float(rubrique.get("total_patronal") or 0.0)
            return round(abs(min(0.0, patronal)), 2)
    return 0.0


def _calculer_cout_total_employeur(
    salaire_brut: float,
    total_cotisations_patronales: float,
    primes_non_soumises: List[Dict[str, Any]],
    lignes_brut: List[Dict[str, Any]],
    primes_soumises_impot: Optional[List[Dict[str, Any]]] = None,
) -> float:
    """
    Coût total employeur (alignement Cegid) :
    brut salaire + charges patronales + participation brute versée
    − acompte déjà payé + primes non soumises positives (remboursements…).

    Les retenues nettes négatives (acompte participation) ne réduisent pas la masse
    salariale : elles régularisent un versement antérieur.
    """
    participation_brut = _participation_brut_numeraire(lignes_brut)
    acompte = _acompte_participation_deja_verse(primes_non_soumises)
    primes_positives = sum(
        max(0.0, float(p.get("montant") or 0))
        for p in primes_non_soumises
        if not p.get("is_rappel_ijss")
    )
    indemnites_activite_partielle = sum(
        max(0.0, float(p.get("montant") or 0))
        for p in primes_soumises_impot or []
        if p.get("prime_id") == "indemnite_activite_partielle"
    )
    return round(
        float(salaire_brut)
        + float(total_cotisations_patronales)
        + participation_brut
        - acompte
        + primes_positives
        + indemnites_activite_partielle,
        2,
    )


def normaliser_alertes_du_bulletin(alertes: Any) -> list[dict[str, Any]]:
    """Les alertes du bulletin, toutes en dict : un texte nu glissé dans la liste
    (arrêt reporté, 03/12/2026) faisait tomber la génération sur `a.get(...)`,
    sans bulletin et sans message utile. Il devient une alerte à vérifier."""
    sortie: list[dict[str, Any]] = []
    for alerte in alertes or []:
        if isinstance(alerte, dict):
            sortie.append(alerte)
            continue
        texte = str(alerte or "").strip()
        if texte and not any(a.get("message") == texte for a in sortie):
            sortie.append(
                {
                    "code": "alerte_moteur",
                    "critique": False,
                    "severity": "warning",
                    "message": texte,
                    "donnee_non_officielle": False,
                }
            )
    return sortie


def alertes_maintien_du_bulletin(resultats_maintien: Dict[str, Any]) -> List[str]:
    """Les alertes du maintien, sans le motif d'un arrêt sans droit : Martine applique
    la convention, la RH n'a rien à faire. Il se lit sous la ligne d'absence."""
    motif = (resultats_maintien.get("maintien") or {}).get("motif_non_maintien")
    return [a for a in resultats_maintien.get("alertes") or [] if a != motif]


def _compensation_semaines_du_bulletin(contexte: ContextePaie) -> Optional[Dict[str, Any]]:
    """Le résumé de l'option société « compensation des heures entre semaines »,
    complété des heures sup saisies à la main quand le moteur les a fait primer."""
    resume = getattr(contexte, "compensation_semaines", None)
    if not isinstance(resume, dict):
        return None
    return avec_saisie_manuelle(
        resume, contexte.heures_sup_du_mois or 0.0, contexte.heures_sup_du_mois_50 or 0.0
    )


def detail_indemnite_cp_fin_contrat(contexte) -> Optional[Dict[str, Any]]:
    """Le détail de l'indemnité de CP de fin de contrat, par période de référence
    (calcul_brut le dépose sur le contexte au dernier mois d'un CDD ou d'une mission)."""
    detail = getattr(contexte, "detail_iccp_fin_contrat", None)
    return detail if isinstance(detail, dict) else None


def _iccp_du_brut(details_brut: List[Dict[str, Any]]) -> float:
    """L'indemnité compensatrice de congés que porte le brut du bulletin."""
    return round(
        sum(
            float(ligne.get("gain") or 0.0)
            for ligne in details_brut
            if "compensatrice de congés" in str(ligne.get("libelle") or "").lower()
        ),
        2,
    )


def _euros_fr(montant: float) -> str:
    """Montant de note au format du bulletin : 1 234,56 €."""
    return f"{float(montant or 0.0):,.2f} €".replace(",", " ").replace(".", ",")


def creer_bulletin_final(
    contexte: ContextePaie,
    salaire_brut: float,
    details_brut: List[Dict[str, Any]],
    lignes_cotisations: List[Dict[str, Any]],
    resultats_nets: Dict[str, float],
    primes_non_soumises: List[Dict[str, Any]],
    annee: int,
    mois: int,
    resultats_maintien: Optional[Dict[str, Any]] = None,
    primes_soumises_impot: Optional[List[Dict[str, Any]]] = None,
    iccp_du_dossier: bool = False,
) -> Dict[str, Any]:
    """
    Assemble tous les éléments calculés en une structure de données finale
    qui respecte l'ordre d'affichage désiré sur le bulletin.
    """
    log_payroll_debug(logger, 'INFO: Assemblage et tri du bulletin de paie final...')

    lignes_maintien = [ligne for ligne in details_brut if ligne.get("is_arret_maladie")]

    # Séparation en 3 blocs (congés, absences, et le reste)
    lignes_conges = []
    lignes_absences = []
    autres_lignes_brut = []
    indemnite_conges = 0.0
    retenue_conges = 0.0

    for ligne in details_brut:
        libelle = ligne.get("libelle", "").lower()
        if "conges payes" in libelle.replace("é", "e"):
            lignes_conges.append(ligne)
            # L'indemnité du mois arrive en DEUX lignes, partie base et partie
            # heures sup : il faut les additionner. Les écraser l'une par l'autre
            # ne laissait que la part HS, quelques euros, et faisait dire au
            # bulletin que le maintien l'emportait alors qu'on ne comparait rien.
            #
            # Et l'indemnité COMPENSATRICE de fin de contrat n'entre pas dans
            # l'arbitrage : elle se cumule avec l'indemnité du mois, elle ne s'y
            # substitue pas. La laisser passer ici faisait annoncer la règle du
            # dixième avec son montant (876,74 € pour salarié 086 en 07/2026)
            # face au maintien du mois (98,48 €), deux grandeurs sans rapport.
            if "indemnité" in libelle and "compensatrice" not in libelle:
                indemnite_conges += ligne.get("gain", 0.0) or 0.0
            if "absence" in libelle:
                retenue_conges += ligne.get("perte", 0.0) or 0.0
        elif "absence" in libelle and "congés payés" not in libelle:
            lignes_absences.append(ligne)
        else:
            autres_lignes_brut.append(ligne)

    # Préparation du texte pour l'arbitrage des congés payés
    texte_arbitrage = None
    # Sans indemnité de congés du mois, aucun arbitrage n'a eu lieu : un bulletin
    # qui ne porte qu'une indemnité compensatrice de fin de contrat ne doit pas
    # annoncer une comparaison entre le maintien et le dixième. Le texte du
    # bulletin de sortie, lui, est écrit plus bas depuis la méthode réellement
    # retenue par l'arbitrage.
    du_maintien = texte_du_maintien(contexte, indemnite_conges)
    if lignes_conges and (indemnite_conges > 0.0 or retenue_conges > 0.0):
        if du_maintien:
            # CP-MAINT : le maintien par réglage ; la comparaison se fait en fin de période.
            texte_arbitrage = du_maintien
        elif indemnite_conges > retenue_conges:
            texte_arbitrage = f"L'indemnité de congés payés a été calculée selon la règle du 1/10ème (soit {_euros_fr(indemnite_conges)}), plus favorable que le maintien de salaire ({_euros_fr(retenue_conges)})."
        else:
            texte_arbitrage = (
                f"L'indemnité de congés payés a été calculée selon le maintien de salaire ({_euros_fr(retenue_conges)}). {DIXIEME_NON_COMPARABLE}"
                if _dixieme_non_compare(contexte)
                else f"L'indemnité de congés payés a été calculée selon la règle du maintien de salaire ({_euros_fr(retenue_conges)}), plus favorable que la règle du 1/10ème."
            )

    # Tri des cotisations en plusieurs blocs pour l'affichage
    bloc_principales = []
    bloc_allegements = []
    bloc_autres_contributions = []
    bloc_csg_non_deductible = []

    AUTRES_CONTRIBUTIONS_KEYWORDS = [
        "fnal",
        "formation",
        "apprentissage",
        "solidarité",
        "dialogue",
        "mobilité",
    ]
    ALLEGEMENTS_KEYWORDS = [
        "réduction générale",
        "réduction de cotisations sur heures sup",
        "déduction forfaitaire",
        "exonération cotisations salariales apprenti",
    ]

    for ligne in lignes_cotisations:
        libelle = ligne.get("libelle", "").lower()

        if "csg/crds sur hs" in libelle or "csg/crds non déductible" in libelle:
            bloc_csg_non_deductible.append(ligne)
        elif any(keyword in libelle for keyword in ALLEGEMENTS_KEYWORDS):
            bloc_allegements.append(ligne)
        # La rubrique vient du catalogue (`cotisations_rubriques`) : elle décrit
        # ce qu'est la ligne, là où les mots-clés ne font que reconnaître les
        # libellés connus. Le forfait social et la contribution CPF-CDD n'en
        # portent aucun et atterrissaient parmi les cotisations principales.
        elif ligne.get("rubrique") == "autres_contributions_employeur" or any(
            keyword in libelle for keyword in AUTRES_CONTRIBUTIONS_KEYWORDS
        ):
            bloc_autres_contributions.append(ligne)
        else:
            bloc_principales.append(ligne)

    # Calcul des totaux
    total_autres_contributions = sum(
        row.get("montant_patronal", 0.0) or 0.0 for row in bloc_autres_contributions
    )
    total_cotisations_salariales = sum(
        row.get("montant_salarial", 0.0) or 0.0 for row in lignes_cotisations
    )
    total_cotisations_patronales = sum(
        row.get("montant_patronal", 0.0) or 0.0 for row in lignes_cotisations
    )

    total_retenues_avant_csg_nd = sum(
        row.get("montant_salarial", 0.0) or 0.0
        for row in bloc_principales + bloc_allegements
    )
    total_patronal_avant_csg_nd = sum(
        row.get("montant_patronal", 0.0) or 0.0
        for row in bloc_principales + bloc_allegements
    )

    cotisations_officielles, total_exonerations = construire_cotisations_officielles(
        lignes_cotisations
    )
    allegements_patronaux = total_allegements_patronaux(cotisations_officielles)

    # Assemblage du dictionnaire final
    mois_nom_francais = [
        "Janvier",
        "Février",
        "Mars",
        "Avril",
        "Mai",
        "Juin",
        "Juillet",
        "Août",
        "Septembre",
        "Octobre",
        "Novembre",
        "Décembre",
    ]
    periode_formatee = f"{mois_nom_francais[mois - 1]} {annee}"

    # Base du PAS : net imposable, sauf apprenti ou stagiaire exonéré d'IR (base réduite).
    base_pas = resultats_nets.get("base_pas")
    if base_pas is None:
        base_pas = resultats_nets.get("net_imposable")
    base_pas_reduite = bool(
        base_pas is not None
        and resultats_nets.get("net_imposable") is not None
        and base_pas < resultats_nets.get("net_imposable")
    )
    exoneration_ir_apprenti = bool(contexte.is_apprenti and base_pas_reduite)

    # Net avant impôt = net à payer + PAS réintégré (pas le montant net social :
    # celui-ci peut différer du net réellement dû ce mois-ci quand une partie de
    # la rémunération est différée/non cash, ex. participation placée en PEE, ou
    # qu'une régularisation de net à payer négatif ne doit pas impacter le net
    # social — cf. Cegid salarié 140/salarié 146 mai 2026).
    net_avant_impot = resultats_nets.get("net_a_payer")
    if net_avant_impot is not None and resultats_nets.get("montant_impot_pas") is not None:
        net_avant_impot = round(net_avant_impot + resultats_nets["montant_impot_pas"], 2)
    elif net_avant_impot is None:
        net_avant_impot = resultats_nets.get("montant_net_social") or resultats_nets.get(
            "net_social"
        )

    synthese_net: Dict[str, Any] = {
        "net_social_avant_impot": net_avant_impot,
        "montant_net_social": resultats_nets.get("montant_net_social"),
        "net_imposable": resultats_nets.get("net_imposable"),
        "exoneration_ir_apprenti": exoneration_ir_apprenti,
        "impot_prelevement_a_la_source": {
            "base": base_pas,
            # Le taux appliqué par le moteur, pas celui de la fiche : quand aucun
            # taux personnalisé n'est connu, c'est la grille du mois qui a servi,
            # et le bulletin doit afficher le taux dont vient le montant.
            "taux": resultats_nets.get("taux_pas_applique", 0.0),
            "montant": resultats_nets.get("montant_impot_pas"),
            # La grille par défaut a-t-elle servi ? La DSN la déclare comme telle
            # (S21.G00.50.007). « Non » s'écrit aussi : sans la marque, la DSN
            # prend le bulletin pour un ancien et juge sur la date du taux.
            **(
                {"grille": bool(resultats_nets["pas_a_la_grille"])}
                if resultats_nets.get("pas_a_la_grille") is not None
                else {}
            ),
            # Corrigé à la main : la correction et le taux que Martine avait appliqué.
            **(resultats_nets.get("correction_impot") or {}),
        },
        "montant_net_hs_exonerees": resultats_nets.get("montant_net_hs_exonerees", 0.0),
        "remboursement_transport": resultats_nets.get("remboursement_transport"),
        "indemnite_transport_fixe": resultats_nets.get("indemnite_transport_fixe"),
        "acompte_verse": resultats_nets.get(
            "acompte_verse", 0.0
        ),  # Montant des avances déduites
    }
    # Avantages en nature entrés au brut puis retirés du net à payer : la clé
    # n'est posée que s'il y en a, les autres bulletins gardent leur forme.
    avantages_en_nature = float(resultats_nets.get("avantages_en_nature") or 0.0)
    if avantages_en_nature:
        synthese_net["avantages_en_nature"] = avantages_en_nature
    # De même pour les titres-restaurant : retirés du net, ils doivent se lire.
    titres_restaurant = float(resultats_nets.get("titres_restaurant") or 0.0)
    if titres_restaurant:
        synthese_net["titres_restaurant"] = titres_restaurant
    # Stagiaire : gratification exonérée d'impôt dans la limite du SMIC annuel
    # (CGI art. 81 bis). Clé posée pour le seul stagiaire : le bulletin d'un
    # salarié garde exactement sa forme.
    if getattr(contexte, "is_stagiaire", False):
        synthese_net["exoneration_ir_stagiaire"] = base_pas_reduite
    if resultats_maintien:
        synthese_net["ijss_subrogees"] = (
            resultats_maintien.get("ijss", {}).get("ijss_theorique", 0.0) or 0.0
        )
        synthese_net["maintien_employeur"] = (
            resultats_maintien.get("maintien", {}).get("maintien_verse", 0.0) or 0.0
        )
        synthese_net["complement_employeur"] = (
            resultats_maintien.get("maintien", {}).get("complement_employeur", 0.0)
            or 0.0
        )
        synthese_net["alertes_maintien"] = alertes_maintien_du_bulletin(resultats_maintien)
        synthese_net["subrogation_active"] = resultats_maintien.get(
            "subrogation_active", False
        )
        ijss_block = resultats_maintien.get("ijss", {}) or {}
        if ijss_block.get("ijss_brut_override"):
            synthese_net["ijss_source"] = "cpam_validated"
            synthese_net["ijss_brut"] = float(ijss_block.get("ijss_theorique") or 0)
        elif synthese_net.get("subrogation_active"):
            synthese_net["ijss_source"] = "theorique"
            synthese_net["ijss_brut"] = float(
                ijss_block.get("ijss_theorique") or synthese_net.get("ijss_subrogees") or 0
            )
        if synthese_net.get("ijss_brut"):
            from app.modules.payroll.engine.ijss_bulletin import compute_ijss_csg_lines

            _, csg_total, net_ijss = compute_ijss_csg_lines(
                float(synthese_net["ijss_brut"]),
                (getattr(contexte, "baremes", None) or {}).get("maladie"),
                annee=annee,
                maternite=bool(
                    (resultats_maintien.get("qualification") or {}).get("est_maternite")
                ),
            )
            synthese_net["ijss_csg_total"] = csg_total
            synthese_net["ijss_net"] = net_ijss

    # Toutes en dict avant les contrôles et la lecture finale (texte nu = génération tombée).
    contexte.alertes_baremes = normaliser_alertes_du_bulletin(
        getattr(contexte, "alertes_baremes", None)
    )
    from app.modules.payroll.engine.controles_convention import (
        controle_alternant_au_smic_d_avant,
        controle_convention_collective,
        controle_forfait_jours_syntec,
        controle_heures_complementaires,
        controle_net_superieur_brut,
        controle_premier_mai_travaille,
        controle_prime_anciennete,
        controle_rachat_de_jours,
        controle_salaire_apprenti,
        controle_taux_sous_smic,
    )

    for alerte_cc in controle_convention_collective(contexte, salaire_brut):
        contexte.alertes_baremes.append(alerte_cc)
    for alerte_legere in (
        *controle_salaire_apprenti(contexte, salaire_brut),
        *controle_alternant_au_smic_d_avant(contexte, _salaire_base_mensuel_en_vigueur(contexte)),
        *controle_heures_complementaires(contexte),
        *controle_forfait_jours_syntec(contexte, salaire_brut),
        *controle_premier_mai_travaille(contexte, annee),
        *controle_rachat_de_jours(details_brut),
        *controle_taux_sous_smic(contexte, details_brut),
    ):
        contexte.alertes_baremes.append(alerte_legere)

    existing_codes = {
        str(a.get("code"))
        for a in contexte.alertes_baremes
        if isinstance(a, dict) and a.get("code")
    }
    for alerte_pa in controle_prime_anciennete(contexte):
        if alerte_pa.get("code") not in existing_codes:
            contexte.alertes_baremes.append(alerte_pa)
            existing_codes.add(str(alerte_pa.get("code")))

    net_a_payer_val = resultats_nets.get("net_a_payer")
    if net_a_payer_val is not None:
        # Une participation/intéressement numéraire augmente légitimement le net
        # sans entrer dans le salaire_brut. Le contrôle doit comparer au brut
        # total versé, sinon il produit un faux positif (ex. MBC mai 2026).
        participation_resultats = _participation_numeraire_depuis_resultats(
            resultats_nets
        )
        brut_reference_net = salaire_brut + (
            participation_resultats
            if participation_resultats
            else _participation_brut_numeraire(details_brut)
        )
        # Les frais professionnels hors brut sont transportés comme une
        # correction nette négative d'acompte (ex. indemnité de déplacement).
        brut_reference_net += max(
            0.0, -float(resultats_nets.get("acompte_verse") or 0)
        )
        brut_reference_net += sum(
            max(0.0, float(prime.get("montant") or 0))
            for prime in primes_non_soumises
            if isinstance(prime, dict)
        )
        brut_reference_net += sum(
            max(0.0, float(prime.get("montant") or 0))
            for prime in primes_soumises_impot or []
            if isinstance(prime, dict)
        )
        for alerte_net in controle_net_superieur_brut(
            brut_reference_net, float(net_a_payer_val)
        ):
            contexte.alertes_baremes.append(alerte_net)

    alertes_baremes = contexte.alertes_baremes
    donnees_non_officielles = any(
        a.get("donnee_non_officielle") for a in alertes_baremes
    )

    date_debut_periode = getattr(contexte, "date_debut_periode", None)
    date_fin_periode = getattr(contexte, "date_fin_periode", None)
    date_debut_variables = getattr(contexte, "date_debut_variables", None)
    date_fin_variables = getattr(contexte, "date_fin_variables", None)

    solde_conges = build_solde_conges_pied_de_page(
        _extraire_employee_id(contexte), annee, mois, date_fin_variables
    )
    recuperation = getattr(contexte, "recuperation_du_mois", None)
    if isinstance(recuperation, dict) and isinstance(solde_conges, dict):
        # Heures de récupération (C. trav. D3171-11) : posé seulement quand la
        # société met ses heures sup au compteur. Sans compteurs de congés (mois
        # antérieur à une reprise), le bulletin n'en imprime aucun.
        solde_conges = {**solde_conges, "recuperation": recuperation}
    cet_du_mois = getattr(contexte, "cet_du_mois", None)
    if isinstance(cet_du_mois, dict) and isinstance(solde_conges, dict):
        # Accord CET de Mont Blanc : l'état du compte figure sur le bulletin.
        solde_conges = {**solde_conges, "cet": cet_du_mois}
    bulletin_de_sortie = _est_bulletin_de_sortie(contexte, annee, mois)
    fin_variables_societe = getattr(contexte, "date_fin_variables_societe", None)
    alertes_baremes.extend(
        alertes_des_compteurs_de_conges(solde_conges, bulletin_de_sortie=bulletin_de_sortie)
    )
    alerte_report_conges = alerte_report_conges_apres_arret(
        getattr(contexte, "arret_du_mois", None), solde_conges, annee, mois
    )
    if alerte_report_conges:
        alertes_baremes.append(alerte_report_conges)
    if bulletin_de_sortie:
        from app.modules.payroll.engine.alertes_de_sortie import alertes_de_sortie

        alertes_baremes.extend(
            alertes_de_sortie(
                _extraire_employee_id(contexte),
                None,
                solde_conges,
                details_brut,
                iccp_du_dossier=iccp_du_dossier,
            )
        )
        solde_conges, alerte_solde = solder_les_conges_au_depart(
            solde_conges,
            detail_indemnite_cp_fin_contrat(contexte),
            iccp_versee=iccp_du_dossier or _iccp_du_brut(details_brut) > 0,
        )
        if alerte_solde:
            alertes_baremes.append(alerte_solde)
    # CP-MAINT : l'écart du mois au bulletin ; le reste dû des périodes closes
    # chaque mois, celui de la période en cours à sa fin ou à la sortie. Lus sur
    # les bulletins : un retour au défaut ne les efface pas.
    bloc_valorisation, alertes_valorisation = bloc_et_alerte_du_bulletin(
        contexte,
        details_brut,
        annee,
        mois,
        sortie=bool(bulletin_de_sortie),
        detail_fin_contrat=detail_indemnite_cp_fin_contrat(contexte),
    )
    alertes_baremes.extend(alertes_valorisation)
    sortie_du_bulletin = date_de_sortie_du_bulletin(
        contexte, annee, mois, bulletin_de_sortie
    )
    if sortie_du_bulletin is not None:
        date_fin_periode = sortie_du_bulletin

    bulletin = {
        # Lu par la remise au salarié : le bulletin de sortie est remis dès sa
        # validation, avec le solde de tout compte (payslips/domain/mise_a_disposition.py).
        "bulletin_de_sortie": bulletin_de_sortie,
        "en_tete": {
            "periode": periode_formatee,
            "annee": annee,
            "mois": mois,
            # Bornes réelles de la période de paie (arrêté glissant) : le
            # bandeau « Du … Au … » les préfère au mois civil quand elles
            # sont présentes.
            "date_debut_periode": (
                date_debut_periode.isoformat() if date_debut_periode else None
            ),
            "date_fin_periode": (
                date_fin_periode.isoformat() if date_fin_periode else None
            ),
            # Fenêtre des heures sup et des paniers, affichée sous le bandeau
            # quand elle diffère du mois civil.
            "date_debut_variables": (
                date_debut_variables.isoformat() if date_debut_variables else None
            ),
            "date_fin_variables": (
                date_fin_variables.isoformat() if date_fin_variables else None
            ),
            # Bulletin de sortie : le dernier jour du contrat, qui borne la
            # période imprimée (R3243-1 5°).
            **(
                {"date_sortie": sortie_du_bulletin.isoformat()}
                if sortie_du_bulletin is not None
                else {}
            ),
            # Seulement au mois de sortie, quand la fenêtre a été prolongée.
            **(
                {"date_fin_variables_societe": str(fin_variables_societe)[:10]}
                if fin_variables_societe
                else {}
            ),
            "date_paiement": _calculer_date_paiement(contexte, annee, mois),
            "entreprise": {
                "raison_sociale": contexte.entreprise.get("identification", {}).get(
                    "raison_sociale"
                ),
                "siret": contexte.entreprise.get("identification", {}).get("siret"),
                "adresse": contexte.entreprise.get("identification", {}).get("adresse"),
                "naf_ape": _extraire_naf_ape(contexte.entreprise),
            },
            "salarie": {
                "nom_complet": f"{contexte.contrat.get('salarie', {}).get('prenom')} {contexte.contrat.get('salarie', {}).get('nom')}",
                "nom": contexte.contrat.get("salarie", {}).get("nom"),
                "prenom": contexte.contrat.get("salarie", {}).get("prenom"),
                "sexe": contexte.contrat.get("salarie", {}).get("sexe"),
                "matricule": contexte.contrat.get("salarie", {}).get("matricule"),
                "adresse": contexte.contrat.get("salarie", {}).get("adresse"),
                "mode_paiement": contexte.contrat.get("salarie", {}).get(
                    "mode_paiement"
                ),
                "nir": contexte.contrat.get("salarie", {}).get("nir"),
                "emploi": contexte.contrat.get("contrat", {}).get("emploi"),
                "statut": contexte.statut_salarie,
                "type_contrat": contexte.type_contrat,
                "is_alternant": contexte.is_alternant,
                "date_entree": contexte.contrat.get("contrat", {}).get("date_entree"),
                # Repoussée de la moitié d'un congé parental à temps plein
                # (L1225-54) ; inchangée sans congé parental.
                "date_anciennete": decaler_selon_le_contrat(
                    contexte.contrat.get("contrat", {}).get("seniority_reference_date")
                    or contexte.contrat.get("contrat", {}).get("date_entree"),
                    contexte.contrat,
                ),
                "classification": _formater_classification(contexte.contrat),
                "classification_brute": contexte.contrat.get("remuneration", {}).get(
                    "classification_conventionnelle"
                ),
                "convention_collective": _formater_convention_collective(
                    contexte.contrat
                ),
            },
        },
        "details_conges": lignes_conges,
        "details_absences": lignes_absences,
        "details_maintien": lignes_maintien,
        "bloc_maintien": resultats_maintien or {},
        "calcul_du_brut": autres_lignes_brut,
        "arbitrage_conges": texte_arbitrage,
        # Option société « compensation des heures entre semaines » : détail
        # (semaines, écarts, nets) et mention, quand elle a joué.
        "compensation_semaines": _compensation_semaines_du_bulletin(contexte),
        # Indemnité de CP de fin de contrat : le calcul par période et sa mention.
        "indemnite_cp_fin_contrat": detail_indemnite_cp_fin_contrat(contexte),
        "salaire_brut": salaire_brut,
        "parametres": {
            "smic_horaire": contexte.smic_horaire,
            # Plafond de la période, proratisé comme le calcul l'a fait : le
            # bulletin affichait le plafond plein même quand une absence non
            # rémunérée l'avait réduit (salarié 068 janvier 2026 : 4 005,00 imprimé
            # pour 3 875,81 appliqués, là où le cabinet imprime le proratisé).
            "pss_mensuel": _pss_de_la_periode(contexte),
            # Le plafond plein du barème : la DSN déclare les jours du plafond
            # (S21.G00.53 unité 40) au ratio des deux.
            "pss_mensuel_plein": float(
                (contexte.baremes.get("pss", {}) or {}).get("mensuel", 0.0) or 0.0
            ),
            # Salaire de base mensuel en vigueur à la fin du mois : le rappel
            # de salaire s'en sert pour savoir à quel taux ce mois a été payé.
            "salaire_base_mensuel": _salaire_base_mensuel_en_vigueur(contexte),
            **_rappel_par_mois_du_bulletin(contexte),
        },
        "structure_cotisations": {
            "bloc_principales": bloc_principales,
            "bloc_allegements": bloc_allegements,
            "bloc_autres_contributions": {
                "lignes": bloc_autres_contributions,
                "total": round(total_autres_contributions, 2),
            },
            "total_avant_csg_crds": {
                "libelle": "Total des retenues (avant CSG/CRDS non déductible)",
                "montant_salarial": round(total_retenues_avant_csg_nd, 2),
                "montant_patronal": round(total_patronal_avant_csg_nd, 2),
            },
            "bloc_csg_non_deductible": bloc_csg_non_deductible,
            "total_salarial": round(total_cotisations_salariales, 2),
            "total_patronal": round(total_cotisations_patronales, 2),
        },
        "cotisations_officielles": cotisations_officielles,
        "total_exonerations": total_exonerations,
        "synthese_net": synthese_net,
        "primes_non_soumises": primes_non_soumises,
        "revenus_hors_brut_imposables": list(primes_soumises_impot or []),
        "participations": resultats_nets.get("participations") or [],
        "net_a_payer": resultats_nets.get("net_a_payer"),
        "pied_de_page": {
            "cout_total_employeur": _calculer_cout_total_employeur(
                salaire_brut,
                total_cotisations_patronales,
                primes_non_soumises,
                autres_lignes_brut,
                primes_soumises_impot,
            ),
            "total_exonerations": total_exonerations,
            "total_allegements_patronaux": allegements_patronaux,
            "solde_conges": solde_conges,
            "mentions_legales": {
                "conservation": "Ce bulletin de paie doit être conservé sans limitation de durée.",
                "information": "Pour en savoir plus : www.service-public.fr",
            },
            "cumuls_annuels": {
                "_commentaire": "Ces valeurs seraient calculées sur la base des bulletins précédents.",
                "brut_cumule": 0.0,
                "net_imposable_cumule": 0.0,
                "heures_supplementaires_cumulees": 0,
            },
        },
        "alertes_baremes": alertes_baremes,
        "donnees_non_officielles": donnees_non_officielles,
    }
    # Heures sup déclarées depuis le bulletin : posée seulement quand il y en a,
    # pour que les autres bulletins restent identiques au centime et à la clé.
    declarees = getattr(contexte, "heures_sup_declarees", None)
    if isinstance(declarees, dict):
        bulletin["heures_sup_declarees"] = dict(declarees)
    hc_declarees = getattr(contexte, "heures_complementaires_declarees", None)
    if isinstance(hc_declarees, dict):
        bulletin["heures_complementaires_declarees"] = dict(hc_declarees)
    if bloc_valorisation is not None:
        bulletin["valorisation_conges"] = bloc_valorisation
    poser_explications(
        bulletin,
        evenements=getattr(contexte, "evenements_paie", None),
        duree_hebdo=getattr(contexte, "duree_hebdo_contrat", None),
        reduction_deja=reduction_deja_pour_explication(
            mois, getattr(contexte, "cumuls", None)
        ),
        smic_reference_horaire=smic_de_reference_pour_explication(
            contexte, getattr(contexte, "year", None)
        ),
        depart_reduction=depart_reduction_pour_explication(
            mois, getattr(contexte, "cumuls", None)
        ),
    )
    # CP-MAINT : l'écart gardé du mois, lisible à l'onglet « Détail ».
    expliquer_l_ecart(bulletin.get("details_conges") or [], bloc_valorisation)
    log_payroll_debug(logger, 'INFO: Bulletin de paie final assemblé.')
    return bulletin


NOTE_REGIME_NON_CALCULE = (
    "Régime social non calculé (limites d'exonération, CSG/CRDS au-delà du minimum, "
    "contribution patronale) : recalculez les indemnités du départ, puis ce bulletin."
)


def _ligne_indemnite_de_rupture(
    bloc: Any, champ: str, libelle: str, description: str
) -> Optional[Dict[str, Any]]:
    """La part d'une indemnité de rupture versée après cotisations."""
    if not isinstance(bloc, dict):
        return None
    montant = float(bloc.get(champ, 0) or 0)
    if montant <= 0:
        return None
    regime = bloc.get("regime_social")
    if isinstance(regime, dict):
        apres_cotisations = float(regime.get("exoneree_cotisations") or 0)
        note = str(regime.get("mention") or "")
    else:
        apres_cotisations = montant
        note = NOTE_REGIME_NON_CALCULE
    if apres_cotisations <= 0:
        return None
    ligne = {
        # Indemnité conventionnelle versée : son libellé, et sa part légale
        # pour la DSN (007 légale, 021 conventionnelle supplémentaire).
        "libelle": str(bloc.get("libelle_bulletin") or libelle),
        "description": bloc.get("description", description),
        "calcul": bloc.get("calcul", ""),
        "montant": round(apres_cotisations, 2),
        "nature": "exoneree",
        "note": note,
    }
    if bloc.get("base_calcul") == "Conventionnelle" and bloc.get("montant_legal") is not None:
        ligne["part_legale"] = round(float(bloc.get("montant_legal") or 0.0), 2)
    return ligne


def creer_bulletin_sortie(
    contexte: ContextePaie,
    salaire_brut: float,
    details_brut: List[Dict[str, Any]],
    lignes_cotisations: List[Dict[str, Any]],
    resultats_nets: Dict[str, float],
    primes_non_soumises: List[Dict[str, Any]],
    indemnites_sortie: Dict[str, Any],
    annee: int,
    mois: int,
    resultats_maintien: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Assemble un bulletin de paie de sortie incluant les indemnités de fin de contrat.

    Les indemnités de sortie sont ajoutées après le salaire brut, avec distinction entre:
    - Indemnités soumises à cotisations (préavis, congés payés)
    - Indemnités exonérées (licenciement, rupture conventionnelle)

    Args:
        contexte: Contexte de paie
        salaire_brut: Salaire brut du mois
        details_brut: Lignes de détail du brut
        lignes_cotisations: Lignes de cotisations sociales
        resultats_nets: Calculs des nets
        primes_non_soumises: Primes non soumises
        indemnites_sortie: Dictionnaire contenant les indemnités calculées
        annee: Année du bulletin
        mois: Mois du bulletin

    Returns:
        Dict contenant le bulletin complet avec indemnités de sortie
    """
    log_payroll_debug(logger, 'INFO: Assemblage du bulletin de sortie avec indemnités...')

    # Commencer par créer un bulletin normal
    bulletin_base = creer_bulletin_final(
        contexte,
        salaire_brut,
        details_brut,
        lignes_cotisations,
        resultats_nets,
        primes_non_soumises,
        annee,
        mois,
        resultats_maintien=resultats_maintien,
        iccp_du_dossier=float((indemnites_sortie.get("indemnite_conges") or {}).get("montant") or 0) > 0,
    )

    # Préparer les lignes d'indemnités de sortie
    lignes_indemnites_soumises = []
    lignes_indemnites_exonerees = []

    # Indemnité de préavis (soumise à cotisations)
    if indemnites_sortie.get("indemnite_preavis"):
        ind_preavis = indemnites_sortie["indemnite_preavis"]
        if ind_preavis.get("montant", 0) > 0:
            lignes_indemnites_soumises.append(
                {
                    "libelle": ind_preavis.get("libelle_bulletin") or "Indemnité compensatrice de préavis",
                    "description": ind_preavis.get("description", ""),
                    "calcul": ind_preavis.get("calcul", ""),
                    "gain": round(ind_preavis["montant"], 2),
                    "nature": "soumise",
                }
            )

    # Indemnité de congés payés (soumise à cotisations). Quand le bulletin l'a
    # calculée lui-même (règle par période, `detail_iccp_fin_contrat`), c'est
    # son montant qui est versé : l'estimation du dossier n'est plus qu'une
    # estimation, ni montant ni phrase ne doivent en venir.
    detail_du_bulletin = detail_indemnite_cp_fin_contrat(contexte)
    if indemnites_sortie.get("indemnite_conges"):
        ind_conges = indemnites_sortie["indemnite_conges"]
        if detail_du_bulletin is not None:
            montant_conges = _iccp_du_brut(details_brut)
            calcul_conges = detail_du_bulletin.get("mention") or ""
        else:
            montant_conges = float(ind_conges.get("montant", 0) or 0)
            calcul_conges = ind_conges.get("calcul", "")
        if montant_conges > 0:
            lignes_indemnites_soumises.append(
                {
                    "libelle": "Indemnité compensatrice de congés payés",
                    "description": ind_conges.get("description", ""),
                    "calcul": calcul_conges,
                    "gain": round(montant_conges, 2),
                    "nature": "soumise",
                }
            )

    # Indemnités de licenciement et de rupture conventionnelle : la part exclue
    # des cotisations s'ajoute au net après cotisations ; la part qui dépasse les
    # limites est déjà au brut, et la CSG/CRDS au-delà du minimum comme la
    # contribution patronale sont dans les cotisations
    # (engine/regime_indemnites_rupture, BOSS « Indemnités de rupture »).
    for cle, champ, libelle, description in (
        (
            "indemnite_licenciement",
            "montant",
            "Indemnité légale de licenciement",
            "Article L1234-9 du Code du travail",
        ),
        (
            "indemnite_rupture_conventionnelle",
            "montant_negocie",
            "Indemnité de rupture conventionnelle",
            "Indemnité négociée",
        ),
        (
            "indemnite_mise_retraite",
            "montant",
            "Indemnité de mise à la retraite",
            "Article L1237-7 du Code du travail",
        ),
    ):
        ligne = _ligne_indemnite_de_rupture(
            indemnites_sortie.get(cle), champ, libelle, description
        )
        if ligne is not None:
            lignes_indemnites_exonerees.append(ligne)

    # Calculer les totaux des indemnités
    total_indemnites_soumises = sum(
        ligne["gain"] for ligne in lignes_indemnites_soumises
    )
    total_indemnites_exonerees = sum(
        ligne["montant"] for ligne in lignes_indemnites_exonerees
    )

    # Les indemnités soumises (préavis, congés payés) sont DÉJÀ dans le brut :
    # le moteur les y porte pour qu'elles soient cotisées et imposées (cf.
    # engine.indemnites_sortie_brut). Les ajouter ici une seconde fois, après
    # les cotisations, donnait un net supérieur au brut (salarié 086, juillet 2026).
    for ligne in lignes_indemnites_soumises:
        ligne["integree_au_brut"] = True
    brut_total_avec_indemnites = salaire_brut

    # Seules les indemnités exonérées s'ajoutent après cotisations.
    net_a_payer_final = resultats_nets.get("net_a_payer", 0) + total_indemnites_exonerees

    # Ajouter les sections d'indemnités au bulletin
    bulletin_base["indemnites_sortie"] = {
        "lignes_soumises": lignes_indemnites_soumises,
        "lignes_exonerees": lignes_indemnites_exonerees,
        "total_soumises": round(total_indemnites_soumises, 2),
        "total_exonerees": round(total_indemnites_exonerees, 2),
        "total_general": round(
            total_indemnites_soumises + total_indemnites_exonerees, 2
        ),
    }

    # Mettre à jour les totaux du bulletin
    bulletin_base["salaire_brut_avec_indemnites_soumises"] = round(
        brut_total_avec_indemnites, 2
    )
    bulletin_base["net_a_payer"] = round(net_a_payer_final, 2)
    bulletin_base["is_bulletin_sortie"] = True

    # Montant net social : « les indemnités de rupture de toute nature », quel
    # que soit leur assujettissement (BOSS, Montant net social, II, A, 1 et
    # question 20). La part versée après cotisations s'y ajoute ; sa CSG/CRDS
    # au-delà du minimum est déjà dans les cotisations salariales déduites.
    synthese = bulletin_base.get("synthese_net")
    if total_indemnites_exonerees and isinstance(synthese, dict):
        for cle in ("montant_net_social", "net_social_avant_impot"):
            if synthese.get(cle) is not None:
                synthese[cle] = round(float(synthese[cle]) + total_indemnites_exonerees, 2)

    # La phrase d'arbitrage du dossier ne s'écrit que si c'est le dossier qui a
    # été versé (repli sans compteurs de congés). Sinon le bulletin porte sa
    # propre mention par période (`indemnite_cp_fin_contrat`) : la phrase du
    # dossier contredisait la ligne versée (2 337,29 annoncés, 2 867,77 payés).
    ind_conges = indemnites_sortie.get("indemnite_conges") or {}
    details_iccp = (ind_conges.get("details") or {}) if detail_du_bulletin is None else {}
    if details_iccp:
        maintien = details_iccp.get("indemnite_maintien", 0) or 0
        dixieme = details_iccp.get("indemnite_dixieme", 0) or 0
        montant = ind_conges.get("montant", 0) or 0
        methode = details_iccp.get("methode_retenue", "maintien")
        if methode == "par_periode":
            # Estimation du dossier faite par période : sa mention dit ce qui
            # a été versé, période par période.
            bulletin_base["arbitrage_conges"] = details_iccp.get("mention") or None
        elif methode == "dixieme":
            bulletin_base["arbitrage_conges"] = (
                f"L'indemnité compensatrice de congés payés a été calculée selon la "
                f"règle du 1/10e ({_euros_fr(montant)}), plus favorable que le maintien "
                f"de salaire ({_euros_fr(maintien)})."
            )
        elif methode in ("dixieme_global", "l1243_8"):
            # « l1243_8 » : dossiers calculés avant le 11/10/2026.
            bulletin_base["arbitrage_conges"] = (
                f"L'indemnité compensatrice de congés payés (CDD) retenue : "
                f"{_euros_fr(montant)} (règle des 10 % de la rémunération totale du contrat)."
            )
        elif dixieme <= 0:
            # Rémunération de référence inconnue : aucune comparaison n'a eu lieu.
            bulletin_base["arbitrage_conges"] = (
                f"L'indemnité compensatrice de congés payés a été calculée selon le "
                f"maintien de salaire ({_euros_fr(montant)}). {DIXIEME_NON_COMPARABLE}"
            )
        else:
            bulletin_base["arbitrage_conges"] = (
                f"L'indemnité compensatrice de congés payés a été calculée selon le "
                f"maintien de salaire ({_euros_fr(montant)}), plus favorable que la "
                f"règle du 1/10e ({_euros_fr(dixieme)})."
            )

    # Ajouter une note explicative : la limite d'exonération n'est écrite que
    # quand le dossier l'a calculée.
    # Le reçu pour solde de tout compte est un document distinct, qui fait
    # l'inventaire des sommes versées à la rupture (C. trav. L1234-20, lu le
    # 10/11/2026) : ce bulletin n'en est pas un.
    note = (
        "Bulletin de sortie (dernier bulletin de paie) - "
        "Ce bulletin inclut les indemnités de fin de contrat."
    )
    for ligne in lignes_indemnites_exonerees:
        note += f" {ligne['libelle']} : {ligne['note']}"
    bulletin_base["note_sortie"] = note

    # Recalculer le coût total employeur
    total_primes_non_soumises = sum(
        p.get("montant", 0.0) or 0.0 for p in primes_non_soumises
    )
    total_cotisations_patronales = sum(
        row.get("montant_patronal", 0.0) or 0.0 for row in lignes_cotisations
    )

    bulletin_base["pied_de_page"]["cout_total_employeur"] = round(
        brut_total_avec_indemnites
        + total_cotisations_patronales
        + total_primes_non_soumises
        + total_indemnites_exonerees,
        2,
    )

    log_payroll_debug(logger, f'INFO: Bulletin de sortie assemblé - Indemnités totales: {round(total_indemnites_soumises + total_indemnites_exonerees, 2)} €')

    bulletin_base["bulletin_de_sortie"] = True
    return bulletin_base
