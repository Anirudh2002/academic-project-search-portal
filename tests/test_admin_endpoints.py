"""Unit tests for the admin session and row endpoints. No database is needed.

The endpoints are called directly as coroutines with a fake request (only the
session dict is used) and a small fake async session that records each SQL
statement it is asked to run.
"""
import asyncio
import json
import os
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.responses import FileResponse

from app.routers import admin


def run(coro):
    return asyncio.run(coro)


def _request(authenticated=True):
    return SimpleNamespace(session={"admin_authenticated": True} if authenticated else {})


class FakeResult:
    def __init__(self, rows=None, first=None):
        self._rows = rows or []
        self._first = first

    def __iter__(self):
        return iter(self._rows)

    def mappings(self):
        return self

    def first(self):
        return self._first

    def all(self):
        return self._rows


class FakeDB:
    """Records SQL and params; answers the column lookup and RETURNING queries."""

    def __init__(self, columns=("group_no", "project_title", "guide_name", "usn", "name"),
                 returned_row=None):
        self.columns = columns
        self.returned_row = returned_row
        self.calls = []
        self.commits = 0

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.calls.append((sql, params))
        if "information_schema.columns" in sql:
            return FakeResult(rows=[(c,) for c in self.columns])
        if "RETURNING" in sql:
            return FakeResult(first=self.returned_row)
        return FakeResult()

    async def commit(self):
        self.commits += 1


def _body(response):
    return json.loads(response.body)


# login, verify_session, logout

@pytest.fixture
def admin_env(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "secret")


def test_login_with_correct_credentials_sets_session(admin_env):
    request = _request(authenticated=False)
    response = run(admin.login(request, username="admin", password="secret"))
    assert request.session["admin_authenticated"] is True
    body = _body(response)
    assert body["success"] is True
    assert body["redirect"] == "/admin-panel"


@pytest.mark.parametrize("username,password", [("admin", "wrong"), ("other", "secret"), ("", "")])
def test_login_with_wrong_credentials_is_rejected(admin_env, username, password):
    request = _request(authenticated=False)
    with pytest.raises(HTTPException) as exc:
        run(admin.login(request, username=username, password=password))
    assert exc.value.status_code == 401
    assert "admin_authenticated" not in request.session


def test_verify_session_accepts_logged_in_admin():
    response = run(admin.verify_admin_session(_request()))
    assert _body(response) == {"authenticated": True}


def test_verify_session_rejects_anonymous_user():
    with pytest.raises(HTTPException) as exc:
        run(admin.verify_admin_session(_request(authenticated=False)))
    assert exc.value.status_code == 401


def test_logout_clears_session_and_is_safe_to_repeat():
    request = _request()
    assert _body(run(admin.logout(request)))["success"] is True
    assert "admin_authenticated" not in request.session
    assert _body(run(admin.logout(request)))["success"] is True


# download_template

def test_download_template_serves_the_bundled_workbook():
    response = run(admin.download_template())
    assert isinstance(response, FileResponse)
    assert response.filename == "excel_format_template.xlsx"


def test_download_template_missing_file_returns_404(monkeypatch, tmp_path):
    monkeypatch.setattr(admin, "TEMPLATE_PATH", os.path.join(tmp_path, "missing.xlsx"))
    with pytest.raises(HTTPException) as exc:
        run(admin.download_template())
    assert exc.value.status_code == 404


# Guards shared by the row endpoints

def _row_calls(request, table, db):
    return [
        admin.get_table(request, table_name=table, db=db),
        admin.insert_row(request, table_name=table, data={"group_no": 1}, db=db),
        admin.update_row(request, table_name=table, group_no=1, data={"guide_name": "x"}, db=db),
        admin.delete_row(request, table_name=table, group_no=1, db=db),
    ]


def test_row_endpoints_require_login():
    db = FakeDB()
    for coro in _row_calls(_request(authenticated=False), "projects", db):
        with pytest.raises(HTTPException) as exc:
            run(coro)
        assert exc.value.status_code == 403
    assert db.calls == []


def test_row_endpoints_reject_unsafe_table_names():
    db = FakeDB()
    for coro in _row_calls(_request(), 'x"; DROP TABLE y; --', db):
        with pytest.raises(HTTPException) as exc:
            run(coro)
        assert exc.value.status_code == 400
    assert db.calls == []


# insert_row

def test_insert_row_ignores_search_vector_and_binds_values():
    db = FakeDB()
    data = {"group_no": 7, "project_title": "Leaf scan", "search_vector": "junk"}
    assert run(admin.insert_row(_request(), table_name="projects", data=data, db=db)) == {"success": True}
    sql, params = db.calls[-1]
    assert sql.startswith('INSERT INTO "projects"')
    assert "search_vector" not in sql
    assert params == {"group_no": 7, "project_title": "Leaf scan"}
    assert db.commits == 1


def test_insert_row_rejects_unknown_column_before_inserting():
    db = FakeDB()
    with pytest.raises(HTTPException) as exc:
        run(admin.insert_row(_request(), table_name="projects", data={"bogus": 1}, db=db))
    assert exc.value.status_code == 400
    assert not any(sql.startswith("INSERT") for sql, _ in db.calls)
    assert db.commits == 0


# update_row

def test_update_row_joins_list_values_and_rebuilds_search_vector():
    row = {"group_no": 3, "usn": "1DS21IS001, 1DS21IS002"}
    db = FakeDB(returned_row=row)
    result = run(admin.update_row(
        _request(), table_name="projects", group_no=3,
        data={"usn": ["1DS21IS001", "1DS21IS002"], "search_vector": "junk"}, db=db,
    ))
    assert result == {"success": True, "row": row}
    update_sql, params = next(c for c in db.calls if "RETURNING" in c[0])
    assert params == {"usn": "1DS21IS001, 1DS21IS002", "group_no": 3}
    assert "search_vector" not in update_sql
    assert any("setweight" in sql for sql, _ in db.calls)
    assert db.commits == 1


def test_update_row_missing_row_returns_404():
    db = FakeDB(returned_row=None)
    with pytest.raises(HTTPException) as exc:
        run(admin.update_row(_request(), table_name="projects", group_no=99,
                             data={"guide_name": "Dr. Rao"}, db=db))
    assert exc.value.status_code == 404
    assert db.commits == 0


def test_update_row_with_no_fields_only_rebuilds_search_vector():
    db = FakeDB()
    result = run(admin.update_row(_request(), table_name="projects", group_no=2,
                                  data={"search_vector": "junk"}, db=db))
    assert result == {"success": True, "row": None}
    assert not any("RETURNING" in sql for sql, _ in db.calls)
    assert any("setweight" in sql for sql, _ in db.calls)


# delete_row

def test_delete_row_binds_group_number_and_commits():
    db = FakeDB()
    assert run(admin.delete_row(_request(), table_name="projects", group_no=5, db=db)) == {"success": True}
    sql, params = db.calls[-1]
    assert sql.startswith('DELETE FROM "projects"')
    assert params == {"group_no": 5}
    assert db.commits == 1
