"""
Modèles d'entretien prêts à l'emploi, ajoutés par la société d'un clic.

Une société qui en ajoute un en reçoit une copie : elle change ensuite les
questions dans son écran, sans toucher à ce fichier. Aucune année ni aucun nom de
société dans les textes : un modèle sert d'une année à l'autre.

Textes ouverts le 28/12/2026 :
- article L. 6315-1 du Code du travail (version en vigueur au 31/12/2025) :
  entretien de parcours professionnel tous les quatre ans, état des lieux tous les
  huit ans, entretien proposé au retour d'une longue absence ;
- article L. 3121-65 du Code du travail : l'entretien annuel du forfait jours porte
  sur la charge et l'organisation du travail, l'articulation avec la vie personnelle
  et la rémunération.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.interview_templates.schemas.requests import (
    InterviewTemplateCreate,
    QuestionType,
    TemplateQuestionCreate,
    TemplateSectionCreate,
)

ECHELLE = ["A", "B", "C"]
LEGENDE_ECHELLE = "A = atteint, B = partiellement atteint, C = non atteint"


@dataclass(frozen=True)
class ModeleFourni:
    """Un modèle fourni par Martine : ce qu'il contient et à quoi il sert."""

    cle: str
    description: str
    contenu: InterviewTemplateCreate


def _q(
    label: str,
    question_type: QuestionType = "textarea",
    options: list[str] | None = None,
) -> TemplateQuestionCreate:
    return TemplateQuestionCreate(
        label=label, question_type=question_type, options=options
    )


def _note(label: str) -> TemplateQuestionCreate:
    """Un indicateur noté A, B ou C."""
    return _q(label, "single_select", list(ECHELLE))


def _oui_non(label: str) -> TemplateQuestionCreate:
    return _q(label, "boolean")


def _sections(
    *sections: tuple[str, list[TemplateQuestionCreate]],
) -> list[TemplateSectionCreate]:
    return [
        TemplateSectionCreate(
            title=titre,
            position=i,
            questions=[
                q.model_copy(update={"position": j}) for j, q in enumerate(questions)
            ],
        )
        for i, (titre, questions) in enumerate(sections)
    ]


_COMPETENCES_PROFESSIONNELLES = [
    _note(
        "Autonomie : prendre en charge l'ensemble des missions de son poste de travail"
    ),
    _note(
        "Polyvalence : occuper d'autres postes en fonction des contraintes de l'entreprise"
    ),
    _note("Initiative : prendre des initiatives"),
    _note(
        "Sécurité : respecter la réglementation, les normes et les procédures en vigueur"
    ),
    _note("Apprentissage : comprendre les consignes et les techniques, et se former"),
    _note("Propreté et entretien : respecter son poste de travail et son matériel"),
    _note("Communication : rendre compte et s'exprimer de manière claire"),
]

_QUALITES_RELATIONNELLES = [
    _note("Dialogue : écoute et ouverture"),
    _note("Cohésion : travailler en équipe"),
    _note("Respect : qualité de la relation avec la hiérarchie et les collaborateurs"),
    _note(
        "Sens du client (fournisseurs, visiteurs, prestataires) : qualité de la relation au public"
    ),
    _note(
        "Qualité de vie au travail : se sentir satisfait et épanoui dans et par le travail"
    ),
]

_ENCADREMENT = [
    _note("Challenge : fixer des objectifs et mobiliser les ressources"),
    _note(
        "Leadership : gérer l'activité, déléguer, contrôler et prendre des décisions"
    ),
    _note(
        "Prévention et gestion des conflits : prévenir, arbitrer et gérer les conflits"
    ),
    _note("Management : manager les collaborateurs"),
    _note(
        "Attitude : adopter un comportement en relation avec les responsabilités exercées"
    ),
]

