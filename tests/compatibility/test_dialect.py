import numpy as np
import pandas as pd
import polars as pl
import pyarrow as pa
import pytest
from sqlalchemy import String, func, select

pytestmark = pytest.mark.compatibility


def test_catalogue(db, schema, table):
    catalogue = db.catalogue(schema=schema)

    assert table.name in catalogue[schema]["tables"]


def test_reflection(table):
    assert list(table.c.keys()) == ["id", "name", "value"]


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
    result = getattr(table, method)()

    assert isinstance(result, expected_type)
    assert len(result) == 3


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
    query = db.query(
        select(table.c.value).order_by(table.c.id)
    )

    result = getattr(query, method)()

    assert isinstance(result, expected_type)
    assert len(result) == 3


def test_scalar(db, table):
    stmt = select(func.count()).select_from(table.sa)

    assert db.query(stmt).to_scalar() == 3


def test_fetch(table):
    assert len(table.fetch(2)) == 2
    assert table.fetch(0) == []


@pytest.mark.parametrize(
    "method",
    ["to_pd", "to_pl", "to_numpy", "to_arrow"],
)
def test_casts(db, table, method):
    query = db.query(
        select(table.c.value).order_by(table.c.id)
    )

    result = getattr(query, method)(
        casts={"value": String(32)}
    )

    values = (
        result.to_pylist()
        if isinstance(result, pa.Array)
        else list(result)
    )

    assert values == ["100", "200", "300"]


def test_execution(db, table):
    with db.execution(
        select(table.c.value).order_by(table.c.id)
    ) as result:
        values = result.scalars().all()

    assert values == [100, 200, 300]
    assert result.closed
    assert result.connection.closed


def test_execution_rollback(db, table):
    if db.engine.dialect.name == "bigquery":
        pytest.skip("BigQuery Sandbox does not support DML")

    with (
        pytest.raises(RuntimeError, match="Rollback"),
        db.execution(
            table.insert().values(
                id=999,
                name="row_999",
                value=999,
            )
        ),
    ):
        raise RuntimeError("Rollback")

    assert db.query(
        select(func.count())
        .select_from(table)
        .where(table.c.id == 999)
    ).to_scalar() == 0