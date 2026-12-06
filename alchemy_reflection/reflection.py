from __future__ import annotations

from pprint import pprint

from sqlalchemy import (
    CheckConstraint,
    Engine,
    ForeignKeyConstraint,
    Table,
)

from .execution import QueryExecutor


class ReflectedTable:
    """
    Extends the SQLAlchemy Table interface with extended query execution
    and result retrieval capabilities.

    Unresolved attributes are delegated to the underlying SQLAlchemy
    Table first, then to QueryExecutor.

    The underlying Table is accessible through the sa attribute,
    and the wrapper can be used within SQLAlchemy expressions.
    """
    def __init__(
        self,
        table: Table,
        engine: Engine,
    ) -> None:
        self.sa = table
        self.engine = engine

    is_clause_element = False

    def __clause_element__(self) -> Table:
        return self.sa

    def __getattr__(self, name: str):
        try:
            return getattr(self.sa, name)
        except AttributeError:
            return getattr(QueryExecutor(self.sa, self.engine), name)

    def __dir__(self):
        return sorted(
            set(super().__dir__())
            | set(dir(self.sa))
            | set(dir(QueryExecutor(self.sa, self.engine)))
        )

    def inspect(self) -> None:
        """
        Pretty-prints the reflected table's structural metadata, including
        columns, data types, nullability, primary keys, foreign keys,
        indexes, and constraints.

        Uses the metadata of the underlying SQLAlchemy Table.
        """
        meta = {
            "schema": self.sa.schema,
            "table": self.sa.name,
            "columns": [
                {
                    "name": c.name,
                    "type": str(c.type),
                    "nullable": c.nullable,
                    "primary_key": c.primary_key,
                }
                for c in self.sa.columns
            ],
            "foreign_keys": [
                {
                    "column": fk.parent.name,
                    "references": fk.target_fullname,
                }
                for fk in self.sa.foreign_keys
            ],
            "indexes": [
                {
                    "name": index.name,
                    "columns": [c.name for c in index.columns],
                    "unique": index.unique,
                }
                for index in self.sa.indexes
            ],
            "constraints": [
                {
                    "type": type(constraint).__name__,
                    "name": constraint.name,
                    "details": (
                        str(constraint.sqltext)
                        if isinstance(constraint, CheckConstraint)
                        else [c.name for c in constraint.columns]
                    ),
                }
                for constraint in self.sa.constraints
                if not isinstance(constraint, ForeignKeyConstraint)
            ],
        }
        pprint(meta, sort_dicts=False)