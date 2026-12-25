"""Decide whether a model-written query may run, by parsing it.

String checks are easy to slip past, so the query is parsed and only a single
SELECT over the permitted tables is accepted. The connection is read-only too;
this layer exists to give the model a clear reason and to stop reads the
connection alone would allow, such as files and system tables.
"""

import sqlglot
from sqlglot import exp

MAX_ROWS = 500
_FORBIDDEN = (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Command, exp.Into)
_FILE_FUNCTIONS = ("read_", "scan", "glob", "sniff", "getenv", "pragma_", "duckdb_", "query")


class GuardError(Exception):
    """The query was refused; the message tells the model what to change."""


def check(sql: str, allowed: frozenset[str]) -> str:
    """Return the query to run, with a row limit, or raise GuardError."""
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.SqlglotError as error:
        first_line = str(error).splitlines()[0]
        raise GuardError(f"the SQL does not parse: {first_line}") from error
    if len(statements) != 1:
        raise GuardError("write exactly one statement")
    tree = statements[0]
    if not isinstance(tree, exp.Query) or tree.find(*_FORBIDDEN):
        raise GuardError("only a SELECT query is allowed")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise GuardError("table functions are not allowed")
        name = ".".join(part.name for part in table.parts).lower()
        if name not in allowed and not (name in ctes and not table.db):
            raise GuardError(
                f"table {name} is not available; use one of {', '.join(sorted(allowed))}"
            )
    for function in tree.find_all(exp.Func):
        name = (
            function.name if isinstance(function, exp.Anonymous) else function.sql_name()
        ).lower()
        if any(name.startswith(bad) or name.endswith(bad) for bad in _FILE_FUNCTIONS):
            raise GuardError(f"function {name} is not allowed")
    # The inner text is regenerated from the parsed tree, not copied from the model.
    return f"SELECT * FROM ({tree.sql(dialect='duckdb')}) AS answer LIMIT {MAX_ROWS + 1}"
