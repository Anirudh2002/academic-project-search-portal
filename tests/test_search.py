"""Unit tests for the search and suggestion helpers in app.routers.search.

The database session is replaced by a small fake that records every query and
returns canned rows, so no PostgreSQL server is needed.
"""
import asyncio

import pytest
from fastapi import HTTPException

from app.routers import search


class FakeResult:
    """Mimics the parts of a SQLAlchemy result that the router uses."""

    def __init__(self, rows=None, mappings=None):
        self._rows = rows or []
        self._mappings = mappings or []

    def __iter__(self):
        return iter(self._rows)

    def mappings(self):
        return self

    def all(self):
        return list(self._mappings)


class FakeDB:
    """Async session stand-in.

    ``tables`` is what pg_tables returns, ``columns`` maps a table to its
    column names and ``matches`` maps a table to the rows a search returns.
    Tables listed in ``failing`` raise on the search query.
    """

    def __init__(self, tables=(), columns=None, matches=None, suggestions=None, failing=()):
        self.tables = list(tables)
        self.columns = columns or {}
        self.matches = matches or {}
        self.suggestions = suggestions or []
        self.failing = set(failing)
        self.calls = []

    async def execute(self, query, params=None):
        sql = str(query)
        self.calls.append((sql, params or {}))
        if "pg_tables" in sql:
            return FakeResult(rows=[(t,) for t in self.tables])
        if "information_schema.columns" in sql:
            return FakeResult(rows=[(c,) for c in self.columns.get(params["table_name"], [])])
        if "AS suggestion" in sql:
            return FakeResult(rows=[(s,) for s in self.suggestions])
        for table, rows in self.matches.items():
            if f'FROM "{table}"' in sql:
                if table in self.failing:
                    raise RuntimeError("boom")
                return FakeResult(mappings=rows)
        for table in self.failing:
            if f'FROM "{table}"' in sql:
                raise RuntimeError("boom")
        return FakeResult()


def run(coro):
    return asyncio.run(coro)


def last_sql(db):
    return db.calls[-1][0]


# get_year_tables

def test_year_tables_are_sorted_and_hyphenated():
    db = FakeDB(tables=["batch_2024_25", "batch_2022_23"])
    assert run(search.get_year_tables(db)) == ["batch-2022-23", "batch-2024-25"]


def test_year_tables_skip_unsafe_and_blocklisted_names():
    db = FakeDB(tables=["projects", "alembic_version", "bad-name", "has space", "x" * 64])
    assert run(search.get_year_tables(db)) == ["projects"]


def test_year_tables_empty_database():
    assert run(search.get_year_tables(FakeDB())) == []


# get_table_columns

def test_table_columns_passes_table_name_as_parameter():
    db = FakeDB(columns={"projects": ["group_no", "usn"]})
    assert run(search.get_table_columns(db, "projects")) == ["group_no", "usn"]
    assert db.calls[0][1] == {"table_name": "projects"}


# search_single_table: how the query is built

BASE_COLUMNS = ["group_no", "usn", "name", "project_title", "guide_name", "outcomes", "proof_link"]


def test_title_search_only_matches_project_title():
    db = FakeDB(columns={"t": BASE_COLUMNS})
    run(search.search_single_table("t", "network", db, "title"))
    sql, params = db.calls[-1]
    assert "COALESCE(project_title, '')) @@" in sql
    assert "COALESCE(guide_name, '')) @@" not in sql
    assert params == {"search_term": "network"}


def test_guide_search_only_matches_guide_name():
    db = FakeDB(columns={"t": BASE_COLUMNS})
    run(search.search_single_table("t", "rao", db, "guide"))
    sql = last_sql(db)
    assert "COALESCE(guide_name, '')) @@" in sql
    assert "COALESCE(project_title, '')) @@" not in sql


def test_all_search_uses_search_vector_when_present():
    db = FakeDB(columns={"t": BASE_COLUMNS + ["search_vector"]})
    run(search.search_single_table("t", "iot", db))
    sql = last_sql(db)
    assert "search_vector @@ plainto_tsquery" in sql
    assert "setweight" not in sql


def test_all_search_weights_title_above_guide_without_search_vector():
    db = FakeDB(columns={"t": BASE_COLUMNS})
    run(search.search_single_table("t", "iot", db))
    sql = last_sql(db)
    assert "COALESCE(project_title, '')), 'A'" in sql
    assert "COALESCE(guide_name,  '')), 'B'" in sql


