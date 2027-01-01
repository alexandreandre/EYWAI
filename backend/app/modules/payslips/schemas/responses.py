"""
Schémas de réponse du module payslips.

Structure alignée sur schemas.payslip (legacy). Migration : remplacer les usages
par ces schémas puis retirer l'ancien fichier.
"""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel


class LigneCorrigeeInfo(BaseModel):
    """Une famille de ligne corrigée à la main sur le bulletin (capteur du mois)."""

    famille: str
    libelle: str


class PayslipInfo(BaseModel):
    """Ligne de liste de bulletins (moi, employé, etc.)."""

    id: str
    name: str
    month: int
    year: int
    url: str
    preview_url: str = ""
    net_a_payer: float | None = None
    warnings: list[str] = []
    #: Code de chaque message de `warnings` et `points_a_arbitrer` (message → code) :
    #: le lien vers l'écran où l'alerte se corrige.
    codes_des_alertes: dict[str, str] = {}
    #: Parmi `warnings`, les alertes que le moteur dit critiques (bulletin qu'il sait
    #: faux) : elles écartent le bulletin de « Valider les bulletins prêts ».
    alertes_critiques: list[str] = []
    #: Points à arbitrer par la RH (plafond transport…) : pas des alertes.
    points_a_arbitrer: list[str] = []
    #: Règles de comparaison (R03…) acquittées ou ignorées par la RH sur ce bulletin.
    alertes_acquittees: list[str] = []
    #: « importe » : bulletin repris de l'ancien logiciel, intouchable.
    origine: str = "calcule"
    #: true = une donnée du bulletin a changé depuis le calcul ; false = à jour ;
    #: null = bulletin d'avant l'empreinte, repris ou d'un ancien contrat.
    a_recalculer: bool | None = None
    #: Ce qui a changé, dit simplement (« La mutuelle a changé… ») ; None si rien.
    raison_a_recalculer: str | None = None
    #: Validé aux données changées, recalculé au bac à sable : verdict en attente.
    a_verifier: bool | None = None
    salaire_brut: float | None = None
    heures_sup: float | None = None
    #: Frais professionnels remboursés, compris dans le net.
    frais_professionnels: float = 0.0
    #: « valide » ou « brouillon » ; la paie du mois montre « Validé » sur la ligne.
    status: str | None = None
    manually_edited: bool = False
    edit_count: int = 0
    edited_at: datetime | None = None
    edited_by: str | None = None
    #: Cotisations régularisées à la main (libellés). Sans ce champ déclaré, la
    #: réponse le retirait et la liste de contrôle ne le voyait jamais.
    regularisations: list[str] = []
    #: Lignes corrigées à la main, une par famille de code.
    lignes_corrigees: list[LigneCorrigeeInfo] = []
    #: Corrections qui ne trouvent plus leur ligne : le bulletin ne se valide pas.
    corrections_en_attente: int = 0
    #: Mois à deux contrats (D3) : le bulletin du contrat rangé porte sa clé et
    #: la fin de ce contrat ; nuls pour le contrat de la fiche.
    contract_period_id: str | None = None
    contrat_jusqu_au: str | None = None


class InternalNote(BaseModel):
    """Note interne sur un bulletin."""

    id: str
    author_id: str
    author_name: str
    timestamp: datetime
    content: str


class ApercuRestauration(BaseModel):
    """Ce que restaurer une version ferait au bulletin du moment, dit avant de confirmer."""

    reviennent: list[str] = []
    remplacees: list[str] = []
    retirees: list[str] = []


class HistoryEntry(BaseModel):
    """Entrée d'historique d'édition d'un bulletin."""

    version: int
    edited_at: datetime
    # Absents quand la version a été archivée par une régénération sans
    # utilisateur connu (script, backtest) : l'écran affiche « Système ».
    edited_by: str | None = None
    edited_by_name: str | None = None
    changes_summary: str
    previous_payslip_data: dict[str, Any]
    #: Lien vers le PDF de cette version (signé à la lecture quand le PDF est gardé).
    previous_pdf_url: str | None = None
    pdf_storage_path: str | None = None
    #: Ce que la version contient de ce qu'une restauration rétablit : son intitulé.
    contenu: list[str] | None = None
    #: Ce que sa restauration ferait au bulletin du moment ; absent si illisible.
    restauration: ApercuRestauration | None = None


