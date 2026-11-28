"""Models run in the order their tables need, worked out from each model's SQL."""

import pytest

from schemalab.lakehouse import (
    MAX_TRACED_COLUMNS,
    LakehouseError,
    check_models,
    lineage,
    order_models,
)

BRONZE = [{"layer": "bronze", "name": "orders"}]


def model(layer: str, name: str, sql: str) -> dict[str, str]:
    return {"layer": layer, "name": name, "sql": sql}


def targets(models: list[dict[str, str]]) -> list[str]:
    return [f"{x['layer']}.{x['name']}" for x in models]


def test_a_silver_model_runs_after_the_silver_model_it_reads_whatever_the_listed_order() -> None:
    models = [
        model("gold", "total", "SELECT count(*) AS n FROM silver_big"),
        model("silver", "big", "SELECT id FROM silver_paid WHERE id > 1"),
        model("silver", "paid", "SELECT id FROM bronze_orders"),
    ]
    assert targets(check_models(models, BRONZE)) == ["silver.paid", "silver.big", "gold.total"]


def test_models_that_need_nothing_keep_the_order_they_were_listed_in() -> None:
    models = [
        model("silver", "b", "SELECT 1 AS x"),
        model("gold", "g", "SELECT 2 AS x"),
        model("silver", "a", "SELECT 3 AS x"),
    ]
    assert targets(order_models(models)) == ["silver.b", "gold.g", "silver.a"]


def test_a_cte_named_like_a_model_is_not_a_dependency() -> None:
    models = [
        model("silver", "a", "WITH silver_b AS (SELECT 1 AS x) SELECT x FROM silver_b"),
        model("silver", "b", "SELECT 1 AS x FROM silver_a"),
    ]
    assert targets(order_models(models)) == ["silver.a", "silver.b"]


def test_a_cte_in_one_subquery_does_not_hide_a_model_read_in_another() -> None:
    sql = "SELECT * FROM (WITH silver_b AS (SELECT 1 AS x) SELECT x FROM silver_b), silver_b"
    models = [model("silver", "a", sql), model("silver", "b", "SELECT 1 AS x")]
    assert targets(order_models(models)) == ["silver.b", "silver.a"]


def test_models_that_read_each_other_are_refused_with_the_loop_named() -> None:
    models = [
        model("silver", "a", "SELECT id FROM silver_b"),
        model("silver", "b", "SELECT id FROM silver_a"),
    ]
    with pytest.raises(LakehouseError, match=r"loop: silver\.(a|b) → silver\.(a|b) → silver\."):
        check_models(models, BRONZE)


def test_a_model_may_read_its_own_previous_table() -> None:
    tables = [*BRONZE, {"layer": "silver", "name": "paid"}]
    sql = "SELECT id FROM silver_paid UNION SELECT id FROM bronze_orders"
    models = [model("silver", "paid", sql)]
    assert targets(check_models(models, tables)) == ["silver.paid"]


def test_gold_still_cannot_read_gold() -> None:
    models = [model("gold", "a", "SELECT 1 AS x"), model("gold", "b", "SELECT x FROM gold_a")]
    with pytest.raises(LakehouseError, match=r"gold\.b"):
        check_models(models, BRONZE)


def test_a_model_that_does_not_parse_is_ordered_as_is_and_refused_by_the_check() -> None:
    models = [model("silver", "a", "SELEC oops"), model("silver", "b", "SELECT 1 AS x")]
    assert targets(order_models(models)) == ["silver.a", "silver.b"]
    with pytest.raises(LakehouseError, match=r"silver\.a"):
        check_models(models, BRONZE)


def test_lineage_links_each_model_to_the_tables_it_reads() -> None:
    models = [
        model(
            "silver",
            "paid",
            "SELECT o.id, o.amount FROM bronze_orders o JOIN bronze_refunds r ON o.id = r.id",
        ),
        model(
            "gold",
            "total",
            "WITH t AS (SELECT amount FROM silver_paid) SELECT sum(amount) AS n FROM t",
        ),
        model("gold", "broken", "SELEC oops"),
    ]
    assert lineage(models, [])["edges"] == [
        {"from": "bronze.orders", "to": "silver.paid"},
        {"from": "bronze.refunds", "to": "silver.paid"},
        {"from": "silver.paid", "to": "gold.total"},
    ]


ORDERS = [{"layer": "bronze", "name": "orders", "columns": [{"name": "id"}, {"name": "amount"}]}]


def test_each_output_column_traces_to_the_columns_it_comes_from() -> None:
    models = [
        model("silver", "paid", "SELECT * FROM bronze_orders"),
        model(
            "gold",
            "total",
            "SELECT p.id, sum(p.amount) AS total, count(*) AS n FROM silver_paid p GROUP BY p.id",
        ),
    ]
    columns = lineage(models, ORDERS)["columns"]
    assert columns["silver.paid"] == {
        "id": [{"table": "bronze.orders", "column": "id"}],
        "amount": [{"table": "bronze.orders", "column": "amount"}],
    }
    # Through the silver model's own SQL, even before it has ever been built.
    assert columns["gold.total"] == {
        "id": [{"table": "bronze.orders", "column": "id"}],
        "total": [{"table": "bronze.orders", "column": "amount"}],
        "n": [],
    }


