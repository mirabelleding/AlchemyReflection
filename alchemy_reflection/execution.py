from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
import pandas as pd
import polars as pl
from sqlalchemy import (
    Engine,
    FromClause,
    Row,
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
    Provides deferred query execution and result retrieval in multiple
    formats, including pandas, Polars, NumPy, and PyArrow.

    Supports SQLAlchemy selectable constructs, ReflectedTable instances,
    and raw SQL strings. Table-like inputs are converted into Select
    objects, while raw SQL strings are converted into TextClause objects.

    Execution is deferred until a result retrieval method is invoked.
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
            Requires a SQLAlchemy Select statement.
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
        pandas.DataFrame or pandas.Series
            Results containing a single data column are returned as a Series;
            otherwise, a DataFrame is returned.

        Raises
        ------
        TypeError
            If casts are specified for a statement other than a SQLAlchemy Select.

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

        Single-column results are returned as a Series. For SQLAlchemy Select
        statements, UUID columns are automatically cast to strings unless
        explicitly cast or assigned an Object dtype through schema_overrides.

        Parameters
        ----------
        casts : mapping, optional
            Column names mapped to SQLAlchemy types for SQL-level conversion.
            Requires a SQLAlchemy Select statement.
        schema_overrides : mapping, optional
            Column names mapped to Polars data types, overriding inferred types.
        infer_schema_length : int or None, default 100
            Maximum number of rows scanned for schema inference when using
            row-wise ingestion. None scans the entire result.

        Returns
        -------
        polars.DataFrame or polars.Series
            Query results in Polars format.

        Raises
        ------
        TypeError
            If casts are specified for a statement other than a SQLAlchemy Select.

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

        Single-column results are returned as one-dimensional arrays,
        while multi-column results retain their two-dimensional structure.

        Parameters
        ----------
        dtype : dtype, optional
            NumPy data type for the resulting array. If None, the data type
            is inferred from the retrieved values. Specify object to avoid
            coercion to a common numeric or string data type.
        casts : mapping, optional
            Column names mapped to SQLAlchemy types for SQL-level conversion.
            Requires a SQLAlchemy Select statement.

        Returns
        -------
        numpy.ndarray
            Query results as a one-dimensional or two-dimensional array.

        Raises
        ------
        TypeError
            If casts are specified for a statement other than a SQLAlchemy Select.

        Examples
        --------
        >>> db.query(select(table.c.id)).to_numpy()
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

        Single-column results are returned as an Array. Result retrieval,
        schema inference, and UUID handling are delegated to to_pl(),
        followed by conversion to Arrow. Requires the optional PyArrow
        dependency.

        Parameters
        ----------
        casts : mapping, optional
            Column names mapped to SQLAlchemy types for SQL-level conversion.
            Requires a SQLAlchemy Select statement.
        schema_overrides : mapping, optional
            Column names mapped to Polars data types, overriding inferred types.
        infer_schema_length : int or None, default 100
            Maximum number of rows scanned for schema inference when using
            row-wise ingestion. None scans the entire result.

        Returns
        -------
        pyarrow.Table or pyarrow.Array
            Query results in Arrow format.

        Raises
        ------
        TypeError
            If casts are specified for a statement other than a SQLAlchemy Select.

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
        Returns query results as a list of row-oriented dictionaries,
        with column names as keys and corresponding row values as values.
        """
        with self.engine.connect() as conn:
            return [
                dict(row)
                for row in conn.execute(self.statement).mappings()
        ]

    def to_scalar(self) -> Any:
        """
        Returns the scalar value from a query yielding exactly one row
        and one column.

        Unlike SQLAlchemy's Result.scalar(), this method enforces both
        row and column cardinality.

        Returns
        -------
        Any
            Scalar value returned by the query.

        Raises
        ------
        ValueError
            If the result does not contain exactly one column.
        sqlalchemy.exc.NoResultFound
            If the query returns no rows.
        sqlalchemy.exc.MultipleResultsFound
            If the query returns more than one row.

        Examples
        --------
        >>> db.query(select(func.count()).select_from(table)).to_scalar()
        77
        """
        with self.engine.connect() as conn:
            result = conn.execute(self.statement)

            if len(result.keys()) != 1:
                raise ValueError("Multiple columns were found when exactly one was required")

            return result.scalar_one()

    def fetch(self, n_rows: int | None = None) -> list[Row]:
        """
        Retrieves query results as a list of SQLAlchemy Row objects.

        Parameters
        ----------
        n_rows : int or None, default None
            Maximum number of rows to retrieve. None retrieves all rows,
            while zero returns an empty list without executing the query.

        Returns
        -------
        list
            Retrieved SQLAlchemy Row objects.

        Raises
        ------
        ValueError
            If n_rows is not None or a non-negative integer.
            Boolean values are not accepted.

        Examples
        --------
        >>> db.query(select(table)).fetch(10)
        """
        if n_rows is not None and (type(n_rows) is not int or n_rows < 0):
            raise ValueError("n_rows must be a non-negative integer")

        if n_rows == 0:
            return []

        with self.engine.connect() as conn:
            result = conn.execute(self.statement)
            return result.all() if n_rows is None else result.fetchmany(n_rows)