"""Martine trouve le code PCS-ESE d'un salarié.

Dans l'ordre (spécification du 05/11/2026, § 3.2) :
a) les collègues de la société, au même poste et au même statut, qui ont un vrai code ;
b) personne dans la société : les mêmes collègues dans les autres sociétés du groupe ;
c) personne dans le groupe : l'intitulé cherché dans les métiers de l'Insee.

Sûre quand les collègues ont tous le même code (au moins 2 pour un code ECAP, qui baisse la
contribution OETH) et, s'ils sont d'une autre société, que l'Insee confirme : un mot du poste figure
dans la rubrique du code ; ou quand l'intitulé est exactement un métier Insee sans secteur et qu'il
ne reste qu'un code. Sinon, 3 codes probables. Le statut écarte les mauvais codes : « La
qualification de cadre ou d'ingénieur est définie par les conventions collectives » et les non
cadres sont exclus de la catégorie 37 ; « les cadres au sens des conventions collectives » sont
« toujours exclus » de la catégorie 46 (Insee, PCS-ESE 2017, 19/12/2025).

Apprentis (retour du 04/12/2026 : « apprenti boulanger » mal proposé). L'Insee range l'apprenti
dans le métier qu'il prépare : ses métiers « Apprenti … » sont dans les rubriques du métier
(apprenti coiffeur en 562b, menuisier en 681b, mécanicien auto en 682a, cuisinier en 561d), ou
à part pour l'artisanat alimentaire (683a). Un intitulé égal à l'un de ces métiers est donc sûr ;
sinon les codes du métier préparé (l'intitulé sans « apprenti », sans le diplôme) sont proposés,
à confirmer. Le niveau de diplôme préparé, exigé en DSN pour un apprenti, est signalé s'il manque.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from app.modules.pcs_ese.domain.normalisation import (
    _mot,
    est_cadre,
    mots_metier,
    normaliser_poste,
    tete,
)
from app.modules.pcs_ese.domain.referentiel import Rubrique, charger_referentiel

#: Un code ECAP n'est posé que si au moins 2 collègues l'ont (décision du 05/11/2026).
SEUIL_ECAP = 2
MAX_CANDIDATS = 3
#: Métiers des employeurs publics : jamais proposés à une société privée.
_PUBLIC = re.compile(r"\b(etat|coll\. ?loc|fonction publique)", re.I)
#: Une parenthèse qui n'est pas une exclusion (« (sauf Etat, …) ») précise un secteur.
_SECTEUR = re.compile(r"\((?!sauf)", re.I)
#: Quadra coupe l'intitulé à 30 caractères : le dernier mot peut être tronqué.
_LONGUEUR_COUPEE = 30
#: Mots qui ne disent pas le métier à eux seuls (« Opérateur (informatique) » n'est pas un
#: opérateur de production) : un métier proche doit partager un autre mot avec l'intitulé.
_GENERIQUES = frozenset(
    "agent operateur responsable technicien chef assistant employe ouvrier aide charge "
    "directeur cadre conducteur preparateur animateur adjoint coordinateur".split()
)


@dataclass(frozen=True)
class FicheCollegue:
    employee_id: str
    company_id: str
    societe: str
    poste: str
    statut: str
    code: str


@dataclass(frozen=True)
class Candidat:
    code: str
    libelle: str
    raison: str
    ecap: bool


@dataclass(frozen=True)
class Proposition:
    code: Optional[str]
    sur: bool
    raison: str
    regle: Optional[str]
    nb_collegues: int
    candidats: Tuple[Candidat, ...]
    ecap: bool
    #: Ce que la fiche doit compléter pour ce code (apprenti sans diplôme préparé), sinon None.
    a_completer: str | None = None


def collegues_de(
    fiches: Iterable[FicheCollegue],
    *,
    company_id: str,
    poste: str,
    statut: str,
    exclure_id: Optional[str] = None,
) -> Tuple[List[FicheCollegue], List[FicheCollegue]]:
    """Les fiches au même poste et au même statut : celles de la société, puis les autres."""
    cle = normaliser_poste(poste)
    if not cle:
        return [], []
    cadre = est_cadre(statut)
    societe: List[FicheCollegue] = []
    groupe: List[FicheCollegue] = []
    for fiche in fiches:
        if exclure_id and fiche.employee_id == exclure_id:
            continue
        if normaliser_poste(fiche.poste) != cle or est_cadre(fiche.statut) != cadre:
            continue
        (societe if fiche.company_id == company_id else groupe).append(fiche)
    return societe, groupe


#: Mots d'un intitulé qui disent l'apprentissage ou le diplôme, pas le métier préparé.
_MOTS_APPRENTISSAGE = frozenset({
    "apprenti", "apprentissage", "alternant", "alternance", "contrat", "cfa", "annee", "an",
    "1er", "1ere", "2e", "2eme", "3e", "bts", "cap", "bp", "bac", "pro", "bacpro", "mc", "dut",
    "but", "licence", "master", "titre", "diplome", "mention", "niveau",
})
A_COMPLETER_DIPLOME = (
    "Niveau de diplôme préparé non renseigné : la DSN l'exige pour un apprenti "
    "(S21.G00.30.025). À saisir sur la fiche, rubrique Contrat."
)


def est_apprenti(poste: str, contrat_apprentissage: bool = False) -> bool:
    return contrat_apprentissage or "apprenti" in mots_metier(poste) or "apprentissage" in mots_metier(poste)


def metier_prepare(poste: str) -> str:
    """L'intitulé, tel qu'écrit, sans les mots de l'apprentissage ni du diplôme :
    « Apprentie BTS boulangère » → « boulangère »."""
    mots = re.findall(r"[^\W_]+", str(poste or ""))
    gardes = []
    for mot in mots:
        simple = normaliser_poste(mot)
        if len(simple) < 2 or simple in _MOTS_APPRENTISSAGE or _mot(simple) in _MOTS_APPRENTISSAGE:
            continue
        gardes.append(mot)
    # Les mots vides de tête (« de », « en ») tombent avec l'apprentissage qu'ils suivaient.
    while gardes and normaliser_poste(gardes[0]) in ("de", "du", "des", "d", "en", "la", "le", "l"):
        gardes.pop(0)
    return " ".join(gardes)


def proposer(
    *,
    poste: str,
    statut: str,
    collegues_societe: Sequence[FicheCollegue],
    collegues_groupe: Sequence[FicheCollegue],
    referentiel: Optional[Dict[str, Rubrique]] = None,
    contrat_apprentissage: bool = False,
    diplome_prepare: str = "",
) -> Proposition:
    proposition = _proposer(
        poste=poste,
        statut=statut,
        collegues_societe=collegues_societe,
        collegues_groupe=collegues_groupe,
        referentiel=referentiel,
        apprenti=est_apprenti(poste, contrat_apprentissage),
    )
    if est_apprenti(poste, contrat_apprentissage) and not str(diplome_prepare or "").strip():
        return replace(proposition, a_completer=A_COMPLETER_DIPLOME)
    return proposition


def _proposer(
    *,
    poste: str,
    statut: str,
    collegues_societe: Sequence[FicheCollegue],
    collegues_groupe: Sequence[FicheCollegue],
    referentiel: dict[str, Rubrique] | None,
    apprenti: bool,
) -> Proposition:
    ref = referentiel or charger_referentiel()
    cadre = est_cadre(statut)

    def vrais(fiches: Sequence[FicheCollegue]) -> List[FicheCollegue]:
        return [f for f in fiches if f.code in ref and f.code != "9999"]

    for regle, fiches in (("a", vrais(collegues_societe)), ("b", vrais(collegues_groupe))):
        # Un code de cadre (groupe 3) ne vaut pas pour un non-cadre, ni l'inverse (R3) : il
        # ne se propose pas, mais à côté d'un bon code il compte comme un désaccord.
        bons = [f for f in fiches if _compatible(f.code, cadre)]
        if not bons:
            continue
        if regle == "a":
            ou = f"de {bons[0].societe}"
        else:
            ou = "du groupe (" + ", ".join(sorted({f.societe for f in bons})) + ")"
        return _par_collegues(bons, regle, ou, poste, cadre, ref, desaccord=len(bons) < len(fiches))
    if not apprenti:
        return _par_metiers(poste, cadre, ref)
    # Apprenti : le métier « Apprenti … » que l'Insee nomme pour le métier préparé (« Apprenti
    # CAP boulangère » → « Apprenti boulanger », 683a), sinon les codes du métier préparé.
    prepare = metier_prepare(poste)
    nomme = _par_metiers(f"apprenti {prepare}", cadre, ref) if prepare else None
    if nomme is not None and nomme.sur:
        return nomme
    return _par_metier_prepare(prepare, cadre, ref, nomme)


def _compatible(code: str, cadre: bool) -> bool:
    return code[0] not in "456" if cadre else code[0] != "3"


def _completer(candidats: List[Candidat], autres: Iterable[Candidat]) -> Tuple[Candidat, ...]:
    vus = {c.code for c in candidats}
    for c in autres:
        if len(candidats) >= MAX_CANDIDATS:
            break
        if c.code not in vus:
            candidats.append(c)
            vus.add(c.code)
    return tuple(candidats[:MAX_CANDIDATS])


def _par_collegues(
    fiches: List[FicheCollegue],
    regle: str,
    ou: str,
    poste: str,
    cadre: bool,
    ref: Dict[str, Rubrique],
    desaccord: bool = False,
) -> Proposition:
    compte = Counter(f.code for f in fiches)
    n = len(fiches)
    if len(compte) == 1 and not desaccord:
        code = fiches[0].code
        rubrique = ref[code]
        if n == 1:
            raison = f"Même poste et même statut qu'1 collègue {ou}, en {code}."
        else:
            raison = f"Même poste et même statut que {n} collègues {ou}, tous en {code}."
        if rubrique.ecap and n < SEUIL_ECAP:
            candidat = Candidat(
                code,
                rubrique.libelle,
                raison + " Code ECAP : il réduit la contribution OETH ; Martine ne le pose "
                "pas sur l'avis d'un seul collègue.",
                True,
            )
            return Proposition(
                code=None,
                sur=False,
                raison="Code ECAP trouvé chez un seul collègue : à confirmer.",
                regle=regle,
                nb_collegues=n,
                candidats=_completer([candidat], _candidats_metiers(poste, cadre, ref)),
                ecap=True,
            )
        if regle == "b" and not _insee_confirme(poste, rubrique):
            # Le 05/11/2026, un collègue d'une autre société a donné « Soudeurs manuels » à des
            # opérateurs de pliage et « méthodes » à des responsables qualité.
            insee = _par_metiers(poste, cadre, ref)
            if insee.sur:
                return insee
            return Proposition(
                code=None,
                sur=False,
                raison=f"{raison} L'Insee ne range pas ce poste dans ce code : à confirmer.",
                regle=regle,
                nb_collegues=n,
                candidats=_completer(
                    [Candidat(code, rubrique.libelle, raison, rubrique.ecap)],
                    _candidats_metiers(poste, cadre, ref),
                ),
                ecap=rubrique.ecap,
            )
        return Proposition(
            code=code,
            sur=True,
            raison=raison,
            regle=regle,
            nb_collegues=n,
            candidats=(Candidat(code, rubrique.libelle, raison, rubrique.ecap),),
            ecap=rubrique.ecap,
        )
    candidats = [
        Candidat(
            code,
            ref[code].libelle,
            f"{k} collègue{'s' if k > 1 else ''} sur {n} {ou}, au même poste, en {code}.",
            ref[code].ecap,
        )
        for code, k in compte.most_common()
    ]
    return Proposition(
        code=None,
        sur=False,
        raison=f"Les collègues {ou} au même poste n'ont pas tous le même code.",
        regle=regle,
        nb_collegues=n,
        candidats=_completer(candidats[:MAX_CANDIDATS], _candidats_metiers(poste, cadre, ref)),
        ecap=False,
    )


# --- c) métiers Insee ------------------------------------------------------------------


@dataclass(frozen=True)
class _Metier:
    code: str
    metier: str
    #: 0 profession typique, 1 assimilée, 2 exclue (son code « voir »).
    rang: int
    mots: Tuple[str, ...]
    secteur: bool
    #: Tous les mots du métier, précisions comprises : départagent les métiers proches.
    mots_complets: Tuple[str, ...] = ()


_INDEX: Dict[int, List[_Metier]] = {}


def _proposable(code: str, ref: Dict[str, Rubrique]) -> bool:
    rubrique = ref.get(code)
    return bool(rubrique) and code != "9999" and rubrique.groupe in "3456" and not rubrique.public


def _index(ref: Dict[str, Rubrique]) -> List[_Metier]:
    if id(ref) not in _INDEX:
        metiers: List[_Metier] = []

        def ajouter(code: str, metier: str, rang: int) -> None:
            if not _proposable(code, ref):
                return
            if _PUBLIC.search(metier) and "sauf" not in metier.lower():
                return
            mots = tuple(mots_metier(tete(metier)))
            if mots:
                metiers.append(
                    _Metier(
                        code,
                        metier,
                        rang,
                        mots,
                        bool(_SECTEUR.search(metier)),
                        tuple(mots_metier(metier)),
                    )
                )

        for code, rubrique in ref.items():
            for metier in rubrique.typiques:
                ajouter(code, metier, 0)
            for metier in rubrique.assimilees:
                ajouter(code, metier, 1)
            for exclusion in rubrique.exclues:
                for voir in exclusion.voir:
                    ajouter(voir, exclusion.libelle, 2)
        _INDEX[id(ref)] = metiers
    return _INDEX[id(ref)]


def _meme_mot(titre: str, metier: str, prefixe: bool) -> bool:
    return titre == metier or (prefixe and len(titre) >= 3 and metier.startswith(titre))


def _meme_racine(a: str, b: str) -> bool:
    """« industriel » et « industrie » : les six premières lettres suffisent."""
    return a == b or (len(a) >= 6 and len(b) >= 6 and a[:6] == b[:6])


def _bonus(titre: List[str], m: _Metier) -> int:
    return sum(1 for t in titre if any(_meme_racine(t, x) for x in m.mots_complets))


def _chercher(
    poste: str, cadre: bool, ref: Dict[str, Rubrique]
) -> Tuple[List[_Metier], List[_Metier]]:
    """Les métiers égaux à l'intitulé, puis les métiers proches, du plus proche au moins proche."""
    titre = mots_metier(poste)
    if not titre:
        return [], []
    coupe = len(str(poste or "").strip()) >= _LONGUEUR_COUPEE
    dernier = len(titre) - 1
    groupes = "3" if cadre else "456"
    exacts: List[_Metier] = []
    proches: List[Tuple[int, _Metier]] = []
    for m in _index(ref):
        if m.code[0] not in groupes:
            continue
        if len(m.mots) == len(titre) and all(
            _meme_mot(titre[i], m.mots[i], coupe and i == dernier) for i in range(len(titre))
        ):
            exacts.append(m)
            continue
        dans_titre = [
            any(_meme_mot(t, w, coupe and i == dernier) for i, t in enumerate(titre)) for w in m.mots
        ]
        titre_dedans = [
            any(_meme_mot(t, w, coupe and i == dernier) for w in m.mots) for i, t in enumerate(titre)
        ]
        if not (all(dans_titre) or all(titre_dedans)):
            continue
        communs = [t for t, ok in zip(titre, titre_dedans) if ok]
        # Un métier plus long que l'intitulé n'a qu'un mot de plus : « Agent de maîtrise de
        # production » reste proche d'« agent de production », « Agent de production
        # informatique de la Poste » ne l'est plus.
        if not all(dans_titre) and len(m.mots) - len(communs) > 1:
            continue
        if len(communs) >= 2 or (len(communs) == 1 and communs[0] not in _GENERIQUES):
            proches.append((len(communs), m))
    exacts.sort(key=lambda m: (-_bonus(titre, m), m.secteur, m.rang))
    proches.sort(key=lambda p: (-p[0], -_bonus(titre, p[1]), p[1].secteur, p[1].rang))
    tries = [m for _, m in proches]
    # Les métiers trouvés sur le reste viennent après : « Directeur d'études » (enseignement)
    # ne doit pas passer devant « Responsable bureau d'études » pour un « Responsable études ».
    reste = _par_le_reste(titre, coupe, ref, deja=exacts + tries) if cadre else []
    return exacts, tries + reste


