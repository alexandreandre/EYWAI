"""
Règles métier pures du domaine saisies et avances.

Aucune dépendance : pas de FastAPI, pas de DB, pas de services externes.
Comportement identique à services.saisies_avances_calculator pour les calculs purs.
"""

from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Literal, Tuple

from app.modules.payroll.domain.report_nap_negatif import (
    CLE_BULLETIN as CLE_REPORTS_NAP_NEGATIF,
)

AdvanceType = Literal["avance_salaire", "acompte_salaire", "acompte_prime"]


# Constantes métier (alignées domain/enums.py et legacy)
MAX_ADVANCE_DAYS = 10
MAX_ADVANCE_NET_RATIO = Decimal("0.5")  # Plafond : 50 % du salaire net de référence

_CENTIME = Decimal("0.01")


def _centimes(valeur: Decimal) -> Decimal:
    return valeur.quantize(_CENTIME, rounding=ROUND_HALF_UP)


def _fraction(texte: Any) -> Decimal:
    """« 1/20 », « 2/3 », « 1 » ou 0.05 : la fraction saisissable d'une tranche."""
    brut = str(texte).strip()
    if "/" in brut:
        numerateur, denominateur = brut.split("/", 1)
        return Decimal(numerateur.strip()) / Decimal(denominateur.strip())
    return Decimal(brut)


def resoudre_bareme_quotite(
    config: Dict[str, Any] | None, annee: int, mois: int
) -> Tuple[Dict[str, Any] | None, List[str]]:
    """Le barème de la quotité saisissable pour le bulletin, et ce qu'il faut en dire.

    `config` est la ligne `payroll_config.quotite_saisissable` : un barème par
    année (`par_annee`, tranches annuelles et majoration par personne à charge,
    R3252-2 et R3252-3 du Code du travail) et l'historique du solde laissé au
    salarié (`solde_insaisissable`, le RSA d'une personne seule, revalorisé
    chaque 1er avril). Une année nouvelle s'y ajoute sans toucher au code.

    Sans barème pour l'année du bulletin, le plus récent des années d'avant sert,
    et le message le dit. Sans aucun barème : (None, [message]).
    """
    par_annee = (config or {}).get("par_annee") or {}
    annees = sorted(int(a) for a in par_annee if str(a).isdigit())
    if not annees:
        return None, [
            "Barème de la quotité saisissable absent (payroll_config, clé "
            "quotite_saisissable) : aucune saisie sur salaire n'est retenue sur ce "
            "bulletin. Contactez le support."
        ]
    messages: List[str] = []
    anterieures = [a for a in annees if a <= annee]
    retenue = anterieures[-1] if anterieures else annees[0]
    if retenue != annee:
        messages.append(
            f"Barème de la quotité saisissable {annee} non chargé : celui de "
            f"{retenue} est appliqué. Vérifiez la retenue avant de valider."
        )
    bloc = par_annee.get(str(retenue)) or par_annee.get(retenue) or {}
    jour = date(annee, mois, 1)
    solde = None
    for palier in sorted(
        (config or {}).get("solde_insaisissable") or [],
        key=lambda p: str(p.get("date_debut") or ""),
    ):
        debut = _jour(palier.get("date_debut"))
        if debut is not None and debut <= jour:
            solde = Decimal(str(palier.get("montant_mensuel")))
    if solde is None:
        return None, messages + [
            "Solde insaisissable (RSA d'une personne seule) introuvable pour ce mois "
            "dans le barème de la quotité saisissable : aucune saisie sur salaire "
            "n'est retenue sur ce bulletin. Contactez le support."
        ]
    return (
        {
            "annee": retenue,
            "tranches": [
                (
                    None
                    if t.get("jusqu_a_annuel") is None
                    else Decimal(str(t["jusqu_a_annuel"])),
                    _fraction(t.get("fraction")),
                )
                for t in bloc.get("tranches") or []
            ],
            "majoration_annuelle": Decimal(
                str(bloc.get("majoration_annuelle_par_personne_a_charge") or 0)
            ),
            "solde_insaisissable": solde,
        },
        messages,
    )


def calculate_seizable_amount(
    base: Decimal, dependents_count: int, bareme: Dict[str, Any]
) -> Decimal:
    """Quotité saisissable du mois, au barème légal (L3252-2, R3252-2, R3252-3).

    Chaque seuil annuel est relevé de la majoration par personne à charge, puis
    ramené au mois ; chaque tranche est prise à sa fraction et arrondie au
    centime, comme le simulateur justice.fr. Le salarié garde toujours le solde
    insaisissable (RSA d'une personne seule) : rien n'est saisissable en dessous.
    """
    if base <= 0:
        return Decimal("0")
    personnes = max(0, int(dependents_count or 0))
    majoration = bareme["majoration_annuelle"] * personnes
    total = Decimal("0")
    bas = Decimal("0")
    for plafond_annuel, fraction in bareme["tranches"]:
        haut = None if plafond_annuel is None else (plafond_annuel + majoration) / 12
        if base <= bas:
            break
        part = (base if haut is None else min(base, haut)) - bas
        total += _centimes(part * fraction)
        if haut is None:
            break
        bas = haut
    plafond = max(Decimal("0"), base - bareme["solde_insaisissable"])
    return _centimes(max(Decimal("0"), min(total, plafond)))


_MOTS_FRAIS = (
    "frais",
    "rembours",
    "panier",
    "repas",
    "transport",
    "trajet",
    "kilom",
    "déplacement",
    "deplacement",
)


def _est_un_remboursement_de_frais(prime: Dict[str, Any]) -> bool:
    # Marquée par le générateur : note de frais, panier, déplacement forfaitaire.
    if prime.get("frais_professionnels"):
        return True
    prime_id = str(prime.get("prime_id") or "")
    if prime_id.startswith("remb_"):
        return True
    texte = f"{prime_id} {prime.get('libelle') or ''}".lower()
    return any(mot in texte for mot in _MOTS_FRAIS)


