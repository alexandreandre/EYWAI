"""
Compteur des heures de délégation : mandats, mois, réglages, saisies.

Les lectures en base sont remplacées par des listes ; le calcul est le vrai.
"""

from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.cse.application import delegation_service as service
from app.modules.cse.domain.exceptions import DelegationValidationError
from app.modules.cse.schemas import (
    DelegationConfigUpdate,
    DelegationHourCreate,
    DelegationTransferCreate,
)


class _Jour(date):
    @classmethod
    def today(cls):
        return cls(2026, 6, 15)


@pytest.fixture
def base(monkeypatch):
    """Une société de 30 salariés, un titulaire élu le 10 mars 2026."""
    etat = SimpleNamespace(
        mandats={
            "tit": [
                {
                    "role": "titulaire",
                    "start_date": "2026-03-10",
                    "end_date": "2030-03-09",
                    "is_active": True,
                }
            ],
            "sup": [
                {
                    "role": "suppleant",
                    "start_date": "2026-03-10",
                    "end_date": "2030-03-09",
                    "is_active": True,
                }
            ],
        },
        heures={},
        cessions=[],
        config={"id": "c", "reference_headcount": 30, "reference_date": "2026-03-10"},
    )

    def heures(_company, employee, start=None, end=None):
        return [
            h
            for h in etat.heures.get(employee, [])
            if (not start or h["date"] >= start.isoformat())
            and (not end or h["date"] <= end.isoformat())
        ]

    def elus(_company, active_only=True):
        return [
            SimpleNamespace(
                employee_id=employee,
                first_name="Prénom",
                last_name=employee,
                nom_usage=None,
                role=m["role"],
                start_date=date.fromisoformat(m["start_date"]),
                end_date=date.fromisoformat(m["end_date"]),
                is_active=m["is_active"],
            )
            for employee, mandats in etat.mandats.items()
            for m in reversed(mandats)
        ]

    monkeypatch.setattr(service, "date", _Jour)
    monkeypatch.setattr(service, "fetch_delegation_config", lambda _c: etat.config)
    monkeypatch.setattr(service, "count_active_employees", lambda _c: 12)
    monkeypatch.setattr(
        service, "fetch_mandates_with_override", lambda _c, e: etat.mandats.get(e, [])
    )
    monkeypatch.setattr(service, "fetch_delegation_hours_raw", heures)
    monkeypatch.setattr(
        service, "fetch_delegation_transfers", lambda _c, _e: etat.cessions
    )
    monkeypatch.setattr(
        "app.modules.cse.infrastructure.cse_service_impl.get_elected_members", elus
    )
    return etat


def _h(jour, duree, source="propre"):
    return {"date": jour, "duration_hours": duree, "source": source}


class TestCreditDuMois:
    def test_report_compte_depuis_le_debut_du_mandat(self, base):
        """Mandat de mars : en juin, trois mois de report, pas douze."""
        credit = service.get_delegation_credit("co", "tit", 2026, 6)
        assert credit.reported_available == 30.0
        assert credit.available_hours == 15.0

    def test_heures_prises_deduites(self, base):
        base.heures["tit"] = [
            _h("2026-03-20", 10),
            _h("2026-04-02", 10),
            _h("2026-05-06", 10),
            _h("2026-06-03", 4),
        ]
        credit = service.get_delegation_credit("co", "tit", 2026, 6)
        assert (credit.reported_available, credit.remaining_hours) == (0.0, 6.0)

    def test_mois_avant_le_mandat(self, base):
        credit = service.get_delegation_credit("co", "tit", 2026, 2)
        assert (credit.role, credit.credit_base, credit.remaining_hours) == (
            "autre",
            0.0,
            0.0,
        )

    def test_mandat_precedent_garde_ses_mois(self, base):
        base.mandats["tit"].insert(
            0,
            {
                "role": "titulaire",
                "start_date": "2022-03-10",
                "end_date": "2026-03-09",
                "is_active": True,
            },
        )
        fevrier = service.get_delegation_credit("co", "tit", 2026, 2)
        avril = service.get_delegation_credit("co", "tit", 2026, 4)
        assert fevrier.credit_base == 10.0
        # Le report repart avec le nouveau mandat.
        assert avril.reported_available == 10.0

    def test_mandat_clos_avant_son_terme(self, base):
        base.mandats["tit"][0]["is_active"] = False
        assert service.get_delegation_credit("co", "tit", 2026, 6).credit_base == 0.0


