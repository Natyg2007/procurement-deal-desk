from contextlib import asynccontextmanager
from pathlib import Path
from sqlite3 import IntegrityError

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import agents, programs, workflow
from .sample import seed_sample, seed_program
from .store import database

STATIC = Path(__file__).with_name("static")


def create_app(seed=True):
    @asynccontextmanager
    async def lifespan(app):
        with database() as con:
            workflow.setup(con)
            con.execute("CREATE TABLE IF NOT EXISTS audit(at TEXT,event TEXT,subject TEXT,detail TEXT)")
            con.execute("BEGIN IMMEDIATE")
            if seed:
                seed_sample(con)
                seed_program(con)
        yield

    app = FastAPI(title="Procurement Deal Desk", lifespan=lifespan)
    app.include_router(workflow.router)
    app.include_router(programs.router)
    app.include_router(agents.router)
    app.mount("/assets", StaticFiles(directory=STATIC), name="assets")

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(STATIC / "index.html")

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.exception_handler(IntegrityError)
    async def duplicate(request, error):
        return JSONResponse({"detail": "This entry conflicts with an existing record."}, status_code=409)

    return app


app = create_app()