def _participation_au_net(bulletin: Dict[str, Any]) -> Decimal:
    """Ce que la participation et l'intéressement ajoutent au net à payer du mois.

    Part versée (hors plan d'épargne), nette de sa CSG/CRDS, moins l'acompte
    déjà versé, qu'il soit porté sur la participation ou en retenue « Acompte
    sur participation » : le même calcul que le moteur
    (`calcul_net._participation_aggregats`).
    """

    def _d(valeur: Any) -> Decimal:
        try:
            return Decimal(str(valeur or 0))
        except Exception:  # noqa: BLE001 — une valeur illisible ne compte pas
            return Decimal("0")

    total = Decimal("0")
    for p in bulletin.get("participations") or []:
        if not isinstance(p, dict):
            continue
        brut = _d(p.get("brut"))
        versee = max(Decimal("0"), brut - _d(p.get("part_pee")))
        csg = _d(p.get("csg_total")) if p.get("csg_total") is not None else (
            _d(p.get("csg_deductible")) + _d(p.get("csg_non_deductible"))
        )
        csg_versee = csg * versee / brut if brut > 0 else Decimal("0")
        total += versee - csg_versee - _d(p.get("acompte"))
    for prime in bulletin.get("primes_non_soumises") or []:
        if not isinstance(prime, dict):
            continue
        libelle = str(prime.get("libelle") or "").lower()
        montant = _d(prime.get("montant"))
        if montant < 0 and "acompte" in libelle and (
            "participation" in libelle or "intéressement" in libelle or "interessement" in libelle
        ):
            total += montant
    return total


def composition_base_saisissable(
    bulletin: Dict[str, Any],
) -> Tuple[Decimal, List[Tuple[str, Decimal]]]:
    """Le net à payer avant retenues, et ce qui s'y ajoute ou s'en retire pour
    faire la base saisissable (L3252-3 du Code du travail) : chaque élément
    nommé, avec son signe. Voir `base_saisissable`."""
    synthese = bulletin.get("synthese_net") or {}

    def _d(valeur: Any) -> Decimal:
        try:
            return Decimal(str(valeur or 0))
        except Exception:  # noqa: BLE001 — une valeur illisible ne compte pas
            return Decimal("0")

    net = _centimes(_d(bulletin.get("net_a_payer")))
    elements: List[Tuple[str, Decimal]] = []
    acompte = _d(synthese.get("acompte_verse"))
    # Le report d'un net négatif est retenu par le moteur comme un acompte :
    # il est nommé à part.
    reports = sum(
        (
            max(Decimal("0"), _d(r.get("montant")))
            for r in bulletin.get(CLE_REPORTS_NAP_NEGATIF) or []
            if isinstance(r, dict)
        ),
        Decimal("0"),
    )
    if reports > 0:
        elements.append(("report de net négatif retenu", reports))
        acompte -= reports
    if acompte > 0:
        # Acompte versé et autres retenues portées sur le net : déjà du salaire.
        elements.append(("acomptes et retenues sur le net", acompte))
    elif acompte < 0:
        # Un ajout sur le net porté en acompte négatif (panier, déplacement).
        elements.append(("ajouts au net", acompte))
    avantages = _d(synthese.get("avantages_en_nature"))
    if avantages:
        elements.append(("avantages en nature", avantages))
    transport = _d(synthese.get("remboursement_transport")) + _d(
        synthese.get("indemnite_transport_fixe")
    )
    if transport:
        elements.append(("frais de transport", -transport))
    frais = Decimal("0")
    for prime in bulletin.get("primes_non_soumises") or []:
        if not isinstance(prime, dict):
            continue
        montant = _d(prime.get("montant"))
        if montant > 0 and _est_un_remboursement_de_frais(prime):
            frais += montant
    if frais:
        elements.append(("remboursements de frais", -frais))
    # Les indemnités de rupture du bulletin de sortie (licenciement, rupture
    # conventionnelle, mise à la retraite), ajoutées au net après cotisations,
    # ne sont pas de la rémunération (L3252-1, L3252-3).
    rupture = _d((bulletin.get("indemnites_sortie") or {}).get("total_exonerees"))
    if rupture > 0:
        elements.append(("indemnités de rupture", -rupture))
    # La participation et l'intéressement ne font pas partie du revenu
    # saisissable (service-public, F115, vérifié le 01/04/2026 ; audit du
    # 03/11/2026, lot D).
    participation = _participation_au_net(bulletin)
    if participation > 0:
        elements.append(("participation et intéressement", -participation))
    return net, [(libelle, _centimes(montant)) for libelle, montant in elements]


def base_saisissable(bulletin: Dict[str, Any]) -> Decimal:
    """Ce sur quoi se calcule la quotité saisissable (L3252-3 du Code du travail).

    La rémunération, ses accessoires et les avantages en nature, après
    cotisations et prélèvement à la source, sans les remboursements de frais.
    On part du net à payer du moteur :
    - l'acompte retenu y est rajouté (c'est déjà du salaire) ; un ajout sur le
      net porté en acompte négatif (panier, déplacement, avance versée) en sort ;
    - l'avantage en nature, retiré du net à payer, y revient ;
    - le remboursement de transport et les notes de frais en sortent ;
    - les indemnités de rupture du bulletin de sortie en sortent ;
    - la participation et l'intéressement versés en sortent.
    """
    net, elements = composition_base_saisissable(bulletin)
    return _centimes(net + sum((m for _l, m in elements), Decimal("0")))