class TestRecapitulatif:
    def test_les_elus_du_mois(self, base):
        lignes = service.get_delegation_summary_enriched(
            "co", date(2026, 6, 1), date(2026, 6, 30)
        )
        assert [ligne.employee_id for ligne in lignes] == ["tit", "sup"]
        assert (
            service.get_delegation_summary_enriched(
                "co", date(2026, 2, 1), date(2026, 2, 28)
            )
            == []
        )

    def test_exceptionnelles_a_part(self, base):
        base.heures["tit"] = [_h("2026-06-03", 4), _h("2026-06-04", 3, "exceptionnelle")]
        ligne = service.get_delegation_summary_enriched(
            "co", date(2026, 6, 1), date(2026, 6, 30)
        )[0]
        assert (ligne.consumed_hours, ligne.exceptional_hours) == (4.0, 3.0)
        assert ligne.remaining_hours == 11.0


class TestRegistre:
    def test_s_arrete_au_mois_en_cours(self, base):
        """Mars à juin : quatre mois de crédit, pas douze."""
        ligne = service.get_annual_register("co", 2026)[0]
        assert ligne.theoretical_credit == 40.0

    def test_annee_a_venir(self, base):
        assert service.get_annual_register("co", 2027)[0].theoretical_credit == 0.0


class TestReglages:
    def test_changer_l_effectif_garde_la_date(self, base, monkeypatch):
        ecrit = {}
        monkeypatch.setattr(
            service, "upsert_delegation_config_row", lambda **k: ecrit.update(k)
        )
        service.upsert_delegation_config(
            "co", DelegationConfigUpdate(reference_headcount=52), "rh"
        )
        assert ecrit["reference_headcount"] == 52
        assert ecrit["reference_date"] == date(2026, 3, 10)


class TestSaisie:
    def _saisir(self, jour, duree, source=None, employee="tit"):
        return service.enrich_delegation_hour_create(
            "co",
            employee,
            DelegationHourCreate(
                date=jour, duration_hours=duree, reason="Visite", source=source
            ),
        )

    def test_depassement_jamais_cache(self, base):
        """Au-delà du crédit, l'heure reste sur le crédit et le compteur le montre."""
        assert self._saisir(date(2026, 3, 20), 12) == {
            "source": "propre",
            "origin_month": None,
            "is_overrun": True,
        }

    def test_exceptionnelle_choisie(self, base):
        meta = self._saisir(date(2026, 3, 20), 12, "exceptionnelle")
        assert (meta["source"], meta["is_overrun"]) == ("exceptionnelle", False)

    def test_hors_mandat(self, base):
        with pytest.raises(DelegationValidationError, match="du 10/03/2026 au"):
            self._saisir(date(2026, 3, 1), 2)
        with pytest.raises(DelegationValidationError, match="onglet Élus"):
            self._saisir(date(2026, 6, 1), 2, employee="personne")


class TestCession:
    def _ceder(self, monkeypatch, **champs):
        ecrit = {}

        def inserer(row):
            ecrit.update(row)
            return {**row, "id": "t1", "created_at": "2026-06-15T10:00:00+00:00"}

        monkeypatch.setattr(service, "insert_delegation_transfer", inserer)
        base = {
            "from_employee_id": "tit",
            "to_employee_id": "sup",
            "period_year": 2026,
            "period_month": 6,
            "hours": 4,
            "employer_notified_at": date(2026, 5, 20),
        }
        lu = service.create_delegation_transfer(
            "co", DelegationTransferCreate(**{**base, **champs}), "rh"
        )
        return ecrit, lu

    def test_titulaire_vers_suppleant(self, base, monkeypatch):
        ecrit, lu = self._ceder(monkeypatch)
        assert (ecrit["hours"], lu.warnings) == ("4.0", [])

    def test_compteurs_apres_cession(self, base):
        base.cessions = [
            {
                "period_year": 2026,
                "period_month": 6,
                "from_employee_id": "tit",
                "to_employee_id": "sup",
                "hours": 4,
            }
        ]
        sup = service.get_delegation_credit("co", "sup", 2026, 6)
        assert (sup.available_hours, sup.monthly_cap) == (4.0, 15.0)

    def test_a_soi_meme_ou_a_un_non_elu(self, base, monkeypatch):
        with pytest.raises(DelegationValidationError, match="deux élus différents"):
            self._ceder(monkeypatch, to_employee_id="tit")
        with pytest.raises(DelegationValidationError, match="entre élus"):
            self._ceder(monkeypatch, to_employee_id="personne")
