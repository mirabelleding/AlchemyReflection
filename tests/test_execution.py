from decimal import Decimal
from uuid import UUID, uuid4

import numpy as np
import pandas as pd
import polars as pl
import pyarrow as pa
import pytest
from sqlalchemy import Float, Numeric, String, Uuid, func, literal, select
from sqlalchemy.exc import MultipleResultsFound, NoResultFound

# ==== Basic retrival ====

@pytest.mark.parametrize(
    "method, expected_type",
    [
        ("to_pd", pd.DataFrame),
        ("to_pl", pl.DataFrame),
        ("to_numpy", np.ndarray),
        ("to_arrow", pa.Table),
        ("to_records", list),
        ("fetch", list),
    ],
)
def test_retrieval(table, method, expected_type):
    assert isinstance(getattr(table, method)(), expected_type)


@pytest.mark.parametrize(
    "method, expected_type",
    [
        ("to_pd", pd.Series),
        ("to_pl", pl.Series),
        ("to_numpy", np.ndarray),
        ("to_arrow", pa.Array),
    ],
)
def test_single_column(db, table, method, expected_type):
    query = db.query(select(table.c.value))
    result = getattr(query, method)()

    assert isinstance(result, expected_type)
    assert len(result) == 3


def test_fetch(table):
    assert len(table.fetch(2)) == 2
    assert len(table.fetch()) == 3


def test_scalar(db, table):
    stmt = select(func.count()).select_from(table.sa)

    assert db.query(stmt).to_scalar() == 3

@pytest.mark.parametrize("n_rows", [-1, 1.5, "2", True])
def test_fetch_invalid_n_rows(table, n_rows):
    with pytest.raises(ValueError, match="non-negative integer"):
        table.fetch(n_rows)


def test_fetch_zero(table):
    assert table.fetch(0) == []


def test_scalar_multiple_columns(db, table):
    query = db.query(select(table.c.id, table.c.value).limit(1))

    with pytest.raises(ValueError, match="exactly one"):
        query.to_scalar()

def test_scalar_multiple_rows(db, table):
    with pytest.raises(MultipleResultsFound):
        db.query(select(table.c.value)).to_scalar()


def test_scalar_no_rows(db, table):
    with pytest.raises(NoResultFound):
        db.query(
            select(table.c.value).where(table.c.id == -1)
        ).to_scalar()

# ==== SQL-level casts ====

@pytest.mark.parametrize(
    "method",
    ["to_pd", "to_pl", "to_numpy", "to_arrow"],
)
def test_casts(db, method):
    query = db.query(select(literal(42).label("value")))
    result = getattr(query, method)(casts={"value": String})

    assert list(result) == ["42"] or (
        isinstance(result, pa.Array)
        and result.to_pylist() == ["42"]
    )


def test_casts_preserve_original_statement(db):
    query = db.query(select(literal(42).label("value")))

    query.to_pl(casts={"value": String})

    assert query.to_scalar() == 42


def test_casts_with_raw_sql(db):
    with pytest.raises(
        TypeError,
        match="Column casts require a SQLAlchemy Select statement",
    ):
        db.query("SELECT 42 AS value").to_pl(
            casts={"value": Float}
        )


# ==== Pandas parameters ====

def test_pandas_dtype(table):
    df = table.to_pd(dtype={"value": "Float64"})

    assert df["value"].dtype == pd.Float64Dtype()


@pytest.mark.parametrize(
    "backend, expected_dtype",
    [
        ("numpy_nullable", pd.Int64Dtype()),
        ("pyarrow", pd.ArrowDtype(pa.int64())),
    ],
)
def test_pandas_dtype_backend(table, backend, expected_dtype):
    df = table.to_pd(dtype_backend=backend)

    assert df["value"].dtype == expected_dtype


def test_pandas_index(table):
    df = table.to_pd(index_col="id")

    assert df.index.name == "id"


def test_pandas_parse_dates(db):
    series = db.query(
        select(literal("2026-01-01").label("date"))
    ).to_pd(parse_dates=["date"])

    assert series.iloc[0] == pd.Timestamp("2026-01-01")


def test_pandas_coerce_float(db):
    query = db.query(
        select(
            literal(
                Decimal("123.456"),
                type_=Numeric(10, 3),
            ).label("value")
        )
    )

    assert isinstance(
        query.to_pd(coerce_float=False).iloc[0],
        Decimal,
    )


# ==== Polars and Arrows Parameters ====
def test_polars_schema_overrides(table):
    df = table.to_pl(schema_overrides={"value": pl.Float64})

    assert df.schema["value"] == pl.Float64


def test_arrow_schema_overrides(table):
    result = table.to_arrow(
        schema_overrides={"value": pl.Float64}
    )

    assert result.schema.field("value").type == pa.float64()


def test_numpy_dtype(table):
    result = table.to_numpy(dtype=object)

    assert result.dtype == np.dtype("object")


# ==== UUID conversion ====
@pytest.fixture
def uuid_query(db):
    uid = uuid4()

    return db.query(
        select(literal(uid, type_=Uuid()).label("id"))
    )


def test_uuid_automatic_cast(uuid_query):
    result = uuid_query.to_pl()

    assert result.dtype == pl.String
    assert UUID(result[0]) == uuid_query.to_scalar()


def test_uuid_object_override(uuid_query):
    result = uuid_query.to_pl(
        schema_overrides={"id": pl.Object}
    )

    assert result.dtype == pl.Object
    assert isinstance(result[0], UUID)


def test_uuid_explicit_cast_precedence(uuid_query):
    result = uuid_query.to_pl(
        casts={"id": String},
        schema_overrides={"id": pl.Object},
    )

    assert isinstance(result[0], str)


def test_uuid_arrow(uuid_query):
    result = uuid_query.to_arrow()

    assert isinstance(result, pa.Array)
    assert isinstance(result[0].as_py(), str)


# ==== Mixed int and inf ====
@pytest.fixture
def mixed_query(db):
    with db.engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE mixed (position INTEGER PRIMARY KEY, value)"
        )

        conn.exec_driver_sql(
            "INSERT INTO mixed VALUES (?, ?)",
            [(i, i) for i in range(1, 102)]
            + [(102, float("inf"))],
        )

    table = db.reflect("main.mixed")

    return db.query(
        select(table.c.value).order_by(table.c.position)
    )


def test_mixed_schema_override(mixed_query):
    result = mixed_query.to_pl(
        schema_overrides={"value": pl.Float64}
    )

    assert result.dtype == pl.Float64
    assert result[-1] == float("inf")


def test_mixed_sql_cast(mixed_query):
    result = mixed_query.to_pl(casts={"value": Float})

    assert result.dtype == pl.Float64
    assert result[-1] == float("inf")


def test_mixed_full_inference(mixed_query):
    result = mixed_query.to_pl(infer_schema_length=None)

    assert result.dtype == pl.Float64
    assert result[-1] == float("inf")