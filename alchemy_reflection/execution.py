from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import polars as pl
from sqlalchemy import (
    Engine,
    FromClause,
    Select,
    Selectable,
    String,
    Uuid,
    select,
    text,
)
from sqlalchemy.types import TypeEngine

if TYPE_CHECKING:
    import pyarrow as pa

    from .reflection import ReflectedTable


class QueryExecutor:
    """
    Execute SQL statements and retrieve results in multiple formats.

    Supports SQLAlchemy selectable constructs, ReflectedTable, and raw
    SQL strings. Table-like inputs are converted into SQLAlchemy Select
    objects, while SQL strings are converted into TextClause objects.

    Execution is deferred until a result retrieval method is called.
    """
    def __init__(
        self,
        statement: Selectable | ReflectedTable | str,
        engine: Engine,
    ) -> None:
        if isinstance(statement, str):
            statement = text(statement)
        elif hasattr(statement, "__clause_element__"):
            statement = statement.__clause_element__()

        if isinstance(statement, FromClause):
            statement = select(statement)

        self.statement = statement
        self.engine = engine

    def to_pd(self) -> pd.DataFrame | pd.Series:
        """
        Returns query result as a pandas DataFrame or Series.
        A single-column query returns a Series; otherwise, a DataFrame.
        --------
        e.g.
        >>> type(db.query(select(table.c.amount)).to_pd()).__name__
        'Series'
        >>> type(db.query(select(table)).to_pd()).__name__
        'DataFrame'
        """
        with self.engine.connect() as conn:
            df = pd.read_sql_query(self.statement, conn)

        return df.iloc[:, 0] if df.shape[1] == 1 else df

    def to_pl(
        self,
        *,
        casts: Mapping[str, TypeEngine | type[TypeEngine]] | None = None,
    ) -> pl.DataFrame | pl.Series:
        """
        Returns query results as a Polars DataFrame or Series.
        UUID columns are automatically cast to strings for Polars compatibility.
        Optional casts specify SQL-level column type conversions.
        """
        statement = self.statement
        casts = casts or {}

        if isinstance(statement, Select):
            statement = statement.with_only_columns(
                *(
                    col.cast(casts[col.key]).label(col.key)
                    if col.key in casts
                    else col.cast(String).label(col.key)
                    if isinstance(col.type, Uuid)
                    else col
                    for col in statement.selected_columns
                ),
                maintain_column_froms=True,
            )
        elif casts:
            raise ValueError("Column casts require a SQLAlchemy Select statement")

        with self.engine.connect() as conn:
            df = pl.read_database(statement, conn)

        return df.to_series(0) if df.width == 1 else df

    def to_numpy(self, dtype: Any = None) -> np.ndarray:
        """
        Returns query results as a NumPy array.
        Single-column results are returned as 1D arrays, while multi-column
        results retain their 2D structure.
        The dtype is inferred by default and can be explicitly specified
        to control type conversion or preserve mixed types.
        """
        with self.engine.connect() as conn:
            result = conn.execute(self.statement)

            array = np.asarray(
                [tuple(row) for row in result],
                dtype=dtype,
            ).reshape(-1, len(result.keys()))

            return array[:, 0] if array.shape[1] == 1 else array

    def to_arrow(self) -> pa.Table | pa.Array:
        """
        Returns query results as a PyArrow Table or Array.
        Similar to to_pd(), single-column results are returned as an Array.
        Requires the optional PyArrow dependency.
        """
        return self.to_pl().to_arrow()

    def to_records(self) -> list[dict[str, Any]]:
        """
        Returns query results as a list of row-oriented dictionaries.
        """
        with self.engine.connect() as conn:
            return [
                dict(row)
                for row in conn.execute(self.statement).mappings()
        ]

    def to_scalar(self) -> Any:
        """
        Returns the scalar value from a query yielding exactly one row and column.
        Unlike SQLAlchemy's Result.scalar(), this method enforces both
        row and column cardinality.
        --------
        e.g.
        >>> db.query(select(func.count()).select_from(sometable)).to_scalar()
        77
        """
        with self.engine.connect() as conn:
            result = conn.execute(self.statement)

            if len(result.keys()) != 1:
                raise ValueError("Multiple columns were found when exactly one was required")

            return result.scalar_one()

    def fetch(self, n_rows: int | None = None) -> list:
        """
        Retrieves query results as a list of SQLAlchemy Row objects.
        All rows are retrieved by default. Specify n_rows to limit the
        number of rows returned.
        """
        if n_rows is not None and (type(n_rows) is not int or n_rows < 0):
            raise ValueError("n_rows must be a non-negative integer")

        with self.engine.connect() as conn:
            result = conn.execute(self.statement)
            return result.all() if n_rows is None else result.fetchmany(n_rows)
