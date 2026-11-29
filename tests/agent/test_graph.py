"""The analyst loop: plan -> write SQL -> guarded run -> critic -> answer, with retries."""

from pathlib import Path
from typing import Any

import duckdb
import litellm
import pytest

from schemalab.agent.graph import extract_sql, redact_values, run_agent
from tests.agent.scripted import MODEL, ScriptedGateway

PLAN = "Count rows in orders."
GOOD_SQL = "```sql\nSELECT count(*) AS n FROM orders\n```"
OK = '{"ok": true}'


def steps(events: list[dict[str, Any]]) -> list[str]:
    return [e["step"] for e in events]


def run(db: Path, gw: ScriptedGateway, question: str = "How many orders?") -> list[dict[str, Any]]:
    return list(run_agent(question, db, gw))


def test_happy_path_streams_every_step(sample_db: Path) -> None:
    gw = ScriptedGateway(PLAN, GOOD_SQL, OK)
    events = run(sample_db, gw)
    assert steps(events) == ["schema", "plan", "sql", "result", "critic", "answer"]
    assert events[1]["text"] == PLAN
    assert events[2]["sql"] == "SELECT COUNT(*) AS n FROM orders"
    assert events[2]["attempt"] == 1
    assert events[3]["rows"] == [[100]]
    assert gw.replies == []


def test_sql_writer_sees_the_plan(sample_db: Path) -> None:
    gw = ScriptedGateway(PLAN, GOOD_SQL, OK)
    run(sample_db, gw)
    assert PLAN in gw.prompt(1)


def test_guard_rejection_is_fed_back_and_retried(sample_db: Path) -> None:
    gw = ScriptedGateway(PLAN, "DROP TABLE orders", GOOD_SQL, OK)
    events = run(sample_db, gw)
    assert steps(events) == ["schema", "plan", "retry", "sql", "result", "critic", "answer"]
    retry = events[2]
    assert (
        retry["stage"] == "guard" and retry["attempt"] == 1 and retry["sql"] == "DROP TABLE orders"
    )
    assert "DROP" in gw.prompt(2)  # the second SQL prompt carries the guard's message
    assert events[3]["attempt"] == 2


def test_database_error_is_fed_back_and_retried(sample_db: Path) -> None:
    gw = ScriptedGateway(PLAN, "SELECT nope FROM orders", GOOD_SQL, OK)
    events = run(sample_db, gw)
    assert events[2]["step"] == "retry" and events[2]["stage"] == "run"
    assert "nope" in gw.prompt(2)


def test_gives_up_after_three_attempts(sample_db: Path) -> None:
    gw = ScriptedGateway(PLAN, "DROP TABLE a", "DROP TABLE b", "DROP TABLE c")
    events = run(sample_db, gw)
    assert steps(events) == ["schema", "plan", "retry", "retry", "error"]
    assert events[-1]["stage"] == "guard"
    assert events[-1]["attempts"] == 3


def test_model_outage_ends_with_an_error(sample_db: Path) -> None:
    down = litellm.APIConnectionError("connection refused", llm_provider="ollama", model=MODEL)
    events = run(sample_db, ScriptedGateway(down))
    assert steps(events) == ["schema", "error"]
    assert events[-1]["stage"] == "model"


ISSUE = '{"ok": false, "issue": "Groups by date, but the question only asks per customer."}'


def test_critic_objection_lowers_confidence_without_a_rewrite(sample_db: Path) -> None:
    # #24: across 54 eval questions the critic's rewrites fixed no answer and broke two right
    # ones, while its verdict separated right from wrong answers well. So it judges only.
    gw = ScriptedGateway(PLAN, GOOD_SQL, ISSUE)
    events = run(sample_db, gw)
    assert steps(events) == ["schema", "plan", "sql", "result", "critic", "answer"]
    assert events[4]["ok"] is False and "per customer" in events[4]["issue"]
    answer = events[-1]
    assert answer["confidence"]["label"] == "low"
    assert any("per customer" in r for r in answer["confidence"]["reasons"])
    assert answer["provenance"]["attempts"] == 1
    assert gw.replies == []


