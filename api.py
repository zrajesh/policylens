import os
import re
import uuid
from pathlib import Path

import httpx
import inngest
from fastapi import APIRouter, HTTPException, UploadFile

from custom_types import EventAccepted, QueryRequest, RunStatus

UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads")).resolve()
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
INNGEST_API_BASE = os.getenv("INNGEST_API_BASE", "http://127.0.0.1:8288/v1")
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9]{10,40}$")
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def build_router(inngest_client: inngest.Inngest) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/health")
    async def health():
        return {"status": "ok"}

    @router.post("/upload", response_model=EventAccepted, status_code=202)
    async def upload_pdf(file: UploadFile):
        original = Path(file.filename or "document.pdf").name
        if not original.lower().endswith(".pdf"):
            raise HTTPException(400, "Only PDF files are supported")

        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        dest = UPLOAD_DIR / f"{uuid.uuid4().hex}.pdf"
        size = 0
        with dest.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    out.close()
                    dest.unlink(missing_ok=True)
                    raise HTTPException(413, "File is larger than 25 MB")
                out.write(chunk)

        with dest.open("rb") as f:
            if f.read(5) != b"%PDF-":
                dest.unlink(missing_ok=True)
                raise HTTPException(400, "File is not a valid PDF")

        source_id = SAFE_NAME_RE.sub("_", original)
        ids = await inngest_client.send(
            inngest.Event(name="rag/ingest_pdf", data={"pdf_path": str(dest), "source_id": source_id})
        )
        return EventAccepted(event_id=ids[0])

    @router.post("/query", response_model=EventAccepted, status_code=202)
    async def query(req: QueryRequest):
        ids = await inngest_client.send(
            inngest.Event(name="rag/query_pdf_ai", data={"question": req.question, "top_k": req.top_k})
        )
        return EventAccepted(event_id=ids[0])

    @router.get("/runs/{event_id}", response_model=RunStatus)
    async def run_status(event_id: str):
        if not EVENT_ID_RE.match(event_id):
            raise HTTPException(400, "Invalid event id")
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                res = await client.get(f"{INNGEST_API_BASE}/events/{event_id}/runs")
                res.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(502, "Could not reach Inngest")

        runs = res.json().get("data") or []
        if not runs:
            return RunStatus(status="Pending")
        run = runs[0]
        return RunStatus(status=run.get("status", "Unknown"), output=run.get("output"))

    return router
