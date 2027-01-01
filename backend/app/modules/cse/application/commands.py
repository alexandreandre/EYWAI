# app/modules/cse/application/commands.py
"""
Commandes CSE (écriture) — placeholders / wrappers vers services existants.
Migration : remplacer les appels aux services par l'utilisation des repositories et du domain.
"""

from typing import Any, List, Optional


# Délégation vers l'implémentation autonome (app.modules.cse.infrastructure)
def create_elected_member(
    company_id: str, data: Any, created_by: Optional[str] = None
) -> Any:
    from app.modules.cse.infrastructure.cse_service_impl import (
        create_elected_member as _create,
    )

    return _create(company_id, data, created_by)


def update_elected_member(member_id: str, data: Any, company_id: str) -> Any:
    from app.modules.cse.infrastructure.cse_service_impl import (
        update_elected_member as _update,
    )

    return _update(member_id, data, company_id)


def create_meeting(company_id: str, data: Any, created_by: str) -> Any:
    from app.modules.cse.infrastructure.cse_service_impl import (
        create_meeting as _create,
    )

    return _create(company_id, data, created_by)


def update_meeting(meeting_id: str, company_id: str, data: Any) -> Any:
    from app.modules.cse.infrastructure.cse_service_impl import (
        update_meeting as _update,
    )

    return _update(meeting_id, company_id, data)


def delete_meeting(meeting_id: str, company_id: str) -> None:
    from app.modules.cse.infrastructure.cse_service_impl import (
        delete_meeting as _delete,
    )

    return _delete(meeting_id, company_id)


def add_participants(
    meeting_id: str, employee_ids: List[str], active_company_id: str | None = None
) -> List[Any]:
    from app.modules.cse.infrastructure.cse_service_impl import add_participants as _add

    return _add(meeting_id, employee_ids, active_company_id)


def remove_participant(
    meeting_id: str, employee_id: str, active_company_id: str | None = None
) -> None:
    from app.modules.cse.infrastructure.cse_service_impl import (
        remove_participant as _remove,
    )

    return _remove(meeting_id, employee_id, active_company_id)


def update_participant_attendance(
    meeting_id: str, employee_id: str, company_id: str, attended: bool
) -> Any:
    from app.modules.cse.infrastructure.cse_service_impl import (
        update_participant_attendance as _update,
    )

    return _update(meeting_id, employee_id, company_id, attended)


def create_delegation_hour(
    company_id: str, employee_id: str, data: Any, created_by: str
) -> Any:
    from app.modules.cse.infrastructure.cse_service_impl import (
        create_delegation_hour as _create,
    )

    return _create(company_id, employee_id, data, created_by)


def upsert_delegation_config(company_id: str, data: Any, updated_by: str) -> Any:
    from app.modules.cse.application import delegation_service

    return delegation_service.upsert_delegation_config(company_id, data, updated_by)


def create_delegation_transfer(company_id: str, data: Any, created_by: str) -> Any:
    from app.modules.cse.application import delegation_service

    return delegation_service.create_delegation_transfer(company_id, data, created_by)


def delete_delegation_hour(
    company_id: str, hour_id: str, employee_id: Any = None
) -> None:
    from app.modules.cse.application import delegation_service

    delegation_service.delete_delegation_hour(company_id, hour_id, employee_id)


def delete_delegation_transfer(
    company_id: str, transfer_id: str, from_employee_id: Any = None
) -> None:
    from app.modules.cse.application import delegation_service

    delegation_service.delete_delegation_transfer(
        company_id, transfer_id, from_employee_id
    )


def create_delegation_request(company_id: str, data: Any, created_by: str) -> Any:
    from app.modules.cse.application import delegation_service

    return delegation_service.create_delegation_request(company_id, data, created_by)


def update_delegation_request(
    company_id: str, request_id: str, data: Any, employee_id: Any = None
) -> Any:
    from app.modules.cse.application import delegation_service

    return delegation_service.update_delegation_request_status(
        company_id, request_id, data, employee_id
    )


def upload_bdes_document(company_id: str, data: Any, published_by: str) -> Any:
    from app.modules.cse.infrastructure.cse_service_impl import (
        upload_bdes_document as _upload,
    )

    return _upload(company_id, data, published_by)


def create_election_cycle(company_id: str, data: Any) -> Any:
    from app.modules.cse.infrastructure.cse_service_impl import (
        create_election_cycle as _create,
    )

    return _create(company_id, data)


def complete_election_timeline_step(
    cycle_id: str, step_id: str, company_id: str
) -> Any:
    from app.modules.cse.infrastructure.cse_service_impl import (
        complete_election_timeline_step as _complete,
    )

    return _complete(cycle_id, step_id, company_id)
