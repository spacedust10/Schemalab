"""POST /python/data: the rows a Python run starts from, through the SQL guard."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from schemalab.api.python import MAX_ROWS
from tests.api.test_datasets import upload
from tests.conftest import register


def data(client: TestClient, body: dict[str, Any], headers: dict[str, str] | None = None) -> Any:
    return client.post("/python/data", json=body, headers=headers or register(client))


def test_needs_sign_in(client: TestClient) -> None:
    assert client.post("/python/data", json={"sql": "SELECT 1"}).status_code == 401


def test_a_query_on_the_sample_data_returns_columns_and_rows(client: TestClient) -> None:
    got = data(client, {"sql": "SELECT id, amount FROM orders WHERE id <= 3 ORDER BY id"}).json()
    assert got["columns"] == ["id", "amount"]
    assert got["rows"] == [[1, 1.5], [2, 3.0], [3, 4.5]]
    assert got["truncated"] is False


def test_rows_stop_at_the_cap(client: TestClient) -> None:
    # 100 x 100 orders: 10,000 rows. Your own SQL may join as it likes; only the analyst's
    # joins are checked against declared keys.
    got = data(client, {"sql": "SELECT a.id, b.id FROM orders a, orders b"}).json()
    assert len(got["rows"]) == MAX_ROWS
    assert got["truncated"] is True


@pytest.mark.parametrize(
    "sql",
    ["DROP TABLE orders", "SELECT * FROM read_csv('/etc/passwd')", "SELECT nope FROM orders"],
)
def test_a_refused_or_failing_query_says_why(client: TestClient, sql: str) -> None:
    resp = data(client, {"sql": sql})
    assert resp.status_code == 400
    assert resp.json()["detail"]


def test_your_own_tables_need_an_upload_first_then_work(client: TestClient) -> None:
    headers = register(client)
    assert data(client, {"sql": "SELECT 1", "dataset": "mine"}, headers).status_code == 400
    upload(client, headers)
    got = data(client, {"sql": "SELECT count(*) AS n FROM orders", "dataset": "mine"}, headers)
    assert got.json()["rows"] == [[3]]


def test_one_users_tables_are_not_another_users(client: TestClient) -> None:
    alice = register(client, "alice@umich.edu")
    upload(client, alice)
    bob = register(client, "bob@umich.edu")
    resp = data(client, {"sql": "SELECT count(*) FROM orders", "dataset": "mine"}, bob)
    assert resp.status_code == 400  # bob has uploaded nothing; alice's file is not his


def test_values_json_cannot_carry_come_back_as_empty(client: TestClient) -> None:
    sql = "SELECT 'nan'::DOUBLE AS a, 'inf'::DOUBLE AS b, 1.5 AS c"
    resp = data(client, {"sql": sql})
    assert resp.status_code == 200
    assert resp.json()["rows"] == [[None, None, 1.5]]