def _par_le_reste(
    titre: list[str], coupe: bool, ref: dict[str, Rubrique], deja: list[_Metier]
) -> list[_Metier]:
    """Un cadre : les mots génériques (« responsable », « directeur »…) ne bloquent plus la
    recherche, qui se fait sur le reste de l'intitulé. « Responsable communication » trouve
    « Directeur de la communication » : le métier n'a, hors mots génériques, que les mots du
    reste (MAJI, 03/12). Un mot de plus de part ou d'autre (« Reporter d'image » pour
    « Responsable image ») et le métier n'est pas proposé : la liste reste à choisir."""
    dernier = len(titre) - 1
    utiles = [(i, t) for i, t in enumerate(titre) if t not in _GENERIQUES]
    if not utiles or len(utiles) == len(titre):
        return []

    def meme(i: int, t: str, w: str) -> bool:
        return _meme_mot(t, w, coupe and i == dernier)

    vus = {id(m) for m in deja}
    trouves: list[_Metier] = []
    for m in _index(ref):
        if m.code[0] != "3" or id(m) in vus:
            continue
        siens = [w for w in m.mots if w not in _GENERIQUES]
        if siens and all(any(meme(i, t, w) for w in siens) for i, t in utiles) and all(
            any(meme(i, t, w) for i, t in utiles) for w in siens
        ):
            trouves.append(m)
    generiques = {t for t in titre if t in _GENERIQUES}
    trouves.sort(
        key=lambda m: (-len(generiques & set(m.mots)), -_bonus(titre, m), m.secteur, m.rang)
    )
    return trouves