_COMPETENCES_MANAGERIALES = [
    _note(
        "Leadership et autorité : donner une vision claire et objective de ce dont la société "
        "et le service ont besoin pour réussir ; assumer son rôle de responsable en amenant "
        "ses collaborateurs à accomplir une tâche et à atteindre les objectifs fixés"
    ),
    _note(
        "Développement des compétences : favoriser l'apprentissage en repérant "
        "personnellement les talents et en les développant"
    ),
    _note(
        "Aptitude à motiver et à mobiliser : encourager par ses actions l'atteinte des "
        "objectifs de ses collaborateurs ; donner envie de se dépasser et créer un climat "
        "favorable à la mobilisation et à la motivation des équipes"
    ),
    _note(
        "Attitude pédagogique : favoriser la transmission du savoir et du savoir-faire, avec "
        "de bonnes qualités de formateur"
    ),
    _note(
        "Approche orientée client : privilégier les actions qui répondent aux besoins des "
        "clients internes et externes"
    ),
    _note(
        "Innovation et jugement commercial : piloter les changements et trouver des solutions "
        "commerciales"
    ),
    _note(
        "Anticipation : penser et prévoir à l'avance les situations et les évolutions futures"
    ),
    _note(
        "Sens organisationnel : organiser les activités de son service pour améliorer la "
        "qualité et la rentabilité"
    ),
    _note("Délégation : confier des responsabilités aux autres, tout en pilotant"),
    _note(
        "Esprit de décision : arbitrer entre différentes priorités, choisir et assumer ses "
        "décisions"
    ),
    _note("Résolution de problème : trouver des solutions adaptées"),
    _note(
        "Aptitude managériale : communiquer positivement à ses collaborateurs les décisions "
        "stratégiques importantes pour la société et le service ; faire adhérer ses équipes à "
        "la politique de l'entreprise"
    ),
]


def _entretien_annuel(
    titre_critere_3: str, critere_3: list[TemplateQuestionCreate]
) -> list[TemplateSectionCreate]:
    """La trame commune aux entretiens annuels : seul le troisième critère change."""
    return _sections(
        (
            "Informations générales",
            [
                _q("Entretien mené par", "text"),
                _q("Service", "text"),
            ],
        ),
        ("Missions principales du poste", [_q("Missions principales du poste")]),
        (
            f"Bilan de l'année écoulée ({LEGENDE_ECHELLE})",
            [
                _q(
                    "Rappel des objectifs de l'année écoulée : pour chacun, A, B ou C, et "
                    "commentaires"
                )
            ],
        ),
        (
            f"Compétences professionnelles et techniques ({LEGENDE_ECHELLE})",
            _COMPETENCES_PROFESSIONNELLES,
        ),
        (f"Qualités relationnelles ({LEGENDE_ECHELLE})", _QUALITES_RELATIONNELLES),
        (f"{titre_critere_3} ({LEGENDE_ECHELLE})", critere_3),
        (
            "Réussites et difficultés de l'année",
            [
                _q("D'après vous, quels ont été vos points forts cette année ?"),
                _q("Quelles ont été vos difficultés cette année ?"),
                _q("Quels pourraient être les axes d'amélioration ?"),
            ],
        ),
        (
            "Appréciation générale sur la maîtrise du poste",
            [
                _q(
                    "Selon le responsable hiérarchique, la maîtrise du poste est",
                    "single_select",
                    [
                        "Très satisfaisante",
                        "Satisfaisante",
                        "À développer",
                        "Insuffisante",
                    ],
                ),
                _q("Ressenti général du collaborateur"),
                _q("Ressenti général du responsable hiérarchique"),
            ],
        ),
        (
            "L'année à venir",
            [
                _oui_non(
                    "Pensez-vous pouvoir continuer à exercer votre activité dans les mêmes "
                    "conditions ?"
                ),
                _q(
                    "Si non, quels types d'aménagements pensez-vous nécessaires ? (horaires, "
                    "ergonomie de votre poste ou autres)"
                ),
                _oui_non("Recommanderiez-vous l'entreprise autour de vous ?"),
                _q("Définition de vos objectifs pour l'année à venir"),
            ],
        ),
    )


def _informations_du_parcours() -> tuple[str, list[TemplateQuestionCreate]]:
    return (
        "Informations générales",
        [
            _q("Entretien mené par (nom, prénom, fonction)", "text"),
            _q("En présence de (nom, prénom, fonction)", "text"),
            _q("Service ou département", "text"),
            _q("Date d'accession au poste actuel", "date"),
            _q("Classification actuelle", "text"),
        ],
    )


