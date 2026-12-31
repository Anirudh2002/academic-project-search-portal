# app/main.py

import os
import secrets
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.database import engine, Base
from app.routers.search import router as search_router
from app.routers.admin import router as admin_router

# Load environment variables (DATABASE_URL, ADMIN_USERNAME, ADMIN_PASSWORD, SECRET_KEY)
load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create any missing tables when the app starts."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield


app = FastAPI(lifespan=lifespan)

# Sessions for admin auth
app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("SECRET_KEY") or secrets.token_urlsafe(32),  # set SECRET_KEY in .env to keep sessions across restarts
)

# Serve static files under /static
app.mount("/static", StaticFiles(directory="app/static"), name="static")

# Serve index.html at root URL
@app.get("/", include_in_schema=False)
async def root():
    return FileResponse("app/static/index.html")

# Serve admin_login.html at /admin-login
@app.get("/admin-login", include_in_schema=False)
async def admin_login():
    return FileResponse("app/pages/admin_login.html")

# Admin panel: only served to a logged-in session (the HTML lives outside /static)
@app.get("/admin-panel", include_in_schema=False)
async def admin_panel(request: Request):
    """Serve admin panel with authentication check"""
    if not request.session.get("admin_authenticated"):
        # Not authenticated, redirect to login
        return RedirectResponse(url="/admin-login", status_code=302)
    
    # User is authenticated, serve the admin panel
    return FileResponse("app/pages/admin_panel.html")

@app.get("/admin", include_in_schema=False)
async def admin_root():
    return FileResponse("app/pages/admin_login.html")

# Include API routers
app.include_router(search_router, prefix="/api")
app.include_router(admin_router, prefix="/api")
