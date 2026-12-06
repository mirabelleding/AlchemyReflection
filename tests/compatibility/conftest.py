from __future__ import annotations

import os
from contextlib import ExitStack
from uuid import uuid4

import pytest
from alchemy_reflection import Database
from sqlalchemy import URL, Column, Integer, MetaData, String, Table
from sqlalchemy.engine import make_url


@pytest.fixture(
    scope="session",
    params=[
        "postgresql",
        "duckdb",
        "mssql",
        "mysql",
        "oracle",
        "bigquery",
    ],
)
def db(request):
    with ExitStack() as stack:
        match request.param:
            case "postgresql":
                from testcontainers.postgres import PostgresContainer

                container = stack.enter_context(
                    PostgresContainer("postgres:17", driver="psycopg")
                )
                conn = container.get_connection_url()

            case "duckdb":
                conn = "duckdb:///:memory:"

            case "mssql":
                from testcontainers.mssql import SqlServerContainer

                container = stack.enter_context(
                    SqlServerContainer(
                        "mcr.microsoft.com/mssql/server:2022-latest"
                    )
                )

                url = make_url(container.get_connection_url())
                conn = url.set(
                    drivername="mssql+pyodbc",
                    query={
                        "driver": "ODBC Driver 18 for SQL Server",
                        "TrustServerCertificate": "yes",
                    },
                )

            case "mysql":
                from testcontainers.mysql import MySqlContainer

                container = stack.enter_context(
                    MySqlContainer("mysql:8.4", dbname="test")
                )
                conn = make_url(
                    container.get_connection_url()
                ).set(drivername="mysql+pymysql")

            case "oracle":
                from testcontainers.core.container import DockerContainer
                from testcontainers.core.wait_strategies import LogMessageWaitStrategy

                container = stack.enter_context(
                    DockerContainer("gvenzl/oracle-free:23-slim-faststart")
                    .with_env("ORACLE_RANDOM_PASSWORD", "yes")
                    .with_env("APP_USER", "test_user")
                    .with_env("APP_USER_PASSWORD", "TestPassword123")
                    .with_exposed_ports(1521)
                    .waiting_for(
                        LogMessageWaitStrategy(
                            "DATABASE IS READY TO USE!"
                        ).with_startup_timeout(180)
                    )
                )

                conn = URL.create(
                    "oracle+oracledb",
                    username="test_user",
                    password="TestPassword123",
                    host=container.get_container_host_ip(),
                    port=int(container.get_exposed_port(1521)),
                    query={"service_name": "FREEPDB1"},
                )

            case "bigquery":
                project = os.getenv("BIGQUERY_PROJECT")
                dataset = os.getenv("BIGQUERY_DATASET")

                if not project or not dataset:
                    if os.getenv("CI") == "true":
                        pytest.fail("BigQuery CI configuration is missing")

                    pytest.skip("BigQuery environment variables are not configured")

                conn = f"bigquery://{project}/{dataset}"

        database = Database(conn)
        stack.callback(database.dispose)

        yield database


@pytest.fixture(scope="session")
def schema(db):
    return {
        "postgresql": "public",
        "duckdb": "main",
        "mssql": "dbo",
        "mysql": "test",
        "oracle": "test_user",
        "bigquery": os.getenv("BIGQUERY_DATASET", "compatibility"),
    }[db.engine.dialect.name]


@pytest.fixture(scope="session")
def table(db, schema):
    if db.engine.dialect.name == "bigquery":
        source = f"{schema}.sample_{uuid4().hex[:12]}"

        db.execute(f"""
            CREATE TABLE `{source}` AS
            SELECT 1 AS id, 'row_1' AS name, 100 AS value
            UNION ALL
            SELECT 2, 'row_2', 200
            UNION ALL
            SELECT 3, 'row_3', 300
        """)

        try:
            yield db.reflect(source)
        finally:
            db.execute(f"DROP TABLE IF EXISTS `{source}`")

        return

    metadata = MetaData()

    sample = Table(
        "sample",
        metadata,
        Column("id", Integer, primary_key=True, autoincrement=False),
        Column("name", String(50)),
        Column("value", Integer),
        schema=schema,
    )

    metadata.create_all(db.engine)

    try:
        db.execute(
            sample.insert(),
            [
                {"id": 1, "name": "row_1", "value": 100},
                {"id": 2, "name": "row_2", "value": 200},
                {"id": 3, "name": "row_3", "value": 300},
            ],
        )

        yield db.reflect(f"{schema}.sample")

    finally:
        metadata.drop_all(db.engine)