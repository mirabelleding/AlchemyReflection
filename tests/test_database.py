from unittest.mock import Mock

import pytest
from alchemy_reflection import Database
from alchemy_reflection.execution import QueryExecutor
from alchemy_reflection.reflection import ReflectedTable
from sqlalchemy import URL, Engine


def test_database_engine(db):
    assert isinstance(db.engine, Engine)


def test_database_url():
    db = Database(URL.create("sqlite"))

    try:
        assert db.engine.dialect.name == "sqlite"
    finally:
        db.dispose()


def test_odbc_connection(monkeypatch):
    create_engine = Mock()

    monkeypatch.setattr(
        "alchemy_reflection.database.create_engine",
        create_engine,
    )

    conn = "DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost;DATABASE=test"
    Database(conn)

    url = create_engine.call_args.args[0]

    assert url.drivername == "mssql+pyodbc"
    assert url.query["odbc_connect"] == conn
    assert create_engine.call_args.kwargs["pool_pre_ping"] is True


def test_reflect(db, table):
    result = db.reflect("main.sample")

    assert isinstance(result, ReflectedTable)
    assert result.name == "sample"
    assert result.schema == "main"


@pytest.mark.parametrize("source", ["sample", ".sample", "main.", ""])
def test_invalid_reflection_source(db, source):
    with pytest.raises(ValueError, match="schema-qualified"):
        db.reflect(source)


def test_query(db):
    result = db.query("SELECT 42")

    assert isinstance(result, QueryExecutor)
    assert result.to_scalar() == 42


@pytest.mark.parametrize("schema", [None, "main", ["main"]])
def test_catalogue(db, table, schema):
    result = db.catalogue(schema=schema)

    assert "sample" in result["main"]["tables"]


def test_catalogue_views(db, table):
    with db.engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE VIEW sample_view AS SELECT * FROM sample"
        )

    result = db.catalogue(schema="main")

    assert "sample_view" in result["main"]["views"]


def test_catalogue_keyword(db, table):
    with db.engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE unrelated (id INTEGER)")
        conn.exec_driver_sql(
            "CREATE VIEW sample_view AS SELECT * FROM sample"
        )

    assert db.catalogue(keyword="SAMPLE") == {
        "main": {
            "tables": ["sample"],
            "views": ["sample_view"],
        }
    }


def test_catalogue_no_matches(db, table):
    assert db.catalogue(keyword="nonexistent") == {}


def test_catalogue_pprint(db, table, capsys):
    result = db.catalogue(pprint=True)
    captured = capsys.readouterr()

    assert "sample" in captured.out
    assert "sample" in result["main"]["tables"]


def test_dispose(db, monkeypatch):
    dispose = Mock()
    monkeypatch.setattr(db.engine, "dispose", dispose)

    db.dispose()

    dispose.assert_called_once_with()