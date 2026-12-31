# Academic Project Search Portal

A web portal built during my internship at **VidhyaSangham e-Learning Solutions** for the Information Science and Engineering (ISE) department at Dayananda Sagar College of Engineering, Bangalore. Students and staff can search final-year projects across academic years by title, guide or keyword. Admins manage each year's projects from a dashboard and bulk-import them from the department's Excel sheets.

Built with **FastAPI**, **PostgreSQL full-text search**, **SQLAlchemy** and **Pandas**.

## Demo

![Walkthrough: search, suggestions, admin login, Excel upload](docs/demo/portal_demo.gif)

An 80-second tour of every part of the portal: suggestions while typing, keyword, title, guide and single-year searches, opening a project's outcome proof, report and slides, the no-results state, the help chatbot, admin login (wrong password, then right), browsing and paging a year's projects, editing a record, the delete-table safeguard, downloading the Excel template, uploading a new year, and finding its projects straight away. [MP4 version](docs/demo/portal_demo.mp4)

> All data in the screenshots, `sample_data/` and `app/static/demo_docs/` is made up for demonstration. No real student or staff details are included in this repository.

## Features

![Search results](docs/screenshots/search_results.png)

**Search**
- Full-text search over every academic year at once, or a single year
- Three modes: all fields, project title only, or guide name only
- Results ranked with PostgreSQL `ts_rank`, with titles weighted above guide names (`setweight` A and B)
- Suggestions while typing, so a partial word such as "dete" already suggests "Fake News Detection ..."
- GIN index on a stored `tsvector` column for fast lookups

**Admin dashboard**
- Session-based login; the dashboard page and every admin API need an authenticated session
- View, add, edit and delete projects in any year table
- Bulk import from Excel or CSV: the importer finds the header row, matches columns by name, groups the student rows of each project into one record, and rebuilds the search index
- Downloadable Excel template in the expected format

![Admin dashboard](docs/screenshots/admin_panel.png)

**Help chatbot**
- A small assistant on the search page that links to timetables, proctor lists and syllabi for each semester (see [Department documents](#department-documents))

## How it works

```
Excel sheet (one row per student)
        │  Pandas: find header, match columns, group rows by project
        ▼
PostgreSQL table per academic year (2023_24, 2024_25, ...)
  group_no · usn · name · project_title · guide_name · outcomes
  proof_link · report_links · ppt_links · search_vector (tsvector, GIN index)
        │
        ▼
FastAPI
  GET  /api/years                 available academic years
  GET  /api/search/?year&q        ranked full-text search
  GET  /api/suggestions/?year&q   as-you-type suggestions
  POST /api/admin/login           start an admin session
  ...  /api/admin/tables/...      list, add, edit, delete (admin only)
  POST /api/admin/upload-excel    bulk import (admin only)
        │
        ▼
HTML + JavaScript pages: search page, admin login, admin dashboard
```

## Project layout

```
app/
  main.py            FastAPI app, page routes, session middleware
  database.py        async SQLAlchemy engine and session
  routers/search.py  search, suggestions and years endpoints
  routers/admin.py   login, table management, Excel import
  pages/             admin login and dashboard (served only through protected routes)
  static/            search page, images, Excel template
  static/department/ private department documents (not committed)
sample_data/         made-up project sheets to try the import
  (their report, slides and proof links point to demo PDFs in app/static/demo_docs/)
docs/screenshots/    screenshots used in this README
```

## Running it locally

You need Python 3.10+ and PostgreSQL.

```bash
git clone https://github.com/Anirudh2002/academic-project-search-portal.git
cd academic-project-search-portal
pip install -r requirements.txt

createdb portal
cp .env.example .env     # then set the database URLs and an admin password
uvicorn app.main:app --reload
```

Open http://localhost:8000, go to **Admin Access**, log in with the credentials from `.env`, and upload `sample_data/demo_2024_25.xlsx` as table `2024_25` (there are also `demo_2023_24` and `demo_2022_23`). The year then appears in the search page.

### With Docker

```bash
docker build -t project-portal .
docker run --env-file .env -p 8000:8000 project-portal
```

Secrets are passed in at run time and are never copied into the image.

### Running the tests

The unit tests cover the table name and column checks, the Excel/CSV import cleaning, the search and suggestion helpers (query building, year filtering, result ordering), and the admin login, session and row endpoints (auth guards, column checks, edit and delete queries), the table list, view and delete endpoints, the page routes (admin panel redirect for anonymous users), and the public `/years`, `/search/` and `/suggestions/` routes called over HTTP (query length and search type validation). They need no database:

```bash
pytest
```

## Department documents

The chatbot's timetables, proctor lists and syllabi contain staff and student details, so they are not in this repository. On the college server they go in `app/static/department/` (named as in [its README](app/static/department/README.md)). When a file is missing, the bot says it is not available instead of showing a broken link.

## Fixes in this version

While preparing the project for GitHub I fixed several issues in the original code:

- **Personal data removed.** Student lists and timetables were stored in `static/`, where anyone could download them. They now live in a private folder excluded from Git.
- **Admin dashboard protected.** Login used to redirect to `/static/admin_panel.html`, which skipped the login check. The admin pages now sit outside `static/` and are only served to a logged-in session.
- **Column names checked.** Add and edit requests put column names straight into SQL. They are now checked against the table's real columns first.
- **Excel import bugs.** Filling down blank cells copied one project's outcome onto the next project, and group numbers were saved as text, so editing or deleting an imported project failed. The import also now keeps the report and PPT link columns from the template.
- **Suggestions.** They only matched whole words, so nothing appeared while typing. They now match partial words.
- **Edit form** showed the internal search index as an editable field. It is now hidden and rebuilt by the database.
- **Template download** pointed at the wrong path and always returned 404.
- **Docker image** no longer copies `.env` (with the database password) into the image.

## Tech stack

Python · FastAPI · Uvicorn · SQLAlchemy (async) · asyncpg · PostgreSQL full-text search · Pandas · openpyxl · Starlette sessions · HTML, CSS, JavaScript, Tailwind CSS · Docker

## Author

**Anirudh Bharadwaj Ramesh**, built during an internship at VidhyaSangham e-Learning Solutions, for the ISE department at Dayananda Sagar College of Engineering.
[GitHub](https://github.com/Anirudh2002) · [LinkedIn](https://www.linkedin.com/in/anirudh-bharadwaj-ramesh)
