"""fitment_lookup, install_rules_lookup and modification_lookup on the mock data."""

import pytest

from src.datasource import MockDataSource
from src.tools.fitment import fitment_lookup, install_rules_lookup, modification_lookup
from src.tools.schemas import (
    FitmentLookupInput,
    InstallRulesInput,
    ModificationLookupInput,
)


@pytest.fixture(scope="module")
def source() -> MockDataSource:
    return MockDataSource()


def test_fitment_lookup_finds_part_with_full_confidence_in_range(source):
    result = fitment_lookup(
        source, FitmentLookupInput(make="toyota", model="fj40", year=1976, part_type="body_panels")
    )
    assert result.found
    assert result.part_number == "BP-FJ40-78"
    assert result.confidence == pytest.approx(0.95)
    assert result.year_in_range is True
    assert result.engine_match is None


def test_fitment_lookup_reduces_confidence_when_year_is_out_of_range(source):
    result = fitment_lookup(
        source, FitmentLookupInput(make="toyota", model="fj40", year=1990, part_type="body_panels")
    )
    assert result.year_in_range is False
    assert result.confidence == pytest.approx(0.95 * 0.7)


def test_fitment_lookup_needs_a_confirmed_engine_for_variant_models(source):
    unconfirmed = fitment_lookup(
        source, FitmentLookupInput(make="ford", model="mustang", year=2021, part_type="exhaust")
    )
    assert not unconfirmed.found
    assert unconfirmed.engine_match is False

    confirmed = fitment_lookup(
        source,
        FitmentLookupInput(make="ford", model="mustang", year=2021, part_type="exhaust", engine="5.0L V8"),
    )
    assert confirmed.part_number == "EX-MUSTANG-50"
    assert confirmed.engine_match is True
    assert confirmed.confidence == pytest.approx(0.98)


def test_fitment_lookup_unknown_part_type_is_not_found(source):
    result = fitment_lookup(
        source, FitmentLookupInput(make="toyota", model="fj40", year=1976, part_type="radiator")
    )
    assert not result.found
    assert result.confidence == 0.0


def test_install_rules_lists_required_and_optional_accessories(source):
    result = install_rules_lookup(
        source, InstallRulesInput(make="jeep", model="wrangler_yj", part_type="suspension")
    )
    assert result.found
    assert result.part_number == "SUS-WRANGLER-HD"
    assert len(result.installation_prerequisites) == 3
    required = {item.part_number: item.required for item in result.recommended_accessories}
    assert required == {"BL-EXT-YJ-4IN": True, "DS-CV-YJ-4IN": True, "CA-EXT-YJ": False}


def test_modification_lookup_returns_known_swaps_for_fj60(source):
    result = modification_lookup(source, ModificationLookupInput(make="toyota", model="land_cruiser_fj60"))
    assert result.found
    assert result.records[0].model == "fj60"
    assert "LS3 V8" in result.records[0].common_swaps


def test_modification_lookup_without_records_is_not_found(source):
    result = modification_lookup(source, ModificationLookupInput(make="toyota", model="fj40"))
    assert not result.found
    assert result.records == []