def apply_priority_order(seizures: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Trie les saisies par ordre de priorité légal (priority puis start_date).
    """
    return sorted(
        seizures,
        key=lambda s: (s.get("priority", 4), s.get("start_date", date.min)),
    )


def calculate_seizure_deduction(
    seizure: Dict[str, Any],
    net_salary: Decimal,
    seizable_amount: Decimal,
    dependents_count: int = 0,
) -> Decimal:
    """
    Calcule le montant à prélever pour une saisie selon son mode (fixe, pourcentage, barème_legal).
    """
    calculation_mode = seizure.get("calculation_mode", "barème_legal")

    # Une saisie au barème n'a pas de montant : la colonne arrive à None, que
    # `Decimal(str(None))` refusait.
    if calculation_mode == "fixe":
        amount = Decimal(str(seizure.get("amount") or 0))
        return min(amount, seizable_amount)

    if calculation_mode == "pourcentage":
        percentage = Decimal(str(seizure.get("percentage") or 0))
        amount = net_salary * (percentage / Decimal("100"))
        return min(amount, seizable_amount)

    # barème_legal
    amount = Decimal(str(seizure.get("amount") or 0))
    if amount > 0:
        return min(amount, seizable_amount)
    return seizable_amount


def montant_demande_de_la_saisie(
    seizure: Dict[str, Any], net_salary: Decimal
) -> Decimal | None:
    """Ce que la saisie demande ce mois-ci : le montant fixe, le pourcentage du
    net, le montant posé sur une saisie au barème. None pour une saisie au
    barème sans montant : elle prend la quotité, c'est sa règle."""
    mode = seizure.get("calculation_mode", "barème_legal")
    if mode == "pourcentage":
        return _centimes(net_salary * Decimal(str(seizure.get("percentage") or 0)) / Decimal("100"))
    montant = Decimal(str(seizure.get("amount") or 0))
    if montant > 0:
        return _centimes(montant)
    return None


def reste_du_de_la_saisie(
    montant_total: Any, deja_retenu: Decimal
) -> Decimal | None:
    """Ce qui reste dû au créancier : le montant total de la dette moins ce qui
    a déjà été retenu sur les bulletins, jamais sous zéro. None sans montant
    total : la saisie court alors sans fin, comme avant (demande d'Elsa du
    24/11/2026)."""
    if montant_total is None:
        return None
    return _centimes(max(Decimal("0"), Decimal(str(montant_total)) - deja_retenu))


def message_saisie_soldee(
    *, creancier: str | None, retenu: Decimal, montant_total: Any
) -> str:
    """Ce que dit le bulletin de la retenue qui solde la dette."""
    qui = f"Saisie sur salaire ({creancier})" if creancier else "Saisie sur salaire"
    return (
        f"{qui} : dernière retenue de {_euros_fr(retenu)}, la dette de "
        f"{_euros_fr(Decimal(str(montant_total)))} est soldée : plus rien ne sera "
        "retenu sur les bulletins suivants."
    )


def _euros_fr(montant: Decimal) -> str:
    texte = f"{abs(montant):,.2f}".replace(",", " ").replace(".", ",")
    return f"{'−' if montant < 0 else ''}{texte} €"


def _base_en_clair(
    base_saisissable: Decimal,
    composition: Tuple[Decimal, List[Tuple[str, Decimal]]] | None,
) -> str:
    """« sur le net à payer avant retenues de 1 483,89 € », ou la base et ce
    qui la fait quand elle n'est pas ce net : « sur une base saisissable de
    1 486,45 € : net à payer avant retenues 1 483,52 € + avantages en nature
    2,93 € »."""
    if composition is None:
        return f"sur une base saisissable de {_euros_fr(base_saisissable)}"
    net, elements = composition
    if not elements:
        return f"sur le net à payer avant retenues de {_euros_fr(net)}"
    detail = "".join(
        f" {'+' if montant >= 0 else '−'} {libelle} {_euros_fr(abs(montant))}"
        for libelle, montant in elements
    )
    return (
        f"sur une base saisissable de {_euros_fr(base_saisissable)} : "
        f"net à payer avant retenues {_euros_fr(net)}{detail}"
    )


def message_saisie_plafonnee(
    *,
    creancier: str | None,
    retenu: Decimal,
    demande: Decimal,
    net_disponible: Decimal,
    quotite_du_mois: Decimal,
    base_saisissable: Decimal,
    annee: int,
    composition: Tuple[Decimal, List[Tuple[str, Decimal]]] | None = None,
) -> str:
    """Ce que dit le bulletin d'une saisie retenue en partie : combien, sur
    combien, et pourquoi (le net du mois, ou la quotité saisissable et sa base).

    La base est dite telle qu'elle est calculée : « sur un net de » laissait
    croire au net affiché, alors que la base ajoute l'avantage en nature et
    l'acompte et retire les frais (rejeu G.4 du 11/10/2026)."""
    qui = f"Saisie sur salaire ({creancier})" if creancier else "Saisie sur salaire"
    debut = f"{qui} : {_euros_fr(retenu)} retenus sur {_euros_fr(demande)} demandés."
    if net_disponible <= 0:
        raison = "Le net à payer du mois ne permet pas de retenue"
    elif net_disponible < min(demande, quotite_du_mois):
        raison = "Le net à payer du mois ne permet pas plus"
    else:
        raison = (
            f"La quotité saisissable du mois est de {_euros_fr(quotite_du_mois)} "
            f"(barème {annee}, {_base_en_clair(base_saisissable, composition)})"
        )
    return f"{debut} {raison} : le reste n'est pas retenu ce mois-ci."


def saisies_en_variables(variables: List[Dict[str, Any]]) -> List[Tuple[str, Decimal]]:
    """Les saisies sur salaire entrées en variables du mois : une retenue (montant
    négatif) dont le libellé dit « saisie », comme le moteur les reconnaît pour
    les retirer du net. (nom, montant retenu en positif)."""
    saisies: List[Tuple[str, Decimal]] = []
    for variable in variables:
        if not isinstance(variable, dict):
            continue
        libelle = " ".join(str(variable.get(k) or "") for k in ("name", "description"))
        try:
            montant = Decimal(str(variable.get("amount") or 0))
        except Exception:  # noqa: BLE001 — un montant illisible ne compte pas
            continue
        if montant < 0 and "saisie" in libelle.lower():
            saisies.append((str(variable.get("name") or "Saisie").strip(), _centimes(-montant)))
    return saisies


def message_saisie_en_variable_au_dela(
    saisies: List[Tuple[str, Decimal]], quotite_restante: Decimal, annee: int
) -> str:
    """Ce que dit le bulletin d'une saisie entrée en variable au-delà de la
    quotité saisissable (décision du 12/10/2026 : alerte, sans plafond)."""
    noms = ", ".join(f"« {nom} »" for nom, _m in saisies)
    total = sum((m for _n, m in saisies), Decimal("0"))
    variable = "Saisie sur salaire entrée en variable" if len(saisies) == 1 else "Saisies sur salaire entrées en variables"
    return (
        f"{variable} {noms} : {_euros_fr(total)} retenus sur le net, au-delà de la "
        f"quotité saisissable du mois ({_euros_fr(max(Decimal('0'), quotite_restante))}, "
        f"barème {annee}). Le montant est retenu tel quel : vérifiez-le sur la "
        "notification du créancier."
    )


def _jour(valeur: Any) -> date | None:
    """Une date de la base (« 2026-10-06 », horodatage ou `date`), ou None."""
    if valeur is None:
        return None
    if isinstance(valeur, date):
        return valeur
    texte = str(valeur).strip()[:10]
    try:
        return date.fromisoformat(texte)
    except ValueError:
        return None


def date_de_versement_de_l_avance(
    advance: Dict[str, Any], premier_versement: Any = None
) -> date | None:
    """Le jour où l'avance a été versée au salarié.

    Le premier versement enregistré (avec sa preuve) d'abord, puis la date de
    versement de l'avance, puis la date de la demande.
    """
    for valeur in (
        premier_versement,
        advance.get("payment_date"),
        advance.get("requested_date"),
    ):
        jour = _jour(valeur)
        if jour is not None:
            return jour
    return None


def avance_retenable_sur_le_mois(
    advance: Dict[str, Any], annee: int, mois: int, premier_versement: Any = None
) -> bool:
    """Une avance se retient sur le bulletin du mois de son versement ou d'après.

    Une avance versée en octobre ne peut pas être retenue sur septembre, ni sur
    une reprise de janvier (enquête du 11/10/2026, [G7]). Sans aucune date, on
    garde l'ancienne conduite : retenable.
    """
    versement = date_de_versement_de_l_avance(advance, premier_versement)
    if versement is None:
        return True
    return (versement.year, versement.month) <= (annee, mois)


def attendue_sur_un_brouillon_anterieur(
    versement: date | None,
    annee: int,
    mois: int,
    brouillons: List[Dict[str, Any]],
    bulletins_qui_la_retiennent: set,
    repayment_mode: str | None = "single",
) -> bool:
    """Une avance se retient sur le bulletin du mois de son versement, pas aussi
    sur un mois plus récent (retour d'Elsa du 03/12, L1 : un acompte versé le
    14/10 apparaissait en octobre et en décembre).

    Vrai quand le bulletin d'un mois plus récent doit la laisser : un brouillon
    existe entre le mois du versement (compris) et ce mois-ci (exclu) qui ne l'a
    pas encore retenue ; c'est lui qui la retiendra, une fois régénéré. Sans
    brouillon avant (mois validé ou sans bulletin) ou si ce brouillon en a
    retenu une partie (dixième, net insuffisant), le mois-ci la retient. Une
    avance remboursée en plusieurs mois n'est pas concernée.
    """
    return (
        brouillon_qui_l_attend(
            versement, annee, mois, brouillons, bulletins_qui_la_retiennent, repayment_mode
        )
        is not None
    )


def brouillon_qui_l_attend(
    versement: date | None,
    annee: int,
    mois: int,
    brouillons: List[Dict[str, Any]],
    bulletins_qui_la_retiennent: set,
    repayment_mode: str | None = "single",
) -> Tuple[int, int] | None:
    """Le mois du premier brouillon, entre le versement et ce mois-ci, qui doit
    retenir l'avance et ne l'a pas encore retenue ; None sans. Un bulletin
    repris de l'ancien logiciel n'en garde jamais une."""
    if versement is None or repayment_mode == "multiple":
        return None
    debut = (versement.year, versement.month)
    if debut >= (int(annee), int(mois)):
        return None
    attente = sorted(
        (int(b.get("year") or 0), int(b.get("month") or 0))
        for b in brouillons
        if not bulletin_importe(b)
        and debut <= (int(b.get("year") or 0), int(b.get("month") or 0)) < (int(annee), int(mois))
        and str(b.get("id")) not in bulletins_qui_la_retiennent
    )
    return attente[0] if attente else None


def _date_fr(jour: date | None) -> str:
    return jour.strftime("%d/%m/%Y") if jour else "?"


def message_avance_attendue_ailleurs(
    advance: Dict[str, Any], versement: date | None, attendue_sur: Tuple[int, int]
) -> str:
    """Ce que dit le bulletin d'un mois plus récent qui laisse l'avance au
    brouillon du mois de son versement (point 6) : rien ne se perd sans un mot."""
    libelle = advance_type_label(str(advance.get("advance_type") or "avance_salaire"), advance.get("prime_label"))
    reste = _euros_signes(Decimal(str(advance.get("remaining_amount") or 0)))
    return (
        f"{libelle} de {reste} (versement du {_date_fr(versement)}) : à retenir sur le bulletin "
        f"{_de_mois(*attendue_sur)}, encore en brouillon, qui n'en retient rien aujourd'hui. "
        "À vérifier : régénérez ce bulletin, ou vérifiez son net ; s'il est validé ainsi, "
        "la retenue se fera sur le prochain bulletin calculé après sa validation."
    )


def message_avance_faute_de_net(
    advance: Dict[str, Any], versement: date | None, retenu: Decimal, voulu: Decimal
) -> str:
    """Ce que dit le bulletin qui ne retient pas tout ce qu'il devait, faute de net."""
    libelle = advance_type_label(str(advance.get("advance_type") or "avance_salaire"), advance.get("prime_label"))
    debut = f"{libelle} de {_euros_signes(voulu)} (versement du {_date_fr(versement)}) : "
    if retenu <= 0 and advance.get("repayment_mode") == "multiple":
        return debut + "rien n'est retenu ce mois-ci, faute de net ; la retenue se fera sur les bulletins suivants."
    if retenu <= 0:
        return (
            debut + "rien n'est retenu ce mois-ci, faute de net. Les mois suivants n'en retiennent "
            "rien tant que ce bulletin reste en brouillon : vérifiez son net ; s'il est validé "
            "ainsi, la retenue se fera sur le prochain bulletin calculé après sa validation."
        )
    return (
        debut + f"{_euros_signes(retenu)} seulement retenus ce mois-ci, faute de net ; le reste "
        f"({_euros_signes(voulu - retenu)}) sera retenu sur le bulletin suivant."
    )


def plafond_de_retenue(advance: Dict[str, Any]) -> Decimal:
    """Ce que le bulletin peut retenir de l'avance au plus (AV5).

    Une avance « À verser » versée en partie se retient de ce qui a été versé et
    pas encore retenu : 1 000 € accordés, 300 € versés, le bulletin retient
    300 € et non 1 000 €. Le reste dû (`remaining_amount`) vaut le montant
    accordé moins ce qui a déjà été retenu. Une avance « Versée », ou dont les
    versements ne sont pas lus (`total_verse` absent), se retient de tout son
    reste dû.
    """
    reste_du = max(Decimal("0"), Decimal(str(advance.get("remaining_amount") or 0)))
    total_verse = advance.get("total_verse")
    if advance.get("status") != "approved" or total_verse is None:
        return reste_du
    accorde = Decimal(str(advance.get("approved_amount") or 0))
    deja_retenu = max(Decimal("0"), accorde - reste_du)
    verse_non_retenu = max(Decimal("0"), Decimal(str(total_verse)) - deja_retenu)
    return min(reste_du, verse_non_retenu)


def brouillons_qui_la_retiendront(
    brouillons: List[Dict[str, Any]], annee: int, mois: int
) -> Dict[str, Tuple[int, int]]:
    """Les brouillons qu'un versement du mois (annee, mois) change : ceux de ce
    mois, ou, s'il n'en a pas (validé, ou sans bulletin), ceux du premier mois
    suivant qui en a un. Rend {id du bulletin : (année, mois)}."""
    apres = sorted(
        (
            (int(b.get("year") or 0), int(b.get("month") or 0)),
            str(b["id"]),
        )
        for b in brouillons
        if b.get("id") is not None
        and (int(b.get("year") or 0), int(b.get("month") or 0)) >= (int(annee), int(mois))
    )
    if not apres:
        return {}
    premier = apres[0][0]
    return {bulletin_id: mois_du_bulletin for mois_du_bulletin, bulletin_id in apres if mois_du_bulletin == premier}


def mois_echu(annee: int, mois: int, aujourd_hui: date) -> bool:
    """Le mois est entièrement passé."""
    return (int(annee), int(mois)) < (aujourd_hui.year, aujourd_hui.month)


def compute_max_advance_from_net(reference_net_salary: Decimal) -> Decimal:
    """Plafond légal interne : 50 % du salaire net de référence."""
    return reference_net_salary * MAX_ADVANCE_NET_RATIO


def dixieme_du_salaire(net_a_payer: Decimal) -> Decimal:
    """Retenue maximale du mois pour les avances en espèces (art. L3251-3).

    « Le dixième du montant des salaires exigibles » : le net à payer du mois,
    avant les retenues. Arrondi au centime inférieur pour ne jamais le dépasser.
    """
    return (max(Decimal("0"), net_a_payer) / 10).quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def message_avance_au_dixieme(retenu: Decimal, reporte: Decimal) -> str:
    """Ce que le bulletin dit quand une avance est retenue en partie."""

    def euros(valeur: Decimal) -> str:
        return f"{valeur:,.2f}".replace(",", " ").replace(".", ",")

    return (
        f"Avance sur salaire : {euros(retenu)} € retenus ce mois, soit le dixième du net au "
        f"plus (art. L3251-3). {euros(reporte)} € restent à retenir sur les bulletins suivants."
    )


def is_employee_right(advance_type: AdvanceType) -> bool:
    """L'acompte sur salaire (travail déjà effectué) est un droit du salarié mensualisé."""
    return advance_type == "acompte_salaire"


def compute_prime_solde(
    prime_final_amount: Decimal, total_acompte_verse: Decimal
) -> Decimal:
    """Solde net à payer après déduction de l'acompte sur prime déjà versé."""
    return max(Decimal("0"), prime_final_amount - total_acompte_verse)


def compute_available_by_advance_type(
    advance_type: AdvanceType,
    daily_salary: Decimal,
    days_worked: Decimal,
    total_outstanding: Decimal,
    reference_net_salary: Decimal = Decimal("0"),
    max_advance_days: int = MAX_ADVANCE_DAYS,
) -> Tuple[Decimal, Decimal]:
    """
    Montant disponible selon la nature de la demande.
    Retourne (available_amount, max_advance_amount_cap).
    """
    max_from_net = compute_max_advance_from_net(reference_net_salary)
    net_cap_remaining = max(Decimal("0"), max_from_net - total_outstanding)

    if advance_type == "acompte_salaire":
        return compute_advance_available_from_figures(
            daily_salary,
            days_worked,
            total_outstanding,
            max_advance_days,
            reference_net_salary,
        )

    if advance_type == "avance_salaire":
        available = net_cap_remaining
        return available, max_from_net

    # acompte_prime : pas de plafond automatique (montant libre RH)
    return Decimal("999999999"), Decimal("999999999")


def advance_type_label(advance_type: str, prime_label: str | None = None) -> str:
    """Libellé affichage bulletin / UI."""
    labels = {
        "avance_salaire": "Avance sur salaire",
        "acompte_salaire": "Acompte sur salaire",
        "acompte_prime": "Acompte sur prime",
    }
    base = labels.get(advance_type, "Avance")
    if advance_type == "acompte_prime" and prime_label:
        return f"{base} ({prime_label})"
    return base


def seizure_type_label(seizure_type: str) -> str:
    """Libellé affichage saisie sur salaire."""
    labels = {
        "saisie_arret": "Saisie sur salaire (arrêt)",
        "pension_alimentaire": "Pension alimentaire",
        "atd": "ATD (Avis à tiers détenteur)",
        "satd": "SATD (Avis simplifié à tiers détenteur)",
    }
    return labels.get(seizure_type, "Saisie sur salaire")


def compute_advance_available_from_figures(
    daily_salary: Decimal,
    days_worked: Decimal,
    total_outstanding: Decimal,
    max_advance_days: int = MAX_ADVANCE_DAYS,
    reference_net_salary: Decimal = Decimal("0"),
) -> Tuple[Decimal, Decimal]:
    """
    À partir des données déjà récupérées, calcule le montant disponible pour une avance.
    Retourne (available_amount, max_advance_amount_cap).
    """
    gross_available = daily_salary * days_worked
    available_amount = max(Decimal("0"), gross_available - total_outstanding)
    max_advance_amount = daily_salary * Decimal(str(max_advance_days))
    available_amount = min(available_amount, max_advance_amount)

    if reference_net_salary > 0:
        max_from_net = compute_max_advance_from_net(reference_net_salary)
        net_cap_remaining = max(Decimal("0"), max_from_net - total_outstanding)
        available_amount = min(available_amount, net_cap_remaining)

    return available_amount, max_advance_amount


def initial_advance_status(is_employee_request: bool) -> str:
    """
    Détermine le statut initial d'une demande d'avance.
    - Employé qui demande pour lui-même : toujours 'pending'
    - RH/Admin : 'approved' — la saisie enregistre un accord déjà donné ;
      les plafonds contrôlés à la création font office de garde-fou.
    """
    return "pending" if is_employee_request else "approved"


def remaining_to_pay_value(approved_amount: Decimal, total_paid: Decimal) -> float:
    """
    Montant restant à verser à l'employé (pour affichage).
    """
    remaining = approved_amount - total_paid
    if approved_amount > 0 and total_paid >= approved_amount:
        return 0.0
    if approved_amount > 0:
        return float(max(Decimal("0"), remaining))
    return 0.0


# ----- Corriger ou annuler une avance (lot AV1, 02/12/2026) -----
#
# Une avance saisie par erreur (mauvais montant, mauvaise date, avance de reprise
# déjà remboursée chez l'ancien logiciel) se corrige ou s'annule tant qu'aucun
# bulletin validé ne l'a retenue. Un bulletin validé ne se reprend plus : l'écart
# se corrige sur le bulletin suivant. Une retenue de brouillon est refaite au
# prochain calcul du bulletin.

#: Statut d'une avance annulée ou d'une demande refusée. La colonne n'admet que
#: pending, approved, rejected, paid et repaid : « rejected » dit « plus jamais
#: retenue », la lecture des avances à retenir ne prend que approved et paid.
STATUT_ANNULEE = "rejected"
#: Début du motif de toute avance annulée par la RH : l'écran y reconnaît une
#: annulation (« Annulée ») plutôt qu'une demande refusée, même sans accord écrit
#: (avance de reprise), sans colonne de plus.
PREFIXE_MOTIF_ANNULATION = "Annulée par la RH"
MOTIF_ANNULATION_PAR_DEFAUT = PREFIXE_MOTIF_ANNULATION
#: Marque d'un brouillon calculé avant le changement d'une avance : la
#: validation le refuse tant qu'il n'est pas régénéré (`coherence.py`), et la
#: régénération l'efface (le bulletin est réécrit en entier).
CLE_RECALCUL_EN_ATTENTE = "recalcul_en_attente"
#: Le seul état de bulletin qu'un recalcul refait.
STATUT_BULLETIN_BROUILLON = "brouillon"

_MOIS_FR = (
    "",
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)


def mois_en_clair(annee: int, mois: int) -> str:
    """« octobre 2026 »."""
    return f"{_MOIS_FR[int(mois)]} {int(annee)}"


def _de_mois(annee: int, mois: int) -> str:
    """« d'octobre 2026 », « de novembre 2026 »."""
    texte = mois_en_clair(annee, mois)
    return f"d'{texte}" if texte[:1] in "aeiouéè" else f"de {texte}"


def _euros_signes(montant: Decimal) -> str:
    """« 1 027,44 € » (le signe moins gardé)."""
    texte = f"{montant:,.2f}".replace(",", " ").replace(".", ",")
    return f"{texte} €"


def avance_annulee(avance: Dict[str, Any]) -> bool:
    return str(avance.get("status") or "") == STATUT_ANNULEE


#: Origine d'un bulletin repris de l'ancien logiciel (Quadra…) : intouchable.
ORIGINE_IMPORTE = "importe"


def bulletin_importe(bulletin: Dict[str, Any]) -> bool:
    """Bulletin repris de l'ancien logiciel : jamais marqué, jamais régénéré, et
    il ne « garde » jamais une avance (point 6)."""
    return str(bulletin.get("origine") or "") == ORIGINE_IMPORTE


def brouillons_calcules(bulletins: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Les brouillons calculés par Martine (les repris de l'ancien logiciel écartés)."""
    return [b for b in bulletins if not bulletin_importe(b)]


def retenue_de_brouillon(retenue: Dict[str, Any]) -> bool:
    """Une retenue que le prochain calcul du bulletin refera. Un bulletin d'état
    inconnu compte comme validé : on ne défait pas ce qu'on ne sait pas refaire."""
    return str(retenue.get("payslip_status") or "") == STATUT_BULLETIN_BROUILLON


def separer_retenues(
    retenues: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(retenues sur brouillon, retenues sur bulletin validé), par mois."""
    triees = sorted(retenues, key=lambda r: (int(r.get("year") or 0), int(r.get("month") or 0)))
    brouillons = [r for r in triees if retenue_de_brouillon(r)]
    figees = [r for r in triees if not retenue_de_brouillon(r)]
    return brouillons, figees


def motif_retenue_figee(figees: List[Dict[str, Any]]) -> str | None:
    """La phrase qui dit pourquoi l'avance ne se touche plus, ou None."""
    if not figees:
        return None
    premiere = figees[0]
    montant = Decimal(str(premiere.get("repayment_amount") or 0))
    return (
        f"Déjà retenue sur le bulletin validé {_de_mois(premiere['year'], premiere['month'])} "
        f"({_euros_signes(montant)}) : ce geste ne modifie pas un bulletin validé. "
        "L'écart se corrige sur le bulletin du mois suivant, ou en régénérant d'abord ce "
        "bulletin (tant qu'il n'est pas remis au salarié, il repasse en brouillon)."
    )


def _acompte_prime_solde(avance: Dict[str, Any]) -> bool:
    return avance.get("advance_type") == "acompte_prime" and bool(avance.get("prime_reconciled_at"))


def motif_non_modifiable(
    avance: Dict[str, Any], figees: List[Dict[str, Any]]
) -> str | None:
    """Pourquoi « Modifier » est impossible, ou None."""
    if avance_annulee(avance):
        return "Avance annulée : elle ne se modifie plus."
    if _acompte_prime_solde(avance):
        return "Acompte déjà soldé avec la prime définitive : il ne se modifie plus."
    return motif_retenue_figee(figees)


def refus_d_annuler(avance: Dict[str, Any], figees: List[Dict[str, Any]]) -> str | None:
    """Ce qui interdit l'annulation, ou None. Une avance déjà annulée ne l'est
    pas : annuler de nouveau finit de retirer ce qui reste (une annulation
    interrompue se reprend)."""
    if _acompte_prime_solde(avance):
        return "Acompte déjà soldé avec la prime définitive : il ne s'annule plus."
    return motif_retenue_figee(figees)


def motif_non_annulable(
    avance: Dict[str, Any], figees: List[Dict[str, Any]], *, reste_a_retirer: bool = False
) -> str | None:
    """Pourquoi « Annuler l'avance » est impossible à l'écran, ou None.

    `reste_a_retirer` : versements ou retenues de brouillon encore là."""
    refus = refus_d_annuler(avance, figees)
    if refus:
        return refus
    if avance_annulee(avance) and not reste_a_retirer:
        return "Avance déjà annulée."
    return None


def motif_d_annulation(motif: str | None) -> str:
    """« Annulée par la RH », suivi du motif de la RH s'il y en a un."""
    texte = (motif or "").strip()
    if not texte or texte.startswith(PREFIXE_MOTIF_ANNULATION):
        return texte or PREFIXE_MOTIF_ANNULATION
    return f"{PREFIXE_MOTIF_ANNULATION} : {texte}"


def _liste_des_mois(mois: List[Tuple[int, int]]) -> str:
    libelles = [_de_mois(*m) for m in mois]
    if len(libelles) == 1:
        return libelles[0]
    return ", ".join(libelles[:-1]) + f" et {libelles[-1]}"


def phrase_bulletins_a_regenerer(mois: List[Tuple[int, int]]) -> str | None:
    """Les brouillons marqués « recalcul en attente », dits à la RH ; None sans."""
    mois = sorted({(int(a), int(m)) for a, m in mois})
    if not mois:
        return None
    if len(mois) == 1:
        return (
            f"Régénérez le bulletin {_liste_des_mois(mois)} (brouillon) : il a été calculé "
            "avant ce changement, et ne se valide plus tant qu'il n'est pas régénéré."
        )
    return (
        f"Régénérez les bulletins {_liste_des_mois(mois)} (brouillons) : ils ont été calculés "
        "avant ce changement, et ne se valident plus tant qu'ils ne sont pas régénérés."
    )


def phrase_bulletins_recalcules(mois: List[Tuple[int, int]]) -> str | None:
    """Les brouillons régénérés tout seuls après le geste (S1b) ; None sans."""
    mois = sorted({(int(a), int(m)) for a, m in mois})
    if not mois:
        return None
    if len(mois) == 1:
        return f"Bulletin {_liste_des_mois(mois)} (brouillon) recalculé avec ce changement."
    return f"Bulletins {_liste_des_mois(mois)} (brouillons) recalculés avec ce changement."


def phrase_recalcul_echoue(echecs: List[Tuple[Tuple[int, int], str]]) -> str | None:
    """Les brouillons que la régénération automatique n'a pas pu refaire : ils
    gardent leur marque et ne se valident pas avant d'être régénérés ; None sans."""
    phrases = []
    for (annee, mois), raison in sorted(echecs):
        detail = f" ({raison.strip().rstrip('.')})" if (raison or "").strip() else ""
        phrases.append(
            f"Le bulletin {_de_mois(annee, mois)} (brouillon) n'a pas pu être recalculé tout seul"
            f"{detail} : régénérez-le, il ne se valide pas avant."
        )
    return " ".join(phrases) or None


def geste_valide_sans_la_retenue(annee: int, mois: int) -> str:
    return f"bulletin {_de_mois(int(annee), int(mois))} validé sans cette retenue"


def mois_suivant(annee: int, mois: int) -> Tuple[int, int]:
    return (int(annee) + 1, 1) if int(mois) == 12 else (int(annee), int(mois) + 1)


def marque_recalcul_en_attente(avance: Dict[str, Any], geste: str, maintenant: str) -> Dict[str, Any]:
    """La marque posée sur un brouillon calculé avant le changement d'une avance.

    `geste` : « modification » ou « annulation ». `motif` est la phrase que la
    validation refusée et l'écran du bulletin affichent."""
    libelle = advance_type_label(str(avance.get("advance_type") or "avance_salaire"), avance.get("prime_label"))
    montant = _euros_signes(Decimal(str(avance.get("approved_amount") or avance.get("requested_amount") or 0)))
    return {
        "depuis": maintenant,
        "erreur": f"{libelle} de {montant} : {geste} après le calcul",
        "motif": (
            f"Les avances et acomptes ont changé depuis le calcul de ce bulletin ({libelle} de "
            f"{montant} : {geste}). Régénérez-le avant de le valider."
        ),
    }


def statut_selon_versements(statut: str, total_verse: Decimal, montant: Decimal) -> str:
    """Versée si les versements couvrent le montant, à verser sinon ; sans
    versement, le statut ne bouge pas (une avance de reprise reste versée)."""
    if total_verse <= 0:
        return statut
    return "paid" if total_verse >= montant else "approved"


def statut_apres_modification(statut: str, total_verse: Decimal, montant: Decimal) -> str:
    """Le statut après « Modifier » : une avance « Versée » le reste (retour
    d'Elsa du 03/12, L1 : elle repassait « À verser » quand le nouveau montant
    dépassait ses versements enregistrés) ; une avance « À verser » devient
    « Versée » si ses versements couvrent désormais le montant."""
    if statut == "paid":
        return statut
    return statut_selon_versements(statut, total_verse, montant)


def planifier_modification(
    avance: Dict[str, Any],
    versements: List[Dict[str, Any]],
    *,
    montant: Decimal | None,
    date_versement: date | None,
    retenu_en_brouillon: Decimal = Decimal("0"),
) -> Tuple[Dict[str, Any], Dict[str, Any], str | None]:
    """Ce qu'il faut écrire pour corriger le montant ou la date d'une avance.

    Rend (colonnes de l'avance, colonnes du versement unique, refus). Le refus
    est une phrase ; il exclut toute écriture.

    - Le montant : demandé et accordé suivent. Les retenues de brouillon
      (`retenu_en_brouillon`) sont rendues avant (le brouillon sera régénéré) ;
      ce qui a été remboursé ailleurs (avant Martine) reste remboursé, et le
      nouveau montant ne peut pas descendre en dessous : le reste dû n'est
      jamais négatif. Un versement unique qui couvrait toute l'avance suit le
      nouveau montant ; sinon, les versements ne doivent pas le dépasser.
    - La date de versement : elle fixe le premier bulletin qui retient l'avance.
      La demande et le versement unique la prennent ; versée en plusieurs fois,
      la date se corrige versement par versement.
    """
    statut = str(avance.get("status") or "")
    accordee = statut != "pending"
    demande = Decimal(str(avance.get("requested_amount") or 0))
    montant_actuel = (
        Decimal(str(avance["approved_amount"]))
        if accordee and avance.get("approved_amount") is not None
        else demande
    )
    tries = sorted(versements, key=lambda v: str(v.get("payment_date") or ""))
    premier = tries[0].get("payment_date") if tries else None
    date_actuelle = date_de_versement_de_l_avance(avance, premier)

    change_montant = montant is not None and _centimes(Decimal(str(montant))) != _centimes(montant_actuel)
    change_date = date_versement is not None and date_versement != date_actuelle
    if not change_montant and not change_date:
        return {}, {}, "Rien à modifier : le montant et la date de versement sont les mêmes."

    maj: Dict[str, Any] = {}
    maj_versement: Dict[str, Any] = {}
    total_verse = sum((Decimal(str(v.get("payment_amount") or 0)) for v in versements), Decimal("0"))

    if change_date and len(versements) > 1:
        return {}, {}, (
            "Cette avance a été versée en plusieurs fois : la date se corrige versement par "
            "versement, dans le détail de l'avance (supprimer le versement puis l'enregistrer "
            "de nouveau)."
        )

    if change_montant:
        nouveau = _centimes(Decimal(str(montant)))
        maj["requested_amount"] = float(nouveau)
        if accordee:
            maj["approved_amount"] = float(nouveau)
        if (
            len(versements) == 1
            and _centimes(Decimal(str(versements[0].get("payment_amount") or 0))) == _centimes(montant_actuel)
        ):
            maj_versement["payment_amount"] = float(nouveau)
            total_verse = nouveau
        if total_verse > nouveau:
            return {}, {}, (
                f"Les versements enregistrés ({_euros_signes(total_verse)}) dépassent le nouveau "
                f"montant ({_euros_signes(nouveau)}) : supprimez d'abord le versement en trop, "
                "dans le détail de l'avance."
            )
        if statut in ("approved", "paid") and avance.get("advance_type") != "acompte_prime":
            reste_du = Decimal(str(avance.get("remaining_amount") or 0))
            deja_rembourse = max(
                Decimal("0"), _centimes(montant_actuel - reste_du - Decimal(str(retenu_en_brouillon)))
            )
            if nouveau < deja_rembourse:
                return {}, {}, (
                    f"{_euros_signes(deja_rembourse)} de cette avance sont déjà remboursés hors des "
                    "bulletins en brouillon (avant Martine, par exemple) : le nouveau montant ne peut "
                    f"pas être inférieur à {_euros_signes(deja_rembourse)}."
                )
            maj["remaining_amount"] = float(_centimes(nouveau - deja_rembourse))
        if versements:
            maj["status"] = statut_apres_modification(statut, total_verse, nouveau)

    if change_date:
        jour = date_versement.isoformat()
        maj["requested_date"] = jour
        if versements:
            maj_versement["payment_date"] = jour
        if versements or avance.get("payment_date"):
            maj["payment_date"] = jour

    return maj, maj_versement, None