MODELES_FOURNIS: tuple[ModeleFourni, ...] = (
    ModeleFourni(
        cle="annuel_collaborateur",
        description="Bilan de l'année, compétences notées A, B ou C, objectifs à venir.",
        contenu=InterviewTemplateCreate(
            name="Entretien annuel collaborateur",
            interview_type="annual_performance",
            sections=_entretien_annuel(
                "Capacité d'encadrement ou à exercer des fonctions d'un niveau supérieur",
                _ENCADREMENT,
            ),
        ),
    ),
    ModeleFourni(
        cle="annuel_cadre",
        description=(
            "Bilan de l'année, compétences notées A, B ou C dont douze managériales, "
            "objectifs à venir."
        ),
        contenu=InterviewTemplateCreate(
            name="Entretien annuel cadre",
            interview_type="annual_cadres",
            sections=_entretien_annuel(
                "Compétences managériales", _COMPETENCES_MANAGERIALES
            ),
        ),
    ),
    ModeleFourni(
        cle="suivi_forfait_jours",
        description=(
            "Charge de travail, repos, vie personnelle et rémunération des salariés au "
            "forfait jours."
        ),
        contenu=InterviewTemplateCreate(
            name="Suivi annuel du forfait jours",
            interview_type="annual_forfait_jour",
            sections=_sections(
                (
                    "Charge et organisation du travail",
                    [
                        _q(
                            "Rencontrez-vous des difficultés en termes de charge et "
                            "d'organisation de votre travail ? Si oui, lesquelles ?"
                        ),
                    ],
                ),
                (
                    "Repos",
                    [
                        _q(
                            "Avez-vous la possibilité de respecter vos temps de repos quotidien "
                            "et hebdomadaire obligatoires ?"
                        ),
                        _q(
                            "Vos jours de repos au titre du forfait jours ont-ils été pris ? "
                            "Sinon, pourquoi ?"
                        ),
                    ],
                ),
                (
                    "Vie personnelle et rémunération",
                    [
                        _q(
                            "Votre activité professionnelle s'articule-t-elle bien avec votre "
                            "vie personnelle ?"
                        ),
                        _q(
                            "Votre rémunération vous paraît-elle en rapport avec votre charge "
                            "de travail ?"
                        ),
                    ],
                ),
                (
                    "Autres sujets et rappels",
                    [
                        _q("Autres sujets à aborder"),
                        _oui_non(
                            "Rappel fait : vous pouvez demander à tout moment un entretien "
                            "individuel avec votre supérieur (droit d'alerte)"
                        ),
                        _oui_non(
                            "Rappel fait : la charte de l'entreprise sur le droit à la "
                            "déconnexion, si elle existe"
                        ),
                    ],
                ),
            ),
        ),
    ),
    ModeleFourni(
        cle="retour_longue_absence",
        description=(
            "Au retour d'un congé maternité, d'un congé parental, d'un long arrêt ou d'une "
            "autre longue absence."
        ),
        contenu=InterviewTemplateCreate(
            name="Entretien de reprise après une longue absence",
            interview_type="return_absence",
            sections=_sections(
                (
                    "Nature de l'absence",
                    [
                        _q(
                            "Nature de l'absence",
                            "single_select",
                            [
                                "Congé maternité",
                                "Congé parental d'éducation ou d'adoption",
                                "Congé supplémentaire de naissance",
                                "Congé de proche aidant",
                                "Congé sabbatique",
                                "Congé création ou reprise d'entreprise",
                                "Congé sans solde",
                                "Arrêt longue maladie",
                                "Maladie professionnelle",
                                "Accident du travail",
                                "Fin d'un mandat syndical",
                                "Autre",
                            ],
                        ),
                    ],
                ),
                _informations_du_parcours(),
                (
                    "Réintégration au sein de l'équipe",
                    [
                        _q(
                            "Comment vous sentez-vous ? Comment envisagiez-vous votre reprise ? "
                            "(ne rien noter sur l'état de santé)"
                        ),
                        _q(
                            "Comment imaginiez-vous votre retour au poste, votre réintégration "
                            "dans l'équipe ? Aviez-vous des appréhensions particulières ?"
                        ),
                    ],
                ),
                (
                    "Contexte du service",
                    [
                        _q(
                            "Explications sur l'organisation mise en place pendant l'absence "
                            "pour la continuité du service (fonctionnement, répartition des "
                            "tâches)"
                        ),
                    ],
                ),
                (
                    "Projet professionnel",
                    [
                        _q(
                            "À plus ou moins long terme, comment envisagez-vous la suite de "
                            "votre carrière professionnelle ? (projets, évolution de carrière, "
                            "objectifs)"
                        ),
                        _q(
                            "Quelles seraient les principales contraintes personnelles ou "
                            "professionnelles susceptibles de freiner leur réalisation ?"
                        ),
                        _q(
                            "Selon vous, quels seraient les moyens à mobiliser et les actions ou "
                            "formations à prévoir pour mener à bien vos projets ?"
                        ),
                    ],
                ),
                (
                    "Compétences, formation et CPF",
                    [
                        _q(
                            "Compétences et qualifications utilisées dans le poste, et leur "
                            "évolution possible au vu des changements de l'entreprise"
                        ),
                        _q(
                            "Besoins de formation, pour le poste actuel ou pour un projet "
                            "personnel"
                        ),
                        _oui_non(
                            "Information donnée sur le compte personnel de formation (CPF) et "
                            "le conseil en évolution professionnelle"
                        ),
                    ],
                ),
                (
                    "Conclusion et observations complémentaires",
                    [_q("Conclusion et observations complémentaires")],
                ),
            ),
        ),
    ),
    ModeleFourni(
        cle="etat_des_lieux_parcours",
        description=(
            "Le récapitulatif du parcours, tous les huit ans : il remplace le bilan à six ans."
        ),
        contenu=InterviewTemplateCreate(
            name="État des lieux du parcours professionnel",
            interview_type="competency_6ans",
            sections=_sections(
                _informations_du_parcours(),
                (
                    "Les entretiens professionnels réalisés",
                    [
                        _q("Premier entretien : date et commentaires", "text"),
                        _q("Deuxième entretien : date et commentaires", "text"),
                        _q("Troisième entretien : date et commentaires", "text"),
                        _q("Autres entretiens : dates et commentaires"),
                    ],
                ),
                (
                    "Les formations suivies",
                    [
                        _q(
                            "Pour chaque formation : intitulé, obligatoire (O) ou non (NO), date "
                            "de début, date de fin, commentaires"
                        ),
                        _q(
                            "Commentaires sur les formations (efficacité, utilité, compétences "
                            "développées)"
                        ),
                    ],
                ),
                (
                    "Progression professionnelle ou salariale",
                    [
                        _q(
                            "Postes occupés : intitulé, date de prise de poste, finalité du poste"
                        ),
                        _q(
                            "Salaire brut annuel et durée du travail au 31 décembre d'il y a "
                            "huit ans (ou à l'embauche, si elle est plus récente)",
                            "text",
                        ),
                        _q(
                            "Salaire brut annuel et durée du travail au 31 décembre dernier",
                            "text",
                        ),
                        _q("Évolution du salaire en %", "text"),
                        _q("Commentaires sur la progression"),
                    ],
                ),
                (
                    "Les éléments de certification acquis",
                    [
                        _q(
                            "Pour chaque certification : intitulé, modalité (VAE, formation), "
                            "date d'obtention"
                        ),
                        _q("Commentaires sur les certifications"),
                    ],
                ),
                (
                    "Projets professionnels envisagés",
                    [
                        _q("Projets envisagés"),
                        _q(
                            "Observations et actions préconisées par le manager ou la RH"
                        ),
                    ],
                ),
            ),
        ),
    ),
)


def _cle_de_nom(nom: str) -> str:
    return " ".join(nom.split()).casefold()


def modeles_a_ajouter(noms_actifs: list[str]) -> list[ModeleFourni]:
    """Les modèles fournis que la société n'a pas déjà parmi ses modèles actifs."""
    deja = {_cle_de_nom(n) for n in noms_actifs}
    return [m for m in MODELES_FOURNIS if _cle_de_nom(m.contenu.name) not in deja]


def modele_fourni(cle: str) -> ModeleFourni | None:
    return next((m for m in MODELES_FOURNIS if m.cle == cle), None)
