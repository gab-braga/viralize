from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from app.core.jobs import JobError, jobs
from app.core.templating import templates

from .service import DownloadRequest, run_download, summarize_info
from app.core.youtube import fetch_info

TOOL = "downloader"
router = APIRouter()


class InfoBody(BaseModel):
    url: str


class JobBody(BaseModel):
    url: str
    mode: str = "video"
    height: int | None = None
    audio_format: str = "mp3"
    audio_bitrate: int = 192
    start: str | None = None
    end: str | None = None


@router.get("/downloader", response_class=HTMLResponse)
def page(request: Request):
    return templates.TemplateResponse(request, "downloader.html", {"active": TOOL})


@router.post("/api/downloader/info")
def info(body: InfoBody):
    try:
        return summarize_info(fetch_info(body.url))
    except JobError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/downloader/jobs")
def create_job(body: JobBody):
    req = DownloadRequest(**body.model_dump())
    try:
        req.validate()
    except JobError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = jobs.submit(TOOL, run_download, req, label=req.describe())
    return job.public()


@router.get("/api/downloader/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id, TOOL)
    if not job:
        raise HTTPException(status_code=404, detail="Download não encontrado (pode ter expirado).")
    return job.public()


@router.get("/api/downloader/jobs/{job_id}/file")
def job_file(job_id: str):
    job = jobs.get(job_id, TOOL)
    if not job or job.status != "done" or not job.file_path or not job.file_path.exists():
        raise HTTPException(status_code=404, detail="Arquivo não disponível.")
    return FileResponse(job.file_path, filename=job.download_name)
