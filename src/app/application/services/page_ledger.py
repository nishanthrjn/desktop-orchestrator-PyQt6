"""Generic exact-one-record-per-page reconciliation."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class PageLedgerReconciliation(Generic[T]):
    records: tuple[T, ...]
    errors: tuple[str, ...]


def reconcile_page_ledger(
    records: Iterable[T],
    page_count: int,
    *,
    page_number: Callable[[T], int],
    failure_record: Callable[[int, str], T],
) -> PageLedgerReconciliation[T]:
    """Return ordered page records, replacing duplicates/missing slots with failures."""
    expected = set(range(1, page_count + 1))
    by_number: dict[int, T] = {}
    duplicates: set[int] = set()
    errors: list[str] = []
    for record in records:
        number = page_number(record)
        if number not in expected:
            errors.append(f"Unexpected page result record for page {number}.")
            continue
        if number in by_number:
            duplicates.add(number)
        else:
            by_number[number] = record
    if duplicates:
        message = f"Duplicate page result records: {sorted(duplicates)}"
        errors.append(message)
        for number in duplicates:
            by_number[number] = failure_record(number, message)
    for number in range(1, page_count + 1):
        if number not in by_number:
            message = f"Missing page result record for page {number}."
            errors.append(message)
            by_number[number] = failure_record(number, message)
    return PageLedgerReconciliation(
        records=tuple(by_number[number] for number in range(1, page_count + 1)),
        errors=tuple(errors),
    )
