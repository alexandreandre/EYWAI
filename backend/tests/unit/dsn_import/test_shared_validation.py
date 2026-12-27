"""Tests validation NIR/SIRET partagée."""

from app.shared.dsn_validation import (
    validate_nir,
    validate_nir_dsn,
    validate_siren,
    validate_siret,
)


def test_validate_siret_ok():
    ok, err = validate_siret("44306184100047")
    assert ok is True
    assert err is None


def test_validate_siren_ok():
    ok, err = validate_siren("443061841")
    assert ok is True


def test_validate_nir_ok():
    ok, err = validate_nir("180017510112383")
    assert ok is True


def test_nir_corse_accepte():
    """Département 2A ou 2B depuis 1976 (S21.G00.30.001) : sa clé se calcule avec 19 ou 18."""
    assert validate_nir_dsn("180012A004123") == (True, None)
    assert validate_nir("180012A00412343") == (True, None)
    assert validate_nir_dsn("180012b00412370") == (True, None)
    assert validate_nir("180012A00412344")[0] is False
    # « A » ailleurs qu'au département reste illisible.
    assert validate_nir_dsn("1800A2A004123")[0] is False


def test_convention_de_stage_importee_en_stage():
    from app.modules.dsn_import.domain.normalize import map_contract_type

    assert [map_contract_type(c) for c in ("01", "02", "29")] == ["CDI", "CDD", "stage"]