def test_critic_never_sees_row_values(sample_db: Path) -> None:
    gw = ScriptedGateway(PLAN, "SELECT name FROM customers ORDER BY name", OK)
    events = run(sample_db, gw)
    assert ["c0"] in events[3]["rows"]
    critic_prompt = gw.prompt(2)
    assert "SELECT name FROM customers" in critic_prompt and "10 rows" in critic_prompt
    assert not any(f"c{i}" in critic_prompt.split() for i in range(10))


def test_empty_result_is_retried_without_asking_the_critic(sample_db: Path) -> None:
    empty = "SELECT * FROM orders WHERE amount < 0"
    gw = ScriptedGateway(PLAN, empty, GOOD_SQL, OK)
    events = run(sample_db, gw)
    assert steps(events) == [
        "schema",
        "plan",
        "sql",
        "result",
        "critic",
        "sql",
        "result",
        "critic",
        "answer",
    ]
    assert events[4]["ok"] is False and "no rows" in events[4]["issue"]
    assert "model" not in events[4]  # decided without a model call


def test_unreadable_critic_reply_counts_as_no_verdict(sample_db: Path) -> None:
    gw = ScriptedGateway(PLAN, GOOD_SQL, "Looks fine to me!")
    events = run(sample_db, gw)
    assert events[-2]["step"] == "critic" and events[-2]["ok"] is None
    assert events[-1]["step"] == "answer"


def test_answer_has_text_confidence_and_provenance(sample_db: Path) -> None:
    gw = ScriptedGateway(PLAN, GOOD_SQL, OK)
    answer = run(sample_db, gw)[-1]
    assert answer["text"] == "n is 100."
    assert answer["confidence"]["label"] == "high"
    prov = answer["provenance"]
    assert prov["sql"] == "SELECT COUNT(*) AS n FROM orders"
    assert prov["tables"] == ["orders"]
    assert prov["attempts"] == 1
    assert prov["models"] == [MODEL]
    assert prov["results_shared_with_model"] is False


def test_shared_results_let_the_model_word_the_answer(sample_db: Path) -> None:
    gw = ScriptedGateway(PLAN, GOOD_SQL, OK, "There are 100 orders.")
    answer = list(run_agent("How many orders?", sample_db, gw, share_results=True))[-1]
    assert answer["text"] == "There are 100 orders."
    assert "100" in gw.prompt(3)
    assert answer["provenance"]["results_shared_with_model"] is True


@pytest.mark.parametrize(
    "text",
    [
        "SELECT count(*) FROM orders",
        "```sql\nSELECT count(*) FROM orders\n```",
        "Here is the query:\n```\nSELECT count(*) FROM orders;\n```\nIt counts orders.",
        "```SQL\nSELECT count(*) FROM orders\n```",
    ],
)
def test_extracts_sql_from_model_replies(text: str) -> None:
    assert extract_sql(text).rstrip(";") == "SELECT count(*) FROM orders"


