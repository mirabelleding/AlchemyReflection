from __future__ import annotations

import re
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pprint import pprint as _pprint

from sqlalchemy import (
    URL,
    CursorResult,
    Engine,
    Executable,
    MetaData,
    Selectable,
    Table,
    create_engine,
    inspect,
    text,
)

from ._typing import SQLParameters
from .execution import QueryExecutor
from .reflection import ReflectedTable


class Database:
    """
    Provides a unified interface for database reflection, statement
    execution, and result retrieval through SQLAlchemy.

    Parameters
    ----------
    conn : str or URL
        SQLAlchemy connection URL or raw ODBC connection string.
        Raw ODBC connection strings are interpreted as SQL Server connections.

    Notes
    -----
    Database connectivity and reflection capabilities depend on the
    underlying SQLAlchemy dialect and driver.
    """
    def __init__(self, conn: str | URL):
        if (
            isinstance(conn, str)
            and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", conn)
        ):
            conn = URL.create(
                "mssql+pyodbc",
                query={"odbc_connect": conn},
            )

        self._engine = create_engine(
            conn,
            pool_pre_ping=True,
        )
        self.metadata = MetaData()

    @property
    def engine(self) -> Engine:
        """Returns the underlying SQLAlchemy Engine."""
        return self._engine

    def reflect(self,source: str) -> ReflectedTable:
        """
        Reflects a database table or view into a ReflectedTable instance.

        Parameters
        ----------
        source : str
            Schema-qualified table or view name. Multipart schema names
            are supported where permitted by the underlying dialect.

        Returns
        -------
        ReflectedTable
            Reflected SQLAlchemy Table with extended result retrieval methods.

        Raises
        ------
        ValueError
            If the source is not schema-qualified.

        Examples
        --------
        >>> table = db.reflect("public.sample")
        """
        schema, separator, tablename = source.rpartition(".")

        if not separator or not schema or not tablename:
            raise ValueError("A schema-qualified table or view name is required")

        return (
            ReflectedTable(
                Table(
                    tablename,
                    self.metadata,
                    schema=schema,
                    autoload_with=self.engine,
                ),
                self.engine,
            )
        )

    def query(
        self,
        statement: Selectable | ReflectedTable | str,
    ) -> QueryExecutor:
        """
        Constructs a QueryExecutor for deferred query execution and result
        retrieval in multiple formats.

        Parameters
        ----------
        statement : Selectable, ReflectedTable or str
            SQLAlchemy selectable construct, reflected table, or raw SQL
            query string.

        Returns
        -------
        QueryExecutor
            Query interface providing result retrieval and conversion methods.

        Notes
        -----
        Execution is deferred until a result retrieval method is invoked.

        Examples
        --------
        >>> db.query(select(table.c.id)).to_pl()
        """
        return QueryExecutor(statement, self.engine)

    def execute(
        self,
        statement: Executable | str,
        parameters: SQLParameters | None = None,
    ) -> int:
        """
        Executes a SQL statement immediately within a managed transaction.

        Supports raw SQL strings and SQLAlchemy executable constructs,
        including DDL and DML statements.

        Parameters
        ----------
        statement : Executable or str
            SQLAlchemy executable statement or raw SQL string.
        parameters : mapping or sequence of mappings, optional
            Bound parameters for single or batch execution.

        Returns
        -------
        int
            Row count reported by the underlying driver, or -1 if
            unavailable or not applicable.

        Notes
        -----
        Commits upon successful execution and rolls back on failure,
        subject to the underlying database's transaction semantics.

        Returned rows, if any, are discarded. Use execution() to access
        the native SQLAlchemy CursorResult.

        Examples
        --------
        >>> db.execute(table.insert(), records)
        """
        if isinstance(statement, str):
            statement = text(statement)

        with self.engine.begin() as conn, conn.execute(statement, parameters) as result:
            return result.rowcount

    @contextmanager
    def execution(
        self,
        statement: Executable | str,
        parameters: SQLParameters | None = None,
    ) -> Generator[CursorResult, None, None]:  # Explicit Generator type arguments retained for Python < 3.13 compatibility.
        """
        Provides context-managed SQL execution with access to the native
        SQLAlchemy CursorResult.

        Parameters
        ----------
        statement : Executable or str
            SQLAlchemy executable statement or raw SQL string.
        parameters : mapping or sequence of mappings, optional
            Bound parameters for single or batch execution.

        Yields
        ------
        CursorResult
            Native SQLAlchemy execution result, providing access to
            returned rows and execution metadata.

        Notes
        -----
        Execution occurs upon entering the context. The result is closed
        before the transaction is committed upon successful context exit
        or rolled back on failure, subject to the underlying database's
        transaction semantics.

        Result rows must be consumed within the context.

        Examples
        --------
        >>> with db.execution(statement) as result:
        ...     rows = result.fetchall()
        """
        if isinstance(statement, str):
            statement = text(statement)

        with self.engine.begin() as conn, conn.execute(statement, parameters) as result:
            yield result

    def catalogue(
        self,
        keyword: str | None = None,
        *,
        schema: str | Sequence[str] | None = None,
        pprint: bool = False,
    ) -> dict[str, dict[str, list[str]]]:
        """
        Returns a catalogue of database schemas, tables, and views.

        Parameters
        ----------
        keyword : str or None, default None
            Case-insensitive substring used to filter table and view names.
            Schemas containing no matching objects are excluded.
        schema : str, sequence of str or None, default None
            Schema or schemas to inspect. None inspects all available schemas.
        pprint : bool, default False
            Whether to pretty-print the resulting catalogue.

        Returns
        -------
        dict[str, dict[str, list[str]]]
            Dictionary mapping schema names to their respective lists
            of tables and views.

        Examples
        --------
        >>> db.catalogue(schema="public")
        {'public': {'tables': ['sample'], 'views': []}}
        """
        inspector = inspect(self.engine)

        schemas = (
            inspector.get_schema_names()
            if schema is None
            else [schema] if isinstance(schema, str)
            else schema
        )

        catalogue = {
            name: {
                "tables": inspector.get_table_names(schema=name),
                "views": inspector.get_view_names(schema=name),
            }
            for name in schemas
        }

        if keyword is not None:
            keyword = keyword.lower()
            catalogue = {
                name: {
                    obj_type: [
                        obj
                        for obj in objects
                        if keyword in obj.lower()
                    ]
                    for obj_type, objects in content.items()
                }
                for name, content in catalogue.items()
                if any(
                    keyword in obj.lower()
                    for objects in content.values()
                    for obj in objects
                )
            }

        if pprint:
            _pprint(catalogue)

        return catalogue

    def dispose(self) -> None:
        """Disposes of the underlying SQLAlchemy Engine's connection pool."""
        self.engine.dispose()
