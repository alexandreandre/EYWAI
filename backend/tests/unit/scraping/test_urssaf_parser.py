"""Tests du parseur URSSAF générique (segments, dates, territoires)."""

from datetime import date

from bs4 import BeautifulSoup

from core.urssaf_parser import (
    iter_segments_from_soup,
    parse_french_amount,
    parse_french_effective_date,
    select_applicable_segment,
    smic_monthly_hours,
    territory_from_text,
)
from tests.unit.scraping.helpers import load_scraping_fixture


def test_parse_french_amount():
    assert parse_french_amount("1 823,03 €") == 1823.03
    assert parse_french_amount("12,31 €") == 12.31


def test_parse_effective_date_june():
    d = parse_french_effective_date("Au 1er juin 2026", default_year=2026)
    assert d == date(2026, 6, 1)


def test_territory_mayotte():
    assert territory_from_text("À Mayotte") == "overseas"
    assert territory_from_text("Métropole et DROM") == "mainland"


def test_select_june_revision_over_january():
    html = """
    <table>
    <tr><td>2026</td></tr>
    <tr><td>Au 1er janvier 2026</td></tr>
    <tr><td>Smic horaire brut</td><td>12,02 €</td></tr>
    <tr><td>mensuel</td><td>1 823,03 €</td></tr>
    <tr><td>Au 1er juin 2026</td></tr>
    <tr><td>Smic horaire brut</td><td>12,31 €</td></tr>
    <tr><td>mensuel</td><td>1 867,02 €</td></tr>
    </table>
    """
    segments = iter_segments_from_soup(BeautifulSoup(html, "html.parser"))
    seg = select_applicable_segment(
        segments, reference_date=date(2026, 6, 1), target_year=2026
    )
    assert seg is not None
    assert seg.label_values.get("smic horaire brut") == 12.31


def test_trois_periodes_dans_l_annee_chacune_sa_valeur():
    """La page du 13/12/2026 : « au 30 novembre 2026 » n'était pas lu, et la hausse du
    1er décembre (12,51 €) était rendue à l'ancienne valeur (12,31 €), datée du 01/12."""
    html = """
    <table>
    <tr><th></th><th>Du 1 er janvier 2026 au 31 mai 2026</th><th>Du 1 er juin 2026 au 30 novembre 2026</th>
        <th>Au 1 er décembre 2026</th></tr>
    <tr><td>Smic horaire brut</td><td>12,02 €</td><td>12,31 €</td><td>12,51 €</td></tr>
    <tr><td>Smic brut mensuel</td><td>1 823,03 €</td><td>1 867,02 €</td><td>1 897,35 €</td></tr>
    </table>
    """
    for jour, effet, valeur in (
        (date(2026, 3, 1), date(2026, 1, 1), 12.02),
        (date(2026, 11, 30), date(2026, 6, 1), 12.31),
        (date(2026, 12, 13), date(2026, 12, 1), 12.51),
    ):
        seg = select_applicable_segment(
            iter_segments_from_soup(BeautifulSoup(html, "html.parser"), reference_date=jour),
            reference_date=jour,
            target_year=2026,
        )
        assert (seg.effective_from, seg.label_values["smic horaire brut"]) == (effet, valeur)


def test_excludes_mayotte_block():
    html = load_scraping_fixture("smic", "urssaf_multi_revision.html")
    segments = iter_segments_from_soup(BeautifulSoup(html, "html.parser"))
    seg = select_applicable_segment(
        segments, reference_date=date(2026, 6, 15), target_year=2026
    )
    assert seg is not None
    assert seg.territory == "mainland"
    assert seg.label_values.get("smic horaire brut") == 12.31
    assert seg.label_values.get("mensuel") == 1867.02


def test_smic_monthly_hours():
    assert 151.0 < smic_monthly_hours() < 152.0