def _insee_confirme(poste: str, rubrique: Rubrique) -> bool:
    """Un mot du poste, hors mots génériques, figure dans l'intitulé de la rubrique ou ses métiers."""
    mots = [m for m in mots_metier(poste) if m not in _GENERIQUES]
    connus = {
        w for texte in (rubrique.libelle, *rubrique.typiques, *rubrique.assimilees)
        for w in mots_metier(texte)
    }
    return any(_meme_racine(m, w) for m in mots for w in connus)


def _candidat(m: _Metier, ref: Dict[str, Rubrique], proche: bool) -> Candidat:
    debut = "Métier Insee proche" if proche else "Métier Insee"
    return Candidat(m.code, ref[m.code].libelle, f"{debut} : « {m.metier} ».", ref[m.code].ecap)


def _candidats_metiers(poste: str, cadre: bool, ref: Dict[str, Rubrique]) -> List[Candidat]:
    exacts, proches = _chercher(poste, cadre, ref)
    return [_candidat(m, ref, False) for m in exacts] + [_candidat(m, ref, True) for m in proches]


def _precision_lisible(metier: str) -> bool:
    """Après la virgule, l'Insee précise le niveau (« ouvrier qualifié », « employé »…), que
    l'intitulé du poste ne dit pas ; seul « cadre » ou « non cadre » se lit dans le statut."""
    if "," not in metier:
        return True
    return metier.split(",", 1)[1].strip().lower() in ("cadre", "non cadre")


