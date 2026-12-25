"""The typed proposal: every decision about the layer, and no SQL.

A person, a fixed set of rules or a model can write one. The compiler is the only code
that turns it into views, so nothing the model writes is ever executed.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

NAME = r"^[a-z][a-z0-9_]{0,39}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Condition(Strict):
    column: str
    value: str

    def __str__(self) -> str:
        return f"{self.column} = {self.value}"


class KeepLatest(Strict):
    key: str
    latest_by: str


class Exclusion(Strict):
    where: Condition
    linked_rows_too: bool  # also drop rows of other tables that point at a dropped row


class Synonym(Strict):
    column: str
    value: str
    means: str


class Duration(Strict):
    name: str = Field(pattern=NAME)
    start: str
    end: str


class TableRules(Strict):
    table: str
    keep_latest: KeepLatest | None = None
    exclusions: list[Exclusion] = []
    synonyms: list[Synonym] = []
    durations: list[Duration] = []


class Conversion(Strict):
    """Multiply by the rate for the row's currency in the period of `date`."""

    currency_table: str
    currency: str
    date: str


class MoneyRule(Strict):
    table: str
    column: str
    in_cents: bool
    currency: Literal["convert", "already_base", "leave"]
    conversion: Conversion | None = None


class Amount(Strict):
    """quantity x a money column, which may sit in a parent table such as products."""

    name: str = Field(pattern=NAME)
    table: str
    quantity: str
    money_table: str
    money: str


class Rollup(Strict):
    """Add up a child table's amounts on its parent, for example lines on their order."""

    child: str
    parent: str


class Metric(Strict):
    name: str = Field(min_length=1, max_length=40)
    table: str
    add: str
    subtract: str | None = None
    per_row: bool = False  # divide by the number of rows
    where: Condition | None = None


class Proposal(Strict):
    source: str
    tables: list[TableRules]
    money: list[MoneyRule] = []
    amounts: list[Amount] = []
    rollups: list[Rollup] = []
    metrics: list[Metric] = []

    def rules_for(self, table: str) -> TableRules:
        return next((t for t in self.tables if t.table == table), TableRules(table=table))