def test_column_lineage_is_unknown_when_it_cannot_be_traced() -> None:
    models = [
        model("silver", "a", "SELECT * FROM bronze_unbuilt"),
        model("silver", "b", "SELEC oops"),
    ]
    result = lineage(models, ORDERS)
    assert result["columns"] == {"silver.a": None, "silver.b": None}
    assert set(result["untraced"]) == {"silver.a", "silver.b"}


def test_a_model_that_does_not_even_tokenize_is_not_traced_and_says_so() -> None:
    result = lineage([model("silver", "a", "SELECT 'oops FROM bronze_orders")], ORDERS)
    assert result["edges"] == []
    assert result["columns"] == {"silver.a": None}
    assert result["untraced"] == {"silver.a": "its SQL does not parse"}


def test_a_star_from_an_unbuilt_table_says_why_it_is_not_traced() -> None:
    result = lineage([model("silver", "a", "SELECT * FROM bronze_unbuilt")], ORDERS)
    assert result["untraced"] == {"silver.a": "it selects * from a table that has not been built"}


def test_a_model_reading_its_own_last_build_draws_no_arrow_to_itself() -> None:
    tables = [*ORDERS, {"layer": "silver", "name": "a", "columns": [{"name": "id"}]}]
    sql = "SELECT id FROM silver_a UNION SELECT id FROM bronze_orders"
    assert lineage([model("silver", "a", sql)], tables)["edges"] == [
        {"from": "bronze.orders", "to": "silver.a"}
    ]


def test_a_column_that_cannot_be_placed_is_unknown_not_computed_from_nothing() -> None:
    sql = (
        "SELECT id, nope, count(*) AS n FROM bronze_orders o JOIN bronze_items i USING (id) "
        "GROUP BY ALL"
    )
    columns = lineage([model("gold", "g", sql)], ORDERS)["columns"]["gold.g"]
    assert columns["nope"] is None  # neither table is known to have it
    assert columns["n"] == []


def test_column_names_keep_the_spelling_the_table_and_the_model_use() -> None:
    trips = [{"layer": "bronze", "name": "trips", "columns": [{"name": "PULocationID"}]}]
    sql = 'SELECT PULocationID, "PULocationID" AS Pickup FROM bronze_trips'
    assert lineage([model("silver", "t", sql)], trips)["columns"]["silver.t"] == {
        "PULocationID": [{"table": "bronze.trips", "column": "PULocationID"}],
        "Pickup": [{"table": "bronze.trips", "column": "PULocationID"}],
    }


def test_models_that_read_each_other_in_a_loop_are_reported_not_drawn() -> None:
    models = [
        model("silver", "a", "SELECT id FROM silver_b"),
        model("silver", "b", "SELECT id FROM silver_a"),
    ]
    assert lineage(models, ORDERS)["loop"].startswith("These models read each other in a loop")
    assert lineage(models[:1], ORDERS)["loop"] is None


def test_a_very_wide_model_is_not_traced_column_by_column() -> None:
    columns = ", ".join(f"c{i}" for i in range(MAX_TRACED_COLUMNS + 1))
    result = lineage([model("silver", "w", f"SELECT {columns} FROM bronze_orders")], ORDERS)
    assert result["columns"] == {"silver.w": None}
    assert result["untraced"] == {"silver.w": f"it has more than {MAX_TRACED_COLUMNS} columns"}
    assert result["edges"] == [{"from": "bronze.orders", "to": "silver.w"}]


def test_lineage_is_worked_out_once_for_the_same_models_and_tables() -> None:
    models = [model("silver", "a", "SELECT id FROM bronze_orders")]
    assert lineage(models, ORDERS) is lineage([dict(m) for m in models], list(ORDERS))


def test_a_model_traces_through_the_silver_models_it_reads_but_no_further() -> None:
    # Each extra hop multiplies sqlglot's work on every overview load, so one hop it is.
    models = [
        model("silver", "a", "SELECT id FROM bronze_orders"),
        model("silver", "b", "SELECT id FROM silver_a"),
        model("gold", "c", "SELECT id FROM silver_b"),
    ]
    columns = lineage(models, ORDERS)["columns"]
    assert columns["silver.b"] == {"id": [{"table": "bronze.orders", "column": "id"}]}
    assert columns["gold.c"] == {"id": [{"table": "silver.a", "column": "id"}]}


def test_a_model_sqlglot_cannot_place_a_column_of_is_not_traced_and_says_why() -> None:
    sql = "SELECT id, o.nope FROM bronze_orders o"  # o.nope fails sqlglot's whole pass
    result = lineage([model("gold", "g", sql)], ORDERS)
    assert result["columns"] == {"gold.g": None}
    assert result["untraced"] == {"gold.g": "a column could not be placed in a table it reads"}
