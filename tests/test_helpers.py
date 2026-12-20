"""Unit tests for the admin helpers and the Excel/CSV import. No database is needed."""
import asyncio
import io
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest
from fastapi import HTTPException
from starlette.datastructures import UploadFile

from app.routers import admin

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# is_safe_table_name

@pytest.mark.parametrize("name", ["projects", "batch_2023_24", "A1", "x" * 63])
def test_safe_table_names_are_accepted(name):
    assert admin.is_safe_table_name(name)


@pytest.mark.parametrize(
    "name",
    ["", None, "x" * 64, "drop table", "a;b", "projects--", 'quote"d', "2023-24"],
)
def test_unsafe_table_names_are_rejected(name):
    assert not admin.is_safe_table_name(name)


# check_columns

def test_check_columns_accepts_known_columns():
    admin.check_columns(["usn", "name"], {"usn", "name", "group_no"})


def test_check_columns_accepts_empty_keys():
    admin.check_columns([], {"usn"})


def test_check_columns_rejects_unknown_columns():
    with pytest.raises(HTTPException) as exc:
        admin.check_columns(["usn", "evil", "other"], {"usn", "name"})
    assert exc.value.status_code == 400
    assert "evil" in exc.value.detail
    assert "other" in exc.value.detail
    assert "usn" not in exc.value.detail


# upload_excel: normalize_columns, find_column and the cleaning step live inside
# the endpoint, so they are exercised through it with the database calls mocked.

def _request(authenticated=True):
    return SimpleNamespace(session={"admin_authenticated": True} if authenticated else {})


def _upload(data: bytes, filename: str):
    return UploadFile(file=io.BytesIO(data), filename=filename)


def _csv(rows):
    return pd.DataFrame(rows).to_csv(index=False, header=False).encode()


GOOD_ROWS = [
    ["FINAL YEAR PROJECTS", "", "", "", "", "", ""],
    ["GROUP NO.", "USN", "NAME", "PROJECT TITLE", "GUIDE NAME", "Outcomes", "Proof link"],
    ["1", "U11", "Student A1", "Digit Recognition", "Dr. Rao", "1 paper", "/p1.pdf"],
    ["", "U12", "Student A2", "", "", "", ""],
    ["2", "U21", "Student B1", "Library System", "Prof. Menon", "", ""],
]


@pytest.fixture
def captured(monkeypatch):
    """Replace the database writes and capture the cleaned DataFrame."""
    store = {}

    def fake_to_sql(self, name, con, **kwargs):
        store["table"] = name
        store["df"] = self.copy()

    monkeypatch.setattr(pd.DataFrame, "to_sql", fake_to_sql)
    monkeypatch.setattr(admin, "sync_engine", MagicMock())
    return store


def _run(file, table="projects_test", authenticated=True):
    return asyncio.run(
        admin.upload_excel(request=_request(authenticated), new_table=table, file=file)
    )


def test_upload_requires_login(captured):
    with pytest.raises(HTTPException) as exc:
        _run(_upload(_csv(GOOD_ROWS), "data.csv"), authenticated=False)
    assert exc.value.status_code == 403


def test_upload_rejects_unsafe_table_name(captured):
    with pytest.raises(HTTPException) as exc:
        _run(_upload(_csv(GOOD_ROWS), "data.csv"), table="bad name;")
    assert exc.value.status_code == 400


def test_upload_rejects_unreadable_file(captured):
    with pytest.raises(HTTPException) as exc:
        _run(_upload(b"not an excel file", "data.xlsx"))
    assert exc.value.status_code == 400
    assert "File read error" in exc.value.detail


def test_upload_groups_students_and_normalizes_columns(captured):
    _run(_upload(_csv(GOOD_ROWS), "data.csv"))
    df = captured["df"]
    assert captured["table"] == "projects_test"
    assert list(df["group_no"]) == [1, 2]
    first = df.iloc[0]
    assert first["usn"] == "U11, U12"
    assert first["name"] == "Student A1, Student A2"
    assert first["project_title"] == "Digit Recognition"
    assert first["guide_name"] == "Dr. Rao"
    assert first["proof_link"] == "/p1.pdf"
    # Outcome must not be copied from group 1 to group 2
    assert df.iloc[1]["outcomes"] == ""
    # Optional link columns are added even when the sheet has none
    assert set(df["report_links"]) == {""}
    assert set(df["ppt_links"]) == {""}


def test_upload_reports_missing_required_column(captured):
    rows = [[c for i, c in enumerate(r) if i != 4] for r in GOOD_ROWS]  # drop GUIDE NAME
    with pytest.raises(HTTPException) as exc:
        _run(_upload(_csv(rows), "data.csv"))
    assert exc.value.status_code == 400
    assert "Missing column" in exc.value.detail
    assert "guide" in exc.value.detail


def test_upload_rejects_sheet_without_groups(captured):
    rows = GOOD_ROWS[:2] + [["", "U99", "Nobody", "", "", "", ""]]
    with pytest.raises(HTTPException) as exc:
        _run(_upload(_csv(rows), "data.csv"))
    assert exc.value.status_code == 400


def test_upload_demo_workbook(captured):
    path = os.path.join(REPO_ROOT, "sample_data", "demo_2022_23.xlsx")
    with open(path, "rb") as fh:
        result = _run(_upload(fh.read(), "demo_2022_23.xlsx"))
    df = captured["df"]
    assert isinstance(result, dict)
    assert df["group_no"].is_unique
    assert {"group_no", "usn", "name", "project_title", "guide_name",
            "outcomes", "proof_link", "report_links", "ppt_links"} <= set(df.columns)
    first = df[df["group_no"] == 1].iloc[0]
    assert first["report_links"].endswith("g01_report.pdf")
    assert first["ppt_links"].endswith("g01_slides.pdf")
