"""BoardSight-Bench FastAPI application."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import routes_datasets, routes_eval
from app.core.config import GENERATOR_VERSION, QUESTION_TEMPLATE_VERSION, SCORING_POLICY_VERSION, settings
from app.core.logging import configure_logging
from app.database.session import SessionLocal, init_db
from app.evaluation.registry import sync_registry
from app.models.entities import Dataset, EvaluationRun


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    init_db()
    with SessionLocal() as db:
        sync_registry(db)
        # jobs interrupted by a restart are marked failed (evaluation runs are resumable via re-run)
        for d in db.query(Dataset).filter(Dataset.status.in_(["pending", "running"])).all():
            d.status, d.message = "failed", "interrupted by server restart"
        for r in db.query(EvaluationRun).filter(EvaluationRun.status.in_(["queued", "running"])).all():
            r.status, r.message = "failed", "interrupted by server restart"
        db.commit()
    yield


app = FastAPI(
    title="BoardSight-Bench API",
    version=GENERATOR_VERSION,
    description="Synthetic visual-understanding benchmark for multimodal models on PCB inspection. "
                "Reference answers are computed independently of every evaluated model.",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False, allow_methods=["*"], allow_headers=["*"])
app.include_router(routes_datasets.router)
app.include_router(routes_eval.router)


@app.get("/api/health", tags=["meta"])
def health():
    return {"status": "ok", "generator_version": GENERATOR_VERSION, "question_template_version": QUESTION_TEMPLATE_VERSION,
            "scoring_policy_version": SCORING_POLICY_VERSION, "inspector_token_required": settings.inspector_token is not None}


# Serve the built dashboard (frontend/dist) when present: one-process local deployment.
if settings.frontend_dist.exists():
    app.mount("/assets", StaticFiles(directory=settings.frontend_dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            from fastapi import HTTPException
            raise HTTPException(404, "not found")
        candidate = (settings.frontend_dist / full_path).resolve()
        if full_path and settings.frontend_dist.resolve() in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(settings.frontend_dist / "index.html")
