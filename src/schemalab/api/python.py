"""/python/data: the rows a Python run in the browser starts from.

The query goes through the same guard and locked engine as the analyst (one read-only
SELECT, a row cap, a time limit). The rows go to the signed-in user's own browser, where
Pyodide runs their code; no user code and no model is involved here.
"""

from typing import Annotated, Any

import duckdb
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, StringConstraints

from schemalab.agent.graph import json_value
from schemalab.api.auth import UserDep
from schemalab.api.datasets import EMPTY, Dataset, SampleDb, UploadsDir, dataset_db
from schemalab.api.lakehouse import LakeDir
from schemalab.guards.run import QueryTimeoutError, run_query
from schemalab.guards.sql import UnsafeSQLError

router = APIRouter(tags=["python"])

# Enough rows for statistics; about 1 MB of JSON for a few numeric columns. ponytail: rows go
# as JSON, so dates arrive as text and a wide text table can be large; send Arrow IPC to the
# worker if real analyses need more rows or exact types.
MAX_ROWS = 5000


class DataRequest(BaseModel):
    sql: Annotated[str, StringConstraints(min_length=1, max_length=20_000)]
    dataset: Dataset = "sample"


@router.post("/python/data")
def python_data(
    user: UserDep, body: DataRequest, sample: SampleDb, uploads: UploadsDir, lake: LakeDir
) -> dict[str, Any]:
    db = dataset_db(body.dataset, user, sample, uploads, lake)
    if body.dataset != "sample" and not db.exists():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, EMPTY[body.dataset])
    try:
        result = run_query(db, body.sql, max_rows=MAX_ROWS)
    except (UnsafeSQLError, QueryTimeoutError, duckdb.Error) as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e).splitlines()[0]) from None
    return {
        "columns": result.columns,
        "rows": [[json_value(v) for v in row] for row in result.rows],
        "truncated": result.truncated,
    }
