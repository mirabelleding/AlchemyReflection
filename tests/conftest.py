import pytest
from alchemy_reflection import Database
from sqlalchemy import Column, Integer, MetaData, String, Table


@pytest.fixture
def db():
    database = Database("sqlite://")
    yield database
    database.dispose()


@pytest.fixture
def table(db):
    metadata = MetaData()

    table = Table(
        "sample",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("name", String),
        Column("value", Integer),
    )

    metadata.create_all(db.engine)

    with db.engine.begin() as conn:
        conn.execute(
            table.insert(),
            [
                {"id": 1, "name": "row_1", "value": 100},
                {"id": 2, "name": "row_2", "value": 200},
                {"id": 3, "name": "row_3", "value": 300},
            ],
        )

    return db.reflect("main.sample")