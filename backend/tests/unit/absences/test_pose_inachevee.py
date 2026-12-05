"""Une saisie RH dont la validation échoue ne laisse pas de demande orpheline,
et l'annulation dit les jours rendus sans heures (relecture du 04/12)."""

from datetime import date
from unittest.mock import MagicMock, patch

from app.modules.absences.application import commands


def _avec_statuts(statuts: dict, *, annulation_impossible: bool = False):
    """Un dépôt et un changement de statut doublés, sur un état en mémoire."""

    def changer(rid, statut, **_):
        if annulation_impossible:
            raise RuntimeError("base indisponible")
        statuts[rid] = statut
        return {"id": rid, "status": statut}

    depot = MagicMock()
    depot.get_by_id.side_effect = lambda rid: {"id": rid, "status": statuts[rid]} if rid in statuts else None
    return (
        patch("app.modules.absences.application.commands.absence_repository", depot),
        patch("app.modules.absences.application.commands.update_absence_request_status", side_effect=changer),
    )


def test_une_demande_restee_en_attente_est_annulee():
    statuts = {"abs-1": "pending"}
    depot, changer = _avec_statuts(statuts)
    with depot, changer as appel:
        assert commands.annuler_une_pose_inachevee("abs-1") == "cancelled"
    appel.assert_called_once_with("abs-1", "cancelled")
    assert statuts["abs-1"] == "cancelled"


def test_une_demande_validee_sans_planning_est_annulee_aussi():
    statuts = {"abs-1": "validated"}
    depot, changer = _avec_statuts(statuts)
    with depot, changer:
        assert commands.annuler_une_pose_inachevee("abs-1") == "cancelled"


def test_ce_qui_reste_est_rendu_quand_l_annulation_echoue():
    depot, changer = _avec_statuts({"abs-1": "pending"}, annulation_impossible=True)
    with depot, changer:
        assert commands.annuler_une_pose_inachevee("abs-1") == "pending"
    depot, changer = _avec_statuts({})
    with depot, changer as appel:
        assert commands.annuler_une_pose_inachevee("abs-1") is None
    appel.assert_not_called()


def test_l_annulation_dit_les_jours_rendus_sans_heures():
    demande = {
        "id": "req-cp",
        "employee_id": "emp-1",
        "type": "conge_paye",
        "status": "validated",
        "selected_days": ["2026-08-11"],
    }
    with patch("app.modules.absences.application.commands.absence_repository") as depot, patch(
        "app.modules.absences.application.commands.calendar_update_provider"
    ) as calendrier, patch("app.modules.absences.application.commands.supabase") as sb, patch(
        "app.modules.absences.application.commands.attendre_calendriers_libres"
    ):
        depot.get_by_id.return_value = demande
        depot.update.return_value = {**demande, "status": "cancelled"}
        calendrier.restore_calendar_from_days.return_value = [date(2026, 8, 11)]
        sb.table.return_value.select.return_value.eq.return_value.eq.return_value.neq.return_value.execute.return_value = MagicMock(data=[])
        ligne = commands.update_absence_request_status("req-cp", "cancelled", current_user_id="u")
    assert ligne["notes"] == [
        "Le 11/08/2026 revient au planning sans heures prévues : ni le planning d'avant "
        "le congé ni le même jour de la semaine ne les donnent. Saisissez-les dans le "
        "calendrier."
    ]


def test_un_mois_cree_par_la_pose_est_dit():
    assert commands._phrase_mois_crees_a_saisir([]) is None
    assert commands._phrase_mois_crees_a_saisir([(2026, 8)]) == (
        "Le planning de 08/2026 n'existait pas : il est créé avec cette absence, et ses "
        "autres jours sont à saisir : fiche du salarié, onglet « Calendrier », ce mois-là, "
        "« Appliquer et enregistrer » sous le modèle de semaine type (l'absence posée "
        "reste)."
    )
    # Le choix « Ne remplir que les jours vides » n'existe qu'à l'import de la
    # plateforme, jamais sur les écrans de la RH (e2e du 04/12).
    assert "jours vides" not in commands._phrase_mois_crees_a_saisir([(2026, 8), (2026, 9)])


def test_l_ecran_d_annulation_recoit_les_notes():
    """Jours à saisir et bulletin validé : la réponse de l'annulation les porte."""
    from fastapi.testclient import TestClient

    from app.core.security import get_current_user
    from app.main import app
    from app.modules.users.schemas.responses import CompanyAccess, User

    societe = "aaaaaaaa-1111-1111-1111-111111111111"
    rh = User(
        id="dddddddd-4444-4444-4444-444444444444", email="rh@societe-a.fr",
        first_name="Rita", last_name="Aitch", is_platform_admin=False, is_group_admin=False,
        accessible_companies=[CompanyAccess(company_id=societe, company_name="Société A", role="rh", is_primary=True)],
        active_company_id=societe,
    )
    ligne = {
        "id": "req-cp", "employee_id": "emp-1", "company_id": societe, "type": "conge_paye",
        "status": "validated", "selected_days": ["2026-10-12"], "comment": None,
        "created_at": "2026-10-01T09:00:00",
    }
    app.dependency_overrides[get_current_user] = lambda: rh
    try:
        with patch("app.modules.absences.api.router.absence_router.get_absence_by_id", return_value=ligne), patch(
            "app.modules.absences.api.router.commands.update_absence_request_status",
            return_value={**ligne, "status": "cancelled", "notes": ["Le 12/10/2026 revient au planning sans heures prévues."]},
        ), patch(
            "app.modules.absences.api.router.queries.update_absence_request_signed_url_single",
            return_value={**ligne, "status": "cancelled"},
        ), patch(
            "app.modules.absences.api.router.note_bulletins_valides", return_value="Le bulletin de 10/2026 est déjà validé."
        ) as bulletin, patch("app.modules.absences.api.router._notify_rh_status_change"):
            reponse = TestClient(app).patch("/api/absences/requests/req-cp/status", json={"status": "cancelled"})
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["notes"] == [
        "Le 12/10/2026 revient au planning sans heures prévues.",
        "Le bulletin de 10/2026 est déjà validé.",
    ]
    assert bulletin.call_args.kwargs == {"annulation": True}
