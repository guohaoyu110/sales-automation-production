"""DataSource protocol: the read interface that tools use for business data.

Every implementation (mock JSON now, HTTP business API later) must return the
same record types with the same matching rules. Task 2.5 runs one contract
test suite against each implementation.
"""

from typing import Protocol, runtime_checkable

from src.datasource.models import (
    Customer,
    FitmentEntry,
    FitmentQuery,
    Modification,
    Order,
    Part,
)


@runtime_checkable
class DataSource(Protocol):
    def get_fitment(self, query: FitmentQuery) -> list[FitmentEntry]:
        """Return entries whose make and model match the query.

        When query.part_type is set, only entries of that part type are returned.
        Names are matched after normalize_key. Engine and year are not filtered here.
        """

    def get_part(self, part_number: str) -> Part | None:
        """Return the part with this exact part number, or None."""

    def list_parts(self) -> list[Part]:
        """Return every part."""

    def get_customer(self, customer_id: str) -> Customer | None:
        """Return the customer with this exact id, or None."""

    def get_orders(self, customer_id: str) -> list[Order]:
        """Return all orders of a customer. An unknown customer gives an empty list."""

    def get_modifications(self, make: str, model: str) -> list[Modification]:
        """Return modification records with the same make whose model appears in the given model.

        Matching is case-insensitive, so the record model "fj60" matches
        "land_cruiser_fj60".
        """
