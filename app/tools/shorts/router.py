from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from app.core.config import OPENAI_API_KEY, OPENAI_MODEL
from app.core.jobs import JobError, jobs
from app.core.templating import templates

from .service import QUALITIES, ShortsRequest, run_shorts

TOOL = "shorts"
router = APIRouter()


class JobBody(BaseModel):
    url: str
    count: int = 5
    min_duration: int = 20
    max_duration: int = 60
    height: int | None = 1080


@router.get("/shorts", response_class=HTMLResponse)
def page(request: Request):
    return templates.TemplateResponse(request, "shorts.html", {
        "active": TOOL,
        "qualities": QUALITIES,
        "has_key": bool(OPENAI_API_KEY),
        "model": OPENAI_MODEL,
    })


@router.post("/api/shorts/jobs")
def create_job(body: JobBody):
    req = ShortsRequest(**body.model_dump())
    try:
        req.validate()
    except JobError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not OPENAI_API_KEY:
        raise HTTPException(status_code=400, detail="Configure OPENAI_API_KEY no arquivo .env e reinicie o servidor.")
    job = jobs.submit(TOOL, run_shorts, req, label=req.describe())
    return job.public()


@router.get("/api/shorts/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id, TOOL)
    if not job:
        raise HTTPException(status_code=404, detail="Processamento não encontrado (pode ter expirado).")
    return job.public()


@router.get("/api/shorts/jobs/{job_id}/clips/{index}")
def clip_file(job_id: str, index: int, download: bool = False):
    job = jobs.get(job_id, TOOL)
    path = job.files.get(str(index)) if job else None
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Corte não disponível.")
    clip = next((c for c in job.meta.get("clips", []) if c["index"] == index), {})
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=clip.get("download_name") or path.name,
        content_disposition_type="attachment" if download else "inline",
    )