class ExportDuMois(BaseModel):
    """Un export déjà fait pour le mois du bulletin."""

    type: str
    libelle: str
    date: str
    #: Un bulletin du mois a été recalculé, supprimé ou ajouté depuis : à refaire.
    a_refaire: bool = False


class PayslipDetail(BaseModel):
    """Détail complet d'un bulletin (dont payslip_data, cumuls, historique)."""

    id: str
    employee_id: str
    company_id: str
    name: str
    month: int
    year: int
    url: str
    preview_url: str = ""
    pdf_storage_path: str
    payslip_data: dict[str, Any]
    manually_edited: bool = False
    edit_count: int = 0
    edited_at: datetime | None = None
    edited_by: str | None = None
    internal_notes: list[InternalNote] = []
    pdf_notes: str | None = None
    edit_history: list[HistoryEntry] = []
    cumuls: dict[str, Any] | None = None
    status: str = "brouillon"
    validated_at: datetime | None = None
    validated_by: str | None = None
    #: Dernière mise à jour : l'écran la renvoie avec une correction, qui est
    #: refusée si le bulletin a changé entre-temps.
    updated_at: datetime | None = None
    #: Date du dernier calcul : l'onglet « Corriger » montre les saisies du mois
    #: enregistrées depuis, pas encore sur le bulletin.
    generated_at: datetime | None = None
    period_edit_locked: bool = False
    manual_edit_locked: bool = False
    manual_edit_lock_reason: str | None = None
    manual_edit_lock_until: date | None = None
    #: Jour où le salarié reçoit ce bulletin validé (D5) ; None pour un brouillon.
    remis_le: date | None = None
    #: Mois à deux contrats (D3) : le contrat rangé de ce bulletin, nul pour le
    #: contrat de la fiche. La régénération le renvoie.
    contract_period_id: str | None = None
    #: Remis : le salarié le voit, il ne se modifie plus (D4) sans être débloqué.
    bulletin_remis: bool = False
    #: Validé et calculé par Martine : « Débloquer le bulletin » est proposé à la RH.
    peut_etre_debloque: bool = False
    #: Phrase à afficher quand le mois précédent a changé depuis le calcul de
    #: ce bulletin (cumuls qui ne se suivent plus) ; None sinon.
    a_regenerer: str | None = None
    #: true = à recalculer ; false = à jour ; null = inconnu (pas d'empreinte).
    a_recalculer: bool | None = None
    #: Ce qui a changé dans ses entrées (« La mutuelle a changé… ») ; None si
    #: rien — le mois d'avant se dit par `a_regenerer`.
    raison_a_recalculer: str | None = None
    #: Validé aux données changées, recalculé au bac à sable : verdict en attente.
    a_verifier: bool | None = None
    #: Brut, net, heures sup et absences vs le bulletin du mois précédent.
    comparaison_mois_dernier: dict[str, Any] | None = None
    #: Exports déjà faits pour le mois (type, libellé, date) : à refaire après
    #: une correction. Vide pour le salarié.
    exports_du_mois: list[ExportDuMois] = []


AlertLevelResponse = Literal["CRITIQUE", "AVERTISSEMENT", "INFO"]


class PayslipAlertResponse(BaseModel):
    """Alerte de comparaison ou de tendance."""

    rule_id: str
    level: AlertLevelResponse
    message: str
    field: str
    value_n: float
    value_n1: float
    delta_pct: float
    status: str = "active"
    acquitted_by: str | None = None
    acquitted_at: str | None = None
    comment: str | None = None
    unite: str = "eur"  # eur | h | nombre : comment afficher value_n et value_n1


class ComparisonLineResponse(BaseModel):
    """Ligne de comparaison d'agrégats."""

    libelle: str
    value_n: float | None = None
    value_n1: float | None = None
    delta_abs: float | None = None
    delta_pct: float | None = None
    alert_level: AlertLevelResponse | None = None
    unite: str = "eur"  # eur | h


class ComparisonResultResponse(BaseModel):
    """Résultat complet comparaison N vs N-1."""

    bulletin_n_id: str
    bulletin_n1_id: str | None = None
    month_n: int
    year_n: int
    month_n1: int | None = None
    year_n1: int | None = None
    lines: list[ComparisonLineResponse]
    alerts: list[PayslipAlertResponse]
    has_critical: bool


