"""Fitment tools: fitment_lookup, install_rules_lookup, modification_lookup.

Entry selection and confidence adjustments follow the phase-1 KnowledgeTool:
- A model with engine variants needs an engine that matches a variant. A part
  that applies to every engine is used when no variant matches, and engine_match is False.
- A year outside the entry's year list multiplies confidence by 0.7.
- An unconfirmed or unmatched engine multiplies confidence by 0.5.
"""

from dataclasses import dataclass

from src.datasource.models import FitmentEntry, FitmentQuery
from src.datasource.normalize import normalize_engine
from src.datasource.protocol import DataSource
from src.tools.schemas import (
    AccessoryRecommendation,
    FitmentLookupInput,
    FitmentLookupOutput,
    InstallRulesInput,
    InstallRulesOutput,
    ModificationLookupInput,
    ModificationLookupOutput,
    ModificationRecord,
)

YEAR_OUT_OF_RANGE_FACTOR = 0.7
ENGINE_NOT_MATCHED_FACTOR = 0.5


@dataclass(frozen=True)
class _Selection:
    entry: FitmentEntry | None
    engine_match: bool | None


def _select_entry(entries: list[FitmentEntry], engine: str | None) -> _Selection:
    """Pick the entry for the engine. Entries must already be filtered by part type."""
    if not entries:
        return _Selection(None, None)

    variants = [entry for entry in entries if entry.engine_code is not None]
    generic = [entry for entry in entries if entry.engine_code is None]
    if not variants:
        return _Selection(generic[0], None)

    target = normalize_engine(engine) if engine else ""
    if target:
        for entry in variants:
            if target in normalize_engine(entry.engine_code or ""):
                return _Selection(entry, True)

    # No variant matched. Fall back to a part that fits every engine, if one exists.
    if generic:
        return _Selection(generic[0], False)
    return _Selection(None, False)


def _confidence(entry: FitmentEntry, year_in_range: bool | None, engine_match: bool | None) -> float:
    confidence = entry.confidence
    if year_in_range is False:
        confidence *= YEAR_OUT_OF_RANGE_FACTOR
    if engine_match is False:
        confidence *= ENGINE_NOT_MATCHED_FACTOR
    return max(0.0, min(1.0, confidence))


def _query(make: str, model: str, part_type: str) -> FitmentQuery:
    return FitmentQuery(make=make, model=model, part_type=part_type)


def fitment_lookup(source: DataSource, request: FitmentLookupInput) -> FitmentLookupOutput:
    entries = source.get_fitment(_query(request.make, request.model, request.part_type))
    selection = _select_entry(entries, request.engine)
    entry = selection.entry
    if entry is None:
        return FitmentLookupOutput(found=False, confidence=0.0, engine_match=selection.engine_match)

    year_in_range = (request.year in entry.years) if entry.years else None
    return FitmentLookupOutput(
        found=True,
        part_number=entry.part_number,
        description=entry.description,
        confidence=_confidence(entry, year_in_range, selection.engine_match),
        engine_code=entry.engine_code,
        engine_match=selection.engine_match,
        year_in_range=year_in_range,
        notes=entry.notes,
    )


def install_rules_lookup(source: DataSource, request: InstallRulesInput) -> InstallRulesOutput:
    entries = source.get_fitment(_query(request.make, request.model, request.part_type))
    entry = _select_entry(entries, request.engine).entry
    if entry is None:
        return InstallRulesOutput(found=False)

    return InstallRulesOutput(
        found=True,
        part_number=entry.part_number,
        installation_prerequisites=list(entry.installation_prerequisites),
        recommended_accessories=[
            AccessoryRecommendation(part_number=item.part_number, required=item.required, reason=item.reason)
            for item in entry.recommended_accessories
        ],
    )


def modification_lookup(source: DataSource, request: ModificationLookupInput) -> ModificationLookupOutput:
    records = source.get_modifications(request.make, request.model)
    return ModificationLookupOutput(
        found=bool(records),
        records=[
            ModificationRecord(
                model=record.model,
                original_engine=record.original_engine,
                common_swaps=list(record.common_swaps),
                notes=record.notes,
            )
            for record in records
        ],
    )