def test_missing_link_columns_are_filled_with_empty_strings():
    db = FakeDB(columns={"t": BASE_COLUMNS})
    run(search.search_single_table("t", "iot", db))
    sql = last_sql(db)
    assert "'' AS ppt_links" in sql
    assert "'' AS report_links" in sql


def test_existing_link_columns_are_selected():
    db = FakeDB(columns={"t": BASE_COLUMNS + ["ppt_links", "report_links"]})
    run(search.search_single_table("t", "iot", db))
    sql = last_sql(db)
    assert "COALESCE(ppt_links, '')" in sql
    assert "COALESCE(report_links, '')" in sql


def test_query_error_returns_empty_list():
    db = FakeDB(columns={"t": BASE_COLUMNS}, failing={"t"})
    assert run(search.search_single_table("t", "iot", db)) == []


# search_projects

def test_unknown_year_is_rejected():
    db = FakeDB(tables=["batch_2024_25"])
    with pytest.raises(HTTPException) as exc:
        run(search.search_projects("batch-1999-00", "iot", db))
    assert exc.value.status_code == 400


def test_single_year_results_carry_hyphenated_year():
    db = FakeDB(
        tables=["batch_2024_25"],
        matches={"batch_2024_25": [{"project_title": "Smart Farm", "rank": 0.5}]},
    )
    results = run(search.search_projects("batch-2024-25", "farm", db))
    assert results == [{"project_title": "Smart Farm", "rank": 0.5, "project_year": "batch-2024-25"}]


def test_all_years_sorted_by_year_then_rank():
    db = FakeDB(
        tables=["batch_2024_25", "batch_2022_23"],
        matches={
            "batch_2024_25": [{"project_title": "C", "rank": 0.9}],
            "batch_2022_23": [
                {"project_title": "B", "rank": 0.1},
                {"project_title": "A", "rank": 0.7},
            ],
        },
    )
    results = run(search.search_projects("all", "x", db))
    assert [r["project_title"] for r in results] == ["A", "B", "C"]
    assert [r["project_year"] for r in results] == ["batch-2022-23", "batch-2022-23", "batch-2024-25"]


def test_all_years_skips_a_failing_table():
    db = FakeDB(
        tables=["batch_2022_23", "batch_2024_25"],
        matches={"batch_2024_25": [{"project_title": "C", "rank": 0.9}]},
        failing={"batch_2022_23"},
    )
    results = run(search.search_projects("all", "x", db))
    assert [r["project_title"] for r in results] == ["C"]


# suggestions

def test_suggestion_pattern_escapes_wildcards():
    db = FakeDB()
    run(search.get_table_suggestions("t", "50%_off", db))
    assert db.calls[-1][1] == {"pattern": r"%50\%\_off%"}


@pytest.mark.parametrize(
    "search_type, present, absent",
    [
        ("title", "project_title ILIKE", "guide_name ILIKE"),
        ("guide", "guide_name ILIKE", "project_title ILIKE"),
    ],
)
def test_suggestions_use_only_the_chosen_column(search_type, present, absent):
    db = FakeDB()
    run(search.get_table_suggestions("t", "ab", db, search_type))
    sql = last_sql(db)
    assert present in sql
    assert absent not in sql


def test_suggestions_for_all_union_both_columns():
    db = FakeDB()
    run(search.get_table_suggestions("t", "ab", db))
    sql = last_sql(db)
    assert "project_title ILIKE" in sql and "guide_name ILIKE" in sql
    assert " UNION " in sql


def test_suggestions_drop_empty_values():
    db = FakeDB(suggestions=["Fake News Detection", "", None])
    assert run(search.get_table_suggestions("t", "det", db)) == ["Fake News Detection"]


def test_all_year_suggestions_are_deduplicated_sorted_and_capped():
    names = [f"Project {i:02d}" for i in range(12)] + ["Project 00"]
    db = FakeDB(tables=["a", "b"], suggestions=names)
    result = run(search.get_suggestions("all", "proj", db))
    assert result == sorted(set(names))[:10]


def test_suggestions_reject_unknown_year():
    db = FakeDB(tables=["a"])
    with pytest.raises(HTTPException) as exc:
        run(search.get_suggestions("zzz", "ab", db))
    assert exc.value.status_code == 400