class TrendMonthResponse(BaseModel):
    """Point mensuel pour la tendance."""

    month: int
    year: int
    payslip_id: str
    salaire_brut: float
    net_a_payer: float
    total_cotisations: float
    alerts: list[PayslipAlertResponse]


class TrendResponse(BaseModel):
    """Tendance sur les bulletins validés précédents."""

    employee_id: str
    months: list[TrendMonthResponse]


class PayslipEditResponse(BaseModel):
    """Réponse après édition d'un bulletin."""

    status: str
    message: str
    payslip: PayslipDetail
    new_pdf_url: str | None = None
    #: Vrai quand le moteur a recalculé le bulletin après les corrections.
    recalcule: bool = False
    #: Présent si le moteur n'a pas pu recalculer : les variables du mois sont
    #: écrites, le bulletin est marqué « recalcul en attente ». Sans cette
    #: déclaration, FastAPI retirerait le champ.
    recalcul_erreur: str | None = None
    #: Le refus structuré du recalcul (`{code, message, **details}`, le même
    #: que la génération rend en HTTP), pour que l'écran propose la sortie :
    #: « effacer ces heures » pour `heures_sur_jour_d_arret`, par exemple.
    recalcul_refus: dict[str, Any] | None = None
    #: Le même signal que « Régénérer » : alertes du recalcul, et le mois
    #: suivant s'il part des cumuls que la correction a changés.
    warnings: list[Any] = []
    mois_suivant_a_recalculer: dict[str, Any] | None = None


class PayslipRestoreResponse(BaseModel):
    """Réponse après restauration d'une version."""

    status: str
    message: str
    payslip: PayslipDetail
    restored_version: int
    recalcule: bool = False
    recalcul_erreur: str | None = None
    recalcul_refus: dict[str, Any] | None = None
    warnings: list[Any] = []
    mois_suivant_a_recalculer: dict[str, Any] | None = None


class RefusDeValidation(BaseModel):
    """Un bulletin non validé par la validation groupée, et pourquoi."""

    payslip_id: str
    raison: str


class ValidationGroupeeResponse(BaseModel):
    """Ce que la validation groupée a validé, et ce qu'elle a refusé."""

    valides: list[str]
    refus: list[RefusDeValidation]


class PayslipPreviewResponse(BaseModel):
    """Bulletin rendu, prêt à être affiché tel quel."""

    html: str


class AlerteRevueResponse(BaseModel):
    """Une anomalie active d'un bulletin, déjà chiffrée."""

    rule_id: str
    level: AlertLevelResponse
    message: str
    field: str
    value_n: float
    value_n1: float
    delta_eur: float | None = None


class SalarieRevueResponse(BaseModel):
    """Un salarié qui a au moins une anomalie active ce mois-ci."""

    identifiant: str
    bulletin_id: str
    prenom: str
    nom: str
    alertes: list[AlerteRevueResponse]


class RevueDuMoisResponse(BaseModel):
    """La revue du mois, dans l'ordre du PDF. Vide si rien n'est à regarder."""

    salaries: list[SalarieRevueResponse]


class LigneCorrigeableResponse(BaseModel):
    """Une ligne du bulletin, son code et par quoi elle se corrige (règle 3)."""

    code: str | None = None
    bloc: Literal["brut", "cotisations", "impot"]
    libelle: str
    mode: Literal["base_ou_taux", "montant", "taux"] | None = None
    raison: str | None = None
    retenue: bool = False
    base: float | None = None
    taux: float | None = None
    montant: float | None = None
    taux_salarial: float | None = None
    taux_patronal: float | None = None
    montant_salarial: float | None = None
    montant_patronal: float | None = None
    correction: dict[str, Any] | None = None
    valeur_calculee: dict[str, Any] | None = None
    alerte: str | None = None


class CorrectionEnAttenteResponse(BaseModel):
    """Une correction qui ne trouve plus sa ligne : à retirer ou à reporter."""

    saisie_id: str | None = None
    ligne: str
    libelle: str
    motif: str
    raison: str


class BlocALaSourceResponse(BaseModel):
    """Un montant du bulletin qui n'est pas sur la carte, et l'écran qui le corrige."""

    libelle: str
    montant: float | None = None
    source: str


class LignesCorrigeablesResponse(BaseModel):
    lignes: list[LigneCorrigeableResponse]
    en_attente: list[CorrectionEnAttenteResponse]
    a_la_source: list[BlocALaSourceResponse] = []
