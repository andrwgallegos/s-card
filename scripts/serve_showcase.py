"""Serve the checker and its public API together on one local port without Docker."""
import argparse
from contextlib import asynccontextmanager
import mimetypes
from pathlib import Path
import sys

from fastapi import FastAPI
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.main import app as public_api


@asynccontextmanager
async def lifespan(_app):
    async with public_api.router.lifespan_context(public_api):
        yield


site = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
mimetypes.add_type("application/javascript", ".mjs")


@site.get("/frontend-health", response_class=PlainTextResponse)
def frontend_health():
    return "OK"


@site.get("/Dockerfile", include_in_schema=False)
@site.get("/nginx.conf", include_in_schema=False)
@site.get("/stylelintrc.json", include_in_schema=False)
def build_configuration():
    return PlainTextResponse("Not found", status_code=404)


@site.api_route("/public/demo-backup/ringtone-demo.mp4", methods=["GET", "HEAD"], include_in_schema=False)
def backup_video():
    return FileResponse(ROOT / "evidence/sprint5/ringtone-demo.mp4", media_type="video/mp4")


@site.api_route("/public/demo-backup/source-comparison.png", methods=["GET", "HEAD"], include_in_schema=False)
def backup_image():
    return FileResponse(ROOT / "evidence/sprint5/source-comparison.png", media_type="image/png")


RELEASE_FILES = {
    "manifest.json": ("data/processed/manifest.json", "application/json"),
    "browser-run.json": ("evidence/sprint5/browser-run.json", "application/json"),
    "character-transfer-exais-v2.json": ("evidence/showcase/character-transfer-exais-v2.json", "application/json"),
    "Team7_Poster.pdf": ("docs/sprint5/Team7_Poster.pdf", "application/pdf"),
    "architecture.svg": ("docs/sprint5/architecture.svg", "image/svg+xml"),
    "sequence.svg": ("docs/sprint5/sequence.svg", "image/svg+xml"),
}


@site.api_route("/public/release/{filename}", methods=["GET", "HEAD"], include_in_schema=False)
def public_release(filename: str):
    if filename not in RELEASE_FILES:
        return PlainTextResponse("Not found", status_code=404)
    path, content_type = RELEASE_FILES[filename]
    return FileResponse(ROOT / path, media_type=content_type)


site.mount("/api", public_api)
site.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="website")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8680)
    args = parser.parse_args()
    uvicorn.run(site, host=args.host, port=args.port, access_log=False)
