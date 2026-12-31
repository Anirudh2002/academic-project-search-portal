"""HTTP tests for the public search routes (/years, /search/, /suggestions/).

The search router is mounted on a small FastAPI app and called through
TestClient, so FastAPI's query validation runs for real. get_db is overridden
with a placeholder session and the helper functions are patched, so no
database is needed.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.database import get_db
from app.routers import search


SENTINEL_DB = object()


async def _fake_db():
    yield SENTINEL_DB


@pytest.fixture
def client(monkeypatch):
    calls = []

    async def fake_year_tables(db):
        calls.append(("years", db))
        return ["2023-24", "2024-25"]

    async def fake_search_projects(year, q, db, search_type):
        calls.append(("search", year, q, db, search_type))
        return [{"project_title": "Leaf disease detection", "year": year}]

    async def fake_get_suggestions(year, q, db, search_type):
        calls.append(("suggest", year, q, db, search_type))
        return ["Leaf disease detection"]

    monkeypatch.setattr(search, "get_year_tables", fake_year_tables)
    monkeypatch.setattr(search, "search_projects", fake_search_projects)
    monkeypatch.setattr(search, "get_suggestions", fake_get_suggestions)

    app = FastAPI()
    app.include_router(search.router)
    app.dependency_overrides[get_db] = _fake_db
    test_client = TestClient(app)
    test_client.calls = calls
    return test_client


def test_years_route_wraps_table_names(client):
    response = client.get("/years")
    assert response.status_code == 200
    assert response.json() == {"years": ["2023-24", "2024-25"]}
    assert client.calls == [("years", SENTINEL_DB)]


def test_search_route_defaults_to_all_fields(client):
    response = client.get("/search/", params={"year": "2024_25", "q": "leaf"})
    assert response.status_code == 200
    assert response.json() == {
        "results": [{"project_title": "Leaf disease detection", "year": "2024_25"}]
    }
    assert client.calls == [("search", "2024_25", "leaf", SENTINEL_DB, "all")]


@pytest.mark.parametrize("search_type", ["all", "title", "guide"])
def test_search_route_passes_search_type(client, search_type):
    response = client.get("/search/", params={"year": "all", "q": "leaf", "search_type": search_type})
    assert response.status_code == 200
    assert client.calls[-1][-1] == search_type


@pytest.mark.parametrize("path", ["/search/", "/suggestions/"])
def test_routes_reject_one_letter_query(client, path):
    response = client.get(path, params={"year": "all", "q": "a"})
    assert response.status_code == 422
    assert client.calls == []


@pytest.mark.parametrize("path", ["/search/", "/suggestions/"])
def test_routes_reject_unknown_search_type(client, path):
    response = client.get(path, params={"year": "all", "q": "leaf", "search_type": "student"})
    assert response.status_code == 422
    assert client.calls == []


@pytest.mark.parametrize("missing", ["year", "q"])
@pytest.mark.parametrize("path", ["/search/", "/suggestions/"])
def test_routes_require_year_and_query(client, path, missing):
    params = {"year": "all", "q": "leaf"}
    del params[missing]
    response = client.get(path, params=params)
    assert response.status_code == 422
    assert client.calls == []


def test_suggestions_route_wraps_suggestions(client):
    response = client.get("/suggestions/", params={"year": "all", "q": "leaf", "search_type": "title"})
    assert response.status_code == 200
    assert response.json() == {"suggestions": ["Leaf disease detection"]}
    assert client.calls == [("suggest", "all", "leaf", SENTINEL_DB, "title")]