def _par_metiers(poste: str, cadre: bool, ref: Dict[str, Rubrique]) -> Proposition:
    exacts, proches = _chercher(poste, cadre, ref)
    codes_exacts = {m.code for m in exacts}
    # Sûre seulement pour un métier exact, sans secteur ni niveau à deviner, à un seul code,
    # hors code ECAP (il baisse la contribution OETH : jamais posé sans collègues). Un apprenti
    # l'est seulement si l'Insee nomme ce métier d'apprenti (« Apprenti boulanger », 683a) :
    # un métier de qualifié ne vaut pas pour lui.
    apprenti_nomme = all(m.mots[:1] == ("apprenti",) for m in exacts)
    if (
        len(codes_exacts) == 1
        and ("apprenti" not in mots_metier(poste) or apprenti_nomme)
        and not any(m.secteur or not _precision_lisible(m.metier) for m in exacts)
        and not ref[exacts[0].code].ecap
    ):
        m = exacts[0]
        raison = f"Métier Insee : « {m.metier} » (rubrique {m.code})."
        rubrique = ref[m.code]
        return Proposition(
            code=m.code,
            sur=True,
            raison=raison,
            regle="c",
            nb_collegues=0,
            candidats=(Candidat(m.code, rubrique.libelle, raison, rubrique.ecap),),
            ecap=rubrique.ecap,
        )
    candidats = _completer(
        [], [_candidat(m, ref, False) for m in exacts] + [_candidat(m, ref, True) for m in proches]
    )
    if not candidats:
        # Un cadre : la liste s'ouvre sur les codes des cadres (groupe 3, écran du code PCS).
        ou = "parmi les codes des cadres (groupe 3), en tête de la liste" if cadre else "dans la liste"
        return Proposition(
            code=None,
            sur=False,
            raison=f"Aucun collègue au même poste, aucun métier Insee proche : choisissez le code {ou}.",
            regle=None,
            nb_collegues=0,
            candidats=(),
            ecap=False,
        )
    return Proposition(
        code=None,
        sur=False,
        raison="Aucun collègue au même poste : codes proches d'après les métiers de l'Insee.",
        regle="c",
        nb_collegues=0,
        candidats=candidats,
        ecap=False,
    )


