import os
import sqlite3
import tempfile
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from sqlmodel import Session
from starlette.background import BackgroundTask

from app.config import DATABASE_URL, LOCAL_TZ
from app.database import get_session
from app.services.io_handler import export_cardio_csv, export_workouts_csv

router = APIRouter()


@router.get("/export/csv")
def download_csv(session: Session = Depends(get_session)):
    return Response(
        content=export_workouts_csv(session),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=workouts-export.csv"},
    )


@router.get("/export/cardio/csv")
def download_cardio_csv(session: Session = Depends(get_session)):
    return Response(
        content=export_cardio_csv(session),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=v-peak-cardio-export.csv"},
    )


@router.get("/export/db")
def download_db_backup():
    if not DATABASE_URL.startswith("sqlite:///"):
        raise HTTPException(status_code=400, detail="DB backup is only supported for SQLite.")

    source_path = DATABASE_URL.replace("sqlite:///", "", 1)
    tmp_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_path = tmp_file.name
    tmp_file.close()

    src_conn = sqlite3.connect(source_path)
    dst_conn = sqlite3.connect(tmp_path)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    timestamp = datetime.now(LOCAL_TZ).strftime("%Y-%m-%d")
    return FileResponse(
        path=tmp_path,
        filename=f"v-peak-backup-{timestamp}.db",
        media_type="application/octet-stream",
        background=BackgroundTask(os.unlink, tmp_path),
    )