def test_database_errors_reach_the_model_without_row_values(tmp_path: Path) -> None:
    db = tmp_path / "p.duckdb"
    with duckdb.connect(str(db)) as con:
        con.execute("CREATE TABLE patients (full_name VARCHAR, balance BIGINT, contact VARCHAR)")
        con.execute("INSERT INTO patients VALUES ('Zanzibar Quill', 987654321, 'zq@example.com')")
    leaky = [
        "SELECT CAST(full_name AS INTEGER) FROM patients",  # quotes the string value
        "SELECT CAST(balance AS TINYINT) FROM patients",  # quotes the number
        "SELECT CAST(full_name AS DATE) FROM patients",  # double-quotes the value
        "SELECT strptime(full_name, '%Y') FROM patients",  # double-quotes it too
        "SELECT error(contact) FROM patients",  # the raw value, no quotes at all
    ]
    for sql in leaky:
        gw = ScriptedGateway(PLAN, sql, "SELECT count(*) FROM patients", OK)
        events = list(run_agent("?", db, gw))
        retry = events[2]
        assert retry["step"] == "retry" and retry["stage"] == "run"
        retry_prompt = gw.prompt(2)
        for value in ["Zanzibar", "987654321", "zq@example.com"]:
            assert value not in retry_prompt, (sql, retry_prompt)
        assert "Error" in retry_prompt  # the model still learns what went wrong


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "Conversion Error: Could not convert string 'Zanzibar Quill' to INT32",
            "Conversion Error: Could not convert string '<value>' to INT32",
        ),
        (
            "Type INT64 with value 987654321 can't be cast",
            "Type INT64 with value <number> can't be cast",
        ),
        ('Referenced column "nope" not found', 'Referenced column "nope" not found'),
        ('invalid date field format: "ana@x.com"', 'invalid date field format: "<value>"'),
        ("Invalid Input Error: zq@example.com", "Invalid Input Error: <value>"),
        ("value 'O''Brien' and -3.5", "value '<value>' and <number>"),
    ],
)
def test_redact_values_keeps_identifiers_and_types(message: str, expected: str) -> None:
    assert redact_values(message, {"nope"}) == expected


def test_missing_database_says_how_to_build_it(tmp_path: Path) -> None:
    events = list(run_agent("?", tmp_path / "missing.duckdb", ScriptedGateway()))
    assert steps(events) == ["error"]
    assert events[0]["stage"] == "data"
    assert "python -m schemalab.datasets" in events[0]["message"]


def test_database_without_tables_says_how_to_build_it(tmp_path: Path) -> None:
    db = tmp_path / "empty.duckdb"
    duckdb.connect(str(db)).close()
    events = list(run_agent("?", db, ScriptedGateway()))
    assert steps(events) == ["error"] and events[0]["stage"] == "data"


def test_prompts_forbid_filters_the_question_does_not_ask_for(sample_db: Path) -> None:
    # Live run: "Which borough had the most trips?" came back with WHERE passenger_count > 1,
    # and the critic approved it at high confidence.
    gw = ScriptedGateway(PLAN, GOOD_SQL, OK)
    run(sample_db, gw)
    plan, write_sql, critic = gw.prompt(0), gw.prompt(1), gw.prompt(2)
    for prompt in (plan, write_sql):
        assert "Add no filter the question does not ask for" in prompt
    assert "a filter the question does not ask for" in critic


def test_unknown_column_retry_lists_the_real_columns(sample_db: Path) -> None:
    # Live run: llama3.1 wrote COUNT(tt.TripID) three times; DuckDB's hint named one column.
    gw = ScriptedGateway(PLAN, "SELECT COUNT(o.TripID) FROM orders AS o", GOOD_SQL, OK)
    run(sample_db, gw)
    retry_message = gw.calls[2][-1]["content"]
    assert "orders" in retry_message
    for column in ("id", "customer_id", "amount"):
        assert column in retry_message
    assert "customers" not in retry_message  # only tables the query used


def test_critic_can_be_switched_off(sample_db: Path) -> None:
    # The eval harness compares runs with and without the reviewer (#24).
    gw = ScriptedGateway(PLAN, GOOD_SQL)
    events = list(run_agent("How many orders?", sample_db, gw, critic=False))
    assert steps(events) == ["schema", "plan", "sql", "result", "answer"]
    assert gw.replies == []
    assert "the reviewer was off" in events[-1]["confidence"]["reasons"]


