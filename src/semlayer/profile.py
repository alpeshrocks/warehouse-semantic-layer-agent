"""What the profiler reports. Plain data, so it can be saved, shown and put in a prompt."""

from typing import Literal

from pydantic import BaseModel


class Column(BaseModel):
    name: str
    type: str
    nulls: int
    distinct: int
    low: str = ""
    high: str = ""
    values: dict[str, int] = {}  # every value with its row count, only when there are few

    @property
    def is_text(self) -> bool:
        return self.type == "VARCHAR"

    @property
    def is_time(self) -> bool:
        return self.type.startswith("TIMESTAMP")

    @property
    def is_number(self) -> bool:
        return self.type in {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "DOUBLE"}


class DuplicateLoads(BaseModel):
    """Several rows for one id that agree on every other id but differ in a timestamp."""

    key: str
    latest_by: str
    extra_rows: int
    ids_affected: int
    also_differs: list[str]
    vanishing_values: dict[str, list[str]]  # values seen only in rows that are not the latest


class Table(BaseModel):
    name: str
    rows: int
    columns: list[Column]
    key: list[str]
    duplicates: DuplicateLoads | None = None

    def column(self, name: str) -> Column:
        return next(c for c in self.columns if c.name == name)

    @property
    def names(self) -> list[str]:
        return [c.name for c in self.columns]


class Link(BaseModel):
    """Every value of `column` in `child` should exist in `parent`."""

    child: str
    parent: str
    column: str
    parent_column: str
    orphans: int

    def __str__(self) -> str:
        return f"{self.child}.{self.column} -> {self.parent}.{self.parent_column}"


class Variant(BaseModel):
    table: str
    column: str
    value: str
    rows: int
    means: str  # empty when no string rule explains the value
    why: str


class RateTable(BaseModel):
    table: str
    currency: str
    period: str
    rate: str
    grain: Literal["month", "day"]
    base: str  # the currency whose rate is always 1


class MixedCurrency(BaseModel):
    """A column that says which currency a row is in, with the dates it could be converted at."""

    table: str
    column: str
    currencies: dict[str, int]
    dates: list[str]


class Money(BaseModel):
    table: str
    column: str
    in_cents: bool
    currency_from: str  # the table that holds the currency, or empty
    note: str = ""


class TestRows(BaseModel):
    table: str
    column: str
    value: str
    rows: int
    why: str


class TimePair(BaseModel):
    table: str
    start: str
    end: str
    open_rows: int


class Profile(BaseModel):
    tables: list[Table]
    links: list[Link]
    variants: list[Variant]
    rates: RateTable | None
    currencies: list[MixedCurrency]
    money: list[Money]
    test_rows: list[TestRows]
    time_pairs: list[TimePair]

    def table(self, name: str) -> Table:
        return next(t for t in self.tables if t.name == name)

    def parents(self, child: str) -> list[Link]:
        return [link for link in self.links if link.child == child]
