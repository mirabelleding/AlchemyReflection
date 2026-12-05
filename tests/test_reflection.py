from ast import literal_eval

import pandas as pd
import pytest
from sqlalchemy import Table, select


def test_underlying_table(table):
    assert isinstance(table.sa, Table)
    assert table.sa.name == "sample"


def test_clause_element(table):
    assert table.__clause_element__() is table.sa


def test_sqlalchemy_interoperability(db, table):
    result = db.query(select(table)).to_pd()

    assert isinstance(result, pd.DataFrame)
    assert len(result) == 3


def test_query_reflected_table(db, table):
    assert len(db.query(table).fetch()) == 3


def test_table_attribute_delegation(table):
    assert table.name == table.sa.name
    assert table.schema == table.sa.schema
    assert table.c is table.sa.c


def test_executor_attribute_delegation(table):
    assert callable(table.to_pd)
    assert callable(table.to_pl)
    assert callable(table.fetch)
    assert len(table.fetch()) == 3


def test_invalid_attribute(table):
    with pytest.raises(AttributeError):
        table.nonexistent_attribute


def test_dir(table):
    attributes = dir(table)

    assert {"sa", "engine", "inspect"}.issubset(attributes)
    assert {"c", "columns", "select"}.issubset(attributes)
    assert {"to_pd", "to_pl", "fetch"}.issubset(attributes)


def test_inspect(table, capsys):
    table.inspect()

    metadata = literal_eval(capsys.readouterr().out)

    assert metadata["schema"] == "main"
    assert metadata["table"] == "sample"

    columns = {
        column["name"]: column
        for column in metadata["columns"]
    }

    assert columns["id"]["primary_key"] is True
    assert columns["value"]["type"] == "INTEGER"

@pytest.mark.usefixtures("table")
def test_inspect_constraints(db, table, capsys):
    with db.engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE TABLE detail (
                id INTEGER PRIMARY KEY,
                sample_id INTEGER NOT NULL,
                quantity INTEGER,
                CONSTRAINT fk_sample
                    FOREIGN KEY (sample_id) REFERENCES sample(id),
                CONSTRAINT ck_quantity CHECK (quantity > 0)
            )
        """)

        conn.exec_driver_sql("""
            CREATE INDEX ix_detail_sample_id
            ON detail (sample_id)
        """)

    db.reflect("main.detail").inspect()

    metadata = literal_eval(capsys.readouterr().out)

    assert metadata["foreign_keys"][0]["column"] == "sample_id"
    assert metadata["foreign_keys"][0]["references"].endswith("sample.id")

    assert metadata["indexes"] == [
        {
            "name": "ix_detail_sample_id",
            "columns": ["sample_id"],
            "unique": False,
        }
    ]

    constraints = {
        constraint["type"]: constraint
        for constraint in metadata["constraints"]
    }

    assert constraints["CheckConstraint"]["name"] == "ck_quantity"
    assert constraints["PrimaryKeyConstraint"]["details"] == ["id"]