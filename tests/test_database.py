from unittest.mock import Mock

import pytest
from alchemy_reflection import Database
from alchemy_reflection.execution import QueryExecutor
from alchemy_reflection.reflection import ReflectedTable
from sqlalchemy import URL, CursorResult, Engine
from sqlalchemy.exc import IntegrityError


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


def test_execute_ddl(db):
    db.execute("CREATE TABLE example (id INTEGER PRIMARY KEY)")

    assert "example" in db.catalogue(schema="main")["main"]["tables"]


def test_execute_raw_sql(db, table):
    rowcount = db.execute(
        "UPDATE sample SET value = :value WHERE id = :id",
        {"value": 500, "id": 1},
    )

    assert rowcount == 1
    assert db.query("SELECT value FROM sample WHERE id = 1").to_scalar() == 500


def test_execute_statement(db, table):
    rowcount = db.execute(
        table.update()
        .where(table.c.id == 1)
        .values(value=500)
    )

    assert rowcount == 1
    assert db.query("SELECT value FROM sample WHERE id = 1").to_scalar() == 500


def test_execute_batch(db, table):
    db.execute(
        table.insert(),
        [
            {"id": 4, "name": "row_4", "value": 400},
            {"id": 5, "name": "row_5", "value": 500},
        ],
    )

    assert db.query("SELECT COUNT(*) FROM sample").to_scalar() == 5


def test_execute_zero_rowcount(db, table):
    rowcount = db.execute(
        table.delete().where(table.c.id == -1)
    )

    assert rowcount == 0


def test_execute_returning(db, table):
    db.execute(
        table.insert()
        .values(id=4, name="row_4", value=400)
        .returning(table.c.id)
    )

    assert db.query("SELECT value FROM sample WHERE id = 4").to_scalar() == 400


def test_execute_rollback(db, table):
    with pytest.raises(IntegrityError):
        db.execute(
            table.insert(),
            [
                {"id": 4, "name": "row_4", "value": 400},
                {"id": 1, "name": "duplicate", "value": 500},
            ],
        )

    assert db.query("SELECT COUNT(*) FROM sample").to_scalar() == 3


def test_execution_result(db, table):
    with db.execution("SELECT * FROM sample ORDER BY id") as result:
        assert isinstance(result, CursorResult)
        assert result.returns_rows

        rows = result.fetchall()

    assert rows == [
        (1, "row_1", 100),
        (2, "row_2", 200),
        (3, "row_3", 300),
    ]


def test_execution_returning(db, table):
    with db.execution(
        table.insert()
        .values(id=4, name="row_4", value=400)
        .returning(table.c.id)
    ) as result:
        assert result.scalar_one() == 4

    assert db.query("SELECT value FROM sample WHERE id = 4").to_scalar() == 400


def test_execution_primary_key(db, table):
    with db.execution(
        table.insert().values(id=4, name="row_4", value=400)
    ) as result:
        assert result.inserted_primary_key == (4,)


def test_execution_cleanup(db, table):
    with db.execution("SELECT * FROM sample") as result:
        assert not result.closed
        assert not result.connection.closed

    assert result.closed
    assert result.connection.closed


def test_execution_rollback(db, table):
    with (
        pytest.raises(RuntimeError, match="Rollback"),
        db.execution(
            table.insert().values(id=4, name="row_4", value=400)
        ),
    ):
        raise RuntimeError("Rollback")

    assert db.query("SELECT COUNT(*) FROM sample").to_scalar() == 3


def test_execution_deferred(db, table):
    execution = db.execution(
        table.insert().values(id=4, name="row_4", value=400)
    )

    assert db.query("SELECT COUNT(*) FROM sample").to_scalar() == 3

    with execution:
        pass

    assert db.query("SELECT COUNT(*) FROM sample").to_scalar() == 4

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