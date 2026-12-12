# AlchemyReflection

[![PyPI](https://img.shields.io/pypi/v/AlchemyReflection?style=flat-square&label=PyPI)](https://pypi.org/project/AlchemyReflection/)
&nbsp;
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue?style=flat-square)](https://pypi.org/project/AlchemyReflection/)
&nbsp;
[![License](https://img.shields.io/github/license/mirabelleding/AlchemyReflection?style=flat-square&label=License)](LICENSE)
</br>
[![Tests](https://img.shields.io/github/actions/workflow/status/mirabelleding/AlchemyReflection/tests.yml?branch=main&style=flat-square&label=Tests)](https://github.com/mirabelleding/AlchemyReflection/actions/workflows/tests.yml)
&nbsp;
[![Compatibility](https://img.shields.io/github/actions/workflow/status/mirabelleding/AlchemyReflection/compatibility.yml?branch=main&style=flat-square&label=Compatibility)](https://github.com/mirabelleding/AlchemyReflection/actions/workflows/compatibility.yml)
&nbsp;
[![Coverage](https://img.shields.io/badge/Coverage-%E2%89%A595%25-green?style=flat-square)](pyproject.toml)

A lightweight Python package built on SQLAlchemy for database connection management, table reflection, schema inspection, statement execution, and query result retrieval.

Designed with an emphasis on API ergonomics and method chaining, the object-oriented interface extends SQLAlchemy functionality while preserving native interoperability.

## Installation

**Install from PyPI**

```bash
pip install AlchemyReflection
```

**Install from GitHub**

```bash
pip install git+https://github.com/mirabelleding/AlchemyReflection.git
```

## Connection

`Database` accepts SQLAlchemy connection URLs for supported database dialects. Raw ODBC connection strings are also accepted for SQL Server.

**SQLAlchemy URL:**

```python
from alchemy_reflection import Database

db = Database("postgresql+psycopg://user:password@localhost:5432/database_name")
```

**Raw SQL Server ODBC connection string:**<br>

```text
DRIVER={ODBC Driver 18 for SQL Server};
SERVER=server_name;
DATABASE=database_name;
UID=username;
PWD=password;
```
```python
import os
from alchemy_reflection import Database

db = Database(os.environ["DB_ODBC"])
```
Each `Database` instance maintains its own SQLAlchemy engine and reflected metadata.

*Database connectivity and reflection capabilities depend on the underlying SQLAlchemy dialect and driver. Installation of the corresponding dependencies is required.*
## Basic Usage
```python
import os

from sqlalchemy import select
from alchemy_reflection import Database

# Initialize database connection
db = Database(os.environ["DB_ODBC"])

# Search and pretty-print matching tables and views
db.catalogue(keyword="some keywords", schema="some_schema", pprint=True)

# Instantiate a ReflectedTable
table = db.reflect("schemaname.tablename")

# Inspect table metadata
table.inspect()
```

## Native SQLAlchemy Interoperability

`ReflectedTable` provides access to native SQLAlchemy `Table` attributes and methods, alongside `QueryExecutor` methods for query execution and result retrieval.
Native SQLAlchemy expressions such as `select(reflected_table)` are also supported.

```python
reflected_table.name
reflected_table.schema
reflected_table.columns.keys()
reflected_table.primary_key
reflected_table.alias("t")
reflected_table.select()
```

## Query and Result Retrieval

`QueryExecutor` supports query and result retrieval for raw SQL statements, SQLAlchemy `Selectable`, and `ReflectedTable` instances. Its methods are accessible through `Database.query()` or directly through `ReflectedTable` interface.

| Method | Return Type |
| --- | --- |
| `to_pd()` | pandas `DataFrame`, or `Series` for single-column queries |
| `to_pl()` | Polars `DataFrame`, or `Series` for single-column queries |
| `to_numpy(dtype=None)` | 2D NumPy array, or 1D for single-column queries; dtype inferred unless specified |
| `to_arrow()` | PyArrow `Table`, or `Array` for single-column queries; *requires the optional `pyarrow` dependency.* |
| `to_records()` | List of dictionaries with column names as keys |
| `fetch(n_rows=None)` | List of SQLAlchemy `Row` objects; all rows are retrieved by default |
| `to_scalar()` | Scalar value from a single-row, single-column query |

*`to_pd()`, `to_pl()`, `to_numpy()`, and `to_arrow()` support SQL-level type conversions via `casts` for SQLAlchemy `Select` statements. Native pandas and Polars conversion parameters are also exposed, with `to_arrow()` inheriting those of `to_pl()`.*

```python
import polars as pl
from sqlalchemy import Float, func, select

stmt = select(table.c.some_column)

series = db.query(stmt).to_pd(dtype="Float64")
array = db.query(stmt).to_numpy(casts={"some_column": Float})
rows = db.query(stmt).fetch(7)

df = db.query(table).to_pl(schema_overrides={"some_column": pl.Float64})

count_stmt = select(func.count()).select_from(table)
count = db.query(count_stmt).to_scalar()
```

## Statement Execution

`Database.execute()` and `Database.execution()` support raw SQL statements
and native SQLAlchemy executable constructs within managed transactions.

| Method | Description |
| --- | --- |
| `execute()` | Executes immediately and returns the driver-reported row count |
| `execution()` | Provides context-managed execution with access to the native SQLAlchemy `CursorResult` |

```python
db.execute("CREATE SCHEMA some_schema")

db.execute(
    table.insert(),
    [
        {"id": 1, "name": "Name_1"},
        {"id": 2, "name": "Name_2"},
    ],
)

db.execute(
    table.update()
    .where(table.c.id == 1)
    .values(name="Name_3")
)
```

```python
with db.execution(
    table.insert()
    .values(name="Name_4")
    .returning(table.c.id)
) as result:
    inserted_ids = result.scalars().all()
```

Transactions are committed upon successful completion and rolled back on
failure, subject to the underlying database's transaction semantics.

*Row count reporting and support for `RETURNING` depend on the underlying
dialect and driver. Result rows must be consumed within the `execution()` context.*

## Advanced SQLAlchemy Queries

SQL construction remains entirely native to SQLAlchemy. Below are examples of advanced query expressions and with DataFrame operations.

```python
import hashlib
from sqlalchemy import select, func, exists, or_

en_cours = (
    (e := db.reflect("mi77_lab.experiments").alias("e"))
    .select()
    .where(
        e.c.status.in_(["unfinished", "in_exploration"]),
        ~exists().where(
            db.reflect("mi77_lab.archives").c.experiment_id
            == e.c.experiment_id
        ),
    )
    .add_columns(
        func.row_number().over(
            partition_by=e.c.inspiration_id,
            order_by=e.c.updated_at.desc(),
        ).label("rn")
    )
    .cte("en_cours")
)

# Now the art of composition
next_inventions = (
    db.query(
        select(
            (i := db.reflect("mi77_lab.inspirations").alias("i"))
            .c.name.label("inspiration"),
            i.c.category,
            en_cours.c.name.label("invention"),
            en_cours.c.updated_at,
        )
        .join(en_cours, en_cours.c.inspiration_id == i.c.inspiration_id)
        .where(
            en_cours.c.rn == 1,
            or_(
                i.c.source.in_(["some magic", "and more..."]),
                i.c.intrigue >= 7,
            ),
        )
    )
    .to_pd()
    .pipe(refactor_atelier)
    .groupby("category")
    .get_group("nouveau")
    .astype({"introspection": "string"})
    .sort_values(
        ["updated_at", "essence"],
        ascending=[False, False],
    )
    .assign(
        imprint=lambda df: (
            df.astype(str)
            .agg("-".join, axis=1)
            .map(
                lambda value: hashlib.blake2s(
                    value.encode(),
                    digest_size=7,
                ).hexdigest()
            )
        )
    )
    .loc[:, cols]
    .to_numpy()
)
```

## Multiple Database Connections

```python
dev = Database(os.environ["DEV_ODBC"])
test = Database(os.environ["TEST_ODBC"])

dev_df = dev.reflect("schemaname.tablename").to_pd()
test_df = test.reflect("schemaname.tablename").to_pl()

dev.dispose()
test.dispose()
```

## Interface

| Class | Attributes / Methods |
| --- | --- |
| `Database` | `engine`, `metadata`, `reflect()`, `catalogue()`, `query()`, `execute()`, `execution()`, `dispose()` |
| `ReflectedTable` | `sa`, `engine`, native SQLAlchemy `Table` attributes and methods, `inspect()`, delegated `QueryExecutor` methods |
| `QueryExecutor` | `statement`, `engine`, `to_pd()`, `to_pl()`, `to_numpy()`, `to_arrow()`, `to_records()`, `fetch()`, `to_scalar()` |

`Database.reflect()` returns a `ReflectedTable`, while `Database.query()` returns a `QueryExecutor`.

`ReflectedTable.__getattr__()` forwards unresolved attributes to the underlying SQLAlchemy `Table` first, then to `QueryExecutor`.

`ReflectedTable.__clause_element__()` enables SQLAlchemy expression coercion. The explicit `.sa` attribute exposes the underlying SQLAlchemy `Table` when a native table object is required.

## Optional Dependencies

Optional dependency groups are provided for additional database dialects and result conversion capabilities.

| Extra | Database / Functionality | Dependency |
| --- | --- | --- |
| `arrow` | Apache Arrow | `pyarrow` |
| `psycopg` | PostgreSQL | `psycopg[binary]` |
| `pyodbc` | SQL Server | `pyodbc` |
| `pymysql` | MySQL / MariaDB | `pymysql[rsa]` |
| `duckdb` | DuckDB | `duckdb-sqlalchemy` |
| `oracledb` | Oracle | `oracledb` |
| `bigquery` | Google BigQuery | `sqlalchemy-bigquery[bqstorage]` |

Install one or multiple extras as required:

```bash
pip install "AlchemyReflection[psycopg,arrow]"
```

Database drivers may require additional system-level dependencies or configuration.


## Design Philosophy

Built on the belief that abstractions should eliminate repetitive operations without obscuring the underlying framework or introducing unnecessary complexity. The package simplifies common database operations while retaining SQLAlchemy's native capabilities.

## License
MIT License © MI77-LAB