def test_category_values_reach_the_model_only_when_allowed(sample_db: Path) -> None:
    hidden = ScriptedGateway(PLAN, GOOD_SQL, OK)
    answer = list(run_agent("How many orders?", sample_db, hidden))[-1]
    assert "'c1'" not in hidden.prompt(0)
    assert answer["provenance"]["categories_shared_with_model"] is False

    shown = ScriptedGateway(PLAN, GOOD_SQL, OK)
    # public: the sample data, whose `name` column is not withheld as personal data
    answer = list(run_agent("How many orders?", sample_db, shown, categories=True, public=True))[-1]
    assert "name VARCHAR -- values: 'c0', 'c1'" in shown.prompt(0)
    assert "name VARCHAR -- values:" in shown.prompt(1)  # the SQL writer sees them too
    assert answer["provenance"]["categories_shared_with_model"] is True


def test_a_query_over_empty_tables_answers_once_and_says_why(sample_db: Path) -> None:
    with duckdb.connect(str(sample_db)) as con:
        con.execute("CREATE TABLE person (id INTEGER, name VARCHAR)")  # no rows, as uploaded
    gw = ScriptedGateway("List people.", "SELECT * FROM person")
    events = run(sample_db, gw, "Who are the people?")
    assert steps(events) == ["schema", "plan", "sql", "result", "critic", "answer"]
    assert "person has no rows" in events[-1]["text"]
    assert "model" not in events[4]  # decided without a model call


JOIN_SQL = (
    "```sql\nSELECT c.name, sum(o.amount) AS total FROM orders o JOIN customers c "
    "ON o.customer_id = c.id GROUP BY 1\n```"
)
WRONG_JOIN = (
    "```sql\nSELECT c.name, sum(o.amount) FROM orders o JOIN customers c "
    "ON o.id = c.id GROUP BY 1\n```"
)


def test_the_model_is_told_which_joins_exist(keyed_db: Path) -> None:
    gw = ScriptedGateway(PLAN, JOIN_SQL, OK)
    events = run(keyed_db, gw)
    assert "only when the question needs columns from both" in gw.prompt(0)
    assert "orders.customer_id = customers.id" in gw.prompt(0)
    provenance = events[-1]["provenance"]
    assert provenance["joins"] == ["customers.id = orders.customer_id"]
    assert provenance["joins_checked"] is True


def test_a_wrong_join_is_refused_and_the_retry_learns_the_right_one(keyed_db: Path) -> None:
    gw = ScriptedGateway(PLAN, WRONG_JOIN, JOIN_SQL, OK)
    events = run(keyed_db, gw)
    retry = next(e for e in events if e["step"] == "retry")
    assert retry["stage"] == "guard"
    assert "customers joins only as: customers.id = orders.customer_id" in retry["message"]
    assert "customers.id = orders.customer_id" in gw.prompt(2)
    assert events[-1]["step"] == "answer"


def test_answers_on_data_without_keys_say_joins_went_unchecked(sample_db: Path) -> None:
    gw = ScriptedGateway(PLAN, GOOD_SQL, OK)
    provenance = run(sample_db, gw)[-1]["provenance"]
    assert provenance["joins_checked"] is False
    assert "columns from both" not in gw.prompt(0)


def test_shared_result_rows_leave_out_columns_that_look_personal(tmp_path: Path) -> None:
    db = tmp_path / "p.duckdb"
    with duckdb.connect(str(db)) as con:
        con.execute("CREATE TABLE people (region VARCHAR, contact VARCHAR, spent BIGINT)")
        con.execute("INSERT INTO people VALUES ('North', 'zq@example.com', 7)")
    sql = "SELECT region, contact, spent FROM people"
    gw = ScriptedGateway(PLAN, sql, OK, "One person in North spent 7.")
    events = list(run_agent("Who spent what?", db, gw, share_results=True))
    answer_prompt = gw.prompt(3)
    assert "North" in answer_prompt and "7" in answer_prompt
    assert "zq@example.com" not in answer_prompt and "contact" not in answer_prompt
    result = next(e for e in events if e["step"] == "result")
    assert result["rows"] == [["North", "zq@example.com", 7]]  # the user still sees it all
