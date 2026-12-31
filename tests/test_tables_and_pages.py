"""Unit tests for the admin table endpoints and the page routes. No database is needed.

The table endpoints are called directly as coroutines with a fake request (only
the session dict is used). get_table and list_tables get a small fake async
session; delete_table gets a fake sync engine patched in place of the real one.
The page routes in app.main are called directly and their FileResponse or
RedirectResponse is checked.
"""
import asyncio
import os

import pytest
from fastapi import HTTPException
from fastapi.responses import FileResponse, RedirectResponse

from app.routers import admin


def run(coro):
    return asyncio.run(coro)


def _request(authenticated=True):
    class Req:
        session = {"admin_authenticated": True} if authenticated else {}
    return Req()


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)

    def mappings(self):
        return self

    def all(self):
        return self._rows


class FakeDB:
    def __init__(self, rows=None, fail=False):
        self.rows = rows or []
        self.fail = fail
        self.calls = []

    async def execute(self, statement, params=None):
        self.calls.append(str(statement))
        if self.fail:
            raise RuntimeError("relation does not exist")
        return FakeResult(self.rows)


# list_tables

def test_list_tables_requires_login():
    with pytest.raises(HTTPException) as exc:
        run(admin.list_tables(_request(authenticated=False), FakeDB()))
    assert exc.value.status_code == 403


def test_list_tables_returns_names_and_skips_system_tables():
    db = FakeDB(rows=[("batch_2023_24",), ("batch_2024_25",)])
    assert run(admin.list_tables(_request(), db)) == {"tables": ["batch_2023_24", "batch_2024_25"]}
    sql = db.calls[0]
    assert "schemaname='public'" in sql
    assert "NOT LIKE 'pg_%'" in sql and "NOT LIKE 'sql_%'" in sql


# get_table

def test_get_table_requires_login():
    db = FakeDB()
    with pytest.raises(HTTPException) as exc:
        run(admin.get_table(_request(authenticated=False), "batch_2024_25", db))
    assert exc.value.status_code == 403
    assert db.calls == []


@pytest.mark.parametrize("name", ["", "bad-name", 'x"; DROP TABLE y; --', "a" * 64])
def test_get_table_rejects_unsafe_names_before_querying(name):
    db = FakeDB()
    with pytest.raises(HTTPException) as exc:
        run(admin.get_table(_request(), name, db))
    assert exc.value.status_code == 400
    assert db.calls == []


def test_get_table_returns_rows_ordered_by_group():
    rows = [{"group_no": 1, "project_title": "Smart Farm"}, {"group_no": 2, "project_title": "IoT Lock"}]
    db = FakeDB(rows=rows)
    assert run(admin.get_table(_request(), "batch_2024_25", db)) == {"rows": rows}
    assert db.calls == ['SELECT * FROM "batch_2024_25" ORDER BY group_no;']


def test_get_table_query_error_returns_404():
    with pytest.raises(HTTPException) as exc:
        run(admin.get_table(_request(), "missing_table", FakeDB(fail=True)))
    assert exc.value.status_code == 404
    assert "missing_table" in exc.value.detail


# delete_table

class FakeConn:
    def __init__(self, engine):
        self.engine = engine

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, statement):
        if self.engine.fail:
            raise RuntimeError("permission denied")
        self.engine.statements.append(str(statement))

    def commit(self):
        self.engine.commits += 1


class FakeEngine:
    def __init__(self, fail=False):
        self.fail = fail
        self.statements = []
        self.commits = 0

    def connect(self):
        return FakeConn(self)


@pytest.fixture
def fake_engine(monkeypatch):
    engine = FakeEngine()
    monkeypatch.setattr(admin, "sync_engine", engine)
    return engine


def test_delete_table_requires_login(fake_engine):
    with pytest.raises(HTTPException) as exc:
        run(admin.delete_table(_request(authenticated=False), "batch_2024_25"))
    assert exc.value.status_code == 403
    assert fake_engine.statements == []


def test_delete_table_rejects_unsafe_name(fake_engine):
    with pytest.raises(HTTPException) as exc:
        run(admin.delete_table(_request(), "batch_2024_25; DROP TABLE x"))
    assert exc.value.status_code == 400
    assert fake_engine.statements == []


def test_delete_table_drops_and_commits(fake_engine):
    result = run(admin.delete_table(_request(), "batch_2022_23"))
    assert result["success"] is True
    assert fake_engine.statements == ['DROP TABLE IF EXISTS "batch_2022_23";']
    assert fake_engine.commits == 1


def test_delete_table_error_returns_500(monkeypatch):
    monkeypatch.setattr(admin, "sync_engine", FakeEngine(fail=True))
    with pytest.raises(HTTPException) as exc:
        run(admin.delete_table(_request(), "batch_2022_23"))
    assert exc.value.status_code == 500


# page routes in app.main

@pytest.fixture
def main_module(monkeypatch):
    # StaticFiles checks its folder relative to the working directory at import.
    monkeypatch.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from app import main
    return main


def test_root_serves_search_page(main_module):
    response = run(main_module.root())
    assert isinstance(response, FileResponse)
    assert response.path == "app/static/index.html"


@pytest.mark.parametrize("route", ["admin_login", "admin_root"])
def test_admin_login_routes_serve_login_page(main_module, route):
    response = run(getattr(main_module, route)())
    assert isinstance(response, FileResponse)
    assert response.path == "app/pages/admin_login.html"


def test_admin_panel_redirects_anonymous_user_to_login(main_module):
    response = run(main_module.admin_panel(_request(authenticated=False)))
    assert isinstance(response, RedirectResponse)
    assert response.status_code == 302
    assert response.headers["location"] == "/admin-login"


def test_admin_panel_served_to_logged_in_admin(main_module):
    response = run(main_module.admin_panel(_request()))
    assert isinstance(response, FileResponse)
    assert response.path == "app/pages/admin_panel.html"


def test_page_files_exist(main_module):
    for path in ("app/static/index.html", "app/pages/admin_login.html", "app/pages/admin_panel.html"):
        assert os.path.isfile(path), path


def test_lifespan_creates_missing_tables_on_startup(main_module, monkeypatch):
    created = []

    class FakeConn:
        async def run_sync(self, fn):
            created.append(fn)

    class FakeBegin:
        async def __aenter__(self):
            return FakeConn()

        async def __aexit__(self, *exc):
            return False

    class FakeEngine:
        def begin(self):
            return FakeBegin()

    monkeypatch.setattr(main_module, "engine", FakeEngine())

    async def start_and_stop():
        async with main_module.lifespan(main_module.app):
            assert created == [main_module.Base.metadata.create_all]

    run(start_and_stop())
    assert len(created) == 1
