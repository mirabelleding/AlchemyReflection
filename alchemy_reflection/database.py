from __future__ import annotations

import re
from collections.abc import Sequence
from pprint import pprint as _pprint

from sqlalchemy import (
    URL,
    Engine,
    MetaData,
    Selectable,
    Table,
    create_engine,
    inspect,
)

from .execution import QueryExecutor
from .reflection import ReflectedTable


class Database:
    """
    The main interface of AlchemyReflection for database reflection and query execution.
    Accepts SQLAlchemy connection URLs for supported database dialects,
    as well as raw ODBC connection strings for SQL Server.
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
        return self._engine

    def reflect(self,source: str) -> ReflectedTable:
        """
        Reflect a database table or view into a ReflectedTable instance.
        Requires a schema-qualified table or view name.
        --------
        e.g.
        >>> db.reflect("someschema.sometable")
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
        Create a QueryExecutor for query execution, row retrieval, and
        result conversion to pandas, Polars, NumPy, PyArrow, etc...
        Accepts raw SQL statements, SQLAlchemy selectables, and ReflectedTable instances.
        """
        return QueryExecutor(statement, self.engine)

    def catalogue(
        self,
        keyword: str | None = None,
        *,
        schema: str | Sequence[str] | None = None,
        pprint: bool = False,
    ) -> dict[str, dict[str, list[str]]]:
        """
        Return a dictionary of schemas, tables, and views in the database.
        Supports keyword filtering, schema selection, and optional pretty-printing.

        Parameters
        ----------
        keyword : str | None
            Case-insensitive substring used to filter table and view names.
        schema : str | Sequence[str] | None
            Schema or schemas to inspect. If None, inspect all available schemas.
        pprint : bool
            Whether to pretty-print the resulting catalogue.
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
        self.engine.dispose()
