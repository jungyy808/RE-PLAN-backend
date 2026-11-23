from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import auth, availability, chapters, goals, health, plan, tasks
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.db.session import init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title=s.app_name, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_error_handlers(app)

    app.include_router(health.router)
    # A: auth(01·02), goals(03·04·07·20), availability(08·09·17), chapters(05·06·21·23)
    app.include_router(auth.router)
    app.include_router(goals.router)
    app.include_router(availability.router)
    app.include_router(chapters.router)
    # B: plan(10·16·18·19), tasks(11~15·22)
    app.include_router(plan.router)
    app.include_router(tasks.router)
    return app


app = create_app()