def _par_metier_prepare(
    prepare: str, cadre: bool, ref: dict[str, Rubrique], nomme: Proposition | None
) -> Proposition:
    """Un apprenti sans métier « Apprenti … » exact : les codes du métier qu'il prépare."""
    if not prepare:
        return Proposition(
            code=None,
            sur=False,
            raison="Apprenti : son code suit le métier qu'il prépare, que l'intitulé du poste ne "
            "dit pas. Écrivez-le (par exemple « Apprenti boulanger »), ou choisissez le code "
            "dans la liste.",
            regle=None,
            nb_collegues=0,
            candidats=(),
            ecap=False,
        )
    # D'abord les métiers « Apprenti … » proches que l'Insee nomme, puis ceux du métier préparé.
    nommes = [c for c in (nomme.candidats if nomme else ()) if "« Apprenti" in c.raison]
    exacts, proches = _chercher(prepare, cadre, ref)
    candidats = _completer(
        nommes,
        [_candidat(m, ref, False) for m in exacts] + [_candidat(m, ref, True) for m in proches],
    )
    if not candidats:
        return Proposition(
            code=None,
            sur=False,
            raison=f"Apprenti : son code suit le métier qu'il prépare (« {prepare} »), que les "
            "métiers de l'Insee ne retrouvent pas. Choisissez le code dans la liste.",
            regle=None,
            nb_collegues=0,
            candidats=(),
            ecap=False,
        )
    return Proposition(
        code=None,
        sur=False,
        raison=f"Apprenti : son code suit le métier qu'il prépare (« {prepare} »). Codes de ce "
        "métier d'après l'Insee, à confirmer.",
        regle="c",
        nb_collegues=0,
        candidats=candidats,
        ecap=False,
    )
