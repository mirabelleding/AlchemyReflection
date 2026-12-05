from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal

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

if TYPE_CHECKING:
    import pyarrow as pa

    from .reflection import ReflectedTable

from ._typing import (
    PandasDtypeArg,
    PandasDtypeBackend,
    PandasParseDates,
    PolarsSchemaOverrides,
    SQLCasts,
)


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

    def _apply_casts(
        self,
        casts: SQLCasts | None = None,
    ):
        statement = self.statement

        if not casts:
            return statement

        if not isinstance(statement, Select):
            raise TypeError("Column casts require a SQLAlchemy Select statement")

        return statement.with_only_columns(
            *(
                col.cast(casts[col.key]).label(col.key)
                if col.key in casts
                else col
                for col in statement.selected_columns
            ),
            maintain_column_froms=True,
        )

    def to_pd(
        self,
        *,
        casts: SQLCasts | None = None,
        dtype: PandasDtypeArg | None = None,
        dtype_backend: PandasDtypeBackend | None = None,
        parse_dates: PandasParseDates | None = None,
        coerce_float: bool = True,
        index_col: str | list[str] | None = None,
    ) -> pd.DataFrame | pd.Series:
        """
        Returns query results as a pandas DataFrame or Series.

        Single-column results are returned as a Series.
        Optional casts specify SQL-level column type conversions, while dtype
        controls the resulting pandas data types.

        Parameters
        ----------
        casts : mapping, optional
            Column names mapped to SQLAlchemy types for SQL-level conversion.
        dtype : dtype or mapping, optional
            Data type for the resulting data or column names mapped to pandas
            data types.
        dtype_backend : {"numpy_nullable", "pyarrow"} or None, default None
            Data type backend used for the resulting data. None retains the
            default pandas behaviour.
        parse_dates : list or dict, optional
            Columns to parse as datetime values, optionally specifying date
            formats or arguments to pandas.to_datetime().
        coerce_float : bool, default True
            Attempts to convert non-string, non-numeric objects, such as
            decimal.Decimal, to floating-point values.
        index_col : str or list of str, optional
            Column names to use as the index of the resulting data.

        Returns
        -------
        Results containing a single data column are returned as a Series;
        otherwise, a DataFrame is returned.

        Examples
        --------
        >>> type(db.query(select(table.c.colname)).to_pd()).__name__
        'Series'
        """
        statement = self._apply_casts(casts)

        with self.engine.connect() as conn:
            df = pd.read_sql_query(
                statement,
                conn,
                dtype=dtype,
                parse_dates=parse_dates,
                coerce_float=coerce_float,
                index_col=index_col,
                **({"dtype_backend": dtype_backend} if dtype_backend is not None else {}),
            )

        return df.iloc[:, 0] if df.shape[1] == 1 else df

    def to_pl(
        self,
        *,
        casts: SQLCasts | None = None,
        schema_overrides: PolarsSchemaOverrides | None = None,
        infer_schema_length: int | None = 100,
    ) -> pl.DataFrame | pl.Series:
        """
        Returns query results as a Polars DataFrame or Series.

        Single-column results are returned as a Series. UUID columns are
        automatically cast to strings for Polars compatibility unless explicitly
        cast or assigned an Object dtype through schema_overrides.

        Parameters
        ----------
        casts : mapping, optional
            Column names mapped to SQLAlchemy types for SQL-level conversion.
        schema_overrides : mapping, optional
            Column names mapped to Polars data types, overriding inferred types.
        infer_schema_length : int or None, default 100
            Maximum number of rows scanned for schema inference when using
            row-wise ingestion. None scans the entire result.

        Returns
        -------
        polars.DataFrame or polars.Series
            Query results in Polars format.
        """
        casts = dict(casts or {})

        if isinstance(self.statement, Select):
            for col in self.statement.selected_columns:
                if (
                    isinstance(col.type, Uuid)
                    and (
                        schema_overrides is None
                        or schema_overrides.get(col.key) != pl.Object
                    )
                ):
                    casts.setdefault(col.key, String)

        statement = self._apply_casts(casts)

        with self.engine.connect() as conn:
            df = pl.read_database(
                statement,
                conn,
                schema_overrides=schema_overrides,
                infer_schema_length=infer_schema_length,
            )

        return df.to_series(0) if df.width == 1 else df

    def to_numpy(
        self,
        dtype: Any = None,
        *,
        casts: SQLCasts | None = None,
    ) -> np.ndarray:
        """
        Returns query results as a NumPy array.
        Single-column results are returned as 1D arrays, while multi-column
        results retain their 2D structure.
        The dtype is inferred by default and can be explicitly specified
        to control type conversion or preserve mixed types.
        """
        statement = self._apply_casts(casts)

        with self.engine.connect() as conn:
            result = conn.execute(statement)

            array = np.asarray(
                [tuple(row) for row in result],
                dtype=dtype,
            ).reshape(-1, len(result.keys()))

        return array[:, 0] if array.shape[1] == 1 else array

    def to_arrow(
        self,
        *,
        casts: SQLCasts | None = None,
        schema_overrides: PolarsSchemaOverrides | None = None,
        infer_schema_length: int | None = 100,
    ) -> pa.Table | pa.Array:
        """
        Returns query results as a PyArrow Table or Array.

        Single-column results are returned as an Array. Result retrieval
        and schema inference are delegated to to_pl(), followed by
        conversion to Arrow. Requires the optional PyArrow dependency.

        Parameters
        ----------
        casts : mapping, optional
            Column names mapped to SQLAlchemy types for SQL-level conversion.
        schema_overrides : mapping, optional
            Column names mapped to Polars data types, overriding inferred types.
        infer_schema_length : int or None, default 100
            Maximum number of rows scanned for schema inference when using
            row-wise ingestion. None scans the entire result.

        Returns
        -------
        pyarrow.Table or pyarrow.Array
            Query results in Arrow format.

        See Also
        --------
        to_pl : Retrieve query results in Polars format.

        Examples
        --------
        >>> db.query(select(table)).to_arrow()
        """
        return self.to_pl(
            casts=casts,
            schema_overrides=schema_overrides,
            infer_schema_length=infer_schema_length,
        ).to_arrow()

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

        if n_rows == 0:
            return []

        with self.engine.connect() as conn:
            result = conn.execute(self.statement)
            return result.all() if n_rows is None else result.fetchmany(n_rows)